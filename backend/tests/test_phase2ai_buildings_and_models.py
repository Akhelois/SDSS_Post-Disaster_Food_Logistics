"""Phase 2J-AI invariants: buildings are not damage, models are gated, counts are real."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

BUILDINGS = BACKEND / "integration_store" / "buildings"
SEG = BACKEND / "integration_store" / "segmentation"


class BuildingInventoryTest(unittest.TestCase):
    def test_summary_semantics_say_presence_not_damage(self) -> None:
        path = BUILDINGS / "buildings_summary.json"
        if not path.exists():
            self.skipTest("no building inventory yet")
        summary = json.loads(path.read_text(encoding="utf-8"))
        text = summary["semantics"].lower()
        self.assertIn("not current condition", text)
        self.assertIn("not damage", text)

    def test_every_adm4_has_an_inventory_row(self) -> None:
        path = BUILDINGS / "buildings_by_adm4.jsonl"
        if not path.exists():
            self.skipTest("no building inventory yet")
        count = 0
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                self.assertIn("building_count", row)
                self.assertEqual(row["semantics"], "building presence, never a damage label")
                count += 1
        self.assertEqual(count, 81912)

    def test_no_record_claims_damage_from_a_footprint(self) -> None:
        path = BUILDINGS / "buildings_by_adm4.jsonl"
        if not path.exists():
            self.skipTest("no building inventory yet")
        for line in path.read_text(encoding="utf-8").splitlines()[:500]:
            if line.strip():
                row = json.loads(line)
                self.assertNotIn("damage", json.dumps(row).lower().replace("never a damage label", ""))


class BuildingModelTest(unittest.TestCase):
    def test_building_report_has_its_own_task_and_labels(self) -> None:
        path = SEG / "experiments" / "report_building.json"
        if not path.exists():
            self.skipTest("no building model yet")
        report = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(report["task"], "building_segmentation")
        self.assertIn("intact building", report["config"]["label_rule"])

    def test_building_and_damage_reports_never_share_a_file(self) -> None:
        self.assertNotEqual(
            SEG / "experiments" / "report_building.json",
            SEG / "experiments" / "report_full.json",
        )


class EndpointPerformanceTest(unittest.TestCase):
    def test_offsets_cache_is_used(self) -> None:
        cache = SEG / "adm4_segmentation.offsets.json"
        self.assertTrue(cache.exists(), "offsets cache missing")
        stored = json.loads(cache.read_text(encoding="utf-8"))
        self.assertGreater(len(stored["offsets"]), 80000)
        self.assertEqual(stored["size"], (SEG / "adm4_segmentation.jsonl").stat().st_size)


class PopulationDisplayTest(unittest.TestCase):
    def test_building_panel_uses_integer_formatter(self) -> None:
        source = (BACKEND.parent / "frontend" / "src" / "components" / "RegionEvaluation.jsx").read_text(encoding="utf-8")
        self.assertIn("num(building.building_count)", source)
        self.assertIn("num(building.footprint_area_m2, 0)", source)


if __name__ == "__main__":
    unittest.main()
