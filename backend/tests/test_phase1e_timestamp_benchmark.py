"""Phase 1E — timestamp provenance, normalization comparison, bench drilldown."""

from __future__ import annotations

import datetime
import unittest
from pathlib import Path
from unittest import mock

from services import logistics


APP = Path(__file__).resolve().parents[2] / "frontend" / "src" / "App.jsx"
MAIN = Path(__file__).resolve().parents[1] / "main.py"
GEODATA = Path(__file__).resolve().parents[1] / "services" / "geodata.py"


def _score(zones, population=5000.0):
    with mock.patch.object(logistics, "get_population_for_desa", lambda _n, _p: population):
        return logistics.calculate_priority_scores([dict(z) for z in zones])


def _zone(name, count, elapsed):
    return {"desa": name, "count": count, "elapsed_hours": elapsed}


class ElapsedTimestampProvenanceTest(unittest.TestCase):
    """Only a real event timestamp yields an elapsed figure."""

    def setUp(self):
        from main import _event_elapsed_hours
        self.elapsed = _event_elapsed_hours
        self.now = datetime.datetime(2026, 12, 15, 12, 0, 0)

    def test_tz_aware_utc_event_date_is_normalised_to_jakarta(self):
        """A UTC stamp is converted to Jakarta wall clock before subtracting."""
        value = self.elapsed("2026-12-14T12:00:00+00:00", self.now)
        self.assertIsNotNone(value)
        self.assertAlmostEqual(value, 17.0, places=3)

    def test_tz_aware_jakarta_event_date_is_usable(self):
        value = self.elapsed("2026-12-15T07:00:00+07:00", self.now)
        self.assertIsNotNone(value)
        self.assertAlmostEqual(value, 5.0, places=3)

    def test_naive_event_date_is_usable(self):
        value = self.elapsed("2026-12-15 10:00:00", self.now)
        self.assertAlmostEqual(value, 2.0, places=3)

    def test_null_event_date_stays_unavailable(self):
        self.assertIsNone(self.elapsed(None, self.now))

    def test_empty_and_garbage_event_date_are_unavailable(self):
        for bad in ("", "not-a-date", "  "):
            self.assertIsNone(self.elapsed(bad, self.now))

    def test_future_event_date_is_not_reported_as_negative_age(self):
        self.assertIsNone(self.elapsed("2099-01-01T00:00:00+00:00", self.now))

    def test_zero_hours_requires_a_timestamp(self):
        """``elapsed=0`` means a real event now, never a missing date."""
        zone = _score([_zone("now", 10, 0)])[0]
        prov = zone["priority_pillars_provenance"]["waktu_kritis"]
        self.assertEqual(prov["status"], "observed")
        self.assertEqual(prov["value"], 0)

    def test_missing_time_scores_nothing(self):
        zone = _score([_zone("unknown", 10, None)])[0]
        self.assertIsNone(zone["priority_score"])
        self.assertEqual(
            zone["priority_pillars_provenance"]["waktu_kritis"]["status"], "unavailable"
        )


class NoFabricatedTimestampTest(unittest.TestCase):
    """The source layer never substitutes now() for an unknown event date."""

    def test_geodata_has_no_now_fallback(self):
        source = GEODATA.read_text(encoding="utf-8")
        self.assertIn("        return None\n", source)
        self.assertNotIn("return datetime.datetime.now()", source)

    def test_main_uses_the_elapsed_helper(self):
        source = MAIN.read_text(encoding="utf-8")
        self.assertEqual(source.count("zone_elapsed_hours = _event_elapsed_hours("), 2)
        self.assertNotIn("(now - zone_event_date).total_seconds()", source)

    def test_age_days_tolerates_missing_event_date(self):
        source = GEODATA.read_text(encoding="utf-8")
        self.assertIn("pd.to_datetime(gdf['event_date'], errors='coerce')", source)

    def test_processed_at_is_not_used_as_event_time(self):
        """``processed_at`` may seed a fallback in geodata but is never the event."""
        source = MAIN.read_text(encoding="utf-8")
        self.assertNotIn("processed_at", source)


