"""Phase 1D — population provenance, MCDA semantics, benchmark visualization.

Pins that ``itemized_population`` is labelled as derived from report points, that
WorldPop/Dukcapil/report points are never conflated, and that the benchmark
statistics and charts read only complete 3/3 zones.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from services import logistics


APP = Path(__file__).resolve().parents[2] / "frontend" / "src" / "App.jsx"


def _score(zones, population=5000.0):
    with mock.patch.object(logistics, "get_population_for_desa", lambda _n, _p: population):
        return logistics.calculate_priority_scores([dict(z) for z in zones])


class ItemizedPopulationProvenanceTest(unittest.TestCase):
    """``count x 4`` lives only in the model input, labelled honestly."""

    def test_worldpop_capped_keeps_worldpop_label(self):
        zone = _score([{"desa": "A", "count": 300, "elapsed_hours": 5}], population=1000.0)[0]
        self.assertEqual(zone["itemized_pop_source"], "WorldPop")

    def test_capped_value_is_labelled_from_report_points(self):
        zone = _score([{"desa": "A", "count": 5, "elapsed_hours": 5}], population=1000.0)[0]
        self.assertEqual(zone["itemized_population"], 22.0)
        self.assertEqual(zone["itemized_pop_source"], "estimated_from_report_points")

    def test_no_estimasi_kk_label_anywhere(self):
        zone = _score([{"desa": "A", "count": 5, "elapsed_hours": 5}], population=1000.0)[0]
        self.assertNotEqual(zone.get("itemized_pop_source"), "Estimasi KK")
        self.assertNotEqual(zone.get("pop_source"), "Estimasi KK")
        source = Path(logistics.__file__).read_text(encoding="utf-8")
        self.assertNotIn("itemized_pop_source'] = 'Estimasi KK'", source)

    def test_report_point_estimate_never_reaches_the_mcda_pillar(self):
        zone = _score([{"desa": "A", "count": 5, "elapsed_hours": 5}], population=1000.0)[0]
        self.assertEqual(zone["priority_pillars_provenance"]["demografi_terdampak"]["value"], 1000.0)
        self.assertNotEqual(zone["priority_pillars_provenance"]["demografi_terdampak"]["value"],
                            zone["itemized_population"])

    def test_itemized_population_is_none_without_worldpop(self):
        zone = _score([{"desa": "A", "count": 5, "elapsed_hours": 5}], population=None)[0]
        self.assertIsNone(zone["itemized_population"])
        self.assertIsNone(zone["itemized_pop_source"])


class PopulationSourceSeparationTest(unittest.TestCase):
    """WorldPop, Dukcapil, and report points are three different things."""

    def test_worldpop_is_a_population_estimate_not_affected_people(self):
        zone = _score([{"desa": "A", "count": 10, "elapsed_hours": 5}], population=1000.0)[0]
        prov = zone["priority_pillars_provenance"]["demografi_terdampak"]
        self.assertEqual(prov["status"], "estimated")
        self.assertIn("not a KK count", prov["measure"])
        self.assertNotIn("terdampak", prov["measure"].lower())

    def test_no_kk_estimate_pillar_when_worldpop_absent(self):
        zone = _score([{"desa": "A", "count": 10, "elapsed_hours": 5}], population=None)[0]
        prov = zone["priority_pillars_provenance"]["demografi_terdampak"]
        self.assertIsNone(prov["value"])
        self.assertIn("no estimate was invented", prov["measure"])

    def test_damage_pillar_is_report_points_not_verified_buildings(self):
        zone = _score([{"desa": "A", "count": 10, "elapsed_hours": 5}])[0]
        prov = zone["priority_pillars_provenance"]["kerusakan_fisik"]
        self.assertEqual(prov["source"], "geo-referenced report points")
        self.assertIn("not verified building damage", prov["measure"])

    def test_dukcapil_never_appears_as_an_affected_count(self):
        """The module never reads administrative KK as a pillar or model input."""
        source = Path(logistics.__file__).read_text(encoding="utf-8")
        self.assertNotIn("fact_households", source)
        self.assertIn('read_published("fact_population")', source)
        for line in source.splitlines():
            if "dukcapil" in line.lower():
                # Only prose may mention it; never an assignment feeding a value.
                self.assertNotIn("=", line, f"dukcapil appears in code: {line.strip()}")


class BenchmarkStatisticTest(unittest.TestCase):
    """The frontend benchmark reads only complete 3/3 zones."""

    def test_filter_requires_three_pillars(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("z.available_pillars.length === 3", source)

    def test_filter_excludes_non_finite_and_simulation(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("Number.isFinite(z.priority_score)", source)
        self.assertIn("z.prediction_source !== 'simulation'", source)

    def test_filter_requires_a_valid_label(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("['Kritis', 'Siaga', 'Waspada'].includes(z.priority_label)", source)

    def test_statistics_include_mean_median_max_n(self):
        source = APP.read_text(encoding="utf-8")
        for key in ("priorityStats.mean", "priorityStats.median", "priorityStats.max",
                    "priorityStats.count"):
            self.assertIn(key, source)
        self.assertIn("priorityStats.stdDev", source)

    def test_empty_pool_returns_nulls_not_zero(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("mean: null, median: null, stdDev: null, min: null, max: null, count: 0", source)
        self.assertNotIn("mean: 0.25", source)


class HistogramAndCategoryTest(unittest.TestCase):
    """Histogram and categories cover the same valid population."""

    def test_histogram_uses_ten_fixed_bins(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("length: 10", source)
        self.assertIn("bins[Math.floor(s * 10)].count += 1", source)

    def test_histogram_reads_only_valid_zones(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("for (const z of priorityStats.zones || [])", source)

    def test_categories_are_the_three_labels(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("const counts = { Kritis: 0, Siaga: 0, Waspada: 0 }", source)

    def test_category_counts_sum_to_valid_count(self):
        """A valid zone carries exactly one of the three labels."""
        zones = _score([
            {"desa": "A", "count": 80, "elapsed_hours": 2.5},
            {"desa": "B", "count": 40, "elapsed_hours": 10},
            {"desa": "C", "count": 10, "elapsed_hours": 60},
            {"desa": "D", "count": 5},
        ])
        valid = [z for z in zones if z["priority_score"] is not None]
        labels = [z["priority_label"] for z in valid]
        self.assertEqual(len(labels), len(valid))
        self.assertTrue(all(l in ("Kritis", "Siaga", "Waspada") for l in labels))

    def test_benchmark_title_and_coverage_note(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("Benchmark Zona Lengkap", source)
        self.assertIn("bukan seluruh Indonesia", source)
        self.assertNotIn("Rata-rata Nasional", source)


class EmptyStateTest(unittest.TestCase):
    """No valid zone yields an explicit empty state, never a chart of zeros."""

    def test_empty_state_text_present(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("Tidak tersedia — belum ada zona dengan 3/3 pilar", source)

    def test_backend_pool_of_incomplete_zones_has_no_scores(self):
        zones = _score([{"desa": "A"}, {"desa": "B", "count": 5}], population=None)
        self.assertTrue(all(z["priority_score"] is None for z in zones))
        self.assertTrue(all(z["priority_label"] == "Tidak tersedia" for z in zones))


class PoolScaleTest(unittest.TestCase):
    """Pool-relative scores are documented, not silently equal across sizes."""

    def test_single_zone_score_differs_from_pair_member(self):
        solo = _score([{"desa": "A", "count": 80, "elapsed_hours": 2.5}])[0]["priority_score"]
        pair = _score([
            {"desa": "A", "count": 80, "elapsed_hours": 2.5},
            {"desa": "B", "count": 40, "elapsed_hours": 10},
        ])
        a_in_pair = next(z for z in pair if z["desa"] == "A")["priority_score"]
        self.assertNotAlmostEqual(solo, a_in_pair, places=4)

    def test_pool_relative_scale_is_min_max_bounded(self):
        """Within one pool the max is 0.98 and the min 0.15 by construction."""
        scored = _score([
            {"desa": "A", "count": 80, "elapsed_hours": 2.5},
            {"desa": "B", "count": 40, "elapsed_hours": 10},
            {"desa": "C", "count": 20, "elapsed_hours": 30},
        ])
        scores = [z["priority_score"] for z in scored]
        self.assertAlmostEqual(max(scores), 0.98, places=4)
        self.assertAlmostEqual(min(scores), 0.15, places=4)


class LabelAuditTest(unittest.TestCase):
    """UI labels never claim WorldPop is affected people or KK."""

    def test_no_kk_terdampak_from_report_points(self):
        source = APP.read_text(encoding="utf-8")
        self.assertNotIn("KK Terdampak · Estimasi KK", source)
        self.assertIn("titik laporan · bukan KK terdampak", source)

    def test_no_estimasi_kk_label_in_frontend(self):
        source = APP.read_text(encoding="utf-8")
        self.assertNotIn("Estimasi KK ×", source)
        self.assertNotIn("Estimasi KK x", source)

    def test_worldpop_labeled_as_area_estimate(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("estimasi populasi wilayah", source)
        self.assertIn("bukan penduduk terdampak", source)


if __name__ == "__main__":
    unittest.main()
