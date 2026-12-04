"""End-to-end orchestration: catalogue -> plan -> execute -> ingest -> publish.

One :func:`run_sync` call performs exactly one *sync* over the authoritative
desa boundary dataset and publishes **once**, after the assembled dataset has
been validated as a whole. No intermediate, per-batch publish ever happens; the
completion index under ``<store_root>.worldpop/`` holds accepted rows so an
interrupted run can resume without re-requesting completed batches.

Guarantees

* **Deterministic resume** — the plan is a pure function of the boundary file,
  the catalogue release and the requested years. Batches already recorded with
  matching identity/geometry are skipped; anything changed yields new ids.
* **No silent loss** — a requested ``(ADM4_PCODE, year)`` ends as a row, an
  explicit missing-ledger entry, or an isolated/failed record. Anything else
  raises :class:`~integration.worldpop.identity.IdentityError`.
* **One publish, gated** — publication happens only when the whole dataset is
  complete and carries full row/document provenance. A run with isolated or
  failed features, or with an incomplete response, does **not** publish.
* **Offline by construction** — a request is issued only when a
  :class:`~integration.worldpop.client.HttpTransport` is supplied.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Mapping, Sequence

from ..paths import StorePaths, iso_now
from ..sources import POPULATION
from ..store import IntegrationStore
from . import boundary, identity, ingest, ledger as ledger_mod
from .client import (
    BatchResponse,
    Executor,
    Failed,
    HttpTransport,
    Isolated,
    RateLimited,
    TransportError,
    WorldPopClient,
)
from .ledger import StatusLedger, status_for
from .planner import Batch, CompletionIndex, FeatureFact, Plan, plan_batches
from .population import ENDPOINT as POPULATION_ENDPOINT
from .population import (
    DesaPopulation,
    PartialFailureError,
    PopulationClient,
    PopulationError,
)
from .population import Feature as PopulationFeature


DATASET = POPULATION.name
SOURCE = "worldpop"
DEFAULT_YEARS: tuple[int, ...] = (2025,)


class RunError(RuntimeError):
    """The sync cannot proceed (bad inputs, missing transport, rate limit)."""


@dataclass
class RunOutcome:
    """Everything an operator or test needs to judge a single sync."""

    status: str  # planned | unchanged | published | refused | rate_limited | failed
    release: str
    years: list[int]
    plan: dict
    skipped_batches: list[str] = field(default_factory=list)
    execution: dict = field(default_factory=dict)
    ingest: dict = field(default_factory=dict)
    published: dict = field(default_factory=dict)
    refused_reason: str = ""
    completion_index: str = ""
    no_network: bool = True
    missing_sample: list[dict] = field(default_factory=list)
    isolated: list[dict] = field(default_factory=list)
    failed: list[dict] = field(default_factory=list)
    ledger: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "release": self.release,
            "years": list(self.years),
            "plan": self.plan,
            "skipped_batches": list(self.skipped_batches),
            "execution": self.execution,
            "ingest": self.ingest,
            "published": self.published,
            "refused_reason": self.refused_reason,
            "completion_index": self.completion_index,
            "no_network": self.no_network,
            "missing_sample": self.missing_sample,
            "isolated": self.isolated,
            "failed": self.failed,
            "ledger": self.ledger,
        }

    def __bool__(self) -> bool:
        return self.status == "published"


def _sync_batch_id(
    facts: Sequence[FeatureFact],
    release: str,
    years: Sequence[int],
    *,
    endpoints: Sequence[str] = (),
) -> str:
    """Content id for the whole-dataset publish (idempotent across reruns).

    ``endpoints`` names the acquisition paths the rows actually came from and is
    part of the digest, so a mixed ``/batch`` + ``/population`` dataset never
    reuses the id of a ``/batch``-only publish. An empty tuple reproduces the
    Phase 2c id exactly, keeping previously recorded ids stable.
    """
    payload = {
        "features": [[f.adm4, f.geometry_sha256] for f in sorted(facts, key=lambda f: f.adm4)],
        "years": sorted(int(y) for y in years),
        "release": release,
    }
    if endpoints:
        payload["endpoints"] = sorted({str(e) for e in endpoints})
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return f"wpop-sync-{identity.sha256_bytes(blob.encode('utf-8'))[:20]}"


def run_sync(
    *,
    store_root: str | Path | None = None,
    transport: HttpTransport | None = None,
    client: WorldPopClient | None = None,
    release: identity.Release | None = None,
    boundary_path: str | Path | None = None,
    years: Sequence[int] = DEFAULT_YEARS,
    batch_years: int = 1,
    publish: bool = True,
    actor: str = "worldpop-runner",
    registry: Any = None,
) -> RunOutcome:
    """Plan, execute, ingest and publish one WorldPop sync.

    ``transport`` is required only when batches must actually be requested. A
    run over an already-complete completion index (or a ``publish=False``
    planning preview) makes no network call and reports ``no_network=True``.
    """
    paths = StorePaths.at(store_root).ensure()
    index = CompletionIndex.for_store(paths.root)
    store = IntegrationStore(paths, registry=registry)
    no_network = True

    if client is None:
        if transport is not None:
            client = WorldPopClient(transport)
            no_network = False

    if release is None:
        if client is None:
            raise RunError("a catalogue release or an HTTP transport is required to plan a sync")
        release = client.fetch_catalog()
        no_network = False

    facts = boundary.load_features(boundary_path)
    vintage = boundary.boundary_vintage_of(boundary_path)
    plan = plan_batches(
        facts, release=release.identity, years=years, batch_years=batch_years
    )
    facts_by_code = boundary.features_by_code(facts)
    requested_codes = [
        code for batch in plan.batches + plan.fallbacks for code in batch.adm4_codes
    ]

    # B2: every requested (desa, year) is written to the durable ledger as
    # ``planned`` *before* any acquisition starts, so an interrupted run leaves
    # an auditable record of the whole intended space, not just what was tried.
    ledger = StatusLedger.for_store(paths.root)
    ledger.plan(ledger_mod.national_keys(requested_codes, plan.years))

    outcome = RunOutcome(
        status="planned",
        release=release.identity,
        years=list(plan.years),
        plan=plan.summary(),
        completion_index=str(index.path),
        no_network=no_network,
        isolated=[i.as_dict() for i in plan.isolated],
    )

    # Resume is keyed on the completion index only: a batch is skipped when its
    # authoritative rows are already stored. The ledger records *what happened*
    # to every key and gates publication; it never short-circuits a re-request,
    # so a retried run can still upgrade a recorded failure.
    done = index.matching(plan)
    pending = [b for b in plan.batches if b.batch_id not in done]
    pending_fallbacks = [b for b in plan.fallbacks if b.batch_id not in done]
    outcome.skipped_batches = sorted(done)

    execution = _empty_execution()
    fallback_result = FallbackResult()
    if pending:
        if client is None:
            outcome.status = "planned"
            outcome.execution = {"pending_batches": len(pending), "executed": False}
            return outcome
        no_network = False
        outcome.no_network = False
        try:
            execution = Executor(client, facts_by_code).run(
                plan.batches,
                skip=set(done),
                on_resolved=lambda batch, sub: _persist_batch(
                    index, batch, sub, release, vintage
                ),
            )
        except RateLimited as exc:
            outcome.status = "rate_limited"
            outcome.execution = _rate_limited(exc)
            return outcome
    else:
        outcome.status = "unchanged"

    # ``/population`` fallbacks run sequentially after the batch path so the
    # outcome is deterministic and a rate-limit stop leaves a clean resume point.
    if pending_fallbacks:
        if client is None:
            outcome.status = "planned"
            outcome.execution = {
                "pending_batches": len(pending) + len(pending_fallbacks),
                "executed": False,
            }
            return outcome
        no_network = False
        outcome.no_network = False
        # Persist each resolved desa the moment it is accepted, so a later
        # ``RateLimited`` stop leaves every acquired batch already on disk and
        # the resume point is exactly the first unresolved fallback.
        persisted = {"outcomes": 0}

        def _persist_tail(result: FallbackResult) -> None:
            fresh = result.outcomes[persisted["outcomes"] :]
            persisted["outcomes"] = len(result.outcomes)
            if fresh:
                _persist_fallbacks(
                    index, FallbackResult(outcomes=fresh), valid_on=vintage
                )

        try:
            fallback_result = FallbackExecutor(client.transport, facts_by_code=facts_by_code).run(
                plan,
                index=index,
                release=release,
                valid_on=vintage,
                skip=set(done),
                on_resolved=_persist_tail,
            )
        except RateLimited as exc:
            outcome.status = "rate_limited"
            outcome.execution = _rate_limited(exc)
            return outcome

    # Assemble from previously-completed batches plus this run's fresh rows
    # before recording the new batches, so a row is never counted twice. A
    # response whose own release contradicts the catalogue is a hard refusal,
    # reported as an outcome (never a traceback) so nothing is published.
    try:
        assembled = _assemble(
            index, plan, execution, fallback_result, facts_by_code, release, vintage
        )
    except identity.IdentityError as exc:
        outcome.status = "refused"
        outcome.refused_reason = f"provenance: {exc} — nothing published"
        return outcome
    _persist_new_batches(index, plan, execution, facts_by_code, release, vintage)
    _persist_fallbacks(index, fallback_result, valid_on=vintage)
    _record_ledger(paths.root, plan, requested_codes, assembled, outcome)

    outcome.execution = {**execution.summary(), "fallbacks": fallback_result.summary()}
    outcome.ingest = assembled.summary()
    outcome.missing_sample = [m.as_dict() for m in assembled.missing[:5]]
    outcome.isolated.extend(assembled.isolated)
    outcome.failed.extend(assembled.failed)

    # Complete coverage over every planned (code, year) — nothing may vanish.
    try:
        ingest.assert_exact_coverage(assembled, requested_codes, plan.years)
    except identity.IdentityError as exc:
        outcome.status = "refused"
        outcome.refused_reason = str(exc)
        return outcome

    # Every isolated desa must have been acquired by its fallback or recorded as
    # a fallback failure; any other silence would drop a village.
    unaccounted = _unaccounted_isolated(assembled, plan)
    if unaccounted:
        outcome.status = "refused"
        outcome.refused_reason = (
            f"{len(unaccounted)} isolated feature(s) have no row, missing entry or"
            f" failure record: {sorted(unaccounted)[:5]} — dataset incomplete,"
            " nothing published"
        )
        return outcome

    blockers = _blockers(assembled)
    if blockers:
        outcome.status = "refused"
        outcome.refused_reason = blockers
        return outcome

    if not publish:
        outcome.status = "unchanged" if outcome.status == "unchanged" else "planned"
        return outcome

    # Never publish a dataset whose provenance block would be empty or invented.
    assert_publishable_release(release)

    published = _publish_once(
        store,
        facts,
        release,
        plan,
        assembled,
        requested_codes=requested_codes,
        actor=actor,
    )
    outcome.published = published
    if published.get("status") in ("success", "skipped_duplicate"):
        outcome.status = "published"
    else:
        outcome.status = "refused"
        outcome.refused_reason = published.get("error", "publication refused")
    return outcome

# --------------------------------------------------------------------------
# durable per-(desa, year) status ledger (Phase 2i B2)
# --------------------------------------------------------------------------
def _record_ledger(
    store_root: Path,
    plan: Plan,
    requested_codes: Sequence[str],
    assembled: ingest.IngestResult,
    outcome: "RunOutcome",
) -> None:
    """Fold this run's outcome into the durable status ledger, then report it.

    Every requested ``(desa, year)`` key ends with a status drawn from the
    assembled result: a row with a positive value is ``positive``, an exact zero
    is ``zero``, a missing-ledger entry is ``nodata``, and a failed request
    records its own failure class (``failed``, ``geometry_failure``,
    ``invalid_response``, ``missing_response``). A failed request outranks a
    missing entry for the same key, because the year was never answered. Keys
    with no evidence stay ``planned``. NoData is never written as zero, and an
    already-terminal status is never downgraded back to ``planned``.
    """
    ledger = StatusLedger.for_store(store_root)
    values: dict[tuple[str, int], str] = {}
    for row in assembled.rows:
        values[(str(row["adm4"]), int(row["year"]))] = status_for(row.get("value"))
    for missing in assembled.missing:
        values.setdefault((str(missing.adm4), int(missing.year)), "nodata")

    codes_by_batch = {
        batch.batch_id: tuple(batch.adm4_codes)
        for batch in [*plan.batches, *plan.fallbacks]
    }
    for record in assembled.failed:
        status = str(record.get("status") or "failed")
        if status not in ledger_mod.TERMINAL_STATUSES:
            status = "failed"
        codes = record.get("codes") or codes_by_batch.get(str(record.get("batch_id")), ())
        years = record.get("failed_years") or plan.years
        for code in codes:
            for year in years:
                values[(str(code), int(year))] = status

    known = ledger.fold()
    ledger.set_many(
        [key for key in ledger_mod.national_keys(requested_codes, plan.years) if key not in known],
        "planned",
    )
    for status in ledger_mod.STATUSES:
        if status == "planned":
            continue
        ledger.set_many([key for key, value in values.items() if value == status], status)
    outcome.ledger = ledger.coverage_report(requested_codes, plan.years)


# --------------------------------------------------------------------------
# ``/v3/population`` fallbacks
# --------------------------------------------------------------------------
@dataclass
class FallbackOutcome:
    """The accepted result for one isolated desa's ``/population`` fallback."""

    batch: Batch
    desa: DesaPopulation
    rows: list[dict]
    missing: list[ingest.MissingValue]


