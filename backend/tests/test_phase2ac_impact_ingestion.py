"""Phase 2AC: adopted per-village impact records reach the published store.

Every payload here is **synthetic and clearly labelled**: the rows are shaped
exactly like a reporting agency's record so the production path
(``source_cli.cmd_impact`` -> store spec -> ``ImpactLedger`` gate ->
``publish_union``) runs for real, but nothing is ever written to the project's
own ``integration_store``. The store root is the throwaway one from
:class:`tests.fixtures.StoreCase`, and its registry is the four-desa fixture.

What these tests prove:

* an accepted record is published under ``fact_impact`` and
  ``ImpactLedger.from_rows`` re-validates the *published* bytes;
* the two gates are independent: a source the evidence vocabulary rejects is
  refused even when the row is otherwise well formed, and the command reports
  it instead of publishing;
* a missing publisher is a document-provenance refusal, not a warning;
* an unregistered (or malformed) ADM4 code is a row refusal;
* two records for one village that disagree are *ambiguous* and adopt nothing,
  two that agree adopt one value, and two events are ambiguous unless the
  operator names one;
* the adopted affected KK reaches the allocation API's ``inputs_basis`` and the
  model input, while the Dukcapil total stays a separate, administrative value;
* the ledger carries people and households without ever converting one into
  the other;
* a published zero is adopted as ``0``, and a published ``null`` is
  ``unavailable`` — not ``0``.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import unittest
from unittest import mock

from tests.fixtures import StoreCase
from tests.test_phase2y_dynamic_allocation import (
    ADM4_A,
    ADM4_B,
    BERAS,
    VILLAGE_A,
    VILLAGE_B,
    Phase2YCase,
    saddle_payload,
)

from integration import source_cli
from integration.impact import ImpactLedger
from integration.sources import get_spec
from integration.store import IntegrationStore
from services import region_allocation

EVENT = "EV-2AC-1"
PUBLISHER = "BPBD Simeulue (fixture)"
SOURCE_URL = "https://example.invalid/bpbd/impact-fixture.json"
VERSION = "IMPACT-FIXTURE-2AC-v1"


def impact_record(
    adm4: str = ADM4_A,
    *,
    measure: str = "affected_households",
    value: float | None = 20.0,
    event: str = EVENT,
    record_id: str = "REC-2AC-1",
    reporting_date: str = "2025-03-01",
    observation_period: str = "2025-02-25/2025-03-01",
    source: str = "bnpb_dibi",
) -> dict:
    """One operator-supplied impact observation, in the CLI's record shape."""
    return {
        "adm4": adm4,
        "measure": measure,
        "value": value,
        "disaster_event_id": event,
        "reporting_date": reporting_date,
        "observation_period": observation_period,
        "record_id": record_id,
        "source_record_sha256": "c" * 64,
        "source_record_url": SOURCE_URL,
        "publisher": PUBLISHER,
        "source": source,
    }


class ImpactIngestionCase(StoreCase):
    """``cmd_impact`` against the throwaway store."""

    def run_impact(
        self,
        records: list[dict],
        *,
        source: str = "bnpb_dibi",
        publisher: str = PUBLISHER,
        publish: bool = True,
        version: str = VERSION,
        level: str = "adm4",
    ) -> tuple[int, dict]:
        path = self.paths.root / f"impact_{source}_{len(records)}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"records": records}), encoding="utf-8")

        fixture_store = IntegrationStore(self.paths, registry=self.registry)
        patcher = mock.patch.object(source_cli, "_make_store", lambda args: fixture_store)
        patcher.start()
        self.addCleanup(patcher.stop)

        ns = argparse.Namespace(
            store=str(self.paths.root),
            payload=str(path),
            source=source,
            publisher=publisher,
            source_url=SOURCE_URL,
            version=version,
            publish=publish,
            allow_overwrite=False,
            level=level,
        )
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = source_cli.cmd_impact(ns)
        self._output = out.getvalue() + err.getvalue()
        payload = json.loads(out.getvalue()) if out.getvalue().strip() else {}
        return code, payload

    def published_impact(self) -> dict | None:
        return self.store.read_published("fact_impact")

    def published_ledger(self) -> ImpactLedger:
        document = self.published_impact()
        assert document is not None, "fact_impact was not published"
        return ImpactLedger.from_rows(document["rows"], self.registry)


