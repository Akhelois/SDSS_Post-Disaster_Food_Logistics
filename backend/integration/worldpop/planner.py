"""Deterministic batch planning, pre-flight validation, and resumable index.

Design
------
A **plan** is a pure function of the boundary dataset, the release identity,
and the requested years. Its batches are deterministic: the same inputs give
the same ``batch_id`` set in the same order, so a resumed run regenerates an
identical plan and skips exactly the batches already recorded as complete.

``batch_id`` is content-addressed::

    wpop-<sha256(canonical(features, years, release))[:20]>

where ``features`` is the sorted ``[(ADM4_PCODE, geometry_sha256)]`` list. Any
geometry edit or release change therefore produces new batch ids, which is
what makes "resume only batches whose request identity and geometry hashes
still match" fall out of the id itself.

Completion index
----------------
Recorded batches live under ``<store_root>.worldpop/`` — a sibling of the
integration store root, never inside it, and provably outside
``backend/output/`` / ``backend/model/``. One JSON line per completed batch,
append-only, fsync'd. A line is only trusted when:

* its ``batch_id`` matches the deterministic id, and
* its recorded ``geometry_sha256`` for every feature matches the geometry
  hash the planner computed from the current boundary file, and
* its ``release`` identity matches the current catalogue release.

Old lines are kept for the audit trail; they simply stop matching.

Packing
-------
Constraints come from ``/v3/health`` (recorded in :class:`Limits`): features
per request, vertices per request, pixel budget, body bytes, years per
request. The client-side pixel budget is the measured floor
``Σ max(min_part_size, area_km2 × PIXELS_PER_KM2) × n_years`` with a 20 %
margin below the server cap (§8.1 of the audit).

A feature that is on its own too large (too many vertices) is isolated into a
``geometry_failure`` batch entry: it is recorded as a failure, never silently
dropped.
"""

from __future__ import annotations

import json
import os
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence

from ..paths import atomic_replace
from . import identity

#: Per-path, re-entrant append serialisation (see :func:`_append_lock`).
_APPEND_LOCKS: dict[str, list] = {}
_APPEND_LOCKS_GUARD = threading.Lock()

# --------------------------------------------------------------------------
# API limits
# --------------------------------------------------------------------------
# Values copied from ``/v3/health`` (see docs audit §3.2). ``warn:`` no value
# here is a guess: each is read from the captured health.json.
MIN_PART_SIZE = 262_144
PIXELS_PER_KM2 = 29_800.0
SERVER_PIXEL_CAP = 250_000_000  # anon_max_request_size
CLIENT_PIXEL_BUDGET = 200_000_000  # 20 % margin (§8.1)
MAX_FEATURES = 1_000
MAX_VERTICES = 50_000
MAX_BODY_BYTES = 2_000_000  # proxy patience, not the documented 10 MB (§8.4)
MAX_YEARS = 16

# Geometric constant used only to estimate body size before serialisation.
_BYTES_PER_VERTEX = 24


class PlanError(ValueError):
    """The boundary dataset or request cannot be turned into a safe plan."""


@dataclass(frozen=True)
class Limits:
    max_features: int = MAX_FEATURES
    max_vertices: int = MAX_VERTICES
    pixel_budget: int = CLIENT_PIXEL_BUDGET
    max_body_bytes: int = MAX_BODY_BYTES
    max_years: int = MAX_YEARS


# --------------------------------------------------------------------------
# pre-flight per-feature facts
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class FeatureFact:
    """Pre-flight facts for one desa, measured from the boundary file."""

    adm4: str
    vertex_count: int
    area_km2: float
    geometry_sha256: str
    blob: bytes  # WKB, reused to build the request body

    @property
    def pixel_cost(self) -> float:
        return max(float(MIN_PART_SIZE), self.area_km2 * PIXELS_PER_KM2)

    @property
    def over_vertex_limit(self) -> bool:
        return self.vertex_count > MAX_VERTICES


def pixels_for(features: Sequence[FeatureFact], years: Sequence[int]) -> int:
    return int(round(sum(f.pixel_cost for f in features) * len(years)))


