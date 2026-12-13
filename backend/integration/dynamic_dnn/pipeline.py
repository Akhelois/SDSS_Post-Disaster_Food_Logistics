from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from .dataset_builder import build_training_dataset
from .model_registry import DynamicModelRegistry
from .target_registry import (
    TargetRegistry,
    build_target_id,
    discover_targets_from_fact_needs,
)
from .trainer import train_and_evaluate_targets

_LOADED_MODELS: dict[str, Any] = {}


def _latest_by_admin(rows: list[dict[str, Any]]) -> dict[str, float]:
    out: dict[str, float] = {}
    for r in rows:
        adm = str(r.get("admin_code") or "").strip()
        val = r.get("value")
        if adm and isinstance(val, (int, float)):
            out[adm] = float(val)
    return out


def run_dynamic_pipeline(
    store_root: Path,
    *,
    min_samples: int = 30,
    epochs: int = 8,
    max_mae: float | None = None,
) -> dict[str, Any]:
    from integration.paths import StorePaths
    from integration.store import IntegrationStore

    store = IntegrationStore(StorePaths.at(store_root))
    needs_doc = store.read_published("fact_needs")
    pop_doc = store.read_published("fact_population")
    hh_doc = store.read_published("fact_households")

    needs_rows = list((needs_doc or {}).get("rows") or [])
    pop_map = _latest_by_admin(list((pop_doc or {}).get("rows") or []))
    hh_map = _latest_by_admin(list((hh_doc or {}).get("rows") or []))
    feature_admins = set(pop_map.keys()) | set(hh_map.keys())

    reg_dir = Path(store_root) / "model_registry"
    treg_path = reg_dir / "target_registry.json"
    treg = TargetRegistry(treg_path)
    treg = discover_targets_from_fact_needs(
        needs_rows,
        feature_admin_codes=feature_admins,
        min_samples=min_samples,
        existing_registry=treg,
    )
    treg.save()

    ready_ids = [
        tid for tid, e in treg.targets.items()
        if e.status == "ready_for_training"
    ]
    if not ready_ids:
        return {
            "status": "no_ready_targets",
            "discovered": len(treg.targets),
            "ready_for_training": 0,
            "trained": 0,
            "promoted": False,
        }

    grouped_rows: dict[str, list[dict[str, Any]]] = {tid: [] for tid in ready_ids}
    for r in needs_rows:
        tid = build_target_id(
            r.get("category_code", ""),
            r.get("subgroup_code", ""),
            r.get("section", ""),
            r.get("horizon", ""),
            r.get("calc_unit") or r.get("item_unit") or r.get("unit") or "",
        )
        if tid in grouped_rows:
            grouped_rows[tid].append(r)

    splits = {
        tid: build_training_dataset(
            tid,
            rows,
            population_by_admin=pop_map,
            households_by_admin=hh_map,
        )
        for tid, rows in grouped_rows.items()
    }

    mreg = DynamicModelRegistry(reg_dir)
    fp = "|".join(splits[tid].dataset_fingerprint for tid in sorted(splits.keys()))
    active = mreg.active_record()
    if active is not None and active.dataset_fingerprint == fp:
        return {
            "status": "up_to_date",
            "discovered": len(treg.targets),
            "ready_for_training": len(ready_ids),
            "trained": len(active.supported_targets),
            "promoted": True,
            "version": active.version,
        }

    train_res = train_and_evaluate_targets(
        splits,
        mreg,
        epochs=epochs,
        max_mae=max_mae,
    )
    if train_res.get("status") == "trained":
        for tid in train_res.get("supported_targets", []):
            new_status = "active_for_inference" if train_res.get("promoted") else "trained"
            treg.set_status(tid, new_status, f"Model {train_res.get('version')}")
        treg.save()

    return {
        "status": train_res.get("status", "unknown"),
        "discovered": len(treg.targets),
        "ready_for_training": len(ready_ids),
        "trained": len(train_res.get("supported_targets", [])),
        "promoted": bool(train_res.get("promoted")),
        "version": train_res.get("version"),
        "metrics": train_res.get("metrics", {}),
    }


def infer_dynamic_batch(
    store_root: Path,
    target_ids: list[str],
    features: list[float],
) -> dict[str, float]:
    reg_dir = Path(store_root) / "model_registry"
    mreg = DynamicModelRegistry(reg_dir)
    rec = mreg.active_record()
    if rec is None or not rec.promoted:
        return {}
    model = _LOADED_MODELS.get(rec.artifact_path)
    if model is None:
        from tensorflow import keras

        model = keras.models.load_model(rec.artifact_path)
        _LOADED_MODELS[rec.artifact_path] = model
    arr = np.array([features], dtype=np.float32)
    preds = model.predict(arr, verbose=0)
    index_map = {tid: idx for idx, tid in enumerate(rec.supported_targets)}
    out: dict[str, float] = {}
    for tid in target_ids:
        idx = index_map.get(tid)
        if idx is None:
            continue
        if isinstance(preds, list):
            out[tid] = float(preds[idx][0][0])
        else:
            out[tid] = float(preds[0][0])
    return out


def infer_dynamic_target(
    store_root: Path,
    target_id: str,
    features: list[float],
) -> float | None:
    reg_dir = Path(store_root) / "model_registry"
    mreg = DynamicModelRegistry(reg_dir)
    rec = mreg.active_record()
    if rec is None or not rec.promoted or target_id not in rec.supported_targets:
        return None
    idx = rec.supported_targets.index(target_id)
    model = _LOADED_MODELS.get(rec.artifact_path)
    if model is None:
        from tensorflow import keras

        model = keras.models.load_model(rec.artifact_path)
        _LOADED_MODELS[rec.artifact_path] = model
    arr = np.array([features], dtype=np.float32)
    preds = model.predict(arr, verbose=0)
    if isinstance(preds, list):
        return float(preds[idx][0][0])
    return float(preds[0][0])
