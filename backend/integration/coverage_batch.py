"""National ADM4 coverage: one evaluation record per village, indexed.

The record is assembled from artifacts that already exist; nothing is inferred
here and nothing is invented:

* population — ``published/fact_population.json`` (WorldPop zonal, 100 m);
* building footprint — ``buildings/buildings_by_adm4.jsonl`` (Microsoft release);
* building segmentation — ``buildings_tiled/index.json`` (only villages actually
  run through the validated building model);
* damage segmentation — ``segmentation/adm4_prediction.jsonl`` (only villages
  with a real xBD pre/post pair);
* DNN prediction and reported need — the published SADD catalog, whose
  per-village rows the allocation service already resolves;
* legacy CNN verdict — ``segmentation/adm4_segmentation_index.json`` (kept as
  model history, never as a segmentation result).

Writes ``integration_store/coverage/adm4_evaluation.jsonl`` plus an index with
status counts, so the API/dashboard can answer "what does this village have"
without reading any multi-hundred-MB artifact.

Run: ``cd backend && python -m integration.coverage_batch``
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
STORE = BACKEND_ROOT / "integration_store"
OUT_DIR = STORE / "coverage"
OUT = OUT_DIR / "adm4_evaluation.jsonl"
INDEX = OUT_DIR / "adm4_evaluation_index.json"

BOUNDARY = BACKEND_ROOT / "data" / "batas_desa" / "IDN_Final_WGS84.parquet"
POPULATION = STORE / "published" / "fact_population.json"
FOOTPRINTS = STORE / "buildings" / "buildings_by_adm4.jsonl"
BUILDING_TILED = STORE / "buildings_tiled" / "index.json"
DAMAGE = STORE / "segmentation" / "adm4_prediction.jsonl"
LEGACY_CNN = STORE / "segmentation" / "adm4_segmentation_index.json"

STATUS_PRESENT = "PRESENT"
STATUS_ABSENT = "ABSENT"


def _population() -> dict[str, dict[str, Any]]:
    try:
        document = json.loads(POPULATION.read_text(encoding="utf-8"))
    except Exception:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for row in document.get("rows") or []:
        code = row.get("admin_code")
        if code:
            out[code] = row
    return out


def _footprints() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not FOOTPRINTS.exists():
        return out
    with FOOTPRINTS.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            out[row["adm4_code"]] = row
    return out


def _tiled() -> dict[str, dict[str, Any]]:
    try:
        document = json.loads(BUILDING_TILED.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return dict(document.get("records") or {})


def _damage() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not DAMAGE.exists():
        return out
    with DAMAGE.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            out[row["adm4_code"]] = row
    return out


def _legacy() -> dict[str, dict[str, Any]]:
    try:
        document = json.loads(LEGACY_CNN.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return dict(document.get("records") or {})


def _boundaries() -> list[dict[str, Any]]:
    import geopandas as gpd

    frame = gpd.read_parquet(BOUNDARY)[
        ["ADM4_PCODE", "ADM4_EN", "ADM3_EN", "ADM2_EN", "ADM1_EN", "geometry"]
    ].to_crs("EPSG:4326")
    points = frame.geometry.representative_point()
    return [
        {
            "adm4_code": str(row.ADM4_PCODE),
            "desa": row.ADM4_EN,
            "kecamatan": row.ADM3_EN,
            "kabupaten": row.ADM2_EN,
            "provinsi": row.ADM1_EN,
            "centroid": [round(point.x, 6), round(point.y, 6)],
            # The map fits the village outline, so the API carries its bounds
            # and the frontend never guesses a zoom from a single point.
            "bounds": [round(float(value), 6) for value in row.geometry.bounds],
        }
        for row, point in zip(frame.itertuples(), points)
    ]


def build() -> dict[str, Any]:
    """Write one record per ADM4 and the status index. Resumable by rewrite."""
    started = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    population = _population()
    footprints = _footprints()
    tiled = _tiled()
    damage = _damage()
    legacy = _legacy()

    counts: dict[str, int] = {
        "adm4_total": 0,
        "with_population": 0,
        "with_footprint": 0,
        "with_building_segmentation": 0,
        "with_damage_segmentation": 0,
        "with_legacy_model_verdict": 0,
    }
    with OUT.open("w", encoding="utf-8") as handle:
        for village in _boundaries():
            code = village["adm4_code"]
            counts["adm4_total"] += 1
            pop = population.get(code) or {}
            pop_value = pop.get("value")
            counts["with_population"] += 1 if pop_value is not None else 0
            foot = footprints.get(code)
            counts["with_footprint"] += 1 if foot else 0
            building = tiled.get(code)
            counts["with_building_segmentation"] += 1 if building else 0
            dmg = damage.get(code)
            counts["with_damage_segmentation"] += 1 if dmg else 0
            legacy_row = legacy.get(code)
            counts["with_legacy_model_verdict"] += 1 if legacy_row else 0

            record = {
                "adm4_code": code,
                "desa": village["desa"],
                "kecamatan": village["kecamatan"],
                "kabupaten": village["kabupaten"],
                "provinsi": village["provinsi"],
                "centroid": village["centroid"],
                "bounds": village["bounds"],
                "population": {
                    "value": pop_value,
                    "status": pop.get("population_status") or STATUS_ABSENT,
                    "year": pop.get("year"),
                    "release": pop.get("release"),
                    "source": pop.get("source"),
                    "unit": pop.get("unit"),
                },
                "footprint": {
                    "status": STATUS_PRESENT if foot else STATUS_ABSENT,
                    "building_count": (foot or {}).get("building_count"),
                    "footprint_area_m2": (foot or {}).get("footprint_area_m2"),
                    "source": (foot or {}).get("source"),
                },
                "building_segmentation": {
                    "status": (building or {}).get("status") or STATUS_ABSENT,
                    "model": (building or {}).get("model_name"),
                    "imagery": (building or {}).get("image_source"),
                    "zoom": (building or {}).get("imagery_zoom"),
                    "resolution_m": (building or {}).get("imagery_resolution_m"),
                    "building_pixels": (building or {}).get("building_pixels"),
                    "building_area_m2": (building or {}).get("building_area_m2"),
                    "mask_path": (building or {}).get("mask_path"),
                    "overlay_path": (building or {}).get("overlay_path"),
                    "geojson_path": (building or {}).get("geojson_path"),
                    "ground_truth": "FOOTPRINT_CROSSCHECK_ONLY",
                },
                "damage_segmentation": {
                    "status": (dmg or {}).get("status") or "NO_VERIFIED_PAIR",
                    "model": (dmg or {}).get("model_name"),
                    "predicted_pixels": (dmg or {}).get("predicted_pixels"),
                    "predicted_area_m2": (dmg or {}).get("predicted_area_m2"),
                    "ground_truth": "UNAVAILABLE",
                },
                "legacy_model": {
                    "status": (legacy_row or {}).get("segmentation_status") or STATUS_ABSENT,
                    "model": (legacy_row or {}).get("model_name"),
                    "verdict": (legacy_row or {}).get("model_verdict"),
                    "note": "model history only; not a segmentation result",
                },
            }
            handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")

    index = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "counts": counts,
        "artifacts": {
            "population": str(POPULATION.relative_to(REPO_ROOT)).replace("\\", "/"),
            "footprints": str(FOOTPRINTS.relative_to(REPO_ROOT)).replace("\\", "/"),
            "building_tiled": str(BUILDING_TILED.relative_to(REPO_ROOT)).replace("\\", "/"),
            "damage": str(DAMAGE.relative_to(REPO_ROOT)).replace("\\", "/"),
            "legacy_cnn": str(LEGACY_CNN.relative_to(REPO_ROOT)).replace("\\", "/"),
        },
        "elapsed_sec": round(time.time() - started, 1),
    }
    INDEX.write_text(json.dumps(index, indent=1, ensure_ascii=False), encoding="utf-8")
    return index


if __name__ == "__main__":
    print(json.dumps(build(), indent=1, ensure_ascii=False))
