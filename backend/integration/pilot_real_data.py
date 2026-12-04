"""Phase 2R — real-data evidence pilot over the xBD archive (full-chip georeferencing).

Phase 2Q mapped each CNN prediction cell through a bounding box fitted to the
tile's *building footprints*. That is wrong whenever the annotation is sparse or
clustered: the derived "tile extent" then shrank to the buildings and every
prediction cell was stretched into that envelope. Phase 2R replaces it with the
authoritative full-chip affine recovered from the label file itself.

The xBD ``*_post_disaster.json`` label carries each footprint twice: ``xy`` in the
imagery's own full-chip pixel frame (0..chip size) and ``lng_lat`` in EPSG:4326.
One affine fitted through the paired vertices georeferences the whole chip — its
four corners included — regardless of where buildings happen to sit. Footprint
envelopes are still computed, but only for the footprint-comparison measurement,
never as the chip extent.

This module runs the *existing* inference path (``pipeline.inference.predict_mask``
and the existing ``model/model_sdss.h5`` weights) unchanged. It is a research
pilot, not a production path:

* it never trains, never saves weights, never touches the integration store;
* it reuses Phase 2P :func:`integration.evidence.aggregate_predicted_points` for
  the per-village count, so the published measurement stays
  ``damage_prediction_points``;
* it never converts a prediction point into a damaged-building count. A second,
  *explicitly separate* measurement (``footprint_overlap_points``) is computed
  only to expose how the model's point count relates to the label geometry, and
  it is labelled as an implementation comparison, not as damage evidence.

Provenance: every emitted point carries the event id, tile id, imagery id,
acquisition date, model id/version, threshold and inference timestamp. Any
missing value stays empty — nothing is synthesised.

Reference measurement
---------------------
The xBD ``*_post_disaster.json`` label file is an *independent annotation set*
(damaged / destroyed building polygons drawn by human annotators). In this pilot
it is used strictly as a **reference measurement** to compare against, never as
input to the model and never merged into the prediction evidence class.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
from shapely.geometry import Polygon

from config import CONF_THRESHOLD, IMG_SIZE
from .evidence import (
    PREDICTED_MEASURE,
    PREDICTED_UNIT,
    aggregate_predicted_points,
)

#: xBD ``subtype`` values that indicate building damage.
XBD_DAMAGE_SUBTYPES: tuple[str, ...] = ("major-damage", "destroyed")

#: xBD tile label subtype for a footprint with an undetermined class.
XBD_UNCLASSIFIED = "un-classified"

#: Model artefact identity: recorded verbatim, never defaulted silently.
DEFAULT_MODEL_ID = "model_sdss.h5"
DEFAULT_MODEL_VERSION = "xbd-resnet50-unet-6ch"

_WKT_POLY_RE = re.compile(r"POLYGON\s*\(\((.*?)\)\)", re.S)

def sha256_file(path: os.PathLike[str] | str, chunk: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(chunk), b""):
            digest.update(block)
    return digest.hexdigest()

def parse_wkt_polygon(wkt: str) -> Polygon | None:
    """Parse a simple ``POLYGON ((x y, ...))`` WKT into a shapely polygon."""
    match = _WKT_POLY_RE.search(wkt or "")
    if not match:
        return None
    points: list[tuple[float, float]] = []
    for pair in match.group(1).split(","):
        numbers = pair.split()
        if len(numbers) < 2:
            return None
        points.append((float(numbers[0]), float(numbers[1])))
    if len(points) < 3:
        return None
    polygon = Polygon(points)
    return polygon if polygon.is_valid else polygon.buffer(0)

@dataclass
class TileRecord:
    """One xBD tile: imagery identity plus its label and target artefacts."""

    event_id: str
    tile_id: str
    post_image: Path
    pre_image: Path | None
    post_label: Path
    target_mask: Path | None
    post_metadata: dict[str, Any]
    pre_metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def capture_date(self) -> str:
        return str(self.post_metadata.get("capture_date") or "")

    @property
    def catalog_id(self) -> str:
        return str(self.post_metadata.get("catalog_id") or "")

    @property
    def imagery_id(self) -> str:
        """Stable imagery identity from the acquisition, not a filename guess."""
        return self.catalog_id or self.tile_id

    @property
    def sensor(self) -> str:
        return str(self.post_metadata.get("sensor") or "")

    @property
    def gsd(self) -> float | None:
        value = self.post_metadata.get("gsd")
        try:
            return float(value) if value is not None else None
        except (TypeError, ValueError):
            return None

def discover_tiles(
    archive_dir: os.PathLike[str] | str, event_id: str
) -> list[TileRecord]:
    """List the tile triplets of one xBD event present on disk, sorted.

    A tile is only returned when the post-disaster image **and** its label file
    exist; a missing target mask is reported as ``None`` rather than invented.
    """
    root = Path(archive_dir)
    images = root / "images"
    labels = root / "labels"
    targets = root / "targets"
    tiles: list[TileRecord] = []

    for label_path in sorted(labels.glob(f"{event_id}_*_post_disaster.json")):
        tile_id = label_path.name[: -len("_post_disaster.json")]
        post_image = images / f"{tile_id}_post_disaster.png"
        if not post_image.exists():
            continue
        pre_image = images / f"{tile_id}_pre_disaster.png"
        target = targets / f"{tile_id}_post_disaster_target.png"
        try:
            post_metadata = json.loads(label_path.read_text(encoding="utf-8")).get(
                "metadata", {}
            )
        except (OSError, ValueError):
            post_metadata = {}
        pre_metadata: dict[str, Any] = {}
        pre_label = labels / f"{tile_id}_pre_disaster.json"
        if pre_label.exists():
            try:
                pre_metadata = json.loads(pre_label.read_text(encoding="utf-8")).get(
                    "metadata", {}
                )
            except (OSError, ValueError):
                pre_metadata = {}
        tiles.append(
            TileRecord(
                event_id=event_id,
                tile_id=tile_id,
                post_image=post_image,
                pre_image=pre_image if pre_image.exists() else None,
                post_label=label_path,
                target_mask=target if target.exists() else None,
                post_metadata=post_metadata,
                pre_metadata=pre_metadata,
            )
        )
    return tiles

@dataclass
class TileFootprints:
    """Building footprints of one tile, in both pixel and lon/lat space."""

    tile_id: str
    entries: list[dict[str, Any]] = field(default_factory=list)
    unparsed: int = 0

    @property
    def damaged(self) -> int:
        return sum(1 for e in self.entries if e["damaged"])

    @property
    def classifyable(self) -> int:
        return sum(1 for e in self.entries if e["subtype"] != XBD_UNCLASSIFIED)

def load_footprints(tile: TileRecord) -> TileFootprints:
    """Read the post-disaster label file into polygons keyed by ``uid``.

    The label file carries the same footprints twice: ``features.xy`` (tile
    pixel coordinates) and ``features.lng_lat`` (geographic coordinates). Both
    are loaded and joined on ``uid``; a footprint whose WKT cannot be parsed is
    counted as ``unparsed`` and left out of any measurement.
    """
    data = json.loads(tile.post_label.read_text(encoding="utf-8"))
    features = data.get("features") or {}
    xy = {f["properties"]["uid"]: f for f in features.get("xy", []) if "properties" in f}
    result = TileFootprints(tile_id=tile.tile_id)

    for feature in features.get("lng_lat", []):
        props = feature.get("properties") or {}
        uid = props.get("uid")
        geo = parse_wkt_polygon(feature.get("wkt", ""))
        pixel_source = xy.get(uid)
        pixel = parse_wkt_polygon(pixel_source["wkt"]) if pixel_source else None
        if geo is None:
            result.unparsed += 1
            continue
        centroid = geo.centroid
        result.entries.append(
            {
                "uid": uid,
                "subtype": str(props.get("subtype") or ""),
                "damaged": str(props.get("subtype") or "") in XBD_DAMAGE_SUBTYPES,
                "centroid_lon": float(centroid.x),
                "centroid_lat": float(centroid.y),
                "geometry": geo,
                "pixel_geometry": pixel,
            }
        )
    return result

def tile_bbox(footprints: Sequence[TileFootprints]) -> tuple[float, float, float, float]:
    """lon/lat bounds covering every parsed footprint of the given tiles."""
    lons: list[float] = []
    lats: list[float] = []
    for tile in footprints:
        for entry in tile.entries:
            minx, miny, maxx, maxy = entry["geometry"].bounds
            lons.extend((minx, maxx))
            lats.extend((miny, maxy))
    if not lons:
        raise ValueError("no footprint geometry; tile bounds unknown")
    return min(lons), min(lats), max(lons), max(lats)

# --------------------------------------------------------------------------
# full-chip georeferencing
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class ChipGeotransform:
    """Authoritative full-chip affine: chip pixel ``(px, py)`` -> ``(lon, lat)``.

    xBD label files carry every annotated footprint twice: ``features.xy`` in
    the imagery's own full-chip pixel frame (0..chip size) and
    ``features.lng_lat`` in EPSG:4326. One affine fitted through the paired
    vertices georeferences the *entire* chip — its four corners included — with
    no reference to where buildings happen to cluster.
    """

    lon_of_x: float
    lon_of_y: float
    lon_of_1: float
    lat_of_x: float
    lat_of_y: float
    lat_of_1: float
    chip_size: tuple[int, int]
    residual_deg: float
    vertex_pairs: int

    def lonlat(self, px: float, py: float) -> tuple[float, float]:
        """Map a chip pixel to ``(lon, lat)`` with the fitted affine."""
        lon = self.lon_of_x * px + self.lon_of_y * py + self.lon_of_1
        lat = self.lat_of_x * px + self.lat_of_y * py + self.lat_of_1
        return lon, lat

    def corner_lonlat(self) -> list[tuple[float, float]]:
        """The four chip corners in NW, NE, SW, SE order."""
        width, height = self.chip_size
        return [
            self.lonlat(0, 0),
            self.lonlat(width, 0),
            self.lonlat(0, height),
            self.lonlat(width, height),
        ]

    def extent(self) -> tuple[float, float, float, float]:
        """Axis-aligned ``(lon_min, lat_min, lon_max, lat_max)`` of the chip."""
        corners = self.corner_lonlat()
        lons = [c[0] for c in corners]
        lats = [c[1] for c in corners]
        return min(lons), min(lats), max(lons), max(lats)


#: Largest accepted affine residual, in degrees. The xBD ground truth is
#: generated by an exact chip transform, so the true fit lands near 1e-9 deg;
#: 1e-6 deg (~0.1 m) rejects any fit that is not the chip's own frame.
MAX_GEOTRANSFORM_RESIDUAL_DEG = 1e-6


def _chip_affine_pairs(tile: TileRecord) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """Pair ``xy`` and ``lng_lat`` exterior vertices of the same footprint uids."""
    data = json.loads(tile.post_label.read_text(encoding="utf-8"))
    features = data.get("features") or {}
    xy_by_uid = {
        f["properties"]["uid"]: f["wkt"]
        for f in features.get("xy", [])
        if "properties" in f
    }
    pairs: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for feature in features.get("lng_lat", []):
        props = feature.get("properties") or {}
        uid = props.get("uid")
        if uid not in xy_by_uid:
            continue
        pixel_poly = parse_wkt_polygon(xy_by_uid[uid])
        geo_poly = parse_wkt_polygon(feature.get("wkt", ""))
        if pixel_poly is None or geo_poly is None:
            continue
        pixel_ring = list(pixel_poly.exterior.coords)
        geo_ring = list(geo_poly.exterior.coords)
        if len(pixel_ring) != len(geo_ring):
            continue
        pairs.extend(zip(pixel_ring, geo_ring))
    return pairs


def fit_chip_geotransform(
    tile: TileRecord,
    *,
    max_residual_deg: float = MAX_GEOTRANSFORM_RESIDUAL_DEG,
) -> ChipGeotransform | None:
    """Fit the full-chip affine from the label's paired pixel/geographic frames.

    Returns ``None`` when the label carries too few pairs, a degenerate
    (collinear / single-point) design, or a fit worse than ``max_residual_deg``.
    A ``None`` here means the tile's chip coordinates are not recoverable from
    authoritative source metadata and it must be quarantined, never assumed.
    """
    pairs = _chip_affine_pairs(tile)
    if len(pairs) < 3:
        return None
    pixel = np.asarray([p[0] for p in pairs], dtype=float)
    geo = np.asarray([p[1] for p in pairs], dtype=float)
    design = np.column_stack([pixel[:, 0], pixel[:, 1], np.ones(len(pixel))])
    if np.linalg.matrix_rank(design) < 3:
        return None
    lon_coef, *_ = np.linalg.lstsq(design, geo[:, 0], rcond=None)
    lat_coef, *_ = np.linalg.lstsq(design, geo[:, 1], rcond=None)
    residual = float(
        np.sqrt(np.mean((geo[:, 0] - design @ lon_coef) ** 2 + (geo[:, 1] - design @ lat_coef) ** 2))
    )
    if not np.isfinite(residual) or residual > max_residual_deg:
        return None
    width = tile.post_metadata.get("width") or tile.post_metadata.get("original_width") or IMG_SIZE[0]
    height = tile.post_metadata.get("height") or tile.post_metadata.get("original_height") or IMG_SIZE[1]
    return ChipGeotransform(
        lon_of_x=float(lon_coef[0]),
        lon_of_y=float(lon_coef[1]),
        lon_of_1=float(lon_coef[2]),
        lat_of_x=float(lat_coef[0]),
        lat_of_y=float(lat_coef[1]),
        lat_of_1=float(lat_coef[2]),
        chip_size=(int(width), int(height)),
        residual_deg=residual,
        vertex_pairs=len(pairs),
    )

# --------------------------------------------------------------------------
# model run
# --------------------------------------------------------------------------
def predict_tile_mask(model: Any, tile: TileRecord) -> np.ndarray:
    """Call the existing inference path unchanged (no retraining, no weights)."""
    from pipeline.inference import predict_mask

    return predict_mask(
        model,
        str(tile.post_image),
        pre_img_path=str(tile.pre_image) if tile.pre_image else None,
    )

def mask_to_tile_points(mask: np.ndarray, threshold: float) -> list[tuple[int, int, float]]:
    """Every 16-pixel grid cell whose mean exceeds ``threshold``.

    Mirrors the grid branch of :func:`pipeline.inference.mask_to_points` but keeps
    the pixel cell so the pilot can map it back to geographic coordinates using
    the tile's own footprint extents (the inference grid branch instead stretches
    over a bounding box and discards provenance).
    """
    from config import GRID_SIZE

    rows, cols = mask.shape[0] // GRID_SIZE, mask.shape[1] // GRID_SIZE
    points: list[tuple[int, int, float]] = []
    for r in range(rows):
        for c in range(cols):
            cell = mask[
                r * GRID_SIZE : (r + 1) * GRID_SIZE,
                c * GRID_SIZE : (c + 1) * GRID_SIZE,
            ]
            mean = float(cell.mean())
            if mean >= threshold:
                points.append((r, c, mean))
    return points

def pixel_to_lonlat(
    px: float, py: float, geotransform: ChipGeotransform
) -> tuple[float, float]:
    """Map a full-chip pixel to lon/lat with the chip's own affine transform.

    Phase 2R: the transform is fitted from the label's paired ``xy`` /
    ``lng_lat`` frames (:func:`fit_chip_geotransform`), so it covers the whole
    1024x1024 chip. It is *not* derived from the envelope of building footprints;
    an empty or clustered annotation set can no longer shrink or shift the
    mapping. ``px``/``py`` are chip pixels (a half-pixel offset centres a 16-px
    prediction cell on its coordinate).
    """
    return geotransform.lonlat(px, py)

def build_village_index(boundaries: Any) -> tuple[Any, list[str]]:
    """Spatial index over the ADM4 polygons, built once per run.

    ``boundaries.contains(point)`` in a loop is an O(points × polygons) scan; on the
    real layer that is thousands of polygons per candidate point. The index answers
    the same exact ``contains`` predicate while touching only the polygons whose
    bounding box contains the probe.
    """
    from shapely import STRtree

    geometries = list(boundaries.geometry)
    codes = [str(code).upper() for code in boundaries["ADM4_PCODE"]]
    return STRtree(geometries), codes


def assign_village(
    lon: float,
    lat: float,
    index: tuple[Any, list[str]],
    *,
    excluded: Any = None,
) -> tuple[str, str | None]:
    """Indexed point-in-polygon village lookup; returns ``(adm4, reason)``.

    A point is quarantined when it falls outside every village polygon, inside
    more than one, or inside ``excluded`` — the STRtree of every tile's annotation footprints.
    annotation footprints, i.e. the overlapping-tile double-count case. The
    exclusion layer is external geometry, never the label of the predicted tile.
    """
    from shapely.geometry import Point

    probe = Point(lon, lat)
    if excluded is not None:
        tree, own_tile_id, tile_ids = excluded
        hits = tree.query(probe, predicate="within")
        if any(tile_ids[int(i)] != own_tile_id for i in hits):
            return "", "inside_other_tile_annotation"
    tree, codes = index
    candidates = tree.query(probe, predicate="within")
    if not candidates.size:
        return "", "outside_any_village_polygon"
    if candidates.size > 1:
        return "", "ambiguous_multiple_villages"
    return codes[int(candidates[0])], None

# --------------------------------------------------------------------------
# measurement comparison (implementation evidence, not damage evidence)
# --------------------------------------------------------------------------
def footprint_support(
    points: Sequence[Mapping[str, Any]], footprints: Sequence[TileFootprints]
) -> dict[str, Any]:
    """How many prediction points fall inside a building footprint.

    This is a *comparison measurement*: it asks whether the model's point grid
    coincides with the label footprints. It is deliberately reported separately
    from ``damage_prediction_points`` because a point inside a footprint is not
    proof that the building is damaged.
    """
    from shapely import STRtree
    from shapely.geometry import Point

    by_tile = {t.tile_id: t for t in footprints}
    trees = {}
    for tile in footprints:
        if tile.entries:
            trees[tile.tile_id] = STRtree([e["geometry"] for e in tile.entries])
    supported = unsupported = 0
    supported_damaged = supported_undamaged = 0
    for point in points:
        tile = by_tile.get(point["properties"]["tile_id"])
        if tile is None:
            continue
        tree = trees.get(tile.tile_id)
        hits = tree.query(Point(point["geometry"]["coordinates"]), predicate="within") if tree is not None else np.empty(0, int)
        if not hits.size:
            unsupported += 1
            continue
        supported += 1
        if tile.entries[int(hits[0])]["damaged"]:
            supported_damaged += 1
        else:
            supported_undamaged += 1
    return {
        "points_inside_footprint": supported,
        "points_outside_footprint": unsupported,
        "points_inside_damaged_footprint": supported_damaged,
        "points_inside_undamaged_footprint": supported_undamaged,
    }


def compare_reference(
    points: Sequence[Mapping[str, Any]],
    footprints: Sequence[TileFootprints],
    *,
    radius_deg: float,
) -> dict[str, Any]:
    """Point-vs-annotation comparison, explicitly labelled as such.

    For each prediction point, the nearest annotated *damaged* footprint
    centroid within ``radius_deg`` is recorded. Reference footprints never enter
    the prediction evidence class and no metric here is reported as accuracy of
    damage detection: the prediction unit (a 16-px cell) and the reference unit
    (a building polygon) are different measurements.
    """
    from shapely import STRtree
    from shapely.geometry import Point

    centroids = [
        (e["centroid_lon"], e["centroid_lat"])
        for t in footprints
        for e in t.entries
        if e["damaged"]
    ]
    if centroids:
        tree = STRtree([Point(lon, lat) for lon, lat in centroids])
        coords = np.asarray(centroids, dtype=float)
    else:
        tree = None
        coords = np.empty((0, 2), dtype=float)
    matched = 0
    distances: list[float] = []
    for point in points:
        lon, lat = point["geometry"]["coordinates"]
        if tree is None:
            continue
        near = tree.query(Point(lon, lat), predicate="dwithin", distance=radius_deg)
        if not near.size:
            continue
        candidates = coords[near]
        nearest = float(np.min(np.hypot(candidates[:, 0] - lon, candidates[:, 1] - lat)))
        matched += 1
        distances.append(nearest)
    return {
        "measurement_boundary": (
            "prediction unit = 16px cell point; reference unit = annotated building "
            "polygon; not comparable as detection accuracy"
        ),
        "radius_deg": radius_deg,
        "prediction_points": len(points),
        "points_with_damaged_footprint_within_radius": matched,
        "nearest_damaged_footprint_distance_deg": (
            {
                "count": len(distances),
                "min": min(distances),
                "median": float(np.median(distances)),
                "max": max(distances),
            }
            if distances
            else None
        ),
    }

# --------------------------------------------------------------------------
# evidence rows
# --------------------------------------------------------------------------
def points_to_features(
    *,
    tile: TileRecord,
    points: Sequence[tuple[int, int, float]],
    geotransform: ChipGeotransform,
    village_index: tuple[Any, list[str]],
    model_id: str,
    model_version: str,
    threshold: float,
    inference_at: str,
    excluded: Any = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build prediction features and point-level quarantine.

    Each 16-px grid cell is mapped with the tile's full-chip affine
    (``geotransform``), never with a bounding box derived from building
    footprints. ``excluded`` is the prepared union of annotation footprints
    belonging to *other* tiles that occupy the same coordinates. Overlapping xBD
    tiles would otherwise let two tiles predict the same ground twice, so those
    points are quarantined and counted — never dropped silently.
    """
    from config import GRID_SIZE

    features: list[dict[str, Any]] = []
    quarantined: list[dict[str, Any]] = []
    for r, c, mean in points:
        px = (c + 0.5) * GRID_SIZE
        py = (r + 0.5) * GRID_SIZE
        lon, lat = pixel_to_lonlat(px, py, geotransform)
        adm4, reason = assign_village(lon, lat, village_index, excluded=excluded)
        properties = {
            "event_id": tile.event_id,
            "tile_id": tile.tile_id,
            "imagery_id": tile.imagery_id,
            "imagery_acquired_at": tile.capture_date,
            "inference_at": inference_at,
            "source": "sdss_cnn",
            "measure": PREDICTED_MEASURE,
            "unit": PREDICTED_UNIT,
            "threshold": threshold,
            "model_id": model_id,
            "model_version": model_version,
            "pixel_x": px,
            "pixel_y": py,
            "mask_mean": round(mean, 6),
            "ADM4_PCODE": adm4,
        }
        feature = {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": properties,
        }
        if adm4:
            features.append(feature)
        else:
            properties["quarantine_reason"] = reason
            quarantined.append(feature)
    return features, quarantined

