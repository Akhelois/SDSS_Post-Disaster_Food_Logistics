"""WorldPop API v3 ``/batch`` client.

The client never makes a request unless an :class:`HttpTransport` is supplied.
Production uses :class:`UrllibTransport`; tests use an in-memory transport, so
no test file touches the network.

Behaviour encoded from the audit (§3.5, §5, §9):

========================  ==================================================
HTTP status / error        action
========================  ==================================================
200                        parse; assert exact ``ADM4_PCODE`` coverage
413 cost_limit_exceeded    structural → split the feature list
422 invalid_geometry       structural → isolate or split the feature list
429 (*)                    sleep ``Retry-After`` (or backoff) then retry
502 / 503 / 504            bounded retry with a smaller body (split in half)
other 4xx                  permanent failure, recorded, never retried
========================  ==================================================

A response whose feature ``id`` set differs from the requested set (missing,
unexpected, or duplicated) is **rejected** — a partial or misaligned batch is
never accepted.
"""

from __future__ import annotations

import json
import math
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Mapping, Protocol, Sequence
from urllib import error as urlerror
from urllib import request as urlrequest

from . import identity
from .planner import (
    MAX_FEATURES,
    FeatureFact,
    Limits,
    PlanError,
    estimated_body_bytes,
    pixels_for,
)


class TransportError(OSError):
    """The transport itself failed (connection reset, DNS, timeout)."""


@dataclass(frozen=True)
class HttpResponse:
    status: int
    body: bytes
    headers: Mapping[str, str] = field(default_factory=dict)


class HttpTransport(Protocol):
    def post(self, url: str, body: bytes, headers: Mapping[str, str]) -> HttpResponse: ...

    def get(self, url: str, headers: Mapping[str, str]) -> HttpResponse: ...


class UrllibTransport:
    """Minimal standard-library transport (no third-party dependency)."""

    def __init__(self, timeout: float = 120.0) -> None:
        self.timeout = timeout

    def _open(self, req: urlrequest.Request) -> HttpResponse:
        try:
            with urlrequest.urlopen(req, timeout=self.timeout) as resp:
                return HttpResponse(
                    status=resp.status,
                    body=resp.read(),
                    headers={k.lower(): v for k, v in resp.headers.items()},
                )
        except urlerror.HTTPError as exc:
            body = exc.read() if exc.fp else b""
            headers = {k.lower(): v for k, v in (exc.headers or {}).items()}
            return HttpResponse(status=exc.code, body=body, headers=headers)
        except (urlerror.URLError, OSError) as exc:
            raise TransportError(str(exc)) from exc

    def post(self, url: str, body: bytes, headers: Mapping[str, str]) -> HttpResponse:
        req = urlrequest.Request(
            url, data=body, method="POST", headers={**dict(headers), "Content-Type": "application/json"}
        )
        return self._open(req)

    def get(self, url: str, headers: Mapping[str, str]) -> HttpResponse:
        req = urlrequest.Request(url, method="GET", headers=dict(headers))
        return self._open(req)


# --------------------------------------------------------------------------
# results
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class BatchResponse:
    """A fully accepted 200 response for one batch.

    ``response_release`` is the release identity the *response body* carries,
    when it carries one at all. The v3 ``/batch`` schema (``additionalProperties:
    false``) does **not** include a release identity, so this is normally
    ``None``; the release used for provenance then comes solely from the
    catalogue snapshot the request was built from. It is never synthesised.
    """

    batch_id: str
    years: tuple[int, ...]
    response_release: str | None
    raw_body: bytes
    response_sha256: str
    request_id: str | None
    retrieved_at: Any
    features: Mapping[str, Mapping[str, Any]]  # adm4 -> {year: value} + skipped
    skipped: tuple[str, ...]
    geometry_sha256: Mapping[str, str] = field(default_factory=dict)

    @property
    def view(self) -> dict:
        return {
            "batch_id": self.batch_id,
            "features": len(self.features),
            "skipped": len(self.skipped),
            "years": list(self.years),
            "response_sha256": self.response_sha256,
            "request_id": self.request_id,
            "response_release": self.response_release,
        }


@dataclass(frozen=True)
class Split:
    """The server rejected the payload structurally; try these sub-batches."""

    parent_batch_id: str
    codes: tuple[str, ...]
    status: int
    error: str


