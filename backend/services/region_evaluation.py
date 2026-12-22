"""Per-ADM4 evaluation: CNN reference, DNN vs SADD_REFERENCE, SADD availability.

This module is the single source the dashboard's "Audit Model → Evaluasi Per
Daerah" tab reads. Every ADM4 gets a document, even when nothing can be
computed: the absence is a *status with a reason*, never a blank panel and never
a borrowed figure.

Sources are kept apart and none is promoted:

* **CNN** — the static artifact ``frontend/src/data/regionEvaluation.json``
  (xBD held-out test split, per-village mask intersection) plus
  ``frontend/src/data/georeferenceAudit.json`` for the pixel-scale verdict.
  A village whose reference has no damaged pixel is ``NO_REFERENCE_DAMAGE``:
  Dice of 0 there would read as a failed model instead of an empty reference.
  Villages absent from that artifact fall back to the batch inference artifact
  ``backend/integration_store/segmentation/xbd_indonesia_batch.json``: actual
  per-scene predictions, from the xBD *training* split, joined to ADM4 by
  polygon intersection only. Those report ``PREDICTION_AVAILABLE`` with
  ``dataset_split: training_split`` and no metric; a village with no
  intersecting scene reports ``NO_VALID_SCENE`` and never inherits a
  neighbour's scene.
* **DNN** — the active dynamic artefact's own prediction for the village,
  compared to SADD ``estimasi`` **only** where category, subgroup, section,
  unit and logistics period (the SADD horizon) are identical. SADD is ``SADD_REFERENCE`` (an estimate), so
  the comparison is an estimate-vs-estimate agreement figure, never accuracy.
  Errors are aggregated per unit, never pooled across units.
* **SADD** — published ``fact_needs`` rows for the village, or the nearest
  ancestor level that published them, with the level and origin code visible.
  Every category the publisher emitted is listed; no 17-item cap exists here.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Mapping

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
FRONTEND_DATA = REPO_ROOT / "frontend" / "src" / "data"
CNN_ARTIFACT = FRONTEND_DATA / "regionEvaluation.json"
GEO_ARTIFACT = FRONTEND_DATA / "georeferenceAudit.json"

#: CNN status vocabulary, decided by what the reference and the input pair
#: actually are (Phase 2J §2, §4).
CNN_VALID = "VALID_REFERENCE"
CNN_NO_SCENE = "NO_REFERENCE_SCENE"
CNN_NO_GT = "NO_GROUND_TRUTH"
CNN_PAIR_INVALID = "INPUT_PAIR_INVALID"
CNN_UNVERIFIED = "SPATIAL_MAPPING_UNVERIFIED"
CNN_INSUFFICIENT = "INSUFFICIENT_REFERENCE_DATA"
CNN_NO_DAMAGE = "NO_REFERENCE_DAMAGE"

#: Statuses for the batch-inference artifact (training split, no ground truth).
CNN_PREDICTION = "PREDICTION_AVAILABLE"
CNN_IN_SAMPLE = "IN_SAMPLE_PREDICTION"
CNN_NO_VALID_SCENE = "NO_VALID_SCENE"
CNN_GT_UNAVAILABLE = "GROUND_TRUTH_UNAVAILABLE"

BATCH_ARTIFACT = BACKEND_ROOT / "integration_store" / "segmentation" / "xbd_indonesia_batch.json"
NATIONAL_RECORDS = BACKEND_ROOT / "integration_store" / "segmentation" / "adm4_segmentation.jsonl"
NATIONAL_INDEX = BACKEND_ROOT / "integration_store" / "segmentation" / "adm4_segmentation_index.json"
MODEL_VALIDITY = BACKEND_ROOT / "integration_store" / "segmentation" / "model_validity.json"

#: DNN status vocabulary.
DNN_COMPARED = "SADD_REFERENCE_COMPARED"
DNN_NO_LOCAL = "NO_LOCAL_NEEDS_ROW"
DNN_NO_SADD = "NO_SADD_REFERENCE"
DNN_NO_MODEL = "MODEL_OUTPUT_UNAVAILABLE"
DNN_INPUT_MISSING = "INPUT_UNAVAILABLE"
DNN_NO_MATCH = "NO_COMPARABLE_TARGET"

#: SADD status vocabulary.
SADD_LOCAL = "SADD_LOCAL"
SADD_FALLBACK = "SADD_FALLBACK"
SADD_NONE = "SADD_UNAVAILABLE"

#: The 17-item fixed head's scope, quoted wherever its output is shown.
ITEMIZED_SCOPE = {
    "artifact": "model/itemized_logistics_dl_model.h5",
    "artifact_present": (BACKEND_ROOT / "model" / "itemized_logistics_dl_model.h5").exists(),
    "output_items": 17,
    "used_by_payload": False,
}


def _load_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _cnn_entry(code: str, artifact: Mapping[str, Any]) -> dict[str, Any] | None:
    return (artifact.get("cnn_by_adm4") or {}).get(code)


def _scene_geo_status(scene_ids: list[str], geo: Mapping[str, Any]) -> str:
    """``SPATIAL_MAPPING_VERIFIED`` only when every scene of the village passed."""
    by_scene = {s.get("scene_id"): s for s in (geo.get("evaluated_scenes") or [])}
    if not scene_ids:
        return CNN_UNVERIFIED
    for scene_id in scene_ids:
        entry = by_scene.get(scene_id)
        if entry is None:
            return CNN_UNVERIFIED
        if not entry.get("label_vertices_in_native_frame"):
            return CNN_UNVERIFIED
        if not entry.get("independent_scale_agrees"):
            return CNN_UNVERIFIED
    return CNN_VALID


def _batch_document() -> dict[str, Any]:
    """The batch artifact, read once per process; empty when absent."""
    global _BATCH_CACHE
    if _BATCH_CACHE is None:
        _BATCH_CACHE = _load_json(BATCH_ARTIFACT)
    return _BATCH_CACHE


_BATCH_CACHE: dict[str, Any] | None = None


def _reference_split() -> str:
    """The reference artifact's own split label (never guessed)."""
    artifact = _load_json(CNN_ARTIFACT)
    split = ((artifact.get("reference") or {}).get("cnn") or {}).get("split") or ""
    return "test_split" if "test split" in split else (split or "unknown")


def cnn_block(code: str, artifact: Mapping[str, Any], geo: Mapping[str, Any]) -> dict[str, Any]:
    """The CNN status for one village: never hidden, never invented.

    A village with scenes of its own in the batch artifact reports the actual
    predictions. A village without them reports ``NO_VALID_SCENE`` — it never
    borrows a neighbour's result, and a training-split scene is never presented
    as an accuracy figure.
    """
    national = _national_record(code)
    if national is not None and national.get("model_validated"):
        return _apply_model_validity(_national_block(national))

    entry = _cnn_entry(code, artifact)
    if entry is not None:
        block = _reference_block(entry, geo)
        if national is not None:
            for field in (
                "imagery_usability",
                "best_cloud_cover",
                "scenes_found",
                "source_mix",
                "resolutions_m",
                "acquisition_date",
                "image_source",
            ):
                if block.get(field) is None and national.get(field) is not None:
                    block[field] = national.get(field)
            if not block.get("scene_details") and national.get("scenes"):
                block["scene_details"] = _national_block(national).get("scene_details")
    else:
        if national is not None:
            block = _national_block(national)
        elif (_batch_document().get("adm4_index") or {}).get(code):
            block = _batch_block(code)
        else:
            block = _batch_block(code)
    return _apply_model_validity(block)


def _apply_model_validity(block: dict[str, Any]) -> dict[str, Any]:
    """A prediction from an input-invariant model is never a valid prediction.

    The verdict is measured once (``model_validity.json``) and applied to every
    path, so no village can advertise ``PREDICTION_AVAILABLE`` from a model
    whose output does not depend on its input.
    """
    validity = _load_json(MODEL_VALIDITY)
    if not validity.get("invariant"):
        return block
    # The gate is about *the model that produced the block*. A block whose own
    # model passed its independent validation is not downgraded by the
    # production artefact's verdict — that would erase a real, measured result.
    if block.get("model_validated") and block.get("model_name") != validity.get("model_name"):
        return block
    status = block.get("status")
    has_prediction = bool(block.get("pixel_count")) or status in (
        CNN_PREDICTION, CNN_VALID, CNN_NO_DAMAGE, CNN_UNVERIFIED
    )
    if not has_prediction:
        return block
    block["measured_status"] = status
    block["status"] = "MODEL_INPUT_INVARIANT"
    block["model_validation"] = {
        "status": "MODEL_INPUT_INVARIANT",
        "input_invariance": validity.get("positional_variance_share"),
        "input_driven_share": validity.get("input_driven_variance_share"),
        "note": validity.get("explanation"),
    }
    block["reason"] = (
        f"{block.get('reason') or ''} Status prediksi diturunkan menjadi "
        "MODEL_INPUT_INVARIANT: keluaran model tidak bergantung pada citra masukan "
        f"(porsi varians spasial tetap {validity.get('positional_variance_share'):.4f})."
        if validity.get("positional_variance_share") is not None
        else block.get("reason")
    )
    block["prediction"] = None
    block["pixel_count"] = None
    block["predicted_area"] = None
    block["probability_statistics"] = None
    block["pixel_count_by_threshold"] = None
    block["predicted_damaged_px"] = None
    return block


