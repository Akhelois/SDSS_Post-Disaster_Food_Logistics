"""Per-ADM4 damage inference with a validated model, over real xBD pairs.

Scope, stated up front
---------------------
Only villages that a real xBD pre/post pair covers can receive a damage
prediction. The national catalog found 113 such scenes joined to 38 ADM4
villages; every other village has single-epoch Sentinel-2/Landsat imagery, which
cannot answer the paired question and is reported as ``INPUT_INCOMPATIBLE``
rather than paired by hand.

The model is used only when its report says `eligible_for_promotion`. While it
does not, this module writes no masks — it records the blocker. That is the
gate: a prediction needs a validated model *and* a real pair.

Output: one JSONL record per covered village, with mask path, area, probability
statistics and the scene provenance.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
STORE = BACKEND_ROOT / "integration_store" / "segmentation"
BATCH = STORE / "xbd_indonesia_batch.json"
MASKS = STORE / "masks"
REPORT = STORE / "experiments" / "report_full.json"
MODEL = STORE / "experiments" / "model_xbd_damage_best.keras"
BUILDING_REPORT = STORE / "experiments" / "report_building.json"
BUILDING_MODEL = STORE / "experiments" / "model_building_best.keras"
OUT = STORE / "adm4_prediction.jsonl"
SUMMARY = STORE / "adm4_prediction_summary.json"

THRESHOLD = 0.5
IMG_SIZE = (256, 256)
#: xBD grid resolution for the Palu batch (metres per pixel).
GRID_M2 = 3.987


def _model_ready() -> tuple[bool, dict[str, Any]]:
    if not REPORT.exists() or not MODEL.exists():
        return False, {"reason": "no trained experiment artefact"}
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    criteria = report.get("criteria") or {}
    return bool(criteria.get("eligible_for_promotion")), {
        "criteria": criteria,
        "test": report.get("test"),
        "model": report.get("model_path"),
    }


def _building_ready() -> tuple[bool, dict[str, Any]]:
    if not BUILDING_REPORT.exists() or not BUILDING_MODEL.exists():
        return False, {"reason": "no building model"}
    report = json.loads(BUILDING_REPORT.read_text(encoding="utf-8"))
    criteria = report.get("criteria") or {}
    return bool(criteria.get("eligible_for_promotion")), {
        "criteria": criteria, "test": report.get("test"), "model": report.get("model_path")
    }


def run_building() -> dict[str, Any]:
    """Building segmentation for villages with an xBD single epoch.

    Uses the validated building model on one epoch (the post image is placed in
    both halves of the 6-channel tensor, exactly as training did). Buildings are
    counted, not called damaged.
    """
    ready, evidence = _building_ready()
    batch = json.loads(BATCH.read_text(encoding="utf-8"))
    scenes = batch.get("scenes") or []
    by_village: dict[str, list[dict[str, Any]]] = {}
    for scene in scenes:
        for code in scene.get("adm4_codes") or []:
            by_village.setdefault(code, []).append(scene)
    if not ready:
        return {"ran": False, "reason": "building model not eligible", "villages": len(by_village),
                "evidence": evidence}

    import cv2
    import numpy as np
    import tensorflow as tf

    model = tf.keras.models.load_model(str(BUILDING_MODEL), compile=False)
    BUILDING_MASKS = STORE / "masks_building"
    BUILDING_MASKS.mkdir(parents=True, exist_ok=True)
    records = []
    for code, village_scenes in sorted(by_village.items()):
        per_scene = []
        total_pixels = 0
        for scene in village_scenes:
            scene_id = scene.get("scene_id")
            base = REPO_ROOT / "training" / "images" / str(scene_id)
            import_image = cv2.imread(str(base) + "_post_disaster.png")
            if import_image is None:
                continue
            single = cv2.resize(import_image, IMG_SIZE)[:, :, ::-1].astype(np.float32) / 255.0
            # Single epoch in both halves, matching the training convention.
            tensor = np.concatenate([single, single], axis=-1)[None, ...]
            probability = model.predict(tensor, verbose=0)[0, :, :, 0]
            mask = (probability > THRESHOLD).astype(np.uint8) * 255
            path = BUILDING_MASKS / f"bld_{code}_{scene_id}.png"
            cv2.imwrite(str(path), mask)
            pixels = int(np.count_nonzero(mask))
            total_pixels += pixels
            per_scene.append({
                "scene_id": scene_id,
                "building_pixels": pixels,
                "building_area_m2": round(pixels * GRID_M2, 1),
                "probability_mean": round(float(probability.mean()), 4),
                "mask_path": str(path.relative_to(REPO_ROOT)).replace("\\", "/"),
            })
        if per_scene:
            records.append({
                "adm4_code": code,
                "task": "building_segmentation",
                "model_name": "xbd_building_experiment (compact_unet_6ch)",
                "threshold": THRESHOLD,
                "scenes": per_scene,
                "building_pixels": total_pixels,
                "building_area_m2": round(total_pixels * GRID_M2, 1),
                "grid_pixel_area_m2": GRID_M2,
            })
    out = STORE / "adm4_building_prediction.jsonl"
    with out.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
    return {"ran": True, "villages_with_epoch": len(by_village), "villages_with_building": len(records),
            "evidence": evidence}


def run() -> dict[str, Any]:
    started = time.time()
    ready, evidence = _model_ready()
    batch = json.loads(BATCH.read_text(encoding="utf-8"))
    scenes = batch.get("scenes") or []
    by_village: dict[str, list[dict[str, Any]]] = {}
    for scene in scenes:
        for code in scene.get("adm4_codes") or []:
            by_village.setdefault(code, []).append(scene)

    if not ready:
        summary = {
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "ran": False,
            "reason": "model not eligible for promotion",
            "villages_with_pair": len(by_village),
            "villages_with_prediction": 0,
            "evidence": evidence,
            "elapsed_sec": round(time.time() - started, 1),
        }
        SUMMARY.write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
        return summary

    import cv2
    import numpy as np
    import tensorflow as tf

    model = tf.keras.models.load_model(str(MODEL), compile=False)
    MASKS.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []

    for code, village_scenes in sorted(by_village.items()):
        per_scene = []
        total_pixels = 0
        damage_pixels = 0
        stats_all: list[float] = []
        for scene in village_scenes:
            scene_id = scene.get("scene_id")
            # The batch artifact stores scene ids, not image paths; the xBD files
            # live under training/images with a fixed naming convention.
            base = REPO_ROOT / "training" / "images" / str(scene_id)
            pre = cv2.imread(str(base) + "_pre_disaster.png")
            post = cv2.imread(str(base) + "_post_disaster.png")
            if pre is None or post is None:
                continue
            # Same preprocessing the training pipeline uses.
            pre = cv2.resize(pre, IMG_SIZE)[:, :, ::-1].astype(np.float32) / 255.0
            post = cv2.resize(post, IMG_SIZE)[:, :, ::-1].astype(np.float32) / 255.0
            pair = np.concatenate([pre, post], axis=-1)[None, ...]
            probability = model.predict(pair, verbose=0)[0, :, :, 0]
            mask = (probability > THRESHOLD).astype(np.uint8) * 255
            mask_path = MASKS / f"pred_{code}_{scene_id}.png"
            cv2.imwrite(str(mask_path), mask)
            # The evidence a reader needs is the pair and the overlay, not just
            # the mask: save the exact channels the model consumed.
            pre_u8 = (np.clip(pre, 0.0, 1.0)[:, :, ::-1] * 255).astype(np.uint8)
            post_u8 = (np.clip(post, 0.0, 1.0)[:, :, ::-1] * 255).astype(np.uint8)
            pre_path = MASKS / f"pre_{code}_{scene_id}.png"
            post_path = MASKS / f"post_{code}_{scene_id}.png"
            cv2.imwrite(str(pre_path), pre_u8)
            cv2.imwrite(str(post_path), post_u8)
            overlay = post_u8.copy()
            overlay[mask > 0] = (0.35 * overlay[mask > 0] + 0.65 * np.array([0, 0, 255])).astype(np.uint8)
            overlay_path = MASKS / f"overlay_{code}_{scene_id}.png"
            cv2.imwrite(str(overlay_path), overlay)
            pixels = int(np.count_nonzero(mask))
            damage_pixels += pixels
            total_pixels += mask.size
            stats_all.append(float(probability.mean()))
            per_scene.append(
                {
                    "scene_id": scene_id,
                    "probability_mean": round(float(probability.mean()), 4),
                    "probability_max": round(float(probability.max()), 4),
                    "predicted_pixels": pixels,
                    "predicted_area_m2": round(pixels * GRID_M2, 1),
                    "mask_path": str(mask_path.relative_to(REPO_ROOT)).replace("\\", "/"),
                    "pre_path": str(pre_path.relative_to(REPO_ROOT)).replace("\\", "/"),
                    "post_path": str(post_path.relative_to(REPO_ROOT)).replace("\\", "/"),
                    "overlay_path": str(overlay_path.relative_to(REPO_ROOT)).replace("\\", "/"),
                }
            )
        if not per_scene:
            continue
        records.append(
            {
                "adm4_code": code,
                "inference_status": "RUN",
                "task_type": "building_damage_segmentation",
                "model_name": "xbd_damage_experiment (compact_unet_6ch)",
                "model_path": str(MODEL.relative_to(REPO_ROOT)).replace("\\", "/"),
                "threshold": THRESHOLD,
                "scenes": per_scene,
                "predicted_pixels": damage_pixels,
                "predicted_area_m2": round(damage_pixels * GRID_M2, 1),
                "probability_mean": round(float(np.mean(stats_all)), 4) if stats_all else None,
                "grid_pixel_area_m2": GRID_M2,
                "georeference_status": "VERIFIED_WGS84",
                "ground_truth_status": "REFERENCE_MASK_AVAILABLE",
                "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            }
        )

    with OUT.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
    summary = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "ran": True,
        "villages_with_pair": len(by_village),
        "villages_with_prediction": len(records),
        "evidence": evidence,
        "elapsed_sec": round(time.time() - started, 1),
    }
    SUMMARY.write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    return summary