def build_village_records(
    aggregate: Any,
    boundaries: Any,
    footprints: Sequence[TileFootprints],
) -> list[dict[str, Any]]:
    """Per-village prediction block joined to its administrative identity."""
    index = boundaries.set_index("ADM4_PCODE")
    records: list[dict[str, Any]] = []
    for adm4, block in sorted(aggregate.villages.items()):
        row = index.loc[adm4]
        records.append(
            {
                "adm4": adm4,
                "desa": row["ADM4_EN"],
                "kecamatan": row["ADM3_EN"],
                "kabupaten": row["ADM2_EN"],
                "provinsi": row["ADM1_EN"],
                "prediction_points": block["prediction_points"],
                "measure": block["measure"],
                "unit": block["unit"],
                "events": block["events"],
            }
        )
    return records

def reference_totals(footprints: Sequence[TileFootprints]) -> dict[str, Any]:
    """Independent annotation totals — a separate measurement, never merged."""
    total = sum(len(t.entries) for t in footprints)
    damaged = sum(t.damaged for t in footprints)
    unclassified = sum(
        1 for t in footprints for e in t.entries if e["subtype"] == XBD_UNCLASSIFIED
    )
    return {
        # ``tile_id`` is ``<event>_00000123``; splitting off the last underscore
        # keeps the event id, whatever its own hyphens.
        "event_id": footprints[0].tile_id.rsplit("_", 1)[0] if footprints else "",
        "tiles_with_footprints": sum(1 for t in footprints if t.entries),
        "tiles_searched": len(footprints),
        "tiles_without_footprints": sum(1 for t in footprints if not t.entries),
        "footprints": total,
        "footprints_damaged_or_destroyed": damaged,
        "footprints_unclassified": unclassified,
        "label_source": "xBD annotation (post_disaster label file)",
        "measure_kind": "verified_damage",
        "note": (
            "xBD annotation is an independent reference measurement. It is NOT the "
            "SDSS CNN output and is NOT written into a predicted_damage row."
        ),
    }

