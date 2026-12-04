from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping

from .paths import StorePaths, iso_now
from .store import IntegrationStore

DNN_MODEL_ID = "model_logistics_dnn"
DNN_ARTIFACT_NAME = "model_logistics.h5"
DNN_INPUT_FEATURES: tuple[str, ...] = (
    "damage_count",
    "affected_kk",
    "total_population",
    "disaster_type",
    "severity_level",
    "emergency_duration",
    "vulnerability_idx",
)


def _is_valid_adm4_row(row: Mapping[str, Any]) -> tuple[bool, str]:
    if str(row.get("granularity") or "").strip() != "adm4":
        return False, "not_adm4"
    code = str(row.get("admin_code") or "").strip().upper()
    if not (code.startswith("ID") and len(code) == 12 and code[2:].isdigit()):
        return False, "invalid_admin_code"
    if not str(row.get("category_code") or "").strip():
        return False, "missing_category_code"
    if not str(row.get("source_payload_sha256") or "").strip():
        return False, "missing_source_payload_sha256"
    if not str(row.get("identity_evidence") or "").strip():
        return False, "missing_identity_evidence"
    val = row.get("value")
    if val is None or isinstance(val, bool):
        return False, "null_value"
    try:
        num = float(val)
    except (TypeError, ValueError):
        return False, "non_numeric_value"
    if not math.isfinite(num) or num < 0:
        return False, "invalid_numeric_value"
    return True, ""


def _row_dedup_key(row: Mapping[str, Any]) -> tuple[str, str, str, str, str, str]:
    return (
        str(row.get("admin_code") or "").strip().upper(),
        str(row.get("category_code") or "").strip(),
        str(row.get("subgroup_code") or "").strip(),
        str(row.get("section") or "").strip(),
        str(row.get("horizon") or "").strip(),
        str(row.get("source") or "").strip(),
    )


def _latest_by_code(document: Mapping[str, Any] | None, *, key_field: str = "year") -> dict[str, dict[str, Any]]:
    if not document:
        return {}
    by_code: dict[str, dict[str, Any]] = {}
    for row in document.get("rows", []):
        code = str(row.get("admin_code") or "").strip().upper()
        if not code:
            continue
        cur = by_code.get(code)
        if cur is None or str(row.get(key_field, "")) >= str(cur.get(key_field, "")):
            by_code[code] = dict(row)
    return by_code


