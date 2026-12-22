"""Metadata-only adapters for official satellite observations.

This module reads the existing village imagery catalog and queries metadata
services only. It never requests raster assets, downloads imagery, or runs a
model. FIRMS points are assigned only when they intersect the village polygon.
"""

from __future__ import annotations

import csv
import io
import json
import threading
import time
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

import requests

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
BOUNDARY_PARQUET = BACKEND_ROOT / "data" / "batas_desa" / "IDN_Final_WGS84.parquet"
IMAGERY_INDEX = BACKEND_ROOT / "integration_store" / "segmentation" / "imagery_index.jsonl"

STAC_SEARCH = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
STAC_COLLECTION = "sentinel-1-rtc"
STAC_SOURCE = "Microsoft Planetary Computer STAC"
FIRMS_URLS = (
    "https://firms.modaps.eosdis.nasa.gov/data/active_fire/suomi-npp-viirs-c2/csv/SUOMI_VIIRS_C2_SouthEast_Asia_24h.csv",
    "https://firms.modaps.eosdis.nasa.gov/data/active_fire/noaa-20-viirs-c2/csv/J1_VIIRS_C2_SouthEast_Asia_24h.csv",
)

_METADATA_TTL_SECONDS = 6 * 60 * 60
_FIRMS_TTL_SECONDS = 15 * 60
_cache_lock = threading.Lock()
_metadata_cache: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
_firms_cache: tuple[float, dict[str, Any]] | None = None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@lru_cache(maxsize=1)
def _village_geometries() -> dict[str, Any]:
    """Load the registered ADM4 geometry frame once per process."""
    try:
        import geopandas as gpd

        boundaries = gpd.read_parquet(BOUNDARY_PARQUET)
        if boundaries.crs is not None and str(boundaries.crs).upper() != "EPSG:4326":
            boundaries = boundaries.to_crs("EPSG:4326")
        return {
            str(code).upper(): geometry
            for code, geometry in zip(boundaries["ADM4_PCODE"], boundaries.geometry)
            if geometry is not None and not geometry.is_empty
        }
    except Exception:
        return {}


def village_geometry(adm4_code: str) -> Any | None:
    """Return one registered ADM4 polygon in WGS84."""
    return _village_geometries().get(adm4_code)


_imagery_rows: dict[str, dict[str, Any]] = {}
_imagery_mtime = -1


def _imagery_by_village() -> dict[str, dict[str, Any]]:
    global _imagery_mtime, _imagery_rows
    stamp = IMAGERY_INDEX.stat().st_mtime_ns if IMAGERY_INDEX.exists() else -1
    if stamp == _imagery_mtime:
        return _imagery_rows
    rows: dict[str, dict[str, Any]] = {}
    if stamp != -1:
        try:
            with IMAGERY_INDEX.open(encoding="utf-8") as handle:
                for line in handle:
                    try:
                        row = json.loads(line)
                    except (TypeError, ValueError):
                        continue
                    code = str(row.get("adm4_code") or "").upper()
                    if code:
                        rows[code] = row
        except OSError:
            rows = {}
    _imagery_rows = rows
    _imagery_mtime = stamp
    return rows


def optical_scene_metadata(adm4_code: str) -> dict[str, Any]:
    """Return stored Sentinel-2/Landsat scene metadata for one ADM4."""
    row = _imagery_by_village().get(adm4_code) or {}
    scenes = []
    for scene in row.get("scenes") or []:
        collection = scene.get("collection")
        if collection not in ("sentinel-2-l2a", "landsat-c2-l2"):
            continue
        scenes.append({
            "scene_id": scene.get("scene_id"),
            "source": scene.get("image_source"),
            "collection": collection,
            "platform": scene.get("platform"),
            "acquisition_date": scene.get("acquisition_date"),
            "tile": scene.get("mgrs_tile"),
            "resolution_m": scene.get("image_resolution_m"),
            "cloud_cover_percent": scene.get("cloud_cover"),
            "catalog_status": scene.get("download_status") or "NOT_DOWNLOADED",
            "processing_status": scene.get("preprocessing_status") or "NOT_PROCESSED",
        })
    return {
        "source": "Microsoft Planetary Computer STAC scene catalog (existing local index)",
        "source_url": STAC_SEARCH,
        "catalog_generated_at": None,
        "status": "SCENES_AVAILABLE" if scenes else "NO_CATALOGUED_SCENES",
        "scenes": scenes,
        "limitations": [
            "Metadata/footprint intersection only; image assets were not opened.",
            "Cloud cover is a scene-level quality indicator and may not describe the village footprint.",
            "Single-epoch scene availability does not establish surface change or flood extent.",
        ],
    }


def _scene_geometry_intersects(feature: dict[str, Any], village: Any) -> bool:
    try:
        from shapely.geometry import shape

        geometry = feature.get("geometry")
        return bool(geometry and village.intersects(shape(geometry)))
    except Exception:
        return False


