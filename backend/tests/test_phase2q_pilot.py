"""Phase 2Q tests: the real-data pilot driver on synthetic xBD fixtures.

Each test pins one promise the pilot makes: every emitted point carries its
tile/imagery/model provenance; the CNN output is published only as
``damage_prediction_points`` (``predicted_damage``) and never as
``verified_damage``; a point that cannot be attributed to a registered village
is quarantined with a reason instead of being absorbed; the xBD annotation
stays a separate reference measurement; and the run touches neither the
integration store nor ``output/``. All fixtures are temporary and synthetic;
inference is stubbed, no model artefact is loaded, no network is used.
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
from integration.evidence import PREDICTED_MEASURE, PREDICTED_UNIT  # noqa: E402
from integration.registry import DesaRecord, DesaRegistry  # noqa: E402

VILLAGE = "ID7271041004"
EVENT = "test-event"
TILE = f"{EVENT}_00000001"

#: Tile A ground footprint and the village polygon that contains it.
TILE_A_BOUNDS = (119.80, -0.90, 119.84, -0.86)
#: Tile B sits far outside every village polygon.
TILE_B_BOUNDS = (100.00, 10.00, 100.04, 10.04)


def _wkt(bounds) -> str:
    lon_min, lat_min, lon_max, lat_max = bounds
    ring = [
        (lon_min, lat_min),
        (lon_max, lat_min),
        (lon_max, lat_max),
        (lon_min, lat_max),
        (lon_min, lat_min),
    ]
    return "POLYGON ((" + ", ".join(f"{x} {y}" for x, y in ring) + "))"


def _write_tile(
    root: Path,
    tile_id: str,
    bounds,
    *,
    damaged_subtype: str = "destroyed",
    capture_date: str = "2018-10-01T03:00:00Z",
) -> None:
    (root / "images").mkdir(parents=True, exist_ok=True)
    (root / "labels").mkdir(parents=True, exist_ok=True)
    (root / "images" / f"{tile_id}_post_disaster.png").write_bytes(b"\x89PNG\r\n")
    # A valid xBD label carries the footprint in BOTH the full-chip pixel frame
    # (``xy``) and the geographic frame (``lng_lat``). Phase 2R fits the chip
    # affine from their paired vertices, so the tile is georeferenceable even
    # when the footprint is a single small building well inside the chip.
    lon_min, lat_min, lon_max, lat_max = bounds
    chip = 1024
    pixel_bounds = (0.0, 0.0, 320.0, 320.0)
    px_min, py_min, px_max, py_max = pixel_bounds
    label = {
        "metadata": {
            "capture_date": capture_date,
            "catalog_id": f"catalog-{tile_id}",
            "sensor": "WORLDVIEW-02",
            "gsd": 0.5,
            "width": chip,
            "height": chip,
        },
        "features": {
            "xy": [
                {
                    "wkt": _wkt(pixel_bounds),
                    "properties": {
                        "uid": f"uid-{tile_id}",
                        "subtype": damaged_subtype,
                    },
                }
            ],
            "lng_lat": [
                {
                    "wkt": _wkt(bounds),
                    "properties": {
                        "uid": f"uid-{tile_id}",
                        "subtype": damaged_subtype,
                    },
                }
            ],
        },
    }
    (root / "labels" / f"{tile_id}_post_disaster.json").write_text(
        json.dumps(label), encoding="utf-8"
    )
    # The synthetic footprint spans pixel (100..300) -> geo (lon_min..lon_max);
    # the implied full-chip corners are recorded so tests can assert them.
    _write_chip_bounds(root, tile_id, bounds, pixel_bounds, chip)


def _write_chip_bounds(root: Path, tile_id: str, bounds, pixel_bounds, chip: int) -> None:
    """Persist the affine implied by the fixture so tests can compare against it."""
    lon_min, lat_min, lon_max, lat_max = bounds
    px_min, py_min, px_max, py_max = pixel_bounds
    sx = (lon_max - lon_min) / (px_max - px_min)
    sy = (lat_max - lat_min) / (py_max - py_min)
    lon0 = lon_min - sx * px_min
    lat0 = lat_max + sy * py_min
    path = root / "labels" / f"{tile_id}_chip.json"
    path.write_text(
        json.dumps(
            {
                "lon_of_x": sx,
                "lon_of_1": lon0,
                "lat_of_y": -sy,
                "lat_of_1": lat0,
                "chip": chip,
            }
        ),
        encoding="utf-8",
    )


def _boundaries():
    import geopandas as gpd

    polygon = Polygon(
        [
            (119.70, -0.95),
            (119.90, -0.95),
            (119.90, -0.80),
            (119.70, -0.80),
        ]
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
                VILLAGE,
                "ID7271041",
                "ID7271",
                "ID72",
                "ID",
                "Pantoloan",
                "Tawaeli",
                "Kota Palu",
                "Sulawesi Tengah",
            )
        ]
    )


def _mask_at(rows: list[int], cols: list[int]) -> np.ndarray:
    """A model mask whose mean exceeds the threshold in the given grid cells."""
    mask = np.zeros((IMG_SIZE[1], IMG_SIZE[0]), dtype=np.float32)
    for r, c in zip(rows, cols):
        mask[r * 16 : (r + 1) * 16, c * 16 : (c + 1) * 16] = 1.0
    return mask


def _run(archive: Path, boundaries_path: Path, **overrides):
    kwargs = dict(
        archive_dir=archive,
        boundaries_path=boundaries_path,
        registry=_registry(),
        event_id=EVENT,
        model=object(),
        model_path=archive / "model.h5",
        threshold=0.2,
    )
    kwargs.update(overrides)
    return pilot.run_pilot(**kwargs)


class PilotDriverTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.archive = self.root / "archive"
        self.archive.mkdir()
        (self.archive / "model.h5").write_bytes(b"not a model")
        _write_tile(self.archive, TILE, TILE_A_BOUNDS)
        self.boundaries_path = self.root / "boundaries.geojson"
        _boundaries().to_file(self.boundaries_path, driver="GeoJSON")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_point_carries_provenance_and_stays_predicted_damage(self):
        with mock.patch.object(
            pilot, "predict_tile_mask", return_value=_mask_at([2], [3])
        ):
            doc = _run(self.archive, self.boundaries_path)

        self.assertEqual(doc["phase"], "2R")
        self.assertEqual(doc["model"]["model_id"], pilot.DEFAULT_MODEL_ID)
        self.assertEqual(doc["model"]["model_version"], pilot.DEFAULT_MODEL_VERSION)
        self.assertTrue(doc["model"]["model_sha256"])
        self.assertEqual(doc["model"]["threshold"], 0.2)
        self.assertEqual(doc["inputs"]["tiles_discovered"], 1)
        self.assertEqual(doc["inputs"]["tiles_processed"], 1)

        points = doc["points"]
        self.assertEqual(len(points), 1)
        properties = points[0]["properties"]
        for field in (
            "event_id",
            "tile_id",
            "imagery_id",
            "imagery_acquired_at",
            "inference_at",
            "model_id",
            "model_version",
            "threshold",
            "ADM4_PCODE",
        ):
            self.assertIn(field, properties)
        self.assertEqual(properties["event_id"], EVENT)
        self.assertEqual(properties["tile_id"], TILE)
        self.assertEqual(properties["imagery_id"], f"catalog-{TILE}")
        self.assertEqual(properties["imagery_acquired_at"], "2018-10-01T03:00:00Z")
        self.assertEqual(properties["ADM4_PCODE"], VILLAGE)

        evidence = doc["prediction_evidence"]
        self.assertEqual(evidence["evidence_class"], "predicted_damage")
        self.assertEqual(evidence["measure"], PREDICTED_MEASURE)
        self.assertEqual(evidence["unit"], PREDICTED_UNIT)
        self.assertEqual(evidence["aggregate"]["unique_features"], 1)
        self.assertEqual(evidence["aggregate"]["villages"], 1)
        self.assertEqual(evidence["villages"][0]["adm4"], VILLAGE)
        self.assertEqual(evidence["villages"][0]["prediction_points"], 1)
        # The CNN output must never masquerade as verified damage.
        self.assertNotIn("verified_damage", json.dumps(doc["prediction_evidence"]))

    def test_reference_annotation_is_a_separate_measurement(self):
        with mock.patch.object(
            pilot, "predict_tile_mask", return_value=_mask_at([2], [3])
        ):
            doc = _run(self.archive, self.boundaries_path)

        reference = doc["reference"]
        self.assertEqual(reference["measure_kind"], "verified_damage")
        self.assertEqual(reference["footprints"], 1)
        self.assertEqual(reference["footprints_damaged_or_destroyed"], 1)
        self.assertEqual(reference["footprints_unclassified"], 0)
        # The reference totals must not be folded into the prediction counts.
        self.assertNotIn("footprints", doc["prediction_evidence"])

        comparison = doc["reference_comparison"]
        self.assertIn("measurement_boundary", comparison)
        self.assertEqual(comparison["prediction_points"], 1)
        self.assertIn("points_with_damaged_footprint_within_radius", comparison)

        # A probe on a damaged footprint centroid, with a radius wide enough to
        # cover it, must be matched: the comparison is a measurement over the
        # annotation set, not a detector.
        footprint = pilot.load_footprints(
            pilot.discover_tiles(self.archive, EVENT)[0]
        )
        centroid = footprint.entries[0]
        probe = {
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [centroid["centroid_lon"], centroid["centroid_lat"]],
            },
            "properties": {},
        }
        matched = pilot.compare_reference([probe], [footprint], radius_deg=0.001)
        self.assertEqual(matched["points_with_damaged_footprint_within_radius"], 1)
        self.assertEqual(matched["nearest_damaged_footprint_distance_deg"]["min"], 0.0)

    def test_footprint_support_reported_separately(self):
        with mock.patch.object(
            pilot, "predict_tile_mask", return_value=_mask_at([2], [3])
        ):
            doc = _run(self.archive, self.boundaries_path)

        support = doc["footprint_support"]
        self.assertEqual(support["points_inside_footprint"], 1)
        self.assertEqual(support["points_outside_footprint"], 0)
        self.assertEqual(support["points_inside_damaged_footprint"], 1)
        self.assertEqual(support["points_inside_undamaged_footprint"], 0)

    def test_unattributable_point_is_quarantined_not_counted(self):
        _write_tile(self.archive, f"{EVENT}_00000002", TILE_B_BOUNDS)

        def fake(model, tile):
            return _mask_at([2], [3]) if tile.tile_id == TILE else _mask_at([1], [4])

        with mock.patch.object(pilot, "predict_tile_mask", side_effect=fake):
            doc = _run(self.archive, self.boundaries_path)

        # Only the tile inside the village contributes a prediction count; the
        # far-away tile's point is quarantined rather than attributed.
        self.assertEqual(doc["prediction_evidence"]["aggregate"]["unique_features"], 1)
        self.assertEqual(len(doc["points"]), 1)
        self.assertEqual(len(doc["quarantined_points"]), 1)
        self.assertEqual(
            doc["quarantine_reasons"], {"outside_any_village_polygon": 1}
        )
        reason = doc["quarantined_points"][0]["properties"]["quarantine_reason"]
        self.assertEqual(reason, "outside_any_village_polygon")

    def test_tile_without_chip_coordinates_is_quarantined_with_reason(self):
        calls: list[str] = []

        def fake(model, tile):
            calls.append(tile.tile_id)
            return _mask_at([2], [3])

        # A label with footprints but no pairable xy/lng_lat frame yields no
        # full-chip transform, so the tile's coordinates are unrecoverable.
        (self.archive / "labels" / f"{TILE}_post_disaster.json").write_text(
            json.dumps({"metadata": {}, "features": {"lng_lat": []}}),
            encoding="utf-8",
        )
        with mock.patch.object(pilot, "predict_tile_mask", side_effect=fake):
            doc = _run(self.archive, self.boundaries_path)

        self.assertEqual(doc["inputs"]["tiles_processed"], 0)
        self.assertEqual(doc["per_tile"][0]["status"], "quarantined")
        self.assertEqual(doc["per_tile"][0]["reason"], "no_chip_geotransform")
        # No inference is spent on a tile that cannot be georeferenced.
        self.assertEqual(calls, [])

    def test_run_writes_nothing_to_store_or_output(self):
        output_dir = BACKEND_DIR / "output"
        before = (
            sorted(str(p) for p in output_dir.rglob("*")) if output_dir.exists() else []
        )
        with mock.patch.object(
            pilot, "predict_tile_mask", return_value=_mask_at([2], [3])
        ):
            _run(self.archive, self.boundaries_path)
        after = (
            sorted(str(p) for p in output_dir.rglob("*")) if output_dir.exists() else []
        )
        self.assertEqual(before, after)

    def test_write_artifacts_confined_to_out_dir(self):
        with mock.patch.object(
            pilot, "predict_tile_mask", return_value=_mask_at([2], [3])
        ):
            doc = _run(self.archive, self.boundaries_path)

        out_dir = self.root / "artifacts"
        paths = pilot.write_artifacts(doc, out_dir)

        self.assertEqual(
            sorted(p.name for p in out_dir.iterdir()),
            ["pilot_report.json", "points.geojson", "quarantined_points.geojson"],
        )
        self.assertEqual(set(paths), {"points", "quarantined_points", "report"})

        points = json.loads(Path(paths["points"]).read_text(encoding="utf-8"))
        self.assertEqual(points["type"], "FeatureCollection")
        self.assertEqual(len(points["features"]), 1)
        self.assertIn("CRS84", points["crs"]["properties"]["name"])

        report = json.loads(Path(paths["report"]).read_text(encoding="utf-8"))
        self.assertNotIn("points", report)
        self.assertNotIn("quarantined_points", report)
        self.assertEqual(
            report["prediction_evidence"]["evidence_class"], "predicted_damage"
        )
        self.assertEqual(report["artifact_paths"]["report"], paths["report"])


if __name__ == "__main__":
    unittest.main()
