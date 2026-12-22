"""Phase 1C — MCDA completeness gate, normalization pool, and benchmark.

Every test pins one guarantee: an unavailable pillar never becomes a number, an
incomplete zone never moves a complete zone's score, and only complete zones are
benchmarked.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from services import logistics


WORLDPOP = 5000.0


def _score(zones, population=WORLDPOP):
    """Score ``zones`` with a stubbed WorldPop lookup."""
    with mock.patch.object(logistics, "get_population_for_desa", lambda _n, _p: population):
        return logistics.calculate_priority_scores([dict(z) for z in zones])


def _by_desa(scored, desa):
    return next(z for z in scored if z["desa"] == desa)


class PillarStatusTest(unittest.TestCase):
    """Each pillar reports value/status/source/reason."""

    def test_complete_zone_reports_three_observed_or_estimated_pillars(self):
        zone = _score([{"desa": "A", "count": 80, "elapsed_hours": 2.5}])[0]
        prov = zone["priority_pillars_provenance"]
        for name in ("kerusakan_fisik", "demografi_terdampak", "waktu_kritis"):
            self.assertIn("value", prov[name])
            self.assertIn("status", prov[name])
            self.assertIn("source", prov[name])
            self.assertIn("reason", prov[name])
        self.assertEqual(prov["kerusakan_fisik"]["status"], "observed")
        self.assertEqual(prov["demografi_terdampak"]["status"], "estimated")
        self.assertEqual(prov["waktu_kritis"]["status"], "observed")
        self.assertEqual(len(zone["available_pillars"]), 3)
        self.assertEqual(zone["required_pillars"], ["kerusakan_fisik", "demografi_terdampak", "waktu_kritis"])
        self.assertEqual(zone["completeness_ratio"], 1.0)


class EightScenariosTest(unittest.TestCase):
    """S1–S8: only a fully specified zone may carry a score."""

    def test_s1_all_pillars_valid_scores(self):
        zone = _score([{"desa": "A", "count": 80, "elapsed_hours": 2.5}])[0]
        self.assertIsNotNone(zone["priority_score"])
        self.assertEqual(zone["priority_label"], "Kritis")

    def test_s2_damage_unavailable_scores_null(self):
        zone = _score([{"desa": "A", "elapsed_hours": 2.5}])[0]
        self.assertIsNone(zone["priority_score"])
        self.assertIsNone(zone["priority_pct"])
        self.assertEqual(zone["priority_label"], "Tidak tersedia")
        self.assertIsNone(zone["priority_pillars"])
        self.assertEqual(zone["priority_pillars_provenance"]["kerusakan_fisik"]["status"], "unavailable")

    def test_s3_population_unavailable_scores_null(self):
        zone = _score([{"desa": "A", "count": 80, "elapsed_hours": 2.5}], population=None)[0]
        self.assertIsNone(zone["priority_score"])
        self.assertIsNone(zone["population"])
        self.assertEqual(zone["priority_pillars_provenance"]["demografi_terdampak"]["status"], "unavailable")

    def test_s4_time_unavailable_scores_null(self):
        zone = _score([{"desa": "A", "count": 80}])[0]
        self.assertIsNone(zone["priority_score"])
        self.assertEqual(zone["priority_pillars_provenance"]["waktu_kritis"]["status"], "unavailable")

    def test_s5_two_pillars_unavailable_scores_null(self):
        zone = _score([{"desa": "A", "elapsed_hours": 2.5}], population=None)[0]
        self.assertIsNone(zone["priority_score"])
        self.assertEqual(len(zone["available_pillars"]), 1)
        self.assertEqual(zone["completeness_ratio"], 0.3333)

    def test_s6_all_pillars_unavailable_scores_null(self):
        zone = _score([{"desa": "A"}], population=None)[0]
        self.assertIsNone(zone["priority_score"])
        self.assertEqual(zone["available_pillars"], [])
        self.assertEqual(zone["completeness_ratio"], 0.0)

    def test_s7_simulation_only_never_scores(self):
        """``sim_count`` alone supplies no pillar."""
        zone = _score([{"desa": "A", "sim_count": 80}], population=None)[0]
        self.assertIsNone(zone["priority_score"])
        self.assertEqual(zone["priority_label"], "Tidak tersedia")

    def test_s8_measured_zero_differs_from_null(self):
        zero = _score([{"desa": "zero", "count": 0, "elapsed_hours": 5}])[0]
        null = _score([{"desa": "null", "elapsed_hours": 5}])[0]
        self.assertEqual(zero["priority_pillars_provenance"]["kerusakan_fisik"]["value"], 0)
        self.assertEqual(zero["priority_pillars_provenance"]["kerusakan_fisik"]["status"], "observed")
        self.assertIsNone(null["priority_pillars_provenance"]["kerusakan_fisik"]["value"])
        self.assertEqual(null["priority_pillars_provenance"]["kerusakan_fisik"]["status"], "unavailable")
        self.assertIsNotNone(zero["priority_score"])
        self.assertIsNone(null["priority_score"])


class MultiZoneTest(unittest.TestCase):
    """M1–M4: an incomplete peer never grants itself a maximum or a score."""

    def test_m1_complete_zone_with_time_is_scored(self):
        scored = _score([
            {"desa": "A", "count": 80, "elapsed_hours": 2.5},
            {"desa": "B", "count": 40, "elapsed_hours": 100},
        ])
        self.assertIsNotNone(_by_desa(scored, "A")["priority_score"])
        self.assertIsNotNone(_by_desa(scored, "B")["priority_score"])

    def test_m2_missing_time_gets_no_maximum_urgency(self):
        scored = _score([
            {"desa": "A", "count": 80, "elapsed_hours": 2.5},
            {"desa": "B", "count": 40},
        ])
        b = _by_desa(scored, "B")
        self.assertIsNone(b["priority_score"])
        self.assertIsNone(b["priority_pillars"])
        self.assertIsNone(b["priority_pillars_provenance"]["waktu_kritis"]["value"])
        self.assertEqual(b["priority_pillars_provenance"]["waktu_kritis"]["status"], "unavailable")

    def test_m3_all_inputs_unavailable_gets_no_score(self):
        scored = _score([
            {"desa": "A", "count": 80, "elapsed_hours": 2.5},
            {"desa": "B"},
        ], population=None)
        b = _by_desa(scored, "B")
        self.assertIsNone(b["priority_score"])
        self.assertIsNone(b["priority_rank"])
        self.assertEqual(b["priority_label"], "Tidak tersedia")

    def test_m4_sim_count_does_not_move_operational_score(self):
        """A zone with count=3,sim_count=80 scores exactly like count=3."""
        with_sim = _score([
            {"desa": "A", "count": 3, "sim_count": 80, "elapsed_hours": 2.5},
            {"desa": "B", "count": 80, "elapsed_hours": 100},
        ])
        without_sim = _score([
            {"desa": "A", "count": 3, "elapsed_hours": 2.5},
            {"desa": "B", "count": 80, "elapsed_hours": 100},
        ])
        self.assertEqual(_by_desa(with_sim, "A")["priority_score"],
                         _by_desa(without_sim, "A")["priority_score"])
        self.assertLess(_by_desa(with_sim, "A")["priority_score"],
                        _by_desa(with_sim, "B")["priority_score"])


class PoolIsolationTest(unittest.TestCase):
    """N2: incomplete zones never enter the normalization pool."""

    def test_n2_complete_score_invariant_under_incomplete_peer(self):
        base = _score([
            {"desa": "A", "count": 80, "elapsed_hours": 2.5},
            {"desa": "B", "count": 40, "elapsed_hours": 100},
        ])
        contaminated = _score([
            {"desa": "A", "count": 80, "elapsed_hours": 2.5},
            {"desa": "B", "count": 40, "elapsed_hours": 100},
            {"desa": "C", "count": 40},
            {"desa": "D"},
        ])
        self.assertEqual(_by_desa(base, "A")["priority_score"],
                         _by_desa(contaminated, "A")["priority_score"])
        self.assertEqual(_by_desa(base, "B")["priority_score"],
                         _by_desa(contaminated, "B")["priority_score"])

    def test_incomplete_zone_cannot_become_the_pool_minimum(self):
        """Removing the incomplete zone changes nothing about complete scores."""
        with_peer = _score([
            {"desa": "A", "count": 10, "elapsed_hours": 5},
            {"desa": "B", "count": 10, "elapsed_hours": 5},
            {"desa": "C"},
        ])
        without_peer = _score([
            {"desa": "A", "count": 10, "elapsed_hours": 5},
            {"desa": "B", "count": 10, "elapsed_hours": 5},
        ])
        self.assertEqual(_by_desa(with_peer, "A")["priority_score"],
                         _by_desa(without_peer, "A")["priority_score"])


class DegeneratePoolTest(unittest.TestCase):
    """Empty pool, single zone, identical values: no fabricated 0.75."""

    def test_empty_pool_returns_empty(self):
        self.assertEqual(logistics.calculate_priority_scores([]), [])

    def test_pool_with_only_incomplete_zones_scores_nothing(self):
        scored = _score([{"desa": "A"}, {"desa": "B", "count": 5}], population=None)
        self.assertTrue(all(z["priority_score"] is None for z in scored))
        self.assertTrue(all(z["priority_label"] == "Tidak tersedia" for z in scored))

    def test_single_complete_zone_is_not_given_0_75(self):
        zone = _score([{"desa": "solo", "count": 10, "elapsed_hours": 5}])[0]
        # Neutral 0.5 midpoints on damage/population plus urgency 1.0 at 5h.
        self.assertAlmostEqual(zone["priority_score"], 0.6667, places=4)
        self.assertNotEqual(zone["priority_score"], 0.75)

    def test_identical_values_yield_equal_scores(self):
        scored = _score([
            {"desa": "x", "count": 10, "elapsed_hours": 5},
            {"desa": "y", "count": 10, "elapsed_hours": 5},
        ])
        self.assertEqual(_by_desa(scored, "x")["priority_score"],
                         _by_desa(scored, "y")["priority_score"])


class NoSyntheticPopulationTest(unittest.TestCase):
    """``count=0`` must not invent a population of 4."""

    def test_no_population_is_null_not_four(self):
        zone = _score([{"desa": "A", "count": 0, "elapsed_hours": 5}], population=None)[0]
        self.assertIsNone(zone["population"])
        self.assertIsNone(zone["pop_source"])
        self.assertIsNone(zone["itemized_population"])

    def test_itemized_population_keeps_its_cap_when_worldpop_exists(self):
        zone = _score([{"desa": "A", "count": 5, "elapsed_hours": 5}], population=1000.0)[0]
        # count 5 -> envelope max(5*4,4)=20 vs 5*4.5 -> 22 ; WorldPop 1000 capped
        self.assertEqual(zone["itemized_population"], 22.0)
        self.assertEqual(zone["population"], 1000.0)


class BenchmarkTest(unittest.TestCase):
    """The frontend benchmark covers complete zones only."""

    APP = Path(__file__).resolve().parents[2] / "frontend" / "src" / "App.jsx"

    def test_benchmark_filters_to_three_pillars(self):
        source = self.APP.read_text(encoding="utf-8")
        self.assertIn("z.available_pillars.length === 3", source)
        self.assertIn("Number.isFinite(z.priority_score)", source)

    def test_benchmark_has_no_fabricated_defaults(self):
        source = self.APP.read_text(encoding="utf-8")
        self.assertNotIn("mean: 0.25", source)
        self.assertNotIn("stdDev: 0.05", source)

    def test_benchmark_reports_n_and_says_unavailable(self):
        source = self.APP.read_text(encoding="utf-8")
        self.assertIn("n = ${priorityStats.count} zona dengan 3/3 pilar", source)
        self.assertIn("Tidak ada zona dengan 3/3 pilar", source)

    def test_benchmark_does_not_claim_national_coverage(self):
        source = self.APP.read_text(encoding="utf-8")
        self.assertNotIn("Rata-rata Nasional", source)


class LabelVocabularyTest(unittest.TestCase):
    """Labels come from one vocabulary; legacy payloads are mapped explicitly."""

    APP = Path(__file__).resolve().parents[2] / "frontend" / "src" / "App.jsx"

    def test_legacy_labels_are_mapped(self):
        source = self.APP.read_text(encoding="utf-8")
        for legacy in ("rendah:", "sedang:", "tinggi:"):
            self.assertIn(legacy, source)

    def test_unavailable_label_is_consistent(self):
        scored = _score([{"desa": "A"}], population=None)
        self.assertEqual(scored[0]["priority_label"], "Tidak tersedia")
        self.assertIsNone(scored[0]["priority_score"])

    def test_backend_labels_are_the_three_plus_unavailable(self):
        source = Path(logistics.__file__).read_text(encoding="utf-8")
        for label in ("'Kritis'", "'Siaga'", "'Waspada'", "'Tidak tersedia'"):
            self.assertIn(label, source)


class GuardrailsTest(unittest.TestCase):
    """Weights, rescaling formula, and golden-time curve are untouched."""

    def test_weights_are_one_third(self):
        source = Path(logistics.__file__).read_text(encoding="utf-8")
        self.assertIn("W_DENSITY = 1.0 / 3.0", source)
        self.assertIn("W_POPULATION = 1.0 / 3.0", source)
        self.assertIn("W_URGENCY = 1.0 / 3.0", source)

    def test_rescaling_formula_unchanged(self):
        source = Path(logistics.__file__).read_text(encoding="utf-8")
        self.assertIn("0.15 + ((raw_scores[i] - min_s) / (max_s - min_s)) * 0.83", source)

    def test_golden_time_curve_unchanged(self):
        scored = _score([
            {"desa": "a", "count": 10, "elapsed_hours": 2},
            {"desa": "b", "count": 20, "elapsed_hours": 48},
            {"desa": "c", "count": 30, "elapsed_hours": 200},
        ])
        prov = {z["desa"]: z["priority_pillars_provenance"]["waktu_kritis"]["normalized"] for z in scored}
        self.assertEqual(prov["a"], 1.0)
        self.assertAlmostEqual(prov["b"], 0.80 - (24 / 48.0) * 0.25, places=4)
        self.assertGreater(prov["a"], prov["b"])
        self.assertGreater(prov["b"], prov["c"])


if __name__ == "__main__":
    unittest.main()
