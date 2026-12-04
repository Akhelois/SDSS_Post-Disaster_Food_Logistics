"""Phase 2b C8 integrated-analytical-view tests.

Synthetic data only: an isolated temporary store and an in-memory desa
registry. No project file, network call, model or live service is touched.

The point of every case is that the derived view refuses to:
* join on anything but a verified ``ADM4_PCODE``,
* pick one value when a code is ambiguous,
* sum across reference periods, or
* turn KK into population, missing data into zero, or a null SADD horizon
  into a computed need.
"""

from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from integration import integrated  # noqa: E402
from integration.paths import StorePaths  # noqa: E402
from integration.registry import DesaRecord, DesaRegistry  # noqa: E402
from integration.sources import get_spec  # noqa: E402
from integration.store import IntegrationStore  # noqa: E402

# Two desa the registry knows, plus one code it does not.
KNOWN = ("ID1103040015", "ID1103040013")  # Kluet Utara: the crosswalk's names
UNKNOWN = "ID1101029999"
ALL_CODES = KNOWN + (UNKNOWN,)

#: The Kemendagri code each BPS village is proven from, and the village's own
#: name, so a fixture row can state the crosswalk proof it is published under.
NEXT_KODE = {"ID1103040015": "1101022001", "ID1103040013": "1101022002"}
DESA_NAME = {"ID1103040015": "Fajar Harapan", "ID1103040013": "Krueng Batee"}


def _records() -> list[DesaRecord]:
    # ``UNKNOWN`` is deliberately absent from the registry, so a code it does
    # not know can never reach the published view.
    return [
        DesaRecord(c, c[:7], c[:6], c[:4], "ID", f"Desa {i}", "Kec", "Kab", "Aceh")
        for i, c in enumerate(KNOWN)
    ]


