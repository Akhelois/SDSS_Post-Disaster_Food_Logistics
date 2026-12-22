"""National Audit Model figures, computed from artifacts that already exist.

The global tab of the dashboard used to print literals (Dice 73.11%, R² 98.16%,
"17 Target", BNPB shares 90-92%). Those numbers had no artifact behind them.
This module answers the same cards with what the repository actually measured
and marks the gaps as unavailable with the reason, never as a neighbouring
village's or a training-set figure.

Sources, kept apart:

* **CNN** — ``frontend/src/data/regionEvaluation.json``: the xBD held-out test
  split, 20 ADM4 villages with a reference mask. Confusion counts are pooled
  over every sampled pixel of those villages, per threshold.
* **Model validity** — ``integration_store/segmentation/model_validity.json``:
  the verdict is reported verbatim (``MODEL_INPUT_INVARIANT``).
* **DNN** — the active dynamic registry record (target count, version) plus
  ``ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.json`` (per-target test MAE of the
  candidate dynamic model and of the median baseline) and the batch index
  (villages served). The production DNN has no test R²: it is not invented.
* **DNN vs SADD** — ``segmentation/dnn_evaluation*.json*``: the two villages with
  local SADD rows. SADD is an estimate, so this is agreement, not accuracy.
* **BNPB** — national standard quantity cannot be computed: it needs affected
  households per village, which is not published nationally.
"""

from __future__ import annotations

import json
import statistics
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
FRONTEND_DATA = REPO_ROOT / "frontend" / "src" / "data"

CNN_ARTIFACT = FRONTEND_DATA / "regionEvaluation.json"
MODEL_VALIDITY = BACKEND_ROOT / "integration_store" / "segmentation" / "model_validity.json"
IMAGERY_SUMMARY = BACKEND_ROOT / "integration_store" / "segmentation" / "imagery_index_summary.json"
DNN_BATCH_INDEX = BACKEND_ROOT / "integration_store" / "dnn_batch" / "adm4_dnn_index.json"
DNN_EXPERIMENT = REPO_ROOT / "ADM4_DYNAMIC_DNN_EXPERIMENT_METRICS.json"
DNN_EXPERIMENT_MANIFEST = REPO_ROOT / "ADM4_DYNAMIC_DNN_EXPERIMENT_MANIFEST.json"
DNN_AGREEMENT = BACKEND_ROOT / "integration_store" / "segmentation" / "dnn_evaluation.jsonl"
DNN_AGREEMENT_SUMMARY = BACKEND_ROOT / "integration_store" / "segmentation" / "dnn_evaluation_summary.json"
MODEL_MEASURED = FRONTEND_DATA / "modelMeasured.json"
REGISTRY_DIR = BACKEND_ROOT / "integration_store" / "model_registry"
BUILDING_REPORT = BACKEND_ROOT / "integration_store" / "segmentation" / "experiments" / "report_building.json"
DAMAGE_REPORT = BACKEND_ROOT / "integration_store" / "segmentation" / "experiments" / "report_full.json"
COVERAGE_INDEX = BACKEND_ROOT / "integration_store" / "coverage" / "adm4_evaluation_index.json"

_CACHE: dict[str, Any] = {"key": None, "doc": None}


def _json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
    except Exception:
        return []
    return rows


def _ratio(numerator: float, denominator: float) -> float | None:
    return None if not denominator else numerator / denominator


