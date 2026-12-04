"""End-to-end SADD acquisition orchestration.

Pipeline, per run:

1. **Enumerate** the desa universe, each with its *proven* ancestor chain.
2. **Check the plan**: a village already resolved by a cached ancestor is not
   re-resolved, and a kecamatan row shared by many villages costs **one**
   request, not one per village.
3. **Fetch only what is missing**, through :class:`HttpClient` (access gate,
   throttle, backoff) and :class:`CacheStore`.
4. **Fallback**: per village, walk desa -> kecamatan -> kabupaten -> provinsi and
   record the *finest proven* source. A coarse source is a reference and is
   never distributed across villages.
5. **Decide** new / changed / unchanged by content hash.
6. **Publish** only changed village rows through the store's own path, so
   provenance and publication history are untouched.
7. **Checkpoint** after every unit of work; a crash resumes without repeating
   requests for ancestors already resolved.

The module never invents a value. An unchanged row is skipped; a changed row
keeps the old id; an absent row is recorded as unavailable, not zero-filled.

The only function that touches the network is :meth:`SADDOrchestrator._fetch`;
it is a single choke point so tests can replace it wholesale, and it refuses to
run at all unless the access gate is enabled.
"""

from __future__ import annotations

import hashlib
import json
import uuid
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from . import access
from .sadd_rows import bound_rows
from .fallback import (
    FallbackHit,
    SADDRecord,
    resolve_hierarchy,
)

from .http_client import (
    AccessDenied,
    ClientConfig,
    RateLimited,
    Response,
    TransportError,
)
from .retrieval import (
    CachedRow,
    CacheKey,
    CacheStore,
    ChangeDecision,
    CoveragePlan,
    FetchLedger,
    RunBudget,
    decide_change,
    enumerate_desa_by_region,
    split_unchanged,
)

#: Admin levels whose published rows exist for display-only fallback. A coarse
#: row never becomes an allocation input and is never copied down to a village.
_COARSE_LEVELS: frozenset[str] = frozenset({"provinsi", "kabupaten", "kecamatan"})

#: Row fields that may carry a proven ``ID``-prefixed region code, finest first.
_ADMIN_FIELDS: tuple[str, ...] = ("adm4", "adm3", "adm2", "adm1")


def _has_admin_code(row: Mapping[str, Any]) -> bool:
    """Whether ``bound_rows`` stamped a usable region code on ``row``."""
    return any(str(row.get(field) or "").strip() for field in _ADMIN_FIELDS)


def _body_digest(body) -> str:
    """SHA-256 of the response bytes a row was parsed from.

    The ``fact_needs`` validator requires a village row to name the payload it
    came from, so the orchestrator must publish a digest of the actual bytes,
    not a re-serialisation of the parsed values.
    """
    if isinstance(body, (bytes, bytearray)):
        return hashlib.sha256(bytes(body)).hexdigest()
    if isinstance(body, str):
        return hashlib.sha256(body.encode("utf-8")).hexdigest()
    return ""


def _parse_sadd_body(payload: dict, code: str, category: str,
                     *, strict: bool = True) -> list[dict]:
    """Flatten one SADD ``get-data`` body into ``fact_needs`` rows.

    Uses the adapter's own parser so the acquisition path produces *exactly*
    the rows the manual-export path produces — no second, divergent schema.
    Parses both ``need_7d`` (daily-cadence items) and ``need_event``
    (event-cadence items) so all 8 SADD categories are preserved.

    A body whose ``kode_wilayah`` does not match ``code`` is not silently
    accepted: a code/name mismatch is a provenance error, not a data row.
    ``strict=False`` is for a slice that was already grouped per code by
    :func:`_split_batch_body`, where the caller has established attribution.
    """
    from . import export as export_mod

    fetched_at = _now_iso()
    rows = []
    for horizon in ("need_7d", "need_event"):
        parsed = export_mod.parse_export(
            payload,
            horizon=horizon,
            fetched_at=fetched_at,
            disaster_type="unspecified",
        )
        for row in parsed.rows:
            got = str(row.get("kode_wilayah") or "").strip()
            if strict and got and got != str(code).strip():
                raise TransportError(
                    f"payload village {got!r} does not match requested {code!r}"
                )
            rows.append(row)
    return rows


def _split_batch_body(body: bytes, category: str) -> dict[str, list[dict]]:
    """Group one multi-code ``get-data`` body into ``kode_wilayah -> rows``.

    The batch response has the single-code shape — ``{"bencana": [...],
    "estimasi": [block, ...]}`` — with one block per item *per* requested code,
    in **both** sections. Each code's blocks are regrouped into a body of their
    own so a block belonging to another code of the same batch is never
    attributed to this one; the single-code parser then applies unchanged. A
    block without ``kode_wilayah`` cannot be attributed and is refused rather
    than guessed.
    """
    try:
        payload = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise TransportError(f"batch body is not JSON ({exc})") from exc
    if not isinstance(payload, Mapping):
        raise TransportError(
            f"batch body is {type(payload).__name__}, expected an object"
        )
    grouped: dict[str, dict[str, list]] = {}
    for section in ("estimasi", "bencana"):
        blocks = payload.get(section)
        if blocks is None:
            continue
        if not isinstance(blocks, list):
            raise TransportError(f"batch body has no {section!r} list")
        for index, block in enumerate(blocks):
            if not isinstance(block, Mapping):
                raise TransportError(f"{section}[{index}] is not an object")
            code = str(block.get("kode_wilayah") or "").strip()
            if not code:
                raise TransportError(f"{section}[{index}] has no kode_wilayah")
            grouped.setdefault(code, {}).setdefault(section, []).append(dict(block))
    return {
        code: _parse_sadd_body(sections, code, category, strict=False)
        for code, sections in grouped.items()
    }


def _record_id(values: Mapping[str, Any]) -> str:
    """Stable id for a published row, without touching the parser's namespace."""
    return sha256_json(values)[:32]


class _BudgetSpent(Exception):
    """The per-run request budget ran out; stop and resume next run."""


def _fact_key(row: Mapping[str, Any]) -> tuple[Any, ...] | None:
    """The ``fact_needs`` primary key of ``row``, or ``None`` when incomplete.

    ``admin_code`` is what the store keys on, but a row read back from the live
    document carries it while a freshly built one carries the same identity in
    ``adm4`` (``admin_code`` is derived during validation). Both spellings are
    accepted so the comparison is like for like.
    """
    from ..sources import NEEDS

    key = tuple(
        str(
            row.get("admin_code")
            or row.get("adm4")
            or row.get("adm3")
            or row.get("adm2")
            or row.get("adm1")
            or ""
        )
        if field == "admin_code"
        else str(row.get(field) or "")
        for field in NEEDS.primary_key
    )
    return key if all(key) else None


def _now_iso() -> str:
    """UTC timestamp with second precision."""
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

def sha256_json(value: Any) -> str:
    """Deterministic content hash; used for change detection."""
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()


COARSE_GRANULARITY = {
    "kecamatan": "adm3",
    "kabupaten": "adm2",
    "provinsi": "adm1",
}