def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def load_boundaries(path: os.PathLike[str] | str):
    """The ADM4 boundary layer in EPSG:4326 (read-only)."""
    import geopandas as gpd

    columns = [
        "ADM4_PCODE",
        "ADM4_EN",
        "ADM3_EN",
        "ADM2_EN",
        "ADM1_EN",
        "geometry",
    ]
    if str(path).endswith(".parquet"):
        frame = gpd.read_parquet(path, columns=columns)
    else:
        frame = gpd.read_file(path)[columns]
    return frame.to_crs(4326)

def validate_spatial_join(
    points: Sequence[Mapping[str, Any]],
    quarantined: Sequence[Mapping[str, Any]],
    boundaries: Any,
) -> dict[str, Any]:
    """Independently re-join every retained point against the ADM4 layer.

    This does not reuse :func:`assign_village`: it rebuilds a fresh STRtree over
    the boundary geometries and re-answers ``within`` for each point with no
    spatial index carried over from the run. It proves three promises:

    * every retained point resolves to exactly one village polygon;
    * the stored ``ADM4_PCODE`` equals the code from this independent join;
    * every quarantined point is, in fact, not cleanly attributable (outside
      every polygon or inside more than one).
    """
    from shapely import STRtree
    from shapely.geometry import Point

    geometries = list(boundaries.geometry)
    codes = [str(c).upper() for c in boundaries["ADM4_PCODE"]]
    tree = STRtree(geometries)

    def resolve(lon: float, lat: float) -> list[int]:
        return list(tree.query(Point(lon, lat), predicate="within"))

    single = mismatched = unmatched = ambiguous = 0
    mismatches: list[dict[str, Any]] = []
    for feature in points:
        lon, lat = feature["geometry"]["coordinates"]
        hits = resolve(lon, lat)
        if len(hits) == 1:
            single += 1
            stored = str(feature["properties"].get("ADM4_PCODE") or "").upper()
            if stored != codes[hits[0]]:
                mismatched += 1
                if len(mismatches) < 10:
                    mismatches.append(
                        {"tile_id": feature["properties"].get("tile_id"),
                         "stored": stored,
                         "joined": codes[hits[0]]}
                    )
        elif not hits:
            unmatched += 1
        else:
            ambiguous += 1

    quarantined_clean = 0
    for feature in quarantined:
        lon, lat = feature["geometry"]["coordinates"]
        if len(resolve(lon, lat)) == 1:
            quarantined_clean += 1

    return {
        "retained_points": len(points),
        "exactly_one_village": single,
        "stored_code_mismatch": mismatched,
        "retained_outside_any_village": unmatched,
        "retained_ambiguous": ambiguous,
        "mismatch_examples": mismatches,
        "quarantined_points": len(quarantined),
        "quarantined_cleanly_attributable": quarantined_clean,
        "consistent": (mismatched == 0 and unmatched == 0 and ambiguous == 0
                       and quarantined_clean == 0),
    }

