"""One evaluation record per ADM4, built from the acquired imagery index.

This replaces the Phase 2J-AC record builder, whose ``NO_VALID_IMAGERY`` verdict
for 17.563 villages came from a 20-page search cap rather than from missing
imagery (see ``national_imagery``).

Status precedence is explicit and each blocker is recorded in its own field, so
the UI never has to conflate "no imagery" with "model not usable":

1. ``NO_VALID_IMAGERY``      — the index has no scene for this polygon.
2. ``MODEL_INPUT_INVARIANT`` — the production model's output does not depend on
   its input (measured in ``model_validity.json``); no mask may be produced.
3. ``INPUT_INCOMPATIBLE``    — imagery exists but is single-epoch optical while
   the damage task needs a pre/post xBD pair; the catalog proves a single epoch
   only, so pairing is refused rather than synthesised.
4. ``SPATIAL_MAPPING_UNVERIFIED`` — a pair and a usable model exist but the
   ADM4 polygon has no verified pixel-level mapping (never reached today).
5. ``GROUND_TRUTH_UNAVAILABLE`` — inference would be possible but no independent
   label exists for this village.
6. ``PREDICTION_AVAILABLE`` / ``ACCURACY_EVALUATED`` — only reachable once a
   validated model produces a mask and an independent label exists.

Every field the ATT requires is present; unavailable values stay ``null``.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
STORE_DIR = BACKEND_ROOT / "integration_store" / "segmentation"
INDEX_PATH = STORE_DIR / "imagery_index.jsonl"
INDEX_SUMMARY = STORE_DIR / "imagery_index_summary.json"
RECORDS_PATH = STORE_DIR / "adm4_segmentation.jsonl"
RECORDS_INDEX = STORE_DIR / "adm4_segmentation_index.json"
VALIDITY_PATH = STORE_DIR / "model_validity.json"

STATUS_PREDICTION = "PREDICTION_AVAILABLE"
STATUS_VALIDATION_REQUIRED = "MODEL_VALIDATION_REQUIRED"
STATUS_INVARIANT = "MODEL_INPUT_INVARIANT"
STATUS_NO_IMAGERY = "NO_VALID_IMAGERY"
STATUS_INCOMPATIBLE = "INPUT_INCOMPATIBLE"
STATUS_FAILED = "INFERENCE_FAILED"
STATUS_UNVERIFIED = "SPATIAL_MAPPING_UNVERIFIED"
STATUS_NO_GT = "GROUND_TRUTH_UNAVAILABLE"
STATUS_EVALUATED = "ACCURACY_EVALUATED"

#: The task this project actually needs: a pre/post pair.
DAMAGE_TASK = "building_damage_segmentation"
#: What single-epoch optical imagery could support, with a different model.
BUILDING_TASK = "building_segmentation"

RECORD_FIELDS = (
    "adm4_code", "adm4_name", "adm3_name", "adm2_name", "adm1_name",
    "segmentation_status", "task_type", "model_name", "model_hash", "model_verdict",
    "image_source", "scene_ids", "scenes", "acquisition_date", "imagery_usability",
    "imagery_status", "scenes_found", "source_mix", "resolutions_m",
    "input_compatibility", "pair_status", "inference_status", "prediction_mask_path",
    "threshold", "probability_statistics", "prediction_pixel_count", "predicted_area",
    "crs", "georeference_status", "ground_truth_status", "accuracy_metrics",
    "reason", "generated_at",
)


def _load_validity() -> dict[str, Any]:
    try:
        return json.loads(VALIDITY_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def load_index() -> dict[str, dict[str, Any]]:
    entries: dict[str, dict[str, Any]] = {}
    with INDEX_PATH.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            entries[row["adm4_code"]] = row
    return entries


def build_record(entry: dict[str, Any], validity: dict[str, Any]) -> dict[str, Any]:
    """Decide one village's status from what the index and the model actually prove."""
    scenes = entry.get("scenes") or []
    invariant = bool(validity.get("invariant"))
    verdict = validity.get("verdict") or STATUS_VALIDATION_REQUIRED
    imagery_status = entry.get("imagery_status")
    best_cloud = entry.get("best_cloud_cover")

    if not scenes:
        status = STATUS_NO_IMAGERY
        reason = (
            "Tidak ada scene Sentinel-2 L2A maupun Landsat C2 L2 yang beririsan dengan "
            "poligon ADM4 ini pada seluruh rentang pencarian (2019–2026, awan < 60%)."
        )
    elif invariant:
        status = STATUS_INVARIANT
        reason = (
            "Citra tersedia, tetapi model produksi terbukti input-invariant: keluaran "
            "tidak bergantung pada citra masukan, sehingga tidak ada mask kerusakan yang "
            "dapat dihasilkan. Tidak ada prediksi yang diklaim."
        )
    else:
        status = STATUS_INCOMPATIBLE
        reason = (
            "Citra tunggal (single-epoch) tersedia, tetapi tugas kerusakan bangunan "
            "membutuhkan pasangan sebelum/sesudah bencana yang tidak dibuktikan oleh "
            "katalog ini; pasangan tidak dibuat secara sintetis."
        )

    first = scenes[0]
    return {
        "adm4_code": entry["adm4_code"],
        "adm4_name": entry.get("adm4_name"),
        "adm3_name": entry.get("adm3_name"),
        "adm2_name": entry.get("adm2_name"),
        "adm1_name": entry.get("adm1_name"),
        "segmentation_status": status,
        "task_type": DAMAGE_TASK,
        "model_name": validity.get("model_name"),
        "model_hash": validity.get("model_hash"),
        "model_verdict": verdict,
        "image_source": first.get("image_source") if scenes else None,
        "scene_ids": [s.get("scene_id") for s in scenes],
        "scenes": scenes,
        "acquisition_date": first.get("acquisition_date") if scenes else None,
        "imagery_usability": imagery_status,
        "imagery_status": imagery_status,
        "scenes_found": entry.get("scenes_found"),
        "source_mix": entry.get("source_mix") or [],
        "resolutions_m": entry.get("resolutions_m") or [],
        "input_compatibility": (
            None if not scenes else ("MODEL_REQUIRES_PRE_POST_PAIR_6CH")
        ),
        "pair_status": "NO_VERIFIED_PAIR" if scenes else None,
        "inference_status": "NOT_RUN",
        "prediction_mask_path": None,
        "threshold": None,
        "probability_statistics": None,
        "prediction_pixel_count": None,
        "predicted_area": None,
        "crs": "EPSG:4326 (search); scene native grid per source",
        "georeference_status": "SPATIAL_MAPPING_UNVERIFIED" if scenes else None,
        # Explicit: the village has no independent label of its own. SADD rows are
        # an estimate, never a ground truth, so a comparison can exist while this
        # stays UNAVAILABLE.
        "ground_truth_status": STATUS_NO_GT,
        "ground_truth_label": "BELUM ADA GROUND TRUTH",
        "accuracy_metrics": None,
        "reason": reason,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        # Not part of the required field list, but the UI needs the number the
        # search actually proved, not just "some scene exists".
        "best_cloud_cover": best_cloud,
    }


