"""Phase 2R tests: full-chip georeferencing and independent spatial validation.

Phase 2Q mapped prediction cells through a bounding box fitted to the tile's
*building footprints*. These tests pin the Phase 2R correction: the mapping is
the tile's own full-chip affine, recovered from the label's paired
``xy`` / ``lng_lat`` frames; the footprint envelope is never used as the chip
extent; a tile whose full-chip transform cannot be recovered is quarantined; and
every retained point re-joins to exactly one registered village independently of
the run's own spatial index. All fixtures are synthetic and temporary; inference
is stubbed and no model artefact or network is touched.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import numpy as np  # noqa: E402
from shapely.geometry import Polygon  # noqa: E402

from config import IMG_SIZE  # noqa: E402
from integration import pilot_real_data as pilot  # noqa: E402
from integration.registry import DesaRecord, DesaRegistry  # noqa: E402

VILLAGE = "ID7271041004"
EVENT = "test-event"
TILE = f"{EVENT}_00000001"
CHIP = 1024

#: The full-chip affine the synthetic label encodes, as (lon_of_x, lon_of_1,
#: lat_of_y, lat_of_1). Pixel y grows southward, so lat_of_y is negative.
LON_OF_X = 4.0e-6
LAT_OF_Y = -4.0e-6
LON_OF_1 = 119.700
LAT_OF_1 = -0.700


def _wkt(bounds) -> str:
    x0, y0, x1, y1 = bounds
    ring = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    return "POLYGON ((" + ", ".join(f"{x} {y}" for x, y in ring) + "))"


def _lonlat(px: float, py: float) -> tuple[float, float]:
    return LON_OF_X * px + LON_OF_1, LAT_OF_Y * py + LAT_OF_1


def _pixel_to_wkt(bounds) -> str:
    """Express a chip-pixel rectangle in the geographic frame the chip encodes."""
    px0, py0, px1, py1 = bounds
    ring = [(px0, py0), (px1, py0), (px1, py1), (px0, py1), (px0, py0)]
    geo = [_lonlat(x, y) for x, y in ring]
    return "POLYGON ((" + ", ".join(f"{x:.17g} {y:.17g}" for x, y in geo) + "))"


def _write_label(
    root: Path,
    tile_id: str,
    *,
    pixel_bounds,
    with_xy: bool = True,
    subtype: str = "destroyed",
    width: int = CHIP,
    height: int = CHIP,
) -> None:
    (root / "images").mkdir(parents=True, exist_ok=True)
    (root / "labels").mkdir(parents=True, exist_ok=True)
    (root / "images" / f"{tile_id}_post_disaster.png").write_bytes(b"\x89PNG\r\n")
    uid = f"uid-{tile_id}"
    features = {
        "lng_lat": [
            {
                "wkt": _pixel_to_wkt(pixel_bounds),
                "properties": {"uid": uid, "subtype": subtype},
            }
        ]
    }
    if with_xy:
        features["xy"] = [
            {
                "wkt": _wkt(pixel_bounds),
                "properties": {"uid": uid, "subtype": subtype},
            }
        ]
    label = {
        "metadata": {
            "capture_date": "2018-10-01T03:00:00Z",
            "catalog_id": f"catalog-{tile_id}",
            "sensor": "WORLDVIEW-02",
            "gsd": 0.5,
            "width": width,
            "height": height,
        },
        "features": features,
    }
    (root / "labels" / f"{tile_id}_post_disaster.json").write_text(
        json.dumps(label), encoding="utf-8"
    )


def _boundaries(polygon: Polygon | None = None):
    import geopandas as gpd

    if polygon is None:
        polygon = Polygon(
            [(119.60, -0.90), (120.10, -0.90), (120.10, -0.60), (119.60, -0.60)]
        )
    return gpd.GeoDataFrame(
        [
            {
                "ADM4_PCODE": VILLAGE,
                "ADM4_EN": "Pantoloan",
                "ADM3_EN": "Tawaeli",
                "ADM2_EN": "Kota Palu",
                "ADM1_EN": "Sulawesi Tengah",
            }
        ],
        geometry=[polygon],
        crs="EPSG:4326",
    )


def _registry() -> DesaRegistry:
    return DesaRegistry(
        [
            DesaRecord(
                VILLAGE, "ID7271041", "ID7271", "ID72", "ID",
                "Pantoloan", "Tawaeli", "Kota Palu", "Sulawesi Tengah",
            )
        ]
    )


def _mask_at(rows, cols) -> np.ndarray:
    mask = np.zeros((IMG_SIZE[1], IMG_SIZE[0]), dtype=np.float32)
    for r, c in zip(rows, cols):
        mask[r * 16 : (r + 1) * 16, c * 16 : (c + 1) * 16] = 1.0
    return mask


class FullChipGeotransformTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.archive = self.root / "archive"
        self.archive.mkdir()
        (self.archive / "model.h5").write_bytes(b"not a model")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _tile(self, tile_id=TILE):
        _write_label(self.archive, tile_id, pixel_bounds=(100.0, 100.0, 200.0, 200.0))
        return pilot.discover_tiles(self.archive, EVENT)[0]

    def test_fit_recovers_authoritative_full_chip_affine(self):
        gt = pilot.fit_chip_geotransform(self._tile())
        self.assertIsNotNone(gt)
        self.assertAlmostEqual(gt.lon_of_x, LON_OF_X, places=9)
        self.assertAlmostEqual(gt.lon_of_1, LON_OF_1, places=9)
        self.assertAlmostEqual(gt.lat_of_y, LAT_OF_Y, places=9)
        self.assertAlmostEqual(gt.lat_of_1, LAT_OF_1, places=9)
        self.assertEqual(gt.chip_size, (CHIP, CHIP))
        self.assertLess(gt.residual_deg, 1e-9)

    def test_pixel_conversion_at_corners_and_centre(self):
        gt = pilot.fit_chip_geotransform(self._tile())
        # Corners of the FULL chip (1024x1024), not the footprint envelope (100..200).
        nw = pilot.pixel_to_lonlat(0, 0, gt)
        ne = pilot.pixel_to_lonlat(CHIP, 0, gt)
        sw = pilot.pixel_to_lonlat(0, CHIP, gt)
        se = pilot.pixel_to_lonlat(CHIP, CHIP, gt)
        centre = pilot.pixel_to_lonlat(CHIP / 2, CHIP / 2, gt)
        for got, want in (
            (nw, _lonlat(0, 0)),
            (ne, _lonlat(CHIP, 0)),
            (sw, _lonlat(0, CHIP)),
            (se, _lonlat(CHIP, CHIP)),
            (centre, _lonlat(CHIP / 2, CHIP / 2)),
        ):
            self.assertAlmostEqual(got[0], want[0], places=9)
            self.assertAlmostEqual(got[1], want[1], places=9)
        # The chip extent spans the whole chip, far wider than the footprint.
        lon_min, lat_min, lon_max, lat_max = gt.extent()
        self.assertAlmostEqual(lon_max - lon_min, LON_OF_X * CHIP, places=10)
        self.assertAlmostEqual(lat_max - lat_min, -LAT_OF_Y * CHIP, places=10)

    def test_footprint_envelope_is_not_the_chip_extent(self):
        # Two tiles share the same chip affine; one annotation fills the chip, the
        # other is a single narrow building. Their chip extents must be identical
        # while their footprint envelopes differ sharply.
        _write_label(self.archive, "test-event_00000001", pixel_bounds=(0.0, 0.0, 1024.0, 1024.0))
        _write_label(self.archive, "test-event_00000002", pixel_bounds=(400.0, 400.0, 420.0, 410.0))
        tiles = pilot.discover_tiles(self.archive, EVENT)
        gts = {t.tile_id: pilot.fit_chip_geotransform(t) for t in tiles}
        envs = {t.tile_id: pilot.tile_bbox([pilot.load_footprints(t)]) for t in tiles}
        extents = {tid: gt.extent() for tid, gt in gts.items()}
        for a, b in zip(extents["test-event_00000001"], extents["test-event_00000002"]):
            self.assertAlmostEqual(a, b, places=9)
        wide = envs["test-event_00000001"]
        narrow = envs["test-event_00000002"]
        self.assertGreater(wide[2] - wide[0], 10 * (narrow[2] - narrow[0]))

    def test_missing_chip_coordinates_quarantine(self):
        # No xy frame -> no paired vertices -> no chip transform.
        _write_label(self.archive, TILE, pixel_bounds=(100.0, 100.0, 200.0, 200.0), with_xy=False)
        tile = pilot.discover_tiles(self.archive, EVENT)[0]
        self.assertIsNone(pilot.fit_chip_geotransform(tile))

        boundaries_path = self.root / "boundaries.geojson"
        _boundaries().to_file(boundaries_path, driver="GeoJSON")
        calls: list[str] = []
        with mock.patch.object(
            pilot, "predict_tile_mask", side_effect=lambda m, t: calls.append(t.tile_id) or _mask_at([2], [3])
        ):
            doc = pilot.run_pilot(
                archive_dir=self.archive,
                boundaries_path=boundaries_path,
                registry=_registry(),
                event_id=EVENT,
                model=object(),
                model_path=self.archive / "model.h5",
            )
        self.assertEqual(doc["per_tile"][0]["reason"], "no_chip_geotransform")
        self.assertEqual(doc["inputs"]["tiles_processed"], 0)
        self.assertEqual(calls, [])

    def test_degenerate_and_collinear_annotations_rejected(self):
        # A footprint whose pixel and geo frames are a single point contributes
        # fewer than three distinct vertices -> None.
        tile = self._tile("test-event_00000009")
        data = json.loads(tile.post_label.read_text(encoding="utf-8"))
        point = "POLYGON ((5 5, 5 5, 5 5, 5 5))"
        for frame in data["features"].values():
            for feature in frame:
                feature["wkt"] = point
        tile.post_label.write_text(json.dumps(data), encoding="utf-8")
        self.assertIsNone(pilot.fit_chip_geotransform(tile))


class RunGeoreferencingTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.archive = self.root / "archive"
        self.archive.mkdir()
        (self.archive / "model.h5").write_bytes(b"not a model")
        # The single building sits at chip pixels (48..64) -> cell (2,3) centre.
        _write_label(self.archive, TILE, pixel_bounds=(48.0, 32.0, 64.0, 48.0))
        self.boundaries_path = self.root / "boundaries.geojson"
        _boundaries().to_file(self.boundaries_path, driver="GeoJSON")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run(self, boundaries_path=None):
        with mock.patch.object(
            pilot, "predict_tile_mask", return_value=_mask_at([2], [3])
        ):
            return pilot.run_pilot(
                archive_dir=self.archive,
                boundaries_path=boundaries_path or self.boundaries_path,
                registry=_registry(),
                event_id=EVENT,
                model=object(),
                model_path=self.archive / "model.h5",
            )

    def test_point_coordinate_uses_full_chip_affine(self):
        doc = self._run()
        self.assertEqual(len(doc["points"]), 1)
        point = doc["points"][0]
        lon, lat = point["geometry"]["coordinates"]
        # Cell (2,3) centre = pixel (56, 40): the full-chip affine, not the
        # 48..64 footprint envelope (which would map the cell to its own centre).
        want = _lonlat(56.0, 40.0)
        self.assertAlmostEqual(lon, want[0], places=9)
        self.assertAlmostEqual(lat, want[1], places=9)
        tile_report = doc["per_tile"][0]
        self.assertEqual(tile_report["geotransform_vertex_pairs"], 5)

    def test_village_assignment_after_georeferencing_correction(self):
        # A village polygon that contains only the full-chip-mapped coordinate,
        # not the footprint-envelope-mapped location, must still be assigned.
        lon, lat = _lonlat(56.0, 40.0)
        tight = Polygon(
            [
                (lon - 0.0005, lat - 0.0005),
                (lon + 0.0005, lat - 0.0005),
                (lon + 0.0005, lat + 0.0005),
                (lon - 0.0005, lat + 0.0005),
            ]
        )
        tight_path = self.root / "tight.geojson"
        _boundaries(tight).to_file(tight_path, driver="GeoJSON")
        doc = self._run(tight_path)
        self.assertEqual(len(doc["points"]), 1)
        self.assertEqual(doc["points"][0]["properties"]["ADM4_PCODE"], VILLAGE)
        self.assertEqual(doc["quarantine_reasons"], {})

    def test_independent_spatial_join_is_consistent(self):
        doc = self._run()
        validation = doc["spatial_validation"]
        self.assertEqual(validation["retained_points"], 1)
        self.assertEqual(validation["exactly_one_village"], 1)
        self.assertEqual(validation["stored_code_mismatch"], 0)
        self.assertEqual(validation["retained_outside_any_village"], 0)
        self.assertEqual(validation["retained_ambiguous"], 0)
        self.assertEqual(validation["quarantined_cleanly_attributable"], 0)
        self.assertTrue(validation["consistent"])

    def test_independent_join_flags_outside_point(self):
        # Geography far from the mapped point: the point is quarantined and the
        # independent join must confirm it is not attributable.
        far = Polygon(
            [(100.0, 10.0), (100.1, 10.0), (100.1, 10.1), (100.0, 10.1)]
        )
        far_path = self.root / "far.geojson"
        _boundaries(far).to_file(far_path, driver="GeoJSON")
        doc = self._run(far_path)
        self.assertEqual(len(doc["points"]), 0)
        self.assertEqual(len(doc["quarantined_points"]), 1)
        validation = doc["spatial_validation"]
        self.assertEqual(validation["quarantined_points"], 1)
        self.assertEqual(validation["quarantined_cleanly_attributable"], 0)
        self.assertTrue(validation["consistent"])


if __name__ == "__main__":
    unittest.main()
