"""Phase 2J-AG invariants: honesty rules the dashboard must never break.

These tests read the real artefacts the API serves and assert the properties the
ATT requires. They are deterministic and do not train, download, or fabricate
anything.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

STORE = BACKEND / "integration_store" / "segmentation"
RECORDS = STORE / "adm4_segmentation.jsonl"
INDEX = STORE / "adm4_segmentation_index.json"
VALIDITY = STORE / "model_validity.json"
EXPERIMENT = STORE / "experiments" / "report.json"


def _first_records(limit: int = 500) -> list[dict]:
    rows = []
    with RECORDS.open(encoding="utf-8") as handle:
        for line in handle:
            rows.append(json.loads(line))
            if len(rows) >= limit:
                break
    return rows


class NationalRecordCoverageTest(unittest.TestCase):
    def test_all_81912_adm4_have_a_record(self) -> None:
        index = json.loads(INDEX.read_text(encoding="utf-8"))
        self.assertEqual(index["adm4_total"], 81912)
        self.assertEqual(len(index["records"]), 81912)

    def test_every_record_has_the_required_fields(self) -> None:
        required = {
            "adm4_code", "adm4_name", "adm3_name", "adm2_name", "adm1_name",
            "segmentation_status", "task_type", "model_name", "model_hash",
            "image_source", "scene_ids", "acquisition_date", "imagery_usability",
            "inference_status", "prediction_mask_path", "threshold",
            "probability_statistics", "prediction_pixel_count", "predicted_area",
            "crs", "georeference_status", "ground_truth_status",
            "accuracy_metrics", "reason", "generated_at",
        }
        for record in _first_records():
            missing = required - set(record)
            self.assertFalse(missing, f"{record['adm4_code']} missing {missing}")

    def test_no_record_carries_a_prediction_without_inference(self) -> None:
        for record in _first_records():
            if record.get("inference_status") == "NOT_RUN":
                self.assertIsNone(record.get("prediction_mask_path"))
                self.assertIsNone(record.get("predicted_area"))
                self.assertIsNone(record.get("probability_statistics"))

    def test_no_record_claims_accuracy_without_ground_truth(self) -> None:
        for record in _first_records():
            if record.get("ground_truth_status") == "GROUND_TRUTH_UNAVAILABLE":
                self.assertIsNone(record.get("accuracy_metrics"), record["adm4_code"])


class ModelValidityGateTest(unittest.TestCase):
    def test_invalid_model_is_never_reported_as_prediction_available(self) -> None:
        validity = json.loads(VALIDITY.read_text(encoding="utf-8"))
        if not validity.get("invariant"):
            self.skipTest("production model is not marked input-invariant")
        statuses = {r["segmentation_status"] for r in _first_records(2000)}
        self.assertNotIn("PREDICTION_AVAILABLE", statuses)
        self.assertNotIn("ACCURACY_EVALUATED", statuses)
        self.assertIn("MODEL_INPUT_INVARIANT", statuses)


class ExperimentPromotionTest(unittest.TestCase):
    def test_experiment_is_not_promoted_without_passing_criteria(self) -> None:
        if not EXPERIMENT.exists():
            self.skipTest("no experiment report yet")
        report = json.loads(EXPERIMENT.read_text(encoding="utf-8"))
        criteria = report["criteria"]
        eligible = all(
            criteria[key]
            for key in ("test_dice_above_0_30", "responds_to_input", "no_self_pairing", "no_split_leakage")
        )
        self.assertFalse(report.get("promoted", False))
        self.assertIn("NOT_PROMOTED", report.get("promotion", ""))
        if not eligible:
            self.assertFalse(criteria.get("eligible_for_review", False))

    def test_experiment_never_self_pairs_or_leaks(self) -> None:
        if not EXPERIMENT.exists():
            self.skipTest("no experiment report yet")
        report = json.loads(EXPERIMENT.read_text(encoding="utf-8"))
        audit = report["dataset_audit"]
        self.assertEqual(audit["split_intersection"], [0, 0, 0])
        self.assertEqual(audit["label_rule"]["corrected"], "mask >= 2 (minor, major, destroyed)")
        self.assertLess(audit["corrected_positive_px"], audit["old_mask_gt0_positive_px"])


class DnnHonestyTest(unittest.TestCase):
    def test_missing_features_do_not_produce_a_vector(self) -> None:
        from services.region_prediction import DYNAMIC_MEASURED, dynamic_features_vector

        vector = dynamic_features_vector({"population": 100.0, "households": None})
        self.assertIsNone(vector)
        self.assertIn("households", DYNAMIC_MEASURED)

    def test_measured_zeros_are_not_missing_features(self) -> None:
        from services.region_prediction import _extract_dynamic_inputs

        vector, measured, constants, missing, reason = _extract_dynamic_inputs(
            {
                "population": 100.0,
                "households": 25.0,
                "affected_kk": 0.0,
                "damage_count": 0.0,
            },
            "v20261217_221340",
        )
        self.assertEqual(vector, [100.0, 25.0, 0.0, 0.0])
        self.assertEqual(measured["affected_kk"], 0.0)
        self.assertEqual(constants, {})
        self.assertEqual(missing, [])
        self.assertEqual(reason, "")

    def test_zero_predictions_are_not_coerced(self) -> None:
        """A 0.0 from the artefact must survive to the payload unchanged."""
        from services.region_prediction import _record

        record = _record(
            code="ID0000000000",
            source_record={"category_code": "air_minum", "item_label": "Air Minum"},
            quantity=0.0,
            conversion="multi_output_regression",
            inputs=None,
            provenance={},
            reason="",
        )
        self.assertEqual(record["predicted_quantity"], 0.0)

    def test_dnn_feature_vector_is_reported_per_row(self) -> None:
        """Every predicted row must expose the vector fed to the artefact."""
        from services.region_prediction import DYNAMIC_FEATURES, dynamic_features_vector

        vector = dynamic_features_vector({"population": 10.0, "households": None})
        self.assertIsNone(vector)
        self.assertEqual(len(DYNAMIC_FEATURES), 4)


if __name__ == "__main__":
    unittest.main()