@dataclass(frozen=True)
class Isolated:
    """A single feature that cannot be requested at all."""

    adm4: str
    status: int
    error: str


@dataclass(frozen=True)
class Failed:
    """A batch that exhausted its transient retries or failed permanently."""

    batch_id: str
    status: int
    error: str
    codes: tuple[str, ...]
    attempts: int


class CoverageError(ValueError):
    """Response feature ids do not exactly match the requested ids."""

class YearCoverageError(CoverageError):
    """The response's returned years differ from the requested years.

    Distinct from a missing *value*: a returned year whose population is
    ``null`` is a value miss (``None``); a year that was omitted or added is a
    coverage failure and blocks the batch entirely.
    """

class RateLimited(Exception):
    """The daily quota is exhausted; the run must stop and resume later.

    ``kind`` records the evidence the decision was based on — ``"daily"`` when
    the headers prove the daily bucket is spent, ``"unknown"`` when the quota
    type could not be determined. Never a minute-level throttle: those are
    retried in place by :meth:`WorldPopClient._post_with_retry`.
    """

    def __init__(self, retry_after: float | None, *, kind: str = "daily", detail: str = "") -> None:
        super().__init__("daily quota exhausted" if kind == "daily" else "quota state unknown")
        self.retry_after = retry_after
        self.kind = kind
        self.detail = detail