def estimated_body_bytes(features: Sequence[FeatureFact], years: Sequence[int]) -> int:
    vertices = sum(f.vertex_count for f in features)
    per_feature = 120 + 8 * len(years)  # properties/ids/meta overhead
    return int(vertices * _BYTES_PER_VERTEX + len(features) * per_feature + 512)



class _UnionFind:
    """Minimal disjoint-set over ``(adm4, release)`` keys; deterministic roots.

    A ``/population`` fallback may answer one year per request, so coverage of
    a desa arrives in pieces that must be unioned across completion records.
    The root is always the smallest key, so the grouping is a pure function of
    the record set, independent of record order.
    """

    def __init__(self) -> None:
        self._parent: dict[tuple[str, str], tuple[str, str]] = {}

    def find(self, item: tuple[str, str]) -> tuple[str, str]:
        self._parent.setdefault(item, item)
        root = item
        while self._parent[root] != root:
            root = self._parent[root]
        while self._parent[item] != root:  # path compression
            self._parent[item], item = root, self._parent[item]
        return root

    def union(self, left: tuple[str, str], right: tuple[str, str]) -> None:
        a, b = self.find(left), self.find(right)
        if a == b:
            return
        low, high = sorted((a, b))
        self._parent[high] = low

# --------------------------------------------------------------------------
# batch / plan shapes
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Batch:
    """One deterministic API request.

    ``path`` names the acquisition route. ``"batch"`` is the ``/v3/batch``
    endpoint (the default, so existing code and indexes are unchanged);
    ``"population"`` is a single-feature ``/v3/population`` fallback for a desa
    that a ``/batch`` request cannot carry. A fallback batch always holds
    exactly one ``ADM4_PCODE`` — the adapter submits one geometry.
    """

    batch_id: str
    adm4_codes: tuple[str, ...]
    years: tuple[int, ...]
    release: str
    geometry_sha256: Mapping[str, str]
    pixel_cost: int
    vertex_count: int
    estimated_body_bytes: int
    path: str = "batch"

    @property
    def is_empty(self) -> bool:
        return not self.adm4_codes

    @property
    def is_fallback(self) -> bool:
        return self.path == "population"

    def as_dict(self) -> dict:
        return {
            "batch_id": self.batch_id,
            "path": self.path,
            "features": len(self.adm4_codes),
            "years": list(self.years),
            "release": self.release,
            "pixel_cost": self.pixel_cost,
            "vertex_count": self.vertex_count,
            "estimated_body_bytes": self.estimated_body_bytes,
        }

@dataclass(frozen=True)
class Isolation:
    """A desa that cannot be requested at all (structural geometry failure).

    ``years`` records the requested year(s) it was isolated for, kept only as
    diagnostics: a feature is isolated once per plan regardless of how many
    year chunks would otherwise request it.
    """

    adm4: str
    reason: str
    years: tuple[int, ...] = ()

    def with_years(self, years: Sequence[int]) -> "Isolation":
        merged = set(self.years) | {int(y) for y in years}
        return Isolation(self.adm4, self.reason, tuple(sorted(merged)))

    def as_dict(self) -> dict:
        return {"adm4": self.adm4, "reason": self.reason, "years": list(self.years)}

@dataclass
class Plan:
    release: str
    years: tuple[int, ...]
    batches: list[Batch] = field(default_factory=list)
    isolated: list[Isolation] = field(default_factory=list)
    # Single-feature ``/v3/population`` fallbacks for desa a ``/batch`` request
    # cannot carry. Kept separate from ``batches`` so the batch path is exactly
    # as before, and so the completion index records them under their own path.
    fallbacks: list[Batch] = field(default_factory=list)

    def batch_ids(self) -> list[str]:
        return [b.batch_id for b in self.batches + self.fallbacks]

    def summary(self) -> dict:
        return {
            "release": self.release,
            "years": list(self.years),
            "batches": len(self.batches),
            "fallbacks": len(self.fallbacks),
            "isolated": len(self.isolated),
            "features": sum(len(b.adm4_codes) for b in self.batches),
            "total_pixels": sum(b.pixel_cost for b in self.batches),
            "max_body_bytes": max((b.estimated_body_bytes for b in self.batches), default=0),
        }



