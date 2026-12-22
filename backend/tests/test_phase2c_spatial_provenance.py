"""Phase 2C — spatial provenance sidecar properties (audit artifact only)."""

from __future__ import annotations

import hashlib
import json
import random
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
SIDECAR = BACKEND / "scratch" / "p2b" / "spatial_provenance.json"
GEOJSON = BACKEND / "output" / "sdss_result.geojson"
BOUNDARY = BACKEND / "data" / "batas_desa" / "IDN_Final_WGS84.parquet"
APP = Path(__file__).resolve().parents[2] / "frontend" / "src" / "App.jsx"
MAIN = BACKEND / "main.py"

VALID_STATUS = {
    "SINGLE_ADM4_SPATIAL_MATCH",
    "MULTIPLE_ADM4_SPATIAL_MATCH",
    "OUTSIDE_BOUNDARY",
    "INVALID_GEOMETRY",
    "UNRESOLVED",
}


def _record_key(props, lon, lat):
    payload = json.dumps({
        "source": props.get("source") or "",
        "scene_id": props.get("scene_id") or "",
        "event_date": str(props.get("event_date") or ""),
        "processed_at": str(props.get("processed_at") or ""),
        "lon": repr(round(float(lon), 7)),
        "lat": repr(round(float(lat), 7)),
        "disaster_type": props.get("disaster_type") or "",
        "confidence": repr(round(float(props.get("confidence") or 0.0), 4)),
    }, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class SidecarShapeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(SIDECAR.read_text(encoding="utf-8"))

    def test_sidecar_is_derived_not_official(self):
        self.assertTrue(self.doc["is_derived"])
        self.assertFalse(self.doc["is_official_event_id"])

    def test_notes_disclaim_official_identity(self):
        self.assertIn("Not an official event identity", self.doc["notes"])
        self.assertIn("Not consumed by production", self.doc["notes"])

    def test_statuses_use_the_corrected_vocabulary(self):
        self.assertTrue(set(self.doc["status_counts"]) <= VALID_STATUS)
        self.assertIn("SINGLE_ADM4_SPATIAL_MATCH", self.doc["status_counts"])

    def test_old_term_is_not_used(self):
        text = SIDECAR.read_text(encoding="utf-8")
        self.assertNotIn("EXACT_SINGLE_MATCH", text)

    def test_record_count_matches_source_snapshot(self):
        self.assertEqual(len(self.doc["records"]), self.doc["source_snapshot"]["feature_count"])

    def test_every_record_has_a_valid_status(self):
        for r in self.doc["records"]:
            self.assertIn(r["spatial_match_status"], VALID_STATUS)


class DenominationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(SIDECAR.read_text(encoding="utf-8"))
        cls.counts = cls.doc["status_counts"]

    def test_single_plus_outside_equals_total(self):
        self.assertEqual(
            self.counts["SINGLE_ADM4_SPATIAL_MATCH"] + self.counts["OUTSIDE_BOUNDARY"],
            len(self.doc["records"]),
        )

    def test_outside_records_have_no_adm4(self):
        for r in self.doc["records"]:
            if r["spatial_match_status"] == "OUTSIDE_BOUNDARY":
                self.assertIsNone(r["matched_adm4_code"])

    def test_single_match_records_have_adm4_and_hierarchy(self):
        for r in self.doc["records"]:
            if r["spatial_match_status"] == "SINGLE_ADM4_SPATIAL_MATCH":
                code = r["matched_adm4_code"]
                self.assertTrue(code)
                self.assertEqual(r["matched_adm1_code"], code[:4])
                self.assertEqual(r["matched_adm2_code"], code[:6])


class KeyDeterminismTest(unittest.TestCase):
    def test_same_input_same_key(self):
        props = {"source": "BMKG", "scene_id": "S1", "event_date": "2026-12-01",
                 "processed_at": "2026-12-02", "disaster_type": "Gempa", "confidence": 0.7}
        self.assertEqual(_record_key(props, 110.1, -7.2), _record_key(props, 110.1, -7.2))

    def test_row_order_does_not_change_keys(self):
        doc = json.loads(GEOJSON.read_text(encoding="utf-8"))
        feats = doc["features"][:200]
        keys = [_record_key(f["properties"], *f["geometry"]["coordinates"][:2]) for f in feats]
        shuffled = feats[:]
        random.Random(11).shuffle(shuffled)
        keys2 = [_record_key(f["properties"], *f["geometry"]["coordinates"][:2]) for f in shuffled]
        self.assertEqual(sorted(keys), sorted(keys2))

    def test_identical_coordinates_with_different_dates_differ(self):
        base = {"source": "NASA FIRMS", "scene_id": "S", "processed_at": "P",
                "disaster_type": "Kebakaran", "confidence": 0.8}
        a = _record_key({**base, "event_date": "2026-12-01"}, 110.0, -7.0)
        b = _record_key({**base, "event_date": "2026-12-02"}, 110.0, -7.0)
        self.assertNotEqual(a, b)

    def test_identical_coordinates_with_different_source_differ(self):
        common = {"scene_id": "S", "event_date": "2026-12-01", "processed_at": "P",
                  "disaster_type": "Kebakaran", "confidence": 0.8}
        a = _record_key({**common, "source": "BMKG"}, 110.0, -7.0)
        b = _record_key({**common, "source": "NASA FIRMS"}, 110.0, -7.0)
        self.assertNotEqual(a, b)

    def test_sidecar_reports_no_collisions(self):
        doc = json.loads(SIDECAR.read_text(encoding="utf-8"))
        self.assertEqual(doc["source_record_key_collisions"], 0)

    def test_no_official_source_id_is_fabricated(self):
        doc = json.loads(SIDECAR.read_text(encoding="utf-8"))
        self.assertFalse(any("source_record_id" in r for r in doc["records"]))


class BoundaryProvenanceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(SIDECAR.read_text(encoding="utf-8"))

    def test_boundary_hash_is_recorded(self):
        self.assertEqual(len(self.doc["boundary"]["sha256"]), 64)

    def test_boundary_hash_matches_the_file(self):
        h = hashlib.sha256()
        with open(BOUNDARY, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        self.assertEqual(h.hexdigest(), self.doc["boundary"]["sha256"])

    def test_crs_declared_for_both_sides(self):
        self.assertEqual(self.doc["matching"]["crs_source"], "EPSG:4326")
        self.assertEqual(self.doc["matching"]["crs_boundary"], "EPSG:4326")

    def test_predicate_and_algorithm_recorded(self):
        self.assertEqual(self.doc["matching"]["predicate"], "within")
        self.assertIn("algorithm_version", self.doc["matching"])


class SourceImmutabilityTest(unittest.TestCase):
    def test_sidecar_records_the_snapshot_it_was_built_from(self):
        """The recorded hash identifies one snapshot; the scheduler may advance it."""
        doc = json.loads(SIDECAR.read_text(encoding="utf-8"))
        recorded = doc["source_snapshot"]["geojson_sha256"]
        self.assertEqual(len(recorded), 64)
        self.assertEqual(doc["source_snapshot"]["feature_count"], len(doc["records"]))
        current = hashlib.sha256(GEOJSON.read_bytes()).hexdigest()
        if current != recorded:
            self.assertNotEqual(doc["source_snapshot"]["feature_count"],
                                len(json.loads(GEOJSON.read_text(encoding="utf-8"))["features"]),
                                "hash differs without a feature-count change: investigate")

    def test_sidecar_carries_original_coordinates(self):
        doc = json.loads(SIDECAR.read_text(encoding="utf-8"))
        matched = [r for r in doc["records"] if r["spatial_match_status"] == "SINGLE_ADM4_SPATIAL_MATCH"][:5]
        self.assertTrue(all(r["original_lon"] is not None and r["original_lat"] is not None
                            for r in matched))


class ProductionIsolationTest(unittest.TestCase):
    """The sidecar must not reach production code or payload."""

    def test_production_code_does_not_reference_the_sidecar(self):
        for path in (MAIN, APP):
            self.assertNotIn("spatial_provenance", path.read_text(encoding="utf-8"))

    def test_production_uses_no_provenance_field(self):
        self.assertNotIn("spatial_match_status", MAIN.read_text(encoding="utf-8"))

    def test_count_is_still_a_plain_source_count(self):
        source = MAIN.read_text(encoding="utf-8")
        self.assertIn("'count': damage_count", source.replace('"count": damage_count', "'count': damage_count"))

    def test_sidecar_lives_outside_output(self):
        self.assertIn("scratch", str(SIDECAR))
        self.assertNotIn("output", str(SIDECAR))


if __name__ == "__main__":
    unittest.main()