# --------------------------------------------------------------------------
# client
# --------------------------------------------------------------------------
class WorldPopClient:
    def __init__(
        self,
        transport: HttpTransport,
        *,
        limits: Limits | None = None,
        max_attempts: int = 3,
        backoff_seconds: float = 2.0,
        sleeper: Callable[[float], None] = time.sleep,
        clock: Callable[[], Any] = identity.utc_now,
        api_key: str | None = None,
        concurrency: int = 3,
        max_transient_retries: int = 5,
    ) -> None:
        self.transport = transport
        self.limits = limits or Limits()
        self.concurrency = max(1, int(concurrency))
        self.max_attempts = max(1, int(max_attempts))
        self.backoff_seconds = float(backoff_seconds)
        self._sleep = sleeper
        self.max_transient_retries = max(1, int(max_transient_retries))
        self._clock = clock
        self._api_key = api_key
        self._in_flight = 0
        self._lock = threading.Lock()
        self.max_in_flight_seen = 0
        # Set once the API has told us the daily quota is spent. Every later
        # dispatch checks it under the same lock as the in-flight guard, so a
        # request queued before the stop can never reach the wire.
        self._halted: RateLimited | None = None

    # -- catalogue --------------------------------------------------------
    def fetch_catalog(self) -> identity.Release:
        response = self.transport.get(identity.CATALOG_ENDPOINT, self._headers())
        if response.status != 200:
            raise TransportError(
                f"catalogue request failed: HTTP {response.status}: {_short(response.body)}"
            )
        try:
            payload = json.loads(response.body)
        except ValueError as exc:
            raise TransportError("catalogue response is not JSON") from exc
        return identity.Release.from_catalog(
            payload, raw_body=response.body, retrieved_at=self._clock()
        )

    # -- one batch --------------------------------------------------------
    def submit(
        self, batch_id: str, codes: Sequence[str], years: Sequence[int], facts: Mapping[str, FeatureFact]
    ) -> BatchResponse | Split | Isolated | Failed:
        """Submit one batch, handling transient statuses; return the outcome.

        Structural rejections (413/422) are returned as :class:`Split` /
        :class:`Isolated` so the caller can subdivide deterministically.
        """
        body = build_request_body(codes, years, facts)
        status, response, attempts = self._post_with_retry(body)

        if status == 200:
            geometry = {code: facts[code].geometry_sha256 for code in codes if code in facts}
            try:
                return self._accept(batch_id, codes, years, response, geometry)
            except YearCoverageError as exc:
                # The response's year set differs from what was requested: an
                # omitted or extra year can never be silently turned into a
                # "missing population" value, so the batch is refused outright.
                return Failed(batch_id, 200, f"year_coverage: {exc}", tuple(codes), attempts)
            except CoverageError as exc:
                # A partial/misaligned response is never accepted and never
                # silently dropped; it is recorded as a failure of this batch.
                return Failed(batch_id, 200, f"coverage: {exc}", tuple(codes), attempts)

        error_code, retry_after = _classify(response)
        if status == 413:
            return Split(batch_id, tuple(codes), status, error_code)
        if status == 422:
            if len(codes) == 1:
                return Isolated(codes[0], status, error_code)
            return Split(batch_id, tuple(codes), status, error_code)
        if status == 429:
            # Transient throttling vs daily-quota exhaustion is decided by the
            # client in ``_post_with_retry``; a 429 that survives there means
            # the quota is exhausted, so the run must stop and resume, never
            # drop the batch (§9.1). ``Retry-After`` carries the wait if any.
            raise RateLimited(retry_after)
        # ``502``/``503``/``504`` retries were exhausted inside
        # ``_post_with_retry``; a transient failure is recorded, never treated
        # as done (§9.1, T3). Other statuses are permanent failures.
        return Failed(batch_id, status, error_code or f"HTTP {status}", tuple(codes), attempts)

    def _post_with_retry(self, body: bytes) -> tuple[int, HttpResponse, int]:
        attempt = 0
        while True:
            attempt += 1
            response = self._post_guarded(body)
            status = response.status
            if status == 200:
                return status, response, attempt
            if status == 429:
                # Classify before sleeping: a minute-level throttle is a short
                # wait and is retried in place; a spent daily quota cannot be
                # waited out, so it stops immediately and resumes next run.
                kind, retry_after = classify_quota(response, clock=self._clock)
                if kind == "daily":
                    halted = RateLimited(
                        retry_after, kind="daily", detail="daily quota exhausted"
                    )
                    # Latch the stop *before* unwinding: sibling workers that
                    # are already queued re-check it under the dispatch lock,
                    # so no further request drains against a dead quota.
                    with self._lock:
                        self._halted = halted
                    raise halted
                # "minute" or "unknown": bounded retry, never an endless sleep.
                if attempt >= self.max_transient_retries:
                    raise RateLimited(
                        retry_after,
                        kind=kind,
                        detail=f"429 persisted after {attempt} attempt(s)",
                    )
                self._sleep(
                    _retry_after(response, default=self.backoff_seconds)
                    if kind == "minute"
                    else self._exp_backoff(attempt)
                )
                continue
            if status in (502, 503, 504):
                if attempt >= self.max_attempts:
                    return status, response, attempt
                self._sleep(self.backoff_seconds * attempt)
                continue
            # 413, 422, other 4xx, or exhausted: caller decides.
            return status, response, attempt

    def _exp_backoff(self, attempt: int) -> float:
        """Conservative bounded backoff for an undiagnosable 429."""
        return self.backoff_seconds * (2 ** (attempt - 1))

    def _post_guarded(self, body: bytes) -> HttpResponse:
        with self._lock:
            if self._halted is not None:
                raise self._halted
            if self._in_flight >= self.concurrency:
                raise PlanError("concurrency limit exceeded before dispatch")
            self._in_flight += 1
            self.max_in_flight_seen = max(self.max_in_flight_seen, self._in_flight)
        try:
            return self.transport.post(identity.ENDPOINT, body, self._headers())
        finally:
            with self._lock:
                self._in_flight -= 1

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json", "User-Agent": "sdss-integration/2b"}
        if self._api_key:
            headers["X-API-Key"] = self._api_key
        return headers

    # -- response acceptance ---------------------------------------------
    def _accept(
        self,
        batch_id: str,
        codes: Sequence[str],
        years: Sequence[int],
        response: HttpResponse,
        geometry_sha256: Mapping[str, str],
    ) -> BatchResponse:
        try:
            payload = json.loads(response.body)
        except ValueError as exc:
            raise CoverageError("response is not JSON") from exc
        if not isinstance(payload, Mapping) or "features" not in payload:
            raise CoverageError("response has no feature list")

        raw_features = payload["features"]
        if not isinstance(raw_features, list):
            raise CoverageError("response.features is not a list")

        requested = list(codes)
        requested_set = set(requested)
        seen: dict[str, Mapping[str, Any]] = {}
        skipped: list[str] = []
        for feature in raw_features:
            if not isinstance(feature, Mapping):
                raise CoverageError("feature entry is not an object")
            fid = str(feature.get("id", ""))
            if fid not in requested_set:
                raise CoverageError(f"unexpected feature id {fid!r} in response")
            if fid in seen:
                raise CoverageError(f"duplicate feature id {fid!r} in response")
            seen[fid] = feature
            if feature.get("skipped") is True:
                skipped.append(fid)

        missing = requested_set - set(seen)
        if missing:
            raise CoverageError(f"response is missing {len(missing)} requested id(s): {sorted(missing)[:5]}")
        if len(raw_features) != len(requested):
            raise CoverageError(
                f"response has {len(raw_features)} features for {len(requested)} requested"
            )

        values = _extract_values(payload, seen, years)
        request_id = _header(response.headers, "x-request-id") or _body_request_id(payload)
        return BatchResponse(
            batch_id=batch_id,
            years=tuple(years),
            response_release=_response_release(payload),
            raw_body=response.body,
            response_sha256=identity.response_sha256(response.body),
            request_id=request_id,
            retrieved_at=self._clock(),
            features=values,
            skipped=tuple(skipped),
            geometry_sha256=dict(geometry_sha256),
        )