BUILDING_INDEX = BACKEND_ROOT / "integration_store" / "buildings" / "buildings_by_adm4.jsonl"
BUILDING_TILED_INDEX = BACKEND_ROOT / "integration_store" / "buildings_tiled" / "index.json"
BUILDING_TILED_DIR = BACKEND_ROOT / "integration_store" / "buildings_tiled"
BUILDING_XBD_INDEX = BACKEND_ROOT / "integration_store" / "segmentation" / "adm4_building_prediction.jsonl"
BUILDING_S2_INDEX = BACKEND_ROOT / "integration_store" / "segmentation" / "adm4_building_s2.jsonl"
BUILDING_REPORT = BACKEND_ROOT / "integration_store" / "segmentation" / "experiments" / "report_building.json"
_BUILDING_CACHE: dict[str, dict[str, Any]] | None = None
_BUILDING_PRED_CACHE: dict[str, dict[str, Any]] | None = None
_BUILDING_PRED_MTIME: int = -1
_BUILDING_XBD_CACHE: dict[str, dict[str, Any]] | None = None
_BUILDING_XBD_MTIME: int = -1
_BUILDING_S2_CACHE: dict[str, dict[str, Any]] | None = None
_BUILDING_S2_MTIME: int = -1
_BUILDING_REPORT_CACHE: dict[str, Any] | None = None
_BUILDING_REPORT_MTIME: int = -1


def _building_model_report() -> dict[str, Any]:
    global _BUILDING_REPORT_CACHE, _BUILDING_REPORT_MTIME
    stamp = BUILDING_REPORT.stat().st_mtime_ns if BUILDING_REPORT.exists() else -1
    if _BUILDING_REPORT_CACHE is None or stamp != _BUILDING_REPORT_MTIME:
        _BUILDING_REPORT_CACHE = _load_json(BUILDING_REPORT) if stamp != -1 else {}
        _BUILDING_REPORT_MTIME = stamp
    return _BUILDING_REPORT_CACHE


def _building_jsonl_map(path: Path) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return records
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except Exception:
                continue
            code_key = row.get("adm4_code")
            if code_key:
                records[str(code_key)] = row
    return records


def _building_xbd_prediction(code: str) -> dict[str, Any] | None:
    global _BUILDING_XBD_CACHE, _BUILDING_XBD_MTIME
    stamp = BUILDING_XBD_INDEX.stat().st_mtime_ns if BUILDING_XBD_INDEX.exists() else -1
    if _BUILDING_XBD_CACHE is None or stamp != _BUILDING_XBD_MTIME:
        _BUILDING_XBD_CACHE = _building_jsonl_map(BUILDING_XBD_INDEX)
        _BUILDING_XBD_MTIME = stamp
    row = _BUILDING_XBD_CACHE.get(code)
    if not row:
        return None
    scenes = list(row.get("scenes") or [])
    probs = [float(s["probability_mean"]) for s in scenes if s.get("probability_mean") is not None]
    return {
        "adm4_code": code,
        "task": row.get("task") or "building_segmentation",
        "status": "PREDICTION_AVAILABLE" if scenes else "NO_VALID_SCENE",
        "model_name": row.get("model_name") or "xbd_building_experiment (compact_unet_6ch)",
        "model_validated": True,
        "model_test_metrics": _building_model_report().get("test"),
        "image_source": "xBD Indonesia (post-disaster VHR)",
        "pixel_area_m2": row.get("grid_pixel_area_m2"),
        "building_pixels": row.get("building_pixels"),
        "building_area_m2": row.get("building_area_m2"),
        "probability_mean": round(sum(probs) / len(probs), 4) if probs else None,
        "mask_path": scenes[0].get("mask_path") if scenes else None,
        "scenes": scenes,
        "threshold": row.get("threshold", 0.5),
        "note": "Segmentasi bangunan dari citra post-disaster xBD dengan model bangunan tervalidasi; bukan klaim kerusakan.",
    }


def _building_s2_prediction(code: str) -> dict[str, Any] | None:
    global _BUILDING_S2_CACHE, _BUILDING_S2_MTIME
    stamp = BUILDING_S2_INDEX.stat().st_mtime_ns if BUILDING_S2_INDEX.exists() else -1
    if _BUILDING_S2_CACHE is None or stamp != _BUILDING_S2_MTIME:
        _BUILDING_S2_CACHE = _building_jsonl_map(BUILDING_S2_INDEX)
        _BUILDING_S2_MTIME = stamp
    row = _BUILDING_S2_CACHE.get(code)
    if not row:
        return None
    out = dict(row)
    out.setdefault("model_test_metrics", _building_model_report().get("test"))
    return out


def _building_inventory(code: str) -> dict[str, Any] | None:
    """One village's footprint inventory, indexed once per process."""
    global _BUILDING_CACHE
    if _BUILDING_CACHE is None:
        cache: dict[str, dict[str, Any]] = {}
        if BUILDING_INDEX.exists():
            with BUILDING_INDEX.open(encoding="utf-8") as handle:
                for line in handle:
                    if line.strip():
                        row = json.loads(line)
                        cache[row["adm4_code"]] = row
        _BUILDING_CACHE = cache
    return _BUILDING_CACHE.get(code)


def _building_prediction(code: str) -> dict[str, Any] | None:
    """Segmented building mask for a village across tiled Esri, xBD, and Sentinel-2 stores."""
    global _BUILDING_PRED_CACHE, _BUILDING_PRED_MTIME
    stamp = BUILDING_TILED_INDEX.stat().st_mtime_ns if BUILDING_TILED_INDEX.exists() else -1
    if _BUILDING_PRED_CACHE is None or stamp != _BUILDING_PRED_MTIME:
        records: dict[str, dict[str, Any]] = {}
        if stamp != -1:
            document = _load_json(BUILDING_TILED_INDEX)
            records = dict(document.get("records") or {})
        _BUILDING_PRED_CACHE = records
        _BUILDING_PRED_MTIME = stamp
    return (
        _BUILDING_PRED_CACHE.get(code)
        or _building_xbd_prediction(code)
        or _building_s2_prediction(code)
    )