@dataclass
class FallbackResult:
    """Everything one fallback pass produced, plus its refusal ledger."""

    outcomes: list[FallbackOutcome] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failed: list[dict] = field(default_factory=list)

    @property
    def rows(self) -> list[dict]:
        return [row for outcome in self.outcomes for row in outcome.rows]

    @property
    def missing(self) -> list[ingest.MissingValue]:
        return [m for outcome in self.outcomes for m in outcome.missing]

    def summary(self) -> dict:
        return {
            "fallbacks": len(self.outcomes),
            "fallback_rows": len(self.rows),
            "fallback_missing": len(self.missing),
            "fallback_skipped": sorted(self.skipped),
            "fallback_failed": [f["adm4"] for f in self.failed],
        }


class FallbackExecutor:
    """Acquire every isolated desa through the existing ``/population`` adapter.

    One desa at a time, in plan order, so a rate-limit stop leaves a clean,
    deterministic resume point. Each request reuses :class:`PopulationClient`
    (bounded retries, chunked submission under the vertex cap, disjoint-only
    summation). A failure is recorded, never swallowed: a desa with no row and
    no missing entry blocks publication.

    Rows are the adapter's own rows, so ``endpoint`` names ``/v3/population`` and
    the derivation label distinguishes a chunked submission from a single one.
    Values the API does not return stay absent; the runner records them as
    missing, never as zero.
    """

    def __init__(
        self,
        transport: HttpTransport,
        *,
        facts_by_code: Mapping[str, FeatureFact],
        clock: Any = identity.utc_now,
    ) -> None:
        self._transport = transport
        self._facts_by_code = facts_by_code
        self._clock = clock

    def _client(self) -> PopulationClient:
        return PopulationClient(self._transport, clock=self._clock)

    @staticmethod
    def _feature(fact: FeatureFact) -> PopulationFeature:
        from shapely import wkb
        from shapely.geometry import mapping

        return PopulationFeature(
            adm4=fact.adm4,
            geometry=mapping(wkb.loads(fact.blob)),
            geometry_sha256=fact.geometry_sha256,
        )

    def run(
        self,
        plan: Plan,
        *,
        index: CompletionIndex,
        release: identity.Release,
        valid_on: str,
        skip: set[str] | None = None,
        on_resolved: Callable[[FallbackResult], None] | None = None,
    ) -> FallbackResult:
        """Acquire every planned fallback, honouring an already-complete index.

        Coverage is per year (Phase 2m F2). The completion index may already
        hold some of a desa's years from an earlier run; only the years still
        uncovered are requested, and the covering records are reused for the
        rest. A desa whose every year is covered is skipped outright.

        ``on_resolved(result)`` is called after every desa, success or failure,
        so a later ``RateLimited`` cannot discard acquired work: the caller has
        already persisted everything up to that point.
        """
        result = FallbackResult()
        skip = skip or set()
        client = self._client()
        for batch in plan.fallbacks:
            covered_years, missing_years = index.fallback_coverage(batch)
            outstanding = [
                int(year)
                for year in batch.years
                if int(year) not in covered_years and int(year) not in missing_years
            ]
            if not outstanding:
                result.skipped.append(batch.batch_id)
                if on_resolved is not None:
                    on_resolved(result)
                continue
            fact = self._facts_by_code.get(batch.adm4_codes[0])
            if fact is None:
                result.failed.append(
                    _fallback_failure(batch, "no boundary geometry for isolated desa")
                )
                if on_resolved is not None:
                    on_resolved(result)
                continue
            try:
                desa = client.fetch(self._feature(fact), outstanding)
            except RateLimited:
                raise
            except PartialFailureError as exc:
                # Chunks were split and only some resolved. A desa is published
                # whole or not at all, so every requested year of it stays
                # unresolved; the resolved observations are kept on the record
                # for audit, and the exact failed years are named.
                failure = _fallback_failure(batch, str(exc), status="failed")
                failure["failed_years"] = sorted(
                    {year for _index, subset, _exc in exc.failures for year in subset}
                )
                failure["resolved_years"] = sorted(
                    {year for obs in exc.outcomes for year in obs.values}
                )
                result.failed.append(failure)
                if on_resolved is not None:
                    on_resolved(result)
                continue
            except PopulationError as exc:
                result.failed.append(
                    _fallback_failure(batch, str(exc), status=_failure_status(exc))
                )
                if on_resolved is not None:
                    on_resolved(result)
                continue
            except TransportError as exc:
                result.failed.append(_fallback_failure(batch, f"transport: {exc}"))
                if on_resolved is not None:
                    on_resolved(result)
                continue
            result.outcomes.append(
                self._accept(batch, desa, release, valid_on, outstanding)
            )
            if on_resolved is not None:
                on_resolved(result)
        return result

    @staticmethod
    def _accept(
        batch: Batch,
        desa: DesaPopulation,
        release: identity.Release,
        valid_on: str,
        requested: Sequence[int],
    ) -> FallbackOutcome:
        """Turn one acquired desa into rows plus its missing ledger.

        Only ``requested`` years are covered here (the years this call asked
        for); a year the adapter kept from an earlier request is neither a row
        nor a missing entry of this outcome. ``desa.values`` is scoped to
        ``requested`` so a stale value can never be persisted as fresh.
        """
        rows = desa.rows(release, valid_on=valid_on)
        covered = {int(row["year"]) for row in rows}
        missing = [
            ingest.MissingValue(desa.adm4, int(year), "null value in response")
            for year in requested
            if int(year) not in covered
        ]
        return FallbackOutcome(batch=batch, desa=desa, rows=rows, missing=missing)


