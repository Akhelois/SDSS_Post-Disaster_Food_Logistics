"""High-resolution tiled building segmentation for one ADM4 village.

Two facts decided this design, both measured, not assumed:

* The validated building model consumes 256x256 RGB at roughly xBD's 0,3 m.
  Fed a native Sentinel-2 10 m window it emits nothing usable (measured:
  probability max 0,058 on Gebang Raya's village window), because a 10 m pixel
  contains several buildings. Feeding it downscaled Esri World Imagery at the
  same size also emits nothing (0,047). At Esri z18 (≈0,6 m/px) it responds
  (max 0,999) — the imagery matches the model's training scale.
* The Microsoft Global Building Footprints release is a validated, licensed
  building-presence inventory for the same villages. It is used as the
  independent cross-check of the mask's count and area, never as the mask.

So the mask is produced from real high-resolution imagery tiled around the
village polygon, and the footprint release is compared against it.

Artifacts per village (``backend/integration_store/buildings_tiled/``):

* ``mask_<code>.png`` — stitched mask at the tile grid resolution.
* ``overlay_<code>.png`` — the same imagery with the mask tinted.
* ``geojson_<code>.json`` — polygonised mask in EPSG:4326 for the map.
* ``record_<code>.json`` — count, area, grid, provenance, footprint check.

A village the model finds no building in keeps ``building_pixels: 0`` and the
footprint check shows the disagreement; no pixel is invented to close the gap.
"""

from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]
STORE = BACKEND_ROOT / "integration_store" / "segmentation"
MODEL = STORE / "experiments" / "model_building_best.keras"
REPORT = STORE / "experiments" / "report_building.json"
EMPTY_PARQUET = BACKEND_ROOT / "data" / "batas_desa" / "IDN_Final_WGS84.parquet"
FOOTPRINT_INDEX = BACKEND_ROOT / "integration_store" / "buildings" / "buildings_by_adm4.jsonl"

OUT_DIR = BACKEND_ROOT / "integration_store" / "buildings_tiled"
INDEX_PATH = OUT_DIR / "index.json"
THRESHOLD = 0.5
MIN_AREA_M2 = 20.0
#: Long side of the UI overlay PNG; the mask keeps full resolution.
OVERLAY_MAX_SIDE = 1600
ESRI = ("https://server.arcgisonline.com/ArcGIS/rest/services/"
        "World_Imagery/MapServer/tile/{z}/{y}/{x}")
#: Esri z18 is ~0,6 m/px at Indonesian latitudes: the model's trained scale.
ZOOM = 18
MIN_ZOOM = 14
#: Canvas budget: 2500 tiles x 256^2 x 3 bytes stays under ~0,5 GB.
MAX_TILES = 2500
TILE = 256


def _model_ready() -> tuple[bool, dict[str, Any]]:
    if not MODEL.exists() or not REPORT.exists():
        return False, {"reason": "no validated building model"}
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    return bool((report.get("criteria") or {}).get("eligible_for_promotion")), {
        "criteria": report.get("criteria"),
        "test": report.get("test"),
        "input_dependence": report.get("input_dependence"),
        "model_artifact": str(MODEL.relative_to(REPO_ROOT)).replace("\\", "/"),
    }


def _tile_xy(lat: float, lon: float, zoom: int) -> tuple[float, float]:
    n = 2 ** zoom
    x = (lon + 180.0) / 360.0 * n
    rad = math.radians(lat)
    y = (1.0 - math.log(math.tan(rad) + 1.0 / math.cos(rad)) / math.pi) / 2.0 * n
    return x, y


def _tile_bounds(tx: int, ty: int, zoom: int) -> tuple[float, float, float, float]:
    """West, south, east, north of one Web-Mercator tile."""
    n = 2 ** zoom

    def lon(x: float) -> float:
        return x / n * 360.0 - 180.0

    def lat(y: float) -> float:
        return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))

    return lon(tx), lat(ty + 1), lon(tx + 1), lat(ty)


def _meters_per_pixel(lat: float, zoom: int) -> float:
    return 156543.03392 * math.cos(math.radians(lat)) / (2 ** zoom)


