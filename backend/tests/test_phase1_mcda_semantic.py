"""Phase 1 — MCDA semantic & provenance correction.

Pins the separation between observed damage evidence, simulated demonstration
values, estimates and unavailable data, and the rule that the backend is the
only source of ``priority_score``.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from services import logistics


class SimulationNeverBecomesDamageTest(unittest.TestCase):
    """``sim_count`` must never be read as observed damage."""

    def _zone(self, count, sim_count, population=5000.0):
        zone = {
            "desa": "Baru",
            "adm4": "ID8204020015",
            "count": count,
            "sim_count": sim_count,
            "elapsed_hours": 2.5,
            "polygon": [],
        }
        self._with_population(zone, population)
        return zone

    @staticmethod
    def _with_population(zone, population):
        """Stub the WorldPop lookup so the pillar is available under the gate."""
        original = logistics.get_population_for_desa
        logistics.get_population_for_desa = lambda _n, _p: population
        try:
            logistics.calculate_priority_scores([dict(zone)])
        finally:
            logistics.get_population_for_desa = original
        return zone

    def test_priority_score_ignores_simulated_count(self):
        """Two zones whose only difference is ``sim_count`` score identically."""
        original = logistics.get_population_for_desa
        logistics.get_population_for_desa = lambda _n, _p: 5000.0
        try:
            a = logistics.calculate_priority_scores([self._zone(3, 80)])[0]
            b = logistics.calculate_priority_scores([self._zone(3, 12)])[0]
        finally:
            logistics.get_population_for_desa = original
        self.assertEqual(a["priority_pillars"]["kerusakan_fisik"],
                         b["priority_pillars"]["kerusakan_fisik"])
        self.assertEqual(a["priority_score"], b["priority_score"])

    def test_damage_pillar_reports_the_observed_value(self):
        original = logistics.get_population_for_desa
        logistics.get_population_for_desa = lambda _n, _p: 5000.0
        try:
            scored = logistics.calculate_priority_scores([self._zone(3, 80)])[0]
        finally:
            logistics.get_population_for_desa = original
        prov = scored["priority_pillars_provenance"]["kerusakan_fisik"]
        self.assertEqual(prov["value"], 3)
        self.assertEqual(prov["status"], "observed")
        self.assertFalse(prov["simulated_value_used"])

    def test_pillars_carry_provenance_for_every_pillar(self):
        original = logistics.get_population_for_desa
        logistics.get_population_for_desa = lambda _n, _p: 5000.0
        try:
            scored = logistics.calculate_priority_scores([self._zone(3, 80)])[0]
        finally:
            logistics.get_population_for_desa = original
        prov = scored["priority_pillars_provenance"]
        self.assertEqual(set(prov), {"kerusakan_fisik", "demografi_terdampak", "waktu_kritis"})
        self.assertIn("not verified building damage", prov["kerusakan_fisik"]["measure"])


class MissingDamageStaysUnavailableTest(unittest.TestCase):
    """An absent count stays absent: never 0, never a simulated figure."""

    def test_absent_count_is_not_zero_filled(self):
        zone = {"desa": "Tanpa Data", "elapsed_hours": 10, "polygon": []}
        scored = logistics.calculate_priority_scores([zone])[0]
        self.assertNotIn("count", zone)
        prov = scored["priority_pillars_provenance"]["kerusakan_fisik"]
        self.assertIsNone(prov["value"])
        self.assertEqual(prov["status"], "unavailable")
        self.assertIsNone(scored["priority_score"])

    def test_reported_zero_is_preserved(self):
        original = logistics.get_population_for_desa
        logistics.get_population_for_desa = lambda _n, _p: 5000.0
        try:
            zone = {"desa": "Nol", "count": 0, "sim_count": 80, "elapsed_hours": 5}
            scored = logistics.calculate_priority_scores([zone])[0]
        finally:
            logistics.get_population_for_desa = original
        prov = scored["priority_pillars_provenance"]["kerusakan_fisik"]
        self.assertEqual(prov["value"], 0)
        self.assertEqual(prov["status"], "observed")


class BackendIsTheOnlyScoreSourceTest(unittest.TestCase):
    """The frontend must read the score, never compute one."""

    APP = Path(__file__).resolve().parents[2] / "frontend" / "src" / "App.jsx"

    def test_frontend_has_no_score_formula(self):
        source = self.APP.read_text(encoding="utf-8")
        for formula in ("0.18 +", "0.78", "rawScores", "minRaw", "maxRaw", " rpi "):
            self.assertNotIn(formula, source, f"frontend still recomputes the score: {formula}")

    def test_frontend_uses_backend_score_field(self):
        source = self.APP.read_text(encoding="utf-8")
        self.assertIn("z.priority_score", source)
        self.assertIn("priority_score: hasScore ? z.priority_score : null", source)

    def test_frontend_pct_helper_has_no_default(self):
        source = self.APP.read_text(encoding="utf-8")
        self.assertIn("export const getDisplayPriorityPct = (score) => {", source)
        self.assertNotIn("|| 0.85", source)
        self.assertNotIn("|| 0.25", source)
        self.assertNotIn("|| 0.75", source)

    def test_frontend_never_labels_sim_count_as_kk(self):
        source = self.APP.read_text(encoding="utf-8")
        self.assertNotIn("KK (Unit)", source)
        self.assertNotIn("KK Rusak", source)
        self.assertNotIn("selectedZone.sim_count || 1", source)


class WeightsUnchangedTest(unittest.TestCase):
    """Equal weighting must stay exactly 1/3 per pillar."""

    def _score_one(self, zone, population=5000.0):
        original = logistics.get_population_for_desa
        logistics.get_population_for_desa = lambda _n, _p: population
        try:
            return logistics.calculate_priority_scores([dict(zone)])[0]
        finally:
            logistics.get_population_for_desa = original

    def test_weights_are_equal_thirds(self):
        scored = self._score_one({"desa": "A", "count": 5, "elapsed_hours": 3})
        pillars = scored["priority_pillars"]
        self.assertEqual(pillars["bobot_kerusakan"], 0.3333)
        self.assertEqual(pillars["bobot_demografi"], 0.3333)
        self.assertEqual(pillars["bobot_waktu"], 0.3333)

    def test_backend_scaling_formula_is_unchanged(self):
        source = Path(logistics.__file__).read_text(encoding="utf-8")
        self.assertIn("0.15 + ((raw_scores[i] - min_s) / (max_s - min_s)) * 0.83", source)


class SourceSeparationTest(unittest.TestCase):
    """WorldPop is a population estimate, not a KK count."""

    def test_worldpop_is_labelled_as_estimate(self):
        zone = {"desa": "A", "count": 300, "elapsed_hours": 3}
        original = logistics.get_population_for_desa
        logistics.get_population_for_desa = lambda _name, _poly: 1200
        try:
            scored = logistics.calculate_priority_scores([zone])[0]
        finally:
            logistics.get_population_for_desa = original
        prov = scored["priority_pillars_provenance"]["demografi_terdampak"]
        self.assertEqual(prov["status"], "estimated")
        self.assertIn("WorldPop", prov["source"])
        self.assertIn("not a KK count", prov["measure"])

    def test_kk_estimate_is_never_invented(self):
        """No WorldPop: the population pillar is unavailable, not KK x 4."""
        zone = {"desa": "B", "count": 5, "elapsed_hours": 3}
        original = logistics.get_population_for_desa
        logistics.get_population_for_desa = lambda _n, _p: None
        try:
            scored = logistics.calculate_priority_scores([zone])[0]
        finally:
            logistics.get_population_for_desa = original
        prov = scored["priority_pillars_provenance"]["demografi_terdampak"]
        self.assertIsNone(prov["value"])
        self.assertEqual(prov["status"], "unavailable")
        self.assertIsNone(scored["priority_score"])


class BmkgIsNotBuildingDamageTest(unittest.TestCase):
    """A BMKG ShakeMap reference never contributes a building count."""

    def test_bmkg_only_zone_has_no_verified_damage(self):
        main_src = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
        self.assertIn('"verified_building_damage": "unavailable"', main_src)
        self.assertIn('"count_measure": "geo-referenced report points"', main_src)
        # No pillar reads a PGA / intensity figure as a count.
        logistics_src = Path(logistics.__file__).read_text(encoding="utf-8")
        for forbidden in ("pga", "shakemap", "mmi"):
            self.assertNotIn(forbidden, logistics_src.lower())


if __name__ == "__main__":
    unittest.main()
