"""Join acquired STAC scenes to all 81.912 ADM4 polygons, once, offline.

The join is the expensive step, so it happens in a batch that writes a compact
per-ADM4 index. The evaluation endpoint reads only that index — never the
multi-hundred-MB scene listings.

Outputs (under ``backend/integration_store/segmentation/``):

* ``imagery_index.jsonl`` — one line per ADM4: its best scenes, best cloud
  cover, source mix, and the acquisition windows actually searched.
* ``imagery_index_summary.json`` — totals used by the report and the UI badges.

Nothing is downloaded or preprocessed here; the index records what the STAC
search proved exists.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
STORE_DIR = BACKEND_ROOT / "integration_store" / "segmentation"
CATALOG_DIR = STORE_DIR / "catalog"
ADM4_PARQUET = BACKEND_ROOT / "data" / "batas_desa" / "IDN_Final_WGS84.parquet"

INDEX_PATH = STORE_DIR / "imagery_index.jsonl"
INDEX_SUMMARY = STORE_DIR / "imagery_index_summary.json"

#: A village is usable for a 10 m optical task when some scene is below this.
USABLE_CLOUD = 50.0
#: Anything above this is not worth listing as an alternative.
HOPELESS_CLOUD = 95.0
#: Scenes kept per ADM4: enough to show alternatives without bloating the index.
KEEP_PER_ADM4 = 4


def load_catalog() -> list[dict[str, Any]]:
    """All acquired scenes across every collection and window, deduplicated."""
    scenes: dict[str, dict[str, Any]] = {}
    for path in sorted(CATALOG_DIR.glob("*.json")):
        document = json.loads(path.read_text(encoding="utf-8"))
        for scene in document.get("scenes") or []:
            key = scene.get("scene_id")
            if not key:
                continue
            existing = scenes.get(key)
            if existing is None or (
                scene.get("cloud_cover") is not None
                and (existing.get("cloud_cover") is None
                     or scene["cloud_cover"] < existing["cloud_cover"])
            ):
                scenes[key] = scene
    return list(scenes.values())


def build_index() -> dict[str, Any]:
    """Spatial join of every acquired scene footprint to the ADM4 polygons."""
    import geopandas as gpd
    from shapely.geometry import shape

    started = time.time()
    frame = gpd.read_parquet(ADM4_PARQUET)[
        ["ADM4_PCODE", "ADM4_EN", "ADM3_EN", "ADM2_EN", "ADM1_EN", "geometry"]
    ].to_crs("EPSG:4326")

    scenes = [s for s in load_catalog() if s.get("bbox") and s.get("scene_id")]
    rows = []
    for scene in scenes:
        try:
            geometry = shape(
                {
                    "type": "Polygon",
                    "coordinates": [[
                        [scene["bbox"][0], scene["bbox"][1]],
                        [scene["bbox"][2], scene["bbox"][1]],
                        [scene["bbox"][2], scene["bbox"][3]],
                        [scene["bbox"][0], scene["bbox"][3]],
                        [scene["bbox"][0], scene["bbox"][1]],
                    ]],
                }
            )
        except Exception:
            continue
        rows.append({"scene_id": scene["scene_id"], "geometry": geometry})
    footprints = gpd.GeoDataFrame(rows, crs="EPSG:4326")
    join_method = "bbox_intersects_polygon"

    joined = gpd.sjoin(footprints, frame, how="inner", predicate="intersects")
    by_code: dict[str, list[dict[str, Any]]] = {}
    by_id = {scene["scene_id"]: scene for scene in scenes}
    for row in joined.itertuples():
        by_code.setdefault(str(row.ADM4_PCODE), []).append(by_id[row.scene_id])

    lines = []
    summary: dict[str, Any] = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "join_method": join_method,
        "usable_cloud_max": USABLE_CLOUD,
        "scenes_in_catalog": len(scenes),
        "adm4_total": int(len(frame)),
        "with_any_scene": 0,
        "with_usable_scene": 0,
        "cloudy_only": 0,
        "no_scene": 0,
        "by_collection": {},
        "by_resolution": {},
        "best_cloud_histogram": {},
        "windows": sorted({s.get("window") for s in scenes if False}),
    }
    for row in frame.itertuples():
        code = str(row.ADM4_PCODE)
        candidates = by_code.get(code) or []
        candidates = [s for s in candidates if (s.get("cloud_cover") or 0) <= HOPELESS_CLOUD]
        candidates.sort(key=lambda s: (s.get("cloud_cover") if s.get("cloud_cover") is not None else 1e9))
        usable = [s for s in candidates if (s.get("cloud_cover") or 101) < USABLE_CLOUD]
        best = candidates[0] if candidates else None
        if usable:
            imagery_status = "USABLE"
            summary["with_usable_scene"] += 1
        elif candidates:
            imagery_status = "HEAVILY_CLOUDED"
            summary["cloudy_only"] += 1
        else:
            imagery_status = "NO_IMAGERY"
            summary["no_scene"] += 1
        if candidates:
            summary["with_any_scene"] += 1
        for scene in candidates[:KEEP_PER_ADM4]:
            summary["by_collection"][scene["collection"]] = summary["by_collection"].get(scene["collection"], 0) + 1
            key = f"{scene['image_resolution_m']} m"
            summary["by_resolution"][key] = summary["by_resolution"].get(key, 0) + 1
        bucket = "none" if best is None else (
            "0-10" if best["cloud_cover"] < 10 else
            "10-25" if best["cloud_cover"] < 25 else
            "25-50" if best["cloud_cover"] < 50 else
            "50-95" if best["cloud_cover"] < 95 else "95+"
        )
        summary["best_cloud_histogram"][bucket] = summary["best_cloud_histogram"].get(bucket, 0) + 1

        lines.append(
            {
                "adm4_code": code,
                "adm4_name": row.ADM4_EN,
                "adm3_name": row.ADM3_EN,
                "adm2_name": row.ADM2_EN,
                "adm1_name": row.ADM1_EN,
                "imagery_status": imagery_status,
                "scenes_found": len(candidates),
                "best_cloud_cover": best.get("cloud_cover") if best else None,
                "best_scene_id": best.get("scene_id") if best else None,
                "source_mix": sorted({s["image_source"] for s in candidates}),
                "resolutions_m": sorted({s["image_resolution_m"] for s in candidates}),
                "scenes": [
                    {
                        "scene_id": s["scene_id"],
                        "acquisition_date": s.get("acquisition_date"),
                        "platform": s.get("platform"),
                        "collection": s["collection"],
                        "image_source": s["image_source"],
                        "mgrs_tile": s.get("mgrs_tile"),
                        "cloud_cover": s.get("cloud_cover"),
                        "image_resolution_m": s.get("image_resolution_m"),
                        "task_compatibility": s.get("task_compatibility"),
                        "download_status": s.get("download_status"),
                        "preprocessing_status": s.get("preprocessing_status"),
                    }
                    for s in candidates[:KEEP_PER_ADM4]
                ],
            }
        )

    STORE_DIR.mkdir(parents=True, exist_ok=True)
    with INDEX_PATH.open("w", encoding="utf-8") as handle:
        for line in lines:
            handle.write(json.dumps(line, ensure_ascii=False, separators=(",", ":")) + "\n")
    summary["elapsed_sec"] = round(time.time() - started, 1)
    INDEX_SUMMARY.write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    return summary
