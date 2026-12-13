import tempfile
import unittest
from pathlib import Path

from integration.dynamic_dnn import (
    DynamicModelRegistry,
    build_target_id,
    build_training_dataset,
    discover_targets_from_fact_needs,
    train_and_evaluate_targets,
)


class DynamicDNNPipelineTests(unittest.TestCase):
    def test_target_discovery_statuses(self) -> None:
        rows = []
        feature_admins = set()
        for i in range(35):
            adm = f"ID110101{i:04d}"
            feature_admins.add(adm)
            rows.append({
                "admin_code": adm,
                "category_code": "tenda_keluarga",
                "subgroup_code": "umum",
                "section": "estimasi",
                "horizon": "need_7d",
                "calc_unit": "unit",
                "value": float(10 + i),
            })
        for i in range(5):
            rows.append({
                "admin_code": f"ID110201{i:04d}",
                "category_code": "selimut",
                "subgroup_code": "umum",
                "section": "estimasi",
                "horizon": "need_7d",
                "calc_unit": "lembar",
                "value": 5.0,
            })
        rows.append({
            "admin_code": "ID1103010001",
            "category_code": "air_minum",
            "subgroup_code": "umum",
            "section": "estimasi",
            "horizon": "need_7d",
            "calc_unit": "liter",
            "value": 100.0,
        })
        rows.append({
            "admin_code": "ID1103010002",
            "category_code": "air_minum",
            "subgroup_code": "umum",
            "section": "estimasi",
            "horizon": "need_7d",
            "calc_unit": "galon",
            "value": 10.0,
        })

        reg = discover_targets_from_fact_needs(rows, feature_admin_codes=feature_admins, min_samples=30)
        t_ready = reg.get(build_target_id("tenda_keluarga", "umum", "estimasi", "need_7d", "unit"))
        t_insuff = reg.get(build_target_id("selimut", "umum", "estimasi", "need_7d", "lembar"))
        t_invalid = reg.get(build_target_id("air_minum", "umum", "estimasi", "need_7d", "galon"))

        self.assertIsNotNone(t_ready)
        self.assertEqual(t_ready.status, "ready_for_training")
        self.assertIsNotNone(t_insuff)
        self.assertEqual(t_insuff.status, "insufficient_training_data")
        self.assertIsNotNone(t_invalid)
        self.assertEqual(t_invalid.status, "invalid_target_definition")

    def test_dataset_builder_training_and_promotion_gate(self) -> None:
        rows = []
        pop_map = {}
        hh_map = {}
        for i in range(50):
            adm = f"ID{11 + (i % 50):02d}{i:02d}01{i:04d}"
            pop_map[adm] = float(100 + i * 10)
            hh_map[adm] = float(25 + i * 2)
            rows.append({
                "admin_code": adm,
                "category_code": "tenda_keluarga",
                "subgroup_code": "umum",
                "section": "estimasi",
                "horizon": "need_7d",
                "calc_unit": "unit",
                "value": float(5 + i),
            })
        rows.append({"admin_code": "", "value": 10.0})

        tid = build_target_id("tenda_keluarga", "umum", "estimasi", "need_7d", "unit")
        split = build_training_dataset(tid, rows, population_by_admin=pop_map, households_by_admin=hh_map)
        self.assertEqual(split.quarantined_count, 1)
        self.assertGreater(len(split.X_train), 0)
        self.assertGreater(len(split.X_test), 0)

        with tempfile.TemporaryDirectory() as tmp:
            mreg = DynamicModelRegistry(Path(tmp) / "model_registry")
            res = train_and_evaluate_targets({tid: split}, mreg, epochs=2, batch_size=8)
            self.assertEqual(res["status"], "trained")
            self.assertTrue(res["promoted"])
            self.assertTrue(mreg.supports_target(tid))


if __name__ == "__main__":
    unittest.main()
