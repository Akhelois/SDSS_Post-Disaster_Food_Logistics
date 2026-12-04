"""Phase 2Y: the Detail Alokasi view is a dynamic per-village SADD catalog.

Every payload here is **synthetic** and shaped exactly like a saved SADD
``get-data`` body (see :mod:`integration.inalogpal_sadd.export`). The SADD view
is written through the production importer, so the assertions run against the
same rows the live stack publishes. No model artefact is loaded: the inference
step is replaced with a deterministic stub, because what is under test is the
*binding* (village -> item -> prediction), not the weights.

What these tests prove:

* the item catalog follows the village's published SADD items — a code that is
  not one of the model's 17 columns appears with no code change;
* a published zero stays ``0`` and an absent value stays ``null``/``unavailable``;
* two identical identities with different values collapse to ``ambiguous`` with
  both values listed and no scalar;
* distinct horizons are separate records and never summed;
* a prediction is bound to the village and item it was asked for, carries its
  conversion rule, and never copies a SADD quantity;
* a commodity the model cannot emit (or an unloadable artefact) is
  ``prediction_unavailable`` with a reason;
* one village's view never contains another village's items;
* the view's catalog is the published ``fact_needs`` catalog, not ``CALC_ITEMS``.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import unittest
from unittest import mock

from tests.fixtures import StoreCase

from integration import source_cli
from integration.sources import get_spec
from integration.store import IntegrationStore
from services import region_allocation, region_prediction

FETCHED_AT = "2026-11-30T00:00:00Z"

# Kemendagri codes the fixture crosswalk proves, and the BPS village each is.
# The SADD importer binds every row to the proven ADM4, so an allocation or a
# prediction must be asked for that same published code.
VILLAGE_A = "1101022001"  # -> ID1103040015 Fajar Harapan, Kluet Utara
VILLAGE_B = "1101022002"  # -> ID1103040013 Krueng Batee, Kluet Utara
VILLAGE_C = "1101022003"  # -> ID1103040014 Pasi Kuala Asahan (never given an export)
VILLAGE_D = "1101022004"  # -> ID1103040011 Gunong Pulo
ADM4_A = "ID1103040015"
ADM4_B = "ID1103040013"
ADM4_C = "ID1103040014"
ADM4_D = "ID1103040011"

POP_DOC_PROVENANCE = {
    "dataset_version": "WORLDPOP-v3-R2024A",
    "importer": "phase2y-test",
    "unit": "people",
    "license": "CC BY 4.0",
    "citation_doi": "10.5258/SOTON/WP00839",
}
POP_ROW_PROVENANCE = {
    "release": "R2024A_100m",
    "retrieved_at_utc": "2026-11-25T03:04:05Z",
    "endpoint": "https://api.worldpop.org/v3/batch",
    "response_sha256": "a" * 64,
    "geometry_sha256": "b" * 64,
    "boundary_vintage": "validOn 2020-04-01",
    "population_status": "estimated",
}

#: Item blocks in the live page's label form ("Beras (Kg)"), so the slug rule
#: runs for real: ``Beras (Kg)`` -> ``beras_kg``, a model column; the others
#: fall outside it.
BERAS = {"name": "Beras (Kg)", "satuan": "Kg"}
AIR_MINUM = {"name": "Air Minum (Liter)", "satuan": "Liter"}
SELIMUT = {"name": "Selimut (Lembar)", "satuan": "Lembar"}


def saddle_payload(
    kode: str,
    blocks: list[dict],
    *,
    bencana_values: dict | None = None,
    population: int | None = None,
) -> dict:
    """A synthetic SADD body with ``estimasi`` (and optional ``bencana``).

    ``blocks`` entries carry ``name``/``satuan``/``base`` (and optional
    ``child``, ``estimasi_value``, ``values``). ``bencana_values`` maps item
    name -> value for a real "Data Real" section; omitted entirely otherwise.

    Every block of one village is estimated from the *same* affected
    population, so ``baseline`` is that shared ``population`` (defaulting to the
    first block's ``base``) while each block's demand varies. A body whose
    blocks disagree on the baseline is a cross-village leak and is refused by
    the importer, so a fixture must never write one.
    """
    population = population if population is not None else blocks[0]["base"]

    def section(entry_values_key: str, base_key: str) -> list[dict]:
        out = []
        for block in blocks:
            values = block.get(entry_values_key) or {
                "need_1d": block["base"],
                "need_7d": block["base"] * 7,
            }
            out.append(
                {
                    "kode_wilayah": kode,
                    "nama": block["name"],
                    "satuan": block["satuan"],
                    "unit": "daily",
                    "show_parent": True,
                    "child": [
                        {
                            "nama": block.get("child", "Umum"),
                            "baseline": population,
                            "estimasi": block.get(base_key, block["base"]),
                            **values,
                        }
                    ],
                }
            )
        return out

    payload = {"estimasi": section("values", "estimasi")}
    if bencana_values is not None:
        payload["bencana"] = [
            {
                "kode_wilayah": kode,
                "nama": name,
                "satuan": unit,
                "unit": "daily",
                "show_parent": True,
                "child": [
                    {
                        "nama": "Umum",
                        "baseline": population,
                        "estimasi": None,
                        "need_1d": value,
                        "need_7d": value,
                    }
                ],
            }
            for name, unit, value in bencana_values
        ]
    return payload


class Phase2YCase(StoreCase):
    """SADD import + population import on top of the throwaway store."""

    def run_raw_needs(
        self,
        payload: dict,
        *,
        kode: str,
        horizon: str = "need_7d",
        fetched_at: str = FETCHED_AT,
    ) -> int:
        path = self.paths.root / f"sadd_{(kode or 'all')}_{horizon}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")
        fixture_store = IntegrationStore(self.paths, registry=self.registry)
        patcher = mock.patch.object(source_cli, "_make_store", lambda args: fixture_store)
        patcher.start()
        self.addCleanup(patcher.stop)
        ns = argparse.Namespace(
            store=str(self.paths.root),
            payload=str(path),
            horizon=horizon,
            fetched_at=fetched_at,
            disaster_type="Banjir",
            kode_wilayah="",
            sheet="",
            cadence="",
            estimasi_only=False,
            version="v1",
            require_registry=True,
            publish=True,
            allow_overwrite=False,
        )
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = source_cli.cmd_needs(ns)
        self._last_output = out.getvalue() + err.getvalue()
        return code

    def import_needs(self, payload: dict, **kwargs) -> None:
        code = self.run_raw_needs(payload, **kwargs)
        self.assertEqual(code, 0, self._last_output)

    def import_population(self, rows: list[dict]) -> None:
        batch = self.store.stage_rows(
            "fact_population",
            rows,
            source="worldpop",
            provenance=dict(POP_DOC_PROVENANCE),
        )
        spec = get_spec("fact_population")
        result = self.store.validate_batch(batch, spec)
        self.assertTrue(result.publishable, result.errors + result.provenance_errors)
        self.store.publish_batch(batch, spec, result)

    def publish_population(self, adm4: str, *, year: int = 2025, value: float = 300.0) -> None:
        row = {
            "adm4": adm4,
            "year": year,
            "value": value,
            "source": "worldpop",
            "unit": "people",
            **POP_ROW_PROVENANCE,
        }
        self.import_population([row])

    def stub_inference(
        self, table: dict[str, float], *, loaded: bool = True, require_supported: bool = True
    ):
        """Replace the artefact-facing primitives with a deterministic table.

        The real ``_infer`` calls the Keras artefact and ``model_capability``
        reads its output shape; both are replaced so the test exercises the
        binding (village -> item -> prediction), not the weights.
        ``require_supported`` mirrors the 17-column head: with it off, the stub
        stands in for an artefact able to emit the village's own items.
        """
        from services.itemized_logistics import CALC_ITEMS
        calls: list[region_prediction.Inputs] = []

        def fake(inputs):
            calls.append(inputs)
            return dict(table)

        columns = (
            [name for name, _ in CALC_ITEMS] if require_supported else sorted(table)
        ) if loaded else []
        if require_supported:
            table = {name: value for name, value in table.items() if name in columns}
        capability = {
            "artifact": region_prediction.ARTIFACT,
            "artifact_present": loaded,
            "loaded": loaded,
            "model_id": "itemized_logistics_dl",
            "input_dim": 7 if loaded else None,
            "output_item_codes": columns,
            "reason": "" if loaded else "model artefact not loaded",
        }
        for name, value in (
            ("_infer", fake),
            ("_load", lambda: object() if loaded else None),
            ("model_capability", lambda: dict(capability)),
        ):
            patcher = mock.patch.object(region_prediction, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        return calls

    def ledgers(
        self,
        *,
        affected_kk: float | None = None,
        damage: float | None = None,
        event_id: str = "EV-1",
        adm4: str = ADM4_A,
    ):
        """Adopted impact / verified-damage ledgers for the village under test.

        Phase 2AA: the prediction's affected-KK and damaged-building inputs come
        from evidence ledgers, never from SADD or Dukcapil totals. ``None``
        supplies no record, so that input is ``unavailable``.
        """
        from integration.impact import ImpactLedger, VerifiedDamageLedger

        impact_rows = []
        if affected_kk is not None:
            impact_rows.append(
                {
                    "adm4": adm4 if adm4.startswith("ID") else "ID" + adm4,
                    "measure_kind": "affected_households",
                    "evidence_class": "affected_impact",
                    "value": affected_kk,
                    "unit": "kk",
                    "source": "bnpb_dibi",
                    "disaster_event_id": event_id,
                    "reporting_date": "2025-03-01",
                    "observation_period": "2025-02-25/2025-03-01",
                    "record_id": "REC-1",
                }
            )
        verified_rows = []
        if damage is not None:
            verified_rows.append(
                {
                    "adm4": adm4 if adm4.startswith("ID") else "ID" + adm4,
                    "measure_kind": "verified_damage",
                    "damaged_buildings": damage,
                    "unit": "buildings",
                    "source": "field_survey",
                    "verified_by": "BPBD",
                    "observed_at": "2025-03-02",
                    "damage_geometry": "POINT(97.1 3.2)",
                    "event_id": event_id,
                }
            )
        return {
            "impact": ImpactLedger.from_rows(impact_rows, self.registry),
            "verified_damage": VerifiedDamageLedger.from_rows(verified_rows, self.registry),
        }

# ---------------------------------------------------------------------------
# catalog
# ---------------------------------------------------------------------------

class DynamicCatalogTest(Phase2YCase):
    def test_catalog_follows_published_items(self):
        """Two villages publish different items; the view carries each one's own set."""
        self.import_needs(
            saddle_payload(
                VILLAGE_A,
                [
                    {**BERAS, "base": 10},
                    {**SELIMUT, "base": 5},
                ],
            ),
            kode=VILLAGE_A,
        )
        self.import_needs(
            saddle_payload(
                VILLAGE_B,
                [
                    {**BERAS, "base": 12},
                    {**AIR_MINUM, "base": 30},
                ],
            ),
            kode=VILLAGE_B,
        )

        a = region_allocation.build_allocation(self.store, ADM4_A)
        b = region_allocation.build_allocation(self.store, ADM4_B)

        a_codes = {i["identity"]["item_code"] for i in a["items"]}
        b_codes = {i["identity"]["item_code"] for i in b["items"]}
        self.assertIn("beras_kg", a_codes)
        self.assertIn("selimut_lembar", a_codes)
        self.assertNotIn("air_minum_liter", a_codes)
        self.assertEqual(b_codes, {"beras_kg", "air_minum_liter"})

    def test_non_model_commodity_appears_without_code_change(self):
        """``selimut_lembar`` is outside ``CALC_ITEMS`` yet the catalog lists it."""
        from services.itemized_logistics import TARGET_COLUMNS

        self.assertNotIn("selimut_lembar", TARGET_COLUMNS)
        self.import_needs(
            saddle_payload(VILLAGE_A, [{**SELIMUT, "base": 5}]),
            kode=VILLAGE_A,
        )
        allocation = region_allocation.build_allocation(self.store, ADM4_A)
        self.assertEqual(allocation["items_total"], 1)
        item = allocation["items"][0]
        self.assertEqual(item["identity"]["item_code"], "selimut_lembar")
        self.assertEqual(item["identity"]["unit"], "Lembar")
        # Default horizon is need_7d, so the body's 7-day figure is published.
        self.assertEqual(item["estimasi"]["value"], 35.0)

    def test_catalog_is_published_needs_not_calc_items(self):
        """The view's items come from ``fact_needs``; it holds a non-model code."""
        from services.itemized_logistics import TARGET_COLUMNS

        self.import_needs(
            saddle_payload(
                VILLAGE_A,
                [{**BERAS, "base": 10}, {**AIR_MINUM, "base": 40}],
            ),
            kode=VILLAGE_A,
        )
        allocation = region_allocation.build_allocation(self.store, ADM4_A)
        codes = {i["identity"]["item_code"] for i in allocation["items"]}
        self.assertTrue(codes - set(TARGET_COLUMNS))
        self.assertIn("air_minum_liter", codes)


# ---------------------------------------------------------------------------
# values
# ---------------------------------------------------------------------------
class ValueFidelityTest(Phase2YCase):
    def test_published_zero_stays_zero(self):
        """A real 0 in the SADD body is published as 0, never dropped or nulled."""
        self.import_needs(
            saddle_payload(
                VILLAGE_A,
                [
                    {
                        **BERAS,
                        "base": 10,
                        "values": {"need_1d": 0.0, "need_7d": 0.0},
                    }
                ],
            ),
            kode=VILLAGE_A,
            horizon="need_1d",
        )
        allocation = region_allocation.build_allocation(self.store, ADM4_A)
        estimasi = allocation["items"][0]["estimasi"]
        self.assertEqual(estimasi["value"], 0.0)
        self.assertEqual(estimasi["status"], "available")

    def test_real_data_section_is_its_own_category(self):
        """``bencana`` lands in ``data_real``, separate from ``estimasi``."""
        self.import_needs(
            saddle_payload(
                VILLAGE_A,
                [{**BERAS, "base": 10, "values": {"need_1d": 10, "need_7d": 10}}],
                bencana_values=[("Beras (Kg)", "Kg", 4)],
            ),
            kode=VILLAGE_A,
        )
        allocation = region_allocation.build_allocation(self.store, ADM4_A)
        item = allocation["items"][0]
        self.assertEqual(item["estimasi"]["value"], 10.0)
        self.assertEqual(item["data_real"]["value"], 4.0)
        self.assertEqual(item["data_real"]["measure_kind"], "reported_need")

    def test_absent_value_is_skipped_not_zeroed(self):
        """A ``null`` horizon is skipped for that horizon only, never zeroed."""
        payload = saddle_payload(
            VILLAGE_A,
            [
                {
                    **BERAS,
                    "base": 10,
                    "values": {"need_1d": 10, "need_7d": None},
                }
            ],
        )
        # need_1d is published: its row exists.
        self.import_needs(payload, kode=VILLAGE_A, horizon="need_1d")
        after_first = region_allocation.build_allocation(self.store, ADM4_A)
        self.assertEqual(after_first["items_total"], 1)
        self.assertEqual(after_first["items"][0]["estimasi"]["value"], 10.0)

        # need_7d is null: the importer skips it, so the store is untouched.
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertNotEqual(self.run_raw_needs(payload, kode=VILLAGE_A, horizon="need_7d"), 0)
        after_second = region_allocation.build_allocation(self.store, ADM4_A)
        self.assertEqual(after_second["items_total"], 1)
        horizons = {i["identity"]["horizon"] for i in after_second["items"]}
        self.assertEqual(horizons, {"need_1d"})

    def test_conflicting_duplicate_values_collapse_to_ambiguous(self):
        """Two rows, same identity, different values -> no scalar."""
        base = {"category_code": "beras", "subgroup_code": "umum", "horizon": "need_7d"}
        rows = [
            {**base, "value": 10.0},
            {**base, "value": 12.0},
        ]
        collapsed = region_allocation._collapsed(rows)
        self.assertEqual(len(collapsed), 1)
        record = collapsed[0]
        self.assertEqual(record["status"], "ambiguous")
        self.assertIsNone(record["value"])
        self.assertEqual(record["published_values"], [10.0, 12.0])

    def test_matching_duplicates_collapse_to_one_value(self):
        base = {"category_code": "beras", "subgroup_code": "umum", "horizon": "need_7d"}
        collapsed = region_allocation._collapsed(
            [{**base, "value": 10.0}, {**base, "value": 10.0}]
        )
        self.assertEqual(len(collapsed), 1)
        self.assertEqual(collapsed[0]["value"], 10.0)
        self.assertEqual(collapsed[0]["rows"], 2)

    def test_distinct_horizons_are_separate_records(self):
        """1-day and 7-day rows are two records, never summed into one."""
        self.import_needs(
            saddle_payload(
                VILLAGE_A,
                [{**BERAS, "base": 10, "values": {"need_1d": 10, "need_7d": 70}}],
            ),
            kode=VILLAGE_A,
            horizon="need_1d",
            fetched_at="2026-11-30T00:00:00Z",
        )
        self.import_needs(
            saddle_payload(
                VILLAGE_A,
                [{**BERAS, "base": 10, "values": {"need_1d": 10, "need_7d": 70}}],
            ),
            kode=VILLAGE_A,
            horizon="need_7d",
            fetched_at="2026-11-30T00:00:01Z",
        )
        allocation = region_allocation.build_allocation(self.store, ADM4_A)
        horizons = {i["identity"]["horizon"]: i["estimasi"]["value"] for i in allocation["items"]}
        self.assertEqual(horizons, {"need_1d": 10.0, "need_7d": 70.0})


# ---------------------------------------------------------------------------
# prediction
# ---------------------------------------------------------------------------
class PredictionBindingTest(Phase2YCase):
    def test_prediction_bound_to_village_and_item(self):
        self.import_needs(
            saddle_payload(VILLAGE_A, [{**BERAS, "base": 10}]),
            kode=VILLAGE_A,
        )
        self.publish_population(ADM4_A, value=300.0)
        calls = self.stub_inference({"beras_kg": 987.0})
        allocation = region_allocation.build_allocation(
            self.store, ADM4_A, **self.ledgers(affected_kk=10.0, damage=50.0)
        )

        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].total_population, 300.0)
        item = allocation["items"][0]
        prediction = item["prediction"]
        self.assertEqual(prediction["status"], region_prediction.AVAILABLE, prediction["reason"])
        self.assertEqual(prediction["admin_code"], ADM4_A)
        self.assertEqual(prediction["item_code"], "beras_kg")
        self.assertEqual(prediction["status"], region_prediction.AVAILABLE)
        # The prediction is the model's number, not the SADD value (10 vs 70).
        self.assertNotEqual(prediction["predicted_quantity"], 10.0)
        # need_7d asked for a 7-day figure; 987/day over 7 days.
        self.assertAlmostEqual(prediction["predicted_quantity"], 987.0 * 7 / 10)
        self.assertEqual(prediction["conversion_rule"], region_prediction.CONVERSION_RULE)

    def test_two_villages_get_different_predictions(self):
        """Same stub table, different villages: each view binds its own prediction."""
        for kode, adm4, base in ((VILLAGE_A, ADM4_A, 10), (VILLAGE_B, ADM4_B, 20)):
            self.import_needs(
                saddle_payload(kode, [{**BERAS, "base": base}]),
                kode=kode,
            )
            self.publish_population(adm4, value=3000.0 + base)
        self.stub_inference({"beras_kg": 500.0})

        a = region_allocation.build_allocation(
            self.store, ADM4_A, **self.ledgers(affected_kk=10.0, damage=50.0)
        )
        b = region_allocation.build_allocation(
            self.store, ADM4_B, **self.ledgers(affected_kk=10.0, damage=50.0, adm4=ADM4_B)
        )
        self.assertEqual(a["items"][0]["prediction"]["admin_code"], ADM4_A)
        self.assertEqual(b["items"][0]["prediction"]["admin_code"], ADM4_B)

    def test_unsupported_commodity_is_prediction_unavailable(self):
        self.import_needs(
            saddle_payload(VILLAGE_A, [{**SELIMUT, "base": 5}]),
            kode=VILLAGE_A,
        )
        self.publish_population(ADM4_A)
        self.stub_inference({"beras_kg": 100.0})
        allocation = region_allocation.build_allocation(
            self.store, ADM4_A, **self.ledgers(affected_kk=10.0, damage=50.0)
        )
        prediction = allocation["items"][0]["prediction"]
        self.assertEqual(prediction["status"], region_prediction.UNAVAILABLE)
        self.assertIsNone(prediction["predicted_quantity"])
        self.assertTrue(prediction["reason"])
        self.assertEqual(allocation["predictions_available"], 0)
        self.assertEqual(allocation["predictions_unavailable"], 1)

    def test_unloadable_artefact_is_prediction_unavailable(self):
        """Empty capability (no artefact) yields unavailable, not a copied value."""
        self.import_needs(
            saddle_payload(VILLAGE_A, [{**BERAS, "base": 10}]),
            kode=VILLAGE_A,
        )
        self.publish_population(ADM4_A)
        # No _infer stub: the real path runs and the artefact is absent.
        with mock.patch.object(region_prediction, "ARTIFACT", "__missing__.h5"):
            region_prediction.reload()
            self.addCleanup(region_prediction.reload)
            allocation = region_allocation.build_allocation(
                self.store, ADM4_A, **self.ledgers(affected_kk=10.0, damage=50.0)
            )

        prediction = allocation["items"][0]["prediction"]
        self.assertEqual(prediction["status"], region_prediction.UNAVAILABLE)
        self.assertIsNone(prediction["predicted_quantity"])
        self.assertIn("artefact", prediction["reason"].lower())

    def test_out_of_training_support_is_prediction_unavailable(self):
        """A village larger than any training row is refused, not extrapolated."""
        self.import_needs(
            saddle_payload(VILLAGE_A, [{**BERAS, "base": 300}]),
            kode=VILLAGE_A,
        )
        # 240 households is the largest the trainer ever saw; 300 is not.
        self.publish_population(ADM4_A, value=300.0)
        calls = self.stub_inference({"beras_kg": 987.0})
        allocation = region_allocation.build_allocation(
            self.store, ADM4_A, **self.ledgers(affected_kk=300.0, damage=300.0)
        )

        self.assertEqual(calls, [])
        prediction = allocation["items"][0]["prediction"]
        self.assertEqual(prediction["status"], region_prediction.UNAVAILABLE)
        self.assertIsNone(prediction["predicted_quantity"])
        self.assertIn("affected_kk", prediction["reason"])
        support = allocation["input_support"]
        self.assertFalse(support["ok"])
        self.assertEqual(
            {v["field"] for v in support["violations"]}, {"damage_count", "affected_kk"}
        )
        self.assertEqual(allocation["predictions_available"], 0)

    def test_in_support_village_is_predicted(self):
        """Just inside the envelope the model still answers."""
        self.import_needs(
            saddle_payload(VILLAGE_A, [{**BERAS, "base": 200}]),
            kode=VILLAGE_A,
        )
        self.publish_population(ADM4_A, value=800.0)
        self.stub_inference({"beras_kg": 987.0})
        allocation = region_allocation.build_allocation(
            self.store, ADM4_A, **self.ledgers(affected_kk=200.0, damage=200.0)
        )

        self.assertTrue(allocation["input_support"]["ok"])
        self.assertEqual(allocation["predictions_available"], 1)

    def test_missing_population_blocks_prediction(self):
        self.import_needs(
            saddle_payload(VILLAGE_A, [{**BERAS, "base": 10}]),
            kode=VILLAGE_A,
        )
        # No fact_population published at all.
        calls = self.stub_inference({"beras_kg": 100.0})
        allocation = region_allocation.build_allocation(self.store, ADM4_A)
        self.assertEqual(calls, [])
        prediction = allocation["items"][0]["prediction"]
        self.assertEqual(prediction["status"], region_prediction.UNAVAILABLE)
        self.assertTrue(allocation["inputs_reason"])


