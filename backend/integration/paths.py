"""Filesystem layout and clock for the additive integration store.

Layout (all under ``backend/integration_store`` by default)::

    integration_store/
      registry/desa_index.json        read-only cache of batas_desa codes
      staging/<dataset>/<batch_id>/   isolated landing area, never served
      published/<dataset>.json        last validated dataset (atomic replace)
      backups/<dataset>/<batch_id>.json
      audit/sync_run.jsonl            one line per import attempt
      audit/sadd_imports.jsonl        per-file SADD provenance ledger
      originals/<batch_id>/           byte-exact copies of accepted exports
      quarantine/<batch_id>/          byte-exact copies of refused exports
      imports/<batch_id>/summary.json per-batch import report
      state/provenance.json           last accepted batch per dataset
      state/locks/                    duplicate-run prevention

The store is deliberately *outside* ``backend/output`` and ``backend/model``:
those trees belong to the running application and are read-only here.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:  # Windows often ships without the IANA tz database
    from zoneinfo import ZoneInfo

    JAKARTA: timezone | ZoneInfo = ZoneInfo("Asia/Jakarta")
except Exception:  # pragma: no cover - depends on host tzdata
    JAKARTA = timezone(timedelta(hours=7), "WIB")

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_STORE_ROOT = BACKEND_DIR / "integration_store"

# Trees the integration layer must never write into.
PROTECTED_TREES = (BACKEND_DIR / "output", BACKEND_DIR / "model")

ENV_STORE_ROOT = "SDSS_INTEGRATION_STORE"


class ProtectedPathError(ValueError):
    """Raised when a store path would land inside an application-owned tree."""


def now_jakarta() -> datetime:
    """Current time in Asia/Jakarta (Phase 1 finding A10 / principle P8)."""
    return datetime.now(JAKARTA)


def iso_now() -> str:
    """ISO-8601 timestamp with explicit +07:00 offset."""
    return now_jakarta().isoformat(timespec="seconds")


def resolve_store_root(explicit: str | os.PathLike[str] | None = None) -> Path:
    """Resolve the store root, honouring the env var used by the CLI."""
    if explicit is not None:
        root = Path(explicit)
    elif os.environ.get(ENV_STORE_ROOT):
        root = Path(os.environ[ENV_STORE_ROOT])
    else:
        root = DEFAULT_STORE_ROOT
    return root.expanduser().resolve()


@dataclass(frozen=True)
class StorePaths:
    root: Path

    @classmethod
    def at(cls, root: str | os.PathLike[str] | None = None) -> "StorePaths":
        resolved = resolve_store_root(root)
        for protected in PROTECTED_TREES:
            if resolved == protected or protected in resolved.parents:
                raise ProtectedPathError(
                    f"store root {resolved} is inside protected tree {protected}"
                )
        return cls(root=resolved)

    @property
    def registry(self) -> Path:
        return self.root / "registry"

    @property
    def staging(self) -> Path:
        return self.root / "staging"

    @property
    def published(self) -> Path:
        return self.root / "published"

    @property
    def backups(self) -> Path:
        return self.root / "backups"

    @property
    def audit(self) -> Path:
        return self.root / "audit"

    @property
    def state(self) -> Path:
        return self.root / "state"

    @property
    def locks(self) -> Path:
        return self.state / "locks"

    @property
    def provenance_file(self) -> Path:
        return self.state / "provenance.json"

    @property
    def audit_log(self) -> Path:
        return self.audit / "sync_run.jsonl"

    @property
    def desa_index(self) -> Path:
        return self.registry / "desa_index.json"
    @property
    def kemendagri_crosswalk(self) -> Path:
        return self.registry / "kemendagri_crosswalk.json"

    def dataset_staging(self, dataset: str) -> Path:
        _check_name(dataset)
        return self.staging / dataset

    def published_file(self, dataset: str) -> Path:
        _check_name(dataset)
        return self.published / f"{dataset}.json"

    def backup_dir(self, dataset: str) -> Path:
        _check_name(dataset)
        return self.backups / dataset

    @property
    def originals(self) -> Path:
        return self.root / "originals"

    @property
    def quarantine(self) -> Path:
        return self.root / "quarantine"

    @property
    def imports(self) -> Path:
        return self.root / "imports"

    @property
    def sadd_ledger(self) -> Path:
        return self.audit / "sadd_imports.jsonl"

    def original_dir(self, batch_id: str) -> Path:
        return self.originals / _safe_component(batch_id)

    def quarantine_dir(self, batch_id: str) -> Path:
        return self.quarantine / _safe_component(batch_id)

    def import_dir(self, batch_id: str) -> Path:
        return self.imports / _safe_component(batch_id)

    def ensure(self) -> "StorePaths":
        for directory in (
            self.root,
            self.registry,
            self.staging,
            self.published,
            self.backups,
            self.audit,
            self.state,
            self.locks,
            self.originals,
            self.quarantine,
            self.imports,
        ):
            directory.mkdir(parents=True, exist_ok=True)
        return self


def _safe_component(name: str) -> str:
    """Batch ids name directories; reject traversal and separators."""
    if not name or name in (".", "..") or any(
        ch in name for ch in ("/", "\\", ":", "\0")
    ):
        raise ValueError(f"unsafe batch id: {name!r}")
    return name


def _check_name(name: str) -> None:
    """Dataset ids become path components; keep them boring."""
    if not name or not name.replace("_", "").isalnum() or name != name.lower():
        raise ValueError(f"invalid dataset name: {name!r}")

def atomic_replace(
    tmp: str | os.PathLike[str],
    path: str | os.PathLike[str],
    *,
    attempts: int = 20,
    pause: float = 0.05,
) -> None:
    """``os.replace`` that survives a transient Windows sharing violation.

    On Windows another process holding the destination open (editor, indexer,
    a lingering reader) makes ``os.replace`` fail with ``WinError 5``, a
    *transient* condition rather than a bad path. Retry that specific error a
    bounded number of times; anything else, or a persistent lock, propagates.
    """
    import time

    for attempt in range(1, attempts + 1):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == attempts:
                raise
            time.sleep(pause * attempt)