def _pooled_cnn(document: dict[str, Any]) -> dict[str, Any]:
    villages = document.get("cnn_by_adm4") or {}
    thresholds: dict[str, dict[str, float]] = {}
    sampled_px = 0
    for record in villages.values():
        sampled_px += int(record.get("pixel_count") or 0)
        for key, metric in (record.get("metrics_by_threshold") or {}).items():
            bucket = thresholds.setdefault(key, {"tp": 0, "fp": 0, "fn": 0, "tn": 0, "scenes": 0})
            bucket["tp"] += int(metric.get("tp") or 0)
            bucket["fp"] += int(metric.get("fp") or 0)
            bucket["fn"] += int(metric.get("fn") or 0)
            bucket["tn"] += int(metric.get("tn") or 0)
            bucket["scenes"] += int(metric.get("scene_count") or 0)

    blocks: dict[str, Any] = {}
    for key, counts in thresholds.items():
        tp, fp, fn, tn = (counts["tp"], counts["fp"], counts["fn"], counts["tn"])
        total = tp + fp + fn + tn
        blocks[key] = {
            "threshold": float(key),
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "tn": tn,
            "sampled_px": total,
            "scenes": counts["scenes"],
            "dice": _ratio(2 * tp, 2 * tp + fp + fn),
            "iou": _ratio(tp, tp + fp + fn),
            "precision": _ratio(tp, tp + fp),
            "recall": _ratio(tp, tp + fn),
            "accuracy": _ratio(tp + tn, total),
            "fnr": _ratio(fn, fn + tp),
            "fdr": _ratio(fp, fp + tp),
            "predicted_damaged_px": tp + fp,
            "reference_damaged_px": tp + fn,
        }
    return {
        "villages_with_reference": len(villages),
        "pixel_count": sampled_px,
        "by_threshold": blocks,
        "production": blocks.get("0.5"),
        "validation_selected": blocks.get("0.9"),
    }


def _dnn_experiment() -> dict[str, Any]:
    per_target = _json(DNN_EXPERIMENT)
    manifest = _json(DNN_EXPERIMENT_MANIFEST)
    if not per_target:
        return {"status": "EXPERIMENT_ARTIFACT_UNAVAILABLE", "eligible_targets": None}
    raw = [row.get("mae_raw_dnn") for row in per_target.values() if row.get("mae_raw_dnn") is not None]
    median = [row.get("mae_median") for row in per_target.values() if row.get("mae_median") is not None]
    n_test = [row.get("n_test") for row in per_target.values() if row.get("n_test") is not None]
    wins = {"RAW_DNN": 0, "LOG1P_DNN": 0, "MEDIAN": 0}
    for row in per_target.values():
        best = row.get("best")
        if best in wins:
            wins[best] += 1
    return {
        "status": "MEASURED",
        "source": str(DNN_EXPERIMENT.name),
        "eligible_targets": len(per_target),
        "n_test_median": statistics.median(n_test) if n_test else None,
        "n_test_max": max(n_test) if n_test else None,
        "mae_raw_median": statistics.median(raw) if raw else None,
        "mae_baseline_median": statistics.median(median) if median else None,
        "wins": wins,
        "active_production_model": manifest.get("active_production_model"),
        "r2": None,
        "r2_reason": "Artefak uji tidak menyimpan R²; nilai tidak dihitung ulang.",
    }

def _active_registry() -> dict[str, Any]:
    registry = _json(REGISTRY_DIR / "registry.json")
    version = registry.get("active_version")
    record = (registry.get("versions") or {}).get(version) or {}
    targets = record.get("supported_targets") or []
    metrics = record.get("metrics") or {}
    maes = [float(row["mae"]) for row in metrics.values() if row.get("mae") is not None]
    return {
        "version": version,
        "artifact_path": record.get("artifact_path"),
        "promoted": bool(record.get("promoted")),
        "created_at": record.get("created_at"),
        "targets": len(targets),
        "targets_measured": len(metrics),
        "target_mae_median": statistics.median(maes) if maes else None,
        "input_dim": 4,
        "feature_names": ["population", "households", "affected_kk", "damage_count"],
    }

