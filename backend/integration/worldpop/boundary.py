"""Read and validate the authoritative desa boundary dataset for planning.

Source of truth: ``backend/data/batas_desa/IDN_Final_WGS84.parquet`` (the same
file :mod:`integration.registry` reads). Read-only.

Pre-flight checks (all raise :class:`PlanError`; none is silently repaired):

* the GeoParquet CRS is EPSG:4326;
* every ``ADM4_PCODE`` is non-empty, matches ``^ID\\d{10}$`` and is unique;
* every geometry is a valid, non-empty Polygon/MultiPolygon;
* each geometry's SHA-256 is computed from the exact coordinates that will be
  submitted, so a boundary edit changes the plan.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

from . import identity
from .planner import FeatureFact, PlanError

DEFAULT_BOUNDARY = (
    Path(__file__).resolve().parent.parent.parent / "data" / "batas_desa" / "IDN_Final_WGS84.parquet"
)
_PCODE_RE = re.compile(r"\AID\d{10}\Z")
_GEOMETRY_COLUMN = "geometry"
_REQUIRED_COLUMNS = ("ADM4_PCODE", _GEOMETRY_COLUMN, "validOn")


class BoundaryError(PlanError):
    """The boundary dataset fails a pre-flight invariant."""


def _check_crs(path: Path) -> None:
    import json

    import pyarrow.parquet as pq

    metadata = pq.read_schema(path).metadata or {}
    raw_geo = metadata.get(b"geo")
    if not raw_geo:
        raise BoundaryError(f"{path} is not GeoParquet (no 'geo' metadata)")
    try:
        geo = json.loads(raw_geo)
        crs = geo["columns"][_GEOMETRY_COLUMN]["crs"]
    except (ValueError, KeyError, TypeError) as exc:
        raise BoundaryError(f"{path}: unreadable GeoParquet CRS") from exc
    epsg = (crs.get("id") or {}) if isinstance(crs, dict) else {}
    if str(epsg.get("authority", "")).upper() != "EPSG" or int(epsg.get("code", 0)) != 4326:
        raise BoundaryError(f"{path}: CRS is not EPSG:4326 (got {crs.get('name')!r})")


def geometry_object(geom: Any) -> dict:
    """GeoJSON geometry object from a shapely geometry (rings as lon/lat lists)."""
    from shapely.geometry import mapping

    return mapping(geom)


def _vertex_count(geom: Any) -> int:
    if geom.geom_type == "Polygon":
        parts = [geom]
    elif geom.geom_type == "MultiPolygon":
        parts = list(geom.geoms)
    else:
        raise BoundaryError(f"unsupported geometry type {geom.geom_type}")
    total = 0
    for part in parts:
        total += len(part.exterior.coords)
        for ring in part.interiors:
            total += len(ring.coords)
    return total


def load_features(
    path: str | Path | None = None,
    *,
    valid_on_expected: str | None = None,
) -> list[FeatureFact]:
    """Return one :class:`FeatureFact` per desa, validated and hashed."""
    import pyarrow.parquet as pq
    from pyproj import Geod
    from shapely import wkb

    source = Path(path) if path is not None else DEFAULT_BOUNDARY
    if not source.exists():
        raise BoundaryError(f"boundary source not found: {source}")
    _check_crs(source)

    table = pq.read_table(source, columns=list(_REQUIRED_COLUMNS))
    codes = table.column("ADM4_PCODE").to_pylist()
    blobs = table.column(_GEOMETRY_COLUMN).to_pylist()
    valid_ons = table.column("validOn").to_pylist()

    if valid_on_expected is not None:
        offenders = {v for v in valid_ons if str(v).strip() != valid_on_expected}
        if offenders:
            raise BoundaryError(
                f"boundary validOn {sorted(offenders)} != expected {valid_on_expected}"
            )

    geod = Geod(ellps="WGS84")
    seen: set[str] = set()
    facts: list[FeatureFact] = []
    for index, (raw_code, blob) in enumerate(zip(codes, blobs)):
        code = "" if raw_code is None else str(raw_code).strip().upper()
        if not code:
            raise BoundaryError(f"row {index}: empty ADM4_PCODE")
        if not _PCODE_RE.match(code):
            raise BoundaryError(f"row {index}: ADM4_PCODE {code!r} is not ID+10 digits")
        if code in seen:
            raise BoundaryError(f"duplicate ADM4_PCODE {code!r} at row {index}")
        seen.add(code)
        if blob is None:
            raise BoundaryError(f"{code}: missing geometry")
        geom = wkb.loads(blob)
        if geom.is_empty or not geom.is_valid:
            raise BoundaryError(f"{code}: invalid or empty geometry")
        if geom.geom_type not in ("Polygon", "MultiPolygon"):
            raise BoundaryError(f"{code}: unsupported geometry {geom.geom_type}")
        area_km2 = abs(geod.geometry_area_perimeter(geom)[0]) / 1_000_000.0
        geometry = geometry_object(geom)
        facts.append(
            FeatureFact(
                adm4=code,
                vertex_count=_vertex_count(geom),
                area_km2=area_km2,
                geometry_sha256=identity.geometry_sha256(geometry),
                blob=blob,
            )
        )
    return facts


def boundary_vintage_of(path: str | Path | None = None) -> str:
    """Return the single ``validOn`` of the boundary file as a provenance string."""
    import pyarrow.parquet as pq

    source = Path(path) if path is not None else DEFAULT_BOUNDARY
    values = set(pq.read_table(source, columns=["validOn"]).column("validOn").to_pylist())
    values = {str(v).strip() for v in values if v is not None}
    if len(values) != 1:
        raise BoundaryError(f"boundary has {len(values)} distinct validOn values")
    return identity.boundary_vintage(values.pop())


def features_by_code(facts: Iterable[FeatureFact]) -> dict[str, FeatureFact]:
    return {f.adm4: f for f in facts}
