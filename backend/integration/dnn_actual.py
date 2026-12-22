"""DNN logistics evaluation against the published *reported* need.

The dashboard already compares the model to SADD's own calculator estimate.
That is estimate-vs-estimate and says nothing about accuracy. A separate figure
exists in the published catalog: ``measure_kind='reported_need'`` rows under
section ``bencana`` — the operator-entered Data Real quantity for a village,
item, subgroup and horizon.

This module pairs the model's output with that reported figure **only** when
the identity is identical: same category, same subgroup, same horizon, same
unit. It reports per-unit MAE, RMSE, signed bias and R² (only when the reported
values vary and there are at least three pairs), plus the rows the UI graphs.

Honesty rules
-------------
* A reported ``0`` stays ``0`` and is kept in the error set: dropping it would
  inflate accuracy.
* Units are never pooled; each unit gets its own group.
* A village with no reported row reports ``NO_REPORTED_REFERENCE`` — never a
  borrowed ancestor row, never a synthesized value.
* The reference is a reported *need*, not consumption and not stock; the label
  says so wherever the numbers appear.
"""

from __future__ import annotations

import math
from typing import Any, Iterable, Mapping, Sequence

COMPARED = "REPORTED_NEED_COMPARED"
NO_REFERENCE = "NO_REPORTED_REFERENCE"
NO_PREDICTION = "NO_PREDICTION"
NO_MATCH = "NO_COMPARABLE_TARGET"


def _r2(actual: Sequence[float], predicted: Sequence[float]) -> float | None:
    """R² only where it is meaningful.

    Fewer than three pairs, or actual values that barely vary, make R² a
    number without interpretation (a near-constant reference drives it to
    -10.000). The gate is: >=3 pairs, >=3 distinct values, and a coefficient of
    variation >= 0,1. Otherwise ``None`` — distinct from a real 0.
    """
    if len(actual) < 3 or len(actual) != len(predicted):
        return None
    if len(set(actual)) < 3:
        return None
    mean = sum(actual) / len(actual)
    if mean == 0:
        return None
    total = sum((value - mean) ** 2 for value in actual)
    if total <= 0:
        return None
    spread = (total / len(actual)) ** 0.5
    if spread / abs(mean) < 0.1:
        return None
    residual = sum((value - pred) ** 2 for value, pred in zip(actual, predicted))
    return round(1.0 - residual / total, 4)


def _unit_of(row: Mapping[str, Any]) -> str:
    return str(row.get("item_unit") or row.get("calc_unit") or row.get("unit") or "").strip().lower()


