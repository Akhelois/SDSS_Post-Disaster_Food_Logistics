"""Per-village dynamic DNN evaluation against local reported SADD needs.

What is measured, and what is not
---------------------------------
* Only local ADM4 ``reported_need`` rows are evaluation references. Calculator
  estimates and parent scope rows are never counted as village ground truth.

Metrics are computed only over rows that are genuinely comparable: identical
item, subgroup, horizon, section and unit. Units are never pooled — an error in
litres is not an error in kilograms. A village with no comparable pair gets
``NO_GROUND_TRUTH``, not a zero-filled metric.

Zero predictions are counted, never replaced: the artefact itself emits 0.0 for
part of its output targets, and that is a finding, not a bug to hide.
"""

from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
STORE_DIR = BACKEND_ROOT / "integration_store" / "segmentation"
EVAL_PATH = STORE_DIR / "dnn_evaluation.jsonl"
EVAL_SUMMARY = STORE_DIR / "dnn_evaluation_summary.json"

#: A local SADD estimate exists only at this scope.
LOCAL_SCOPE = "adm4"
PARENT_SCOPES = ("adm3", "adm2", "adm1")


def _rmse(errors: Sequence[float]) -> float | None:
    if not errors:
        return None
    return math.sqrt(sum(e * e for e in errors) / len(errors))


def _r2(actual: Sequence[float], predicted: Sequence[float]) -> float | None:
    """``None`` unless there is enough spread for R² to mean anything."""
    if len(actual) < 3:
        return None
    mean = sum(actual) / len(actual)
    total = sum((a - mean) ** 2 for a in actual)
    if total <= 0:
        return None
    residual = sum((a - p) ** 2 for a, p in zip(actual, predicted))
    return 1 - residual / total


def summarise(group: Mapping[str, Any]) -> dict[str, Any]:
    """Aggregate one unit group, leaving unavailable metrics as ``None``."""
    rows = list(group.get("rows") or [])
    actual = [float(r.get("actual", r.get("sadd_reference"))) for r in rows]
    predicted = [float(r["prediction"]) for r in rows]
    errors = [a - p for a, p in zip(actual, predicted)]
    absolute = [abs(e) for e in errors]
    return {
        "unit": group.get("unit"),
        "n": len(rows),
        "mae": round(sum(absolute) / len(absolute), 4) if absolute else None,
        "rmse": round(_rmse(errors), 4) if errors else None,
        "bias": round(sum(errors) / len(errors), 4) if errors else None,
        # R² needs at least 3 pairs and non-constant actual values.
        "r2": None if _r2(actual, predicted) is None else round(_r2(actual, predicted), 4),
        "zero_prediction_share": round(
            sum(1 for p in predicted if p == 0) / len(predicted) * 100, 2
        ) if predicted else None,
        "actual_max": max(actual) if actual else None,
        "prediction_max": max(predicted) if predicted else None,
    }


def evaluate_village(
    code: str, dnn: Mapping[str, Any], sadd: Mapping[str, Any]
) -> dict[str, Any]:
    """One village's DNN status against the SADD basis its own record carries."""
    groups = []
    for group in dnn.get("comparison_groups") or []:
        summary = summarise(group)
        summary["rows"] = [
            {
                "category_code": row.get("category_code"),
                "subgroup_code": row.get("subgroup_code"),
                "section": row.get("section"),
                "horizon": row.get("horizon"),
                "unit": row.get("unit"),
                "sadd_reference": row.get("actual", row.get("sadd_reference")),
                "prediction": row.get("prediction"),
                "abs_error": row.get("abs_error"),
            }
            for row in (group.get("rows") or [])
        ]
        groups.append(summary)

    pairs = sum(group["n"] for group in groups)
    sadd_status = sadd.get("status")
    target_results = list((dnn.get("village_evaluation") or {}).get("targets") or [])
    if pairs == 0:
        if sadd_status == "SADD_LOCAL":
            status = dnn.get("comparison_status") or "NO_COMPARABLE_TARGET"
            reason = dnn.get("reason") or (
                "Baris SADD desa ada, tetapi prediksi yang valid untuk identitas target "
                "lengkap belum tersedia."
            )
        elif sadd_status in ("SADD_FALLBACK", "SADD_UNAVAILABLE"):
            status = "PARENT_ONLY"
            reason = (
                "Hanya referensi SADD tingkat induk yang tersedia; membandingkannya "
                "dengan prediksi desa akan mencampur dua skala, jadi tidak dihitung."
            )
        else:
            status = "NO_GROUND_TRUTH"
            reason = "Tidak ada baris SADD desa untuk dijadikan pembanding."
    else:
        status = "REPORTED_NEED_EVALUATION_COMPUTED"
        reason = "Prediksi DNN dipasangkan dengan Data Real SADD desa pada identitas target lengkap yang sama."

    return {
        "adm4_code": code,
        "status": status,
        "reason": reason,
        "sadd_status": sadd_status,
        "reference_scope": LOCAL_SCOPE if sadd_status == "SADD_LOCAL" else "parent",
        "reference_kind": "SADD_REPORTED_NEED",
        "ground_truth": "OPERATOR_REPORTED_NEED",
        "pairs": pairs,
        "groups": groups,
        "targets": target_results,
        "predictions_available": dnn.get("predictions_available"),
        "catalog_targets": (dnn.get("village_evaluation") or {}).get("catalog_targets", len(target_results)),
        "reference_rows": (dnn.get("village_evaluation") or {}).get("reference_rows", 0),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }


def build_all(codes: Iterable[str] | None = None) -> dict[str, Any]:
    """Evaluate every village that has local SADD rows (the comparable cohort)."""
    from services.allocation_api import _store
    from services.region_evaluation import evaluate_region

    store = _store()
    published = json.loads(
        (BACKEND_ROOT / "integration_store" / "published" / "fact_needs.json").read_text(encoding="utf-8")
    )
    rows = published if isinstance(published, list) else published.get("rows") or []
    cohort = sorted(
        {row["admin_code"] for row in rows if row.get("granularity") == LOCAL_SCOPE and row.get("admin_code")}
    )
    if codes:
        wanted = set(codes)
        cohort = [code for code in cohort if code in wanted]

    out: list[dict[str, Any]] = []
    for code in cohort:
        document = evaluate_region(store, code)
        out.append(evaluate_village(code, document.get("dnn") or {}, document.get("sadd") or {}))

    statuses: dict[str, int] = {}
    for record in out:
        statuses[record["status"]] = statuses.get(record["status"], 0) + 1
    comparable = [r for r in out if r["pairs"] > 0]
    pooled: list[dict[str, Any]] = []
    for record in comparable:
        for group in record["groups"]:
            pooled.append(group)
    zero = sum(g["zero_prediction_share"] * g["n"] / 100 for g in pooled if g["zero_prediction_share"] is not None)
    total = sum(g["n"] for g in pooled)
    summary = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "cohort": "ADM4 with published local SADD rows",
        "villages_in_cohort": len(cohort),
        "by_status": statuses,
        "comparable_villages": len(comparable),
        "comparable_pairs": total,
        "unit_groups": len(pooled),
        # Pooled only for the headline count; per-unit numbers stay in each group.
        "zero_prediction_share": round(zero / total * 100, 2) if total else None,
        "units": sorted({g["unit"] for g in pooled}),
        "reference_kind": "SADD_REPORTED_NEED",
        "ground_truth_available": any(r["reference_rows"] > 0 for r in out),
    }
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    with EVAL_PATH.open("w", encoding="utf-8") as handle:
        for record in out:
            handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
    EVAL_SUMMARY.write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    return summary
