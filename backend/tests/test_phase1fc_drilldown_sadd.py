"""Phase 1F-C — drilldown and SADD regression verification.

Read-only: exercises the published catalog and the already-shipped frontend
behaviour. No dummy zones, no synthetic scores, no fallback-rule changes.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "frontend" / "src" / "App.jsx"
DETAIL = Path(__file__).resolve().parents[2] / "frontend" / "src" / "components" / "DetailAlokasi.jsx"

VALID_LABELS = ("Kritis", "Siaga", "Waspada")


def _is_benchmark_valid(zone):
    """Mirror of the frontend filter, applied to backend rows."""
    return (
        isinstance(zone.get("priority_score"), (int, float))
        and isinstance(zone.get("available_pillars"), list)
        and len(zone["available_pillars"]) == 3
        and zone.get("priority_label") in VALID_LABELS
        and zone.get("prediction_source") != "simulation"
    )


def _drilldown(valid_zones, category):
    return sorted(
        [z for z in valid_zones if z["priority_label"] == category],
        key=lambda z: -z["priority_score"],
    )


class DrilldownPredicateTest(unittest.TestCase):
    """The three categories partition the valid population exactly."""

    def setUp(self):
        self.valid = [
            {"desa": "a", "priority_score": 0.98, "priority_label": "Kritis",
             "available_pillars": ["k", "d", "w"]},
            {"desa": "b", "priority_score": 0.70, "priority_label": "Siaga",
             "available_pillars": ["k", "d", "w"]},
            {"desa": "c", "priority_score": 0.20, "priority_label": "Waspada",
             "available_pillars": ["k", "d", "w"]},
            {"desa": "null", "priority_score": None, "priority_label": "Tidak tersedia",
             "available_pillars": ["k", "d"]},
            {"desa": "partial", "priority_score": 0.55, "priority_label": "Siaga",
             "available_pillars": ["k", "d"]},
            {"desa": "sim", "priority_score": 0.60, "priority_label": "Siaga",
             "available_pillars": ["k", "d", "w"], "prediction_source": "simulation"},
        ]
        self.kept = [z for z in self.valid if _is_benchmark_valid(z)]

    def test_only_three_pillar_zones_are_kept(self):
        self.assertEqual([z["desa"] for z in self.kept], ["a", "b", "c"])

    def test_null_score_is_not_zero(self):
        self.assertNotIn("null", [z["desa"] for z in self.kept])

    def test_partial_pillar_zone_excluded(self):
        self.assertNotIn("partial", [z["desa"] for z in self.kept])

    def test_simulation_excluded(self):
        self.assertNotIn("sim", [z["desa"] for z in self.kept])

    def test_sums_of_categories_equal_valid_count(self):
        total = sum(len(_drilldown(self.kept, c)) for c in VALID_LABELS)
        self.assertEqual(total, len(self.kept))

    def test_each_category_returns_its_own_zones(self):
        self.assertEqual([z["desa"] for z in _drilldown(self.kept, "Kritis")], ["a"])
        self.assertEqual([z["desa"] for z in _drilldown(self.kept, "Siaga")], ["b"])
        self.assertEqual([z["desa"] for z in _drilldown(self.kept, "Waspada")], ["c"])

    def test_empty_category_is_reported_not_faked(self):
        narrowed = [z for z in self.kept if z["priority_label"] != "Waspada"]
        self.assertEqual(_drilldown(narrowed, "Waspada"), [])

    def test_drilldown_is_sorted_descending(self):
        rows = _drilldown([
            {"desa": "lo", "priority_score": 0.66, "priority_label": "Kritis", "available_pillars": ["k", "d", "w"]},
            {"desa": "hi", "priority_score": 0.97, "priority_label": "Kritis", "available_pillars": ["k", "d", "w"]},
        ], "Kritis")
        self.assertEqual([z["desa"] for z in rows], ["hi", "lo"])


class DrilldownUiTest(unittest.TestCase):
    """The tab keeps three openable categories and a close control."""

    def setUp(self):
        self.source = APP.read_text(encoding="utf-8")
        self.view = self.source.split("activeNav === 'benchmark' &&", 1)[1].split("</main>", 1)[0]

    def test_three_categories_present(self):
        for cat in VALID_LABELS:
            self.assertIn(cat, self.view)

    def test_category_toggles_open_and_close(self):
        self.assertIn("setBenchmarkCategory(isActive ? null : cat)", self.view)
        self.assertIn("setBenchmarkCategory(null)", self.view)

    def test_switching_category_replaces_the_list(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn(".filter(z => z.priority_label === benchmarkCategory)", source)
        self.assertIn("drilldownZones.map", self.view)

    def test_row_shows_name_score_and_pillar_status(self):
        self.assertIn("z.desa || 'Wilayah Teridentifikasi'", self.view)
        self.assertIn("Number(z.priority_score).toFixed(4)", self.view)
        for pillar in ("kerusakan_fisik", "demografi_terdampak", "waktu_kritis"):
            self.assertIn(f"statusOf('{pillar}')", self.view)

    def test_counts_come_from_the_same_valid_population(self):
        self.assertIn("categoryCounts[cat]", self.view)
        self.assertIn("priorityStats.count", self.view)
        source = APP.read_text(encoding="utf-8")
        self.assertEqual(source.count("for (const z of priorityStats.zones || [])"), 2)

    def test_no_dummy_zones(self):
        for forbidden in ("DUMMY", "sampleZones", "fakeZones"):
            self.assertNotIn(forbidden, self.view)


class SaddChainTest(unittest.TestCase):
    """The real published catalog resolves desa -> kecamatan -> kabupaten -> provinsi."""

    @classmethod
    def setUpClass(cls):
        from integration.store import IntegrationStore
        from integration import needs_view
        from integration.region_hierarchy import RegionHierarchy

        cls.nv = needs_view
        cls.store = IntegrationStore(paths=None)
        cls.doc = cls.store.read_published("fact_needs")
        cls.by_region = needs_view.index_by_region(cls.doc, registry=getattr(cls.store, "registry", None))
        cls.by_level = needs_view.index_by_level(cls.doc, registry=getattr(cls.store, "registry", None))
        cls.hierarchy = RegionHierarchy.load()
        cls.desa_codes = cls.hierarchy.codes("desa")

    def test_catalog_is_published(self):
        self.assertTrue(self.doc)
        self.assertEqual(self.by_region, {k: v for k, v in self.by_region.items()})
        self.assertGreater(len(self.by_region), 0)

    def test_own_adm4_rows_win_over_any_parent(self):
        code, rows = next(iter(self.by_region.items()))
        view = self.nv.village_needs(self.store, code, hierarchy=self.hierarchy)
        self.assertEqual(view["status"], "published")
        self.assertIsNone(view["fallback"])
        self.assertEqual(len(view["items"]), len(rows))

    def test_kecamatan_fallback_is_used_when_present(self):
        kec = next(iter(self.by_level["kecamatan"]))
        digits = kec[2:]
        candidates = [d for d in self.desa_codes
                      if d[2:].startswith(digits) and d not in self.by_region]
        self.assertTrue(candidates, "no village under a kecamatan with rows")
        fallback = self.nv.fallback_for(self.store, candidates[0])
        self.assertIsNotNone(fallback)
        self.assertEqual(fallback["level"], "kecamatan")
        self.assertEqual(fallback["attributed_to"], kec)
        self.assertGreater(len(fallback["items"]), 0)

    def test_kabupaten_fallback_when_no_kecamatan_rows(self):
        kab = next(iter(self.by_level["kabupaten"]))
        sample = [d for d in self.desa_codes
                  if d[2:].startswith(kab[2:]) and d not in self.by_region][:40]
        self.assertTrue(sample, "no village under this kabupaten")
        found = None
        for code in sample:
            fallback = self.nv.fallback_for(self.store, code)
            if fallback["level"] == "kabupaten":
                found = fallback
                break
        self.assertIsNotNone(found, "no village resolving at kabupaten")
        self.assertEqual(found["attributed_to"], kab)

    def test_provinsi_is_the_last_resort(self):
        prov = next(iter(self.by_level["provinsi"]))
        sample = [d for d in self.desa_codes
                  if d[2:].startswith(prov[2:]) and d not in self.by_region][:40]
        self.assertTrue(sample, "no village under this provinsi")
        found = None
        for code in sample:
            fallback = self.nv.fallback_for(self.store, code)
            if fallback["level"] == "provinsi":
                found = fallback
                break
        self.assertIsNotNone(found)
        self.assertEqual(found["attributed_to"], prov)

    def test_fallback_never_relabels_the_ancestor_as_the_village(self):
        code = next(d for d in self.desa_codes if d not in self.by_region)
        fallback = self.nv.fallback_for(self.store, code)
        self.assertNotEqual(fallback["attributed_to"], code)
        self.assertEqual(fallback["requested_code"], code)
        self.assertTrue(all(r["admin_code"] == fallback["attributed_to"] for r in fallback["items"]))

    def test_absent_levels_are_skipped_not_invented(self):
        """A fallback's level must be a level that actually carries rows."""
        code = next(d for d in self.desa_codes if d not in self.by_region)
        fallback = self.nv.fallback_for(self.store, code)
        self.assertIn(fallback["attributed_to"], self.by_level[fallback["level"]])

    def test_partial_catalog_keeps_its_present_items(self):
        partial = min(self.by_region.items(), key=lambda kv: len(kv[1]))
        code, rows = partial
        view = self.nv.village_needs(self.store, code, hierarchy=self.hierarchy)
        self.assertEqual(view["status"], "published")
        self.assertEqual(len(view["items"]), len(rows))
        self.assertLess(len(rows), 107)
        present = {r["category_code"] for r in rows}
        self.assertEqual({i["category_code"] for i in view["items"]}, present)

    def test_zero_values_survive_the_view(self):
        zero_rows = [r for v in self.by_region.values() for r in v if r.get("value") == 0]
        self.assertTrue(zero_rows, "published catalog has no zero-valued rows")
        code = next(c for c, v in self.by_region.items()
                    if any(r.get("value") == 0 for r in v))
        view = self.nv.village_needs(self.store, code, hierarchy=self.hierarchy)
        self.assertTrue(any(i["value"] == 0 for i in view["items"]))