def _failure_status(exc: PopulationError) -> str:
    """The ledger status a failed request earns, by the failure's own class.

    A geometry the boundary cannot submit is ``geometry_failure``; a 200 body
    that is not a usable response is ``invalid_response``; a response missing a
    requested year is ``missing_response``; anything else is a plain ``failed``.
    """
    name = type(exc).__name__
    if name == "GeometryError":
        return "geometry_failure"
    if name == "InvalidResponseError":
        return "invalid_response"
    if name == "CoverageError":
        return "missing_response"
    return "failed"


def _fallback_failure(batch: Batch, error: str, *, status: str = "failed") -> dict:
    """A failed fallback is a permanent blocker for its desa, recorded verbatim."""
    return {
        "batch_id": batch.batch_id,
        "adm4": batch.adm4_codes[0],
        "path": batch.path,
        "status": status,
        "error": error,
        "codes": list(batch.adm4_codes),
    }


def _persist_fallbacks(
    index: CompletionIndex, result: FallbackResult, *, valid_on: str
) -> None:
    """Record each fallback's answered years so a resumed run never re-requests them.

    A completion record lists only the years this request actually answered
    (each as a row or a missing entry), never the whole batch's year set
    (Phase 2m F2). The ``years`` field is therefore the truthful per-year
    coverage a later plan unions over; assigning it the requested years would
    let one answer falsely mark a desa complete.
    """
    for outcome in result.outcomes:
        answered = sorted(
            {int(row["year"]) for row in outcome.rows}
            | {int(m.year) for m in outcome.missing}
        )
        if not answered:
            continue
        index.record(
            _years_scoped(outcome.batch, answered),
            rows=outcome.rows,
            missing=[m.as_dict() for m in outcome.missing],
            completed_at_utc=iso_now(),
        )