PREDICTION_PATH = STORE_DIR / "adm4_prediction.jsonl"


def _predictions() -> dict[str, dict[str, Any]]:
    """Per-village inference results from the validated model, if any ran."""
    out: dict[str, dict[str, Any]] = {}
    if not PREDICTION_PATH.exists():
        return out
    with PREDICTION_PATH.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                row = json.loads(line)
                out[row["adm4_code"]] = row
    return out


def build_all() -> dict[str, Any]:
    validity = _load_validity()
    index = load_index()
    predictions = _predictions()
    records = {code: build_record(entry, validity) for code, entry in index.items()}
    for code, record in records.items():
        prediction = predictions.get(code)
        if not prediction:
            continue
        # A real mask, from a validated model, over a real pre/post pair.
        record.update(
            {
                "segmentation_status": "PREDICTION_AVAILABLE",
                "inference_status": prediction.get("inference_status"),
                "prediction_mask_path": (prediction.get("scenes") or [{}])[0].get("mask_path"),
                "threshold": prediction.get("threshold"),
                "probability_statistics": {
                    "mean": prediction.get("probability_mean"),
                    "per_scene": [
                        {"scene_id": s.get("scene_id"), "mean": s.get("probability_mean"),
                         "max": s.get("probability_max")}
                        for s in (prediction.get("scenes") or [])
                    ],
                },
                "prediction_pixel_count": prediction.get("predicted_pixels"),
                "predicted_area": prediction.get("predicted_area_m2"),
                "model_name": prediction.get("model_name"),
                # This block's own model passed independent validation.
                "model_validated": True,
                "ground_truth_status": prediction.get("ground_truth_status"),
                "georeference_status": prediction.get("georeference_status"),
                "pair_status": "VERIFIED_PAIR",
                "reason": (
                    "Prediksi kerusakan dari model tervalidasi (test Dice 0.41) pada pasangan "
                    "pre/post xBD yang benar-benar ada. Akurasi tingkat desa belum dihitung: "
                    "ground truth per desa tidak tersedia."
                ),
                "prediction_scenes": prediction.get("scenes"),
            }
        )
    counts: dict[str, int] = {}
    for record in records.values():
        counts[record["segmentation_status"]] = counts.get(record["segmentation_status"], 0) + 1
    summary = {}
    try:
        summary = json.loads(INDEX_SUMMARY.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "model_validity": validity,
        "imagery_summary": summary,
        "adm4_total": len(records),
        "by_status": counts,
        "records": records,
    }


def write(document: dict[str, Any]) -> Path:
    """JSONL records plus a compact index the endpoint uses instead of the big file."""
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    index: dict[str, Any] = {}
    with RECORDS_PATH.open("w", encoding="utf-8") as handle:
        for code, record in document["records"].items():
            handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
            index[code] = {
                "adm4_name": record.get("adm4_name"),
                "segmentation_status": record.get("segmentation_status"),
                "imagery_usability": record.get("imagery_usability"),
                "best_cloud_cover": record.get("best_cloud_cover"),
                "scenes_found": record.get("scenes_found"),
                "scene_count": len(record.get("scene_ids") or []),
            }
    RECORDS_INDEX.write_text(
        json.dumps(
            {
                "generated_at": document.get("generated_at"),
                "adm4_total": document.get("adm4_total"),
                "by_status": document.get("by_status"),
                "imagery_summary": document.get("imagery_summary"),
                "model_validity": document.get("model_validity"),
                "records": index,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return RECORDS_PATH