class NormalizationComparisonTest(unittest.TestCase):
    """Pool-relative min-max is documented: same zone, different score by pool."""

    def test_single_zone_is_not_scaled_to_0_98(self):
        solo = _score([_zone("A", 80, 2.5)])[0]["priority_score"]
        self.assertAlmostEqual(solo, 0.6667, places=4)
        self.assertNotAlmostEqual(solo, 0.98, places=4)

    def test_pair_member_hits_pool_ceiling(self):
        pair = _score([_zone("A", 80, 2.5), _zone("B", 40, 10)])
        self.assertAlmostEqual(next(z for z in pair if z["desa"] == "A")["priority_score"], 0.98, places=4)

    def test_score_is_not_stable_across_pool_sizes(self):
        solo = _score([_zone("A", 80, 2.5)])[0]["priority_score"]
        pair = next(z for z in _score([_zone("A", 80, 2.5), _zone("B", 40, 10)])
                    if z["desa"] == "A")["priority_score"]
        self.assertNotAlmostEqual(solo, pair, places=4)

    def test_membership_change_does_not_shift_a_leader_at_the_ceiling(self):
        a1 = next(z for z in _score([_zone("A", 80, 2.5), _zone("B", 40, 10)])
                  if z["desa"] == "A")["priority_score"]
        a2 = next(z for z in _score([_zone("A", 80, 2.5), _zone("C", 5, 60)])
                  if z["desa"] == "A")["priority_score"]
        self.assertAlmostEqual(a1, a2, places=4)

    def test_incomplete_zone_never_joins_the_pool(self):
        with_peer = _score([_zone("A", 80, 2.5), _zone("B", 40, 10), {"desa": "U", "count": 5}])
        without_peer = _score([_zone("A", 80, 2.5), _zone("B", 40, 10)])
        a1 = next(z for z in with_peer if z["desa"] == "A")["priority_score"]
        a2 = next(z for z in without_peer if z["desa"] == "A")["priority_score"]
        self.assertAlmostEqual(a1, a2, places=4)

    def test_pool_min_and_max_are_fixed_by_construction(self):
        scored = _score([
            _zone("A", 80, 2.5), _zone("B", 40, 10), _zone("C", 20, 30), _zone("D", 10, 50),
        ])
        values = [z["priority_score"] for z in scored]
        self.assertAlmostEqual(max(values), 0.98, places=4)
        self.assertAlmostEqual(min(values), 0.15, places=4)

    def test_identical_values_share_one_score(self):
        scored = _score([_zone("x", 10, 5), _zone("y", 10, 5)])
        self.assertEqual(
            next(z for z in scored if z["desa"] == "x")["priority_score"],
            next(z for z in scored if z["desa"] == "y")["priority_score"],
        )


class DrilldownTest(unittest.TestCase):
    """The drilldown reads the same valid population as the statistics."""

    def test_drilldown_reads_priority_stats_zones(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("(priorityStats.zones || [])", source)
        self.assertIn(".filter(z => z.priority_label === benchmarkCategory)", source)

    def test_drilldown_shows_name_score_category_and_status(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("z.desa || 'Wilayah Teridentifikasi'", source)
        self.assertIn("Number(z.priority_score).toFixed(4)", source)
        self.assertIn("z.priority_label", source)
        self.assertIn("statusOf('kerusakan_fisik')", source)
        self.assertIn("statusOf('demografi_terdampak')", source)
        self.assertIn("statusOf('waktu_kritis')", source)

    def test_drilldown_is_clickable_and_toggles(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("setBenchmarkCategory(isActive ? null : cat)", source)

    def test_category_counts_still_come_from_valid_zones(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("for (const z of priorityStats.zones || [])", source)

    def test_empty_state_is_preserved(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("Tidak tersedia — belum ada zona dengan 3/3 pilar", source)
        self.assertIn("Tidak ada zona pada kategori ini.", source)

    def test_no_dummy_zone_data_in_frontend(self):
        source = APP.read_text(encoding="utf-8")
        for forbidden in ("const DUMMY", "sampleZones", "benchmarkDemo"):
            self.assertNotIn(forbidden, source)


class TimeDisplayTest(unittest.TestCase):
    """Zero elapsed and unknown elapsed render differently."""

    def test_unknown_time_is_not_rendered_as_zero(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("'Waktu tidak tersedia'", source)

    def test_zero_elapsed_is_labelled_as_just_happened(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("'Baru saja terjadi'", source)

    def test_indicative_priority_disclaimer_is_present(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("prioritas indikatif berbasis proxy", source)


if __name__ == "__main__":
    unittest.main()