def _years_scoped(batch: Batch, years: Sequence[int]) -> Batch:
    """The same fallback identity, narrowed to the years actually answered."""
    if tuple(batch.years) == tuple(years):
        return batch
    return replace(batch, years=tuple(int(y) for y in years))


def _to_ingest(outcome: FallbackOutcome) -> ingest.IngestResult:
    return ingest.IngestResult(rows=list(outcome.rows), missing=list(outcome.missing))


def _unaccounted_isolated(assembled: ingest.IngestResult, plan: Plan) -> list[str]:
    """Isolated desa with no row, missing entry or recorded failure anywhere."""
    rows = {str(r["adm4"]) for r in assembled.rows}
    missing = {m.adm4 for m in assembled.missing}
    failed = {f.get("adm4") for f in assembled.failed}
    return [
        iso.adm4
        for iso in plan.isolated
        if iso.adm4 not in rows and iso.adm4 not in missing and iso.adm4 not in failed
    ]


def _acquisition_endpoints(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """Distinct endpoints the actual rows were acquired through (sorted)."""
    return sorted({str(row.get("endpoint", "")).strip() for row in rows} - {""})


def _rate_limited(exc: RateLimited) -> dict:
    return {
        "retry_after_seconds": exc.retry_after,
        "quota": exc.kind,
        "detail": exc.detail,
    }


# --------------------------------------------------------------------------
# internals
# --------------------------------------------------------------------------
def _empty_execution() -> Any:
    from .client import ExecutionResult

    return ExecutionResult()


def assert_publishable_release(release: identity.Release) -> None:
    """A published dataset must carry a complete, non-invented provenance block.

    Planning only needs the release identity string, so ``plan``/``status`` may
    build a :class:`~integration.worldpop.identity.Release` with empty licence
    and citation fields. Publication is different: an empty licence name, URL,
    citation DOI or dataset would record an unusable provenance record, so it
    is refused here rather than written.
    """
    missing = [
        name
        for name in ("dataset", "licence_name", "licence_url", "citation_doi")
        if not str(getattr(release, name, "")).strip()
    ]
    if missing:
        raise RunError(
            "release provenance is incomplete (missing "
            + ", ".join(missing)
            + "); fetch the catalogue before publishing"
        )


def _persist_new_batches(
    index: CompletionIndex,
    plan: Plan,
    execution: Any,
    facts_by_code: Mapping[str, FeatureFact],
    release: identity.Release,
    vintage: str,
) -> None:
    """Record every plan batch that the execution fully answered.

    A batch is recorded only when its own responses account for every
    ``(ADM4_PCODE, year)`` it requested. A partially answered batch (split child
    failed, feature isolated, missing row) stays incomplete so a later run
    re-requests it; overlapping years never cause one batch to be skipped
    because a sibling year failed.
    """
    if not execution.responses:
        return
    by_root: dict[str, list[BatchResponse]] = {}
    for response in execution.responses:
        root = execution.origins.get(response.batch_id, response.batch_id)
        by_root.setdefault(root, []).append(response)

    for batch in plan.batches:
        _persist_responses(
            index, batch, by_root.get(batch.batch_id) or [], release, vintage
        )


def _persist_responses(
    index: CompletionIndex,
    batch: Batch,
    responses: Sequence[BatchResponse],
    release: identity.Release,
    vintage: str,
) -> None:
    """Record one batch when its own responses cover every ``(code, year)``.

    A partially answered batch stays incomplete so a later run re-requests it;
    overlapping years never cause one batch to be skipped because a sibling
    year failed. Called by :func:`_persist_new_batches` (end of run) and by the
    executor's per-batch hook, so a quota stop never discards answered batches.
    """
    if not responses:
        return
    partial = ingest.IngestResult()
    try:
        for response in responses:
            ingest.rows_for_response(response, release, valid_on=vintage, result=partial)
    except identity.IdentityError:
        # A mismatched release is a refusal, not a persistence event: leave the
        # batch incomplete so ``_assemble`` still surfaces the contradiction.
        return
    if ingest_result_covers(partial, batch):
        index.record(
            batch,
            rows=partial.rows,
            missing=[m.as_dict() for m in partial.missing],
            completed_at_utc=iso_now(),
        )


def _persist_batch(
    index: CompletionIndex,
    batch: Batch,
    sub_result: Any,
    release: identity.Release,
    vintage: str,
) -> None:
    """``Executor.on_resolved`` hook: persist one batch the moment it resolves."""
    responses = [
        response
        for response in sub_result.responses
        if sub_result.origins.get(response.batch_id, response.batch_id) == batch.batch_id
    ]
    _persist_responses(index, batch, responses, release, vintage)


def ingest_result_covers(result: ingest.IngestResult, batch: Batch) -> bool:
    """True when every ``(code, year)`` in ``batch`` is a row or a missing entry."""
    accounted = {(r["adm4"], int(r["year"])) for r in result.rows}
    accounted |= {(m.adm4, m.year) for m in result.missing}
    return all((code, int(year)) in accounted for code in batch.adm4_codes for year in batch.years)


def _assemble(
    index: CompletionIndex,
    plan: Plan,
    execution: Any,
    fallbacks: FallbackResult,
    facts_by_code: Mapping[str, FeatureFact],
    release: identity.Release,
    vintage: str,
) -> ingest.IngestResult:
    """Merge persisted completed rows with this run's new rows and ledgers."""
    merged = ingest.IngestResult(rows=list(index.assembled_rows(plan)))
    for entry in index.assembled_missing(plan):
        merged.missing.append(
            ingest.MissingValue(
                str(entry["adm4"]), int(entry["year"]), str(entry.get("reason", "missing"))
            )
        )
    merged.completed_batch_ids = sorted(index.matching(plan))
    # Batches the per-batch hook already persisted (or that were complete on
    # resume) are reread from the index, never re-merged from ``execution``:
    # double-counting them would fabricate duplicate rows.
    recorded = set(merged.completed_batch_ids)
    skip_roots = frozenset(recorded | {execution.origins.get(b, b) for b in recorded})
    fresh = ingest.assemble(
        execution,
        facts_by_code=facts_by_code,
        release=release,
        valid_on=vintage,
        skip_roots=skip_roots,
    )
    merged.rows.extend(fresh.rows)
    merged.missing.extend(fresh.missing)
    merged.isolated.extend(fresh.isolated)
    merged.failed.extend(fresh.failed)
    merged.skipped_feature.extend(fresh.skipped_feature)
    done = set(merged.completed_batch_ids) | set(fresh.completed_batch_ids)

    # This run's ``/population`` outcomes, minus any desa already complete in the
    # index (a resumed/skip-persisted fallback is not re-assembled or re-counted;
    # ``FallbackExecutor`` marks each as skipped). A failed fallback names its
    # desa so the coverage/blocker checks see the outcome explicitly.
    fresh_outcomes = [
        outcome
        for outcome in fallbacks.outcomes
        if outcome.batch.batch_id not in recorded
    ]
    merged.rows.extend(row for outcome in fresh_outcomes for row in outcome.rows)
    merged.missing.extend(m for outcome in fresh_outcomes for m in outcome.missing)
    merged.failed.extend(fallbacks.failed)
    merged.completed_batch_ids = sorted(
        done | {outcome.batch.batch_id for outcome in fresh_outcomes}
    )

    _assert_unique_rows(merged.rows)
    return merged


def _assert_unique_rows(rows: Sequence[Mapping[str, Any]]) -> None:
    seen: set[tuple[str, int]] = set()
    for row in rows:
        key = (str(row["adm4"]), int(row["year"]))
        if key in seen:
            raise identity.IdentityError(f"duplicate assembled row for {key}")
        seen.add(key)


def _blockers(result: ingest.IngestResult) -> str:
    parts: list[str] = []
    if result.isolated:
        parts.append(f"{len(result.isolated)} feature(s) isolated")
    if result.failed:
        parts.append(f"{len(result.failed)} batch(es) failed")
    if not result.rows:
        parts.append("no rows assembled")
    if not parts:
        return ""
    return "; ".join(parts) + " — dataset incomplete, nothing published"


def _publish_once(
    store: IntegrationStore,
    facts: Sequence[FeatureFact],
    release: identity.Release,
    plan: Plan,
    assembled: ingest.IngestResult,
    *,
    requested_codes: Sequence[str],
    actor: str,
) -> dict:
    """Stage, validate and publish the whole dataset exactly once."""
    rows = sorted(assembled.rows, key=lambda r: (str(r["adm4"]), int(r["year"])))
    endpoints = _acquisition_endpoints(rows)
    provenance = release.document_provenance(acquisition_endpoints=endpoints)
    provenance.update(
        {
            "rows": len(rows),
            "missing": len(assembled.missing),
            "years": list(plan.years),
            "batches": len(plan.batches),
            "fallbacks": len(plan.fallbacks),
            "boundary_features": len(facts),
        }
    )
    batch_id = _sync_batch_id(facts, release.identity, plan.years, endpoints=endpoints)

    staging_dir = store.paths.dataset_staging(DATASET) / batch_id
    if staging_dir.exists():
        # A rerun of the identical sync: clear only this deterministic staging
        # directory so stage_rows can rewrite it deterministically.
        shutil.rmtree(staging_dir)

    batch = store.stage_rows(
        DATASET,
        rows,
        source=SOURCE,
        provenance=provenance,
        batch_id=batch_id,
    )
    result = store.validate_batch(batch, POPULATION)
    # Coverage gate: the ledger span, not the row count, is the planned scope.
    # NoData keys are resolved by name and never written as zero rows.
    ledger = StatusLedger.for_store(store.paths.root)
    report = ledger.coverage_report(requested_codes, plan.years)
    nodata_keys = sorted((str(m.adm4), int(m.year)) for m in assembled.missing)
    ledger_ref = {
        "path": str(ledger.path),
        "sha256": (
            hashlib.sha256(ledger.path.read_bytes()).hexdigest()
            if ledger.path.exists()
            else ""
        ),
        "report": report,
    }
    # Staged publication (Phase 2m F1): a sync is one *slice* of the years (the
    # per-year schedule runs one sync per year), so the document must accumulate
    # rows across runs. ``publish_union`` keys the merge on the dataset primary
    # key, so publishing 2021 after 2020 keeps 2020, and never drops a Sepatin
    # row this run did not re-acquire. A key whose value changed is refused
    # rather than silently overwritten.
    run = store.publish_union(
        batch,
        POPULATION,
        result,
        actor=actor,
        expected_keys=int(report["total"]),
        nodata_keys=nodata_keys,
        ledger_report=report,
        ledger_ref=ledger_ref,
    )
    return {
        "batch_id": batch.batch_id,
        "status": run.status,
        "error": run.error,
        "rows_valid": run.rows_valid,
        "rows_rejected": run.rows_rejected,
        "validation": {
            "errors": len(result.errors),
            "provenance_errors": list(result.provenance_errors),
        },
    }
