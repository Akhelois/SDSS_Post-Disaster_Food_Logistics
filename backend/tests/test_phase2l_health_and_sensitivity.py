import unittest
from pathlib import Path

import main
from integration.dynamic_dnn.pipeline import infer_dynamic_batch


class Phase2LBackendTests(unittest.TestCase):
    def test_health_and_ready_endpoints(self) -> None:
        h = main.get_health()
        self.assertEqual(h["status"], "alive")
        r = main.get_ready()
        self.assertIn(r["status"], ("ready", "warming"))
        self.assertIn("dashboard_cached", r)
        self.assertIn("model_registry_present", r)

    def test_dynamic_dnn_input_sensitivity(self) -> None:
        sr = Path(__file__).resolve().parent.parent / "integration_store"
        targets = ["beras_kg::umum::estimasi::need_7d::kg"]
        p_small = infer_dynamic_batch(sr, targets, [100.0, 25.0, 0.0, 0.0])
        p_large = infer_dynamic_batch(sr, targets, [50000.0, 12500.0, 0.0, 0.0])
        self.assertNotEqual(p_small[targets[0]], p_large[targets[0]])


if __name__ == "__main__":
    unittest.main()