def run_pilot(
    *,
    archive_dir: os.PathLike[str] | str,
    boundaries_path: os.PathLike[str] | str,
    registry: Any,
    event_id: str,
    model: Any,
    model_path: os.PathLike[str] | str,
    model_id: str = DEFAULT_MODEL_ID,
    model_version: str = DEFAULT_MODEL_VERSION,
    threshold: float = CONF_THRESHOLD,
    max_tiles: int | None = None,
) -> dict[str, Any]:
    """Run the pilot for one event and return every artefact as one document.

    ``registry`` is a :class:`integration.registry.DesaRegistry`; it decides
    whether a village code is registered, exactly as in Phase 2P. Nothing is
    written to the integration store, the model file, or the output directory.
    """
    boundaries = load_boundaries(boundaries_path)
    village_index = build_village_index(boundaries)
    tiles = discover_tiles(archive_dir, event_id)
    if max_tiles is not None:
        tiles = tiles[:max_tiles]
    if not tiles:
        raise FileNotFoundError(
            f"no {event_id} tile triplet (image + label) found under {archive_dir}"
        )

    inference_at = utc_now()
    all_features: list[dict[str, Any]] = []
    quarantined: list[dict[str, Any]] = []
    footprints: list[TileFootprints] = []
    per_tile: list[dict[str, Any]] = []

    for tile in tiles:
        footprints.append(load_footprints(tile))

    # Overlapping xBD tiles cover the same ground twice. A point mapped from one
    # tile that falls inside a *different* tile's annotation footprint would
    # double-count the same location; it is quarantined with its reason. One
    # STRtree over every footprint (carrying its tile id) answers the same
    # predicate in log time; a union per tile took ~60 s per tile.
    from shapely import STRtree

    all_geometries: list[Any] = []
    all_tile_ids: list[str] = []
    for tile, tile_footprints in zip(tiles, footprints):
        for entry in tile_footprints.entries:
            all_geometries.append(entry["geometry"])
            all_tile_ids.append(tile.tile_id)
    exclusion = STRtree(all_geometries) if all_geometries else None

    for index, tile in enumerate(tiles):
        tile_footprints = footprints[index]
        # Phase 2R: georeference with the full chip's own affine, fitted from the
        # label's paired pixel/geographic frames. The footprint envelope is used
        # ONLY for footprint comparison, never as the chip extent. A tile whose
        # chip coordinates cannot be recovered from source metadata is
        # quarantined with an explicit reason — never assumed from its buildings.
        geotransform = fit_chip_geotransform(tile)
        if geotransform is None:
            per_tile.append(
                {
                    "tile_id": tile.tile_id,
                    "status": "quarantined",
                    "reason": "no_chip_geotransform",
                }
            )
            continue

        excluded = (
            (exclusion, tile.tile_id, all_tile_ids) if exclusion is not None else None
        )
        mask = predict_tile_mask(model, tile)
        cell_points = mask_to_tile_points(mask, threshold)
        features, tile_quarantine = points_to_features(
            tile=tile,
            points=cell_points,
            geotransform=geotransform,
            village_index=village_index,
            model_id=model_id,
            model_version=model_version,
            threshold=threshold,
            inference_at=inference_at,
            excluded=excluded,
        )
        all_features.extend(features)
        quarantined.extend(tile_quarantine)
        per_tile.append(
            {
                "tile_id": tile.tile_id,
                "status": "processed",
                "imagery_id": tile.imagery_id,
                "imagery_acquired_at": tile.capture_date,
                "sensor": tile.sensor,
                "gsd_m": tile.gsd,
                "footprints": len(tile_footprints.entries),
                "footprints_damaged": tile_footprints.damaged,
                "footprints_unparsed": tile_footprints.unparsed,
                "grid_cells_over_threshold": len(cell_points),
                "points_attributed": len(features),
                "points_quarantined": len(tile_quarantine),
                "chip_size": list(geotransform.chip_size),
                "chip_corners": [list(c) for c in geotransform.corner_lonlat()],
                "chip_extent": list(geotransform.extent()),
                "geotransform_residual_deg": geotransform.residual_deg,
                "geotransform_vertex_pairs": geotransform.vertex_pairs,
            }
        )

    aggregate = aggregate_predicted_points(
        all_features,
        registry,
        source="sdss_cnn",
        model_id=model_id,
        model_version=model_version,
        threshold=threshold,
    )
    villages = build_village_records(aggregate, boundaries, footprints)

    validation = validate_spatial_join(all_features, quarantined, boundaries)

    return {
        "phase": "2R",
        "event_id": event_id,
        "model": {
            "model_id": model_id,
            "model_version": model_version,
            "model_path": str(model_path),
            "model_sha256": sha256_file(model_path),
            "threshold": threshold,
            "img_size": list(IMG_SIZE),
            "inference_at": inference_at,
        },
        "inputs": {
            "archive_dir": str(archive_dir),
            "boundaries_path": str(boundaries_path),
            "tiles_discovered": len(tiles),
            "tiles_processed": sum(1 for t in per_tile if t["status"] == "processed"),
            "georeferencing": "full_chip_affine",
        },
        "per_tile": per_tile,
        "prediction_evidence": {
            "measure": PREDICTED_MEASURE,
            "unit": PREDICTED_UNIT,
            "evidence_class": "predicted_damage",
            "aggregate": aggregate.as_report(),
            "villages": villages,
        },
        "points": all_features,
        "quarantined_points": quarantined,
        "quarantine_reasons": _tally(
            p["properties"].get("quarantine_reason") for p in quarantined
        ),
        "spatial_validation": validation,
        "footprint_support": footprint_support(all_features, footprints),
        "reference_comparison": compare_reference(
            all_features, footprints, radius_deg=2.0 * _tile_pixel_deg(tiles, footprints)
        ),
        "reference": reference_totals(footprints),
    }


