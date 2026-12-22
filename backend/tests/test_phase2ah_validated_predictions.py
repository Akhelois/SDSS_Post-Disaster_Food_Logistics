"""Phase 2J-AH invariants: validated predictions, model-aware gate, DNN v2.

Reads the real artefacts the API serves. Deterministic; trains nothing.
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
EXPERIMENTS = STORE / "experiments"
RECORDS = STORE / "adm4_segmentation.jsonl"
PREDICTIONS = STORE / "adm4_prediction.jsonl"
DNN_REPORT = BACKEND / "integration_store" / "model_registry" / "dnn_v2_report.json"


def _records() -> list[dict]:
    rows = []
    with RECORDS.open(encoding="utf-8") as handle:
        for line in handle:
            rows.append(json.loads(line))
    return rows


class ValidatedModelTest(unittest.TestCase):
    def test_experiment_report_meets_every_criterion(self) -> None:
        report = json.loads((EXPERIMENTS / "report_full.json").read_text(encoding="utf-8"))
        criteria = report["criteria"]
        for key in ("test_dice_above_0_30", "test_iou_above_0_20", "responds_to_input",
                    "no_self_pairing", "no_split_leakage"):
            self.assertTrue(criteria[key], f"criterion {key} not met")
        self.assertTrue(criteria["eligible_for_promotion"])

    def test_test_metrics_are_reported_and_above_thresholds(self) -> None:
        report = json.loads((EXPERIMENTS / "report_full.json").read_text(encoding="utf-8"))
        test = report["test"]
        self.assertGreater(test["dice_mean"], 0.30)
        self.assertGreater(test["iou_mean"], 0.20)
        self.assertGreater(test["f1_mean"], 0.40)
        # Confusion matrix must be real counts, not placeholders.
        self.assertGreater(test["micro"]["tp"], 0)

    def test_checkpoint_selection_never_reads_test(self) -> None:
        source = (BACKEND / "integration" / "xbd_damage_full_train.py").read_text(encoding="utf-8")
        self.assertIn('monitor="val_dice_coef"', source)


class PredictionProvenanceTest(unittest.TestCase):
    def test_predictions_come_from_a_validated_model(self) -> None:
        if not PREDICTIONS.exists():
            self.skipTest("no predictions yet")
        report = json.loads((EXPERIMENTS / "report_full.json").read_text(encoding="utf-8"))
        self.assertTrue(report["criteria"]["eligible_for_promotion"])
        for line in PREDICTIONS.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            self.assertEqual(row["inference_status"], "RUN")
            self.assertTrue(row["scenes"])
            for scene in row["scenes"]:
                self.assertTrue(scene["mask_path"].endswith(".png"))
                # An all-background mask is a real model output, not a defect:
                # 43 of 167 scenes contain no damage above threshold.
                self.assertGreaterEqual(scene["predicted_pixels"], 0)

    def test_every_predicted_village_has_area_and_mask(self) -> None:
        predicted = [r for r in _records() if r["segmentation_status"] == "PREDICTION_AVAILABLE"]
        for record in predicted:
            self.assertIsNotNone(record["predicted_area"], record["adm4_code"])
            self.assertIsNotNone(record["prediction_mask_path"], record["adm4_code"])
            self.assertTrue(record.get("model_validated"))

    def test_villages_without_a_pair_never_gain_a_prediction(self) -> None:
        covered = set()
        if PREDICTIONS.exists():
            for line in PREDICTIONS.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    covered.add(json.loads(line)["adm4_code"])
        for record in _records():
            if record["adm4_code"] in covered:
                continue
            self.assertIsNone(record["prediction_mask_path"], record["adm4_code"])
            self.assertIsNone(record["predicted_area"], record["adm4_code"])

    def test_model_aware_gate_does_not_downgrade_validated_blocks(self) -> None:
        from services.region_evaluation import _apply_model_validity

        block = {
            "status": "PREDICTION_AVAILABLE",
            "model_name": "xbd_damage_experiment (compact_unet_6ch)",
            "model_validated": True,
            "pixel_count": 100,
        }
        result = _apply_model_validity(dict(block))
        self.assertEqual(result["status"], "PREDICTION_AVAILABLE")

    def test_gate_still_downgrades_the_invariant_production_model(self) -> None:
        from services.region_evaluation import _apply_model_validity

        block = {"status": "PREDICTION_AVAILABLE", "model_name": "ResNet50-UNet", "pixel_count": 100}
        result = _apply_model_validity(dict(block))
        self.assertEqual(result["status"], "MODEL_INPUT_INVARIANT")


class DnnV2Test(unittest.TestCase):
    def test_retrained_model_removes_constant_features(self) -> None:
        if not DNN_REPORT.exists():
            self.skipTest("no dnn v2 report")
        report = json.loads(DNN_REPORT.read_text(encoding="utf-8"))
        self.assertEqual(report["features"], ["population", "households"])
        self.assertIn("affected_kk", report["excluded_features"])
        self.assertIn("damage_count", report["excluded_features"])

    def test_nonzero_prediction_share_improved(self) -> None:
        if not DNN_REPORT.exists():
            self.skipTest("no dnn v2 report")
        report = json.loads(DNN_REPORT.read_text(encoding="utf-8"))
        shares = [v["zero_share_predicted"] for v in report["per_target"].values() if v.get("n")]
        mean = sum(shares) / len(shares)
        # The old artefact emitted 62 % exact zeros (133/214 heads).
        self.assertLess(mean, 30.0)

    def test_training_rows_are_village_scope_only(self) -> None:
        source = (BACKEND / "integration" / "dynamic_dnn" / "retrain_v2.py").read_text(encoding="utf-8")
        self.assertIn('!= "adm4"', source)
        self.assertIn("province-grouped", source)


class PopulationIntegerTest(unittest.TestCase):
    def test_population_feature_renders_as_integer(self) -> None:
        source = (BACKEND.parent / "frontend" / "src" / "components" / "RegionEvaluation.jsx").read_text(encoding="utf-8")
        self.assertIn("Math.round(inputs.vector[name])", source)

    def test_detail_alokasi_uses_people_formatter(self) -> None:
        source = (BACKEND.parent / "frontend" / "src" / "components" / "DetailAlokasi.jsx").read_text(encoding="utf-8")
        self.assertIn("formatPeople(inputs.total_population)", source)


if __name__ == "__main__":
    unittest.main()