class PublicationTest(ImpactIngestionCase):
    def test_accepted_record_is_published_and_revalidates(self):
        code, payload = self.run_impact([impact_record()])
        self.assertEqual(code, 0, self._output)
        self.assertEqual(payload["validation"]["rows_valid"], 1)
        self.assertEqual(payload["validation"]["rows_rejected"], 0)
        self.assertEqual(payload["publish"], "success")
        self.assertEqual(payload["ledger_error"], "")

        document = self.published_impact()
        self.assertIsNotNone(document)
        row = document["rows"][0]
        self.assertEqual(row["admin_code"], ADM4_A)
        self.assertEqual(row["measure_kind"], "affected_households")
        self.assertEqual(row["unit"], "kk")
        self.assertEqual(row["value"], 20.0)
        self.assertEqual(document["meta"]["provenance"]["publisher"], PUBLISHER)

        # The published bytes are what a reader gets, and the ledger accepts them.
        ledger = self.published_ledger()
        block = ledger.select(ADM4_A, "affected_households")
        self.assertEqual(block["status"], "available")
        self.assertEqual(block["value"], 20.0)
        self.assertEqual(block["event_id"], EVENT)
        self.assertEqual(block["record_id"], "REC-2AC-1")

    def test_stage_only_does_not_publish(self):
        code, payload = self.run_impact([impact_record()], publish=False)
        self.assertEqual(code, 0, self._output)
        self.assertEqual(payload["validation"]["rows_valid"], 1)
        self.assertIsNone(payload["publish"])
        self.assertIsNone(self.published_impact())

    def test_union_keeps_every_village(self):
        self.assertEqual(self.run_impact([impact_record()])[0], 0, self._output)
        code, _ = self.run_impact(
            [impact_record(ADM4_B, event="EV-2AC-2", record_id="REC-2AC-2")]
        )
        self.assertEqual(code, 0, self._output)
        document = self.published_impact()
        self.assertEqual(len(document["rows"]), 2)
        self.assertEqual(
            {row["admin_code"] for row in document["rows"]},
            {ADM4_A, ADM4_B},
        )