def _village_geometry(adm4_code: str) -> dict[str, Any] | None:
    """The village polygon in EPSG:4326, from the boundary registry."""
    import geopandas as gpd

    frame = gpd.read_parquet(EMPTY_PARQUET)[["ADM4_PCODE", "geometry"]].to_crs("EPSG:4326")
    match = frame.loc[frame["ADM4_PCODE"].astype(str) == adm4_code]
    if match.empty:
        return None
    geometry = match.iloc[0].geometry
    return {"geometry": geometry, "bounds": tuple(geometry.bounds)}


def _grid(bounds: tuple[float, float, float, float], zoom: int) -> dict[str, int]:
    west, south, east, north = bounds
    x0, y0 = _tile_xy(north, west, zoom)
    x1, y1 = _tile_xy(south, east, zoom)
    tx0, tx1 = int(math.floor(x0)), int(math.floor(x1))
    ty0, ty1 = int(math.floor(y0)), int(math.floor(y1))
    return {"x0": tx0, "x1": tx1, "y0": ty0, "y1": ty1,
            "cols": tx1 - tx0 + 1, "rows": ty1 - ty0 + 1}


def _choose_zoom(bounds: tuple[float, float, float, float]) -> tuple[int, dict[str, int]]:
    """The highest zoom whose grid stays inside the tile budget.

    A 25 km village at z18 would need thousands of tiles and a ~5 GB canvas;
    the zoom is stepped down until the grid fits, and the record states the
    resolution actually used instead of pretending it is the finest.
    """
    zoom = ZOOM
    grid = _grid(bounds, zoom)
    while zoom > MIN_ZOOM and grid["cols"] * grid["rows"] > MAX_TILES:
        zoom -= 1
        grid = _grid(bounds, zoom)
    return zoom, grid

def _fetch_tiles(grid: dict[str, int], zoom: int) -> Any:
    """The stitched imagery, one numpy RGB array, tiles cached on disk."""
    import numpy as np
    import requests

    cache = OUT_DIR / "tiles"
    cache.mkdir(parents=True, exist_ok=True)
    height = grid["rows"] * TILE
    width = grid["cols"] * TILE
    canvas = np.zeros((height, width, 3), dtype=np.uint8)
    session = requests.Session()
    missing = 0
    for row_index, ty in enumerate(range(grid["y0"], grid["y1"] + 1)):
        for col_index, tx in enumerate(range(grid["x0"], grid["x1"] + 1)):
            path = cache / f"{zoom}_{tx}_{ty}.jpg"
            if path.exists() and path.stat().st_size > 0:
                data = path.read_bytes()
            else:
                url = ESRI.format(z=zoom, y=ty, x=tx)
                response = session.get(url, timeout=60,
                                       headers={"User-Agent": "SDSS-SDSS/1.0 (thesis research)"})
                if response.status_code != 200 or not response.content:
                    missing += 1
                    continue
                data = response.content
                path.write_bytes(data)
            import cv2

            image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
            canvas[row_index * TILE:(row_index + 1) * TILE,
                   col_index * TILE:(col_index + 1) * TILE] = image
    return canvas, missing


def _rasterise_mask(geometry: Any, shape: tuple[int, int],
                    transform: tuple[float, float, float, float, float, float]) -> Any:
    """A boolean pixel mask of the village polygon on the tile grid."""
    import numpy as np
    from rasterio.features import rasterize

    return rasterize(
        [(geometry, 1)],
        out_shape=shape,
        transform=transform,
        fill=0,
        dtype=np.uint8,
    ).astype(bool)


