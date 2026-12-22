"""Phase 2J-AH display rules: population is a whole number, never a fraction.

These tests read the frontend sources and assert the formatting contract rather
than rendering, so they stay fast and deterministic.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "frontend" / "src"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


class PopulationFormattingTest(unittest.TestCase):
    def test_app_formatint_rounds_and_uses_indonesian_grouping(self) -> None:
        source = _read(ROOT / "App.jsx")
        start = source.index("function formatInt")
        block = source[start:start + 300]
        self.assertIn("Math.round", block)
        self.assertIn("id-ID", block)

    def test_deckmap_formatint_rounds(self) -> None:
        source = _read(ROOT / "components" / "DeckMap.jsx")
        block = source[source.index("function formatInt"):][:300]
        self.assertIn("Math.round", block)
        self.assertIn("id-ID", block)

    def test_detail_population_uses_people_formatter(self) -> None:
        source = _read(ROOT / "components" / "DetailAlokasi.jsx")
        self.assertIn("function formatPeople", source)
        self.assertIn("formatPeople(inputs.total_population)", source)
        # A population value must never go through the 2-decimal quantity formatter.
        self.assertNotIn("populasi ${formatQty(", source)

    def test_no_population_label_with_fraction_formatter(self) -> None:
        """Any line that shows a population must not format to 2 decimals."""
        offenders = []
        for path in ROOT.rglob("*.jsx"):
            for number, line in enumerate(_read(path).splitlines(), 1):
                if not re.search(r"populasi|population|Jiwa", line):
                    continue
                if "maximumFractionDigits: 2" in line or "toFixed(2)" in line:
                    offenders.append(f"{path.name}:{number}")
        self.assertEqual(offenders, [])


class ExperimentPromotionGateTest(unittest.TestCase):
    """A model is only promotable when every criterion passes on the test split."""

    def test_promotion_requires_all_criteria(self) -> None:
        from pathlib import Path as P

        report_path = P(__file__).resolve().parent.parent / "integration_store" / "segmentation" / "experiments" / "report_full.json"
        if not report_path.exists():
            self.skipTest("no full experiment report yet")
        import json

        report = json.loads(report_path.read_text(encoding="utf-8"))
        criteria = report["criteria"]
        eligible = criteria.get("eligible_for_promotion")
        expected = all(
            criteria[key]
            for key in (
                "test_dice_above_0_30",
                "test_iou_above_0_20",
                "responds_to_input",
                "no_self_pairing",
                "no_split_leakage",
            )
        )
        self.assertEqual(bool(eligible), expected)
        if not eligible:
            self.assertIn("NOT_PROMOTED", report.get("promotion", ""))

    def test_test_split_is_never_used_for_checkpoint_selection(self) -> None:
        source = _read(Path(__file__).resolve().parent.parent / "integration" / "xbd_damage_full_train.py")
        # Checkpoint monitors the validation metric only.
        self.assertIn('monitor="val_dice_coef"', source)
        self.assertNotIn("monitor=\"test_", source)


if __name__ == "__main__":
    unittest.main()