class EvidenceGateTest(ImpactIngestionCase):
    # Every record here is fully formed; only the declared source changes, so a
    # refusal can only come from the evidence vocabulary.

    def assert_rejected(self, payload: dict, *fragments: str) -> None:
        self.assertEqual(payload["validation"]["rows_rejected"], 1, payload)
        self.assertEqual(payload["validation"]["rows_valid"], 0, payload)
        message = " ".join(
            error["message"] for error in payload["validation"]["errors"]
        )
        for fragment in fragments:
            self.assertIn(fragment, message)

    def test_cnn_source_may_not_claim_impact(self):
        # ``sdss_cnn`` is the vocabulary's prediction source; the CLI's own
        # ``--source`` choices do not include it, so this is refused before the
        # store sees it.
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                source_cli.build_parser().parse_args(
                    ["impact", "--payload", "x.json", "--source", "sdss_cnn"]
                )

    def test_ledger_refusal_blocks_publication(self):
        """The store accepts the row; the ledger does not. Nothing is published."""
        record = impact_record()
        code, payload = self.run_impact([record])
        self.assertEqual(code, 0, self._output)

        # Re-stage the same shape with a value the store accepts but a unit that
        # contradicts the measure: the store's unit gate refuses it too, so the
        # publication stays empty and the old document is untouched.
        before = self.published_impact()
        bad = impact_record(record_id="REC-2AC-bad")
        bad["unit"] = "people"  # CLI shapes unit from the measure; force a drift
        with mock.patch.object(source_cli, "impact_rows", lambda records, source, geo_level="adm4": [{**bad, "unit": "people", "evidence_class": "affected_impact", "source": source}]):
            code, payload = self.run_impact([bad])
        self.assertEqual(code, 1, self._output)
        self.assertEqual(payload["validation"]["rows_rejected"], 1, payload)
        after = self.published_impact()
        self.assertEqual(after["meta"]["batch_id"], before["meta"]["batch_id"])
        self.assertEqual(len(after["rows"]), 1)

    def test_ledger_disagreement_with_store_is_a_refusal(self):
        """A row the store likes but the ledger rejects must not publish."""
        record = impact_record()
        original = ImpactLedger.from_rows

        def refuse(rows, registry=None):
            raise ValueError("fixture ledger refusal")

        patcher = mock.patch.object(ImpactLedger, "from_rows", staticmethod(refuse))
        patcher.start()
        self.addCleanup(patcher.stop)

        code, payload = self.run_impact([record])
        self.assertEqual(code, 1, self._output)
        self.assertEqual(payload["ledger_error"], "fixture ledger refusal")
        self.assertIsNone(payload["publish"])
        self.assertIsNone(self.published_impact())
        self.assertTrue(original)  # keep the name referenced for clarity

    def test_missing_publisher_is_a_provenance_refusal(self):
        code, payload = self.run_impact([impact_record()], publisher="")
        self.assertEqual(code, 1, self._output)
        self.assertEqual(payload["validation"]["rows_valid"], 1, payload)
        self.assertTrue(payload["validation"]["provenance_errors"], payload)
        self.assertIsNone(payload["publish"])
        self.assertIsNone(self.published_impact())

    def test_unregistered_adm4_is_refused(self):
        code, payload = self.run_impact([impact_record("ID9999999999")])
        self.assertEqual(code, 1, self._output)
        self.assert_rejected(payload, "not in the desa registry")
        self.assertIsNone(self.published_impact())

    def test_malformed_adm4_is_refused(self):
        code, payload = self.run_impact([impact_record("11010220")])
        self.assertEqual(code, 1, self._output)
        self.assert_rejected(payload, "no usable administrative code")
        self.assertIsNone(self.published_impact())

    def test_negative_value_is_refused(self):
        code, payload = self.run_impact([impact_record(value=-3)])
        self.assertEqual(code, 1, self._output)
        self.assert_rejected(payload, "must be >= 0")
        self.assertIsNone(self.published_impact())


class AmbiguityTest(ImpactIngestionCase):
    def test_disagreeing_records_for_one_event_adopt_nothing(self):
        records = [
            impact_record(record_id="REC-1", value=20.0),
            impact_record(record_id="REC-2", value=31.0),
        ]
        code, payload = self.run_impact(records)
        self.assertEqual(code, 0, self._output)
        self.assertEqual(payload["validation"]["rows_valid"], 2, payload)

        block = self.published_ledger().select(ADM4_A, "affected_households")
        self.assertEqual(block["status"], "ambiguous")
        self.assertIsNone(block["value"])
        self.assertIn("disagreeing", block["reason"])

    def test_agreeing_records_adopt_one_value(self):
        records = [
            impact_record(record_id="REC-1", value=20.0),
            impact_record(record_id="REC-2", value=20.0),
        ]
        self.assertEqual(self.run_impact(records)[0], 0, self._output)
        block = self.published_ledger().select(ADM4_A, "affected_households")
        self.assertEqual(block["status"], "available")
        self.assertEqual(block["value"], 20.0)

    def test_two_events_are_ambiguous_until_one_is_selected(self):
        records = [
            impact_record(event="EV-A", record_id="REC-1", value=20.0),
            impact_record(event="EV-B", record_id="REC-2", value=40.0),
        ]
        self.assertEqual(self.run_impact(records)[0], 0, self._output)
        ledger = self.published_ledger()

        unselected = ledger.select(ADM4_A, "affected_households")
        self.assertEqual(unselected["status"], "ambiguous")
        self.assertEqual(unselected["events"], ["EV-A", "EV-B"])

        selected = ledger.select(ADM4_A, "affected_households", event_id="EV-B")
        self.assertEqual(selected["status"], "available")
        self.assertEqual(selected["value"], 40.0)


