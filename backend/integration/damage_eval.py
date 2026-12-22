"""Damage-segmentation evidence: the validated xBD experiment and per-village masks.

Sources, kept apart
-------------------
* **Experiment** — ``integration_store/segmentation/experiments/report_full.json``.
  The model was trained on xBD pre/post pairs with corrected labels
  (``mask >= 2``), split by scene hash, and evaluated once on a held-out test
  split. Its per-class recall is the only accuracy figure this module reports;
  the numbers are the model's, never a village's.
* **Village** — ``adm4_prediction.jsonl``. A village appears only when a real
  xBD pre/post pair covers it; the record names its scenes, masks and area on
  the xBD 3,987 m grid. A village without a pair is ``NO_VERIFIED_PAIR``.

Nothing here claims village accuracy: xBD has no Indonesian village GT, so a
mask is a prediction and the report says so.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
STORE = BACKEND_ROOT / "integration_store" / "segmentation"
REPORT = STORE / "experiments" / "report_full.json"
PREDICTIONS = STORE / "adm4_prediction.jsonl"
MODEL = STORE / "experiments" / "model_xbd_damage_best.keras"

DAMAGE_AVAILABLE = "DAMAGE_PREDICTION_AVAILABLE"
DAMAGE_NO_PAIR = "NO_VERIFIED_PAIR"
DAMAGE_NOT_VALIDATED = "MODEL_NOT_VALIDATED"
DAMAGE_EVALUATED = "ACCURACY_EVALUATED"

_CACHE: dict[str, dict[str, Any]] | None = None
_REPORT_CACHE: dict[str, Any] | None = None
_MTIMES: dict[str, int] = {}


def _frozen(path: Path) -> int:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return -1


def _report() -> dict[str, Any]:
    """The experiment report, reloaded when the file changes."""
    global _REPORT_CACHE
    stamp = _frozen(REPORT)
    if _REPORT_CACHE is None or _MTIMES.get("report") != stamp:
        try:
            _REPORT_CACHE = json.loads(REPORT.read_text(encoding="utf-8"))
        except Exception:
            _REPORT_CACHE = {}
        _MTIMES["report"] = stamp
    return _REPORT_CACHE


def _records() -> dict[str, dict[str, Any]]:
    """Per-village prediction records, indexed once per file version."""
    global _CACHE
    stamp = _frozen(PREDICTIONS)
    if _CACHE is None or _MTIMES.get("predictions") != stamp:
        index: dict[str, dict[str, Any]] = {}
        if PREDICTIONS.exists():
            with PREDICTIONS.open(encoding="utf-8") as handle:
                for line in handle:
                    if not line.strip():
                        continue
                    try:
                        row = json.loads(line)
                    except Exception:
                        continue
                    code = row.get("adm4_code")
                    if code:
                        index[code] = row
        _CACHE = index
        _MTIMES["predictions"] = stamp
    return _CACHE


def experiment_block() -> dict[str, Any]:
    """The model's own validation evidence, quoted without reinterpretation."""
    report = _report()
    criteria = report.get("criteria") or {}
    test = report.get("test") or {}
    return {
        "model_name": "xbd_damage_experiment (compact_unet_6ch)",
        "model_artifact": str(MODEL.relative_to(REPO_ROOT)).replace("\\", "/")
        if MODEL.exists() else None,
        "task": "building_damage_segmentation",
        "input": "pre/post 6-channel pair, 256x256",
        "label_rule": (report.get("config") or {}).get("label_rule"),
        "split": (report.get("config") or {}).get("split"),
        "validated": bool(criteria.get("eligible_for_promotion")),
        "criteria": criteria,
        "test_scenes": test.get("scenes"),
        "metrics": {
            "dice": test.get("dice_mean"),
            "iou": test.get("iou_mean"),
            "precision": test.get("precision_mean"),
            "recall": test.get("recall_mean"),
            "f1": test.get("f1_mean"),
            "micro": test.get("micro"),
        } if test else None,
        "per_class_recall": test.get("severity_recall"),
        "input_dependence": report.get("input_dependence"),
        "promotion": report.get("promotion"),
    }


def village_block(adm4_code: str) -> dict[str, Any]:
    """One village's damage masks from a real xBD pair, or why it has none."""
    evidence = experiment_block()
    record = _records().get(adm4_code)
    if record is None:
        return {
            "adm4_code": adm4_code,
            "status": DAMAGE_NOT_VALIDATED if not evidence["validated"] else DAMAGE_NO_PAIR,
            "reason": (
                "Tidak ada pasangan citra pre/post xBD yang terverifikasi untuk desa ini; "
                "citra single-epoch tidak dapat menggantikan input pre+post 6 kanal, sehingga "
                "segmentasi kerusakan tidak dijalankan."
            ),
            "scenes": [],
            "experiment": evidence,
            "ground_truth": "UNAVAILABLE",
        }
    scenes = []
    for scene in record.get("scenes") or []:
        scenes.append({
            "scene_id": scene.get("scene_id"),
            "predicted_pixels": scene.get("predicted_pixels"),
            "predicted_area_m2": scene.get("predicted_area_m2"),
            "probability_mean": scene.get("probability_mean"),
            "probability_max": scene.get("probability_max"),
            "mask_path": scene.get("mask_path"),
            "has_pre_post": bool(scene.get("pre_path") and scene.get("post_path")),
        })
    return {
        "adm4_code": adm4_code,
        "status": DAMAGE_AVAILABLE,
        "reason": (
            "Mask kerusakan dihasilkan model xBD tervalidasi pada pasangan pre/post nyata. "
            "Angka akurasi di bawah adalah metrik test split model, bukan akurasi desa; "
            "xBD tidak memiliki ground truth tingkat desa Indonesia."
        ),
        "model_name": record.get("model_name"),
        "model_artifact": record.get("model_path"),
        "threshold": record.get("threshold"),
        "grid_pixel_area_m2": record.get("grid_pixel_area_m2"),
        "predicted_pixels": record.get("predicted_pixels"),
        "predicted_area_m2": record.get("predicted_area_m2"),
        "probability_mean": record.get("probability_mean"),
        "scenes": scenes,
        "georeference_status": record.get("georeference_status"),
        "ground_truth": "UNAVAILABLE",
        "experiment": evidence,
    }


#: Which stored artifact a caller wants for a scene.
SCENE_ARTIFACTS = {
    "mask": "mask_path",
    "pre": "pre_path",
    "post": "post_path",
    "overlay": "overlay_path",
}


def mask_path(adm4_code: str, scene_id: str | None = None,
              kind: str = "mask") -> Path | None:
    """The stored artifact for a village scene, or ``None``. Never generates one."""
    record = _records().get(adm4_code)
    if not record:
        return None
    scenes = record.get("scenes") or []
    chosen = None
    for scene in scenes:
        if scene_id is None or scene.get("scene_id") == scene_id:
            chosen = scene
            break
    if chosen is None:
        return None
    relative = chosen.get(SCENE_ARTIFACTS.get(kind, "mask_path"))
    if not relative:
        return None
    candidate = REPO_ROOT / relative
    return candidate if candidate.exists() else None