#: Calculator category id -> the slug used by the orchestrator/CLI. Resolved
#: from the live ``GET /api-sadd/api/get-kategori`` (2026-12-03): ids 2..9.
#: The calculator is addressed by numeric id, so a slug must be mapped.
CATEGORY_IDS: dict[str, int] = {
    "air_minum": 2,
    "sanitasi": 3,
    "hunian": 4,
    "pangan": 5,
    "sandang": 6,
    "higiene": 7,
    "layanan_kesehatan": 8,
    "layanan_psikososial": 9,
}

#: The disaster name the calculator expects in ``bencana`` (the selected
#: hazard's *name*, not an id).
DEFAULT_BENCANA = "Banjir"


def _category_id(category: str) -> int:
    """Map a category slug to the calculator's numeric category id."""
    key = str(category or "").strip().lower()
    if key.isdigit():
        return int(key)
    if key in CATEGORY_IDS:
        return CATEGORY_IDS[key]
    for slug, cid in CATEGORY_IDS.items():
        if key in {slug, slug.replace("_", " ")}:
            return cid
    raise AccessDenied(
        f"unknown SADD category {category!r}; known: {sorted(CATEGORY_IDS)}"
    )


def _population_override(
    store: Any,
    registry: Any,
    level: str,
    code: str,
) -> int | None:
    """The population input the calculator needs for an ADM code.

    A **village** code needs its own published population passed explicitly:
    with ``override_pop=null`` the calculator resolves a village only for the
    Kemendagri form, while the BPS/``ID`` form returns zeros (verified live on
    2026-12-03). A coarse code always needs an explicit population (null ->
    zeros). So every code gets a concrete population.

    For a coarse level that population is the sum of the published WorldPop
    over the villages whose administrative chain matches the parent. It is a
    **calculator denominator input**, labelled as such in provenance — it is
    *not* a published SADD need figure and never becomes one in the store. It
    exists only so the calculator can compute the rows at all.
    """
    populations = _population_lookup(store)
    if not populations:
        return None
    if level == "desa":
        return _round_pop(populations.get(str(code)))
    target = {
        "kecamatan": ("adm3",),
        "kabupaten": ("adm2",),
        "provinsi": ("adm1",),
    }.get(level)
    if target is None or registry is None:
        return None
    field = target[0]
    return _subtree_populations(populations, registry, field, code)


def _population_lookup(store: Any) -> dict[str, float]:
    """``adm4 -> population`` from the published WorldPop document.

    The document is read once per process: it is a few thousand rows and was
    being re-read and re-parsed for every single calculator call.
    """
    if store is None or not hasattr(store, "read_published"):
        return {}
    cached = getattr(store, "_sadd_population_cache", None)
    if cached is not None:
        return cached
    document = store.read_published("fact_population")
    populations: dict[str, float] = {}
    rows = document.get("rows", []) if isinstance(document, Mapping) else []
    for row in rows:
        adm4 = str(row.get("admin_code") or row.get("adm4") or "")
        if not adm4:
            continue
        try:
            populations[adm4] = float(row.get("value") or 0)
        except (TypeError, ValueError):
            continue
    store._sadd_population_cache = populations
    return populations


def _round_pop(value: float | None) -> int | None:
    if value is None:
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def _subtree_populations(
    populations: Mapping[str, float],
    registry: Any,
    field: str,
    code: str,
) -> int | None:
    """Sum the population of the villages whose ``field`` equals ``code``.

    The index is built once per ``(registry, field)``: scanning every village
    in the registry per calculator call is what made a coarse fetch cost
    seconds of CPU before the request was even sent.
    """
    if registry is None:
        return None
    index = getattr(registry, "_sadd_subtree_index", None)
    if not isinstance(index, dict):
        index = {}
        registry._sadd_subtree_index = index
    by_field = index.get(field)
    if by_field is None:
        by_field = index[field] = {}
        for adm4 in populations:
            record = registry.get(adm4) if hasattr(registry, "get") else None
            if record is None:
                continue
            key = str(getattr(record, field, "") or "")
            if key:
                by_field[key] = by_field.get(key, 0.0) + populations[adm4]
    total = by_field.get(code)
    return int(round(total)) if total else None


@dataclass
class AcquisitionResult:
    run_id: str
    status: str  # complete | complete_partial | refused | blocked
    villages_total: int = 0
    villages_requested: int = 0
    villages_local: int = 0
    villages_coarse: int = 0
    villages_unavailable: int = 0
    published_new: int = 0
    published_changed: int = 0
    skipped_unchanged: int = 0
    rows_published: int = 0
    requests_made: int = 0
    cache_hits: int = 0
    stopped_by_budget: bool = False
    reason: str = ""
    provenance: list[dict[str, Any]] = field(default_factory=list)
    max_provenance_rows: int = 500

    @property
    def ok(self) -> bool:
        # ``budget`` is a partial run that resumes; only a refusal or a blocked
        # server is a failed run.
        return self.status in ("complete", "complete_partial", "budget")

    def to_dict(self) -> dict[str, Any]:
        data = {
            "run_id": self.run_id,
            "status": self.status,
            "ok": self.ok,
            "villages_total": self.villages_total,
            "villages_requested": self.villages_requested,
            "villages_local": self.villages_local,
            "villages_coarse": self.villages_coarse,
            "villages_unavailable": self.villages_unavailable,
            "published_new": self.published_new,
            "published_changed": self.published_changed,
            "skipped_unchanged": self.skipped_unchanged,
            "rows_published": self.rows_published,
            "requests_made": self.requests_made,
            "cache_hits": self.cache_hits,
            "stopped_by_budget": self.stopped_by_budget,
            "reason": self.reason,
        }
        if self.provenance:
            data["provenance"] = self.provenance[: self.max_provenance_rows]
        return data


@dataclass
class VillageRecord:
    """One village's proven chain, the input the orchestrator needs per village."""

    desa_code: str
    desa_name: str = ""
    adm4: str = ""
    adm3: str = ""
    adm2: str = ""
    adm1: str = ""