def sentinel1_metadata(adm4_code: str, *, refresh: bool = False) -> dict[str, Any]:
    """Query Sentinel-1 RTC STAC item metadata for a village; never fetch assets."""
    cache_key = (adm4_code, STAC_COLLECTION)
    with _cache_lock:
        cached = _metadata_cache.get(cache_key)
        if cached and cached[0] > time.time() and not refresh:
            return cached[1]

    village = village_geometry(adm4_code)
    if village is None:
        return {
            "status": "BOUNDARY_UNAVAILABLE",
            "source": STAC_SOURCE,
            "collection": STAC_COLLECTION,
            "scenes": [],
            "limitations": ["Village geometry was unavailable; no spatial attribution was attempted."],
        }

    min_x, min_y, max_x, max_y = village.bounds
    body = {
        "collections": [STAC_COLLECTION],
        "bbox": [min_x, min_y, max_x, max_y],
        "datetime": "2019-01-01/..",
        "limit": 50,
    }
    try:
        response = requests.post(STAC_SEARCH, json=body, timeout=12)
        response.raise_for_status()
        payload = response.json()
    except Exception as exc:
        return {
            "status": "SOURCE_UNAVAILABLE",
            "source": STAC_SOURCE,
            "collection": STAC_COLLECTION,
            "source_url": STAC_SEARCH,
            "scenes": [],
            "error": type(exc).__name__,
            "limitations": ["The metadata service did not return a usable response."],
        }

    scenes = []
    for feature in payload.get("features") or []:
        if not _scene_geometry_intersects(feature, village):
            continue
        properties = feature.get("properties") or {}
        scenes.append({
            "scene_id": feature.get("id"),
            "source": "Sentinel-1 RTC (Microsoft Planetary Computer)",
            "collection": STAC_COLLECTION,
            "platform": properties.get("platform"),
            "acquisition_date": properties.get("datetime"),
            "resolution_m": 10,
            "resolution_semantics": "RTC pixel spacing; effective spatial resolution varies by product and processing.",
            "orbit_direction": properties.get("sat:orbit_state"),
            "polarizations": properties.get("sar:polarizations"),
            "instrument_mode": properties.get("sar:instrument_mode"),
            "cloud_cover_percent": None,
            "assets_available": sorted(feature.get("assets") or {}),
            "asset_status": "NOT_DOWNLOADED",
        })
    result = {
        "status": "SCENES_AVAILABLE" if scenes else "NO_SCENES_RETURNED",
        "source": STAC_SOURCE,
        "source_url": STAC_SEARCH,
        "collection": STAC_COLLECTION,
        "queried_at": _utc_now(),
        "search_period": body["datetime"],
        "scenes": scenes,
        "limitations": [
            "STAC metadata and footprints only; SAR backscatter was not downloaded or interpreted.",
            "Sentinel-1 availability is not a flood indication; no pre/post water classification was run.",
            "Search returns at most 50 intersecting candidates and is not event-date-specific.",
        ],
    }
    with _cache_lock:
        _metadata_cache[cache_key] = (time.time() + _METADATA_TTL_SECONDS, result)
    return result


def _fetch_firms(*, refresh: bool = False) -> dict[str, Any]:
    global _firms_cache
    with _cache_lock:
        if _firms_cache and _firms_cache[0] > time.time() and not refresh:
            return _firms_cache[1]

    detections = []
    errors = []
    fetched_at = _utc_now()
    for url in FIRMS_URLS:
        try:
            response = requests.get(url, timeout=12)
            response.raise_for_status()
            reader = csv.DictReader(io.StringIO(response.text.lstrip("\ufeff")))
            for row in reader:
                try:
                    detections.append({
                        "latitude": float(row["latitude"]),
                        "longitude": float(row["longitude"]),
                        "acquisition_date": row.get("acq_date"),
                        "acquisition_time": row.get("acq_time"),
                        "satellite": row.get("satellite"),
                        "instrument": row.get("instrument"),
                        "confidence": row.get("confidence"),
                        "frp_mw": float(row["frp"]) if row.get("frp") else None,
                        "source_url": url,
                    })
                except (KeyError, TypeError, ValueError):
                    continue
        except Exception as exc:
            errors.append({"source_url": url, "error": type(exc).__name__})

    result = {
        "source": "NASA FIRMS VIIRS active-fire detections",
        "source_urls": list(FIRMS_URLS),
        "fetched_at": fetched_at,
        "status": (
            "SOURCE_UNAVAILABLE" if errors and not detections
            else ("PARTIAL_SOURCE_FAILURE" if errors else "AVAILABLE")
        ),
        "detections": detections,
        "errors": errors,
        "nominal_resolution_m": 375,
        "quality_fields": ["confidence", "frp_mw", "acquisition_date", "acquisition_time"],
        "limitations": [
            "Feed covers the latest 24 hours only; absence is not evidence of no event on another date.",
            "A VIIRS detection is a thermal anomaly/fire signal, not flood evidence or building damage.",
            "Nominal pixel size is not geolocation accuracy; mixed pixels and false alarms are possible.",
        ],
    }
    with _cache_lock:
        _firms_cache = (time.time() + _FIRMS_TTL_SECONDS, result)
    return result


def firms_for_village(adm4_code: str, *, refresh: bool = False) -> dict[str, Any]:
    village = village_geometry(adm4_code)
    if village is None:
        return {
            "status": "BOUNDARY_UNAVAILABLE",
            "detections": [],
            "count": None,
            "limitations": ["Village geometry was unavailable; FIRMS points were not attributed."],
        }
    feed = _fetch_firms(refresh=refresh)
    detections = []
    for point in feed.get("detections") or []:
        try:
            from shapely.geometry import Point

            if village.covers(Point(point["longitude"], point["latitude"])):
                detections.append(point)
        except Exception:
            continue
    return {
        "status": (
            feed.get("status") if feed.get("status") != "AVAILABLE"
            else ("DETECTIONS_FOUND" if detections else "NO_DETECTIONS_IN_FEED_WINDOW")
        ),
        "count": len(detections),
        "source": feed.get("source"),
        "source_urls": feed.get("source_urls"),
        "fetched_at": feed.get("fetched_at"),
        "feed_window": "latest 24 hours",
        "nominal_resolution_m": feed.get("nominal_resolution_m"),
        "quality_fields": feed.get("quality_fields"),
        "detections": detections[:100],
        "truncated": len(detections) > 100,
        "errors": feed.get("errors"),
        "limitations": feed.get("limitations") or [],
    }