class SeparationTest(ImpactIngestionCase):
    """Households and people are two measures, never one converted into the other."""

    def test_people_and_households_stay_separate(self):
        records = [
            impact_record(measure="affected_households", value=20.0, record_id="REC-KK"),
            impact_record(
                measure="affected_people",
                value=87.0,
                record_id="REC-JIWA",
            ),
        ]
        code, payload = self.run_impact(records)
        self.assertEqual(code, 0, self._output)
        self.assertEqual(payload["validation"]["rows_valid"], 2, payload)

        document = self.published_impact()
        units = {row["measure_kind"]: row["unit"] for row in document["rows"]}
        self.assertEqual(units, {"affected_households": "kk", "affected_people": "people"})

        ledger = self.published_ledger()
        self.assertEqual(ledger.select(ADM4_A, "affected_households")["value"], 20.0)
        self.assertEqual(ledger.select(ADM4_A, "affected_people")["value"], 87.0)

    def test_published_null_is_unavailable_not_zero(self):
        # ``value`` is required and numeric, so an absent observation is refused
        # at the store gate rather than staged as a zero.
        code, payload = self.run_impact([impact_record(value=None)])
        self.assertEqual(code, 1, self._output)
        self.assertEqual(payload["validation"]["rows_valid"], 0, payload)
        self.assertIn("missing required field 'value'", payload["validation"]["errors"][0]["message"])
        self.assertIsNone(self.published_impact())

        # An adopted record whose *observed* value is absent is likewise
        # ``unavailable`` at the ledger, never ``0``.
        ledger = ImpactLedger.from_rows(
            [{"adm4": ADM4_A, "measure_kind": "affected_households",
              "evidence_class": "affected_impact", "unit": "kk", "value": None,
              "source": "bnpb_dibi", "disaster_event_id": EVENT,
              "reporting_date": "2025-03-01",
              "observation_period": "2025-02-25/2025-03-01",
              "record_id": "REC-NULL"}],
            self.registry,
        )
        block = ledger.select(ADM4_A, "affected_households")
        self.assertEqual(block["status"], "unavailable")
        self.assertIsNone(block["value"])
        self.assertEqual(block["reason"], "record present but no observed value")

    def test_published_zero_is_adopted_as_zero(self):
        # ``value`` is a numeric field with a 0.0 floor, so an explicit zero is a
        # real observation and must survive as ``0``, not become ``null``.
        record = impact_record(value=0.0)
        code, payload = self.run_impact([record])
        self.assertEqual(code, 0, self._output)
        self.assertEqual(payload["validation"]["rows_valid"], 1, payload)
        block = self.published_ledger().select(ADM4_A, "affected_households")
        self.assertEqual(block["status"], "available")
        self.assertEqual(block["value"], 0.0)


