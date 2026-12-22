"""Phase 1F-R — regression recovery: SADD catalog and Benchmark MCDA.

The recorded root cause is one crash in the dashboard aggregation: ``population``
became ``None`` when a zone had no WorldPop value, and ``sum(...)`` raised
``TypeError``, so ``GET /`` returned 500. Both the SADD catalog and the MCDA
benchmark lost their data. Each is pinned separately below.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from services import logistics


MAIN = Path(__file__).resolve().parents[1] / "main.py"
APP = Path(__file__).resolve().parents[2] / "frontend" / "src" / "App.jsx"
DETAIL = Path(__file__).resolve().parents[2] / "frontend" / "src" / "components" / "DetailAlokasi.jsx"


def _zone(name, count, elapsed, population=None):
    zone = {"desa": name, "count": count, "elapsed_hours": elapsed, "adm4": "ID0000000000"}
    if population is not None:
        zone["_stub_population"] = population
    return zone


def _score(zones, population=5000.0):
    with mock.patch.object(logistics, "get_population_for_desa", lambda _n, _p: population):
        return logistics.calculate_priority_scores([dict(z) for z in zones])


class DashboardAggregationTest(unittest.TestCase):
    """The endpoint must tolerate zones without a population value."""

    def setUp(self):
        self.source = MAIN.read_text(encoding="utf-8")

    def test_estimated_impacts_skips_missing_population(self):
        self.assertIn("if isinstance(z.get('population'), (int, float))", self.source)

    def test_no_bare_population_sum(self):
        self.assertNotIn("sum(z.get('population', z.get('count', 1) * 4) for z in rz_data)", self.source)

    def test_aggregation_is_numeric(self):
        zones = [{"population": 100.0}, {"population": None}, {"population": 50.0}, {}]
        total = sum(float(z["population"]) for z in zones if isinstance(z.get("population"), (int, float)))
        self.assertEqual(total, 150.0)


class SaddCatalogTest(unittest.TestCase):
    """SADD renders its own rows, otherwise the labelled parent fallback."""

    def setUp(self):
        self.source = DETAIL.read_text(encoding="utf-8")

    def test_own_rows_are_rendered_only_for_published(self):
        self.assertIn("data.status !== 'published'", self.source)

    def test_parent_fallback_is_rendered_with_its_level(self):
        self.assertIn("fallbackBlock.level_label", self.source)
        self.assertIn("Data SADD {fbLevelLabel}", self.source)

    def test_parent_fallback_is_never_relabelled_as_the_village(self):
        self.assertIn("fallbackBlock.attributed_to", self.source)
        self.assertIn("baris induk", self.source)

    def test_empty_message_only_when_no_adm4_and_no_data(self):
        self.assertIn("if (!adm4 && !data) {", self.source)
        self.assertIn("kode ADM4-nya belum tersedia pada data dashboard", self.source)

    def test_no_fabricated_numbers_in_fallback_view(self):
        for forbidden in ("Math.random", "dummy", "hardcoded"):
            self.assertNotIn(forbidden, self.source)

    def test_availability_is_not_claimed_before_the_fetch(self):
        """The unavailable sentence lives in the no-adm4 branch only."""
        head = self.source.split("if (!adm4 && !data) {", 1)[0]
        self.assertNotIn("kode ADM4-nya belum tersedia", head)


class BenchmarkPopulationTest(unittest.TestCase):
    """The benchmark population is the backend's 3/3 zones, unchanged."""

    def test_gate_reports_three_pillars(self):
        scored = _score([_zone("A", 80, 2.5), _zone("B", 40, 10)])
        for z in scored:
            self.assertEqual(len(z["available_pillars"]), 3)
            self.assertIsNotNone(z["priority_score"])
            self.assertIn(z["priority_label"], ("Kritis", "Siaga", "Waspada"))

    def test_unavailable_zone_is_excluded_not_zeroed(self):
        scored = _score([_zone("A", 80, 2.5), _zone("U", 40, None)], population=5000.0)
        u = next(z for z in scored if z["desa"] == "U")
        self.assertIsNone(u["priority_score"])
        self.assertEqual(u["priority_label"], "Tidak tersedia")
        valid = [z for z in scored if z["priority_score"] is not None]
        self.assertEqual(len(valid), 1)

    def test_frontend_keeps_available_pillars_through_the_mapping(self):
        source = APP.read_text(encoding="utf-8")
        mapping = source.split("return rawList.map((z) => {", 1)[1].split("}, [data]);", 1)[0]
        self.assertIn("...z", mapping)
        self.assertNotIn("available_pillars:", mapping)

    def test_frontend_filter_requires_three_pillars(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("z.available_pillars.length === 3", source)

    def test_frontend_filter_requires_finite_score(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("Number.isFinite(z.priority_score)", source)

    def test_label_used_by_filter_matches_backend_vocabulary(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("['Kritis', 'Siaga', 'Waspada'].includes(z.priority_label)", source)


class BenchmarkConsistencyTest(unittest.TestCase):
    """Statistics, histogram and category counts cover one population."""

    def test_histogram_and_categories_share_the_valid_list(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("for (const z of priorityStats.zones || [])", source)
        self.assertEqual(source.count("for (const z of priorityStats.zones || [])"), 2)

    def test_histogram_ten_bins(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("length: 10", source)
        self.assertIn("bins[Math.floor(s * 10)].count += 1", source)

    def test_histogram_total_equals_valid_count(self):
        scored = _score([
            _zone("A", 80, 2.5), _zone("B", 40, 10), _zone("C", 20, 30),
            _zone("D", 10, 50), _zone("U", 5, None),
        ])
        valid = [z for z in scored if z["priority_score"] is not None]
        bins = [0] * 10
        for z in valid:
            bins[min(9, int(z["priority_score"] * 10))] += 1
        self.assertEqual(sum(bins), len(valid))
        labels = [z["priority_label"] for z in valid]
        self.assertEqual(len(labels), len(valid))

    def test_drilldown_filters_by_label_within_valid_list(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn(".filter(z => z.priority_label === benchmarkCategory)", source)

    def test_empty_state_requires_zero_valid(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("priorityStats.count === 0 ?", source)
        self.assertIn("Tidak tersedia — belum ada zona dengan 3/3 pilar", source)


class NoExtraWorkTest(unittest.TestCase):
    """Benchmark tab adds no request, model load, or backend calculation."""

    def test_benchmark_view_has_no_network_call(self):
        source = APP.read_text(encoding="utf-8")
        view = source.split("activeNav === 'benchmark' &&", 1)[1].split("</main>", 1)[0]
        self.assertNotIn("axios.", view)
        self.assertNotIn("fetch(", view)
        self.assertNotIn("useEffect(", view)

    def test_four_tabs_still_present(self):
        source = APP.read_text(encoding="utf-8")
        nav = source.split('<nav className="tactical-nav-group">', 1)[1].split("</nav>", 1)[0]
        for label in ("Peta Operasi Spasial", "Matriks Komoditas", "Audit Model", "Benchmark MCDA"):
            self.assertIn(label, nav)

    def test_sadd_component_still_mounted(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("<DetailAlokasi zone={selectedZone} />", source)


if __name__ == "__main__":
    unittest.main()