def batch_signature(
    features: Sequence[tuple[str, str]], years: Sequence[int], release: str
) -> str:
    """Content signature that makes ``batch_id`` deterministic and order-free."""
    payload = {
        "features": [[code, sha] for code, sha in sorted(features)],
        "years": sorted(int(y) for y in years),
        "release": release,
    }
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return identity.sha256_bytes(blob.encode("utf-8"))

def fallback_signature(code: str, geometry_sha256: str, years: Sequence[int], release: str) -> str:
    """Content signature for one ``/population`` fallback (distinct prefix space).

    Keyed on the **earliest** requested year, deliberately *not* on the whole
    year set (Phase 2m F2). The fallback batch still carries every requested
    year, so a single all-year run issues one fallback batch (2 HTTP requests)
    exactly as before; but the id is the same whether that run asked for
    2020–2025 or for 2021 alone, which lets one desa's completion records union
    by ``(ADM4, year, geometry, release)`` and stop a per-year schedule from
    re-requesting years it already holds.
    """
    years = tuple(sorted({int(y) for y in years}))
    payload = {
        "path": "population",
        "features": [[code, geometry_sha256]],
        "first_year": years[0],
        "release": release,
    }
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return identity.sha256_bytes(blob.encode("utf-8"))


def make_fallback_id(signature: str) -> str:
    return f"wpop-pop-{signature[:20]}"


def fallback_key(code: str, year: int, release: str) -> tuple[str, int, str]:
    """The unit of fallback completion: one ``(adm4, year, release)`` key."""
    return (str(code), int(year), str(release))


def _build_fallback(fact: FeatureFact, years: Sequence[int], release: str) -> Batch:
    """A single-feature ``/population`` fallback batch for one isolated desa."""
    signature = fallback_signature(fact.adm4, fact.geometry_sha256, years, release)
    return Batch(
        batch_id=make_fallback_id(signature),
        adm4_codes=(fact.adm4,),
        years=tuple(int(y) for y in sorted(years)),
        release=release,
        geometry_sha256={fact.adm4: fact.geometry_sha256},
        pixel_cost=pixels_for([fact], years),
        vertex_count=fact.vertex_count,
        estimated_body_bytes=estimated_body_bytes([fact], years),
        path="population",
    )



def make_batch_id(signature: str) -> str:
    return f"wpop-{signature[:20]}"


# --------------------------------------------------------------------------
# deterministic packing
# --------------------------------------------------------------------------
def _years_group(years: Sequence[int], limits: Limits) -> tuple[int, ...]:
    """Choose the number of years to amortise the per-feature floor (§8.2)."""
    distinct = tuple(sorted({int(y) for y in years}))
    if not distinct:
        raise PlanError("no years requested")
    for year in distinct:
        if year not in identity.SUPPORTED_YEARS:
            raise PlanError(f"year {year} outside {identity.FIRST_YEAR}-{identity.LAST_YEAR}")
    # One request per year is simplest and matches the first-sync recommendation;
    # grouping is a cost optimisation and must never exceed the API maximum.
    if len(distinct) > limits.max_years:
        raise PlanError(f"{len(distinct)} years exceeds {limits.max_years} per request")
    return distinct


def plan_batches(
    facts: Iterable[FeatureFact],
    *,
    release: str,
    years: Sequence[int],
    limits: Limits | None = None,
    batch_years: int = 1,
) -> Plan:
    """Greedily pack features into deterministic, constraint-respecting batches.

    Ordering is by ``(ADM4_PCODE)`` so the packing is a pure function of the
    input set. Features that individually exceed the vertex limit or cannot fit
    alone are isolated, not dropped.
    """
    limits = limits or Limits()
    all_years = _years_group(years, limits)
    # Group years into request-sized chunks; the *first* chunk holds all years
    # when ``batch_years`` >= len(all_years) (the cost-aware default below).
    year_chunks = _chunk_years(all_years, batch_years, limits)

    ordered = sorted(facts, key=lambda f: f.adm4)
    plan = Plan(release=release, years=all_years)
    isolated_by_code: dict[str, Isolation] = {}

    def isolate(fact: FeatureFact, reason: str, chunk: Sequence[int]) -> None:
        existing = isolated_by_code.get(fact.adm4)
        isolated_by_code[fact.adm4] = (
            existing.with_years(chunk) if existing else Isolation(fact.adm4, reason, tuple(sorted(chunk)))
        )

    for chunk in year_chunks:
        current: list[FeatureFact] = []

        def flush() -> None:
            nonlocal current
            if not current:
                return
            plan.batches.append(_build_batch(current, chunk, release))
            current = []

        for fact in ordered:
            if fact.over_vertex_limit:
                isolate(
                    fact,
                    f"{fact.vertex_count} vertices exceeds the {limits.max_vertices} limit",
                    chunk,
                )
                continue
            candidate = current + [fact]
            if _fits(candidate, chunk, limits):
                current = candidate
                continue
            flush()
            if _fits([fact], chunk, limits):
                current = [fact]
            else:
                isolate(fact, "feature alone exceeds a request constraint", chunk)
        flush()

    # One Isolation per desa across the whole plan, even when several year
    # chunks encountered it. Sorted for a deterministic plan.
    plan.isolated = [isolated_by_code[code] for code in sorted(isolated_by_code)]
    return _apply_fallbacks(plan, ordered, plan.isolated)