def _tally(values: Iterable[Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        key = str(value)
        counts[key] = counts.get(key, 0) + 1
    return counts

def _tile_pixel_deg(
    tiles: Sequence[TileRecord], footprints: Sequence[TileFootprints]
) -> float:
    """One tile pixel in degrees, measured from the tiles' own extents."""
    spans: list[float] = []
    for tile, tile_footprints in zip(tiles, footprints):
        if not tile_footprints.entries:
            continue
        lon_min, _lat_min, lon_max, _lat_max = tile_bbox([tile_footprints])
        spans.append((lon_max - lon_min) / IMG_SIZE[0])
    if not spans:
        return 0.001
    return float(np.median(spans))

def write_artifacts(
    document: Mapping[str, Any], out_dir: os.PathLike[str] | str
) -> dict[str, str]:
    """Write the pilot artefact set to ``out_dir``; nothing else is touched."""
    root = Path(out_dir)
    root.mkdir(parents=True, exist_ok=True)
    paths: dict[str, str] = {}
    for name in ("points", "quarantined_points"):
        collection = {
            "type": "FeatureCollection",
            "name": f"phase{document.get('phase', '2R').lower()}_{document['event_id']}_{name}",
            "crs": {
                "type": "name",
                "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"},
            },
            "features": list(document.get(name) or []),
        }
        target = root / f"{name}.geojson"
        target.write_text(json.dumps(collection, ensure_ascii=False), encoding="utf-8")
        paths[name] = str(target)

    report = {
        key: value
        for key, value in document.items()
        if key not in ("points", "quarantined_points")
    }
    target = root / "pilot_report.json"
    paths["report"] = str(target)
    report["artifact_paths"] = dict(paths)
    target.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    return paths