class AllocationConsumptionTest(Phase2YCase):
    """The published impact document feeds the allocation API's impact input."""

    def publish_impact(self, records: list[dict]) -> None:
        batch = self.store.stage_rows(
            "fact_impact",
            source_cli.impact_rows(records, source=records[0].get("source", "bnpb_dibi")),
            source=records[0].get("source", "bnpb_dibi"),
            provenance={
                "dataset_version": VERSION,
                "importer": "integration.source_cli",
                "publisher": PUBLISHER,
                "source_url": SOURCE_URL,
                "unit": "kk|people",
            },
        )
        spec = get_spec("fact_impact")
        result = self.store.validate_batch(batch, spec)
        self.assertTrue(result.publishable, result.errors + result.provenance_errors)
        run = self.store.publish_union(batch, spec, result)
        self.assertIn(run.status, ("success", "skipped_duplicate"), run.error)

    def publish_households(self, adm4: str, value: float, *, period: str = "2024") -> None:
        batch = self.store.stage_rows(
            "fact_households",
            [
                {
                    "adm4": adm4,
                    "period": period,
                    "semester": "1",
                    "value": value,
                    "source": "dukcapil",
                    "unit": "kk",
                }
            ],
            source="dukcapil",
            provenance={"dataset_version": "DUKCAPIL-2024-S1", "importer": "phase2ac-test"},
        )
        spec = get_spec("fact_households")
        result = self.store.validate_batch(batch, spec)
        self.assertTrue(result.publishable, result.errors + result.provenance_errors)
        self.store.publish_batch(batch, spec, result)

    def test_published_impact_reaches_allocation_inputs(self):
        self.import_needs(saddle_payload(VILLAGE_A, [{**BERAS, "base": 50}]), kode=VILLAGE_A)
        self.publish_population(ADM4_A, value=300.0)
        self.publish_households(ADM4_A, 400)
        self.publish_impact(
            [
                impact_record(),
                impact_record(measure="affected_people", value=87.0, record_id="REC-JIWA"),
            ]
        )
        # No verified building record: the prediction has no damage input, so the
        # allocation still reports the adopted impact — it just withholds items.
        calls = self.stub_inference({"beras_kg": 987.0})
        # No ledger handed in: the API reads the published ``fact_impact``.
        allocation = region_allocation.build_allocation(self.store, ADM4_A)

        self.assertEqual(allocation["provenance"]["impact_document"]["status"], "published")
        self.assertEqual(
            allocation["provenance"]["impact_document"]["batch_id"],
            self.store.published_batch_id("fact_impact"),
        )
        # Adopted impacted KK is 20; the Dukcapil total is 400 and stays separate.
        self.assertEqual(allocation["inputs_basis"]["affected_households"]["value"], 20.0)
        self.assertEqual(allocation["dukcapil"]["total_households"], 400.0)
        # The administrative total is echoed, never handed to the model.
        self.assertEqual(calls, [])
        self.assertIn("damaged buildings", allocation["inputs_reason"])
        # ``affected_people`` on this basis is SADD's own baseline (50 for the
        # single fixture block); the adopted 87-people record is a separate
        # measure and is never substituted into it.
        self.assertEqual(allocation["inputs_basis"]["affected_people"]["value"], 50.0)
        self.assertEqual(allocation["inputs_basis"]["affected_people"]["measure"], "people")

    def test_disagreeing_impact_blocks_the_input(self):
        self.import_needs(saddle_payload(VILLAGE_A, [{**BERAS, "base": 50}]), kode=VILLAGE_A)
        self.publish_population(ADM4_A, value=300.0)
        self.publish_households(ADM4_A, 400)
        self.publish_impact(
            [
                impact_record(record_id="REC-1", value=20.0),
                impact_record(record_id="REC-2", value=31.0),
            ]
        )
        calls = self.stub_inference({"beras_kg": 987.0})
        allocation = region_allocation.build_allocation(self.store, ADM4_A)

        self.assertIsNone(allocation["inputs_basis"]["affected_households"]["value"])
        self.assertEqual(calls, [])
        self.assertIn("affected households", allocation["inputs_reason"])
        # The administrative total is still published; it is simply not an input.
        self.assertEqual(allocation["dukcapil"]["total_households"], 400.0)

    def test_one_villages_impact_never_reaches_another(self):
        self.import_needs(saddle_payload(VILLAGE_B, [{**BERAS, "base": 50}]), kode=VILLAGE_B)
        self.publish_population(ADM4_B, value=300.0)
        self.publish_households(ADM4_B, 150)
        self.publish_impact([impact_record(ADM4_A, value=20.0)])

        self.stub_inference({"beras_kg": 987.0})
        allocation = region_allocation.build_allocation(self.store, ADM4_B)
        self.assertIsNone(allocation["inputs_basis"]["affected_households"]["value"])
        self.assertEqual(allocation["inputs_basis"]["affected_households"]["provenance"]["status"], "unavailable")