def _agreement() -> dict[str, Any]:
    summary = _json(DNN_AGREEMENT_SUMMARY)
    rows = [
        {
            "adm4_code": row.get("adm4_code"),
            "pairs": row.get("pairs"),
            "unit": (row.get("groups") or [{}])[0].get("unit"),
            "mae": (row.get("groups") or [{}])[0].get("mae"),
            "difference": ((row.get("groups") or [{}])[0].get("rows") or [{}])[0].get("abs_error"),
            "prediction": ((row.get("groups") or [{}])[0].get("rows") or [{}])[0].get("prediction"),
            "sadd_reference": ((row.get("groups") or [{}])[0].get("rows") or [{}])[0].get("sadd_reference"),
        }
        for row in _jsonl(DNN_AGREEMENT)
        if row.get("pairs")
    ]
    return {
        "status": summary.get("comparable_villages") and "AGREEMENT_COMPUTED" or "NO_COMPARABLE_VILLAGE",
        "villages": summary.get("comparable_villages") or 0,
        "pairs": summary.get("comparable_pairs") or 0,
        "reference_kind": summary.get("reference_kind") or "SADD_ESTIMATE",
        "ground_truth_available": bool(summary.get("ground_truth_available")),
        "rows": rows,
    }


def national_evaluation() -> dict[str, Any]:
    """The document behind the global Audit Model tab; cached by artifact state."""
    stamps = tuple(
        (path.stat().st_mtime_ns if path.exists() else -1)
        for path in (
            CNN_ARTIFACT, MODEL_VALIDITY, IMAGERY_SUMMARY, DNN_BATCH_INDEX, DNN_EXPERIMENT,
            DNN_EXPERIMENT_MANIFEST, DNN_AGREEMENT_SUMMARY, DNN_AGREEMENT, MODEL_MEASURED,
            REGISTRY_DIR / "registry.json", BUILDING_REPORT, DAMAGE_REPORT, COVERAGE_INDEX,
        )
    )
    if _CACHE["doc"] is not None and _CACHE["key"] == stamps:
        return _CACHE["doc"]

    cnn_document = _json(CNN_ARTIFACT)
    validity = _json(MODEL_VALIDITY)
    imagery = _json(IMAGERY_SUMMARY)
    batch = _json(DNN_BATCH_INDEX)
    measured = _json(MODEL_MEASURED)
    building_report = _json(BUILDING_REPORT)
    damage_report = _json(DAMAGE_REPORT)
    coverage_index = _json(COVERAGE_INDEX)
    agreement = _agreement()
    production = _pooled_cnn(cnn_document).get("production") or {}
    pooled = _pooled_cnn(cnn_document)
    imagery_total = imagery.get("adm4_total")
    imagery_status_counts = {
        "usable": imagery.get("with_usable_scene"),
        "cloudy_only": imagery.get("cloudy_only"),
        "no_scene": imagery.get("no_scene"),
    }
    imagery_classified = (
        sum(value for value in imagery_status_counts.values() if isinstance(value, int))
        if all(isinstance(value, int) for value in imagery_status_counts.values())
        else None
    )
    imagery_unclassified = (
        max(0, imagery_total - imagery_classified)
        if isinstance(imagery_total, int) and imagery_classified is not None
        else None
    )
    test_coverage = cnn_document.get("coverage") or {}

    doc = {
        "scope": "NATIONAL",
        "cnn": {
            "status": "REFERENCE_AVAILABLE" if pooled["villages_with_reference"] else "REFERENCE_UNAVAILABLE",
            "villages_with_reference": pooled["villages_with_reference"],
            "villages_total": (cnn_document.get("coverage") or {}).get("adm4_total"),
            "test_scenes_evaluated": (cnn_document.get("coverage") or {}).get("test_scenes_evaluated"),
            "test_scenes_total": (cnn_document.get("coverage") or {}).get("test_scenes_total"),
            "pixel_count": pooled["pixel_count"],
            "threshold": pooled["production"],
            "validation_threshold": pooled["validation_selected"],
            "model": {
                "name": validity.get("model_name") or measured.get("cnn", {}).get("artifact"),
                "artifact": validity.get("model_artifact"),
                "hash": validity.get("model_hash"),
                "params": measured.get("cnn", {}).get("params"),
                "verdict": validity.get("verdict"),
                "invariant": validity.get("invariant"),
                "input_driven_variance_share": validity.get("input_driven_variance_share"),
                "positional_variance_share": validity.get("positional_variance_share"),
                "validated": bool(validity.get("verdict") == "VALID_INPUT_DEPENDENT"),
            },
            "imagery": {
                "villages_with_usable_scene": imagery.get("with_usable_scene"),
                "scenes_in_catalog": imagery.get("scenes_in_catalog"),
                "usable_cloud_max": imagery.get("usable_cloud_max"),
                "by_collection": imagery.get("by_collection") or {},
                "by_resolution": imagery.get("by_resolution") or {},
                "availability": {
                    "adm4_total": imagery_total,
                    "with_any_scene": imagery.get("with_any_scene"),
                    "with_usable_scene": imagery.get("with_usable_scene"),
                    "cloudy_only": imagery.get("cloudy_only"),
                    "no_scene": imagery.get("no_scene"),
                    "unclassified": imagery_unclassified,
                },
                "pre_post_pairs": {
                    "status": "UNASSESSED",
                    "verified_pairs": None,
                    "villages_assessed": 0,
                    "villages_unassessed": imagery_total,
                    "reason": (
                        "Katalog nasional mencatat scene optik single-epoch tanpa "
                        "pencocokan tanggal bencana; pasangan pre/post desa belum "
                        "divalidasi. Pasangan xBD test set dilaporkan terpisah."
                    ),
                    "xbd_test_pairs_evaluated": test_coverage.get("test_scenes_evaluated"),
                    "xbd_test_pairs_total": test_coverage.get("test_scenes_total"),
                },
            },
            "building_experiment": {
                "validated": bool((building_report.get("criteria") or {}).get("eligible_for_promotion")),
                "test": building_report.get("test"),
            } if building_report else None,
            "damage_experiment": {
                "validated": bool((damage_report.get("criteria") or {}).get("eligible_for_promotion")),
                "test": damage_report.get("test"),
            } if damage_report else None,
            "coverage": coverage_index.get("counts") if coverage_index else None,
            "metric_scope": "xBD held-out test split, pooled pixel counts of the villages with a reference mask",
        },
        "dnn": {
            "registry": _active_registry(),
            "batch": {
                "adm4_total": batch.get("adm4_total"),
                "with_prediction": batch.get("with_prediction"),
                "without_input": batch.get("without_input"),
                "heads_total": batch.get("heads_total"),
                "informative_heads": batch.get("informative_heads"),
                "model_version": batch.get("model_version"),
                "generated_at": batch.get("generated_at"),
            },
            "experiment": _dnn_experiment(),
            "agreement": agreement,
            "latency_ms": (measured.get("compute") or {}).get("dnn_vector_median_ms"),
            "test_ground_truth": (measured.get("ground_truth") or {}).get("status"),
        },
        "bnpb": {
            "status": "NOT_AVAILABLE_NATIONAL",
            "basis": "",
            "reason": "Kuantitas standar BNPB per item butuh jumlah KK terdampak per desa; angka nasional tidak dapat dihitung dari data terbit.",
            "rows": [],
        },
        "residual": {
            "status": agreement["status"],
            "formula": "|prediksi DNN - estimasi SADD| pada identitas target identik",
            "pairs": agreement["pairs"],
            "villages": agreement["villages"],
            "reference_kind": agreement["reference_kind"],
            "ground_truth_available": agreement["ground_truth_available"],
            "rows": agreement["rows"],
            "reason": "" if agreement["pairs"] else "Belum ada desa dengan baris SADD lokal yang berpasangan dengan prediksi.",
        },
    }
    _CACHE["key"] = stamps
    _CACHE["doc"] = doc
    return doc