def evaluate_block(
    items: Iterable[Mapping[str, Any]],
    *,
    reference_scope: str = "adm4",
) -> dict[str, Any]:
    """Pair each item's prediction with its reported need on identical identity.

    ``items`` are the village's own allocation rows. An ancestor's reported need
    is never this village's actual, so nothing outside ``items`` is counted.
    """
    groups: dict[str, dict[str, Any]] = {}
    target_results: list[dict[str, Any]] = []
    predictions = 0
    references = 0
    pairs_total = 0
    for item in items:
        actual = item.get("data_real") or {}
        # The adapter keeps prediction rows per complete SADD identity. The
        # legacy item-level prediction is only a compatibility fallback and is
        # accepted below only when its target_id matches exactly.
        record = item.get("prediction_data_real") or item.get("prediction") or {}
        identity = item.get("identity") or {}
        estimate = item.get("estimasi") or {}
        category = str(identity.get("item_code") or actual.get("category_code") or "").strip().lower()
        subgroup = str(identity.get("subgroup_code") or actual.get("subgroup_code") or "").strip().lower()
        section = str(
            actual.get("section") or estimate.get("section") or item.get("target_section") or ""
        ).strip().lower()
        period = str(actual.get("horizon") or estimate.get("horizon") or identity.get("horizon") or "").strip().lower()
        unit = _unit_of(actual) or _unit_of(estimate) or str(identity.get("unit") or "").strip().lower()
        # Dynamic DNN target IDs follow TargetRegistry's canonical order.
        target_id = "::".join((category, subgroup, section, period, unit))
        pred_status = record.get("status")
        pred_value = record.get("predicted_quantity")
        pred_id = str(record.get("target_id") or "").strip().lower()
        pred_unit = str(record.get("unit") or "").strip().lower()
        actual_ok = actual.get("status") == "available" and actual.get("value") is not None
        try:
            observed = float(actual["value"]) if actual_ok else None
        except (TypeError, ValueError, OverflowError):
            observed = None
        try:
            predicted = float(pred_value) if pred_status == "available" and pred_value is not None else None
        except (TypeError, ValueError, OverflowError):
            predicted = None
        actual_valid = bool(actual_ok and observed is not None and math.isfinite(observed))
        actual_valid = bool(
            actual_valid
            and actual.get("measure_kind") == "reported_need"
            and category and subgroup and section and period and unit
        )
        if actual_valid:
            references += 1
        prediction_ok = bool(
            pred_status == "available" and predicted is not None and math.isfinite(predicted)
            and target_id and pred_id == target_id and pred_unit == unit
        )
        if prediction_ok:
            predictions += 1
        matched = bool(prediction_ok and actual_valid)
        target_result = {
            "target_id": target_id,
            "category_code": category,
            "subgroup_code": subgroup,
            "section": section,
            "period": period,
            "unit": unit,
            "prediction_status": (
                pred_status or "unavailable"
                if pred_id == target_id and pred_unit == unit
                else "target_mismatch" if record else "unavailable"
            ),
            "actual_status": actual.get("status") or "unavailable",
            "status": "COMPARED" if matched else (
                "NO_GROUND_TRUTH" if not actual_valid else "NO_PREDICTION"
            ),
            "reason": "" if matched else str(
                record.get("reason")
                or actual.get("reason")
                or (
                    "Target prediksi tidak sama dengan identitas lengkap Data Real desa."
                    if record and pred_id != target_id
                    else "Prediksi atau Data Real desa belum tersedia pada identitas lengkap yang sama."
                )
            ),
        }
        if actual_valid:
            target_result["actual"] = observed
        if prediction_ok:
            target_result["prediction"] = predicted
        parent_reference = item.get("parent_reference")
        if isinstance(parent_reference, Mapping):
            # Parent SADD Data Real is supplemental context only. It is never
            # promoted to ``actual`` or included in village metrics.
            target_result["parent_reference"] = dict(parent_reference)
        target_results.append(target_result)
        if not matched:
            continue
        bucket = groups.setdefault(unit or "tanpa-satuan", {
            "unit": unit or "",
            "rows": [],
            "abs_errors": [],
            "sq_errors": [],
            "signed": [],
            "actuals": [],
            "predictions": [],
        })
        error = predicted - observed
        bucket["rows"].append({
            "target_id": target_id,
            "category_code": category,
            "item_label": identity.get("item_name") or actual.get("item_label"),
            "subgroup_code": subgroup,
            "section": section,
            "horizon": period,
            "unit": unit,
            "actual": round(observed, 4),
            "prediction": round(predicted, 4),
            "difference": round(error, 4),
            "abs_error": round(abs(error), 4),
        })
        bucket["abs_errors"].append(abs(error))
        bucket["sq_errors"].append(error * error)
        bucket["signed"].append(error)
        bucket["actuals"].append(observed)
        bucket["predictions"].append(predicted)
        pairs_total += 1

    out_groups = []
    for unit, bucket in sorted(groups.items()):
        n = len(bucket["rows"])
        out_groups.append({
            "unit": bucket["unit"],
            "n": n,
            "mae": round(sum(bucket["abs_errors"]) / n, 4),
            "rmse": round(math.sqrt(sum(bucket["sq_errors"]) / n), 4),
            "bias": round(sum(bucket["signed"]) / n, 4),
            "r2": _r2(bucket["actuals"], bucket["predictions"]),
            "zero_actual_share": round(
                sum(1 for value in bucket["actuals"] if value == 0) / n * 100, 2),
            "rows": bucket["rows"],
        })

    if predictions == 0:
        status, reason = NO_PREDICTION, "Model tidak menghasilkan prediksi untuk baris desa ini."
    elif references == 0:
        status, reason = NO_REFERENCE, (
            "Tidak ada baris Data Real (measure_kind=reported_need) terbit untuk desa ini; "
            "tidak ada pembanding aktual, jadi tidak ada MAE/RMSE yang dihitung."
        )
    elif pairs_total == 0:
        status, reason = NO_MATCH, (
            "Prediksi dan Data Real ada, tetapi tidak ada baris dengan kategori, subgroup, "
            "periode dan satuan yang identik."
        )
    else:
        status, reason = COMPARED, ""

    return {
        "status": status,
        "reason": reason,
        "reference_kind": "SADD_REPORTED_NEED",
        "reference_scope": reference_scope,
        "reference_label": "Data Real SADD (entri operator, kebutuhan — bukan konsumsi, bukan stok)",
        "predictions_available": predictions,
        "reference_rows": references,
        "comparison_pairs": pairs_total,
        "catalog_targets": len(target_results),
        "targets_compared": sum(1 for target in target_results if target["status"] == "COMPARED"),
        "targets_without_prediction": sum(1 for target in target_results if target["status"] == "NO_PREDICTION"),
        "targets_without_ground_truth": sum(1 for target in target_results if target["status"] == "NO_GROUND_TRUTH"),
        "groups": out_groups,
        "targets": target_results,
        "unit_scope": "Error dihitung per satuan; satuan berbeda tidak digabung.",
        "ground_truth": "OPERATOR_REPORTED_NEED",
    }
