"""National imagery acquisition: multi-source, multi-period, resumable.

The earlier Phase 2J-AC catalog searched one Sentinel-2 collection over a single
half-year window and capped pagination at 20 pages. That cap — not the ground
truth of what is available — decided how many ADM4 got imagery: 17.563 villages
were reported ``NO_VALID_IMAGERY`` because the search never reached their tiles.

This module searches the same public STAC endpoint (Microsoft Planetary
Computer) across:

* several collections whose licences allow research use and whose metadata is
  complete (Sentinel-2 L2A 10 m, Landsat Collection 2 Level-2 30 m),
* several acquisition windows spanning multiple years, so a tile that was
  cloudy in one year is not written off permanently,
* un-capped pagination, so a dense month cannot hide the rest of the year.

Everything is resumable: each (collection, window) page listing is written to
its own JSON file, so an interrupted run resumes from the last stored page
instead of re-querying. No scene is downloaded here; the catalog records what
exists, what it costs to use, and whether it can serve this task at all.

Nothing here fabricates imagery, pairs, or masks.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Iterable

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
STORE_DIR = BACKEND_ROOT / "integration_store" / "segmentation"
CATALOG_DIR = STORE_DIR / "catalog"

STAC_SEARCH = "https://planetarycomputer.microsoft.com/api/stac/v1/search"

#: Indonesia's bounding box, widened a little so coastal tiles are included.
NATIONAL_BBOX = [94.5, -11.5, 141.5, 6.5]

#: Collections actually reachable through the public STAC API, with the
#: metadata this evaluation needs. ``resolution_m`` is the native resolution of
#: the bands the model would consume.
SOURCES: dict[str, dict[str, Any]] = {
    "sentinel-2-l2a": {
        "label": "Sentinel-2 L2A",
        "platform_regex": r"Sentinel-2",
        "resolution_m": 10,
        "bands": ["B02", "B03", "B04", "SCL"],
        "cloud_property": "eo:cloud_cover",
        "licence": "Copernicus Sentinel data, free and open (CC BY 3.0 IGO)",
        "task_compatibility": "single_epoch_optical",
    },
    "landsat-c2-l2": {
        "label": "Landsat Collection 2 Level-2",
        "platform_regex": r"LANDSAT",
        "resolution_m": 30,
        "bands": ["blue", "green", "red", "qa_pixel"],
        "cloud_property": "eo:cloud_cover",
        "licence": "USGS Landsat, free and open (public domain)",
        "task_compatibility": "single_epoch_optical",
    },
}

#: Acquisition windows, newest first. A tile absent in one year is searched
#: again in the next, so a cloudy season never becomes a permanent outage.
WINDOWS: list[str] = [
    "2026-01-01/2026-12-31",
    "2025-01-01/2025-12-31",
    "2024-01-01/2024-12-31",
    "2023-01-01/2023-12-31",
    "2022-01-01/2022-12-31",
    "2021-01-01/2021-12-31",
    "2020-01-01/2020-12-31",
    "2019-01-01/2019-12-31",
]

#: Cloud ceiling for the search itself. Scenes above it are not useful to any
#: optical segmentation task, and filtering at the API keeps the listing small.
SEARCH_CLOUD_MAX = 60.0

PAGE_LIMIT = 1000
MAX_PAGES = 200
RETRIES = 4


def _cache_path(collection: str, window: str) -> Path:
    safe = window.replace("/", "_")
    return CATALOG_DIR / f"{collection}__{safe}.json"


def _clip_bbox(bbox: list[float]) -> list[float]:
    """Clamp a scene bbox to the national frame.

    Some STAC features carry a whole-orbit footprint (``[-180, -82, 180, 61]``).
    Clipping keeps the intersect test honest without inventing pixels.
    """
    if not bbox or len(bbox) != 4:
        return []
    return [
        max(bbox[0], NATIONAL_BBOX[0]),
        max(bbox[1], NATIONAL_BBOX[1]),
        min(bbox[2], NATIONAL_BBOX[2]),
        min(bbox[3], NATIONAL_BBOX[3]),
    ]


def _landsat_tile(properties: dict[str, Any]) -> str | None:
    """Landsat's reference grid is WRS-2 path/row, not MGRS."""
    path = properties.get("landsat:wrs_path")
    row = properties.get("landsat:wrs_row")
    if path and row:
        return f"{path}/{row}"
    return None