def _apply_fallbacks(
    plan: Plan, ordered: Sequence[FeatureFact], isolated: Sequence[Isolation]
) -> Plan:
    """Route every isolated desa through a single-feature ``/population`` batch.

    A desa isolated because it is over the vertex cap, or because it alone
    exceeds a ``/batch`` request constraint, is still a valid polygon that the
    ``/population`` adapter can submit (chunked when needed). Each becomes one
    fallback batch covering all requested years, so a single run issues one
    fallback batch per desa (Phase 2m keeps that; only its id became
    year-independent). The ``isolated`` list is retained as a pre-flight
    ledger; the runner decides from the fallback outcome whether publication
    is safe.
    """
    if not isolated:
        return plan
    by_code = {fact.adm4: fact for fact in ordered}
    plan.fallbacks = [
        _build_fallback(by_code[iso.adm4], plan.years, plan.release)
        for iso in isolated
        if iso.adm4 in by_code
    ]
    return plan


def _chunk_years(
    years: tuple[int, ...], batch_years: int, limits: Limits
) -> list[tuple[int, ...]]:
    size = max(1, min(int(batch_years), limits.max_years, len(years)))
    return [years[i : i + size] for i in range(0, len(years), size)]


def _fits(features: Sequence[FeatureFact], years: Sequence[int], limits: Limits) -> bool:
    if not features:
        return True
    if len(features) > limits.max_features:
        return False
    if sum(f.vertex_count for f in features) > limits.max_vertices:
        return False
    if pixels_for(features, years) > limits.pixel_budget:
        return False
    if estimated_body_bytes(features, years) > limits.max_body_bytes:
        return False
    return True


def _build_batch(
    features: Sequence[FeatureFact], years: Sequence[int], release: str
) -> Batch:
    codes = tuple(f.adm4 for f in features)
    geometry_sha = {f.adm4: f.geometry_sha256 for f in features}
    signature = batch_signature(
        [(f.adm4, f.geometry_sha256) for f in features], years, release
    )
    return Batch(
        batch_id=make_batch_id(signature),
        adm4_codes=codes,
        years=tuple(years),
        release=release,
        geometry_sha256=geometry_sha,
        pixel_cost=pixels_for(features, years),
        vertex_count=sum(f.vertex_count for f in features),
        estimated_body_bytes=estimated_body_bytes(features, years),
    )


# --------------------------------------------------------------------------
# completion index
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class CompletionRecord:
    batch_id: str
    release: str
    years: tuple[int, ...]
    geometry: Mapping[str, str]  # adm4 -> sha
    completed_at_utc: str
    rows: int
    path: str = "batch"

    def matches(self, batch: Batch) -> bool:
        """True only when identity, years and every geometry hash still match."""
        if self.batch_id != batch.batch_id:
            return False
        if self.release != batch.release:
            return False
        if tuple(self.years) != tuple(batch.years):
            return False
        if set(self.geometry) != set(batch.geometry_sha256):
            return False
        return all(
            self.geometry[code] == batch.geometry_sha256[code] for code in self.geometry
        )

    def as_dict(self) -> dict:
        return {
            "batch_id": self.batch_id,
            "path": self.path,
            "release": self.release,
            "years": list(self.years),
            "geometry": dict(self.geometry),
            "completed_at_utc": self.completed_at_utc,
            "rows": self.rows,
        }


