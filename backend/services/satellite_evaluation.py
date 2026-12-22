"""Village-scoped, metadata-only satellite evidence evaluation."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from integration import satellite_evidence as satellite

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
BUILDING_INDEX = BACKEND_ROOT / "integration_store" / "buildings" / "buildings_by_adm4.jsonl"
BUILDING_XBD_INDEX = BACKEND_ROOT / "integration_store" / "segmentation" / "adm4_building_prediction.jsonl"
BUILDING_S2_INDEX = BACKEND_ROOT / "integration_store" / "segmentation" / "adm4_building_s2.jsonl"
BUILDING_TILED_INDEX = BACKEND_ROOT / "integration_store" / "buildings_tiled" / "index.json"

_CODE = re.compile(r"^ID\d{10}$")
_JSONL_CACHE: dict[str, tuple[int, dict[str, dict[str, Any]]]] = {}
_JSON_CACHE: dict[str, tuple[int, dict[str, Any]]] = {}


def _jsonl_row(path: Path, code: str) -> dict[str, Any] | None:
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        stamp = -1
    cached = _JSONL_CACHE.get(str(path))
    if cached is None or cached[0] != stamp:
        rows: dict[str, dict[str, Any]] = {}
        if stamp != -1:
            try:
                with path.open(encoding="utf-8") as handle:
                    for line in handle:
                        try:
                            row = json.loads(line)
                        except (TypeError, ValueError):
                            continue
                        key = str(row.get("adm4_code") or "").upper()
                        if key:
                            rows[key] = row
            except OSError:
                rows = {}
        _JSONL_CACHE[str(path)] = (stamp, rows)
        cached = _JSONL_CACHE[str(path)]
    return cached[1].get(code)


def _json_document(path: Path) -> dict[str, Any]:
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        stamp = -1
    key = str(path)
    cached = _JSON_CACHE.get(key)
    if cached is None or cached[0] != stamp:
        try:
            document = json.loads(path.read_text(encoding="utf-8")) if stamp != -1 else {}
        except (OSError, TypeError, ValueError):
            document = {}
        cached = (stamp, document)
        _JSON_CACHE[key] = cached
    return cached[1]


def _building_footprints(code: str) -> dict[str, Any]:
    inventory = _jsonl_row(BUILDING_INDEX, code)
    xbd_model = _jsonl_row(BUILDING_XBD_INDEX, code)
    s2_model = _jsonl_row(BUILDING_S2_INDEX, code)
    document = _json_document(BUILDING_TILED_INDEX)
    tiled = (document.get("records") or {}).get(code) or {}

    sources = []
    if inventory:
        sources.append({
            "kind": "building_footprint_inventory",
            "source": inventory.get("source") or "Microsoft Global Building Footprints",
            "licence": inventory.get("licence"),
            "vintage": inventory.get("vintage"),
            "building_count": inventory.get("building_count"),
            "footprint_area_m2": inventory.get("footprint_area_m2"),
            "semantics": "Building presence only; not a damage label.",
        })
    for row, name, semantics in (
        (xbd_model, "xBD building segmentation", "Modelled building presence; not damage."),
        (s2_model, "Sentinel-2 building segmentation", "Modelled building presence; not damage."),
        (tiled, "Esri World Imagery building segmentation", "Modelled building presence; not damage."),
    ):
        if not row:
            continue
        sources.append({
            "kind": "building_presence_model",
            "source": row.get("image_source") or name,
            "model_name": row.get("model_name"),
            "model_validated": row.get("model_validated"),
            "scene_id": row.get("scene_id"),
            "acquisition_date": row.get("acquisition_date"),
            "resolution_m": row.get("imagery_resolution_m") or row.get("image_resolution_m"),
            "building_count_or_polygon_count": row.get("polygon_count"),
            "building_pixels": row.get("building_pixels"),
            "building_area_m2": row.get("building_area_m2"),
            "scenes": [
                {
                    "scene_id": scene.get("scene_id"),
                    "acquisition_date": scene.get("acquisition_date"),
                    "resolution_m": scene.get("imagery_resolution_m") or scene.get("image_resolution_m"),
                    "building_area_m2": scene.get("building_area_m2"),
                }
                for scene in (row.get("scenes") or [])[:10]
            ],
            "quality": row.get("model_test_metrics"),
            "semantics": semantics,
        })
    return {
        "status": "EVIDENCE_AVAILABLE" if sources else "NO_STORED_FOOTPRINT_RECORD",
        "sources": sources,
        "limitations": [
            "Footprint release vintage may differ from the event date.",
            "Modelled building-presence areas are not individual building damage observations.",
            "A missing record means unavailable evidence, not absence of buildings.",
        ],
    }


def _building_damage(code: str) -> dict[str, Any]:
    from integration import damage_eval

    block = damage_eval.village_block(code)
    record = (damage_eval._records() or {}).get(code) or {}
    scene_metadata = [
        {
            "scene_id": scene.get("scene_id"),
            "acquisition_date": scene.get("acquisition_date") or scene.get("event_date"),
            "resolution_m": scene.get("resolution_m") or scene.get("image_resolution_m"),
            "grid_pixel_area_m2": record.get("grid_pixel_area_m2"),
            "pre_post_pair_available": bool(scene.get("pre_path") and scene.get("post_path")),
        }
        for scene in (record.get("scenes") or [])
    ]
    return {
        "status": block.get("status"),
        "source": "xBD pre/post-disaster imagery and damage labels",
        "model_name": block.get("model_name") or (block.get("experiment") or {}).get("model_name"),
        "model_artifact": block.get("model_artifact") or (block.get("experiment") or {}).get("model_artifact"),
        "model_validated": (block.get("experiment") or {}).get("validated"),
        "threshold": block.get("threshold"),
        "grid_pixel_area_m2": block.get("grid_pixel_area_m2"),
        "predicted_pixels": block.get("predicted_pixels"),
        "predicted_area_m2": block.get("predicted_area_m2"),
        "scenes": scene_metadata or block.get("scenes") or [],
        "ground_truth": block.get("ground_truth") or "UNAVAILABLE",
        "model_test_metrics": (block.get("experiment") or {}).get("metrics"),
        "limitations": [
            "This is a precomputed xBD model output, not a new inference.",
            "Village-level field ground truth/accuracy is unavailable; model test metrics are not village accuracy.",
            "Building footprints and thermal/SAR signals are not treated as building damage.",
        ],
    }


def evaluate_satellite_evidence(
    adm4_code: Any,
    *,
    refresh: bool = False,
    query_live: bool = True,
) -> dict[str, Any]:
    """Assemble village-specific evidence without downloading or processing imagery."""
    code = str(adm4_code or "").strip().upper()
    if not _CODE.fullmatch(code):
        return {
            "admin_code": code,
            "status": "UNUSABLE_CODE",
            "observations": {},
        }

    optical = satellite.optical_scene_metadata(code)
    if query_live:
        sar = satellite.sentinel1_metadata(code, refresh=refresh)
        thermal = satellite.firms_for_village(code, refresh=refresh)
    else:
        sar = {
            "status": "NOT_QUERIED",
            "source": satellite.STAC_SOURCE,
            "collection": satellite.STAC_COLLECTION,
            "scenes": [],
            "limitations": [
                "Live STAC metadata was not queried during the village evaluation request."
            ],
        }
        thermal = {
            "status": "NOT_QUERIED",
            "source": "NASA FIRMS VIIRS active-fire detections",
            "count": None,
            "detections": [],
            "limitations": [
                "Live FIRMS metadata was not queried during the village evaluation request."
            ],
        }
    footprints = _building_footprints(code)
    damage = _building_damage(code)

    return {
        "admin_code": code,
        "status": "EVALUATED",
        "evaluated_at": satellite._utc_now(),
        "method": (
            "local metadata lookup and exact village-boundary spatial attribution; no image assets read"
            if query_live
            else "local artifact metadata only; live providers and image assets were not queried"
        ),
        "provenance": {
            "village_boundary": "backend/data/batas_desa/IDN_Final_WGS84.parquet",
            "imagery_catalog": "backend/integration_store/segmentation/imagery_index.jsonl",
            "live_observations": (
                "NASA FIRMS VIIRS 24-hour CSV and Planetary Computer STAC metadata"
                if query_live
                else "not queried automatically"
            ),
        },
        "observations": {
            "surface_change": {
                "status": "NOT_ASSESSED",
                "candidate_observations": optical,
                "reason": "Surface change requires image comparison; only scene metadata was inspected.",
            },
            "flood_indication": {
                "status": "NOT_ASSESSED",
                "candidate_observations": sar,
                "reason": "No SAR backscatter or water classification was computed.",
            },
            "thermal_anomaly": thermal,
            "building_footprints": footprints,
            "building_damage": damage,
        },
        "interpretation_guardrails": [
            "FIRMS detections indicate thermal anomalies only; they are not building damage.",
            "Sentinel-1 availability is not a flood indication without SAR analysis.",
            "Optical scene availability is not a surface-change result.",
            "Building footprints/building-presence estimates are separate from damage predictions.",
        ],
    }