class SaddUiTest(unittest.TestCase):
    """The panel renders own rows, labelled parent fallback, and zeroes as zero."""

    def setUp(self):
        self.source = DETAIL.read_text(encoding="utf-8")

    def test_published_rows_render_in_their_own_table(self):
        self.assertIn("data.status !== 'published'", self.source)

    def test_parent_fallback_carries_its_level_and_origin(self):
        self.assertIn("Data SADD {fbLevelLabel}", self.source)
        self.assertIn("fallbackBlock.attributed_to", self.source)
        self.assertIn("baris induk", self.source)

    def test_unavailable_message_only_after_the_fetch(self):
        head = self.source.split("if (!adm4 && !data) {", 1)[0]
        self.assertNotIn("belum dipublikasikan", head)

    def test_no_synthetic_values(self):
        for forbidden in ("Math.random", "dummy", "invented"):
            self.assertNotIn(forbidden, self.source)

    def test_sadd_never_borrows_a_neighbour(self):
        self.assertIn("disalin dari desa lain", self.source)
        self.assertIn("dipinjam dari desa lain", self.source)


class GuardrailTest(unittest.TestCase):
    """Four tabs, no extra request, no new MCDA maths."""

    def setUp(self):
        self.source = APP.read_text(encoding="utf-8")

    def test_four_tabs(self):
        nav = self.source.split('<nav className="tactical-nav-group">', 1)[1].split("</nav>", 1)[0]
        self.assertEqual(re.findall(r"<span>(.*?)</span>", nav),
                         ["Peta Operasi Spasial", "Matriks Komoditas", "Audit Model", "Benchmark MCDA"])

    def test_benchmark_view_has_no_request(self):
        view = self.source.split("activeNav === 'benchmark' &&", 1)[1].split("</main>", 1)[0]
        for forbidden in ("axios.", "fetch(", "useEffect(", "useState("):
            self.assertNotIn(forbidden, view)

    def test_score_formula_absent_from_frontend(self):
        for formula in ("0.18 +", "0.78", "rawScores", "minRaw", "maxRaw"):
            self.assertNotIn(formula, self.source)


if __name__ == "__main__":
    unittest.main()
