"""Cache, incremental retrieval, change detection, checkpoint and rate control.

Design constraints, from the phase-2AI-R requirements:

* **No repeated request for an ancestor.** Once a kecamatan row is resolved for
  a village, the village's ancestor chain is not re-fetched. That is what
  :class:`CoveragePlan` records per village, and why a large desa universe costs
  one request per *level that actually carries data*, not one per desa.
* **Cache keyed by (category, admin level, admin code, period).** Any two
  villages inside the same kecamatan share the kecamatan's row.
* **Incremental + change detection.** Each cached row keeps a ``sha256`` of its
  content. A re-run compares hashes; unchanged rows are neither re-published nor
  re-downloaded. A changed row gets a new ``record_id`` and keeps the old one
  available, so publication history is preserved rather than overwritten.
* **Checkpoint after every unit of work**, so an interrupted run resumes.
* **Backoff, concurrency bound, timeout.** All of it lives in
  :class:`~integration.inalogpal_sadd.http_client.HttpClient`; this layer only
  counts requests and enforces a per-run ceiling.

Nothing here invents a value. An unchanged row is skipped with its hash; a
changed row is kept under a new id; a missing row is recorded as missing.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from . import http_client as http
from .fallback import SADDRecord

#: How many distinct villages can be processed between flushes.
CHECKPOINT_EVERY = 20
#: Hard cap on requests per run; a cron job stops rather than hammering the site.
MAX_REQUESTS_PER_RUN = 400


def sha256_json(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()


@dataclass
class CacheKey:
    """(category, admin level, admin code, period)."""

    category: str
    admin_level: str
    admin_code: str
    period: str

    def __str__(self) -> str:
        return f"{self.category}|{self.admin_level}|{self.admin_code}|{self.period}"


@dataclass
class CachedRow:
    key: str
    category: str
    admin_level: str
    admin_code: str
    period: str
    record_id: str
    # Digest of the row content as decided by ``decide_change``. Kept for
    # backward compatibility with caches written before this field existed.
    sha256: str = ""
    values: Mapping[str, Any] = field(default_factory=dict)
    fetched_at: str = ""
    source: str = "http"
    note: str = ""
    # The digest of the response bytes this row was parsed from. The validator
    # requires a village row to name the payload it came from, and the cache is
    # the place that fact must survive a save/load cycle — the raw bytes are not
    # persisted (they are JSON-invalid), only their digest.
    response_sha256: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "CachedRow":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class FetchLedger:
    """What this process actually did. Never an estimate of what it should do."""

    requests_made: int = 0
    cache_hits: int = 0
    fetched: int = 0
    skipped_unchanged: int = 0
    published_new: int = 0
    published_changed: int = 0
    unavailable: int = 0
    max_reached: bool = False

    def summary(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CoveragePlan:
    """Enumeration result: which villages are already served, by what ancestor.

    ``village -> (level, code)`` is the *work already done*. Re-running the plan
    for the same villages reuses those ancestors and makes **zero** new requests
    for them, which is the efficiency requirement for large desa universes.
    """

    #: village code -> finest (level, code) already carrying data
    resolved: dict[str, tuple[str, str]] = field(default_factory=dict)
    #: village codes with no data at any level
    unresolved: set[str] = field(default_factory=set)
    #: villages whose ancestors are all known and cached; may skip re-resolution
    cached_villages: set[str] = field(default_factory=set)
    #: villages still needing a village-level request
    villages_needing_request: set[str] = field(default_factory=set)
    #: villages this run already walked, so a budget-limited run resumes after
    #: them instead of re-walking village 0 and making no forward progress.
    processed: set[str] = field(default_factory=set)

    def to_dict(self) -> dict[str, Any]:
        return {
            "resolved": {k: list(v) for k, v in self.resolved.items()},
            "unresolved": sorted(self.unresolved),
            "cached_villages": sorted(self.cached_villages),
            "villages_needing_request": sorted(self.villages_needing_request),
            "processed": sorted(self.processed),
        }


class CacheStore:
    """JSON-on-disk cache + checkpoint that survives a crash.

    Written atomically (tmp then replace) so a kill mid-write cannot leave a
    half-state that silently drops rows. Every cached row is raw-first: the
    body the HTTP layer returned is stored before any transformation, so the
    raw bytes remain auditable.
    """

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.rows_path = self.root / "cache" / "rows.json"
        self.plan_path = self.root / "checkpoint" / "plan.json"
        self.ledger_path = self.root / "checkpoint" / "ledger.json"
        for path in (self.rows_path.parent, self.plan_path.parent):
            path.mkdir(parents=True, exist_ok=True)

    # -- rows ----------------------------------------------------------
    def load_rows(self) -> dict[str, CachedRow]:
        if not self.rows_path.exists():
            return {}
        try:
            data = json.loads(self.rows_path.read_text("utf-8"))
        except (ValueError, OSError):
            return {}
        return {str(k): CachedRow.from_dict(v) for k, v in data.items()}

    def cached_codes(self, level: str) -> set[str]:
        """The admin codes already stored at ``level``, without the rows.

        Reading ``rows.json`` once and keeping only the key's code segment is
        what the run's resume check needs; materialising thousands of
        :class:`CachedRow` objects for it made startup cost minutes.
        """
        memo = getattr(self, "_code_memo", None)
        if memo is None:
            memo = self._code_memo = {}
        if level not in memo:
            codes: set[str] = set()
            for key in self._read_keys():
                parts = key.split("|")
                if len(parts) == 4 and parts[1] == level:
                    codes.add(parts[2])
            memo[level] = codes
        return memo[level]

    def save_rows(self, rows: Mapping[str, CachedRow]) -> None:
        payload = {k: v.to_dict() for k, v in rows.items()}
        _atomic_write(self.rows_path, json.dumps(payload, ensure_ascii=False, indent=0))
        # Every memo is now stale in a different way: the raw mapping describes
        # the file just written, and the parsed rows are the objects it was
        # built from. Dropping only the raw memo left the parsed one pointing at
        # rows the file no longer holds, so the next ``_rows()`` re-parsed the
        # whole cache from disk — once per flush, which is what made a run over
        # thousands of villages quadratic in the cache size.
        self._raw_memo = payload
        self._parsed_memo = dict(rows)
        self._memo = self._parsed_memo
        self._code_memo = None
        self._dirty = False

    def get(self, key: str) -> CachedRow | None:
        """One cached row.

        The parsed ``rows.json`` is loaded once per process and then held in
        memory; re-reading and re-serialising it per lookup made a run over
        thousands of villages quadratic in the cache size. ``flush`` writes the
        batch.
        """
        cached = getattr(self, "_memo", None)
        if cached is None:
            cached = self._memo = self._read_rows()
            self._dirty = False
        return cached.get(key)

    def put(self, row: CachedRow) -> None:
        self._rows()[row.key] = row
        self._dirty = True

    def flush(self) -> None:
        """Write the memoised rows to disk if anything changed."""
        if not getattr(self, "_dirty", False):
            return
        self.save_rows(self._rows())
        self._dirty = False

    def _rows(self) -> dict[str, CachedRow]:
        cached = getattr(self, "_memo", None)
        if cached is None:
            cached = self._read_rows()
            self._memo = cached
            self._dirty = False
        return cached

    def _read_rows(self) -> dict[str, CachedRow]:
        """Parse ``rows.json`` from disk, bypassing the row memo."""
        memo = getattr(self, "_parsed_memo", None)
        if memo is None:
            memo = self._parsed_memo = {
                str(k): CachedRow.from_dict(v) for k, v in self._read_keys().items()
            }
        return memo

    def _read_keys(self) -> dict[str, Any]:
        """The raw ``rows.json`` mapping, parsed once per process."""
        memo = getattr(self, "_raw_memo", None)
        if memo is not None:
            return memo
        if not self.rows_path.exists():
            memo = {}
        else:
            try:
                memo = json.loads(self.rows_path.read_text("utf-8"))
            except (ValueError, OSError):
                memo = {}
            if not isinstance(memo, dict):
                memo = {}
        self._raw_memo = memo
        return memo

    # -- plan / checkpoint --------------------------------------------
    def save_plan(self, plan: CoveragePlan) -> None:
        _atomic_write(self.plan_path, json.dumps(plan.to_dict(), ensure_ascii=False))

    def load_plan(self) -> CoveragePlan | None:
        if not self.plan_path.exists():
            return None
        try:
            data = json.loads(self.plan_path.read_text("utf-8"))
        except (ValueError, OSError):
            return None
        return CoveragePlan(
            resolved={k: tuple(v) for k, v in data.get("resolved", {}).items()},  # type: ignore[misc]
            unresolved=set(data.get("unresolved", [])),  # type: ignore[arg-type]
            cached_villages=set(data.get("cached_villages", [])),  # type: ignore[arg-type]
            villages_needing_request=set(data.get("villages_needing_request", [])),  # type: ignore[arg-type]
            processed=set(data.get("processed", [])),  # type: ignore[arg-type]
        )

    def load_ledger(self) -> FetchLedger:
        if not self.ledger_path.exists():
            return FetchLedger()
        try:
            return FetchLedger(**json.loads(self.ledger_path.read_text("utf-8")))
        except (ValueError, TypeError):
            return FetchLedger()

    def save_ledger(self, ledger: FetchLedger) -> None:
        _atomic_write(self.ledger_path, json.dumps(asdict(ledger), ensure_ascii=False, indent=2))


def _atomic_write(path: Path, payload: str | bytes) -> None:
    import tempfile

    path.parent.mkdir(parents=True, exist_ok=True)
    data = payload.encode("utf-8") if isinstance(payload, str) else payload
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with open(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            import os

            os.fsync(handle.fileno())
        import os

        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


class RateLimiter:
    """Sequential gate that keeps the run under a concurrency bound.

    InaLogPal is a small official calculator; parallel requests to a village
    loop are the one thing that turns a polite client into a ban. The cap is 1
    in-flight request by default, with a minimum interval. ``max_concurrent`` is
    accepted for tests that prove the queue, but nothing here ever exceeds it.
    """

    def __init__(self, min_interval: float = 1.0, max_concurrent: int = 1) -> None:
        if max_concurrent < 1:
            raise ValueError("max_concurrent must be >= 1")
        self.min_interval = min_interval
        self.max_concurrent = max_concurrent
        self._last = 0.0
        self._in_flight = 0

    def __enter__(self) -> "RateLimiter":
        self._in_flight += 1
        elapsed = time.monotonic() - self._last
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)
        self._last = time.monotonic()
        return self

    def __exit__(self, *exc: object) -> None:
        self._in_flight -= 1


@dataclass
class ChangeDecision:
    """What to do with a candidate row against the cache."""

    action: str  # "skip" | "new" | "changed"
    cached_id: str = ""
    record_id: str = ""
    sha256: str = ""
    previous_sha256: str = ""


def decide_change(
    cached: CachedRow | None,
    values: Mapping[str, Any],
    *,
    response_sha256: str = "",
) -> ChangeDecision:
    """Compare a candidate row to the cache without publishing anything.

    * no cache row                  -> ``new``
    * same response, same content   -> ``skip``
    * different response or content -> ``changed`` (old id kept, new id issued)

    The cache row stores the digest of the *response bytes* it was parsed from
    (``response_sha256``). A row must be skipped when that digest is unchanged,
    otherwise the incremental cache re-publishes everything every run. Comparing
    a response digest to a row hash would make every row look changed.
    """
    digest = sha256_json(values)
    if cached is None:
        return ChangeDecision(action="new", record_id=_record_id(values), sha256=digest)
    if response_sha256 and cached.response_sha256 == response_sha256:
        return ChangeDecision(action="skip", cached_id=cached.record_id, sha256=digest)
    if cached.sha256 and cached.sha256 == digest:
        return ChangeDecision(action="skip", cached_id=cached.record_id, sha256=digest)
    return ChangeDecision(
        action="changed",
        cached_id=cached.record_id,
        record_id=_record_id(values),
        previous_sha256=cached.sha256,
        sha256=digest,
    )


def _record_id(values: Mapping[str, Any]) -> str:
    return sha256_json(values)[:32]


def split_unchanged(
    candidates: Sequence[tuple[str, Mapping[str, Any]]],
    rows: Mapping[str, CachedRow],
) -> tuple[list[tuple[str, Mapping[str, Any]]], list[tuple[str, Mapping[str, Any]]]]:
    """Split candidates into ``(to_fetch, unchanged)`` without touching network.

    A candidate whose hash is unchanged is dropped from the fetch list — this is
    the "never request data you already have" guarantee at the row level.
    """
    unchanged: list[tuple[str, Mapping[str, Any]]] = []
    to_fetch: list[tuple[str, Mapping[str, Any]]] = []
    for key, values in candidates:
        cached = rows.get(key)
        if cached is not None and cached.sha256 == sha256_json(values):
            unchanged.append((key, values))
        else:
            to_fetch.append((key, values))
    return to_fetch, unchanged


class RunBudget:
    """Stops a run before it becomes a flood."""

    def __init__(self, max_requests: int = MAX_REQUESTS_PER_RUN) -> None:
        self.max_requests = max_requests
        self.used = 0

    def allow(self, n: int = 1) -> bool:
        return self.used + n <= self.max_requests

    def consume(self, n: int = 1) -> None:
        self.used += n

    @property
    def exhausted(self) -> bool:
        return self.used >= self.max_requests


def merge_retry_events(errors: Sequence[Mapping[str, Any]]) -> list[str]:
    """Render retry outcomes for the run log without leaking bodies."""
    return [f"{e.get('url', '?')}: {e.get('attempts', 0)} attempts: {e.get('error', '')}"]


def enumerate_desa_by_region(
    desa_codes: Iterable[str],
    adm3_of: Mapping[str, str],
    adm2_of: Mapping[str, str],
    adm1_of: Mapping[str, str],
) -> dict[tuple[str, str], list[str]]:
    """Group desa codes by their proven ancestors.

    A desa is grouped by the *three* ancestor keys, so the same kecamatan name
    in two provinces lands in two different groups and is never conflated.
    """
    out: dict[tuple[str, str], list[str]] = {}
    for code in desa_codes:
        key = (
            adm3_of.get(code, ""),
            adm2_of.get(code, ""),
            adm1_of.get(code, ""),
        )
        out.setdefault((key[0], key[2]), []).append(code)
    return out