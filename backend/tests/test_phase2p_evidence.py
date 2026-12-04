"""Phase 2P tests: evidence-gated impact, verified damage and predicted damage.

Each test pins one way the published feature table could claim more than the
evidence supports — a scenario share standing in for an adopted impact record,
an administrative total standing in for affected people, a CNN prediction
reported as verified damage, a prediction point counted twice or attributed to
a parent village, an ambiguous event silently resolved. All data is synthetic
and temporary; no network, no model artefact, no training.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from integration import calculator  # noqa: E402
from integration.evidence import (  # noqa: E402
    PREDICTED_MEASURE,
    PREDICTED_UNIT,
    EvidenceError,
    aggregate_predicted_points,
    evidence_class,
)
from integration.impact import (  # noqa: E402
    STATUS_AMBIGUOUS,
    STATUS_AVAILABLE,
    ImpactLedger,
    VerifiedDamageLedger,
)
from integration.paths import StorePaths  # noqa: E402
from integration.registry import DesaRecord, DesaRegistry  # noqa: E402
from integration.sources import get_spec  # noqa: E402
from integration.store import IntegrationStore  # noqa: E402

VILLAGE = "ID1101022001"
VILLAGE_2 = "ID1101022002"
MISSING_POP = "ID1101023001"
UNREGISTERED = "ID9999999999"

POP_PROVENANCE = {
    "dataset_version": "WORLDPOP-v3-R2024A",
    "importer": "phase2p-test",
    "unit": "people",
    "license": "CC BY 4.0",
    "citation_doi": "10.5258/SOTON/WP00839",
}
HH_PROVENANCE = {
    "dataset_version": "DUKCAPIL-2024-S2",
    "importer": "phase2p-test",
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


def impact_row(
    adm4=VILLAGE,
    measure="affected_households",
    value=60.0,
    event_id="EV-1",
    source="bnpb_dibi",
    record_id="REC-1",
    unit=None,
) -> dict:
    return {
        "adm4": adm4,
        "measure_kind": measure,
        "evidence_class": "affected_impact",
        "value": value,
        "unit": unit or ("kk" if measure == "affected_households" else "people"),
        "source": source,
        "disaster_event_id": event_id,
        "reporting_date": "2025-03-01",
        "observation_period": "2025-02-25/2025-03-01",
        "record_id": record_id,
    }


def verified_row(
    adm4=VILLAGE, damaged=120.0, event_id="EV-1", source="field_survey"
) -> dict:
    return {
        "adm4": adm4,
        "measure_kind": "verified_damage",
        "damaged_buildings": damaged,
        "unit": "buildings",
        "source": source,
        "verified_by": "BPBD Aceh Selatan",
        "observed_at": "2025-03-02",
        "damage_geometry": "POINT(97.1 3.2)",
        "event_id": event_id,
    }


def prediction_point(adm4=VILLAGE, lon=97.11, lat=3.21, scene="SCENE-1") -> dict:
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
        "properties": {
            "ADM4_PCODE": adm4,
            "source": "sdss_cnn",
            "scene_id": scene,
            "tile_id": scene,
            "event_date": "2025-02-26",
            "processed_at": "2025-02-27T00:00:00+00:00",
        },
    }


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="p2p-test-")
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

    def row(self, result, code=VILLAGE):
        return next(r for r in result.rows if r["admin_code"] == code)


class _BaseWithData(_Case):
    def setUp(self) -> None:
        super().setUp()
        self.publish_households()
        self.publish_population()

    def build(self, **kwargs):
        return calculator.build_features(self.store, registry=self.registry, **kwargs)


class SourceTokensCannotLieTest(unittest.TestCase):
    """1. A source token cannot claim a class it is not allowed to carry."""

    def test_prediction_cannot_be_labelled_verified(self) -> None:
        row = verified_row(source="sdss_cnn")
        with self.assertRaises(EvidenceError):
            VerifiedDamageLedger.from_rows([row])

    def test_verified_source_cannot_be_called_prediction(self) -> None:
        row = {
            "measure_kind": "predicted_damage",
            "source": "field_survey",
        }
        with self.assertRaises(EvidenceError):
            evidence_class(row)

    def test_free_text_class_is_rejected(self) -> None:
        with self.assertRaises(EvidenceError):
            evidence_class({"measure_kind": "damage", "evidence_class": "verified"})


class ProvenanceGateTest(unittest.TestCase):
    """2. A row missing any provenance field is rejected, never defaulted."""

    def test_impact_row_without_observation_period_is_rejected(self) -> None:
        row = impact_row()
        row.pop("observation_period")
        with self.assertRaises(EvidenceError):
            ImpactLedger.from_rows([row])

    def test_verified_row_without_observer_is_rejected(self) -> None:
        row = verified_row()
        row.pop("verified_by")
        with self.assertRaises(EvidenceError):
            VerifiedDamageLedger.from_rows([row])


class AdoptedImpactTest(_BaseWithData):
    """3. An adopted impact record beats a declared share and is labelled so."""

    def test_adopted_impact_overrides_scenario_share(self) -> None:
        ledger = ImpactLedger.from_rows([impact_row(value=60.0)], self.registry)
        scenario = calculator.Scenario(affected_share=0.25, damage_per_affected_household=2.0)
        result = self.build(scenario=scenario, impact=ledger)
        row = self.row(result)
        self.assertEqual(row["calculation_status"], "calculated")
        self.assertEqual(row["affected_households_value"], 60.0)  # not 200 * 0.25
        self.assertEqual(row["affected_households_source"], calculator.SOURCE_IMPACT)
        self.assertEqual(row["impact_status"], STATUS_AVAILABLE)
        self.assertEqual(row["impact_event_id"], "EV-1")
        self.assertEqual(row["impact_record_id"], "REC-1")

    def test_impact_without_damage_source_blocks_calculation(self) -> None:
        ledger = ImpactLedger.from_rows([impact_row(value=60.0)], self.registry)
        result = self.build(impact=ledger)  # no share, no verified damage
        row = self.row(result)
        self.assertIn("damage_unavailable", row["input_status"])
        self.assertEqual(row["impact_status"], STATUS_AVAILABLE)
        self.assertEqual(row["affected_households_source"], calculator.SOURCE_UNAVAILABLE)


class AffectedPeopleTest(_BaseWithData):
    """4. Affected people come from an impact record, never the population total."""

    def test_affected_people_is_adopted_not_population(self) -> None:
        ledger = ImpactLedger.from_rows(
            [
                impact_row(measure="affected_households", value=60.0),
                impact_row(measure="affected_people", value=240.0, record_id="REC-P"),
            ],
            self.registry,
        )
        verified = VerifiedDamageLedger.from_rows([verified_row(damaged=120.0)], self.registry)
        result = self.build(impact=ledger, verified_damage=verified)
        row = self.row(result)
        self.assertEqual(row["affected_population_value"], 240.0)  # not 1000.0
        self.assertEqual(row["affected_population_source"], calculator.SOURCE_IMPACT)
        self.assertEqual(row["affected_population_unit"], "people")
        self.assertEqual(row["population_value"], 1000)

    def test_missing_people_record_stays_empty(self) -> None:
        ledger = ImpactLedger.from_rows([impact_row(measure="affected_households", value=60.0)], self.registry)
        verified = VerifiedDamageLedger.from_rows([verified_row()], self.registry)
        row = self.row(self.build(impact=ledger, verified_damage=verified))
        self.assertEqual(row["affected_population_value"], "")
        self.assertEqual(row["affected_population_source"], calculator.SOURCE_UNAVAILABLE)


class AmbiguityTest(_BaseWithData):
    """5. Two events with no selection are ambiguous, never "latest wins"."""

    def test_two_events_are_ambiguous(self) -> None:
        ledger = ImpactLedger.from_rows(
            [
                impact_row(value=60.0, event_id="EV-1"),
                impact_row(value=80.0, event_id="EV-2", record_id="REC-2"),
            ],
            self.registry,
        )
        scenario = calculator.Scenario(affected_share=0.5, damage_per_affected_household=1.0)
        result = self.build(scenario=scenario, impact=ledger)
        row = self.row(result)
        self.assertEqual(row["impact_status"], "ambiguous")
        self.assertIn("impact_ambiguous", row["input_status"])
        self.assertEqual(row["calculation_status"], "not_calculated")
        self.assertEqual(row["affected_households_value"], "")
        # Only VILLAGE and VILLAGE_2 carry population, so only they reach the
        # ambiguity decision; MISSING_POP is already incomplete.
        self.assertEqual(result.report["impact_ambiguous"], 1)

    def test_operator_selection_resolves_one_event(self) -> None:
        ledger = ImpactLedger.from_rows(
            [
                impact_row(value=60.0, event_id="EV-1"),
                impact_row(value=80.0, event_id="EV-2", record_id="REC-2"),
            ],
            self.registry,
        )
        verified = VerifiedDamageLedger.from_rows(
            [verified_row(damaged=10.0, event_id="EV-2")], self.registry
        )
        result = self.build(impact=ledger, verified_damage=verified, event_id="EV-2")
        row = self.row(result)
        self.assertEqual(row["impact_status"], STATUS_AVAILABLE)
        self.assertEqual(row["affected_households_value"], 80.0)

    def test_disagreeing_records_for_one_event_are_ambiguous(self) -> None:
        ledger = ImpactLedger.from_rows(
            [impact_row(value=60.0), impact_row(value=61.0, record_id="REC-2")],
            self.registry,
        )
        block = ledger.select(VILLAGE, "affected_households")
        self.assertEqual(block["status"], STATUS_AMBIGUOUS)


class PredictedNotVerifiedTest(_BaseWithData):
    """6. Predicted and verified damage are separate columns with separate sources."""

    def test_predicted_and_verified_never_share_a_column(self) -> None:
        verified = VerifiedDamageLedger.from_rows([verified_row(damaged=120.0)], self.registry)
        points = [prediction_point(), prediction_point(lon=97.12, lat=3.22)]
        result = self.build(
            verified_damage=verified,
            predicted_damage=points,
            scenario=calculator.Scenario(affected_share=0.1, damage_per_affected_household=0.5),
        )
        row = self.row(result)
        self.assertEqual(row["verified_damage_count_value"], 120.0)
        self.assertEqual(row["verified_damage_count_source"], calculator.SOURCE_VERIFIED)
        self.assertEqual(row["verified_damage_count_unit"], "buildings")
        self.assertEqual(row["predicted_damage_count_value"], 2)
        self.assertEqual(row["predicted_damage_count_source"], calculator.SOURCE_PREDICTED)
        self.assertEqual(row["predicted_damage_count_unit"], PREDICTED_UNIT)
        self.assertEqual(row["predicted_damage_measure"], PREDICTED_MEASURE)

    def test_verified_damage_is_the_model_input_not_the_prediction(self) -> None:
        ledger = ImpactLedger.from_rows([impact_row(value=60.0)], self.registry)
        verified = VerifiedDamageLedger.from_rows([verified_row(damaged=120.0)], self.registry)
        points = [prediction_point(lon=97.10 + i * 0.001, lat=3.20) for i in range(5)]
        result = self.build(impact=ledger, verified_damage=verified, predicted_damage=points)
        row = self.row(result)
        # The model consumed 120 verified buildings, not 5 prediction points.
        self.assertEqual(row["damage_count_value"], 120.0)
        self.assertEqual(row["damage_count_source"], calculator.SOURCE_VERIFIED)
        self.assertEqual(row["predicted_damage_count_value"], 5)


class SpatialAggregationTest(unittest.TestCase):
    """7. Prediction points are counted once per registered village, never more."""

    def setUp(self) -> None:
        self.registry = _registry()

    def test_duplicate_features_count_once(self) -> None:
        point = prediction_point()
        aggregate = aggregate_predicted_points([point, dict(point)], self.registry)
        self.assertEqual(aggregate.villages[VILLAGE]["prediction_points"], 1)
        self.assertEqual(aggregate.duplicate_features, 1)
        self.assertEqual(aggregate.unique_features, 1)

    def test_missing_and_unregistered_adm4_are_quarantined(self) -> None:
        aggregate = aggregate_predicted_points(
            [
                prediction_point(adm4=""),
                prediction_point(adm4=UNREGISTERED, lon=96.0, lat=2.0),
                {"properties": {}},
            ],
            self.registry,
        )
        self.assertEqual(aggregate.unattributed, 2)
        self.assertEqual(aggregate.unregistered, 1)
        self.assertEqual(aggregate.villages, {})
        self.assertEqual(len(aggregate.reasons), 3)

    def test_villages_are_not_inflated_by_pixels(self) -> None:
        points = [
            prediction_point(lon=97.10 + i * 0.001, lat=3.20) for i in range(4)
        ]
        aggregate = aggregate_predicted_points(points, self.registry)
        self.assertEqual(aggregate.villages[VILLAGE]["prediction_points"], 4)
        report = aggregate.as_report()
        self.assertEqual(report["unit"], PREDICTED_UNIT)
        self.assertEqual(report["measure"], PREDICTED_MEASURE)
        self.assertEqual(report["villages"], 1)


class NoSubstitutionTest(_BaseWithData):
    """8. No evidence and no scenario yields empty columns, never a zero."""

    def test_default_run_leaves_evidence_columns_empty(self) -> None:
        result = self.build()
        row = self.row(result)
        self.assertEqual(row["impact_status"], "unavailable")
        self.assertEqual(row["affected_population_value"], "")
        self.assertEqual(row["predicted_damage_count_value"], "")
        self.assertEqual(row["verified_damage_count_value"], "")
        self.assertEqual(result.report["evidence"]["impact_rows"], 0)
        self.assertIsNone(result.report["evidence"]["predicted_damage"])

    def test_scenario_people_are_derived_from_population_share_but_labelled(self) -> None:
        scenario = calculator.Scenario(affected_share=0.25, damage_per_affected_household=1.0)
        row = self.row(self.build(scenario=scenario))
        self.assertEqual(row["affected_households_value"], 50.0)
        self.assertEqual(row["affected_population_value"], 250.0)
        self.assertEqual(row["affected_population_source"], calculator.SOURCE_ASSUMED)


class ReportProvenanceTest(_BaseWithData):
    """9. The report records the calculator version and what evidence was used."""

    def test_report_carries_phase2p_version_and_evidence_counts(self) -> None:
        ledger = ImpactLedger.from_rows([impact_row()], self.registry)
        verified = VerifiedDamageLedger.from_rows([verified_row()], self.registry)
        result = self.build(
            impact=ledger, verified_damage=verified, predicted_damage=[prediction_point()]
        )
        self.assertEqual(result.report["calculator_version"], "phase2p/1")
        self.assertEqual(result.report["evidence"]["impact_rows"], 1)
        self.assertEqual(result.report["evidence"]["verified_damage_rows"], 1)
        self.assertEqual(result.report["evidence"]["predicted_damage"]["unique_features"], 1)
        self.assertIn(calculator.SOURCE_PREDICTED, result.report["source_labels"].values())
        self.assertIn(calculator.SOURCE_VERIFIED, result.report["source_labels"].values())


if __name__ == "__main__":
    unittest.main()