# ---------------------------------------------------------------------------
# isolation
# ---------------------------------------------------------------------------
class IsolationTest(Phase2YCase):
    def test_no_cross_village_leakage(self):
        self.import_needs(
            saddle_payload(VILLAGE_A, [{**BERAS, "base": 10}, {**SELIMUT, "base": 5}]),
            kode=VILLAGE_A,
        )
        self.import_needs(
            saddle_payload(VILLAGE_B, [{**AIR_MINUM, "base": 30}]),
            kode=VILLAGE_B,
        )
        b = region_allocation.build_allocation(self.store, ADM4_B)
        codes = {i["identity"]["item_code"] for i in b["items"]}
        self.assertEqual(codes, {"air_minum_liter"})
        self.assertNotIn("beras_kg", codes)
        self.assertNotIn("selimut_lembar", codes)


    def test_summary_counts_published_villages(self):
        self.import_needs(saddle_payload(VILLAGE_A, [{**BERAS, "base": 10}]), kode=VILLAGE_A)
        self.import_needs(saddle_payload(VILLAGE_B, [{**AIR_MINUM, "base": 30}]), kode=VILLAGE_B)
        summary = region_allocation.allocation_summary(self.store)
        self.assertGreaterEqual(summary["villages_total"], 2)


if __name__ == "__main__":
    unittest.main()

