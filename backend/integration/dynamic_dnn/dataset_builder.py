from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

import numpy as np


@dataclass
class DatasetSplit:
    target_id: str
    X_train: np.ndarray
    y_train: np.ndarray
    X_val: np.ndarray
    y_val: np.ndarray
    X_test: np.ndarray
    y_test: np.ndarray
    quarantined_count: int = 0
    feature_names: tuple[str, ...] = ("population", "households", "affected_kk", "damage_count")
    dataset_fingerprint: str = ""
    admin_groups: dict[str, list[str]] = field(default_factory=dict)


def _split_bucket(group_key: str) -> str:
    digest = hashlib.sha256(group_key.encode("utf-8")).hexdigest()
    val = int(digest[:8], 16) % 100
    if val < 70:
        return "train"
    if val < 85:
        return "val"
    return "test"


def build_training_dataset(
    target_id: str,
    rows: Sequence[Mapping[str, Any]],
    *,
    population_by_admin: Mapping[str, float],
    households_by_admin: Mapping[str, float],
    impact_by_admin: Mapping[str, Mapping[str, float]] | None = None,
) -> DatasetSplit:
    impact_map = impact_by_admin or {}
    buckets: dict[str, tuple[list[list[float]], list[float], list[str]]] = {
        "train": ([], [], []),
        "val": ([], [], []),
        "test": ([], [], []),
    }
    quarantined = 0

    for row in rows:
        adm = str(row.get("admin_code") or "").strip()
        val = row.get("value")
        if not adm or val is None or not isinstance(val, (int, float)) or val < 0:
            quarantined += 1
            continue
        pop = population_by_admin.get(adm)
        hh = households_by_admin.get(adm)
        if pop is None and hh is None:
            quarantined += 1
            continue
        imp = impact_map.get(adm, {})
        feat = [
            float(pop or 0.0),
            float(hh or 0.0),
            float(imp.get("affected_kk", 0.0)),
            float(imp.get("damage_count", 0.0)),
        ]
        group_key = adm[:6] if len(adm) >= 6 else adm
        split_name = _split_bucket(group_key)
        buckets[split_name][0].append(feat)
        buckets[split_name][1].append(float(val))
        buckets[split_name][2].append(adm)

    def _arr_x(lst: list[list[float]]) -> np.ndarray:
        return np.array(lst, dtype=np.float32) if lst else np.zeros((0, 4), dtype=np.float32)

    def _arr_y(lst: list[float]) -> np.ndarray:
        return np.array(lst, dtype=np.float32) if lst else np.zeros((0,), dtype=np.float32)

    fp_raw = f"{target_id}:{len(buckets['train'][0])}:{len(buckets['val'][0])}:{len(buckets['test'][0])}"
    return DatasetSplit(
        target_id=target_id,
        X_train=_arr_x(buckets["train"][0]),
        y_train=_arr_y(buckets["train"][1]),
        X_val=_arr_x(buckets["val"][0]),
        y_val=_arr_y(buckets["val"][1]),
        X_test=_arr_x(buckets["test"][0]),
        y_test=_arr_y(buckets["test"][1]),
        quarantined_count=quarantined,
        dataset_fingerprint=hashlib.sha256(fp_raw.encode("utf-8")).hexdigest()[:16],
        admin_groups={k: v[2] for k, v in buckets.items()},
    )