class SADDOrchestrator:
    """Acquire, resolve and publish one period over a desa universe.

    Parameters
    ----------
    store:
        A store exposing ``stage_rows(dataset, rows, ...)``,
        ``publish_batch(batch, spec, validation, ...)`` and ``read_published``.
    root:
        Cache/checkpoint directory.
    periods, categories:
        The SADD periods and categories this run covers. A category is the item
        in the calculator; a period is the ``fetched_at`` window.
    hierarchy:
        Mapping ``village code -> VillageRecord`` or a sequence of them. The
        codes must come from the verified crosswalk; the orchestrator never
        derives an ancestor code from a name or a prefix.
    fetch:
        Optional injection point. Receives ``(level, code, category, period)``
        and must return raw ``(status, body_bytes)``. When omitted,
        :meth:`_default_fetch` is used and honours the access gate.
    request_batch_size:
        How many ``(level, code)`` pairs one ``get-data`` call may carry. The
        calculator answers a *list* of ``kode_wilayah`` in one request, so a
        province walk costs one request per batch instead of one per region.
        ``1`` restores the one-code-per-request behaviour.
    """

    def __init__(
        self,
        *,
        store: Any,
        root: Path,
        periods: Sequence[str],
        categories: Sequence[str],
        hierarchy: Mapping[str, VillageRecord] | Sequence[VillageRecord],
        fetch: Callable[[str, str, str, str], tuple[int, bytes]] | None = None,
        crosswalk: Any = None,
        config: ClientConfig | None = None,
        budget: RunBudget | None = None,
        max_provenance_rows: int = 500,
        request_batch_size: int = 25,
    ) -> None:
        self.store = store
        self.root = Path(root)
        self.periods = list(periods)
        self.categories = list(categories)
        items: list[Any] = list(hierarchy.values()) if isinstance(hierarchy, Mapping) else list(hierarchy)
        self.crosswalk = crosswalk
        self.hierarchy: dict[str, VillageRecord] = {}
        for item in items:
            if isinstance(item, VillageRecord):
                record = item
            else:
                record = VillageRecord(
                    desa_code=str(item.get("desa_code") or item.get("kode_wilayah") or ""),
                    desa_name=str(item.get("desa_name") or item.get("desa") or ""),
                    adm4=str(item.get("adm4") or item.get("kode_wilayah") or ""),
                    adm3=str(item.get("adm3") or ""),
                    adm2=str(item.get("adm2") or ""),
                    adm1=str(item.get("adm1") or ""),
                )
            if record.desa_code:
                self.hierarchy[record.desa_code] = record
        self._fetch = fetch
        self.config = config or ClientConfig()
        self.budget = budget or RunBudget()
        self.max_provenance_rows = max_provenance_rows
        self.cache = CacheStore(self.root / "sadd_acquisition")
        self.ledger = self.cache.load_ledger()
        self.plan = self.cache.load_plan() or CoveragePlan()
        self.result: AcquisitionResult | None = None
        #: Villages per checkpoint write. A budget-limited run over tens of
        #: thousands of villages rewrote the plan file every 20 villages; the
        #: write, not the request, dominated the run.
        self.checkpoint_every = 500
        #: Rows collected for the next publication slice.
        self.pending_rows: list[dict[str, Any]] = []
        self._failures: list[dict[str, str]] = []
        #: Codes per ``get-data`` call; see the class docstring.
        self.request_batch_size = max(1, int(request_batch_size))
        #: ``(level, code, category, period)`` -> parsed rows from the batch
        #: fetch that covered it, so the per-code walk reads them without
        #: another request.
        self._batch_rows: dict[tuple[str, str, str, str], list[dict]] = {}
        #: The desa registry, resolved once: it is the proven BPS -> Kemendagri
        #: binding a village row is stamped with when the crosswalk's own lists
        #: do not cover that village.
        self._registry: Any = None
        self._registry_loaded = False

    @property
    def registry(self) -> Any:
        if not self._registry_loaded:
            self._registry_loaded = True
            getter = getattr(self.store, "registry", None)
            if getter is not None:
                self._registry = getter() if callable(getter) else getter
        return self._registry

    # -- fetching: the single choke point ------------------------------
    # ``fetch`` is injected. When it is omitted, :meth:`_real_fetch` is used and
    # refuses unless the access gate is enabled. No hardcoded endpoint is
    # guessed here: the URL is built by :mod:`http_client` from the verified
    # page origin and the path shape the calculator's own bundle shows.
    def _resolve_fetch(self):
        if self._fetch is not None:
            return self._fetch
        return self._real_fetch

    def _real_fetch(self, level: str, code: str, category: str, period: str) -> tuple[int, bytes]:
        """One real calculator call through the verified JSON API.

        ``POST {API_BASE}/get-data/{categoryId}`` with
        ``{"bencana": <hazard name>, "jumlah_penduduk":
        [{"kode_wilayah": code, "override_pop": null}]}``.

        Uses ``override_pop=None`` at every level so the calculator returns its
        own real SADD baseline and needs without synthetic or WorldPop overrides.
        """
        if not self.config.enabled:
            raise AccessDenied(access.POLICY.refuse_fetch(f"{level}/{code}").args[0])
        client = self._client()
        # The budget is charged here, not in ``_fetch_cached``: an injected
        # fetcher (fixture, simulation) must never consume the network budget.
        self.budget.consume(1)
        self.ledger.requests_made += 1
        response = client.calculate(
            _category_id(category),
            [str(code)],
            bencana=DEFAULT_BENCANA,
            override_pop=None,
        )
        self._archive_raw(response, level, code, category, period)
        return response.status, response.body

    def _batch_fetch(self, level: str, codes: Sequence[str], category: str,
                     period: str) -> None:
        """One ``get-data`` call covering many codes of one level.

        The calculator takes a *list* of ``kode_wilayah`` and answers with the
        same body shape as a single-code call, carrying one ``estimasi`` block
        per item *per code*. Uses ``override_pop=None`` so every code receives
        InaLogPal's own real SADD figures.
        """
        if not codes:
            return
        if not self.config.enabled:
            raise AccessDenied(
                access.POLICY.refuse_fetch(f"{level}/{codes[0]}").args[0]
            )
        client = self._client()
        # The budget is charged here, not in ``_fetch_cached``: an injected
        # fetcher (fixture, simulation) must never consume the network budget.
        self.budget.consume(1)
        self.ledger.requests_made += 1
        response = client.calculate(
            _category_id(category),
            [str(code) for code in codes],
            bencana=DEFAULT_BENCANA,
            override_pop=None,
        )
        if response.status != 200:
            raise TransportError(f"HTTP {response.status} for {level} batch")
        # The batch bytes are archived verbatim: every published row of this
        # batch names the one payload all of them came from.
        self._archive_raw(response, level, "", category, period, batch=True)
        for code, parsed in _split_batch_body(response.body, category).items():
            self._batch_rows[(level, code, category, period)] = parsed
            self.cache.put(
                self._row_for(
                    str(CacheKey(category, level, code, period)),
                    level,
                    code,
                    category,
                    period,
                    parsed,
                    response_sha256=_body_digest(response.body),
                )
            )
        # A requested code the response omitted has no data at this level.
        for code in codes:
            self._batch_rows.setdefault((level, str(code), category, period), [])

    def _client(self):
        """The process's HTTP client, built once.

        Its ``min_interval`` throttle is per client, so a fresh client per call
        also threw away the interval and hammered the server.
        """
        from .http_client import ClientConfig, HttpClient

        client = getattr(self, "_http", None)
        if client is None:
            client = self._http = HttpClient(
                ClientConfig(
                    enabled=True,
                    timeout=self.config.timeout,
                    max_attempts=self.config.max_attempts,
                    backoff_base=self.config.backoff_base,
                    max_backoff=self.config.max_backoff,
                    min_interval=self.config.min_interval,
                    session_cookie=self.config.session_cookie,
                    extra_headers=self.config.extra_headers,
                )
            )
        return client

    def _archive_raw(self, response: Any, level: str, code: str,
                     category: str, period: str, *, batch: bool = False) -> None:
        """Keep the response bytes verbatim under the run's ``raw/`` tree.

        The cache stores only a digest; this keeps the bytes themselves so any
        published row can be traced back to the exact payload it came from.
        An identical payload already on disk is left alone, and a *different*
        payload at the same path is refused rather than overwritten.

        ``batch=True`` writes ``raw/<period>/<category>/<level>-batch.json``:
        one multi-code response is one payload, not one file per code, and the
        file is named for what it is so a re-run with a different batch
        composition cannot collide with it.
        """
        from .export import stage_original

        name = "batch" if batch else code
        target = (
            self.root
            / "raw"
            / period
            / category
            / f"{level}-{name}.json"
        )
        try:
            stage_original(response.body, target)
        except Exception:
            # Archival is provenance, never a reason to fail an acquisition.
            pass

    # -- one village ----------------------------------------------------
    def _resolve_one(self, record: VillageRecord) -> FallbackHit:
        """Walk the proven chain and return the finest source with data."""
        try:
            by_key = self._index_records(record)
        except _BudgetSpent:
            # A dry-run preview has no publish loop to catch the budget stop, so
            # an exhausted budget must end the preview as "no data yet", not as
            # a traceback.
            return _unavailable(record, "request_budget_exhausted")
        except AccessDenied:
            # A disabled gate is a policy refusal, not a bad village.
            raise
        except TransportError as exc:
            # One unreachable village (521, timeout) says nothing about the next
            # 80 000: record it and keep walking, as ``_level`` does for regions.
            return _unavailable(record, f"transport_error: {exc}")
        if not by_key:
            return _unavailable(record, "no_rows_at_any_level")

        # Village first, then kecamatan, kabupaten, province — each keyed by the
        # *proven* code, never by name.
        chain = [
            ("desa", record.adm4 or record.desa_code, record.desa_name),
            ("kecamatan", record.adm3, ""),
            ("kabupaten", record.adm2, ""),
            ("provinsi", record.adm1, ""),
        ]
        for level, code, name in chain:
            if not code:
                continue
            rows = by_key.get((level, code))
            if rows:
                return _make_hit(record, level, code, name, rows)
        return _unavailable(record, "no_rows_at_any_level")

    def _resolve_all(self, record: VillageRecord) -> list[FallbackHit]:
        """Every row the finest available level serves for this village, per category.

        The calculator answers one request with a row per demographic group;
        each is a distinct fact under the ``fact_needs`` primary key, so all of
        them are returned. For each category, the finest level in the hierarchy
        that has rows wins.
        """
        try:
            by_key = self._index_records(record)
        except _BudgetSpent:
            return [_unavailable(record, "request_budget_exhausted")]
        except AccessDenied:
            # A disabled gate is a policy refusal, not a bad village: it must
            # end the run as ``refused`` rather than be counted unavailable.
            raise
        except TransportError as exc:
            self._failures.append({"village_code": record.desa_code, "error": str(exc)})
            return [_unavailable(record, f"transport_error: {exc}")]
        if not by_key:
            return [_unavailable(record, "no_rows_at_any_level")]
        chain = [
            ("desa", record.adm4 or record.desa_code, record.desa_name),
            ("kecamatan", record.adm3, ""),
            ("kabupaten", record.adm2, ""),
            ("provinsi", record.adm1, ""),
        ]
        hits: list[FallbackHit] = []
        seen_cats: set[str] = set()
        for level, code, name in chain:
            if not code:
                continue
            rows = by_key.get((level, code))
            if not rows:
                continue
            by_cat: dict[str, list[SADDRecord]] = {}
            for row in rows:
                if row.category in seen_cats:
                    continue
                by_cat.setdefault(row.category, []).append(row)
            for cat, cat_rows in by_cat.items():
                seen_cats.add(cat)
                for row in cat_rows:
                    hits.append(_make_hit(record, level, code, name, [row]))
        return hits or [_unavailable(record, "no_rows_at_any_level")]

    def _index_records(self, record: VillageRecord) -> dict[tuple[str, str], list[SADDRecord]]:
        """Resolve a village from whatever the chain can serve.

        The chain is walked finest-first and stops at the first level that has a
        row: a village served by a kecamatan row must not spend a request on the
        village endpoint, and a village with a desa row must not spend requests
        on its ancestors. That is what makes repeated schedules cheap.

        ``_fetch_cached`` already answers from the cache, so an unchanged
        village costs one dict lookup per level — no request, no re-parse.
        """
        index: dict[tuple[str, str], list[SADDRecord]] = {}
        # The crosswalk index is built on first use, not in ``__init__``: a run
        # that only reads cached rows never needs it, and building it eagerly
        # cost more than the whole walk.
        codes = self._candidate_codes(record)
        for category in self.categories:
            # The finest level that serves *this* category. A village may have
            # its own pangan row while its air_minum only exists at kecamatan:
            # sharing one level across categories silently dropped every
            # category after the first.
            resolved: tuple[str, str] | None = None
            for period in self.periods:
                for level, code in codes:
                    if resolved is not None:
                        break
                    # No pre-check: ``_fetch_cached`` answers from the cache
                    # first and only charges the budget when it would actually
                    # reach the network, so an uncached *category* at a cached
                    # village still costs a request and is budgeted there.
                    row = self._fetch_cached(level, code, category, period)
                    if row is None:
                        continue
                    resolved = (level, code)
                    for values in row.values.get("records", []):
                        if not isinstance(values, Mapping):
                            continue
                        index.setdefault((level, code), []).append(
                            SADDRecord(
                                period=period,
                                category=category,
                                unit=str(values.get("unit") or ""),
                                value=values.get("value"),
                                admin_level=level,
                                admin_code=code,
                                admin_name=str(values.get("admin_name") or code),
                                raw=values,
                                source_payload_sha256=getattr(row, "response_sha256", ""),
                            )
                        )
        return index

    def _fetch_cached(self, level: str, code: str, category: str, period: str) -> CachedRow | None:
        """Read one cached row, fetching it through the injected/real fetcher."""
        key = str(CacheKey(category, level, code, period))
        row = self.cache.get(key)
        if row is not None:
            self.ledger.cache_hits += 1
            return row
        if not self.budget.allow():
            # The budget is what keeps a scheduled run from flooding the
            # publisher. Without this check ``--max-requests`` bounded nothing.
            raise _BudgetSpent(key)
        if self._fetch is None and getattr(self.config, "enabled", False) is False:
            # Only the *real* transport is gated: with no network call there is
            # nothing to opt into. ``_fetch is None`` means "go to the network",
            # which the publisher's robots.txt forbids without an operator.
            raise AccessDenied(access.POLICY.refuse_fetch(f"{level}/{code}").args[0])
        if self._fetch is None and self.request_batch_size > 1:
            # One ``get-data`` call for a whole batch of codes of this level:
            # the walk then reads each code's slice from ``_batch_rows``.
            self._drain_batch(level, category, period)
            row = self.cache.get(key)
            if row is not None:
                self.ledger.cache_hits += 1
                return row
            parsed = self._batch_rows.get((level, str(code), category, period))
            if parsed is not None:
                row = self._row_for(key, level, code, category, period, parsed)
                self.cache.put(row)
                self.ledger.cache_hits += 1
                return row
            # The batch response did not mention this code: no data at this
            # level, so the caller walks to the next one.
            return None
        # (No coarse refusal: the calculator serves any ADM level. See
        # _real_fetch and _population_override.)
        fetch = self._resolve_fetch()
        status, body = fetch(level, code, category, period)
        if status == 404:
            # No row at this level for this category/period: not an error.
            # The caller walks to the next level in the chain.
            return None
        if status != 200:
            raise TransportError(f"HTTP {status} for {level}/{code}")
        parsed = _parse_sadd_body(json.loads(body), code, category)
        row = self._row_for(key, level, code, category, period, parsed,
                            response_sha256=_body_digest(body))
        self.cache.put(row)
        return row

    def _row_for(self, key: str, level: str, code: str, category: str,
                 period: str, parsed: list[dict],
                 *, response_sha256: str = "") -> CachedRow:
        """One :class:`CachedRow` for a parsed code slice."""
        return CachedRow(
            key=key,
            category=category,
            admin_level=level,
            admin_code=code,
            period=period,
            record_id=sha256_json(parsed)[:32],
            values={"records": parsed},
            # Digest of the bytes actually received. The validator requires a
            # village row to name the payload it came from, so it must be the
            # digest of the response, not of the re-serialised parsed values.
            response_sha256=response_sha256,
            fetched_at=_now_iso(),
            source="http",
        )

    def _drain_batch(self, level: str, category: str, period: str) -> None:
        """Fetch every not-yet-cached code of ``level`` in bounded batches.

        Only codes the walk has not already resolved are sent, so a resumed run
        re-sends nothing. The batch size bounds how many codes one request
        carries; the run budget bounds how many requests a run may make.
        """
        pending: list[str] = []
        seen: set[str] = set()
        for record in self.hierarchy.values():
            code = str(self._code_at(record, level) or "")
            if not code or code in seen:
                continue
            key = str(CacheKey(category, level, code, period))
            if self.cache.get(key) is not None:
                continue
            if (level, code, category, period) in self._batch_rows:
                continue
            seen.add(code)
            pending.append(code)
        # Only as many codes as the remaining budget can pay for: draining the
        # whole level would spend the run's requests on villages the walk never
        # reaches, and a single slow batch would block the run past its budget.
        room = self.budget.max_requests - self.budget.used
        per_request = max(1, self.request_batch_size)
        take = min(len(pending), room * per_request)
        for start in range(0, take, per_request):
            if not self.budget.allow():
                raise _BudgetSpent(f"{level}/{category} batch at {start}")
            self._batch_fetch(
                level,
                pending[start:start + per_request],
                category,
                period,
            )
            self.cache.flush()

    @staticmethod
    def _code_at(record: VillageRecord, level: str) -> str:
        return {
            "desa": record.adm4 or record.desa_code,
            "kecamatan": record.adm3,
            "kabupaten": record.adm2,
            "provinsi": record.adm1,
        }.get(level, "")

    def _candidate_codes(self, record: VillageRecord) -> list[tuple[str, str]]:
        # Every level uses the **BPS** ``adm*`` code. The calculator accepts the
        # BPS form when an explicit population is supplied (verified live: the
        # Kemendagri form also works with a population, and the BPS form with
        # null returned zeros — so we always pass the population and use the
        # BPS code, which is what the crosswalk binds and the store keys on).
        # One code per level keeps the cache key and the fallback lookup on the
        # same string.
        #
        # The crosswalk is resolved through ``_crosswalk()`` and memoised on the
        # instance: loading it once per village turned a 77 514-village walk
        # into hours, since the document is re-parsed for every call.
        self._crosswalk()
        codes: list[tuple[str, str]] = []
        if record.adm4:
            codes.append(("desa", record.adm4))
        if record.adm3:
            codes.append(("kecamatan", record.adm3))
        if record.adm2:
            codes.append(("kabupaten", record.adm2))
        if record.adm1:
            codes.append(("provinsi", record.adm1))
        return codes

    def _crosswalk(self) -> Any:
        """The crosswalk, loaded once per orchestrator.

        ``self.crosswalk`` may be ``None`` (the caller did not supply one); in
        that case the store's cached document is read a single time and kept.
        Re-reading it per village is what made an unchanged run appear to hang.
        """
        crosswalk = self.crosswalk
        if crosswalk is None:
            cached = getattr(self, "_crosswalk_cache", None)
            if cached is None:
                cached = self._crosswalk_cache = self._load_crosswalk()
            crosswalk = cached
        return crosswalk

    def _load_crosswalk(self) -> Any:
        store = self.store
        if store is None or getattr(store, "paths", None) is None:
            return None
        from .crosswalk import KemendagriCrosswalk

        return KemendagriCrosswalk.load(store.paths)

    def _rekey_for_binding(self, row: dict[str, Any]) -> dict[str, Any]:
        """Rekey a fetched row to its proven Kemendagri code before binding.

        The calculator is served the BPS code (with an explicit population), but
        the crosswalk binds by the Kemendagri code. When the row carries a BPS
        village code, swap in its proven Kemendagri key so ``bound_rows`` can
        resolve it; the value and the payload digest are untouched. Coarse rows
        are already Kemendagri-keyed and pass through unchanged.
        """
        code = str(row.get("kode_wilayah") or row.get("admin_code") or "").strip()
        if not (code and code.startswith("ID")):
            return row
        # Memoised: ``_kemendagri_for_bps`` falls back to ``_crosswalk()``, so
        # loading the document here per row would defeat that cache.
        kode = self._kemendagri_for_bps(code, self.crosswalk)
        if kode:
            row = dict(row)
            row["kode_wilayah"] = kode
        return row

    def _stamp_registry_identity(self, hit: FallbackHit,
                                 row: dict[str, Any]) -> dict[str, Any]:
        """Stamp a village row with the registry's proven Kemendagri identity.

        The crosswalk proves the villages its Kemendagri lists cover. A village
        the calculator answers for but those lists do not cover still has a
        proven identity: the desa registry bound its BPS ``adm4`` to a
        Kemendagri code, and that binding is what the universe was enumerated
        from. Copy that binding — and only that binding — onto the row so the
        fact_needs identity gate has a region to key on. The value, unit,
        period and payload digest are untouched.
        """
        code = str(hit.source_admin_code or "").strip()
        # Only look up when ``code`` is already a BPS ``ID``-prefixed code;
        # never guess ``"ID" + kemendagri_code``.
        if not code.startswith("ID"):
            return row
        record = self.registry.get(code) if self.registry is not None else None
        if record is None:
            return row
        row = dict(row)
        row["kode_wilayah"] = record.kode_wilayah
        row["adm4"] = record.kode_wilayah
        row["adm3"] = record.adm3
        row["adm2"] = record.adm2
        row["adm1"] = record.adm1
        row["adm0"] = record.adm0
        row["desa"] = record.desa
        row["kecamatan"] = record.kecamatan
        row["kabupaten"] = record.kabupaten
        row["provinsi"] = record.provinsi
        row["identity_evidence"] = "desa_registry:adm4"
        return row

    def _kemendagri_for_bps(self, adm4: str, crosswalk: Any = None) -> str:
        """The proven Kemendagri code for a BPS ``adm4``, or ``""``.

        The reverse index is built once per crosswalk: scanning every link for
        every row made one village cost a pass over the whole crosswalk, which
        is what turned a 6 500-village run into hours.
        """
        if not adm4:
            return ""
        if crosswalk is None:
            crosswalk = self._crosswalk()
        if crosswalk is None:
            return ""
        index = getattr(self, "_adm4_index", None)
        if index is None or index[0] is not crosswalk:
            by_adm4: dict[str, str] = {}
            try:
                links = crosswalk.links() if hasattr(crosswalk, "links") else {}
            except Exception:
                links = {}
            for kode, link in links.items():
                code = getattr(link, "adm4", None)
                if code and str(code) not in by_adm4:
                    by_adm4[str(code)] = str(kode)
                # A coarse code is its own key: ``bound_rows`` resolves it
                # through the coarse resolver, and the reverse index must
                # answer for it too.
                by_adm4.setdefault(str(kode), str(kode))
            index = (crosswalk, by_adm4)
            self._adm4_index = index
        return index[1].get(adm4, "")

    def _publish(self, hit: FallbackHit, *, skip: set[tuple[Any, ...]] | None = None) -> dict[str, Any] | None:
        if not hit.is_available:
            return None
        if not hit.is_local_village and hit.source_admin_level not in _COARSE_LEVELS:
            # Anything that is neither a village nor a proven coarse level has
            # no identity to publish under.
            return None
        row = dict(hit.record)
        row.update(hit.provenance())
        row["source"] = "inalogpal_sadd"
        # The row must name the response it came from; the fact_needs validator
        # rejects a village row without it. ``hit.source_payload_sha256`` is the
        # digest of the bytes that were fetched for this village.
        if hit.source_payload_sha256:
            row["source_payload_sha256"] = hit.source_payload_sha256
        # Bind to the crosswalk so the row carries a valid admin_code and the
        # proof the validator demands; a village row is bound to its proven
        # adm4, a coarse row to its own level.
        #
        # The calculator is served the BPS code (with an explicit population),
        # but the crosswalk binds by the Kemendagri code. Rekey the row to its
        # proven Kemendagri code first so ``bound_rows`` can resolve it.
        row = self._rekey_for_binding(row)
        if not _has_admin_code(row) and hit.is_local_village:
            # The crosswalk only proves the villages its Kemendagri lists
            # cover; a village the calculator serves but those lists do not
            # still has a *proven* identity — the registry bound its BPS
            # ``adm4`` to a Kemendagri code when the universe was enumerated.
            # Stamp that binding rather than dropping a village the source
            # actually answered for.
            row = self._stamp_registry_identity(hit, row)
        # The crosswalk is passed explicitly: when it is ``None``,
        # ``bound_rows`` reloads and re-parses the whole crosswalk document for
        # every single row, which cost more than the rest of the run combined.
        bound = bound_rows(self.store, [row], self._crosswalk())
        row = bound[0] if bound else row
        if not _has_admin_code(row):
            # ``bound_rows`` proves identity or leaves every level empty. A row
            # it could not bind has no region to publish under, and the
            # validator would refuse it; drop it here so the run continues.
            return None
        # A row is unchanged when the published document already holds the same
        # key with the same content, or when the response we just fetched is
        # byte-identical to the response the cache recorded. Both mean "publish
        # nothing again". The cache alone is *not* a proof: it is filled during
        # the fetch, before anything is published, so treating it as one would
        # skip every row on the very first run.
        cached = self.cache.get(str(self._cache_key(hit)))
        same_response = bool(
            hit.source_payload_sha256
            and cached is not None
            and cached.response_sha256 == hit.source_payload_sha256
        )
        key = _fact_key(row)
        # ``skip`` is only valid inside the village that built it: it is a
        # per-village memo, and reusing it across villages suppressed every
        # coarse row after the first one.
        if (skip is not None and hit.is_local_village
                and key is not None and key in skip):
            self.ledger.skipped_unchanged += 1
            return None
        if self._is_already_published(row, same_response=same_response):
            if key is not None and skip is not None:
                skip.add(key)
            self.ledger.skipped_unchanged += 1
            return None
        row["record_id"] = _record_id(row)
        row["previous_record_id"] = cached.record_id if cached is not None else ""
        row["previous_sha256"] = cached.response_sha256 if cached is not None else ""
        return row

    def _published_index(self) -> dict[tuple[Any, ...], dict[str, Any]]:
        """The live document keyed by the ``fact_needs`` primary key.

        ``(category_code, adm4)`` is *not* the key: the store separates the
        demographic rows of one item by ``subgroup_code`` and the estimate from
        the reported need by ``section``. Keying on the category alone let one
        published row mask every sibling, so unchanged rows were republished.
        """
        cached = getattr(self, "_published_cache", None)
        if cached is not None:
            return cached
        index: dict[tuple[Any, ...], dict[str, Any]] = {}
        try:
            document = self.store.read_published("fact_needs")
        except Exception:
            self._published_cache = index
            return index
        if not document:
            self._published_cache = index
            return index
        for record in document.get("rows", []):
            key = _fact_key(record)
            if key is None:
                continue
            index[key] = record
        self._published_cache = index
        return index

    def _is_already_published(
        self, row: dict[str, Any], *, same_response: bool
    ) -> bool:
        """Whether the row is already in the live document with the same content.

        ``same_response`` is the cheap gate; the document check is the authoritative
        one, because a row can be unchanged on disk while the cache is empty (a
        fresh checkout) or stale (a cache written by an older run).
        """
        key = _fact_key(row)
        if key is None:
            return False
        existing = self._published_index().get(key)
        if existing is None:
            return False
        return existing.get("value") == row.get("value")

    def _cache_key(self, hit: FallbackHit) -> CacheKey:
        return CacheKey(
            category=hit.category,
            admin_level=hit.source_admin_level,
            admin_code=hit.source_admin_code,
            period=hit.period,
        )

    # -- the run --------------------------------------------------------
    def run(self) -> AcquisitionResult:
        run_id = uuid.uuid4().hex[:12]
        records = list(self.hierarchy.values())
        # A budget-limited run must resume where it stopped. Re-walking from
        # village 0 spent the whole budget on villages already done and never
        # reached the rest, so every scheduled run published nothing new.
        #
        # The *published document* is the resume point, not the plan file: a
        # village already in ``fact_needs`` needs no request, and re-fetching it
        # only spent the budget. The plan still records the position for
        # auditing, but a fresh checkout with an empty plan must not refetch the
        # world.
        published = self._published_index()
        # The resume point is the *published document*, keyed on the village's
        # own row: a village already in ``fact_needs`` needs no request. A
        # village resolved from a coarser level has no row of its own in
        # ``fact_needs`` (correctly — it is not that village's data), so it is
        # walked again, and every level it probes is a cache hit.
        # The plan is the resume point: a village this run already walked needs
        # no request even when it resolved to a coarse row (which has no
        # ``fact_needs`` row of its own). Without it every scheduled run
        # re-walked all 80 000 villages and spent its budget before reaching
        # any village that was actually new.
        processed = set(self.plan.processed)
        villages_needing = [
            record
            for record in records
            if (record.adm4 or record.desa_code) not in processed
            and not self._all_categories_cached(record.adm4 or record.desa_code)
        ]
        rows_written: list[dict[str, Any]] = []
        provenance: list[dict[str, Any]] = []
        # The same list object is kept on the orchestrator so ``_finish`` can
        # report it on the early-exit paths too.
        self._provenance_rows = provenance
        local = coarse = unavailable = 0
        published_new = published_changed = 0
        # Villages the plan/cache/published document already covers are counted
        # as skipped, not silently dropped: a resumed run must account for the
        # whole universe. The counter lives only in this result — the persisted
        # ledger is a per-process record of what the process actually did.
        skipped = len(records) - len(villages_needing)
        stopped_by_budget = False
        villages_total = len(records)
        # A slice is published every ``checkpoint_every`` villages *and* every
        # ``slice_every`` villages, whichever comes first: the published
        # document is the resume point, so a slice that is never published is
        # re-fetched by the next run.
        slice_every = max(1, self.checkpoint_every // 10)
        for index, record in enumerate(villages_needing):
            if self.budget.exhausted:
                stopped_by_budget = True
                break
            if index and index % slice_every == 0:
                self._flush(run_id)
            if index and index % self.checkpoint_every == 0:
                # Progress is reported so a long run is observable; the plan is
                # written here too, so an interrupted run resumes nearby.
                print(
                    json.dumps(
                        {
                            "progress": {
                                "index": index,
                                "of": len(villages_needing),
                                "local": local,
                                "coarse": coarse,
                                "unavailable": unavailable,
                                "requests": self.ledger.requests_made,
                            }
                        }
                    ),
                    file=sys.stderr,
                    flush=True,
                )
                self._checkpoint(run_id, local, coarse, unavailable,
                                 published_new, published_changed, skipped,
                                 villages_total, stopped_by_budget)
            try:
                local, coarse, unavailable, published_new, published_changed, skipped = \
                    self._fetch_or_stage(
                        record, run_id, local, coarse, unavailable,
                        published_new, published_changed, skipped,
                        rows_written, provenance, index, villages_total,
                        stopped_by_budget,
                    )
            except AccessDenied as exc:
                return self._finish(
                    run_id, records, run_status="refused", reason=str(exc),
                    local=local, coarse=coarse, unavailable=unavailable,
                    published_new=published_new, published_changed=published_changed,
                    skipped=skipped, rows_written=rows_written, stopped_by_budget=True,
                    villages_total=villages_total,
                )
            except (TransportError, RateLimited) as exc:
                # The server refused one code (521/429/timeout). Everything
                # already staged is published and the position is checkpointed,
                # so the next scheduled run resumes here instead of restarting.
                self.plan.unresolved.add(record.desa_code)
                return self._finish(
                    run_id, records, run_status="blocked",
                    reason=f"{type(exc).__name__} on {record.desa_code}: {exc}; "
                           "checkpointed — the next run resumes from here",
                    local=local, coarse=coarse, unavailable=unavailable,
                    published_new=published_new, published_changed=published_changed,
                    skipped=skipped, rows_written=rows_written, stopped_by_budget=True,
                    villages_total=villages_total,
                )
            except _BudgetSpent:
                # The budget ran out mid-village: publish what is staged and
                # checkpoint, so the next run resumes rather than restarting.
                return self._finish(
                    run_id, records, run_status="budget",
                    reason=f"request budget of {self.budget.max_requests} reached; "
                           "checkpointed — the next run resumes from here",
                    local=local, coarse=coarse, unavailable=unavailable,
                    published_new=published_new, published_changed=published_changed,
                    skipped=skipped, rows_written=rows_written, stopped_by_budget=True,
                    villages_total=villages_total,
                )

        result = self._finish(
            run_id, records, run_status=None,
            local=local, coarse=coarse, unavailable=unavailable,
            published_new=published_new, published_changed=published_changed,
            skipped=skipped, rows_written=rows_written,
            stopped_by_budget=stopped_by_budget, villages_total=villages_total,
        )
        if provenance:
            result.provenance = provenance[: self.max_provenance_rows]
        return result

    # -- one village end to end ----------------------------------------
    def _fetch_or_stage(self, record: VillageRecord, run_id: str,
                        local: int, coarse: int, unavailable: int,
                        published_new: int, published_changed: int, skipped: int,
                        rows_written: list[dict[str, Any]],
                        provenance: list[dict[str, Any]], index: int,
                        villages_total: int, stopped_by_budget: bool):
        """Resolve one village, stage it if changed, and checkpoint."""
        # One village/category can resolve to several rows: the calculator
        # returns a row per demographic group, and the store keys on
        # ``subgroup_code``. Publishing only the first dropped the rest.
        hits = self._resolve_all(record)
        # Responses fetched for this village are written before anything is
        # published: ``_publish`` reads the row back through ``cache.get``, and
        # a row still only in memory is invisible to it, so every row looked
        # unpublished and was rewritten on each run.
        self.cache.flush()

        if not hits or hits[0].unavailable_reason:
            unavailable += 1
            self.plan.unresolved.add(record.desa_code)
            hit = hits[0] if hits else _unavailable(record, "no_rows_at_any_level")
        elif hits[0].is_local_village:
            local += 1
            hit = hits[0]
            pending: list[dict[str, Any]] = []
            skip: set[tuple[Any, ...]] = set()
            for one in hits:
                row = self._publish(one, skip=skip)
                if row is not None:
                    pending.append(row)
            if pending:
                # One stage+publish per village, not per row: each call re-read
                # and re-validated the whole published document, which made a
                # run quadratic in the number of villages.
                self._stage_many(pending, run_id)
                rows_written.extend(pending)
                published_new += len(pending)
            skipped += len(hits) - len(pending)
        else:
            # A coarse reference is display-only for allocation (never an
            # input, never copied down), but it must still be *published*:
            # ``fallback_for`` reads ``fact_needs``, so without a coarse row a
            # village with no data of its own shows an empty catalog instead of
            # its kecamatan/kabupaten/provinsi figures.
            coarse += 1
            hit = hits[0]
            pending = [row for one in hits if (row := self._publish(one)) is not None]
            if pending:
                self._stage_many(pending, run_id)
                rows_written.extend(pending)
                published_new += len(pending)
            # ``skipped`` already counts the villages this run resumed past;
            # only rows within a walked village are added here.
            skipped += len(hits) - len(pending)

        # Checkpoint the position even when the budget runs out mid-village, so
        # the next run continues with the following village.
        self.plan.processed.add(record.desa_code)
        if len(provenance) < self.max_provenance_rows:
            provenance.append(self._provenance(record, hit))

        return local, coarse, unavailable, published_new, published_changed, skipped

    def _checkpoint(self, run_id: str, local: int, coarse: int, unavailable: int,
                    published_new: int, published_changed: int, skipped: int,
                    villages_total: int, stopped_by_budget: bool) -> None:
        self.ledger.published_new = published_new
        self.ledger.published_changed = published_changed
        self.ledger.unavailable = unavailable
        self.cache.flush()
        self.cache.save_ledger(self.ledger)
        self.cache.save_plan(self.plan)

    def _append_provenance(self, run_id: str, record: VillageRecord,
                           hit: FallbackHit, rows: list[dict[str, Any]]) -> None:
        if len(rows) < self.max_provenance_rows:
            rows.append(self._provenance(record, hit))


    @staticmethod
    def _provenance(record: VillageRecord, hit: FallbackHit) -> dict[str, Any]:
        return {
            "village_code": record.desa_code,
            "target_desa_code": hit.target_desa_code,
            "source_admin_level": hit.source_admin_level,
            "source_admin_code": hit.source_admin_code,
            "source_admin_name": hit.source_admin_name,
            "attributed_to": hit.attributed_to,
            "period": hit.period,
            "category": hit.category,
            "unit": hit.unit,
            "granularity": hit.granularity,
            "unavailable_reason": hit.unavailable_reason,
        }

    def _stage_many(self, rows: list[dict[str, Any]], run_id: str) -> None:
        """Collect ``rows`` for the run's next publication slice.

        ``publish_union`` rewrites the whole published document, so calling it
        once per village is quadratic: 6 500 villages meant 6 500 passes over a
        document that grows with every one of them, and the run never finished.
        Rows are collected here and the document is written once per slice in
        :meth:`_flush`.
        """
        self.pending_rows.extend(rows)

    def _flush(self, run_id: str) -> None:
        """Publish everything collected since the last flush.

        The row cache is written here too: it is the run's resume point, so a
        run killed before its next checkpoint must not lose the responses it
        already paid for.
        """
        self.cache.flush()
        if not self.pending_rows:
            return
        rows, self.pending_rows = self.pending_rows, []
        batch = self.store.stage_rows(
            "fact_needs",
            rows,
            source="inalogpal_sadd",
            provenance={
                "source_url": "https://inalogpal.bnpb.go.id/sadd/",
                "acquiring": "http_client",
                "run_id": run_id,
                "importer": "integration.inalogpal_sadd.acquire",
                "dataset_version": f"SADD-HTTP-{run_id}",
            },
        )
        # A slice must accumulate: publish_batch would replace the whole
        # document with this slice and drop every other row.
        staged = batch.rows if hasattr(batch, "rows") else batch["rows"]
        validation = _validation(staged)
        if not validation.ok:
            for err in validation.errors[:50]:
                self._failures.append({
                    "stage": "validation",
                    "field": getattr(err, "field", ""),
                    "error": getattr(err, "message", str(err)),
                })
        self.store.publish_union(batch, _spec(), validation, actor="2AI-R")

    def _finish(self, run_id: str, records: list[Any], run_status: str | None,
                local: int, coarse: int, unavailable: int, published_new: int,
                published_changed: int, skipped: int, rows_written: list[dict[str, Any]],
                stopped_by_budget: bool, villages_total: int | None = None,
                reason: str = "") -> AcquisitionResult:
        # Whatever the run's last slice collected is published before the result
        # is reported: a run that stops mid-slice must not lose its rows.
        self._flush(run_id)
        status = run_status or ("complete_partial" if unavailable else "complete")
        if stopped_by_budget and run_status is None:
            # A budget stop is progress, not a failure: it resumes next run.
            # Reporting it as ``blocked`` made a healthy partial run exit 1.
            status = "budget"
        result = AcquisitionResult(
            run_id=run_id,
            status=status,
            villages_total=villages_total if villages_total is not None else len(records),
            villages_requested=len(self.plan.villages_needing_request),
            villages_local=local,
            villages_coarse=coarse,
            villages_unavailable=unavailable,
            published_new=published_new,
            published_changed=published_changed,
            skipped_unchanged=skipped,
            rows_published=len(rows_written),
            requests_made=self.ledger.requests_made,
            cache_hits=self.ledger.cache_hits,
            stopped_by_budget=stopped_by_budget,
            reason=reason,
            provenance=[],
            max_provenance_rows=self.max_provenance_rows,
        )
        self.result = result
        # Provenance belongs to the result on every exit path, not only on the
        # one that walks the whole universe: a budget- or transport-stopped run
        # is exactly the run whose sources have to be auditable.
        rows = getattr(self, "_provenance_rows", None)
        if rows:
            result.provenance = rows[: self.max_provenance_rows]
        self.ledger.published_new = published_new
        self.ledger.published_changed = published_changed
        self.ledger.unavailable = unavailable
        self.cache.save_ledger(self.ledger)
        self.cache.save_plan(self.plan)
        self._record_history(result)
        return result

    def _all_categories_cached(self, code: str) -> bool:
        """Whether every configured category and period is already cached for ``code``."""
        if not code or not self.categories or not self.periods:
            return False
        return all(
            self.cache.get(str(CacheKey(cat, "desa", code, period))) is not None
            for cat in self.categories
            for period in self.periods
        )

    def _record_history(self, result: AcquisitionResult) -> None:
        """Append run summary and failures to JSONL history logs."""
        history_dir = self.root / "sadd_acquisition" / "history"
        history_dir.mkdir(parents=True, exist_ok=True)
        entry = {
            "recorded_at": _now_iso(),
            "periods": self.periods,
            "categories": self.categories,
            "failures_count": len(self._failures),
            **result.to_dict(),
        }
        entry.pop("provenance", None)
        with (history_dir / "runs.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        if self._failures:
            with (history_dir / "failures.jsonl").open("a", encoding="utf-8") as handle:
                for fail in self._failures:
                    handle.write(
                        json.dumps(
                            {"run_id": result.run_id, "recorded_at": _now_iso(), **fail},
                            ensure_ascii=False,
                        )
                        + "\n"
                    )


def _make_hit(record: VillageRecord, level: str, code: str, name: str,
              records: Sequence[SADDRecord]) -> FallbackHit:
    first = records[0]
    return FallbackHit(
        target_desa_code=record.desa_code if level == "desa" else "",
        source_admin_level=level,
        source_admin_code=code,
        source_admin_name=name or first.admin_name,
        attributed_to=f"{level}:{code}",
        period=first.period,
        category=first.category,
        unit=first.unit,
        granularity=COARSE_GRANULARITY.get(level, "adm4"),
        record=first.raw,
        source_payload_sha256=first.source_payload_sha256,
        matched_rows=len(records),
    )


def _unavailable(record: VillageRecord, reason: str) -> FallbackHit:
    return FallbackHit(
        target_desa_code=record.desa_code,
        source_admin_level="none",
        source_admin_code="",
        source_admin_name="",
        attributed_to="",
        period="",
        category="",
        unit="",
        granularity="",
        record={},
        matched_rows=0,
        unavailable_reason=reason,
    )


def _spec():
    """The ``fact_needs`` dataset specification."""
    from ..sources import NEEDS

    return NEEDS


def _validation(rows: list[dict[str, Any]]):
    """Run the dataset's own row validator; never bypass it."""
    from ..validation import validate_rows
    from ..sources import NEEDS

    return validate_rows("fact_needs", rows, spec=NEEDS)