class C8Case(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="c8-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.paths = StorePaths.at(self.root / "store").ensure()
        self.registry = DesaRegistry(_records())
        self.store = IntegrationStore(self.paths, registry=self.registry)

    # -- helpers ---------------------------------------------------------
    def publish(self, dataset: str, rows, source: str, provenance=None):
        prov = {
            "dataset_version": "TEST-V1",
            "importer": "c8-test",
            "unit": get_spec(dataset).expected_unit or "",
            **(provenance or {}),
        }
        batch = self.store.stage_rows(dataset, rows, source=source, provenance=prov)
        result = self.store.validate_batch(batch, get_spec(dataset))
        run = self.store.publish_batch(batch, get_spec(dataset), result, allow_empty=True)
        return batch, result, run

    def pop_row(self, code, year="2020", value=1000):
        return {
            "adm4": code,
            "source": "worldpop",
            "unit": "people",
            "value": value,
            "year": int(year),
            "population_status": "estimated",
            "release": "R2024A_100m",
            "retrieved_at_utc": "2026-01-01T00:00:00+00:00",
            "endpoint": "https://api.worldpop.org/v3/batch",
            "response_sha256": "a" * 64,
            "geometry_sha256": "b" * 64,
            "boundary_vintage": "validOn 2024-01-01",
        }

    def hh_row(self, code, period="2020", value=200, semester="NA"):
        return {
            "adm4": code,
            "source": "dukcapil",
            "unit": "kk",
            "value": value,
            "period": period,
            "semester": semester,
        }

    def need_row(self, code, category="air_minum", value=100.0, horizon="need_7d", days=7):
        # A published SADD row must name its response section, the export it
        # came from and the crosswalk link that proves its village (Phase 2T
        # row contract), so the fixture carries all three. The proof spells out
        # the Kemendagri code's four levels and the BPS village's.
        desa = DESA_NAME[code]
        return {
            "adm4": code,
            "kode_wilayah": NEXT_KODE[code],
            "source": "inalogpal_sadd",
            "unit": "calc_unit",
            "value": value,
            "disaster_type": "Banjir",
            "category_code": category,
            "subgroup_code": "umum",
            "item_label": category.replace("_", " ").title(),
            "section": "estimasi",
            "fetched_at": "2026-11-20T10:00:00+07:00",
            "horizon": horizon,
            "horizon_days": days,
            "calc_unit": "daily",
            "measure_kind": "calculator_estimate",
            "source_payload_sha256": "c" * 64,
            "identity_evidence": (
                f"kemendagri {desa.upper()}/KLUET UTARA/ACEH SELATAN/ACEH "
                f"== bps {desa.upper()}/KLUET UTARA/ACEH SELATAN/ACEH"
            ),
            "baseline": 765,
        }

    # -- scenarios -------------------------------------------------------
    def test_empty_store_yields_empty_view(self):
        result = integrated.build_integrated(self.store)
        self.assertEqual(result.records, [])
        self.assertEqual(result.needs_records, [])
        self.assertEqual(result.report["village_codes"], 0)
        self.assertFalse(result.report["sources"]["fact_population"]["published"])

    def test_full_join_on_adm4(self):
        self.publish("fact_population", [self.pop_row(c) for c in KNOWN], "worldpop")
        self.publish("fact_households", [self.hh_row(c) for c in KNOWN], "dukcapil")
        result = integrated.build_integrated(self.store)
        self.assertEqual(len(result.records), 2)
        for row in result.records:
            self.assertEqual(row["join_status"], "population+households")
            self.assertEqual(row["temporal_status"], "compatible")
            self.assertEqual(row["population_value"], 1000)
            self.assertEqual(row["households_value"], 200)

    def test_missing_population_keeps_households_only(self):
        self.publish("fact_households", [self.hh_row(KNOWN[0])], "dukcapil")
        result = integrated.build_integrated(self.store)
        row = result.records[0]
        self.assertEqual(row["join_status"], "households")
        self.assertEqual(row["population_value"], "")
        self.assertEqual(row["temporal_status"], "single_source")

    def test_missing_households_keeps_population_only(self):
        self.publish("fact_population", [self.pop_row(KNOWN[0])], "worldpop")
        result = integrated.build_integrated(self.store)
        self.assertEqual(result.records[0]["join_status"], "population")
        self.assertEqual(result.records[0]["households_value"], "")

    def test_needs_only_village_absent_from_admin_view(self):
        self.publish("fact_needs", [self.need_row(KNOWN[0])], "inalogpal_sadd")
        result = integrated.build_integrated(self.store)
        # No scalar source for this code -> no admin row, but a needs row exists.
        self.assertEqual(result.records, [])
        self.assertEqual(len(result.needs_records), 1)
        self.assertEqual(result.needs_records[0]["context_status"], "needs_only")

    def test_needs_carry_population_and_hh_context(self):
        self.publish("fact_population", [self.pop_row(KNOWN[0], year="2020")], "worldpop")
        self.publish("fact_households", [self.hh_row(KNOWN[0], period="2020")], "dukcapil")
        self.publish("fact_needs", [self.need_row(KNOWN[0])], "inalogpal_sadd")
        result = integrated.build_integrated(self.store)
        self.assertEqual(result.records[0]["needs_rows"], 1)
        need = result.needs_records[0]
        self.assertEqual(need["context_status"], "population+households")
        self.assertEqual(need["population_value"], 1000)
        self.assertEqual(need["households_value"], 200)
        self.assertEqual(need["measure_kind"], "calculator_estimate")

    def test_unknown_code_is_kept_but_without_identity(self):
        self.publish("fact_population", [self.pop_row(UNKNOWN)], "worldpop")
        result = integrated.build_integrated(self.store)
        # Unknown-to-registry codes cannot be published at all (validation
        # rejects them), so the published view never contains one.
        self.assertEqual(result.records, [])
        self.assertEqual(result.report["sources"]["fact_population"]["adm4_rows"], 0)

    def test_coarse_granularity_is_dropped_not_attributed(self):
        # The registered villages' own kabupaten code: coarse enough to have no
        # adm4, but still tied to a boundary record the registry knows.
        row = self.pop_row("ID1103")
        row["adm2"] = "ID1103"
        del row["adm4"]
        self.publish("fact_population", [row], "worldpop")
        result = integrated.build_integrated(self.store)
        self.assertEqual(result.records, [])
        self.assertEqual(
            result.report["exclusions"]["fact_population"]["coarse_only_dropped"], 1
        )

    def test_duplicate_periods_excluded_not_summed(self):
        rows = [self.pop_row(KNOWN[0], year="2020"), self.pop_row(KNOWN[0], year="2021")]
        self.publish("fact_population", rows, "worldpop")
        result = integrated.build_integrated(self.store)
        self.assertEqual(result.records, [])
        self.assertEqual(
            result.report["exclusions"]["fact_population"]["multiple_periods"], 1
        )

    def test_differing_periods_flagged(self):
        self.publish("fact_population", [self.pop_row(KNOWN[0], year="2020")], "worldpop")
        self.publish("fact_households", [self.hh_row(KNOWN[0], period="2023")], "dukcapil")
        result = integrated.build_integrated(self.store)
        self.assertEqual(result.records[0]["temporal_status"], "differing_periods")

    def test_households_periods_never_summed(self):
        rows = [self.hh_row(KNOWN[0], period="2020"), self.hh_row(KNOWN[0], period="2023")]
        self.publish("fact_households", rows, "dukcapil")
        result = integrated.build_integrated(self.store)
        self.assertEqual(result.records, [])
        self.assertEqual(
            result.report["exclusions"]["fact_households"]["multiple_periods"], 1
        )

    def test_null_horizon_need_not_emitted(self):
        row = self.need_row(KNOWN[0], horizon="need_event", days=None)
        row["horizon_days"] = None
        self.publish("fact_needs", [row], "inalogpal_sadd")
        result = integrated.build_integrated(self.store)
        # The row is published (value exists) but horizon_days is honestly null.
        self.assertEqual(result.needs_records[0]["horizon_days"], "")

    def test_unpublished_needs_do_not_block_scalar_join(self):
        self.publish("fact_population", [self.pop_row(KNOWN[0])], "worldpop")
        result = integrated.build_integrated(self.store)
        self.assertFalse(result.report["sources"]["fact_needs"]["published"])
        self.assertEqual(result.records[0]["needs_rows"], 0)

    def test_export_is_byte_identical_and_hashed(self):
        self.publish("fact_population", [self.pop_row(c) for c in KNOWN], "worldpop")
        self.publish("fact_households", [self.hh_row(c) for c in KNOWN], "dukcapil")
        self.publish("fact_needs", [self.need_row(KNOWN[0])], "inalogpal_sadd")
        out1 = self.root / "a.csv"
        out2 = self.root / "b.csv"
        s1 = integrated.export_integrated(self.store, out1)
        s2 = integrated.export_integrated(self.store, out2)
        self.assertEqual(out1.read_bytes(), out2.read_bytes())
        self.assertEqual(s1["admin"]["csv_sha256"], s2["admin"]["csv_sha256"])
        # Sidecar exists and records the source payload hashes.
        side = json.loads((self.root / "a.csv.meta.json").read_text(encoding="utf-8"))
        self.assertEqual(side["view"], "integrated_admin")
        self.assertIn("fact_population", side["sources"])

    def test_export_needs_view_deterministic(self):
        self.publish("fact_needs", [self.need_row(KNOWN[0])], "inalogpal_sadd")
        a = self.root / "n1.csv"
        b = self.root / "n2.csv"
        integrated.export_integrated(self.store, self.root / "x.csv", needs_destination=a)
        integrated.export_integrated(self.store, self.root / "y.csv", needs_destination=b)
        self.assertEqual(a.read_bytes(), b.read_bytes())
        header = next(csv.reader(a.read_text(encoding="utf-8").splitlines()))
        self.assertEqual(header, list(integrated.NEEDS_COLUMNS))

    def test_quality_report_reports_unpublished(self):
        report = integrated.quality_report(self.store)
        self.assertFalse(report["datasets"]["fact_population"]["published"])
        self.assertFalse(report["datasets"]["fact_households"]["published"])
        self.assertFalse(report["datasets"]["fact_needs"]["published"])

    def test_quality_report_counts_and_units(self):
        self.publish("fact_population", [self.pop_row(KNOWN[0])], "worldpop")
        self.publish("fact_households", [self.hh_row(KNOWN[0])], "dukcapil")
        report = integrated.quality_report(self.store)
        self.assertEqual(report["datasets"]["fact_population"]["units"], ["people"])
        self.assertEqual(report["datasets"]["fact_households"]["units"], ["kk"])

    def test_admin_columns_are_stable(self):
        self.publish("fact_population", [self.pop_row(KNOWN[0])], "worldpop")
        out = self.root / "cols.csv"
        integrated.export_integrated(self.store, out)
        header = next(csv.reader(out.read_text(encoding="utf-8").splitlines()))
        self.assertEqual(header, list(integrated.ADMIN_COLUMNS))

    def test_period_selection_resolves_ambiguity(self):
        self.publish(
            "fact_households",
            [
                self.hh_row(KNOWN[0], period="2020", value=100),
                self.hh_row(KNOWN[0], period="2023", value=150),
            ],
            "dukcapil",
        )
        self.assertEqual(integrated.build_integrated(self.store).records, [])
        chosen = integrated.build_integrated(self.store, households_period="2023")
        self.assertEqual(len(chosen.records), 1)
        self.assertEqual(chosen.records[0]["households_value"], 150)
        self.assertEqual(chosen.records[0]["households_period"], "2023")
        self.assertEqual(chosen.report["selected_periods"]["households_period"], "2023")

    def test_selected_period_absent_excludes_code(self):
        self.publish("fact_population", [self.pop_row(KNOWN[0], year="2020")], "worldpop")
        result = integrated.build_integrated(self.store, population_year="2019")
        self.assertEqual(result.records, [])

if __name__ == "__main__":
    unittest.main()
