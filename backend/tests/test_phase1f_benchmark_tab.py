"""Phase 1F — Benchmark MCDA dashboard tab (frontend only)."""

from __future__ import annotations

import re
import unittest
from pathlib import Path


APP = Path(__file__).resolve().parents[2] / "frontend" / "src" / "App.jsx"


class TabStructureTest(unittest.TestCase):
    """Four nav tabs in the required order; existing ones preserved."""

    def setUp(self):
        self.source = APP.read_text(encoding="utf-8")

    def _nav_labels(self):
        nav = self.source.split('<nav className="tactical-nav-group">', 1)[1].split('</nav>', 1)[0]
        return re.findall(r"<span>(.*?)</span>", nav)

    def test_four_tabs_in_order(self):
        self.assertEqual(
            self._nav_labels(),
            ["Peta Operasi Spasial", "Matriks Komoditas", "Audit Model", "Benchmark MCDA"],
        )

    def test_benchmark_tab_is_after_audit_model(self):
        labels = self._nav_labels()
        self.assertEqual(labels.index("Benchmark MCDA"), labels.index("Audit Model") + 1)

    def test_benchmark_nav_sets_its_own_state(self):
        self.assertIn("setActiveNav('benchmark')", self.source)

    def test_existing_tabs_still_render(self):
        for nav in ("peta", "prediksi", "model"):
            self.assertIn(f"activeNav === '{nav}' &&", self.source)

    def test_benchmark_view_exists(self):
        self.assertIn("activeNav === 'benchmark' &&", self.source)


class ReuseTest(unittest.TestCase):
    """The tab reuses existing memos; it never calls the backend again."""

    def setUp(self):
        self.source = APP.read_text(encoding="utf-8")
        self.view = self.source.split("activeNav === 'benchmark' &&", 1)[1].split("</main>", 1)[0]

    def test_reuses_existing_stats_memos(self):
        for memo in ("priorityStats.count", "priorityStats.mean", "priorityStats.median",
                     "priorityStats.max", "scoreHistogram", "categoryCounts", "drilldownZones"):
            self.assertIn(memo, self.view)

    def test_no_new_fetch_or_axios_in_view(self):
        self.assertNotIn("axios.", self.view)
        self.assertNotIn("fetch(", self.view)

    def test_no_new_state_declared_in_view(self):
        self.assertNotIn("useState(", self.view)

    def test_no_new_effect_in_view(self):
        self.assertNotIn("useEffect(", self.view)

    def test_no_global_listener_or_timer(self):
        self.assertNotIn("addEventListener", self.view)
        self.assertNotIn("setInterval", self.view)
        self.assertNotIn("setTimeout", self.view)


class VisualizationTest(unittest.TestCase):
    """Histogram, categories, drilldown and quality note are present."""

    def setUp(self):
        self.source = APP.read_text(encoding="utf-8")
        self.view = self.source.split("activeNav === 'benchmark' &&", 1)[1].split("</main>", 1)[0]

    def test_histogram_renders_ten_bins(self):
        self.assertIn("scoreHistogram.map", self.view)
        self.assertIn("bin.lo.toFixed(1)", self.view)
        self.assertIn("bin.count", self.view)

    def test_histogram_axis_labels(self):
        self.assertIn("Distribusi Skor MCDA", self.view)
        self.assertIn("10 interval", self.view)

    def test_category_bars_are_clickable(self):
        self.assertIn("setBenchmarkCategory(isActive ? null : cat)", self.view)
        self.assertIn("aria-pressed={isActive}", self.view)

    def test_drilldown_shows_name_score_category_and_pillars(self):
        self.assertIn("z.desa || 'Wilayah Teridentifikasi'", self.view)
        self.assertIn("Number(z.priority_score).toFixed(4)", self.view)
        self.assertIn("z.priority_label", self.view)
        for pillar in ("kerusakan_fisik", "demografi_terdampak", "waktu_kritis"):
            self.assertIn(f"statusOf('{pillar}')", self.view)

    def test_drilldown_has_close_control(self):
        self.assertIn("setBenchmarkCategory(null)", self.view)
        self.assertIn("Tutup", self.view)

    def test_drilldown_is_height_limited(self):
        self.assertIn("maxHeight", self.view)
        self.assertIn("overflowY: 'auto'", self.view)

    def test_empty_state_present(self):
        self.assertIn("Tidak tersedia — belum ada zona dengan 3/3 pilar", self.view)

    def test_quality_information_present(self):
        self.assertIn("zona masuk benchmark", self.view)
        self.assertIn("tidak memenuhi kelengkapan 3/3 pilar", self.view)
        self.assertIn("prioritas indikatif berbasis proxy", self.view)

    def test_no_dummy_data(self):
        for forbidden in ("DUMMY", "sampleZones", "benchmarkDemo", "fakeZones"):
            self.assertNotIn(forbidden, self.view)


class NoDuplicateRenderingTest(unittest.TestCase):
    """The benchmark block exists only in the new tab."""

    def test_benchmark_card_removed_from_sidebar(self):
        source = APP.read_text(encoding="utf-8")
        self.assertEqual(source.count("Benchmark Zona Lengkap MCDA"), 1)
        self.assertEqual(source.count("Benchmark Zona Lengkap"), 1)

    def test_sidebar_stat_tab_still_renders_province_ranking(self):
        source = APP.read_text(encoding="utf-8")
        stat = source.split("sidebarTab === 'stat' &&", 1)[1]
        self.assertIn("prov-ranking-card", stat)

    def test_single_category_counts_object(self):
        source = APP.read_text(encoding="utf-8")
        self.assertEqual(source.count("const counts = { Kritis: 0, Siaga: 0, Waspada: 0 }"), 1)

    def test_single_histogram_memo(self):
        source = APP.read_text(encoding="utf-8")
        self.assertEqual(source.count("const scoreHistogram = useMemo("), 1)

    def test_single_stats_memo(self):
        source = APP.read_text(encoding="utf-8")
        self.assertEqual(source.count("const priorityStats = useMemo("), 1)


if __name__ == "__main__":
    unittest.main()
