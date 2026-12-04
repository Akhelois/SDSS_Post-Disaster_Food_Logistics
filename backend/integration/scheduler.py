"""Disabled-by-default schedule with declared dependencies and real handlers.

The schedule is plain data; execution is opt-in. Nothing here starts at
application import (``backend/main.py`` does not import this package), and the
global switch :data:`ENV_SCHEDULER_ENABLED` is off unless an operator sets it.

Phase 2N adds three things on top of the Phase 2a skeleton:

* **Dependencies.** :class:`JobSpec.depends_on` names upstream jobs, and
  :func:`run_chain` refuses to run a job whose upstream produced nothing new or
  failed. ``refresh only what changed`` is the invariant: a downstream step does
  not recompute when its input batch id is unchanged.
* **Handlers.** :func:`default_handlers` wires the existing adapters
  (calculator, CSV export, loader validation, Dukcapil intake, SADD ingest) to
  the job names. A handler returns a mapping recorded in the audit line.
* **Retries.** :func:`run_job` retries ``max_retries`` times with exponential
  backoff when the handler raises, and records every attempt. A ``RunLock``
  still prevents two runs of one dataset at the same time.

Every handler is *read-then-write-through-the-store*: no handler mutates
published data without passing ``validate_batch``/``publish_*``, and no handler
performs a network request. Jobs that need an unauthorized source are declared
with ``requires_authorization`` and their handler is never registered.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Mapping, Sequence

from .audit import AuditLog, RunLock, SyncRun
from .paths import StorePaths, iso_now, now_jakarta
from . import audit as audit_mod

ENV_SCHEDULER_ENABLED = "SDSS_INTEGRATION_SCHEDULER_ENABLED"
TZ_NAME = "Asia/Jakarta"

#: A handler receives the job and the store layout and returns audit details.
JobHandler = Callable[["JobSpec", StorePaths], Mapping[str, Any] | None]
_HANDLERS: dict[str, JobHandler] = {}


@dataclass(frozen=True)
class JobSpec:
    name: str
    dataset: str
    description: str
    cadence: str
    cron: str  # 5-field cron in Asia/Jakarta; documented, not executed here
    enabled: bool = False
    max_retries: int = 3
    retry_backoff_seconds: int = 60
    requires_authorization: bool = False
    authorization_gate: str = ""
    depends_on: tuple[str, ...] = ()
    produces: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "dataset": self.dataset,
            "description": self.description,
            "cadence": self.cadence,
            "cron": self.cron,
            "timezone": TZ_NAME,
            "enabled": self.enabled,
            "max_retries": self.max_retries,
            "retry_backoff_seconds": self.retry_backoff_seconds,
            "requires_authorization": self.requires_authorization,
            "authorization_gate": self.authorization_gate,
            "depends_on": list(self.depends_on),
            "produces": list(self.produces),
        }


JOBS: tuple[JobSpec, ...] = (
    JobSpec(
        name="worldpop_refresh",
        dataset="fact_population",
        description="Monthly WorldPop availability check; full refresh only on new data year.",
        cadence="monthly",
        cron="0 2 1 * *",
        produces=("fact_population",),
    ),
    JobSpec(
        name="dukcapil_import",
        dataset="fact_households",
        description="Operator-driven semi-annual Dukcapil aggregate import (Q2/Q4).",
        cadence="semester (Q2, Q4)",
        cron="0 3 1 4,10 *",
        requires_authorization=True,
        authorization_gate="E4/E6",
        produces=("fact_households",),
    ),
    JobSpec(
        name="inalogpal_needs_refresh",
        dataset="fact_needs",
        description="Per-event SADD need estimate; only with BNPB written authorization.",
        cadence="per event (not time-based)",
        cron="",  # event-triggered
        requires_authorization=True,
        authorization_gate="E1",
        produces=("fact_needs",),
    ),
    JobSpec(
        name="health_check",
        dataset="",
        description="Daily integrity check of the integration store.",
        cadence="daily",
        cron="0 6 * * *",
    ),
    # -- Phase 2N derived chain -------------------------------------------
    JobSpec(
        name="calculate_needs",
        dataset="fact_needs",
        description=(
            "Run the 17-item calculator over every published ADM4 village; "
            "writes sdss_calculator rows to fact_needs. No record cap."
        ),
        cadence="after population or household change",
        cron="",
        depends_on=("worldpop_refresh", "dukcapil_import"),
        produces=("fact_needs",),
    ),
    JobSpec(
        name="export_features",
        dataset="fact_needs",
        description="Export the calculated feature table as CSV + reproducible sidecar.",
        cadence="after calculate_needs",
        cron="",
        depends_on=("calculate_needs",),
    ),
    JobSpec(
        name="validate_training_input",
        dataset="fact_needs",
        description=(
            "Validate the exported CSV against the training schema (names, "
            "types, units, leakage, completeness). Never trains."
        ),
        cadence="after export_features",
        cron="",
        depends_on=("export_features",),
    ),
)

JOBS_BY_NAME: dict[str, JobSpec] = {job.name: job for job in JOBS}


def get_job(name: str) -> JobSpec:
    try:
        return JOBS_BY_NAME[name]
    except KeyError as exc:
        raise KeyError(f"unknown job {name!r}; known: {sorted(JOBS_BY_NAME)}") from exc


def schedules() -> list[dict]:
    """Return the declared schedule (always, independent of enablement)."""
    return [job.as_dict() for job in JOBS]


def is_enabled() -> bool:
    """Global kill-switch. Disabled unless the operator opts in explicitly."""
    return os.environ.get(ENV_SCHEDULER_ENABLED, "0").strip().lower() in ("1", "true", "yes")


def job_enabled(job: JobSpec) -> bool:
    return is_enabled() and job.enabled


def register_handler(job_name: str, handler: JobHandler) -> None:
    if job_name not in JOBS_BY_NAME:
        raise KeyError(f"cannot register a handler for undeclared job {job_name!r}")
    _HANDLERS[job_name] = handler


def registered_handlers() -> dict[str, str]:
    """Job name -> handler qualified name, for the operator status view."""
    return {name: f"{fn.__module__}.{getattr(fn, '__name__', type(fn).__name__)}" for name, fn in _HANDLERS.items()}


def _blockers(job: JobSpec, *, force_dry_run: bool) -> list[str]:
    reasons: list[str] = []
    if force_dry_run:
        reasons.append("phase_2a_force_dry_run")
    if not is_enabled():
        reasons.append("scheduler_disabled")
    if not job.enabled:
        reasons.append("job_disabled")
    if job.requires_authorization:
        reasons.append(f"requires_authorization:{job.authorization_gate}")
    if job.name not in _HANDLERS:
        reasons.append("no_handler_registered")
    return reasons


def run_job(
    job: JobSpec,
    *,
    store: StorePaths,
    force_dry_run: bool = True,
    sleep: Callable[[float], None] = time.sleep,
) -> SyncRun:
    """Attempt one job run, with retries when it is allowed to execute.

    A dry run (the default, and the only behaviour until the operator enables
    the switch *and* the job) records why nothing executed and returns. A real
    run holds the per-dataset lock, retries the handler on failure and records
    every attempt in the audit details.
    """
    started = iso_now()
    reasons = _blockers(job, force_dry_run=force_dry_run)
    if reasons:
        run = audit_mod.record(
            batch_id="",
            dataset=job.dataset,
            source=f"scheduler:{job.name}",
            status="dry_run",
            started_at=started,
            actor="scheduler",
            details={
                "blocked_by": reasons,
                "timezone": TZ_NAME,
                "cron": job.cron,
                "depends_on": list(job.depends_on),
                "now_jakarta": now_jakarta().isoformat(timespec="seconds"),
            },
        )
        AuditLog(store).append(run)
        return run

    handler = _HANDLERS[job.name]
    attempts: list[dict[str, Any]] = []
    details: dict[str, Any] = {}
    status = "failed"
    error = ""
    with RunLock(store, f"job:{job.name}", audit=AuditLog(store)):
        for attempt in range(1, job.max_retries + 2):
            try:
                details = dict(handler(job, store) or {})
                status = "success"
                error = ""
                attempts.append({"attempt": attempt, "status": "success"})
                break
            except Exception as exc:  # noqa: BLE001 - the audit line must record it
                error = f"{type(exc).__name__}: {exc}"
                attempts.append({"attempt": attempt, "status": "failed", "error": error})
                if attempt > job.max_retries:
                    break
                sleep(job.retry_backoff_seconds * (2 ** (attempt - 1)))
    details = {**details, "attempts": attempts, "max_retries": job.max_retries}
    run = audit_mod.record(
        batch_id=str(details.get("batch_id", "")),
        dataset=job.dataset,
        source=f"scheduler:{job.name}",
        status=status,
        started_at=started,
        error=error,
        actor="scheduler",
        details=details,
    )
    AuditLog(store).append(run)
    return run


@dataclass
class ChainResult:
    """Outcome of one dependency-ordered chain run."""

    runs: list[SyncRun] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    inputs: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return all(run.status in ("success", "dry_run", "skipped") for run in self.runs)

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "inputs": dict(self.inputs),
            "skipped": list(self.skipped),
            "runs": [
                {
                    "job": str(run.details.get("job", "")),
                    "status": run.status,
                    "dataset": run.dataset,
                    "batch_id": run.batch_id,
                    "error": run.error,
                }
                for run in self.runs
            ],
        }


def _topological(names: Sequence[str]) -> list[str]:
    """Order jobs so every dependency precedes its dependents; cycle = error."""
    wanted = set(names)
    ordered: list[str] = []
    state: dict[str, int] = {}

    def visit(name: str, trail: tuple[str, ...]) -> None:
        if name in state and state[name] == 2:
            return
        if name in state and state[name] == 1:
            raise ValueError(f"dependency cycle: {' -> '.join(trail + (name,))}")
        state[name] = 1
        for upstream in get_job(name).depends_on:
            if upstream in wanted:
                visit(upstream, trail + (name,))
        state[name] = 2
        ordered.append(name)

    for name in names:
        visit(name, ())
    return ordered


def _input_signature(store: StorePaths, job: JobSpec) -> str:
    """Batch ids of the datasets this job consumes, for change detection."""
    from .store import IntegrationStore

    view = IntegrationStore(store)
    parts: list[str] = []
    for upstream in job.depends_on:
        spec = JOBS_BY_NAME.get(upstream)
        dataset = spec.dataset if spec and spec.dataset else upstream
        parts.append(f"{dataset}={view.published_batch_id(dataset) or '-'}")
    return "|".join(parts)


def run_chain(
    names: Sequence[str],
    *,
    store: StorePaths,
    force_dry_run: bool = True,
    skip_unchanged: bool = False,
    sleep: Callable[[float], None] = time.sleep,
) -> ChainResult:
    """Run ``names`` in dependency order, respecting upstream outcomes.

    ``skip_unchanged`` records a ``skipped`` entry instead of re-running a job
    whose consumed batch ids have not moved since the previous successful run.
    An upstream failure stops its dependents (they are marked ``skipped`` with
    the reason) rather than running on stale input.
    """
    result = ChainResult()
    log = AuditLog(store)
    last_by_job: dict[str, dict] = {}
    for record in reversed(log.read()):
        job_name = str(record.get("details", {}).get("job", ""))
        if job_name and job_name not in last_by_job:
            last_by_job[job_name] = record

    for name in _topological(names):
        job = get_job(name)
        failed_upstream = [
            upstream
            for upstream in job.depends_on
            if upstream in {r.details.get("job") for r in result.runs if r.status == "failed"}
        ]
        if failed_upstream:
            result.skipped.append({"job": name, "reason": f"upstream_failed:{','.join(failed_upstream)}"})
            result.runs.append(
                audit_mod.record(
                    batch_id="",
                    dataset=job.dataset,
                    source=f"scheduler:{name}",
                    status="skipped",
                    started_at=iso_now(),
                    actor="scheduler",
                    details={"job": name, "reason": "upstream_failed", "upstream": failed_upstream},
                )
            )
            continue
        signature = _input_signature(store, job)
        result.inputs[name] = signature
        if skip_unchanged:
            previous = last_by_job.get(name, {})
            previous_signature = str(previous.get("details", {}).get("input_signature", ""))
            if previous.get("status") == "success" and previous_signature == signature:
                result.skipped.append({"job": name, "reason": "inputs_unchanged"})
                result.runs.append(
                    audit_mod.record(
                        batch_id=previous.get("batch_id", ""),
                        dataset=job.dataset,
                        source=f"scheduler:{name}",
                        status="skipped",
                        started_at=iso_now(),
                        actor="scheduler",
                        details={"job": name, "reason": "inputs_unchanged", "input_signature": signature},
                    )
                )
                continue
        run = run_job(job, store=store, force_dry_run=force_dry_run, sleep=sleep)
        run.details.setdefault("job", name)
        run.details.setdefault("input_signature", signature)
        result.runs.append(run)
    return result


def default_handlers() -> dict[str, JobHandler]:
    """Handlers for the Phase 2N derived chain. Acquired-source jobs excluded.

    ``worldpop_refresh``, ``dukcapil_import`` and ``inalogpal_needs_refresh``
    each need an acquisition step (network or an authorized operator file) and
    therefore register no handler here; they stay blocked with an explicit
    authorization/needs-input reason.
    """
    from . import jobs as _jobs

    return {
        "health_check": _jobs.health_check,
        "calculate_needs": _jobs.calculate_needs,
        "export_features": _jobs.export_features,
        "validate_training_input": _jobs.validate_training_input,
    }


def register_default_handlers() -> dict[str, str]:
    for name, handler in default_handlers().items():
        register_handler(name, handler)
    return registered_handlers()


def describe() -> dict:
    """Machine-readable status used by ``python -m integration.cli schedule``."""
    return {
        "timezone": TZ_NAME,
        "enabled": is_enabled(),
        "env_var": ENV_SCHEDULER_ENABLED,
        "auto_start_on_app_startup": False,
        "executes_in_phase_2a": False,
        "handlers": registered_handlers(),
        "jobs": schedules(),
    }