def build_sadd_dnn_dataset(
    store: IntegrationStore | None = None,
    *,
    output_root: Path | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    from services import itemized_logistics, region_prediction

    active_store = store or IntegrationStore()
    active_store.invalidate_published("fact_needs")
    needs_doc = active_store.read_published("fact_needs")
    if not needs_doc:
        return {
            "status": "unavailable",
            "reason": "fact_needs has no published document",
            "model_id": DNN_MODEL_ID,
            "model_artifact": DNN_ARTIFACT_NAME,
            "dataset_version": "",
            "dataset_sha256": "",
            "records": [],
        }

    pop_doc = active_store.read_published("fact_population")
    hh_doc = active_store.read_published("fact_households")
    impact_doc = active_store.read_published("fact_impact")

    pop_by_code = _latest_by_code(pop_doc, key_field="year")
    hh_by_code = _latest_by_code(hh_doc, key_field="period")
    impact_by_code = _latest_by_code(impact_doc, key_field="fetched_at")

    target_cols = list(itemized_logistics.TARGET_COLUMNS)
    target_set = set(target_cols)

    valid_rows: list[dict[str, Any]] = []
    dropped: dict[str, int] = {}
    seen_keys: set[tuple[str, str, str, str, str, str]] = set()
    categories_seen: set[str] = set()
    subgroups_seen: set[str] = set()

    for row in needs_doc.get("rows", []):
        ok, reason = _is_valid_adm4_row(row)
        if not ok:
            dropped[reason] = dropped.get(reason, 0) + 1
            continue
        dkey = _row_dedup_key(row)
        if dkey in seen_keys:
            dropped["duplicate_key"] = dropped.get("duplicate_key", 0) + 1
            continue
        seen_keys.add(dkey)
        categories_seen.add(str(row.get("category_code") or ""))
        subgroups_seen.add(str(row.get("subgroup_code") or ""))
        valid_rows.append(dict(row))

    by_village: dict[str, list[dict[str, Any]]] = {}
    for row in valid_rows:
        by_village.setdefault(str(row["admin_code"]).upper(), []).append(row)

    records: list[dict[str, Any]] = []
    eligible_training_rows = 0
    model_mapped_villages = 0

    for code in sorted(by_village):
        vrows = by_village[code]
        pop_row = pop_by_code.get(code)
        hh_row = hh_by_code.get(code)
        imp_row = impact_by_code.get(code)

        total_pop = float(pop_row["value"]) if pop_row and pop_row.get("value") is not None else None
        dukcapil_kk = float(hh_row["value"]) if hh_row and hh_row.get("value") is not None else None
        affected_kk = float(imp_row["value"]) if imp_row and imp_row.get("value") is not None else None
        damage_count = float(imp_row["damage_count"]) if imp_row and imp_row.get("damage_count") is not None else None

        sadd_targets_est: dict[str, float] = {}
        sadd_targets_real: dict[str, float] = {}
        for r in vrows:
            cat = str(r.get("category_code") or "")
            if cat not in target_set:
                continue
            if str(r.get("subgroup_code") or "") != "umum" and cat in sadd_targets_est:
                continue
            sec = str(r.get("section") or "")
            val = float(r["value"])
            if sec == "estimasi":
                sadd_targets_est[cat] = val
            elif sec == "bencana" and val > 0:
                sadd_targets_real[cat] = val

        if sadd_targets_est or sadd_targets_real:
            model_mapped_villages += 1

        has_all_features = all(v is not None and v > 0 for v in (damage_count, affected_kk, total_pop))
        has_observed_target = bool(sadd_targets_real)
        supervised_eligible = bool(has_all_features and has_observed_target)
        if supervised_eligible:
            eligible_training_rows += 1

        records.append(
            {
                "admin_code": code,
                "desa": vrows[0].get("desa", ""),
                "kecamatan": vrows[0].get("kecamatan", ""),
                "kabupaten": vrows[0].get("kabupaten", ""),
                "provinsi": vrows[0].get("provinsi", ""),
                "sadd_rows_count": len(vrows),
                "sadd_categories_count": len({r.get("category_code") for r in vrows}),
                "sadd_subgroups_count": len({r.get("subgroup_code") for r in vrows}),
                "features": {
                    "damage_count": damage_count,
                    "affected_kk": affected_kk,
                    "total_population": total_pop,
                    "dukcapil_total_kk": dukcapil_kk,
                    "disaster_type": vrows[0].get("disaster_type", "unspecified"),
                    "severity_level": None,
                    "emergency_duration": 7,
                    "vulnerability_idx": None,
                },
                "feature_status": "complete" if has_all_features else "incomplete_missing_impact",
                "targets_estimasi": sadd_targets_est,
                "targets_reported_need": sadd_targets_real,
                "target_label_kind": "reported_need" if has_observed_target else "calculator_estimate_not_ground_truth",
                "supervised_target_eligible": supervised_eligible,
            }
        )

    needs_meta = needs_doc.get("meta") or {}
    fp_payload = {
        "fact_needs_batch_id": needs_meta.get("batch_id", ""),
        "fact_needs_sha256": needs_meta.get("payload_sha256", ""),
        "fact_population_batch_id": (pop_doc or {}).get("meta", {}).get("batch_id", ""),
        "fact_households_batch_id": (hh_doc or {}).get("meta", {}).get("batch_id", ""),
        "valid_adm4_rows": len(valid_rows),
        "villages": len(records),
        "categories": sorted(categories_seen),
        "subgroups": sorted(subgroups_seen),
    }
    dataset_sha256 = hashlib.sha256(
        json.dumps(fp_payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    batch_tag = str(needs_meta.get("batch_id") or "nobatch")
    dataset_version = f"sadd-dnn-{batch_tag}-{dataset_sha256[:12]}"

    cap = region_prediction.model_capability()
    manifest = {
        "dataset_version": dataset_version,
        "dataset_sha256": dataset_sha256,
        "created_at": iso_now(),
        "model_id": DNN_MODEL_ID,
        "model_artifact": DNN_ARTIFACT_NAME,
        "model_loaded": bool(cap.get("loaded")),
        "model_input_features": list(DNN_INPUT_FEATURES),
        "model_output_columns": target_cols,
        "upstream": fp_payload,
        "counts": {
            "raw_fact_needs_rows": len(needs_doc.get("rows", [])),
            "valid_adm4_rows": len(valid_rows),
            "dropped_rows": dropped,
            "villages_total": len(records),
            "villages_mapped_to_model_items": model_mapped_villages,
            "categories_discovered": len(categories_seen),
            "subgroups_discovered": len(subgroups_seen),
            "supervised_training_eligible_villages": eligible_training_rows,
        },
        "training_policy": {
            "auto_retrain_on_ingest": False,
            "sadd_estimasi_is_ground_truth": False,
            "model_replacement_gate": "requires_observed_targets_and_acceptance_evaluation",
            "production_architecture_only": "DNN (model_logistics.h5); ANN/MLP/DCN excluded",
        },
        "data_ready_for_supervised_training": eligible_training_rows > 0,
    }

    if persist:
        base = Path(output_root) if output_root is not None else (active_store.paths.root / "exports" / "dnn_datasets")
        out_dir = base / dataset_version
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        (out_dir / "dataset.json").write_text(json.dumps({"manifest": manifest, "records": records}, ensure_ascii=False), encoding="utf-8")
        manifest["dataset_dir"] = str(out_dir)

    return manifest


def evaluate_dnn_against_sadd(
    store: IntegrationStore | None = None,
    *,
    output_root: Path | None = None,
) -> dict[str, Any]:
    from services import region_prediction

    manifest = build_sadd_dnn_dataset(store, output_root=output_root, persist=True)
    cap = region_prediction.model_capability()
    eligible = manifest.get("counts", {}).get("supervised_training_eligible_villages", 0)
    eval_report = {
        "evaluated_at": iso_now(),
        "dataset_version": manifest.get("dataset_version", ""),
        "dataset_sha256": manifest.get("dataset_sha256", ""),
        "model_id": DNN_MODEL_ID,
        "model_artifact": DNN_ARTIFACT_NAME,
        "model_loaded": bool(cap.get("loaded")),
        "model_output_dim": len(cap.get("output_item_codes", [])),
        "supervised_eligible_villages": eligible,
        "retraining_triggered": False,
        "production_model_replaced": False,
        "acceptance_status": (
            "ready_for_evaluation"
            if eligible > 0 and cap.get("loaded")
            else "blocked_no_observed_impact_or_reported_target"
        ),
        "reason": (
            "All prerequisites satisfied"
            if eligible > 0 and cap.get("loaded")
            else "SADD estimasi rows are calculator formulas (not distribution ground truth) and fact_impact is absent; production DNN model_logistics.h5 preserved unchanged."
        ),
    }
    ds_dir = manifest.get("dataset_dir")
    if ds_dir:
        Path(ds_dir, "evaluation.json").write_text(json.dumps(eval_report, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"manifest": manifest, "evaluation": eval_report}