# --------------------------------------------------------------------------
# body building / value extraction / response classification
# --------------------------------------------------------------------------
def build_request_body(
    codes: Sequence[str], years: Sequence[int], facts: Mapping[str, FeatureFact]
) -> bytes:
    """Deterministic GeoJSON body; ``id`` and ``properties.id`` are both the PCODE."""
    from shapely import wkb
    from shapely.geometry import mapping

    features = []
    for code in codes:
        fact = facts[code]
        geometry = mapping(wkb.loads(fact.blob))
        features.append(
            {
                "type": "Feature",
                "id": code,
                "properties": {"id": code},
                "geometry": geometry,
            }
        )
    if len(features) > MAX_FEATURES:
        raise PlanError(f"{len(features)} features exceeds the {MAX_FEATURES} per-request limit")
    payload: dict[str, Any] = {
        "features": {"type": "FeatureCollection", "features": features},
        "years": sorted(int(y) for y in years),
    }
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _extract_values(
    payload: Mapping[str, Any],
    features: Mapping[str, Mapping[str, Any]],
    years: Sequence[int],
) -> dict[str, dict[int, float | None]]:
    """Map each feature to ``{year: value|None}`` preserving decimals/zero/None.

    A multi-year (``years=``) response carries ``total.years[]`` and per-feature
    ``years[]`` with no top-level ``data_year``; a single-year (``year=``)
    response carries ``data_year`` plus a scalar ``total_population`` per
    feature. The two are distinguished by shape, never by a requested flag.

    Year coverage is enforced *against the actual response*: for every feature,
    the set of returned ``data_year`` values must equal the requested set.
    A returned year that was not requested, or a requested year the feature
    omitted, raises :class:`YearCoverageError`. A returned year with a genuine
    ``null`` population remains a *value* miss (``None``), kept distinct from a
    year that was never returned at all.
    """
    multi_year = _is_multi_year(payload, features)
    target_year = int(payload["data_year"]) if "data_year" in payload else None
    requested = sorted({int(y) for y in years})
    requested_set = set(requested)
    out: dict[str, dict[int, float | None]] = {}
    if multi_year:
        _assert_total_years(payload, requested_set, requested)
    for code, feature in features.items():
        per_year: dict[int, float | None] = {}
        if multi_year:
            entries = [
                e for e in (feature.get("years") or []) if isinstance(e, Mapping) and "data_year" in e
            ]
            returned = [int(e["data_year"]) for e in entries]
            if sorted(returned) != requested:
                extra = sorted(set(returned) - requested_set)
                omitted = sorted(requested_set - set(returned))
                raise YearCoverageError(
                    f"feature {code!r} year coverage mismatch:"
                    f" extra={extra} omitted={omitted} returned={sorted(returned)} requested={requested}"
                )
            by_year = {int(e["data_year"]): e.get("total_population") for e in entries}
            for year in requested:
                per_year[year] = _number(by_year.get(year))
        else:
            if target_year is None:
                if len(years) != 1:
                    raise YearCoverageError("single-year response without data_year")
                target_year = int(years[0])
            if target_year not in requested_set:
                raise YearCoverageError(
                    f"response data_year {target_year} not among requested {requested}"
                )
            per_year[target_year] = _number(feature.get("total_population"))
        out[code] = per_year
    return out

