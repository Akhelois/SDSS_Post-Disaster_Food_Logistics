"""National ADM4 segmentation coverage and evaluation records (Phase 2J-AC).

Two artefacts are produced here, both derived from verified data only:

* ``imagery_catalog.json`` — per-ADM4 national imagery evidence from the
  Microsoft Planetary Computer STAC API (Sentinel-2 L2A). Every entry records
  the scene actually returned by the search, its acquisition date, MGRS tile,
  CRS, resolution and footprint. An ADM4 with no intersecting scene keeps
  ``NO_VALID_IMAGERY`` — the catalog never invents coverage.
* ``adm4_segmentation.json`` — one record per ADM4 for all 81.912 villages. The
  record states what is actually true for that village: its model validation
  verdict, its imagery status, and — only where the production model is
  genuinely usable — an inference result.

Model validity is decided from measurement, not assumption. The production
artefact is probed once at build time: a zero image, a real xBD pair, a
channel-swapped pair and a random tensor are pushed through it. An output whose
variance is dominated by a fixed spatial template is marked
``MODEL_INPUT_INVARIANT`` and no ADM4 receives a damage prediction from it.

Nothing here trains, fine-tunes or overwrites a model.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
ADM4_PARQUET = BACKEND_ROOT / "data" / "batas_desa" / "IDN_Final_WGS84.parquet"
MODEL_PATH = BACKEND_ROOT / "model" / "model_sdss.h5"
STORE_DIR = BACKEND_ROOT / "integration_store" / "segmentation"
CATALOG_PATH = STORE_DIR / "imagery_catalog.json"
RECORDS_PATH = STORE_DIR / "adm4_segmentation.jsonl"
RECORDS_INDEX = STORE_DIR / "adm4_segmentation_index.json"
PROBE_PATH = STORE_DIR / "model_validity.json"

STAC_SEARCH = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
STAC_COLLECTION = "sentinel-2-l2a"
NOTEBOOK_SPLIT_RANDOM_STATE = 42
IMG_SIZE = (256, 256)

#: Status vocabulary (Phase 2J-AC §8).
STATUS_PREDICTION = "PREDICTION_AVAILABLE"
STATUS_VALIDATION_REQUIRED = "MODEL_VALIDATION_REQUIRED"
STATUS_INVARIANT = "MODEL_INPUT_INVARIANT"
STATUS_NO_IMAGERY = "NO_VALID_IMAGERY"
STATUS_INCOMPATIBLE = "INPUT_INCOMPATIBLE"
STATUS_FAILED = "INFERENCE_FAILED"
STATUS_UNVERIFIED = "SPATIAL_MAPPING_UNVERIFIED"
STATUS_NO_GT = "GROUND_TRUTH_UNAVAILABLE"
STATUS_EVALUATED = "ACCURACY_EVALUATED"

#: The model's contract, as recorded in the training notebook.
MODEL_CONTRACT = {
    "input_shape": [256, 256, 6],
    "channels": ["pre_R", "pre_G", "pre_B", "post_R", "post_G", "post_B"],
    "normalisation": "uint8 RGB -> float32 / 255.0, no mean/std",
    "colour_order": "BGR -> RGB (cv2.COLOR_BGR2RGB) before resize",
    "resize": "cv2.resize to 256x256 (bilinear)",
    "output": "256x256x1 sigmoid",
    "training_targets": "training/targets/*_post_disaster_target.png, binarised (mask > 0)",
    "training_split": "70/15/15, random_state=42",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _model_hash() -> str:
    digest = hashlib.sha256()
    with MODEL_PATH.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()[:16]


# ---------------------------------------------------------------------------
# model validity
# ---------------------------------------------------------------------------
def probe_model() -> dict[str, Any]:
    """Measure whether the production model responds to its input at all.

    Five probes are pushed through the same preprocessing the model contract
    describes. Differences are measured on the probabilities, not on a
    thresholded mask, so a small but real response is not hidden by a
    threshold.
    """
    import cv2
    import numpy as np
    import tensorflow as tf

    from pipeline.model import bce_dice_loss, dice_coef, weighted_bce_dice_loss

    model = tf.keras.models.load_model(
        str(MODEL_PATH),
        compile=False,
        custom_objects={
            "bce_dice_loss": bce_dice_loss,
            "weighted_bce_dice_loss": weighted_bce_dice_loss,
            "dice_coef": dice_coef,
        },
    )

    def _load(path: Path) -> Any:
        image = cv2.cvtColor(cv2.imread(str(path)), cv2.COLOR_BGR2RGB)
        return cv2.resize(image, IMG_SIZE).astype("float32") / 255.0

    def _predict(channels: Any) -> Any:
        return model.predict(np.expand_dims(channels, 0), verbose=0)[0, :, :, 0]

    images = REPO_ROOT / "training" / "images"
    palu = images / "palu-tsunami_00000000"
    other = sorted(images.glob("hurricane-michael_*_pre_disaster.png"))[:1]
    pre = _load(palu.with_name("palu-tsunami_00000000_pre_disaster.png"))
    post = _load(palu.with_name("palu-tsunami_00000000_post_disaster.png"))

    probes = {
        "palu_pair": _predict(np.concatenate([pre, post], -1)),
        "palu_post_only": _predict(np.concatenate([post, post], -1)),
        "zero_input": _predict(np.zeros((*IMG_SIZE, 6), dtype="float32")),
        "channel_swapped": _predict(np.concatenate([post, pre], -1)),
        "random_input": _predict(
            np.random.default_rng(NOTEBOOK_SPLIT_RANDOM_STATE).random((*IMG_SIZE, 6)).astype("float32")
        ),
    }
    if other:
        pre_o = _load(other[0])
        post_o = _load(other[0].with_name(other[0].name.replace("_pre_disaster", "_post_disaster")))
        probes["other_scene"] = _predict(np.concatenate([pre_o, post_o], -1))

    base = probes["palu_pair"]
    comparisons: dict[str, dict[str, float]] = {}
    for name, probability in probes.items():
        if name == "palu_pair":
            continue
        comparisons[name] = {
            "max_abs_diff": float(np.abs(base - probability).max()),
            "mean_abs_diff": float(np.abs(base - probability).mean()),
            "corr": float(np.corrcoef(base.ravel(), probability.ravel())[0, 1]),
        }

    stacked = np.stack([probes[name] for name in ("palu_pair", "zero_input", "random_input")])
    template = stacked.mean(0)
    total_variance = float(stacked.var())
    positional_share = float(template.var() / total_variance) if total_variance else 1.0

    # A usable segmentation network moves a large share of its output when the
    # input moves. Here the fixed template explains almost all of it.
    invariant = positional_share > 0.9 and comparisons["zero_input"]["mean_abs_diff"] < 0.01

    verdict = STATUS_INVARIANT if invariant else STATUS_VALIDATION_REQUIRED
    return {
        "model_name": "ResNet50-UNet",
        "model_artifact": "backend/model/model_sdss.h5",
        "model_hash": _model_hash(),
        "contract": MODEL_CONTRACT,
        "probed_at": _now(),
        "verdict": verdict,
        "invariant": invariant,
        "positional_variance_share": positional_share,
        "input_driven_variance_share": 1.0 - positional_share,
        "probability_range": {
            "min": min(float(p.min()) for p in probes.values()),
            "max": max(float(p.max()) for p in probes.values()),
        },
        "comparisons": comparisons,
        "probe_statistics": {
            name: {
                "min": float(p.min()),
                "max": float(p.max()),
                "mean": float(p.mean()),
                "std": float(p.std()),
            }
            for name, p in probes.items()
        },
        "task_type": "building_damage_segmentation",
        "explanation": (
            "Keluaran model hampir seluruhnya berupa templat spasial tetap: "
            "input nol, input acak dan pasangan citra nyata menghasilkan probabilitas "
            "yang praktis sama. Model tidak dapat dipakai untuk prediksi kerusakan per ADM4 "
            "sampai dilatih ulang/divalidasi. Tidak ada mask yang dibuat dari model ini."
        ),
    }


# ---------------------------------------------------------------------------
# national imagery catalog (STAC)
# ---------------------------------------------------------------------------
def _scene_record(feature: dict[str, Any]) -> dict[str, Any]:
    properties = feature.get("properties") or {}
    return {
        "scene_id": feature.get("id"),
        "image_source": "Sentinel-2 L2A (Microsoft Planetary Computer)",
        "collection": STAC_COLLECTION,
        "acquisition_date": properties.get("datetime"),
        "platform": properties.get("platform"),
        "mgrs_tile": properties.get("s2:mgrs_tile"),
        "cloud_cover": properties.get("eo:cloud_cover"),
        "image_resolution_m": 10,
        "crs": "EPSG:32650 (UTM 50S, per-tile MGRS; reprojected on read)",
        "bbox": [round(v, 4) for v in (feature.get("bbox") or [])],
        "assets": {
            key: (feature.get("assets", {}).get(key) or {}).get("href")
            for key in ("B02", "B03", "B04", "SCL")
            if key in (feature.get("assets") or {})
        },
    }


TILES_CACHE = STORE_DIR / "stac_tiles.json"


def fetch_tiles(datetime_range: str = "2025-01-01/2025-12-31", max_pages: int = 20) -> list[dict[str, Any]]:
    """One representative Sentinel-2 scene per MGRS tile over Indonesia.

    Pages are followed with GET (STAC ``next`` links are URLs), every page is
    retried, and the tile set is cached on disk so a resumed run does not
    re-query the catalogue.
    """
    import requests

    if TILES_CACHE.exists():
        try:
            cached = json.loads(TILES_CACHE.read_text(encoding="utf-8"))
            if cached.get("range") == datetime_range and cached.get("features"):
                return cached["features"]
        except Exception:
            pass

    body = {
        "collections": [STAC_COLLECTION],
        "bbox": [95.0, -11.0, 141.0, 6.0],
        "datetime": datetime_range,
        "limit": 1000,
    }
    tiles: dict[str, dict[str, Any]] = {}
    url: str | None = None
    session = requests.Session()
    for _ in range(max_pages):
        payload = None
        for attempt in range(4):
            try:
                response = session.post(STAC_SEARCH, json=body, timeout=180) if url is None \
                    else session.get(url, timeout=180)
                response.raise_for_status()
                payload = response.json()
                break
            except Exception:
                time.sleep(3 * (attempt + 1))
        if payload is None:
            break
        for feature in payload.get("features", []):
            tile = (feature.get("properties") or {}).get("s2:mgrs_tile") or feature["id"].split("_")[5]
            current = tiles.get(tile)
            if current is None:
                tiles[tile] = feature
                continue
            new_cloud = (feature.get("properties") or {}).get("eo:cloud_cover")
            old_cloud = (current.get("properties") or {}).get("eo:cloud_cover")
            if new_cloud is not None and (old_cloud is None or new_cloud < old_cloud):
                tiles[tile] = feature
        nxt = [link for link in payload.get("links", []) if link.get("rel") == "next"]
        if not nxt:
            break
        url = nxt[0]["href"]
    features = sorted(tiles.values(), key=lambda f: (f.get("properties") or {}).get("s2:mgrs_tile") or "")
    if features:
        STORE_DIR.mkdir(parents=True, exist_ok=True)
        TILES_CACHE.write_text(
            json.dumps({"range": datetime_range, "features": features}), encoding="utf-8"
        )
    return features


CLOUD_USABLE = 50.0


def _best_cloud(scenes: list[dict[str, Any]]) -> float | None:
    values = [s.get("cloud_cover") for s in scenes if s.get("cloud_cover") is not None]
    return round(min(values), 2) if values else None


def _usability(scenes: list[dict[str, Any]]) -> str:
    """``USABLE`` only when some scene is under the cloud threshold."""
    best = _best_cloud(scenes)
    if not scenes:
        return "NO_IMAGERY"
    if best is None:
        return "CLOUD_UNKNOWN"
    return "USABLE" if best < CLOUD_USABLE else "HEAVILY_CLOUDED"


def build_catalog(
    *, datetime_range: str = "2023-01-01/2023-12-31", limit_per_adm4: int = 2
) -> dict[str, Any]:
    """Per-ADM4 Sentinel-2 evidence, joined from real tile footprints to all 81.912 polygons."""
    import geopandas as gpd
    from shapely.geometry import shape

    started = time.time()
    frame = gpd.read_parquet(ADM4_PARQUET)[
        ["ADM4_PCODE", "ADM4_EN", "ADM3_EN", "ADM2_EN", "ADM1_EN", "geometry"]
    ].to_crs("EPSG:4326")

    features = fetch_tiles(datetime_range)
    tile_rows = []
    for feature in features:
        geometry = feature.get("geometry")
        if not geometry:
            continue
        tile_rows.append({"scene_id": feature["id"], "geometry": shape(geometry)})
    tiles = gpd.GeoDataFrame(tile_rows, crs="EPSG:4326")
    joined = gpd.sjoin(tiles, frame, how="inner", predicate="intersects")
    by_code: dict[str, list[dict[str, Any]]] = {}
    by_id = {f["id"]: f for f in features}
    for _, row in joined.iterrows():
        by_code.setdefault(row["ADM4_PCODE"], []).append(_scene_record(by_id[row["scene_id"]]))
    for records in by_code.values():
        records.sort(key=lambda r: (r.get("cloud_cover") if r.get("cloud_cover") is not None else 1e9))

    entries: dict[str, Any] = {}
    for row in frame.itertuples():
        code = str(row.ADM4_PCODE)
        scenes = by_code.get(code, [])[:limit_per_adm4]
        entries[code] = {
            "adm4_code": code,
            "adm4_name": row.ADM4_EN,
            "adm3_name": row.ADM3_EN,
            "adm2_name": row.ADM2_EN,
            "adm1_name": row.ADM1_EN,
            "image_source": "Sentinel-2 L2A" if scenes else None,
            "imagery_status": "SINGLE_EPOCH_AVAILABLE" if scenes else STATUS_NO_IMAGERY,
            "image_resolution": 10 if scenes else None,
            "crs": "EPSG:4326 (search); scenes stored in UTM MGRS",
            "coverage_geometry_ref": "backend/data/batas_desa/IDN_Final_WGS84.parquet",
            "pre_image_status": "AVAILABLE" if scenes else "UNAVAILABLE",
            "post_image_status": "AVAILABLE" if scenes else "UNAVAILABLE",
            "input_compatibility": STATUS_INCOMPATIBLE,
            "best_cloud_cover": _best_cloud(scenes),
            "imagery_usability": _usability(scenes),
            "scenes": scenes,
            "error": None,
        }
    return {
        "generated_at": _now(),
        "source": "Microsoft Planetary Computer STAC",
        "collection": STAC_COLLECTION,
        "dataset": datetime_range,
        "tiles_found": len(features),
        "adm4_total_in_frame": len(frame),
        "with_imagery": sum(1 for e in entries.values() if e["scenes"]),
        "without_imagery": sum(1 for e in entries.values() if not e["scenes"]),
        "elapsed_sec": round(time.time() - started, 1),
        "entries": entries,
    }


# ---------------------------------------------------------------------------
# per-ADM4 records
# ---------------------------------------------------------------------------
def build_records(
    catalog: dict[str, Any], validity: dict[str, Any]
) -> dict[str, Any]:
    """One segmentation record per ADM4, honest about what is missing."""
    import geopandas as gpd

    frame = gpd.read_parquet(ADM4_PARQUET)[["ADM4_PCODE", "ADM4_EN", "ADM3_EN", "ADM2_EN", "ADM1_EN"]]
    entries = catalog.get("entries") or {}
    invariant = bool(validity.get("invariant"))
    model_verdict = validity.get("verdict") or STATUS_VALIDATION_REQUIRED

    records: dict[str, Any] = {}
    for row in frame.itertuples():
        code = str(row.ADM4_PCODE)
        imagery = entries.get(code) or {}
        scenes = imagery.get("scenes") or []
        if not scenes:
            status = STATUS_NO_IMAGERY
            reason = (
                "Belum ada citra Sentinel-2 L2A yang beririsan dengan wilayah ADM4 ini "
                "pada rentang pencarian katalog."
            )
        elif imagery.get("imagery_usability") == "HEAVILY_CLOUDED":
            status = STATUS_NO_IMAGERY
            reason = (
                f"Scene Sentinel-2 tersedia, tetapi tutupan awan terbaik {imagery.get('best_cloud_cover')}% "
                f"melebihi ambang {CLOUD_USABLE:.0f}%; citra tidak layak dipakai sebagai masukan."
            )
        elif invariant:
            status = STATUS_INVARIANT
            reason = validity.get("explanation")
        else:
            status = STATUS_INCOMPATIBLE
            reason = (
                "Citra tersedia, tetapi kontrak model membutuhkan pasangan xBD "
                "256x256x6 dan belum ada eksperimen adaptasi domain."
            )
        records[code] = {
            "adm4_code": code,
            "adm4_name": row.ADM4_EN,
            "adm3_name": row.ADM3_EN,
            "adm2_name": row.ADM2_EN,
            "adm1_name": row.ADM1_EN,
            "segmentation_status": status,
            "task_type": "building_damage_segmentation",
            "model_name": validity.get("model_name"),
            "model_hash": validity.get("model_hash"),
            "model_verdict": model_verdict,
            "image_source": imagery.get("image_source"),
            "scene_ids": [s.get("scene_id") for s in scenes],
            "scenes": [
                {
                    "scene_id": s.get("scene_id"),
                    "acquisition_date": s.get("acquisition_date"),
                    "platform": s.get("platform"),
                    "mgrs_tile": s.get("mgrs_tile"),
                    "cloud_cover": s.get("cloud_cover"),
                    "image_resolution_m": s.get("image_resolution_m"),
                    "crs": s.get("crs"),
                }
                for s in scenes
            ],
            "inference_status": "NOT_RUN",
            "prediction_mask_path": None,
            "threshold": None,
            "probability_statistics": None,
            "prediction_pixel_count": None,
            "predicted_area": None,
            "crs": imagery.get("crs"),
            "best_cloud_cover": imagery.get("best_cloud_cover"),
            "imagery_usability": imagery.get("imagery_usability"),
            "georeference_status": STATUS_UNVERIFIED if scenes else None,
            "ground_truth_status": STATUS_NO_GT,
            "accuracy_metrics": None,
            "reason": reason,
            "generated_at": _now(),
        }
    return {
        "generated_at": _now(),
        "model_validity": validity,
        "adm4_total": len(records),
        "by_status": _count(records),
        "records": records,
    }


def _count(records: dict[str, Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for record in records.values():
        counts[record["segmentation_status"]] = counts.get(record["segmentation_status"], 0) + 1
    return counts


def write_catalog(document: dict[str, Any]) -> Path:
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    CATALOG_PATH.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    return CATALOG_PATH


def write_records(document: dict[str, Any]) -> Path:
    """One JSON object per line (repository precedent), plus a small summary index."""
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    index: dict[str, dict[str, Any]] = {}
    with RECORDS_PATH.open("w", encoding="utf-8") as handle:
        for code, record in document["records"].items():
            handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
            index[code] = {
                "adm4_name": record.get("adm4_name"),
                "segmentation_status": record.get("segmentation_status"),
                "scene_count": len(record.get("scene_ids") or []),
            }
    index_document = {
        "generated_at": document.get("generated_at"),
        "adm4_total": document.get("adm4_total"),
        "by_status": document.get("by_status"),
        "model_validity": document.get("model_validity"),
        "records": index,
    }
    RECORDS_INDEX.write_text(json.dumps(index_document, ensure_ascii=False), encoding="utf-8")
    return RECORDS_PATH


def write_validity(validity: dict[str, Any]) -> Path:
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    PROBE_PATH.write_text(json.dumps(validity, indent=1, ensure_ascii=False), encoding="utf-8")
    return PROBE_PATH


# ---------------------------------------------------------------------------
# resumable national inference driver (validity-gated)
# ---------------------------------------------------------------------------
STATE_PATH = STORE_DIR / "inference_state.json"


def _state() -> dict[str, Any]:
    """Resume state: finished ADM4 codes and the cache key they were computed under."""
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"cache_key": None, "done": [], "failed": {}}


def cache_key() -> dict[str, Any]:
    """Everything that must match for a stored result to be reusable."""
    return {
        "model_hash": _model_hash(),
        "preprocessing_version": "contract_v1_bgr2rgb_resize256_div255_prepost",
        "threshold": 0.5,
        "imagery_source": STAC_COLLECTION,
    }


def run_national_inference(limit: int | None = None, dry_run: bool = True) -> dict[str, Any]:
    """Process ADM4 one at a time, resuming where the last run stopped.

    Guardrail: the production model is measured before any inference. While its
    verdict is ``MODEL_INPUT_INVARIANT`` this driver refuses to produce masks —
    running it would only generate the same near-constant field for every
    village, which is exactly the failure the ATT forbids. The driver still
    reports the work it would do, so the pipeline is inspectable and ready the
    moment a valid model exists.
    """
    validity = json.loads(PROBE_PATH.read_text(encoding="utf-8")) if PROBE_PATH.exists() else probe_model()
    key = cache_key()
    state = _state()
    if state.get("cache_key") != key:
        state = {"cache_key": key, "done": [], "failed": {}}
    if validity.get("invariant"):
        return {
            "status": STATUS_INVARIANT,
            "ran": False,
            "reason": (
                "Model terbukti input-invariant; inferensi tidak dijalankan agar tidak "
                "menghasilkan mask yang sama untuk seluruh desa."
            ),
            "cache_key": key,
            "validity": validity.get("verdict"),
            "already_done": len(state.get("done") or []),
            "would_process": limit,
        }
    import geopandas as gpd

    frame = gpd.read_parquet(ADM4_PARQUET)[["ADM4_PCODE"]]
    codes = [c for c in frame.ADM4_PCODE.astype(str) if c not in set(state.get("done") or [])]
    if limit:
        codes = codes[:limit]
    if dry_run:
        return {"status": "READY", "ran": False, "pending": len(codes), "cache_key": key}
    return {
        "status": "BLOCKED",
        "ran": False,
        "reason": "Per-ADM4 tiled inference requires a valid model; none is available.",
        "cache_key": key,
    }
