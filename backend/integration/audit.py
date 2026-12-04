"""Audit log (append-only) and duplicate-run prevention.

The audit log is JSON-Lines: one self-contained record per import attempt,
successful or not. It is append-only and fsync'd so a crash cannot silently
lose the record of a failed publish.

Duplicate-run prevention uses an exclusive lock file per dataset. A stale lock
(process died) is broken only after its expiry window, and the breaking is
recorded in the audit log rather than hidden.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterator, Mapping

from .paths import StorePaths, iso_now, now_jakarta

DEFAULT_LOCK_TTL_SECONDS = 30 * 60


@dataclass(frozen=True)
class SyncRun:
    """One import/publication attempt."""

    run_id: str
    batch_id: str
    dataset: str
    source: str
    status: str  # success | failed | rejected | skipped_duplicate | dry_run | restored
    started_at: str
    finished_at: str
    rows_read: int = 0
    rows_valid: int = 0
    rows_rejected: int = 0
    dataset_version: str = ""
    file_hash: str = ""
    error: str = ""
    actor: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)


class AuditLog:
    def __init__(self, store: StorePaths) -> None:
        self.store = store

    def append(self, run: SyncRun) -> None:
        self.store.ensure()
        line = json.dumps(run.as_dict(), ensure_ascii=False, sort_keys=True)
        with open(self.store.audit_log, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    def read(self) -> list[dict]:
        """Return every well-formed audit record in file order."""
        if not self.store.audit_log.exists():
            return []
        out: list[dict] = []
        with open(self.store.audit_log, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue  # tolerate a torn last line; never raise on read
        return out

    def last_per_dataset(self) -> dict[str, dict]:
        latest: dict[str, dict] = {}
        for record in self.read():
            latest[record.get("dataset", "")] = record
        return latest


def new_batch_id(prefix: str = "") -> str:
    """Sortable batch id: Jakarta timestamp + short random suffix."""
    stamp = now_jakarta().strftime("%Y%m%dT%H%M%S")
    suffix = uuid.uuid4().hex[:6]
    return f"{prefix}{stamp}-{suffix}" if prefix else f"{stamp}-{suffix}"


class RunLock:
    """Exclusive per-dataset lock with TTL and explicit stale-breach logging."""

    def __init__(
        self,
        store: StorePaths,
        dataset: str,
        *,
        ttl_seconds: int = DEFAULT_LOCK_TTL_SECONDS,
        audit: AuditLog | None = None,
    ) -> None:
        self.path = store.locks / f"{dataset}.lock"
        self.dataset = dataset
        self.ttl_seconds = ttl_seconds
        self.audit = audit
        self.acquired = False

    def __enter__(self) -> "RunLock":
        self.acquire()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.release()

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            {"pid": os.getpid(), "dataset": self.dataset, "at": iso_now()}
        )
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if not self._stale():
                raise RuntimeError(
                    f"dataset {self.dataset} is locked by another run "
                    f"({self.path}); duplicate-run prevention refused"
                )
            stale_pid = self._read_pid()
            os.unlink(self.path)
            self._log_stale_breach(stale_pid)
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        self.acquired = True

    def release(self) -> None:
        if self.acquired and self.path.exists():
            try:
                os.unlink(self.path)
            except OSError:
                pass
        self.acquired = False

    def _stale(self) -> bool:
        try:
            age = time.time() - self.path.stat().st_mtime
        except OSError:
            return True
        return age > self.ttl_seconds

    def _read_pid(self) -> str:
        try:
            return str(json.loads(self.path.read_text(encoding="utf-8")).get("pid", "?"))
        except (OSError, ValueError):
            return "?"

    def _log_stale_breach(self, stale_pid: str) -> None:
        if self.audit is None:
            return
        now = iso_now()
        self.audit.append(
            SyncRun(
                run_id=uuid.uuid4().hex,
                batch_id="",
                dataset=self.dataset,
                source="run_lock",
                status="failed",
                started_at=now,
                finished_at=now,
                error=f"broke stale lock held by pid {stale_pid}",
                details={"lock_path": str(self.path)},
            )
        )


def record(
    *,
    batch_id: str,
    dataset: str,
    source: str,
    status: str,
    started_at: str,
    rows_read: int = 0,
    rows_valid: int = 0,
    rows_rejected: int = 0,
    dataset_version: str = "",
    file_hash: str = "",
    error: str = "",
    actor: str = "",
    details: Mapping[str, Any] | None = None,
) -> SyncRun:
    return SyncRun(
        run_id=uuid.uuid4().hex,
        batch_id=batch_id,
        dataset=dataset,
        source=source,
        status=status,
        started_at=started_at,
        finished_at=iso_now(),
        rows_read=rows_read,
        rows_valid=rows_valid,
        rows_rejected=rows_rejected,
        dataset_version=dataset_version,
        file_hash=file_hash,
        error=error,
        actor=actor,
        details=dict(details or {}),
    )


def read_log(path: Path) -> list[dict]:
    """Convenience reader for tests/inspection of an arbitrary audit file."""
    if not path.exists():
        return []
    out: list[dict] = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    return out