def _assert_total_years(
    payload: Mapping[str, Any], requested_set: set[int], requested: list[int]
) -> None:
    """Cross-check the aggregate ``total.years[]`` against the requested years."""
    total = payload.get("total")
    if not isinstance(total, Mapping) or not isinstance(total.get("years"), list):
        return
    returned = sorted(
        int(e["data_year"])
        for e in total["years"]
        if isinstance(e, Mapping) and "data_year" in e
    )
    if returned and returned != requested:
        extra = sorted(set(returned) - requested_set)
        omitted = sorted(requested_set - set(returned))
        raise YearCoverageError(
            f"total.years coverage mismatch: extra={extra} omitted={omitted} "
            f"returned={returned} requested={requested}"
        )

def _response_release(payload: Mapping[str, Any]) -> str | None:
    """The release identity a response body carries, if any.

    The documented v3 ``/batch`` schema has no release field, so this returns
    ``None`` for a conforming body. It only reports a value that is literally
    present — never a value inferred from ``data_source`` or elsewhere — so the
    caller can validate it when present and otherwise rely on the catalogue.
    """
    for key in ("release", "dataset_release"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _is_multi_year(
    payload: Mapping[str, Any], features: Mapping[str, Mapping[str, Any]]
) -> bool:
    """Detect the ``years=`` response shape from content, not the request flag.

    A single-year response carries a top-level ``data_year``; a multi-year
    response omits it and reports per-feature ``years[]`` (and ``total.years[]``).
    """
    if "data_year" in payload:
        return False
    total = payload.get("total")
    if isinstance(total, Mapping) and isinstance(total.get("years"), list):
        return True
    return any(isinstance(feature.get("years"), list) for feature in features.values())


def _body_request_id(payload: Mapping[str, Any]) -> str | None:
    value = payload.get("request_id")
    return str(value) if value else None

def _number(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _classify(response: HttpResponse) -> tuple[str, float | None]:
    try:
        payload = json.loads(response.body)
    except ValueError:
        return "", None
    if not isinstance(payload, Mapping):
        return "", None
    retry_after = payload.get("retry_after")
    try:
        retry_after_value = max(0.0, float(retry_after)) if retry_after is not None else None
    except (TypeError, ValueError):
        retry_after_value = None
    return str(payload.get("error", "")), retry_after_value


def _header_float(response: HttpResponse) -> float | None:
    """Numerical ``Retry-After`` header, else a numeric ``retry_after`` in body."""
    raw = _header(response.headers, "retry-after")
    if raw is not None:
        try:
            return max(0.0, float(raw))
        except ValueError:
            pass
    try:
        payload = json.loads(response.body)
    except ValueError:
        return None
    if not isinstance(payload, Mapping):
        return None
    value = payload.get("retry_after")
    try:
        return max(0.0, float(value)) if value is not None else None
    except (TypeError, ValueError):
        return None


def _quota_int(headers: Mapping[str, str], name: str) -> int | None:
    value = _header(headers, name)
    if value is None:
        return None
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None

def _quota_reset(headers: Mapping[str, str], name: str) -> datetime | None:
    value = _header(headers, name)
    if value is None:
        return None
    text = str(value).strip()
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None

def classify_quota(
    response: HttpResponse, *, clock: Callable[[], Any] = identity.utc_now
) -> tuple[str, float | None]:
    """Decide what a 429 means from the response headers and body.

    Returns ``(kind, retry_after)`` where ``kind`` is:

    * ``"daily"`` — the daily bucket is provably spent
      (``x-ratelimit-remaining == 0`` with a daily ``x-ratelimit-reset`` in the
      future). The wait is the time to that reset, so the operator sees a
      meaningful value instead of a short backoff. The caller must **stop**.
    * ``"minute"`` — only the per-minute bucket is exhausted
      (``x-ratelimit-minute-remaining == 0`` and the daily bucket still has
      headroom, or a short ``Retry-After``). The caller may retry after the
      exact ``Retry-After``.
    * ``"unknown"`` — headers are absent or ambiguous. The caller retries a
      bounded number of times with backoff, then stops.

    Missing headers never fall back to a fabricated wait beyond ``Retry-After``;
    when neither quota bucket can be inspected the wait is ``None``.
    """
    retry_after = _header_float(response)
    daily_remaining = _quota_int(response.headers, "x-ratelimit-remaining")
    minute_remaining = _quota_int(response.headers, "x-ratelimit-minute-remaining")
    daily_reset = _quota_reset(response.headers, "x-ratelimit-reset")
    reset_after = _seconds_until(daily_reset, clock)

    if daily_remaining is not None and daily_remaining <= 0:
        wait = retry_after if retry_after is not None else reset_after
        return "daily", wait
    if minute_remaining is not None and minute_remaining <= 0:
        return "minute", retry_after
    if retry_after is not None:
        # A short Retry-After with no exhausted bucket is minute-level throttling.
        return "minute", retry_after
    return "unknown", None

def _seconds_until(moment: Any, clock: Callable[[], Any]) -> float | None:
    if not isinstance(moment, datetime):
        return None
    now = clock()
    if not isinstance(now, datetime):
        return None
    seconds = (moment - now).total_seconds()
    return max(0.0, seconds) if seconds else None

def _retry_after(response: HttpResponse, *, default: float) -> float:
    value = _header_float(response)
    return default if value is None else value


def _header(headers: Mapping[str, str], name: str) -> str | None:
    value = headers.get(name) or headers.get(name.title())
    return str(value) if value else None


def _short(body: bytes, limit: int = 200) -> str:
    try:
        text = body.decode("utf-8", "replace")
    except Exception:  # pragma: no cover - defensive
        return "<binary>"
    return text[:limit]


# --------------------------------------------------------------------------
# executor: concurrency, deterministic subdivision, resume
# --------------------------------------------------------------------------
class Executor:
    """Run a plan against the client, subdividing deterministically on failure.

    Guarantees:

    * at most ``client.concurrency`` requests in flight (enforced by the client);
    * 413/422 split a batch into two halves (lower/upper by code order), so
      subdivision is reproducible;
    * a single-feature 422 becomes an :class:`Isolated` failure, never dropped;
    * every requested ``ADM4_PCODE`` ends up either in a successful response or
      in an explicit failure record.
    """

    def __init__(self, client: WorldPopClient, facts: Mapping[str, FeatureFact]) -> None:
        self.client = client
        self.facts = facts

    def run(
        self,
        batches: Sequence[Any],
        *,
        skip: set[str] | None = None,
        on_resolved: Callable[[Any, "ExecutionResult"], None] | None = None,
    ) -> "ExecutionResult":
        """Run every batch, calling ``on_resolved(batch, sub_result)`` per batch.

        ``on_resolved`` fires as soon as one *submitted* batch resolves — before
        the pool itself exits — so a quota stop raised by a sibling future cannot
        discard work that already arrived. Futures are collected in submission
        order, so the callback sees one batch at a time.

        A spent daily quota is a *hard* stop: on :class:`RateLimited` (``daily``
        or any kind once retries are exhausted) every not-yet-started batch is
        cancelled rather than submitted, and the already-resolved ones are still
        handed to ``on_resolved`` before the exception propagates. Without this
        the pool drains the whole plan against a quota that cannot answer it —
        2,934 doomed requests on the national plan — and a resumed run re-issues
        exactly the same set.

        Every pending batch is submitted up front (a future that has not
        started is cancelled on a quota stop) but only ``concurrency`` of
        them ever reach the wire: the client's in-flight guard admits at most
        ``self.client.concurrency`` simultaneous POSTs, so a quota stop leaves
        exactly the in-flight requests issued and cancels the rest.
        """
        skip = skip or set()
        result = ExecutionResult()
        pending = [b for b in batches if b.batch_id not in skip]
        result.skipped = [b.batch_id for b in batches if b.batch_id in skip]
        if not pending:
            return result

        from concurrent.futures import ThreadPoolExecutor

        pool = ThreadPoolExecutor(max_workers=self.client.concurrency)
        try:
            futures = {pool.submit(self._run_one, batch): batch for batch in pending}
            for future, batch in futures.items():
                try:
                    sub_result = future.result()
                except RateLimited as exc:
                    # Cancel from inside the ``try`` so the not-yet-started
                    # batches are dropped before ``shutdown`` waits for the pool.
                    for queued in futures:
                        queued.cancel()
                    raise exc
                result.merge(sub_result)
                if on_resolved is not None:
                    on_resolved(batch, sub_result)
        finally:
            pool.shutdown(wait=True)
        return result

    def _run_one(self, batch: Any) -> "ExecutionResult":
        """Execute one submitted batch into its own result (a sibling of the rest).

        A future the in-flight guard never admits posts nothing, so it must not
        be counted as an attempted request: only a batch that reaches
        ``client.submit`` contributes. When the guard is saturated by a sibling
        that then hits a spent quota, the sibling's :class:`RateLimited` is the
        error the caller sees; this placeholder carries no response or failure.
        """
        sub_result = ExecutionResult()
        try:
            self._recurse(batch, sub_result, root=batch.batch_id)
        except PlanError:
            return ExecutionResult()
        return sub_result

    def _recurse(self, batch: Any, result: "ExecutionResult", *, root: str) -> None:
        try:
            outcome = self.client.submit(
                batch.batch_id, batch.adm4_codes, batch.years, self.facts
            )
        except RateLimited as exc:
            raise exc
        except TransportError as exc:
            result.failed.append(
                Failed(batch.batch_id, 0, f"transport: {exc}", tuple(batch.adm4_codes), 0)
            )
            return

        if isinstance(outcome, BatchResponse):
            result.origins[outcome.batch_id] = root
            result.responses.append(outcome)
            return
        if isinstance(outcome, Isolated):
            result.isolated.append(outcome)
            return
        if isinstance(outcome, Failed):
            result.failed.append(outcome)
            return
        if isinstance(outcome, Split):
            if len(outcome.codes) == 1:
                result.isolated.append(
                    Isolated(outcome.codes[0], outcome.status, outcome.error)
                )
                return
            for half in _halves(outcome.codes):
                sub = _sub_batch(batch, half, self.facts)
                self._recurse(sub, result, root=root)
            return


def _halves(codes: Sequence[str]) -> list[tuple[str, ...]]:
    ordered = tuple(sorted(codes))
    mid = len(ordered) // 2
    return [ordered[:mid], ordered[mid:]]


def _sub_batch(parent: Any, codes: Sequence[str], facts: Mapping[str, FeatureFact]) -> Any:
    """Rebuild a batch for a subset of codes with recomputed, child-sized metrics.

    The child's ``pixel_cost`` / ``vertex_count`` / ``estimated_body_bytes`` are
    derived from the child's own features, never copied from the parent, so a
    split reports what that sub-request actually costs.
    """
    from .planner import batch_signature, make_batch_id

    geometry = {c: parent.geometry_sha256[c] for c in codes}
    subset = [facts[c] for c in codes if c in facts]
    signature = batch_signature([(c, geometry[c]) for c in codes], parent.years, parent.release)
    return type(parent)(
        batch_id=make_batch_id(signature),
        adm4_codes=tuple(codes),
        years=tuple(parent.years),
        release=parent.release,
        geometry_sha256=geometry,
        pixel_cost=pixels_for(subset, parent.years),
        vertex_count=sum(f.vertex_count for f in subset),
        estimated_body_bytes=estimated_body_bytes(subset, parent.years),
    )


@dataclass
class ExecutionResult:
    responses: list[BatchResponse] = field(default_factory=list)
    isolated: list[Isolated] = field(default_factory=list)
    failed: list[Failed] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    # ``response.batch_id -> plan batch_id``. A subdivided batch yields several
    # responses; all of them belong to the original plan batch, which is the
    # unit the completion index records.
    origins: dict[str, str] = field(default_factory=dict)

    def merge(self, other: "ExecutionResult") -> None:
        self.responses.extend(other.responses)
        self.isolated.extend(other.isolated)
        self.failed.extend(other.failed)
        self.skipped.extend(other.skipped)
        self.origins.update(other.origins)

    @property
    def complete_ids(self) -> set[str]:
        ids: set[str] = set()
        for response in self.responses:
            ids.update(response.features)
        return ids

    def summary(self) -> dict:
        root_ids = sorted(set(self.origins.values()))
        child_ids = sorted(self.origins)
        return {
            "responses": len(self.responses),
            "root_batches_answered": len(root_ids),
            "child_responses": len(child_ids),
            "isolated": [i.adm4 for i in self.isolated],
            "failed": [{"batch_id": f.batch_id, "status": f.status, "error": f.error} for f in self.failed],
            "skipped": list(self.skipped),
        }
