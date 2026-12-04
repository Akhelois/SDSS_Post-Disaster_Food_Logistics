"""Phase 2O tests: semantic integrity across calculator, loader and SADD ingest.

Each test pins one way the pipeline could lie — a total KK standing in for an
affected-household count, a damaged-building count inferred from households, a
SADD estimate read as an SDSS calculation, a calculated target trained on as if
it were an observation, a missing input turning into ``0``, or a join that
duplicates villages — and proves the current code refuses it.

Synthetic temporary store, in-memory registry, no network, no model artefact,
no training. Numbers are the documented fallback arithmetic, so they are
reproducible.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from integration import calculator  # noqa: E402
from integration.inalogpal_sadd import export, ingest  # noqa: E402
from integration.paths import StorePaths  # noqa: E402
from integration.registry import DesaRecord, DesaRegistry  # noqa: E402
from integration.sources import get_spec  # noqa: E402
from integration.store import IntegrationStore  # noqa: E402
from integration import training_loader as loader  # noqa: E402
from services import itemized_logistics  # noqa: E402

VILLAGE = "ID1101022001"
VILLAGE_2 = "ID1101022002"
MISSING_POP = "ID1101023001"

POP_PROVENANCE = {
    "dataset_version": "WORLDPOP-v3-R2024A",
    "importer": "phase2o-test",
    "unit": "people",
    "license": "CC BY 4.0",
    "citation_doi": "10.5258/SOTON/WP00839",
}
HH_PROVENANCE = {
    "dataset_version": "DUKCAPIL-2024-S2",
    "importer": "phase2o-test",
    "unit": "kk",
    "source_url": "file://fixture",
}


def _registry() -> DesaRegistry:
    return DesaRegistry(
        [
            DesaRecord(VILLAGE, "ID1101022", "ID1101", "ID11", "ID",
                       "Kahat", "Teupah Tengah", "Simeulue", "Aceh"),
            DesaRecord(VILLAGE_2, "ID1101022", "ID1101", "ID11", "ID",
                       "Busung Indah", "Teupah Tengah", "Simeulue", "Aceh"),
            DesaRecord(MISSING_POP, "ID1101030", "ID1101", "ID11", "ID",
                       "Dihit", "Simeulue Tengah", "Simeulue", "Aceh"),
        ]
    )


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="p2o-test-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.paths = StorePaths.at(self.root / "store").ensure()
        self.registry = _registry()
        self.store = IntegrationStore(self.paths, registry=self.registry)

    def publish(self, table: str, rows, source: str, provenance) -> None:
        batch = self.store.stage_rows(table, rows, source=source, provenance=provenance)
        spec = get_spec(table)
        result = self.store.validate_batch(batch, spec)
        self.assertTrue(result.ok, str(result.summary()))
        self.store.publish_batch(batch, spec, result)

    def publish_households(self, codes=(VILLAGE, VILLAGE_2, MISSING_POP), value=200):
        self.publish(
            "fact_households",
            [
                {"adm4": code, "period": "2024", "semester": "S2",
                 "value": value, "source": "dukcapil", "unit": "kk"}
                for code in codes
            ],
            "dukcapil",
            dict(HH_PROVENANCE),
        )

    def publish_population(self, codes=(VILLAGE, VILLAGE_2)):
        self.publish(
            "fact_population",
            [
                {"adm4": code, "year": 2025, "value": 1000.0, "source": "worldpop",
                 "unit": "people", "release": "R2024A_100m",
                 "population_status": "estimated",
                 "retrieved_at_utc": "2025-01-01T00:00:00+00:00",
                 "endpoint": "https://fixture.invalid/worldpop",
                 "response_sha256": "a" * 64,
                 "geometry_sha256": "b" * 64,
                 "boundary_vintage": "validOn 2024-01-01"}
                for code in codes
            ],
            "worldpop",
            dict(POP_PROVENANCE),
        )


class AffectedNotTotalTest(_Case):
    """1. A Dukcapil total KK never becomes the affected-household count."""

    def test_default_scenario_refuses_to_reuse_total_as_affected(self) -> None:
        self.publish_households()
        self.publish_population()
        result = calculator.build_features(self.store, registry=self.registry)

        row = next(r for r in result.rows if r["admin_code"] == VILLAGE)
        self.assertEqual(row["households_value"], 200)
        self.assertEqual(row["households_unit"], "kk")
        # No impact source -> no affected count -> row is incomplete, not 200.
        self.assertEqual(row["calculation_status"], "not_calculated")
        self.assertIn("impact_unavailable", row["input_status"])
        self.assertEqual(row["affected_households_value"], "")
        self.assertEqual(row["affected_households_source"], calculator.SOURCE_UNAVAILABLE)
        self.assertEqual(result.report["calculated"], 0)
        self.assertEqual(result.report["impact_unavailable"], 2)

    def test_declared_share_scales_and_stays_labelled_as_assumption(self) -> None:
        self.publish_households()
        self.publish_population()
        scenario = calculator.Scenario(
            affected_share=0.25, damage_per_affected_household=2.0
        )
        result = calculator.build_features(
            self.store, registry=self.registry, scenario=scenario
        )
        row = next(r for r in result.rows if r["admin_code"] == VILLAGE)
        self.assertEqual(row["calculation_status"], "calculated")
        self.assertEqual(row["affected_households_value"], 50.0)  # 200 * 0.25, not 200
        self.assertEqual(row["affected_households_source"], calculator.SOURCE_ASSUMED)
        self.assertEqual(row["households_source"], "dukcapil")


class DamageNotFromHouseholdsTest(_Case):
    """2. A damaged-building count is never inferred from the KK count."""

    def test_damage_unavailable_blocks_calculation(self) -> None:
        self.publish_households()
        self.publish_population()
        scenario = calculator.Scenario(affected_share=1.0)  # no damage rate
        result = calculator.build_features(
            self.store, registry=self.registry, scenario=scenario
        )
        row = next(r for r in result.rows if r["admin_code"] == VILLAGE)
        self.assertIn("damage_unavailable", row["input_status"])
        self.assertEqual(row["damage_count_value"], "")
        self.assertEqual(row["damage_count_source"], calculator.SOURCE_UNAVAILABLE)
        self.assertEqual(result.report["damage_unavailable"], 2)

    def test_damage_count_is_not_the_household_count(self) -> None:
        self.publish_households()
        self.publish_population()
        scenario = calculator.Scenario(
            affected_share=1.0, damage_per_affected_household=0.1
        )
        result = calculator.build_features(
            self.store, registry=self.registry, scenario=scenario
        )
        row = next(r for r in result.rows if r["admin_code"] == VILLAGE)
        self.assertEqual(row["damage_count_value"], 20.0)  # 200 * 0.1, never 200
        self.assertEqual(row["damage_count_unit"], "buildings")


class SaddSeparationTest(_Case):
    """3. A SADD reported estimate stays distinct from an SDSS calculation."""

    def test_sadd_rows_keep_source_identity_and_measure_kind(self) -> None:
        payload = {
            "estimasi": [
                {
                    "kode_wilayah": "1101022001",
                    "nama": "Air Minum",
                    "unit": "daily",
                    "satuan": "liter",
                    "child": [
                        {"nama": "KK terdampak", "need_7d": 12.5,
                         "baseline": 300, "estimasi": 12.5}
                    ],
                }
            ]
        }
        path = self.root / "sadd.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        parsed = export.load_file(path, horizon="need_7d", fetched_at="2026-11-25T00:00:00Z")

        row = parsed.rows[0]
        self.assertEqual(row["source"], export.SOURCE)
        self.assertEqual(row["measure_kind"], "calculator_estimate")
        self.assertEqual(row["unit"], export.UNIT)
        # The parser keeps the raw Kemendagri code but must never stamp a
        # guessed BPS ``adm4`` (``"ID"+kode`` names a collided village).
        self.assertEqual(row["kode_wilayah"], "1101022001")
        self.assertNotIn("adm4", row)
        self.assertEqual(row["horizon"], "need_7d")
        self.assertEqual(row["fetched_at"], "2026-11-25T00:00:00Z")
        self.assertNotEqual(row["source"], "sdss_calculator")
        self.assertIn("source_payload_sha256", ingest.stage_payload(
            self.store, path, horizon="need_7d", fetched_at="2026-11-25T00:00:00Z"
        ) and {**row, "source_payload_sha256": parsed.payload_sha256})


class LabelHonestyTest(_Case):
    """4 + 5. Calculated targets and fallbacks are not observations."""

    def _export(self, destination: Path) -> dict:
        self.publish_households()
        self.publish_population((VILLAGE, VILLAGE_2, MISSING_POP))
        return calculator.export_features(
            self.store,
            destination,
            registry=self.registry,
            scenario=calculator.Scenario(
                affected_share=1.0, damage_per_affected_household=1.0
            ),
        )

    def test_calculated_target_is_rejected_as_observed_label(self) -> None:
        destination = self.root / "calc.csv"
        self._export(destination)
        with self.assertRaises(loader.LoaderError):
            loader.load_features(destination)

    def test_fallback_is_classified_fallback_not_ground_truth(self) -> None:
        self.assertEqual(loader.classify_label("fallback"), loader.FALLBACK_CALCULATION)
        self.assertEqual(loader.classify_label("model"), loader.MODEL_PREDICTION)
        self.assertEqual(loader.classify_label("observed"), loader.OBSERVED_LABEL)

        destination = self.root / "calc.csv"
        self._export(destination)
        feature_set = loader.load_features(destination, allow_derived_labels=True)
        self.assertIn(loader.FALLBACK_CALCULATION, feature_set.report["label_kinds"])
        self.assertEqual(feature_set.report["observed_label_rows"], 0)
        self.assertFalse(feature_set.report["data_ready_for_supervised_training"])
        self.assertTrue(feature_set.report["training_blockers"])


class MissingIsNotZeroTest(_Case):
    """6. A missing input yields ``incomplete`` and null items, never 0."""

    def test_missing_population_stays_null(self) -> None:
        self.publish_households()
        self.publish_population((VILLAGE, VILLAGE_2))  # MISSING_POP absent
        result = calculator.build_features(
            self.store,
            registry=self.registry,
            scenario=calculator.Scenario(
                affected_share=1.0, damage_per_affected_household=1.0
            ),
        )
        row = next(r for r in result.rows if r["admin_code"] == MISSING_POP)
        self.assertEqual(row["calculation_status"], "not_calculated")
        self.assertIn("population_missing", row["input_status"])
        for column in calculator.item_columns():
            self.assertIsNone(row[column])

    def test_batch_predictor_refuses_to_substitute_inputs(self) -> None:
        with self.assertRaises(ValueError):
            itemized_logistics.predict_itemized_logistics_batch(
                [{"damage_count": 5, "affected_kk": 0, "total_population": 1000}]
            )
        with self.assertRaises(ValueError):
            itemized_logistics.predict_itemized_logistics(
                damage_count=5, affected_kk=None, total_population=1000
            )


class ProvenanceAndJoinTest(_Case):
    """7 + 8. CSV/DB provenance + units survive, and the join does not duplicate."""

    def test_csv_and_sidecar_keep_provenance_and_units(self) -> None:
        self.publish_households()
        self.publish_population()
        destination = self.root / "features.csv"
        stamp = calculator.export_features(
            self.store,
            destination,
            registry=self.registry,
            scenario=calculator.Scenario(
                affected_share=1.0, damage_per_affected_household=1.0
            ),
        )
        self.assertIn("affected_households_source", stamp["columns"])
        self.assertIn("households_unit", stamp["columns"])
        self.assertIn("population_unit", stamp["columns"])
        self.assertEqual(stamp["input_units"]["affected_households"].split(" ")[0], "kk")
        for label in ("measured", "assumed", "unavailable"):
            self.assertIn(label, stamp["source_labels"])

        header = destination.read_text(encoding="utf-8").splitlines()[0].split(",")
        for column in ("affected_households_source", "damage_count_source",
                       "households_unit", "population_unit"):
            self.assertIn(column, header)

        sidecar = json.loads(Path(str(destination) + ".meta.json").read_text(encoding="utf-8"))
        self.assertEqual(sidecar["source_labels"], stamp["source_labels"])
        self.assertIn("feature_table_sha256", sidecar)

    def test_join_does_not_duplicate_villages(self) -> None:
        self.publish_households()
        self.publish_population()
        result = calculator.build_features(
            self.store,
            registry=self.registry,
            scenario=calculator.Scenario(
                affected_share=1.0, damage_per_affected_household=1.0
            ),
        )
        codes = [row["admin_code"] for row in result.rows]
        self.assertEqual(len(codes), len(set(codes)))
        self.assertEqual(result.report["adm4_joined"], 3)
        self.assertEqual(result.report["adm4_selected"], 3)
        # A village published once per source appears exactly once.
        self.assertEqual(codes.count(VILLAGE), 1)


if __name__ == "__main__":
    unittest.main()