def _merge_building(
    inventory: Mapping[str, Any] | None,
    prediction: Mapping[str, Any] | None,
    national_record: Mapping[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Footprint inventory plus segmented area, kept as one clearly-labelled block.

    Two different observations: the Microsoft release is building *presence*
    from its own dated survey, the segmentation is a model output from the
    village's imagery. They are reported side by side and never added.
    """
    if inventory is None and prediction is None and national_record is None:
        return None
    merged = dict(inventory or {})
    report = _building_model_report()
    test_metrics = report.get("test")
    if prediction:
        merged["segmentation_status"] = prediction.get("status")
        merged["segmentation_reason"] = prediction.get("reason")
        merged["segmentation_model"] = prediction.get("model_name")
        merged["segmentation_model_validated"] = bool(prediction.get("model_validated"))
        merged["segmentation_task"] = prediction.get("task")
        merged["segmentation_model_test"] = prediction.get("model_test_metrics") or test_metrics
        merged["segmentation_imagery"] = prediction.get("image_source")
        merged["segmentation_zoom"] = prediction.get("imagery_zoom")
        merged["segmentation_resolution_m"] = prediction.get("imagery_resolution_m")
        merged["segmentation_grid"] = prediction.get("grid")
        merged["segmentation_polygon_count"] = prediction.get("polygon_count")
        merged["segmentation_footprint_check"] = prediction.get("footprint_check")
        merged["segmentation_bounds"] = prediction.get("bounds_wgs84")
        merged["segmentation_scenes"] = prediction.get("scenes")
        # Only a finished inference may overwrite the footprint-derived numbers.
        if prediction.get("status") == "PREDICTION_AVAILABLE":
            merged["building_area_m2"] = prediction.get("building_area_m2")
            merged["building_pixels"] = prediction.get("building_pixels")
            merged["mask_path"] = prediction.get("mask_path")
            merged["overlay_path"] = prediction.get("overlay_path")
            merged["geojson_path"] = prediction.get("geojson_path")
            merged["segmentation_threshold"] = prediction.get("threshold")
            merged["segmentation_pixel_area_m2"] = prediction.get("pixel_area_m2")
            merged["segmentation_probability_mean"] = prediction.get("probability_mean")
            merged["segmentation_probability_max"] = prediction.get("probability_max")
            merged["segmentation_note"] = prediction.get("note")
    else:
        usable = (national_record or {}).get("imagery_usability") == "USABLE"
        no_imagery = (national_record or {}).get("imagery_usability") in ("NO_IMAGERY", "HEAVILY_CLOUDED")
        merged["segmentation_status"] = (
            "IMAGERY_AVAILABLE_NOT_EVALUATED" if usable else ("NO_VALID_IMAGERY" if no_imagery else "NO_SEGMENTATION")
        )
        merged["segmentation_reason"] = (
            "Model segmentasi bangunan tervalidasi dan citra satelit layak pakai tersedia pada katalog nasional, "
            "namun inferensi mask bangunan belum dijalankan untuk ADM4 ini. Inventaris footprint Microsoft "
            "ditampilkan sebagai referensi keberadaan bangunan, bukan hasil segmentasi."
            if usable
            else (
                "Tidak ada citra optik layak pakai (bebas awan) untuk ADM4 ini."
                if no_imagery
                else "Belum ada inferensi segmentasi bangunan untuk ADM4 ini."
            )
        )
        merged["segmentation_model"] = "xbd_building_experiment (compact_unet_6ch)"
        merged["segmentation_model_validated"] = bool((report.get("criteria") or {}).get("eligible_for_promotion"))
        merged["segmentation_task"] = "building_segmentation"
        merged["segmentation_model_test"] = test_metrics
        if national_record:
            merged["segmentation_imagery"] = national_record.get("image_source")
            merged["segmentation_source_mix"] = national_record.get("source_mix")
            merged["segmentation_resolutions_m"] = national_record.get("resolutions_m")
            merged["segmentation_best_cloud_cover"] = national_record.get("best_cloud_cover")
            merged["segmentation_scenes_found"] = national_record.get("scenes_found")
    return merged


_MASK_KINDS = {
    "building": "mask_path",
    "overlay": "overlay_path",
    "geojson": "geojson_path",
}


def mask_file(code: str, task: str = "building") -> Path | None:
    """Absolute path of a stored mask, overlay or GeoJSON, or None. Never invents one."""
    key = _MASK_KINDS.get(task)
    if key is None:
        return None
    record = _building_prediction(code)
    if not record or record.get("status") != "PREDICTION_AVAILABLE":
        return None
    relative = record.get(key)
    if not relative:
        return None
    candidate = BACKEND_ROOT.parent / relative
    return candidate if candidate.exists() else None


def _national_index() -> dict[str, Any]:
    """The national record summary, loaded once per process (small file)."""
    global _NATIONAL_INDEX
    if _NATIONAL_INDEX is None:
        _NATIONAL_INDEX = _load_json(NATIONAL_INDEX)
    return _NATIONAL_INDEX


_NATIONAL_INDEX: dict[str, Any] | None = None


def _national_record(code: str) -> dict[str, Any] | None:
    """Return one ADM4 summary, using detailed JSONL only when offsets are cached."""
    global _NATIONAL_OFFSETS
    index = _national_index()
    summary = (index.get("records") or {}).get(code)
    if not summary:
        return None
    if _NATIONAL_OFFSETS is None:
        cache = NATIONAL_RECORDS.with_suffix(".offsets.json")
        offsets: dict[str, int] = {}
        if cache.exists():
            try:
                stored = json.loads(cache.read_text(encoding="utf-8"))
                if (
                    NATIONAL_RECORDS.exists()
                    and stored.get("size") == NATIONAL_RECORDS.stat().st_size
                ):
                    offsets = stored.get("offsets") or {}
            except (OSError, TypeError, ValueError):
                offsets = {}
        _NATIONAL_OFFSETS = offsets
    position = _NATIONAL_OFFSETS.get(code)
    if position is None:
        return dict(summary)
    try:
        with NATIONAL_RECORDS.open("rb") as handle:
            handle.seek(position)
            return json.loads(handle.readline())
    except (OSError, TypeError, ValueError):
        return dict(summary)


_NATIONAL_OFFSETS: dict[str, int] | None = None


def _national_block(record: Mapping[str, Any]) -> dict[str, Any]:
    """One ADM4's own national segmentation record, rendered as a CNN block."""
    status = record.get("segmentation_status") or "NO_VALID_IMAGERY"
    scenes = record.get("scenes") or []
    validity = (_national_index().get("model_validity") or {})
    return {
        "status": status,
        "reason": record.get("reason") or "",
        "identity": {
            "desa": record.get("adm4_name"),
            "kecamatan": record.get("adm3_name"),
            "kabupaten": record.get("adm2_name"),
            "provinsi": record.get("adm1_name"),
        },
        "model_name": record.get("model_name"),
        "model_hash": record.get("model_hash"),
        "model_validated": record.get("model_validated", False),
        "model_verdict": record.get("model_verdict"),
        "task_type": record.get("task_type"),
        "image_source": record.get("image_source"),
        "reference_source": record.get("image_source"),
        "imagery_usability": record.get("imagery_usability"),
        "best_cloud_cover": record.get("best_cloud_cover"),
        "scenes_found": record.get("scenes_found"),
        "source_mix": record.get("source_mix"),
        "resolutions_m": record.get("resolutions_m"),
        "input_compatibility": record.get("input_compatibility"),
        "pair_status": record.get("pair_status"),
        "acquisition_date": record.get("acquisition_date"),
        "dataset_split": None,
        "scenes": [s.get("scene_id") for s in scenes if s.get("scene_id")],
        "scene_details": [
            {
                "scene_id": s.get("scene_id"),
                "acquisition_date": s.get("acquisition_date"),
                "platform": s.get("platform"),
                "mgrs_tile": s.get("mgrs_tile"),
                "collection": s.get("collection"),
                "image_source": s.get("image_source"),
                "cloud_cover": s.get("cloud_cover"),
                "image_resolution_m": s.get("image_resolution_m"),
                "crs": s.get("crs"),
            }
            for s in scenes
        ],
        "sample_count": len(scenes),
        "inference_status": record.get("inference_status"),
        "prediction_scenes": record.get("prediction_scenes"),
        "prediction": None,
        "pixel_count": record.get("prediction_pixel_count"),
        "probability_statistics": record.get("probability_statistics"),
        "predicted_area": record.get("predicted_area"),
        "georeference_status": record.get("georeference_status"),
        "ground_truth": {
            "status": record.get("ground_truth_status") or "GROUND_TRUTH_UNAVAILABLE",
            "label": record.get("ground_truth_label") or "BELUM ADA GROUND TRUTH",
            "accuracy": None,
        },
        "model_validation": {
            "status": record.get("model_verdict"),
            "input_invariance": validity.get("positional_variance_share"),
            "input_driven_share": validity.get("input_driven_variance_share"),
            "note": validity.get("explanation"),
        },
        "metrics": record.get("accuracy_metrics"),
    }


def _reference_block(entry: Mapping[str, Any], geo: Mapping[str, Any]) -> dict[str, Any]:
    scenes = entry.get("scenes") or []
    geo_status = _scene_geo_status(scenes, geo)
    m05 = (entry.get("metrics_by_threshold") or {}).get("0.5") or {}
    m09 = (entry.get("metrics_by_threshold") or {}).get("0.9") or {}
    reference_px = int(m05.get("reference_damaged_px") or 0)

    if geo_status != CNN_VALID:
        status, reason = CNN_UNVERIFIED, (
            "Georeferensi/ketertelusuran ADM4 untuk scene ini belum terverifikasi; "
            "metrik hanya dilaporkan pada tingkat scene, bukan desa."
        )
    elif reference_px == 0:
        status, reason = CNN_NO_DAMAGE, (
            "Tidak ada piksel kerusakan pada masker referensi di dalam poligon desa ini. "
            "Dice 0% di sini bukan kegagalan model, jadi tidak dilaporkan sebagai akurasi."
        )
    else:
        status, reason = CNN_VALID, ""

    return {
        "status": status,
        "reason": reason,
        "identity": {
            "desa": entry.get("desa"),
            "kecamatan": entry.get("kecamatan"),
            "kabupaten": entry.get("kabupaten"),
        },
        "model_name": entry.get("model_name"),
        "model_artifact": entry.get("model_artifact"),
        "reference_source": entry.get("reference_source"),
        "reference_semantics": entry.get("reference_semantics"),
        "reference_period": entry.get("reference_period"),
        "prediction_period": entry.get("prediction_period"),
        "dataset_split": entry.get("dataset_split") or _reference_split(),
        "scenes": scenes,
        "sample_count": entry.get("sample_count"),
        "pixel_count": entry.get("pixel_count"),
        "reference_damaged_px": reference_px,
        "predicted_damaged_px": m05.get("predicted_damaged_px"),
        "grid_pixel_area_m2": m05.get("grid_pixel_area_m2"),
        "georeference_status": "SPATIAL_MAPPING_VERIFIED" if geo_status == CNN_VALID else geo_status,
        "ground_truth": {
            "status": "REFERENCE_MASK_AVAILABLE" if reference_px else "NO_REFERENCE_DAMAGE",
            "accuracy": None,
        },
        "prediction": {
            "status": "PREDICTION_ONLY" if status != CNN_VALID else "PREDICTION_WITH_REFERENCE",
            "predicted_damage_px": m05.get("predicted_damaged_px"),
            "note": "Hasil segmentasi artefak pada scene ini; bukan akurasi.",
        },
        "metrics": None if status != CNN_VALID else {
            "t0_5": m05,
            "t0_9": m09,
            "threshold_kind": {"0.5": "production_inference_threshold", "0.9": "validation_selected_threshold"},
        },
    }


def _batch_block(code: str) -> dict[str, Any]:
    """Representation of the batch artifact for one ADM4, or its absence."""
    document = _batch_document()
    matched = list((document.get("adm4_index") or {}).get(code) or [])
    if not matched:
        return {
            "status": CNN_NO_VALID_SCENE,
            "reason": "Belum ada citra xBD yang mencakup wilayah ADM4 ini.",
            "reference_source": "xBD Indonesia (training/images)",
            "dataset_split": document.get("dataset_split") or "training_split",
            "model_name": document.get("model_name"),
            "model_artifact": document.get("model_artifact"),
            "scenes": [],
            "sample_count": 0,
            "prediction": None,
            "ground_truth": {"status": CNN_GT_UNAVAILABLE, "accuracy": None},
            "metrics": None,
        }

    scenes = sorted(matched, key=lambda row: row.get("scene_id") or "")
    stats = [row.get("probability_statistics") or {} for row in scenes]
    splits = [row.get("dataset_split") or "training_split" for row in scenes]
    has_test = any(value == "test_split" for value in splits)
    counts = [row.get("prediction_pixel_count") or {} for row in scenes]
    total_pixels = sum(int(row.get("total_pixels") or 0) for row in scenes)
    diagnostic = document.get("diagnostic") or {}
    invariant = diagnostic.get("input_invariance") == "INVARIANT"
    georef = sorted({row.get("georeference_status") for row in scenes})
    georef_verified = all(status == "VERIFIED_WGS84" for status in georef)

    split_note = (
        "semua scene berasal dari training split"
        if not has_test
        else f"{sum(1 for v in splits if v == 'test_split')} scene dari test split, "
        f"{sum(1 for v in splits if v != 'test_split')} dari training split"
    )
    reason = (
        "Prediksi aktual ResNet50-UNet tersedia untuk scene yang beririsan dengan ADM4 ini "
        f"({split_note}). Akurasi tidak dihitung pada halaman ini; metrik hanya dilaporkan "
        "bila masker referensi dan split independen tersedia."
    )
    if invariant:
        reason += (
            " Diagnostik: keluaran jaringan tidak berubah terhadap citra masukan "
            "(Dice mask-vs-input-nol = 1,0), sehingga mask ini belum dapat ditafsirkan "
            "sebagai kerusakan bangunan."
        )

    return {
        "status": CNN_PREDICTION,
        "reason": reason,
        "in_sample": any(value != "test_split" for value in splits),
        "reference_source": "xBD Indonesia (palu-tsunami) — citra training/images",
        "dataset_split": (
            "training_split" if not has_test else ("mixed" if any(v == "training_split" for v in splits) else "test_split")
        ),
        "scene_splits": {row.get("scene_id"): row.get("dataset_split") for row in scenes},
        "in_sample_scene_count": sum(1 for value in splits if value != "test_split"),
        "test_split_scene_count": sum(1 for value in splits if value == "test_split"),
        "model_name": document.get("model_name"),
        "model_hash": document.get("model_hash"),
        "model_artifact": document.get("model_artifact"),
        "threshold": document.get("threshold"),
        "scenes": [row.get("scene_id") for row in scenes],
        "sample_count": len(scenes),
        "total_pixels": total_pixels,
        "pixel_count": sum(int(count.get("t_05") or 0) for count in counts),
        "pixel_count_by_threshold": {
            key: sum(int(count.get(key) or 0) for count in counts)
            for key in ("t_02", "t_05", "t_09")
        },
        "probability_statistics": {
            "min": min(s.get("min") for s in stats if s.get("min") is not None),
            "max": max(s.get("max") for s in stats if s.get("max") is not None),
            "mean": sum(float(s.get("mean") or 0.0) for s in stats) / len(stats),
            "median": sum(float(s.get("median") or 0.0) for s in stats) / len(stats),
            "std": sum(float(s.get("std") or 0.0) for s in stats) / len(stats),
        },
        "per_scene": [
            {
                "scene_id": row.get("scene_id"),
                "probability_statistics": row.get("probability_statistics"),
                "prediction_pixel_count": row.get("prediction_pixel_count"),
                "prediction_mask_path": row.get("prediction_mask_path"),
                "georeference_status": row.get("georeference_status"),
                "dataset_split": row.get("dataset_split"),
                "inference_sec": row.get("inference_sec"),
                "inference_timestamp": row.get("inference_timestamp"),
            }
            for row in scenes
        ],
        "georeference_status": "VERIFIED_WGS84" if georef_verified else CNN_UNVERIFIED,
        "diagnostic": {
            "input_invariance": diagnostic.get("input_invariance"),
            "note": diagnostic.get("note"),
        },
        "prediction": {
            "status": CNN_IN_SAMPLE,
            "predicted_damage_px": sum(int(count.get("t_05") or 0) for count in counts),
            "note": (
                "In-sample (training split) dan tidak input-dependent: angka ini adalah "
                "keluaran mentah model, bukan estimasi kerusakan tervalidasi."
            ),
        },
        "ground_truth": {"status": CNN_GT_UNAVAILABLE, "accuracy": None},
        "metrics": None,
    }


def _sadd_village(store: Any, code: str) -> dict[str, Any]:
    from integration import needs_view

    view = needs_view.village_needs(store, code)
    local = view.get("local") or {}
    fallback = view.get("fallback") or {}

    def summarise(items: list[dict[str, Any]]) -> dict[str, Any]:
        catalog: dict[str, dict[str, Any]] = {}
        for item in items:
            key = item.get("category_code") or ""
            if not key:
                continue
            slot = catalog.setdefault(key, {
                "category_code": key,
                "item_label": item.get("item_label") or "",
                "unit": item.get("item_unit") or item.get("calc_unit") or "",
                "sections": set(),
                "subgroups": set(),
                "horizons": set(),
                "levels": set(),
            })
            slot["sections"].add(item.get("section") or "")
            slot["subgroups"].add(item.get("subgroup_code") or "")
            slot["horizons"].add(item.get("horizon") or "")
            slot["levels"].add(item.get("level") or "")
        rows = []
        for key in sorted(catalog):
            slot = catalog[key]
            rows.append({
                "category_code": slot["category_code"],
                "item_label": slot["item_label"],
                "unit": slot["unit"],
                "sections": sorted(s for s in slot["sections"] if s),
                "subgroups": sorted(s for s in slot["subgroups"] if s),
                "horizons": sorted(h for h in slot["horizons"] if h),
                "levels": sorted(lv for lv in slot["levels"] if lv),
            })
        return {"categories": rows, "categories_total": len(rows), "rows_total": len(items)}

    if local.get("items"):
        summary = summarise(local["items"])
        return {
            "status": SADD_LOCAL,
            "reason": "",
            "level": view.get("level") or "",
            "origin_code": code,
            "origin_name": local.get("desa") or "",
            "as_village_need": True,
            "note": "Baris terbit untuk kode ADM4 desa ini.",
            "provenance": local.get("provenance") or {},
            **summary,
        }
    if fallback.get("items"):
        summary = summarise(fallback["items"])
        return {
            "status": SADD_FALLBACK,
            "reason": (
                "Tidak ada baris SADD terbit untuk desa ini; ditampilkan level induk "
                "terdekat sebagai rujukan, bukan kebutuhan aktual desa."
            ),
            "level": fallback.get("level") or "",
            "level_label": fallback.get("level_label") or "",
            "origin_code": fallback.get("attributed_to") or "",
            "origin_name": fallback.get("origin_name") or "",
            "as_village_need": False,
            "note": fallback.get("note") or "",
            "provenance": fallback.get("provenance") or {},
            **summary,
        }
    return {
        "status": SADD_NONE,
        "reason": "Tidak ada baris SADD terbit untuk desa ini maupun level induknya.",
        "level": "",
        "origin_code": "",
        "origin_name": "",
        "as_village_need": False,
        "categories": [],
        "categories_total": 0,
        "rows_total": 0,
    }


def _r2(actual: list[float], predicted: list[float]) -> float | None:
    """R2 for a unit group, or ``None`` when it is not defined.

    Fewer than three pairs, or actual values with no variance, makes R2
    meaningless; returning ``None`` keeps that distinct from a real 0.
    """
    if len(actual) < 3 or len(actual) != len(predicted):
        return None
    mean = sum(actual) / len(actual)
    total = sum((value - mean) ** 2 for value in actual)
    if total <= 0:
        return None
    residual = sum((value - pred) ** 2 for value, pred in zip(actual, predicted))
    return round(1 - residual / total, 4)


def _dnn_block(allocation: Mapping[str, Any]) -> dict[str, Any]:
    """Model prediction vs SADD_REFERENCE, only for identical target identities."""
    model = allocation.get("model") or {}
    items = list(allocation.get("items") or [])
    fallback_items = list((allocation.get("fallback") or {}).get("items") or [])
    target_predictions: dict[str, dict[str, Any]] = {}
    for item in items:
        prediction = item.get("prediction")
        if isinstance(prediction, Mapping) and prediction.get("target_id"):
            target_predictions.setdefault(str(prediction["target_id"]), dict(prediction))
        for field in ("prediction_estimasi", "prediction_data_real"):
            prediction = item.get(field)
            if isinstance(prediction, Mapping) and prediction.get("target_id"):
                target_predictions.setdefault(str(prediction["target_id"]), dict(prediction))
    if not target_predictions:
        source_preds = list(allocation.get("catalog_predictions") or [])
        if not source_preds:
            source_preds = [
                row.get("village_prediction") or {}
                for row in fallback_items
                if isinstance(row.get("village_prediction"), Mapping)
            ]
        for prediction in source_preds:
            target_id = prediction.get("target_id")
            if target_id:
                target_predictions.setdefault(str(target_id), dict(prediction))

    active_targets = set(model.get("output_item_codes") or [])
    for target_id, prediction in target_predictions.items():
        prediction.setdefault(
            "model_supported",
            target_id in active_targets or prediction.get("status") == "available",
        )

    zero_predictions_count = 0
    pairs: list[dict[str, Any]] = []
    by_unit: dict[str, dict[str, Any]] = {}
    for item in items:
        prediction = item.get("prediction_estimasi") or item.get("prediction") or {}
        if prediction.get("status") != "available":
            continue
        estimasi = item.get("estimasi") or {}
        observed = estimasi.get("value")
        predicted = prediction.get("predicted_quantity")
        if (
            not isinstance(observed, (int, float))
            or isinstance(observed, bool)
            or not math.isfinite(float(observed))
            or not isinstance(predicted, (int, float))
            or isinstance(predicted, bool)
            or not math.isfinite(float(predicted))
        ):
            continue
        identity = item.get("identity") or {}
        target_id = _target_id(identity, str(estimasi.get("section") or "estimasi"))
        estimate_unit = str(
            estimasi.get("item_unit") or estimasi.get("calc_unit") or estimasi.get("unit") or ""
        ).strip().lower()
        if (
            prediction.get("target_id") != target_id
            or prediction.get("model_supported") is not True
            or estimate_unit != str(prediction.get("unit") or "").strip().lower()
            or estimasi.get("status") != "available"
        ):
            continue
        unit = str(prediction.get("unit") or "").lower()
        alone = abs(float(predicted) - float(observed))
        signed = float(predicted) - float(observed)
        bucket = by_unit.setdefault(
            unit,
            {"unit": unit, "n": 0, "abs_error_sum": 0.0, "sq_error_sum": 0.0,
             "signed_sum": 0.0, "zero_preds": 0, "actuals": [], "predictions": [], "rows": []},
        )
        bucket["n"] += 1
        bucket["abs_error_sum"] += alone
        bucket["sq_error_sum"] += signed * signed
        bucket["signed_sum"] += signed
        bucket["actuals"].append(float(observed))
        bucket["predictions"].append(float(predicted))
        if float(predicted) == 0:
            bucket["zero_preds"] += 1
        bucket["rows"].append({
            "target_id": target_id,
            "category_code": identity.get("item_code"),
            "subgroup_code": identity.get("subgroup_code"),
            "section": estimasi.get("section") or "estimasi",
            "horizon": identity.get("horizon"),
            "sadd_reference": observed,
            "prediction": predicted,
            "abs_error": round(alone, 4),
            "signed_error": round(signed, 4),
        })
        pairs.append({"target_id": target_id, "item": identity.get("item_code"), "unit": unit})

    catalog_preview: list[dict[str, Any]] = []
    for target_id, pred in target_predictions.items():
        pcat = pred.get("prediction_category") or ""
        if pred.get("status") == "available" and pred.get("model_supported") is True and float(
            pred.get("predicted_quantity") or 0.0
        ) == 0.0:
            zero_predictions_count += 1
        catalog_preview.append({
            "target_id": target_id,
            "item_code": pred.get("item_code") or "",
            "item_name": pred.get("item_name") or "",
            "subgroup_code": pred.get("subgroup_code") or "",
            "section": pred.get("section") or "",
            "horizon": pred.get("horizon") or "",
            "unit": pred.get("unit") or "",
            "predicted_quantity": (
                pred.get("predicted_quantity")
                if pred.get("status") == "available" and pred.get("model_supported")
                else None
            ),
            "status": pred.get("status") or "prediction_unavailable",
            "prediction_category": pcat,
            "model_supported": pred.get("model_supported") is True,
            "reason": pred.get("reason") or "",
        })

    catalog_preview.sort(
        key=lambda row: (
            0 if row.get("status") == "available" else 1,
            -(abs(float(row["predicted_quantity"])) if row.get("predicted_quantity") is not None else -1.0),
            row.get("item_code") or "",
        )
    )
    target_catalog_count = len(target_predictions)
    supported_targets = sum(
        1 for row in target_predictions.values() if row.get("model_supported") is True
    )
    predictions = sum(
        1
        for row in target_predictions.values()
        if row.get("status") == "available" and row.get("model_supported") is True
    )
    unsupported_targets = target_catalog_count - supported_targets

    groups = []
    for unit, bucket in sorted(by_unit.items()):
        groups.append({
            "unit": unit,
            "n": bucket["n"],
            "mae": round(bucket["abs_error_sum"] / bucket["n"], 4),
            "rmse": round(math.sqrt(bucket["sq_error_sum"] / bucket["n"]), 4),
            "bias": round(bucket["signed_sum"] / bucket["n"], 4),
            # R2 only where the actual values vary; otherwise undefined, not 0.
            "r2": _r2(bucket["actuals"], bucket["predictions"]),
            "zero_prediction_share": round(bucket["zero_preds"] / bucket["n"] * 100, 2),
            "rows": bucket["rows"][:12],
            "rows_total": len(bucket["rows"]),
        })

    if not items and predictions > 0:
        status, reason = "PREDICTION_ONLY", (
            "Prediksi model DNN dihitung untuk katalog target SADD menggunakan fitur lokal "
            "desa ini. Belum ada baris SADD tingkat desa (ADM4) sebagai pembanding, sehingga "
            "metrik error/residual tingkat desa tidak dihitung dan rujukan induk tidak dipakai "
            "sebagai kebutuhan aktual desa."
        )
    elif not items and supported_targets:
        status, reason = DNN_INPUT_MISSING, (
            "Target model aktif tersedia, tetapi fitur lokal desa tidak lengkap atau "
            "inferensi tidak menghasilkan nilai; lihat alasan per target pada katalog."
        )
    elif not items:
        status, reason = DNN_NO_LOCAL, (
            "Tidak ada baris SADD tingkat desa untuk kode ADM4 ini dan keluaran prediksi model "
            "untuk fitur desa ini tidak tersedia; lihat alasan fitur pada Detail Alokasi."
        )
    elif not predictions and any(
        (item.get("prediction") or {}).get("prediction_category") == "input_belum_tersedia"
        for item in items
    ):
        status, reason = DNN_INPUT_MISSING, (
            "Fitur population yang dipakai registry belum tersedia secara lokal; "
            "tidak ada nilai yang diganti nol."
        )
    elif not model.get("ready") and not predictions:
        status, reason = DNN_NO_MODEL, model.get("reason") or "Artefak DNN tidak dapat dimuat."
    elif not predictions:
        status, reason = DNN_NO_MATCH, (
            "Tidak ada prediksi yang didukung pada target katalog desa ini; lihat alasan "
            "target yang tidak didukung dan fitur yang belum tersedia."
        )
    elif not groups:
        status, reason = DNN_NO_MATCH, (
            "Prediksi model ada, tetapi tidak ada baris SADD dengan kategori, subgroup, "
            "section, horizon dan satuan yang identik untuk dibandingkan."
        )
    else:
        status, reason = DNN_COMPARED, ""

    return {
        "status": status,
        "reason": reason,
        "model": {
            "model_id": model.get("model_id"),
            "model_version": model.get("model_version"),
            "artifact": model.get("artifact"),
            "input_dim": model.get("input_dim"),
            "active_targets_count": model.get("active_targets_count"),
            "output_item_codes": model.get("output_item_codes") or [],
        },
        "target_catalog_source": allocation.get("target_catalog_source") or ("adm4_sadd" if items else "unavailable"),
        "target_catalog_count": target_catalog_count,
        "supported_targets_count": supported_targets,
        "unsupported_targets_count": unsupported_targets,
        "comparison_status": DNN_NO_LOCAL if not items else status,
        "catalog_preview": catalog_preview,
        "reference_label": "SADD_REFERENCE",
        "reference_scope": (
            "SADD 'estimasi' adalah keluaran kalkulator, bukan ground truth. Perbandingan ini "
            "mengukur kesesuaian dua estimasi pada identitas target yang sama, bukan akurasi."
        ),
        "predictions_available": predictions,
        "valid_evaluation_pairs": len(pairs),
        "informative_predictions_count": max(0, predictions - zero_predictions_count),
        "zero_predictions_count": zero_predictions_count,
        # Enough per-village provenance to explain a zero without opening the
        # allocation document: the vector fed, what was measured, what the
        # artefact was trained on as a constant.
        "inputs": first_inputs(allocation),
        "inputs_basis": allocation.get("inputs_basis") or {},
        "feature_gaps": allocation.get("inputs_reason") or "",
        "comparison_groups": groups,
        "comparison_pairs": len(pairs),
        "unit_scope": "Error dihitung per satuan; satuan berbeda tidak digabung.",
        "reference_kind": "SADD_ESTIMATE",
        "ground_truth": "UNAVAILABLE",
    }


def first_inputs(allocation: Mapping[str, Any]) -> dict[str, Any] | None:
    """The feature vector and provenance of the first predicted row, or ``None``.

    Every row of a village shares one vector (the artefact is evaluated once per
    village), so the first row is representative, not a sample.
    """
    candidates = [
        item.get("prediction")
        for item in (allocation.get("items") or [])
    ] + [
        row
        for row in (allocation.get("catalog_predictions") or [])
    ] + [
        item.get("village_prediction") or item.get("prediction")
        for item in ((allocation.get("fallback") or {}).get("items") or [])
    ]
    for prediction in candidates:
        if not isinstance(prediction, Mapping):
            continue
        if isinstance(prediction.get("model_features"), Mapping):
            return dict(prediction["model_features"])
        if prediction.get("inputs") or prediction.get("inputs_order") or prediction.get("inputs_measured"):
            return {
                "vector": prediction.get("inputs") or {},
                "order": prediction.get("inputs_order") or [],
                "measured": prediction.get("inputs_measured") or {},
                "training_constant": prediction.get("inputs_constant") or {},
                "missing_features": prediction.get("missing_features") or [],
                "inputs_status": prediction.get("inputs_status") or "",
                "basis": allocation.get("inputs_basis") or {},
                "raw_output": prediction.get("raw_predicted_quantity"),
                "clamped": prediction.get("output_clamp"),
            }
    return None


def _boundary_identity(code: str) -> dict[str, Any]:
    """Village name and hierarchy from the ADM4 boundary file, when no allocation row exists."""
    global _IDENTITY_CACHE
    if _IDENTITY_CACHE is None:
        try:
            import geopandas as gpd

            frame = gpd.read_parquet(BACKEND_ROOT / "data" / "batas_desa" / "IDN_Final_WGS84.parquet")
            _IDENTITY_CACHE = {
                str(row.ADM4_PCODE): {
                    "desa": row.ADM4_EN,
                    "kecamatan": row.ADM3_EN,
                    "kabupaten": row.ADM2_EN,
                    "provinsi": row.ADM1_EN,
                }
                for row in frame.itertuples()
            }
        except Exception:
            _IDENTITY_CACHE = {}
    return _IDENTITY_CACHE.get(code) or {}


_IDENTITY_CACHE: dict[str, dict[str, Any]] | None = None


def allocation_lookup(batch_row: Mapping[str, Any] | None) -> dict[tuple[str, str, str, str, str], dict[str, Any]] | None:
    """Turn one batch DNN record into the allocation's per-target lookup.

    ``build_allocation`` reads ``lookup`` instead of calling the model. Target
    ids retain all five identity fields; incomplete, constant-filled, stale
    version, or otherwise mismatched batch features are never accepted.
    """
    if not batch_row or batch_row.get("status") != "PREDICTION_AVAILABLE":
        return None
    predictions = batch_row.get("predictions") or {}
    features = batch_row.get("features") or {}
    measured = features.get("measured") or {}
    vector = features.get("vector") or []
    order = features.get("order") or []
    from integration.dynamic_dnn.model_registry import DynamicModelRegistry

    active = DynamicModelRegistry(BACKEND_ROOT / "integration_store" / "model_registry").active_record()
    if active is None or not active.promoted or batch_row.get("model_version") != active.version:
        return None
    # ModelVersionRecord does not persist a feature contract. Per-target
    # ``feature_names`` in target_registry.json cannot be read from the model
    # version record and do not describe the complete model input vector.
    # Without a version-level contract this precomputed batch cannot be
    # validated safely, so reject it and let build_allocation use live
    # per-village Dynamic DNN inference.
    required_features = tuple(getattr(active, "feature_names", ()) or ())
    if not required_features or len(set(required_features)) != len(required_features):
        return None
    if (
        len(order) != len(required_features)
        or tuple(order) != required_features
        or len(vector) != len(required_features)
        or any(
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not math.isfinite(float(value))
            or float(value) < 0
            for value in vector
        )
        or any(
            not isinstance(measured.get(name), (int, float))
            or isinstance(measured.get(name), bool)
            or not math.isfinite(float(measured[name]))
            or float(measured[name]) < 0
            for name in required_features
        )
        or any(name != "population" for name in required_features)
    ):
        return None

    out: dict[tuple[str, str, str, str, str], dict[str, Any]] = {}
    catalog_target_ids = set(batch_row.get("catalog_target_ids") or [])
    for target, value in predictions.items():
        parts = str(target).split("::")
        if (
            len(parts) != 5
            or target not in catalog_target_ids
            or target not in active.supported_targets
            or not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not math.isfinite(float(value))
        ):
            continue
        item, subgroup, section, unit, period = parts
        out[(item, subgroup, section, unit.strip().lower(), period)] = {
            "admin_code": batch_row.get("adm4_code"),
            "item_code": item,
            "item_name": "",
            "recipient_group": "",
            "subgroup_code": subgroup,
            "section": section,
            "unit": unit,
            "horizon": period,
            "predicted_quantity": float(value),
            "raw_predicted_quantity": float(value),
            "target_id": str(target),
            "model_supported": True,
            "status": "available",
            "reason": "",
            "prediction_category": "prediction_available",
            "conversion_rule": "batch_multi_output_regression",
            "model_id": "DNN",
            "model_version": batch_row.get("model_version"),
            "prediction_timestamp": batch_row.get("generated_at") or "",
            "scenario": {},
            "inputs": dict(zip(order, vector)),
            "inputs_order": order,
            "inputs_measured": measured,
            "inputs_constant": features.get("constant") or {},
            "missing_features": [name for name in order if measured.get(name) is None],
            "inputs_status": (
                "complete"
            ),
            "is_zero_output": float(value) == 0.0,
            "zero_reason": (
                "Keluaran head model aktif bernilai 0 pada target ini."
                if float(value) == 0.0
                else ""
            ),
            "source_data_provenance": {},
            "category": "model_prediction",
            "precomputed": True,
        }
    return out


def _target_id(identity: Mapping[str, Any], section: str) -> str:
    return "::".join(
        (
            str(identity.get("item_code") or "").strip().lower(),
            str(identity.get("subgroup_code") or "").strip().lower(),
            str(section or "").strip().lower(),
            str(identity.get("unit") or "").strip().lower(),
            str(identity.get("period") or identity.get("horizon") or "").strip().lower(),
        )
    )


def _pair(
    value: Any, prediction: Any, unit: str, target_id: str
) -> dict[str, Any] | None:
    """One residual, only where both sides are published model output/value."""
    if prediction is None or prediction.get("status") != "available":
        return None
    if prediction.get("target_id") != target_id:
        return None
    if prediction.get("model_supported") is not True:
        return None
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not math.isfinite(float(value))
    ):
        return None
    predicted = prediction.get("predicted_quantity")
    if (
        not isinstance(predicted, (int, float))
        or isinstance(predicted, bool)
        or not math.isfinite(float(predicted))
    ):
        return None
    predicted_unit = str(prediction.get("unit") or "").strip().lower()
    if unit.strip().lower() != predicted_unit:
        return None
    observed = float(value)
    difference = float(predicted) - observed
    return {
        "observed": observed,
        "prediction": float(predicted),
        "difference": round(difference, 4),
        "abs_error": round(abs(difference), 4),
        "relative_pct": (
            round(abs(difference) / abs(observed) * 100, 2) if observed else None
        ),
    }


def targets_block(allocation: Mapping[str, Any]) -> dict[str, Any]:
    """One row per published target — (category, subgroup, section, horizon, unit).

    A row's ``prediction`` is the model head of its *own* section; the two
    sections are never collapsed into one number. Rows with no prediction or no
    published value say so and are excluded from every residual.
    """
    rows: list[dict[str, Any]] = []
    for item in allocation.get("items") or []:
        identity = item.get("identity") or {}
        period = item.get("period") or {}
        unit = str(identity.get("unit") or "").lower()
        for slug, published, marker in (
            ("estimasi", item.get("estimasi"), "prediction_estimasi"),
            ("bencana", item.get("data_real"), "prediction_data_real"),
        ):
            if not published:
                continue
            section = str(published.get("section") or slug)
            prediction = item.get(marker)
            if prediction is None and slug == "estimasi":
                prediction = item.get("prediction")
            rows.append(
                {
                    "target_id": _target_id(identity, section),
                    "item_code": identity.get("item_code"),
                    "item_name": identity.get("item_name") or published.get("item_label"),
                    "subgroup_code": identity.get("subgroup_code"),
                    "subgroup_label": identity.get("recipient_group"),
                    "section": section,
                    "period": period,
                    "unit": unit,
                    "published_value": published.get("value"),
                    "published_status": published.get("status"),
                    "prediction": prediction,
                    "residual": _pair(
                        published.get("value")
                        if published.get("status") == "available"
                        else None,
                        prediction,
                        unit,
                        _target_id(identity, section),
                    ),
                }
            )
    fallback_items = (allocation.get("fallback") or {}).get("items") or []
    fallback_scope = (allocation.get("fallback") or {}).get("level") or ""
    fallback_rows: list[dict[str, Any]] = []
    for row in fallback_items:
        section = str(row.get("section") or "")
        identity = {
            "item_code": row.get("category_code"),
            "subgroup_code": row.get("subgroup_code"),
            "unit": row.get("item_unit") or row.get("calc_unit") or "",
            "horizon": row.get("horizon"),
        }
        fallback_rows.append(
            {
                "target_id": _target_id(identity, section),
                "item_code": identity["item_code"],
                "item_name": row.get("item_label"),
                "subgroup_code": identity["subgroup_code"],
                "subgroup_label": row.get("subgroup_label"),
                "section": section,
                "period": {
                    "horizon": identity["horizon"],
                    "days": row.get("horizon_days"),
                    "label": row.get("horizon_label") or identity["horizon"],
                },
                "unit": str(identity["unit"]).lower(),
                "published_value": row.get("value"),
                "published_status": row.get("status"),
                "prediction": row.get("village_prediction"),
                "residual": None,
                "scope": fallback_scope,
                "note": "nilai tingkat induk, bukan kebutuhan desa",
            }
        )
    available = sum(1 for r in rows if (r.get("prediction") or {}).get("status") == "available")
    fallback_pred_available = sum(
        1 for r in fallback_rows if (r.get("prediction") or {}).get("status") == "available"
    )
    catalog_preds = list(allocation.get("catalog_predictions") or [])
    catalog_pred_available = sum(
        1 for r in catalog_preds if r.get("status") == "available"
    )
    residual_estimasi = [
        r for r in rows if r["section"] == "estimasi" and r.get("residual")
    ]
    residual_real = [
        r for r in rows if r["section"] != "estimasi" and r.get("residual")
    ]
    return {
        "rows": rows,
        "fallback_rows": fallback_rows,
        "summary": {
            "targets_total": len(rows),
            "targets_estimasi": sum(1 for r in rows if r["section"] == "estimasi"),
            "targets_data_real": sum(1 for r in rows if r["section"] != "estimasi"),
            "predictions_available": available,
            "predictions_unavailable": len(rows) - available,
            "residual_pairs_estimasi": len(residual_estimasi),
            "residual_pairs_data_real": len(residual_real),
            "fallback_rows": len(fallback_rows),
            "fallback_predictions_available": fallback_pred_available,
            "catalog_predictions_total": len(catalog_preds),
            "catalog_predictions_available": catalog_pred_available,
        },
        "identity_rule": "category_code + subgroup_code + section + unit + period (SADD horizon)",
    }


BNPB_ITEM_BY_CODE = {
    "beras_kg": "Beras (kg)",
    "air_minum": "Air Minum (liter)",
}


def bnpb_block(allocation: Mapping[str, Any], targets: Mapping[str, Any]) -> dict[str, Any]:
    """BNPB's per-household standard next to SADD, for comparable items only.

    The standard is ``LOGISTIK_PER_KK`` per *affected* household. Without an
    adopted affected-household count there is no standard quantity: zero would
    be a fabricated figure, so the row says ``unavailable`` with its reason.
    Percentage is computed against the standard quantity only, never against a
    prediction.
    """
    from config import LOGISTIK_PER_KK

    affected = (
        ((allocation.get("inputs_basis") or {}).get("affected_households") or {})
    )
    kk = affected.get("value")
    kk_reason = str(
        (affected.get("provenance") or {}).get("reason")
        or "affected households not published"
    )
    rows: list[dict[str, Any]] = []
    for row in targets.get("rows") or []:
        standard_key = BNPB_ITEM_BY_CODE.get(str(row.get("item_code") or ""))
        if standard_key is None:
            continue
        per_kk = float(LOGISTIK_PER_KK[standard_key])
        published = row.get("published_value")
        quantity = round(per_kk * float(kk), 4) if kk is not None else None
        rows.append(
            {
                "target_id": row.get("target_id"),
                "item_code": row.get("item_code"),
                "item_name": row.get("item_name"),
                "section": row.get("section"),
                "period": row.get("period"),
                "unit": row.get("unit"),
                "standard_label": standard_key,
                "standard_per_kk": per_kk,
                "affected_households": kk,
                "standard_quantity": quantity,
                "sadd_value": published,
                "dnn_prediction": (row.get("prediction") or {}).get("predicted_quantity"),
                "subgroup_code": row.get("subgroup_code"),
                "subgroup_label": row.get("subgroup_label"),
                "sadd_vs_standard_pct": (
                    round(float(published) / quantity * 100, 2)
                    if quantity and published is not None else None
                ),
                "status": "available" if quantity is not None else "unavailable",
                "reason": "" if quantity is not None else f"KK terdampak: {kk_reason}",
            }
        )
    return {
        "rows": rows,
        "basis": (
            "Standar BNPB per KK terdampak × jumlah KK terdampak. Persentase dihitung "
            "terhadap kuantitas standar, bukan terhadap prediksi; prediksi tidak pernah "
            "dipakai sebagai bukti akurasi."
        ),
        "mapped_items": sorted(BNPB_ITEM_BY_CODE),
        "unmapped_note": (
            "Komoditas tanpa padanan satuan/definisi di LOGISTIK_PER_KK tidak "
            "dibandingkan; lihat 'mapped_items'."
        ),
        "status": "available" if any(r["status"] == "available" for r in rows) else "unavailable",
    }


def residual_block(targets: Mapping[str, Any]) -> dict[str, Any]:
    """Signed deviation of each valid pair, per section and unit, never pooled."""
    def summarise(section_filter) -> list[dict[str, Any]]:
        by_unit: dict[str, dict[str, Any]] = {}
        for row in targets.get("rows") or []:
            if not section_filter(row):
                continue
            pair = row.get("residual")
            if not pair:
                continue
            bucket = by_unit.setdefault(
                row.get("unit") or "tanpa-satuan",
                {"unit": row.get("unit") or "", "n": 0, "abs_sum": 0.0, "signed_sum": 0.0, "rows": []},
            )
            bucket["n"] += 1
            bucket["abs_sum"] += pair["abs_error"]
            bucket["signed_sum"] += pair["difference"]
            bucket["rows"].append(
                {
                    "target_id": row.get("target_id"),
                    "item_code": row.get("item_code"),
                    "item_name": row.get("item_name"),
                    "horizon": (row.get("period") or {}).get("horizon"),
                    **pair,
                }
            )
        return [
            {
                "unit": bucket["unit"],
                "n": bucket["n"],
                "mean_abs_deviation": round(bucket["abs_sum"] / bucket["n"], 4),
                "mean_signed_deviation": round(bucket["signed_sum"] / bucket["n"], 4),
                "rows": bucket["rows"][:12],
                "rows_total": len(bucket["rows"]),
            }
            for _, bucket in sorted(by_unit.items())
        ]

    return {
        "formula": "residual = prediksi DNN − nilai SADD, pada target identik (kategori, subgroup, section, periode, satuan)",
        "estimasi": summarise(lambda row: row["section"] == "estimasi"),
        "data_real": summarise(lambda row: row["section"] != "estimasi"),
        "note": (
            "Residual terhadap 'estimasi' mengukur kesesuaian dua estimasi, bukan akurasi. "
            "Residual terhadap Data Real hanya dihitung bila pasangan nilainya terbit."
        ),
    }


def evaluate_region(store: Any, admin_code_value: Any) -> dict[str, Any]:
    """The complete evaluation document for one ADM4."""
    from integration import damage_eval, dnn_actual
    from services.region_allocation import build_allocation
    from services.region_prediction import admin_code as _canon

    code = _canon(admin_code_value)
    # The CNN artifact is only read for villages that appear in it; the file is
    # large, so it is cached by version rather than parsed per request.
    cnn_artifact = _cnn_artifact()
    geo = _geo_artifact()
    # A validated batch record can supply predictions. If the batch is absent
    # or stale, build_allocation uses the active per-target model directly; it
    # never falls back to the global fixed-output artifact.
    from integration.dnn_lookup import record as dnn_record

    batch_row = dnn_record(code)
    batch_lookup = allocation_lookup(batch_row)
    # Resolve the complete village SADD catalog against the active per-target
    # registry. A precomputed file contains only supported outputs and cannot
    # represent unavailable catalog targets, so it is audit metadata only.
    allocation = build_allocation(store, code)
    identity = allocation.get("identity") or _boundary_identity(code)
    sadd = _sadd_village(store, code)
    targets = targets_block(allocation)
    dnn = _dnn_block(allocation)
    dnn["batch_precomputed"] = batch_lookup is not None
    # Model output vs the operator-reported need, on identical identity only.
    # This is the only actual comparison available; SADD's own estimate is a
    # different reference and stays in its own block.
    dnn["reported_reference"] = dnn_actual.evaluate_block(
        allocation.get("dynamic_evaluation_items") or [],
        reference_scope="adm4",
    )
    # The village DNN evaluation shown by the API is the dynamic, full-identity
    # comparison against local reported need. Keep the estimate agreement block
    # available as model diagnostics, but never expose it as village accuracy.
    reported = dnn["reported_reference"]
    fallback = allocation.get("fallback") or {}
    if allocation.get("status") == "no_records" and fallback:
        reported["target_catalog_source"] = "nearest_parent_catalog_for_target_ids_only"
        reported["target_catalog_origin"] = fallback.get("attributed_to") or ""
        reported["target_catalog_note"] = (
            f"Target mengikuti katalog {fallback.get('origin_name') or fallback.get('level_label') or 'wilayah induk'} "
            f"({fallback.get('attributed_to') or 'kode tidak tersedia'}). Data Real induk, jika ada, "
            "ditampilkan sebagai referensi terpisah dan bukan ground truth desa."
        )
    dnn["model_prediction_status"] = dnn.get("status")
    dnn["status"] = reported.get("status")
    dnn["reason"] = reported.get("reason")
    dnn["comparison_status"] = reported.get("status")
    dnn["village_evaluation"] = reported
    dnn["evaluation_source"] = "dynamic_dnn_per_village_sadd_catalog"
    dnn["target_catalog_count"] = reported.get("catalog_targets", 0)
    dnn["predictions_available"] = reported.get("predictions_available", 0)
    dnn["valid_evaluation_pairs"] = reported.get("comparison_pairs", 0)
    dnn["comparison_pairs"] = reported.get("comparison_pairs", 0)
    dnn["comparison_groups"] = reported.get("groups", [])
    dnn["reference_kind"] = reported.get("reference_kind")
    dnn["reference_label"] = reported.get("reference_label")
    dnn["ground_truth"] = reported.get("ground_truth")
    cnn = cnn_block(code, cnn_artifact, geo)
    damage = damage_eval.village_block(code)
    # Pre-computed batch prediction: one byte-seek, never a model run inside a
    # request. The batch is accepted only when its active version, full target
    # identity, and measured feature vector match the allocation contract.
    from integration.coverage_lookup import record as coverage_record
    from integration.dnn_lookup import record as dnn_record, summary as dnn_summary

    coverage = coverage_record(code) or {}
    national_rec = _national_record(code)
    if damage.get("status") == "NO_VERIFIED_PAIR" and national_rec:
        damage["imagery_context"] = {
            "imagery_usability": national_rec.get("imagery_usability"),
            "source_mix": national_rec.get("source_mix") or [],
            "resolutions_m": national_rec.get("resolutions_m") or [],
            "best_cloud_cover": national_rec.get("best_cloud_cover"),
            "scenes_found": national_rec.get("scenes_found"),
            "single_epoch_only": True,
            "note": (
                "Katalog nasional menyediakan citra optik single-epoch (Sentinel-2 10 m / Landsat 30 m), "
                "bukan pasangan pre/post resolusi tinggi untuk deteksi kerusakan bangunan individual."
            ),
        }
    building = _merge_building(_building_inventory(code), _building_prediction(code), national_rec)
    from services.satellite_evaluation import evaluate_satellite_evidence

    satellite_evidence = evaluate_satellite_evidence(code, query_live=False)
    if batch_lookup is not None:
        dnn["batch"] = batch_row
    else:
        dnn["batch"] = {
            "status": "BATCH_UNAVAILABLE_DYNAMIC_INFERENCE_USED",
            "reason": (
                "Baris batch tidak tersedia atau tidak memenuhi kontrak model/fitur; "
                "evaluasi menggunakan inferensi DNN per-target aktif saat menyusun allocation."
                if batch_row
                else dnn_summary().get("reason") or "batch DNN belum mencakup desa ini"
            ),
        }
    return {
        "admin_code": code,
        "status": "evaluated" if code else "unusable_code",
        "identity": {
            "desa": identity.get("desa") or sadd.get("origin_name") or "",
            "kecamatan": identity.get("kecamatan") or "",
            "kabupaten": identity.get("kabupaten") or "",
            "provinsi": identity.get("provinsi") or "",
        },
        "badges": {
            # The badge is the block's own verdict, so a panel can never show
            # MODEL_INPUT_INVARIANT under a PREDICTION_AVAILABLE badge.
            "cnn": cnn["status"],
            "dnn": dnn["status"],
            "sadd": sadd["status"],
            "building": (building or {}).get("segmentation_status")
            or ("NO_SEGMENTATION" if building else "NO_DATA"),
            "damage": damage["status"],
        },
        "cnn": cnn,
        "damage": damage,
        "coverage": coverage,
        "dnn": dnn,
        "sadd": sadd,
        "itemized_scope": dict(ITEMIZED_SCOPE),
        # Building presence from the national footprint release. Its own block,
        # never merged into damage: a footprint is not a damage label.
        "building": building,
        "satellite_evidence": satellite_evidence,
        "mcda": {
            "status": "SEPARATE_FROM_CNN_DNN",
            "note": "MCDA adalah aturan pembobotan deterministik; tidak memiliki target evaluasi.",
        },
        "allocation": {
            "status": allocation.get("status"),
            "items_total": allocation.get("items_total"),
            "targets_total": allocation.get("targets_total", allocation.get("items_total")),
            "target_catalog_source": allocation.get("target_catalog_source"),
            "target_catalog_count": allocation.get("target_catalog_count"),
            "supported_targets_count": allocation.get("supported_targets_count"),
            "predictions_available": allocation.get("predictions_available"),
            "valid_evaluation_pairs": allocation.get("valid_evaluation_pairs"),
            "inputs_reason": allocation.get("inputs_reason"),
        },
        "targets": targets,
        "bnpb": bnpb_block(allocation, targets),
        "residual": residual_block(targets),
    }


def evaluate_village_dynamic_dnn(store: Any, admin_code_value: Any) -> dict[str, Any]:
    """Evaluate only one village's Dynamic DNN targets against local Data Real.

    The compact sidebar does not need the full CNN/building/satellite report.
    Keeping this route on the allocation and ``evaluate_block`` path avoids
    loading unrelated large artifacts for a DNN-only view.
    """
    from integration import dnn_actual
    from services.region_allocation import build_allocation
    from services.region_prediction import admin_code as _canon
    from integration.dynamic_dnn.model_registry import DynamicModelRegistry
    from pathlib import Path

    code = _canon(admin_code_value)
    allocation = build_allocation(store, code)
    evaluation = dnn_actual.evaluate_block(
        allocation.get("dynamic_evaluation_items") or [],
        reference_scope="adm4",
    )
    registry_dir = Path(__file__).resolve().parent.parent / "integration_store" / "model_registry"
    active_model = DynamicModelRegistry(registry_dir).active_record()
    holdout_metrics = {}
    holdout_version = None
    if active_model is not None and active_model.promoted:
        holdout_version = active_model.version
        holdout_metrics = {
            target_id: {
                "mae": values.get("mae"),
                "rmse": values.get("rmse"),
                "n_test": values.get("n_test"),
                "n_nonzero_test": values.get("n_nonzero_test"),
                "mae_median_baseline": values.get("mae_median_baseline"),
                "prediction_strategy": values.get("prediction_strategy"),
            }
            for target_id, values in (active_model.metrics or {}).items()
        }
        # Reconstruct test-label diagnostics from the same deterministic split
        # without training or running inference. Only attach them when the
        # active model's stored dataset fingerprint matches the current source
        # split and each target has the same held-out sample count.
        try:
            from integration.dynamic_dnn.dataset_builder import build_training_dataset
            from integration.dynamic_dnn.target_registry import build_target_id
            from datetime import datetime
            import statistics

            needs_doc = store.read_published("fact_needs") or {}
            population_doc = store.read_published("fact_population") or {}
            households_doc = store.read_published("fact_households") or {}
            impact_doc = store.read_published("fact_impact") or {}
            model_created_at = datetime.fromisoformat(active_model.created_at.replace("Z", "+00:00"))
            for source_doc in (needs_doc, population_doc, households_doc):
                published_at = str((source_doc.get("meta") or {}).get("published_at") or "")
                if not published_at or datetime.fromisoformat(published_at.replace("Z", "+00:00")) > model_created_at:
                    raise ValueError("published training source is newer than the active model")
            if impact_doc:
                impact_published_at = str((impact_doc.get("meta") or {}).get("published_at") or "")
                if not impact_published_at or datetime.fromisoformat(
                    impact_published_at.replace("Z", "+00:00")
                ) > model_created_at:
                    raise ValueError("published impact source is newer than the active model")

            def latest_values_by_admin(document: Mapping[str, Any]) -> dict[str, float]:
                values_by_admin: dict[str, float] = {}
                for row in document.get("rows", []):
                    admin = str(row.get("admin_code") or "").strip()
                    value = row.get("value")
                    if admin and isinstance(value, (int, float)):
                        values_by_admin[admin] = float(value)
                return values_by_admin

            population_by_admin = latest_values_by_admin(population_doc)
            households_by_admin = latest_values_by_admin(households_doc)
            from integration.dynamic_dnn.pipeline import (
                TRAINING_PIPELINE_VERSION,
                _unambiguous_affected_households,
            )
            impact_by_admin = _unambiguous_affected_households(list(impact_doc.get("rows") or []))
            rows_by_target: dict[str, list[dict[str, Any]]] = {
                target_id: [] for target_id in active_model.supported_targets
            }
            for row in needs_doc.get("rows", []):
                if str(row.get("granularity") or "").strip().lower() != "adm4":
                    continue
                target_id = build_target_id(
                    row.get("category_code", ""),
                    row.get("subgroup_code", ""),
                    row.get("section", ""),
                    row.get("horizon", ""),
                    row.get("calc_unit") or row.get("item_unit") or row.get("unit") or "",
                )
                if target_id in rows_by_target:
                    rows_by_target[target_id].append(row)

            current_splits = {
                target_id: build_training_dataset(
                    target_id,
                    rows_by_target[target_id],
                    population_by_admin=population_by_admin,
                    households_by_admin=households_by_admin,
                    impact_by_admin=impact_by_admin,
                )
                for target_id in sorted(rows_by_target)
            }
            current_fingerprint = TRAINING_PIPELINE_VERSION + "|" + "|".join(
                current_splits[target_id].dataset_fingerprint
                for target_id in sorted(current_splits)
            )
            if current_fingerprint == active_model.dataset_fingerprint:
                for target_id, split in current_splits.items():
                    metric = holdout_metrics.get(target_id) or {}
                    test_values = [float(value) for value in split.y_test.tolist()]
                    train_values = [float(value) for value in split.y_train.tolist()]
                    if not test_values or not train_values or int(metric.get("n_test") or -1) != len(test_values):
                        continue
                    train_median = float(statistics.median(train_values))
                    metric["n_nonzero_test"] = sum(value > 0 for value in test_values)
                    metric["mae_median_baseline"] = round(
                        sum(abs(value - train_median) for value in test_values) / len(test_values),
                        4,
                    )
                    holdout_metrics[target_id] = metric
        except Exception:
            # Missing source data or a stale dataset must not be presented as a
            # baseline comparison for the active model.
            pass
    fallback = allocation.get("fallback") or {}
    if allocation.get("status") == "no_records" and fallback:
        evaluation["target_catalog_source"] = "nearest_parent_catalog_for_target_ids_only"
        evaluation["target_catalog_origin"] = fallback.get("attributed_to") or ""
        evaluation["target_catalog_note"] = (
            f"Target mengikuti katalog {fallback.get('origin_name') or fallback.get('level_label') or 'wilayah induk'} "
            f"({fallback.get('attributed_to') or 'kode tidak tersedia'}). Data Real induk, jika ada, "
            "ditampilkan sebagai referensi terpisah dan bukan ground truth desa."
        )

    return {
        "admin_code": code,
        "status": "evaluated",
        "dnn": {
            "status": evaluation.get("status"),
            "reason": evaluation.get("reason"),
            "village_evaluation": evaluation,
            "model_holdout": {
                "status": "available" if holdout_metrics else "unavailable",
                "scope": "held_out_test_by_admin_group",
                "model_version": holdout_version,
                "targets": holdout_metrics,
                "target_count": len(holdout_metrics),
            },
            "evaluation_source": "dynamic_dnn_per_village_sadd_catalog",
            "target_catalog_count": evaluation.get("catalog_targets", 0),
            "predictions_available": evaluation.get("predictions_available", 0),
            "valid_evaluation_pairs": evaluation.get("comparison_pairs", 0),
            "comparison_pairs": evaluation.get("comparison_pairs", 0),
            "comparison_groups": evaluation.get("groups", []),
            "reference_kind": evaluation.get("reference_kind"),
            "reference_label": evaluation.get("reference_label"),
            "ground_truth": evaluation.get("ground_truth"),
        },
    }


_CNN_ARTIFACT_CACHE: dict[str, Any] | None = None
_CNN_ARTIFACT_MTIME = -1
_GEO_ARTIFACT_CACHE: dict[str, Any] | None = None
_GEO_ARTIFACT_MTIME = -1


def _cnn_artifact() -> dict[str, Any]:
    """The legacy reference artifact, cached by file version (19 MB)."""
    global _CNN_ARTIFACT_CACHE, _CNN_ARTIFACT_MTIME
    stamp = CNN_ARTIFACT.stat().st_mtime_ns if CNN_ARTIFACT.exists() else -1
    if _CNN_ARTIFACT_CACHE is None or stamp != _CNN_ARTIFACT_MTIME:
        _CNN_ARTIFACT_CACHE = _load_json(CNN_ARTIFACT)
        _CNN_ARTIFACT_MTIME = stamp
    return _CNN_ARTIFACT_CACHE


def _geo_artifact() -> dict[str, Any]:
    """The georeference audit artifact, cached by file version."""
    global _GEO_ARTIFACT_CACHE, _GEO_ARTIFACT_MTIME
    stamp = GEO_ARTIFACT.stat().st_mtime_ns if GEO_ARTIFACT.exists() else -1
    if _GEO_ARTIFACT_CACHE is None or stamp != _GEO_ARTIFACT_MTIME:
        _GEO_ARTIFACT_CACHE = _load_json(GEO_ARTIFACT)
        _GEO_ARTIFACT_MTIME = stamp
    return _GEO_ARTIFACT_CACHE