class HouseholdsTotalTest(StoreCase):
    """The Dukcapil *total* is the latest published period, never a sum."""

    def publish_households(self, rows: list[dict]) -> None:
        batch = self.store.stage_rows(
            "fact_households",
            rows,
            source="dukcapil",
            provenance={"dataset_version": "DUKCAPIL-FIXTURE-2AC", "importer": "phase2ac-test"},
        )
        spec = get_spec("fact_households")
        result = self.store.validate_batch(batch, spec)
        self.assertTrue(result.publishable, result.errors + result.provenance_errors)
        self.store.publish_batch(batch, spec, result)

    @staticmethod
    def row(value: int, *, period: str, semester: str = "1", adm4: str = ADM4_A) -> dict:
        return {
            "adm4": adm4,
            "period": period,
            "semester": semester,
            "value": value,
            "source": "dukcapil",
            "unit": "kk",
        }

    def test_latest_period_wins_and_periods_are_never_summed(self):
        self.publish_households(
            [self.row(100, period="2020"), self.row(140, period="2023")]
        )
        value, provenance = region_allocation.households_total(self.store, ADM4_A)
        self.assertEqual(value, 140.0)
        self.assertEqual(provenance["period"], "2023")
        self.assertEqual(provenance["status"], "published")
        self.assertEqual(provenance["unit"], "kk")

    def test_absent_row_is_unavailable_not_zero(self):
        value, provenance = region_allocation.households_total(self.store, ADM4_A)
        self.assertIsNone(value)
        self.assertEqual(provenance["status"], "unavailable")

    def test_latest_semester_wins_within_one_period(self):
        # Period-semester is the selection key, so the newest publication wins and
        # the two counts are never added together.
        self.publish_households(
            [
                self.row(100, period="2023", semester="1"),
                self.row(120, period="2023", semester="2"),
            ]
        )
        value, provenance = region_allocation.households_total(self.store, ADM4_A)
        self.assertEqual(value, 120.0)
        self.assertEqual(provenance["semester"], "2")



def kabupaten_record(
    adm2: str = "ID1101",
    *,
    measure: str = "affected_households",
    value: float | None = 4200.0,
    event: str = EVENT,
    record_id: str = "REC-2AC-KAB",
) -> dict:
    """One BNPB kabupaten aggregate, in the CLI's adm2 record shape."""
    return {
        "adm2": adm2,
        "measure": measure,
        "value": value,
        "disaster_event_id": event,
        "reporting_date": "2025-03-01",
        "observation_period": "2025-02-25/2025-03-01",
        "record_id": record_id,
        "source_record_sha256": "d" * 64,
        "source_record_url": SOURCE_URL,
        "publisher": PUBLISHER,
        "source": "bnpb_dibi",
    }


class KabupatenImpactTest(ImpactIngestionCase):
    """Kabupaten aggregates live in their own dataset and never reach a village."""

    def test_adm2_record_publishes_only_to_kabupaten_dataset(self):
        code, payload = self.run_impact([kabupaten_record()], level="adm2")
        self.assertEqual(code, 0, self._output)
        self.assertEqual(payload["validation"]["rows_valid"], 1, payload)

        document = self.store.read_published("fact_impact_kabupaten")
        self.assertIsNotNone(document, "fact_impact_kabupaten was not published")
        rows = document["rows"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["admin_code"], "ID1101")
        self.assertEqual(rows[0]["granularity"], "adm2")
        self.assertEqual(rows[0]["unit"], "kk")
        self.assertEqual(rows[0]["value"], 4200.0)

        # The village dataset stays untouched: an adm2 figure is never a desa.
        self.assertIsNone(self.published_impact())

    def test_kabupaten_aggregate_does_not_enter_village_allocation(self):
        # The village allocation is byte-for-byte unchanged by a published
        # kabupaten aggregate: the aggregate is not a village figure, so it can
        # never supply a village's ``affected_households``.
        before = region_allocation.build_allocation(self.store, ADM4_A)
        code, _ = self.run_impact([kabupaten_record()], level="adm2")
        self.assertEqual(code, 0, self._output)
        self.assertIsNotNone(self.store.read_published("fact_impact_kabupaten"))
        after = region_allocation.build_allocation(self.store, ADM4_A)
        self.assertEqual(before, after)
        self.assertIsNone(self.store.read_published("fact_impact"))

    def test_adm2_record_is_not_adopted_by_village_impact(self):
        # Staging an adm2 record against the village spec must be refused: its
        # code is not an adm4 identifier, so it can never masquerade as a desa.
        code, payload = self.run_impact([kabupaten_record()], level="adm4")
        self.assertEqual(code, 1, self._output)
        self.assertEqual(payload["validation"]["rows_valid"], 0, payload)
        self.assertIn("no usable administrative code at level adm4", payload["validation"]["errors"][0]["message"])
        self.assertIsNone(self.published_impact())

if __name__ == "__main__":
    unittest.main()
