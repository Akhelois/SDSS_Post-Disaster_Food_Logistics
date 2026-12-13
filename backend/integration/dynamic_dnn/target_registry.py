from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

TARGET_STATUSES = (
    "ready_for_training",
    "training",
    "trained",
    "validated",
    "active_for_inference",
    "insufficient_training_data",
    "missing_features",
    "invalid_target_definition",
)

DEFAULT_MIN_SAMPLES = 30


def build_target_id(
    category_code: str,
    subgroup_code: str,
    section: str,
    horizon: str,
    unit: str,
) -> str:
    return "::".join([
        str(category_code or "").strip().lower(),
        str(subgroup_code or "").strip().lower(),
        str(section or "").strip().lower(),
        str(horizon or "").strip().lower(),
        str(unit or "").strip().lower(),
    ])


@dataclass
class TargetEntry:
    target_id: str
    category_code: str
    subgroup_code: str
    section: str
    horizon: str
    unit: str
    status: str = "insufficient_training_data"
    sample_count: int = 0
    feature_ready_count: int = 0
    unit_conflicts: list[str] = field(default_factory=list)
    reason: str = ""
    version: int = 1
    updated_at: str = ""


class TargetRegistry:
    def __init__(self, registry_path: Path | None = None) -> None:
        self.registry_path = registry_path
        self.targets: dict[str, TargetEntry] = {}
        self.mapping_version: int = 1
        if registry_path and registry_path.exists():
            self.load()

    def load(self) -> None:
        if not self.registry_path or not self.registry_path.exists():
            return
        data = json.loads(self.registry_path.read_text(encoding="utf-8"))
        self.mapping_version = int(data.get("mapping_version", 1))
        self.targets = {}
        for tid, raw in (data.get("targets") or {}).items():
            self.targets[tid] = TargetEntry(**raw)

    def save(self) -> None:
        if not self.registry_path:
            return
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "mapping_version": self.mapping_version,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "targets": {tid: asdict(entry) for tid, entry in sorted(self.targets.items())},
        }
        self.registry_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    def get(self, target_id: str) -> TargetEntry | None:
        return self.targets.get(target_id)

    def set_status(self, target_id: str, status: str, reason: str = "") -> None:
        if status not in TARGET_STATUSES:
            raise ValueError(f"Unsupported target status: {status}")
        entry = self.targets.get(target_id)
        if entry is None:
            return
        entry.status = status
        if reason:
            entry.reason = reason
        entry.updated_at = datetime.now(timezone.utc).isoformat()


def discover_targets_from_fact_needs(
    rows: Sequence[Mapping[str, Any]],
    *,
    feature_admin_codes: set[str] | None = None,
    min_samples: int = DEFAULT_MIN_SAMPLES,
    existing_registry: TargetRegistry | None = None,
) -> TargetRegistry:
    reg = existing_registry or TargetRegistry()
    grouped: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    now = datetime.now(timezone.utc).isoformat()

    for row in rows:
        cat = str(row.get("category_code") or "").strip().lower()
        sub = str(row.get("subgroup_code") or "").strip().lower()
        sec = str(row.get("section") or "").strip().lower()
        hor = str(row.get("horizon") or "").strip().lower()
        unit = str(row.get("calc_unit") or row.get("item_unit") or row.get("unit") or "").strip().lower()
        val = row.get("value")
        adm = str(row.get("admin_code") or "").strip()
        if not cat or not sec:
            continue
        base_key = (cat, sub, sec, hor)
        bucket = grouped.setdefault(base_key, {"units": set(), "valid_rows": 0, "feature_rows": 0})
        if unit:
            bucket["units"].add(unit)
        if val is not None and isinstance(val, (int, float)):
            bucket["valid_rows"] += 1
            if feature_admin_codes is None or adm in feature_admin_codes:
                bucket["feature_rows"] += 1

    for (cat, sub, sec, hor), info in grouped.items():
        units = sorted(info["units"])
        primary_unit = units[0] if units else ""
        tid = build_target_id(cat, sub, sec, hor, primary_unit)
        prev = reg.targets.get(tid)
        if prev and prev.status in ("trained", "validated", "active_for_inference"):
            prev.sample_count = info["valid_rows"]
            prev.feature_ready_count = info["feature_rows"]
            prev.updated_at = now
            continue

        if len(units) > 1 or not primary_unit:
            status = "invalid_target_definition"
            reason = f"Satuan tidak konsisten atau kosong: {units}"
        elif info["valid_rows"] < min_samples:
            status = "insufficient_training_data"
            reason = f"Sampel historis valid ({info['valid_rows']}) < minimum ({min_samples})"
        elif info["feature_rows"] < min_samples:
            status = "missing_features"
            reason = f"Sampel dengan fitur lengkap ({info['feature_rows']}) < minimum ({min_samples})"
        else:
            status = "ready_for_training"
            reason = f"{info['feature_rows']} sampel siap dilatih"

        reg.targets[tid] = TargetEntry(
            target_id=tid,
            category_code=cat,
            subgroup_code=sub,
            section=sec,
            horizon=hor,
            unit=primary_unit,
            status=status,
            sample_count=info["valid_rows"],
            feature_ready_count=info["feature_rows"],
            unit_conflicts=units if len(units) > 1 else [],
            reason=reason,
            version=(prev.version + 1) if prev else 1,
            updated_at=now,
        )
    return reg
