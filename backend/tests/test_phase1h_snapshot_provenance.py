"""Phase 1H — snapshot provenance: generated_at, pool_sha256, temporal identity."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from main import (
    NORMALIZATION_METHOD,
    SNAPSHOT_VERSION,
    _benchmark_pool,
    _canonical_number,
    _snapshot_metadata,
)

APP = Path(__file__).resolve().parents[2] / "frontend" / "src" / "App.jsx"
DETAIL = Path(__file__).resolve().parents[2] / "frontend" / "src" / "components" / "DetailAlokasi.jsx"
STAMP = "2026-12-15T00:00:00+00:00"


def _zone(code, damage, population, elapsed, *, score=0.5):
    return {
        "adm4_code": code,
        "priority_score": score,
        "priority_pillars_provenance": {
            "kerusakan_fisik": {"status": "observed", "value": damage},
            "demografi_terdampak": {"status": "estimated", "value": population},
            "waktu_kritis": {"status": "observed", "value": elapsed},
        },
    }


def _incomplete(code):
    return {
        "adm4_code": code,
        "priority_score": None,
        "priority_pillars_provenance": {
            "kerusakan_fisik": {"status": "unavailable", "value": None},
            "demografi_terdampak": {"status": "estimated", "value": 100},
            "waktu_kritis": {"status": "observed", "value": 1},
        },
    }


def _hash(zones):
    return _snapshot_metadata(zones, generated_at=STAMP)["pool_sha256"]


class GeneratedAtTest(unittest.TestCase):
    """One explicit UTC timestamp per snapshot."""

    def test_timestamp_carries_explicit_utc_offset(self):
        meta = _snapshot_metadata([_zone("ID1", 1, 1, 1)], generated_at=STAMP)
        self.assertTrue(meta["generated_at"].endswith("+00:00"))

    def test_timestamp_is_identical_for_every_field_of_one_snapshot(self):
        meta = _snapshot_metadata([_zone("ID1", 1, 1, 1)], generated_at=STAMP)
        self.assertEqual(meta["generated_at"], STAMP)

    def test_metadata_carries_version_and_method(self):
        meta = _snapshot_metadata([_zone("ID1", 1, 1, 1)], generated_at=STAMP)
        self.assertEqual(meta["snapshot_version"], SNAPSHOT_VERSION)
        self.assertEqual(meta["normalization_method"], NORMALIZATION_METHOD)

    def test_method_names_the_production_relative_pool(self):
        self.assertIn("minmax", NORMALIZATION_METHOD)
        self.assertIn("pool", NORMALIZATION_METHOD)

    def test_payload_builds_metadata_from_utc_now(self):
        source = Path(__file__).resolve().parents[1] / "main.py"
        text = source.read_text(encoding="utf-8")
        self.assertIn('generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds")', text)
        self.assertIn("from datetime import datetime, timezone", text)


class PoolHashTest(unittest.TestCase):
    """Deterministic identity of the scoring pool."""

    def setUp(self):
        self.pool = [_zone("ID1102011004", 80, 5000, 2.5), _zone("ID1103020002", 40, 3000, 10)]

    def test_identical_inputs_give_identical_hash(self):
        self.assertEqual(_hash(self.pool), _hash([dict(z) for z in self.pool]))

    def test_order_does_not_change_hash(self):
        self.assertEqual(_hash(self.pool), _hash(list(reversed(self.pool))))

    def test_adding_a_member_changes_hash(self):
        self.assertNotEqual(_hash(self.pool), _hash(self.pool + [_zone("ID3201010001", 1, 100, 1)]))

    def test_removing_a_member_changes_hash(self):
        self.assertNotEqual(_hash(self.pool), _hash(self.pool[:1]))

    def test_changing_a_pillar_value_changes_hash(self):
        mutated = [_zone("ID1102011004", 81, 5000, 2.5), self.pool[1]]
        self.assertNotEqual(_hash(self.pool), _hash(mutated))

    def test_changing_elapsed_changes_hash(self):
        mutated = [_zone("ID1102011004", 80, 5000, 2.6), self.pool[1]]
        self.assertNotEqual(_hash(self.pool), _hash(mutated))

    def test_changing_adm4_changes_hash(self):
        mutated = [_zone("ID1102011005", 80, 5000, 2.5), self.pool[1]]
        self.assertNotEqual(_hash(self.pool), _hash(mutated))

    def test_incomplete_zone_never_enters_the_pool(self):
        meta = _snapshot_metadata([self.pool[0], _incomplete("ID9999")], generated_at=STAMP)
        self.assertEqual(meta["pool_count"], 1)
        self.assertEqual(meta["excluded_count"], 1)
        self.assertEqual(meta["pool_sha256"], _hash([self.pool[0]]))

    def test_unscored_zone_never_enters_the_pool(self):
        unscored = _zone("ID8888", 10, 100, 10, score=None)
        meta = _snapshot_metadata([self.pool[0], unscored], generated_at=STAMP)
        self.assertEqual(meta["pool_count"], 1)

    def test_int_and_float_spell_the_same_value(self):
        self.assertEqual(_hash([_zone("X", 80, 5000, 2.5)]),
                         _hash([_zone("X", 80.0, 5000.0, 2.5)]))

    def test_non_finite_is_null_in_the_serialisation(self):
        self.assertIsNone(_canonical_number(float("nan")))
        self.assertIsNone(_canonical_number(float("inf")))
        self.assertIsNone(_canonical_number(None))
        self.assertEqual(_canonical_number(2.5), "2.5")

    def test_serialisation_is_documented(self):
        meta = _snapshot_metadata(self.pool, generated_at=STAMP)
        self.assertIn("sort_keys=True", meta["pool_serialization"])
        self.assertIn("repr(round(float(value), 6))", meta["pool_serialization"])

    def test_pool_is_keyed_by_stable_adm4(self):
        pool = _benchmark_pool(self.pool)
        self.assertEqual([item["adm4"] for item in pool], ["ID1102011004", "ID1103020002"])

    def test_pool_items_carry_only_scoring_inputs(self):
        keys = set(_benchmark_pool(self.pool)[0])
        self.assertEqual(keys, {"adm4", "kerusakan_fisik", "demografi_terdampak", "waktu_kritis"})


class TemporalIdentityTest(unittest.TestCase):
    """Metadata identifies the snapshot the scores came from."""

    def test_same_snapshot_carries_its_stamp_and_hash_together(self):
        zones = [_zone("ID1", 10, 100, 5)]
        first = _snapshot_metadata(zones, generated_at=STAMP)
        second = _snapshot_metadata(zones, generated_at=STAMP)
        self.assertEqual(first["generated_at"], second["generated_at"])
        self.assertEqual(first["pool_sha256"], second["pool_sha256"])

    def test_new_stamp_with_unchanged_pool_keeps_hash(self):
        zones = [_zone("ID1", 10, 100, 5)]
        a = _snapshot_metadata(zones, generated_at="2026-12-15T00:00:00+00:00")
        b = _snapshot_metadata(zones, generated_at="2026-12-15T01:00:00+00:00")
        self.assertNotEqual(a["generated_at"], b["generated_at"])
        self.assertEqual(a["pool_sha256"], b["pool_sha256"])

    def test_drifted_elapsed_changes_the_hash(self):
        a = _snapshot_metadata([_zone("ID1", 10, 100, 177.0)], generated_at=STAMP)
        b = _snapshot_metadata([_zone("ID1", 10, 100, 177.1)], generated_at=STAMP)
        self.assertNotEqual(a["pool_sha256"], b["pool_sha256"])

    def test_metadata_is_json_serialisable(self):
        meta = _snapshot_metadata([_zone("ID1", 10, 100, 5)], generated_at=STAMP)
        self.assertIsInstance(json.dumps(meta), str)


class PayloadWiringTest(unittest.TestCase):
    """The snapshot block sits beside the metrics it describes."""

    def setUp(self):
        self.source = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")

    def test_payload_contains_snapshot_block(self):
        self.assertIn('"snapshot": _snapshot_metadata(', self.source)

    def test_metadata_built_once_per_payload(self):
        self.assertEqual(self.source.count('"snapshot": _snapshot_metadata('), 1)

    def test_cache_returns_the_stored_payload_unmodified(self):
        # The endpoint serves the same cached object; only a JSONResponse
        # wrapper is added so an ETag can ride along. Nothing is recomputed.
        self.assertIn('cached = _dashboard_cache.get("data")', self.source)
        self.assertIn("return JSONResponse(cached", self.source)


class BenchmarkUiProvenanceTest(unittest.TestCase):
    """The tab surfaces provenance without changing charts or formula."""

    def setUp(self):
        self.source = APP.read_text(encoding="utf-8")
        self.view = self.source.split("activeNav === 'benchmark' &&", 1)[1].split("</main>", 1)[0]

    def test_snapshot_read_from_backend_payload(self):
        self.assertIn("const snapshotMeta = data?.snapshot || null;", self.source)

    def test_ui_shows_timestamp_pool_counts_method_and_hash(self):
        for key in ("snapshotMeta.generated_at", "snapshotMeta.pool_count",
                    "snapshotMeta.excluded_count", "snapshotMeta.normalization_method",
                    "snapshotMeta.pool_sha256"):
            self.assertIn(key, self.view)

    def test_hash_is_copyable_not_a_disaster_id(self):
        self.assertIn("readOnly", self.view)
        self.assertIn("bukan ID kejadian bencana", self.view)

    def test_relative_priority_caveat_present(self):
        self.assertIn("prioritas relatif terhadap zona valid dalam snapshot yang sama", self.view)
        self.assertIn("tidak dimaksudkan sebagai ukuran absolut", self.view)

    def test_charts_and_drilldown_untouched(self):
        for anchor in ("scoreHistogram.map", "categoryCounts[cat]", "drilldownZones.map"):
            self.assertIn(anchor, self.view)

    def test_no_score_formula_reintroduced(self):
        for formula in ("0.18 +", "0.78", "rawScores"):
            self.assertNotIn(formula, self.source)

    def test_still_four_tabs_in_order(self):
        nav = self.source.split('<nav className="tactical-nav-group">', 1)[1].split("</nav>", 1)[0]
        self.assertEqual(nav.count("<span>"), 4)

    def test_no_new_dependency_and_no_new_endpoint(self):
        self.assertNotIn("snapshot/", self.source)
        self.assertIn("/api/allocation", DETAIL.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