# ---------------------------------------------------------------------------
# phase 2AA: semantic integrity of the five inputs
# ---------------------------------------------------------------------------
class Phase2AASemanticsTest(Phase2YCase):
    """Total Dukcapil KK, affected KK, damage, SADD baseline and population are
    five distinct quantities. Each test pins one way they could be conflated."""

    def publish_households(self, adm4: str, value: float, *, period: str = "2024", semester: str = "2") -> None:
        from integration.sources import get_spec

        batch = self.store.stage_rows(
            "fact_households",
            [
                {
                    "adm4": adm4,
                    "period": period,
                    "semester": semester,
                    "value": value,
                    "source": "dukcapil",
                    "unit": "kk",
                }
            ],
            source="dukcapil",
            provenance={"dataset_version": "DUKCAPIL-2024-S2", "importer": "phase2aa-test"},
        )
        spec = get_spec("fact_households")
        result = self.store.validate_batch(batch, spec)
        self.assertTrue(result.publishable, result.errors + result.provenance_errors)
        self.store.publish_batch(batch, spec, result)

    def test_dukcapil_total_is_not_the_affected_count(self):
        """A 400-KK village with a 20-KK impact record predicts on 20, not 400."""
        self.import_needs(saddle_payload(VILLAGE_A, [{**BERAS, "base": 50}]), kode=VILLAGE_A)
        self.publish_population(ADM4_A, value=300.0)
        self.publish_households(ADM4_A, 400)
        calls = self.stub_inference({"beras_kg": 987.0})
        allocation = region_allocation.build_allocation(
            self.store, ADM4_A, **self.ledgers(affected_kk=20.0, damage=30.0)
        )

        self.assertEqual(allocation["dukcapil"]["total_households"], 400.0)
        self.assertEqual(allocation["dukcapil"]["status"], "published")
        self.assertEqual(allocation["inputs_basis"]["affected_households"]["value"], 20.0)
        self.assertEqual(calls[0].affected_households, 20.0)
        self.assertEqual(calls[0].damage_count, 30.0)
        # Administrative total is echoed, never an input.
        self.assertNotIn("total_households", calls[0].as_dict())

    def test_total_kk_absent_is_null_not_zero(self):
        self.import_needs(saddle_payload(VILLAGE_A, [{**BERAS, "base": 10}]), kode=VILLAGE_A)
        allocation = region_allocation.build_allocation(self.store, ADM4_A, **self.ledgers())
        self.assertIsNone(allocation["dukcapil"]["total_households"])
        self.assertEqual(allocation["dukcapil"]["status"], "unavailable")

    def test_published_zero_total_kk_stays_zero(self):
        self.import_needs(saddle_payload(VILLAGE_A, [{**BERAS, "base": 10}]), kode=VILLAGE_A)
        self.publish_households(ADM4_A, 0)
        allocation = region_allocation.build_allocation(self.store, ADM4_A, **self.ledgers())
        self.assertEqual(allocation["dukcapil"]["total_households"], 0.0)
        self.assertEqual(allocation["dukcapil"]["status"], "published")

    def test_missing_damage_never_becomes_households(self):
        """No verified damage: prediction is withheld, damage stays null."""
        self.import_needs(saddle_payload(VILLAGE_A, [{**BERAS, "base": 10}]), kode=VILLAGE_A)
        self.publish_population(ADM4_A, value=300.0)
        self.publish_households(ADM4_A, 120)
        calls = self.stub_inference({"beras_kg": 987.0})
        allocation = region_allocation.build_allocation(
            self.store, ADM4_A, **self.ledgers(affected_kk=20.0)
        )

        self.assertEqual(calls, [])
        self.assertIsNone(allocation["inputs_basis"]["damage_count"]["value"])
        self.assertEqual(allocation["items"][0]["prediction"]["status"], region_prediction.UNAVAILABLE)
        self.assertIn("damaged buildings", allocation["inputs_reason"])

    def test_missing_affected_kk_never_becomes_dukcapil_total(self):
        self.import_needs(saddle_payload(VILLAGE_A, [{**BERAS, "base": 10}]), kode=VILLAGE_A)
        self.publish_population(ADM4_A, value=300.0)
        self.publish_households(ADM4_A, 120)
        calls = self.stub_inference({"beras_kg": 987.0})
        allocation = region_allocation.build_allocation(
            self.store, ADM4_A, **self.ledgers(damage=50.0)
        )

        self.assertEqual(calls, [])
        self.assertIsNone(allocation["inputs_basis"]["affected_households"]["value"])
        self.assertIn("affected households", allocation["inputs_reason"])

    def test_sadd_baseline_is_affected_people(self):
        """The SADD baseline is reported as jiwa, never converted into KK."""
        self.import_needs(saddle_payload(VILLAGE_A, [{**BERAS, "base": 87}]), kode=VILLAGE_A)
        self.publish_population(ADM4_A, value=300.0)
        self.publish_households(ADM4_A, 40)
        allocation = region_allocation.build_allocation(
            self.store, ADM4_A, **self.ledgers(affected_kk=12.0, damage=25.0)
        )

        people = allocation["inputs_basis"]["affected_people"]
        self.assertEqual(people["value"], 87.0)
        self.assertEqual(people["measure"], "people")
        self.assertEqual(allocation["inputs_basis"]["affected_households"]["value"], 12.0)

    def test_item_carries_period_and_availability(self):
        self.import_needs(
            saddle_payload(VILLAGE_A, [{**BERAS, "base": 10}]),
            kode=VILLAGE_A,
            horizon="need_7d",
        )
        allocation = region_allocation.build_allocation(self.store, ADM4_A, **self.ledgers())
        item = allocation["items"][0]
        self.assertEqual(item["period"]["horizon"], "need_7d")
        self.assertEqual(item["period"]["label"], "7 hari")
        availability = item["availability"]
        self.assertEqual(availability["estimasi"]["status"], "available")
        self.assertEqual(availability["data_real"]["status"], "unavailable")
        self.assertEqual(availability["prediction"]["status"], "unavailable")

    def test_sadd_numbers_are_not_overwritten_by_prediction(self):
        self.import_needs(
            saddle_payload(
                VILLAGE_A,
                [{**BERAS, "base": 10}],
                bencana_values=[("Beras (Kg)", "Kg", 4)],
            ),
            kode=VILLAGE_A,
        )
        self.publish_population(ADM4_A, value=300.0)
        self.stub_inference({"beras_kg": 987.0})
        allocation = region_allocation.build_allocation(
            self.store, ADM4_A, **self.ledgers(affected_kk=10.0, damage=50.0)
        )
        item = allocation["items"][0]
        self.assertEqual(item["estimasi"]["value"], 70.0)
        self.assertEqual(item["data_real"]["value"], 4.0)
        self.assertNotEqual(item["prediction"]["predicted_quantity"], 70.0)
        self.assertNotEqual(item["prediction"]["predicted_quantity"], 4.0)