def segment(adm4_code: str, *, batch_size: int = 8) -> dict[str, Any]:
    """Tiled building inference over the village's high-resolution imagery."""
    import cv2
    import numpy as np
    import tensorflow as tf

    ready, evidence = _model_ready()
    if not ready:
        return {"adm4_code": adm4_code, "status": "MODEL_NOT_VALIDATED", "evidence": evidence}

    village = _village_geometry(adm4_code)
    if village is None:
        return {"adm4_code": adm4_code, "status": "NO_BOUNDARY",
                "reason": "ADM4 code absent from the boundary registry"}
    bounds = village["bounds"]
    started = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    zoom, grid = _choose_zoom(bounds)
    imagery, missing = _fetch_tiles(grid, zoom)
    if missing >= grid["cols"] * grid["rows"]:
        return {"adm4_code": adm4_code, "status": "NO_IMAGERY",
                "reason": "no imagery tile could be downloaded for this village"}

    model = tf.keras.models.load_model(str(MODEL), compile=False)
    tiles = [(row, col)
             for row in range(grid["rows"])
             for col in range(grid["cols"])]
    probability = np.zeros(imagery.shape[:2], dtype=np.float32)
    for start in range(0, len(tiles), batch_size):
        group = tiles[start:start + batch_size]
        batch = []
        for row, col in group:
            patch = imagery[row * TILE:(row + 1) * TILE, col * TILE:(col + 1) * TILE]
            patch = cv2.resize(patch, (TILE, TILE), interpolation=cv2.INTER_AREA)
            normalised = patch.astype(np.float32) / 255.0
            batch.append(np.concatenate([normalised, normalised], axis=-1))
        output = model.predict(np.stack(batch), verbose=0)[..., 0]
        for (row, col), tile_probability in zip(group, output):
            probability[row * TILE:(row + 1) * TILE, col * TILE:(col + 1) * TILE] = tile_probability

    view = _tile_bounds(grid["x0"], grid["y0"], zoom)
    last = _tile_bounds(grid["x1"], grid["y1"], zoom)
    lon_span = (last[2] - view[0]) / (grid["cols"] * TILE)
    lat_span = (view[3] - last[1]) / (grid["rows"] * TILE)
    transform = (lon_span, 0.0, view[0], 0.0, -lat_span, view[3])

    # Only the village's own polygon counts: the tile grid is rectangular and
    # would otherwise report the neighbours' buildings as this village's.
    inside = _rasterise_mask(village["geometry"], imagery.shape[:2], transform)
    mask = ((probability > THRESHOLD) & inside).astype(np.uint8)
    centre_lat = (bounds[1] + bounds[3]) / 2.0
    pixel_m = _meters_per_pixel(centre_lat, zoom)
    pixel_area = pixel_m * pixel_m
    building_pixels = int(np.count_nonzero(mask))


    mask_path = OUT_DIR / f"mask_{adm4_code}.png"
    cv2.imwrite(str(mask_path), mask * 255)

    # The overlay is for the UI, not a survey: cap the long side so a village
    # panel never downloads a 50 MB PNG.
    overlay = cv2.cvtColor(imagery, cv2.COLOR_RGB2BGR)
    overlay[mask > 0] = (0.35 * overlay[mask > 0] + 0.65 * np.array([0, 0, 255])).astype(np.uint8)
    longest = max(overlay.shape[:2])
    if longest > OVERLAY_MAX_SIDE:
        scale = OVERLAY_MAX_SIDE / longest
        overlay = cv2.resize(overlay, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    overlay_path = OUT_DIR / f"overlay_{adm4_code}.png"
    cv2.imwrite(str(overlay_path), overlay)

    features = polygonise(mask, transform, MIN_AREA_M2 / pixel_area)
    for feature in features:
        feature["properties"]["area_m2"] = round(
            feature["properties"].get("pixel_count", 0) * pixel_area, 1)
        feature["properties"].pop("pixel_count", None)
    geojson_path = OUT_DIR / f"geojson_{adm4_code}.json"
    geojson_path.write_text(json.dumps({
        "type": "FeatureCollection",
        "features": features,
    }, ensure_ascii=False), encoding="utf-8")

    footprint = footprint_count(adm4_code)
    record = {
        "adm4_code": adm4_code,
        "task": "building_segmentation",
        "status": "PREDICTION_AVAILABLE",
        "model_name": "xbd_building_experiment (compact_unet_6ch)",
        "model_artifact": evidence.get("model_artifact"),
        "model_validated": True,
        "model_test_metrics": evidence.get("test"),
        "image_source": "Esri World Imagery",
        "imagery_zoom": zoom,
        "imagery_resolution_m": round(pixel_m, 3),
        "imagery_license": "Esri World Imagery / Maxar (attribution shown on the map)",
        "grid": {**grid, "tile": TILE, "tiles": len(tiles), "missing_tiles": missing,
                 "width_px": int(imagery.shape[1]), "height_px": int(imagery.shape[0])},
        "crs": "EPSG:3857 (Web Mercator tiles); polygons reprojected to EPSG:4326",
        "threshold": THRESHOLD,
        "pixel_area_m2": round(pixel_area, 3),
        "building_pixels": building_pixels,
        "building_area_m2": round(building_pixels * pixel_area, 1),
        "polygon_count": len(features),
        "probability_mean": round(float(probability.mean()), 4),
        "probability_max": round(float(probability.max()), 4),
        "mask_path": str(mask_path.relative_to(REPO_ROOT)).replace("\\", "/"),
        "overlay_path": str(overlay_path.relative_to(REPO_ROOT)).replace("\\", "/"),
        "geojson_path": str(geojson_path.relative_to(REPO_ROOT)).replace("\\", "/"),
        "footprint_check": footprint,
        "bounds_wgs84": list(bounds),
        "note": ("Tiled 256x256 Esri z18 imagery (≈0,6 m/px) through the validated "
                 "xBD building model; area = pixels x pixel area at the village latitude. "
                 "Building presence, never damage."),
        "elapsed_sec": round(time.time() - started, 1),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    (OUT_DIR / f"record_{adm4_code}.json").write_text(
        json.dumps(record, indent=1, ensure_ascii=False), encoding="utf-8")
    return record


def polygonise(mask: Any, transform: tuple[float, float, float,
                                           float, float, float],
               min_pixels: float = 12.0) -> list[dict[str, Any]]:
    """Connected mask regions -> GeoJSON polygons in EPSG:4326.

    Built from rasterio's polygoniser with the tile grid's own affine transform
    (Web-Mercator tile pyramid), so no degrees-to-metres guess is involved.
    Shape area is measured in degrees here, so the speck filter is compared
    against the grid's own pixel area rather than a fixed number.
    """
    import numpy as np
    from rasterio.features import shapes
    from shapely.geometry import mapping, shape

    pixel_area_deg = abs(transform[0] * transform[4] - transform[1] * transform[3])
    out: list[dict[str, Any]] = []
    mask_bool = mask.astype(bool)
    for geometry, value in shapes(mask.astype(np.uint8), mask=mask_bool, transform=transform):
        if not value:
            continue
        polygon = shape(geometry)
        pixels = polygon.area / pixel_area_deg
        if pixels < min_pixels:
            continue
        out.append({
            "type": "Feature",
            "properties": {"pixel_count": int(round(pixels))},
            "geometry": mapping(polygon),
        })
    return out


def footprint_count(adm4_code: str) -> dict[str, Any] | None:
    """The Microsoft footprint count for the village, for an independent check."""
    if not FOOTPRINT_INDEX.exists():
        return None
    with FOOTPRINT_INDEX.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("adm4_code") == adm4_code:
                return {
                    "source": row.get("source"),
                    "building_count": row.get("building_count"),
                    "footprint_area_m2": row.get("footprint_area_m2"),
                    "semantics": "independent footprint release; not a damage label",
                }
    return None


def rebuild_index() -> dict[str, Any]:
    """Compact index of every completed village record, read once by the API."""
    records = {}
    for path in sorted(OUT_DIR.glob("record_*.json")):
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        code = document.get("adm4_code")
        if code:
            records[code] = document
    payload = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "villages": len(records),
        "threshold": THRESHOLD,
        "records": records,
    }
    INDEX_PATH.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return {"villages": len(records),
            "index": str(INDEX_PATH.relative_to(REPO_ROOT)).replace("\\", "/")}


if __name__ == "__main__":
    import sys

    codes = sys.argv[1:] or ["ID1371110021", "ID6208021004", "ID8106010010", "ID3671042002"]
    for code in codes:
        result = segment(code)
        print(json.dumps({key: result.get(key) for key in (
            "adm4_code", "status", "building_pixels", "building_area_m2",
            "polygon_count", "grid", "probability_mean", "reason")}, ensure_ascii=False))
    print(json.dumps(rebuild_index(), ensure_ascii=False))