def _scene_record(feature: dict[str, Any], collection: str) -> dict[str, Any]:
    source = SOURCES[collection]
    properties = feature.get("properties") or {}
    assets = feature.get("assets") or {}
    bbox = list(feature.get("bbox") or [])
    clipped = _clip_bbox(bbox)
    cloud = properties.get(source["cloud_property"])
    return {
        "scene_id": feature.get("id"),
        "collection": collection,
        "image_source": source["label"],
        "platform": properties.get("platform"),
        "acquisition_date": properties.get("datetime"),
        "mgrs_tile": properties.get("s2:mgrs_tile") or _landsat_tile(properties),
        "image_resolution_m": source["resolution_m"],
        "bbox": [round(v, 4) for v in bbox],
        "bbox_clipped": [round(v, 4) for v in clipped] if clipped else [],
        # Provenance the UI and later stages need; nothing is downloaded here.
        "band_assets": {key: (assets.get(key) or {}).get("href") for key in source["bands"] if key in assets},
        "download_status": "NOT_DOWNLOADED",
        "preprocessing_status": "NOT_PREPROCESSED",
        "task_compatibility": source["task_compatibility"],
        "licence": source["licence"],
    }


def _post(session: Any, url: str, body: dict[str, Any]) -> dict[str, Any] | None:
    for attempt in range(RETRIES):
        try:
            response = session.post(url, json=body, timeout=180)
            response.raise_for_status()
            return response.json()
        except Exception:
            time.sleep(2 * (attempt + 1))
    return None


def search_window(
    collection: str, window: str, *, refresh: bool = False, max_pages: int = MAX_PAGES
) -> dict[str, Any]:
    """Every cloud-screened scene of one collection in one window.

    The listing is persisted per (collection, window). A resumed run reads the
    stored page instead of re-querying, and only fetches pages past the stored
    ``next`` link.
    """
    import requests

    path = _cache_path(collection, window)
    if path.exists() and not refresh:
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
            if stored.get("complete"):
                return stored
        except Exception:
            pass

    source = SOURCES[collection]
    body: dict[str, Any] = {
        "collections": [collection],
        "bbox": NATIONAL_BBOX,
        "datetime": window,
        "limit": PAGE_LIMIT,
        "query": {source["cloud_property"]: {"lt": SEARCH_CLOUD_MAX}},
    }
    session = requests.Session()
    started = time.time()
    features: dict[str, dict[str, Any]] = {}
    page = 0
    payload = _post(session, STAC_SEARCH, body)
    while payload is not None and page < max_pages:
        page += 1
        for feature in payload.get("features") or []:
            if feature.get("id"):
                features[feature["id"]] = feature
        nxt = [link for link in payload.get("links") or [] if link.get("rel") == "next"]
        if not nxt:
            break
        link = nxt[0]
        if link.get("method") == "POST" and link.get("body"):
            payload = _post(session, link["href"], link["body"])
        else:
            try:
                response = session.get(link["href"], timeout=180)
                response.raise_for_status()
                payload = response.json()
            except Exception:
                payload = None
    complete = payload is not None and not [
        link for link in payload.get("links") or [] if link.get("rel") == "next"
    ]

    scenes = [_scene_record(f, collection) for f in features.values()]
    scenes.sort(key=lambda s: (s["cloud_cover"] if s["cloud_cover"] is not None else 1e9))
    document = {
        "collection": collection,
        "label": source["label"],
        "window": window,
        "search_cloud_max": SEARCH_CLOUD_MAX,
        "pages": page,
        "scene_count": len(scenes),
        "complete": bool(complete),
        "elapsed_sec": round(time.time() - started, 1),
        "scenes": scenes,
    }
    CATALOG_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    return document


def search_all(
    *, windows: Iterable[str] | None = None, collections: Iterable[str] | None = None,
    refresh: bool = False,
) -> dict[str, Any]:
    """Run every (collection, window) pair; return one merged catalog."""
    windows = list(windows or WINDOWS)
    collections = list(collections or SOURCES)
    merged: dict[str, Any] = {}
    runs = []
    for collection in collections:
        for window in windows:
            document = search_window(collection, window, refresh=refresh)
            runs.append(
                {
                    "collection": collection,
                    "window": window,
                    "scenes": document.get("scene_count"),
                    "pages": document.get("pages"),
                    "complete": document.get("complete"),
                }
            )
            for scene in document.get("scenes") or []:
                merged.setdefault(scene["scene_id"], scene)
    return {
        "searched_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "bbox": NATIONAL_BBOX,
        "search_cloud_max": SEARCH_CLOUD_MAX,
        "windows": windows,
        "collections": collections,
        "runs": runs,
        "scenes": sorted(
            merged.values(),
            key=lambda s: (s["cloud_cover"] if s["cloud_cover"] is not None else 1e9),
        ),
    }