@contextmanager
def _append_lock(path: Path) -> Iterator[None]:
    """Serialise appends to ``path`` across processes.

    Held for the write+flush+fsync of a single line, so two runs sharing a
    store cannot interleave a JSON line. Re-entrant within a process.
    """
    key = str(Path(path).resolve())
    with _APPEND_LOCKS_GUARD:
        entry = _APPEND_LOCKS.setdefault(key, [threading.RLock(), 0])
        entry[1] += 1
        depth = entry[1]
    try:
        with entry[0]:
            if depth == 1:
                with _file_lock(path):
                    yield
            else:  # already inside the file lock at an outer depth
                yield
    finally:
        with _APPEND_LOCKS_GUARD:
            entry[1] -= 1


@contextmanager
def _file_lock(path: Path) -> Iterator[None]:
    """An OS advisory lock on a sidecar file, where the platform supports it."""
    lock_path = path.with_name(path.name + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+b") as handle:
        try:
            if os.name == "nt":  # pragma: no cover - Windows-only
                import msvcrt

                handle.seek(0)
                while True:
                    try:
                        msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                        break
                    except OSError:
                        time.sleep(0.05)
                try:
                    yield
                finally:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:  # pragma: no cover - POSIX-only
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            pass


class CompletionIndex:
    """Append-only JSONL completion log under ``<store_root>.worldpop/``.

    Layout::

        <root>.worldpop/
          completed.jsonl           one identity record per batch
          rows/<batch_id>.jsonl     the accepted rows of that batch

    Rows are stored here, not in the integration store, so a resumed run can
    reassemble the full dataset without re-requesting any completed batch and
    without publishing per batch.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._resolved = self.path.resolve()
        self._assert_outside_protected()

    @classmethod
    def for_store(cls, store_root: str | os.PathLike[str]) -> "CompletionIndex":
        root = Path(store_root).expanduser().resolve()
        return cls(root.parent / f"{root.name}.worldpop" / "completed.jsonl")

    @property
    def rows_dir(self) -> Path:
        return self.path.parent / "rows"

    @property
    def missing_dir(self) -> Path:
        return self.path.parent / "missing"

    def _assert_outside_protected(self) -> None:
        # Imported lazily so this module stays importable without the store.
        from ..paths import PROTECTED_TREES

        for tree in PROTECTED_TREES:
            tree = tree.resolve()
            if self._resolved == tree or tree in self._resolved.parents:
                raise PlanError(
                    f"completion index {self._resolved} is inside protected tree {tree}"
                )

    def load(self) -> dict[str, CompletionRecord]:
        """Return ``batch_id -> latest record`` (last write wins per id)."""
        records: dict[str, CompletionRecord] = {}
        if not self.path.exists():
            return records
        with open(self.path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    raw = json.loads(line)
                    record = CompletionRecord(
                        batch_id=raw["batch_id"],
                        release=raw["release"],
                        years=tuple(int(y) for y in raw["years"]),
                        geometry=dict(raw["geometry"]),
                        completed_at_utc=raw["completed_at_utc"],
                        rows=int(raw.get("rows", 0)),
                        path=str(raw.get("path") or "batch"),
                    )
                except (ValueError, KeyError, TypeError):
                    continue  # tolerate a torn line; never trust it silently
                records[record.batch_id] = record
        return records

    def record(
        self,
        batch: Batch,
        *,
        rows: Sequence[Mapping[str, Any]],
        completed_at_utc: str,
        missing: Sequence[Mapping[str, Any]] = (),
    ) -> CompletionRecord:
        """Persist a batch's rows and missing ledger, then its completion line.

        Rows are written before the completion line so a crash between the two
        leaves the batch *incomplete* (its rows are re-fetched), never complete
        with missing rows. The missing ledger is persisted as well: a resumed
        run must prove full coverage without re-requesting the batch, and a
        missing value is recorded as missing, never as a zero.
        """
        self._write_jsonl(self.rows_dir / f"{batch.batch_id}.jsonl", rows)
        self._write_jsonl(self.missing_dir / f"{batch.batch_id}.jsonl", missing)

        record = CompletionRecord(
            batch_id=batch.batch_id,
            release=batch.release,
            years=tuple(batch.years),
            geometry=dict(batch.geometry_sha256),
            completed_at_utc=completed_at_utc,
            rows=len(rows),
            path=batch.path,
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # The completion line is the resume point, so it is written and flushed
        # as a whole line under a lock: two concurrent runs can plan the same
        # pending batch, and an unlocked append interleaves their lines into
        # one unparseable JSON record that the loader then silently skips.
        line = json.dumps(record.as_dict(), sort_keys=True, ensure_ascii=False) + "\n"
        with _append_lock(self.path):
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(line)
                handle.flush()
                os.fsync(handle.fileno())
        return record

    def _write_jsonl(self, path: Path, items: Sequence[Mapping[str, Any]]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".jsonl.tmp")
        with open(tmp, "w", encoding="utf-8") as handle:
            for item in items:
                handle.write(json.dumps(item, sort_keys=True, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        atomic_replace(tmp, path)

    def rows_for(self, batch_id: str) -> list[dict]:
        return self._read_jsonl(self.rows_dir / f"{batch_id}.jsonl")

    def missing_for(self, batch_id: str) -> list[dict]:
        return self._read_jsonl(self.missing_dir / f"{batch_id}.jsonl")

    @staticmethod
    def _read_jsonl(path: Path) -> list[dict]:
        if not path.exists():
            return []
        items: list[dict] = []
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if line:
                    items.append(json.loads(line))
        return items

    def completed_batch_ids(self, plan: Plan) -> set[str]:
        """Batch ids in ``plan`` that a current, matching completion covers."""
        return set(self.matching(plan))

    def matching(self, plan: Plan) -> dict[str, CompletionRecord]:
        """``batch_id -> record`` for every plan batch still covered by complete data.

        The batch path matches exactly by ``batch_id`` (as before). A
        ``/population`` fallback is matched by **per-year union** (Phase 2m
        F2): its covered years are the union of every record that shares its
        ``(adm4, geometry, release)``, so a per-year schedule reuses the years
        it already holds instead of re-requesting the desa under a different
        multi-year id. The reported record is the latest covering record, so
        ``skipped_batches`` and audit names stay meaningful.
        """
        known = self.load()
        done: dict[str, CompletionRecord] = {}
        for batch in plan.batches:
            record = known.get(batch.batch_id)
            if record is not None and record.matches(batch) and self._rows_exist(batch.batch_id):
                done[batch.batch_id] = record
        for batch in plan.fallbacks:
            history = self._fallback_history(batch)
            if self._fallback_years_cover(history, batch):
                done[batch.batch_id] = history[-1]
        return done

    def fallback_coverage(
        self, batch: Batch
    ) -> tuple[set[int], set[int]]:
        """``(covered_years, missing_years)`` for one fallback batch, unioned.

        A year is covered only when a record for the same ``(adm4, geometry,
        release)`` lists it in ``years`` **and** persists it as a row or a
        missing entry. A partial response — an acquired year with no list entry,
        or a listed year with no row and no missing entry — is not coverage.
        """
        covered: set[int] = set()
        missing_years: set[int] = set()
        for record in self._fallback_history(batch):
            rows = {int(r["year"]) for r in self.rows_for(record.batch_id) if str(r["adm4"]) == batch.adm4_codes[0]}
            absent = {
                int(m["year"])
                for m in self.missing_for(record.batch_id)
                if str(m["adm4"]) == batch.adm4_codes[0]
            }
            for year in record.years:
                if int(year) in rows:
                    covered.add(int(year))
                elif int(year) in absent:
                    missing_years.add(int(year))
                    covered.add(int(year))
        return covered, missing_years

    def _fallback_history(self, batch: Batch) -> list[CompletionRecord]:
        """Records sharing a one-feature fallback's identity, oldest name first."""
        if batch.path != "population" or len(batch.adm4_codes) != 1:
            return []
        code = batch.adm4_codes[0]
        expected_geometry = batch.geometry_sha256.get(code)
        history = [
            record
            for record in self.load().values()
            if record.geometry.get(code) == expected_geometry
            and record.release == batch.release
            and self._rows_exist(record.batch_id)
        ]
        return sorted(history, key=lambda r: (r.completed_at_utc, r.batch_id))

    def _fallback_years_cover(self, history: Sequence[CompletionRecord], batch: Batch) -> bool:
        """True when the union of the history answers every year the batch asks."""
        covered: set[int] = set()
        code = batch.adm4_codes[0]
        for record in history:
            rows = {int(r["year"]) for r in self.rows_for(record.batch_id) if str(r["adm4"]) == code}
            absent = {
                int(m["year"])
                for m in self.missing_for(record.batch_id)
                if str(m["adm4"]) == code
            }
            covered |= {int(y) for y in record.years if int(y) in rows or int(y) in absent}
        return {int(y) for y in batch.years} <= covered

    def _rows_exist(self, batch_id: str) -> bool:
        return (self.rows_dir / f"{batch_id}.jsonl").exists()

    def row_owner(self, plan: Plan) -> dict[tuple[str, int], CompletionRecord]:
        """``(adm4, year) -> record`` naming the single source of each covered key.

        Scoped to what this plan asks for: a covering record may hold years
        outside ``plan.years`` (a multi-year fallback answering a one-year
        plan, say), and those rows must never enter this plan's assembly.
        Among competing records the owner is chosen deterministically — a
        record whose ``years`` lists the key wins over one that only holds it
        as a row, then the smallest ``batch_id`` — so a key is never counted
        twice.
        """
        wanted_codes = {code for batch in plan.batches + plan.fallbacks for code in batch.adm4_codes}
        fallback_codes = {code for batch in plan.fallbacks for code in batch.adm4_codes}
        wanted_years = {int(year) for year in plan.years}
        relevant: dict[str, CompletionRecord] = {}
        known = self.load()
        for batch in plan.batches:
            record = known.get(batch.batch_id)
            if record is not None and record.matches(batch) and self._rows_exist(batch.batch_id):
                relevant[record.batch_id] = record
        for batch in plan.fallbacks:
            for record in self._fallback_history(batch):
                relevant[record.batch_id] = record
        owners: dict[tuple[str, int], tuple[tuple, CompletionRecord]] = {}
        for record in relevant.values():
            years = {int(y) for y in record.years}
            for item in self.rows_for(record.batch_id):
                key = (str(item["adm4"]), int(item["year"]))
                if key[0] not in wanted_codes or key[1] not in wanted_years:
                    continue
                if key[0] in fallback_codes and key[0] not in record.geometry:
                    continue
                rank = (0 if key[1] in years else 1, record.batch_id)
                current = owners.get(key)
                if current is None or rank < current[0]:
                    owners[key] = (rank, record)
        return {key: record for key, (_rank, record) in owners.items()}

    def assembled_rows(self, plan: Plan) -> list[dict]:
        """One row per covered ``(adm4, year)`` in ``plan``, from its owner."""
        rows: list[dict] = []
        for (code, year), record in self.row_owner(plan).items():
            for item in self.rows_for(record.batch_id):
                if str(item["adm4"]) == code and int(item["year"]) == year:
                    rows.append(item)
                    break
        return rows

    def assembled_missing(self, plan: Plan) -> list[dict]:
        """Missing-ledger entries for covered keys, deduplicated per key."""
        seen: set[tuple[str, int]] = set()
        items: list[dict] = []
        for record in self._relevant_missing_records(plan):
            for entry in self.missing_for(record.batch_id):
                key = (str(entry["adm4"]), int(entry["year"]))
                if key in seen:
                    continue
                seen.add(key)
                items.append(entry)
        return items

    def _relevant_missing_records(self, plan: Plan) -> list[CompletionRecord]:
        """Every record whose missing ledger may cover a key in this plan."""
        known = self.load()
        records: dict[str, CompletionRecord] = {}
        for batch in plan.batches:
            record = known.get(batch.batch_id)
            if record is not None and record.matches(batch) and self._rows_exist(batch.batch_id):
                records[record.batch_id] = record
        for batch in plan.fallbacks:
            for record in self._fallback_history(batch):
                records[record.batch_id] = record
        return list(records.values())
