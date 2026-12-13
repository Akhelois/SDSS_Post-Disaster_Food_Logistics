from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass
class ModelVersionRecord:
    version: str
    artifact_path: str
    dataset_fingerprint: str
    supported_targets: list[str]
    metrics: dict[str, dict[str, float]]
    promoted: bool = False
    created_at: str = ""


class DynamicModelRegistry:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.registry_file = self.root / "registry.json"
        self.active_version: str | None = None
        self.versions: dict[str, ModelVersionRecord] = {}
        if self.registry_file.exists():
            self.load()

    def load(self) -> None:
        if not self.registry_file.exists():
            return
        data = json.loads(self.registry_file.read_text(encoding="utf-8"))
        self.active_version = data.get("active_version")
        self.versions = {
            ver: ModelVersionRecord(**raw)
            for ver, raw in (data.get("versions") or {}).items()
        }

    def save(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        payload = {
            "active_version": self.active_version,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "versions": {ver: asdict(rec) for ver, rec in sorted(self.versions.items())},
        }
        self.registry_file.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    def register_and_promote(
        self,
        version: str,
        artifact_path: str,
        dataset_fingerprint: str,
        supported_targets: list[str],
        metrics: dict[str, dict[str, float]],
        *,
        max_mae: float | None = None,
    ) -> bool:
        passed = bool(supported_targets)
        if passed and max_mae is not None:
            for tid in supported_targets:
                m = metrics.get(tid, {})
                if m.get("mae", float("inf")) > max_mae:
                    passed = False
                    break
        rec = ModelVersionRecord(
            version=version,
            artifact_path=artifact_path,
            dataset_fingerprint=dataset_fingerprint,
            supported_targets=list(supported_targets),
            metrics=metrics,
            promoted=passed,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        self.versions[version] = rec
        if passed:
            self.active_version = version
        self.save()
        return passed

    def active_record(self) -> ModelVersionRecord | None:
        if not self.active_version:
            return None
        return self.versions.get(self.active_version)

    def supports_target(self, target_id: str) -> bool:
        rec = self.active_record()
        if rec is None or not rec.promoted:
            return False
        return target_id in rec.supported_targets
