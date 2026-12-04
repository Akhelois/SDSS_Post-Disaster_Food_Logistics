"""HTTP transport for the official InaLogPal SADD calculator.

One module, one job: turn a *lawfully permitted* HTTP interaction with
``https://inalogpal.bnpb.go.id/sadd/`` into plain response bytes that the
parsers in :mod:`export` already understand. This module performs no parsing
of its own and writes no needs rows.

Access is decided by :mod:`access`, not by convenience. The publisher's
``robots.txt`` carries a ``Content-Signal`` header and explicit
``Disallow: /`` entries for automated crawlers (Anthropic/OpenAI/Meta and
others); :class:`AccessPolicy` refuses a fetch until an operator explicitly
opts in. Nothing in this module defaults to a network call.

What is verified on the wire (see ``docs/PHASE2AI_AUTOMATED_SADD_EXCEL_EXPORT_REPORT.md``):

* ``GET /sadd/``                    -> the SPA shell, 200
* ``GET /robots.txt``               -> crawler policy, 200
* the data endpoints (below)        -> NOT served on the capture host

The five selection endpoints the calculator's own JS calls live under the
SvelteKit app's configured ``baseURL`` (``j1`` in ``nodes/2.BzQyFREd.js``),
which is not resolvable from the captured material. Probing the capture host
(``/sadd/get-kategori``, ``/sadd/child-items``, ``/sadd/provinsi``,
``/sadd/kabupaten/77``, ``/sadd/kecamatan/1101``) returns the SPA shell or a
301 to ``/``, never JSON. No endpoint in this module claims otherwise; each is
declared with the method, the query shape and a guard that refuses when the
access policy is not enabled.

Only the SvelteKit app is used, never a browser: the page itself is a
JSON/HTTP client (``_get_kategori`` -> ``GET /get-kategori`` and
``Dn.post('/get-data/{kode}', body)`` in the captured ``node_2`` bundle). The
browser adds nothing HTTP-level that a plain client does not already send.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from . import access

#: Exact origin the calculator page is served from.
ORIGIN = "https://inalogpal.bnpb.go.id"
#: Calculator SPA entry point.
SADD_PATH = "/sadd/"
#: Default robots.txt path.
ROBOTS_PATH = "/robots.txt"

#: HTTP statuses that mean "the gateway had a transient problem", not "this URL
#: is wrong": the retry loop in :meth:`HttpClient._fetch` tries these again.
#: 520-527 are Cloudflare's own codes (origin refused, handshake failed, ...).
RETRYABLE_STATUS: frozenset[int] = frozenset(
    {500, 502, 503, 504, 520, 521, 522, 523, 524, 525, 526, 527}
)

#: JSON API base of the calculator app. Resolved from the page bundle
API_BASE = "/api-sadd/api"

#: Query-string shape of the category selector, as the app calls it.
CATEGORY_QUERY = API_BASE + "/get-kategori"
#: Query-string shape of the demographic baseline, as the app calls it.
CHILD_ITEMS_QUERY = API_BASE + "/child-items"
#: Query-string shape of the province list, as the app calls it.
PROVINCE_QUERY = API_BASE + "/provinsi"
#: Query-string shape of the kabupaten/kota list, as the app calls it.
KABUPATEN_QUERY = API_BASE + "/kabupaten/{id}"
#: Query-string shape of the kecamatan list, as the app calls it.
KECAMATAN_QUERY = API_BASE + "/kecamatan/{id}"
#: Query-string shape of the village list. Verified live: the route is
#: ``kelurahan``, **not** ``desa`` (``/desa/{id}`` answers 404).
KELURAHAN_QUERY = API_BASE + "/kelurahan/{id}"
#: Query-string shape of the list of villages (legacy alias, kept for callers
#: that predate the live check; it 404s and must not be used).
DESA_QUERY = API_BASE + "/desa/{id}"
#: Query-string shape of the hazard list the calculator offers.
BENCANA_QUERY = API_BASE + "/get-bencana"
#: Calculator execution endpoint, verified live: ``POST
#: /api-sadd/api/get-data/{categoryId}`` with JSON body
#: ``{"bencana": <disaster name>, "jumlah_penduduk":
#: [{"kode_wilayah": <ADM code>, "override_pop": <n|null>}, ...]}``. It
#: accepts **many codes in one call** (a village, its kecamatan, or a mixed
#: list) and returns per-code rows in ``estimasi`` / ``bencana``.
GET_DATA_PATH = API_BASE + "/get-data/{category_id}"

#: The disaster field the app posts: the *name* (e.g. "Banjir"), never an id.
BENCANA_FIELD = "bencana"
#: The selection field: one entry per ADM code.
SELECTION_FIELD = "jumlah_penduduk"
#: Per-selection population override (null lets the server use the code's).
POPULATION_FIELD = "override_pop"
#: The ADM code field of a selection.
CODE_FIELD = "kode_wilayah"

#: User-Agent the app sends; echoed so the request shape is auditable.
APP_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) SDSS-Thesis/1.0"

#: The spreadsheet the page exports; produced client-side, not fetched.
EXPORT_EXCEL_HINT = "client_side_sheetjs"
#: The page's Export Excel button performs the download in the browser; there
#: is no HTTP download endpoint to call. See :data:`EXPORT_EXCEL_HINT`.


class AccessDenied(RuntimeError):
    """Raised when a fetch is attempted against a policy that forbids it."""


class TransportError(RuntimeError):
    """The request reached the network but did not yield a usable answer."""


@dataclass(frozen=True)
class RateLimited(TransportError):
    """The publisher asked us to back off (429 / Retry-After)."""

    message: str = "rate limited"
    retry_after: float = 0.0


@dataclass(frozen=True)
class Response:
    """A single successful HTTP exchange, kept raw for provenance."""

    url: str
    status: int
    body: bytes
    fetched_at: str
    attempt: int = 1
    note: str = ""

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")

    @property
    def json(self) -> Any:
        """Decode the body; raises :class:`TransportError` when it is not JSON."""
        try:
            return json.loads(self.text)
        except ValueError as exc:
            raise TransportError(
                f"{self.url} returned {self.status} but is not JSON ({exc})"
            ) from exc

    def as_record(self) -> dict[str, Any]:
        """Provenance for the raw archive — no body, just how it was obtained."""
        return {
            "url": self.url,
            "status": self.status,
            "fetched_at": self.fetched_at,
            "attempt": self.attempt,
            "note": self.note,
            "sha256": __import__("hashlib").sha256(self.body).hexdigest(),
        }


@dataclass
class ClientConfig:
    """Bounded, opt-in transport limits. Defaults are conservative."""

    enabled: bool = False
    """The gate. Off by default: no network call is made unless set."""

    timeout: float = 30.0
    max_attempts: int = 3
    backoff_base: float = 2.0
    max_backoff: float = 20.0
    min_interval: float = 1.0
    #: The app's own User-Agent, echoed so the request shape is auditable.
    user_agent: str = access.APP_USER_AGENT
    #: Operator-set credentials, never logged. Empty means no session auth.
    session_cookie: str = ""
    extra_headers: Mapping[str, str] = field(default_factory=dict)


def _default_headers(cfg: ClientConfig) -> dict[str, str]:
    headers = {
        "User-Agent": cfg.user_agent,
        "Accept": "application/json, text/plain, */*",
        "Referer": ORIGIN + SADD_PATH,
        "Accept-Language": "id,en;q=0.8",
    }
    if cfg.session_cookie:
        headers["Cookie"] = cfg.session_cookie
    headers.update(cfg.extra_headers)
    return headers


def _backoff(attempt: int, cfg: ClientConfig) -> float:
    return min(cfg.max_backoff, cfg.backoff_base * (2 ** max(0, attempt - 1)))


def _auth_refusal(what: str) -> AccessDenied:
    return AccessDenied(
        f"refusing {what}: this client does not authenticate, never bypasses a "
        "challenge, CAPTCHA, CSRF token or bot protection. Re-export manually."
    )


import urllib.request as _urllib_request

_DEFAULT_URLOPEN = _urllib_request.urlopen
_SESSION = None


def _get_session():
    global _SESSION
    if _SESSION is None:
        import requests

        _SESSION = requests.Session()
    return _SESSION


def _attempt(url: str, *, cfg: ClientConfig, method: str = "GET",
             payload: bytes | None = None) -> tuple[int, bytes, dict[str, str]]:
    """One bounded request with no retry and no auth handling."""
    import urllib.error
    import urllib.request

    headers = _default_headers(cfg)
    if payload is not None:
        headers["Content-Type"] = "application/json"

    # Use persistent HTTP keep-alive session for live calls, while preserving
    # ``urllib.request.urlopen`` whenever tests monkeypatch it.
    if urllib.request.urlopen is _DEFAULT_URLOPEN:
        try:
            resp = _get_session().request(
                method,
                url,
                data=payload,
                headers=headers,
                timeout=cfg.timeout,
            )
            if resp.status_code == 429:
                raise RateLimited(
                    f"429 from {url}",
                    retry_after=_retry_after(resp.headers),
                )
            if resp.status_code in RETRYABLE_STATUS or resp.status_code >= 400:
                raise TransportError(f"HTTP {resp.status_code} from {url}")
            return resp.status_code, resp.content, dict(resp.headers)
        except (RateLimited, TransportError):
            raise
        except Exception as exc:
            raise TransportError(f"transport error on {url}: {exc}") from exc

    req = urllib.request.Request(
        url,
        data=payload,
        method=method,
        headers=headers,
    )
    try:
        with urllib.request.urlopen(req, timeout=cfg.timeout) as response:
            return (
                response.status,
                response.read(),
                dict(response.headers),
            )
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            # ``HTTPError.headers`` is lazily backed and raises KeyError on some
            # Python versions, so read it defensively and never let a missing
            # Retry-After kill the retry.
            raise RateLimited(
                f"429 from {url}",
                retry_after=_retry_after(exc.headers),
            ) from None
        if exc.code in RETRYABLE_STATUS:
            # 500/502/503/504/520-527 are the gateway's transient failures: the
            # same URL succeeds on a later attempt, so they are transport
            # errors the caller's retry loop can try again. 521/525 in
            # particular are Cloudflare's "origin refused"/"handshake failed",
            # which clear without any operator action.
            raise TransportError(f"HTTP {exc.code} from {url}") from exc
        raise TransportError(f"HTTP {exc.code} from {url}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise TransportError(f"transport error on {url}: {exc}") from exc


def _retry_after(headers: Mapping[str, str] | None) -> float:
    """Seconds the server asks us to wait, or ``0`` when absent/unparsable."""
    if not headers:
        return 0.0
    try:
        raw = headers.get("Retry-After") or headers.get("retry-after")
    except (KeyError, AttributeError, TypeError):
        # ``HTTPError.headers`` is file-backed on some builds and can raise
        # when the response body was never read.
        return 0.0
    if not raw:
        return 0.0
    try:
        return max(0.0, float(raw))
    except (TypeError, ValueError):
        return 0.0


class HttpClient:
    """Caching, retrying HTTP client that requires an explicit opt-in."""

    def __init__(self, cfg: ClientConfig | None = None, sleep=None) -> None:
        self.cfg = cfg or ClientConfig()
        self._sleep = sleep if sleep is not None else time.sleep
        self._last_request_at: float = 0.0
        self._cache: dict[str, Response] = {}

    # -- gate ----------------------------------------------------------
    def _guard(self, url: str) -> None:
        # Never present a named AI-training crawler identity the publisher
        # disallows, regardless of the opt-in gate.
        access.check_user_agent(self.cfg.user_agent)
        if not self.cfg.enabled:
            raise AccessDenied(
                f"refusing {url}: automated SADD retrieval is disabled "
                f"({access.POLICY.reason}). Set ClientConfig.enabled only after "
                "written BNPB/Kemensos authorization."
            )

    def _throttle(self) -> None:
        if self.cfg.min_interval <= 0:
            return
        elapsed = time.monotonic() - self._last_request_at
        if elapsed < self.cfg.min_interval:
            self._sleep(self.cfg.min_interval - elapsed)
        self._last_request_at = time.monotonic()

    # -- retry ---------------------------------------------------------
    def _fetch(self, url: str, *, cfg: ClientConfig, method: str = "GET",
               payload: bytes | None = None) -> Response:
        attempt = 0
        while True:
            attempt += 1
            self._throttle()
            try:
                status, body, headers = _attempt(
                    url, cfg=cfg, method=method, payload=payload
                )
            except RateLimited as exc:
                if attempt >= cfg.max_attempts:
                    raise
                delay = exc.retry_after or _backoff(attempt, cfg)
                self._sleep(delay)
                continue
            except TransportError:
                # A 5xx from the origin/gateway, a timeout or a reset: the same
                # URL is served on a later attempt, so retry within the bound
                # instead of failing the whole run on one transient status.
                if attempt >= cfg.max_attempts:
                    raise
                self._sleep(_backoff(attempt, cfg))
                continue
            if 500 <= status < 600 and attempt < cfg.max_attempts:
                self._sleep(_backoff(attempt, cfg))
                continue
            if not (200 <= status < 300):
                raise TransportError(f"HTTP {status} from {url}")
            return Response(
                url=url,
                status=status,
                body=body,
                fetched_at=_iso_now(),
                attempt=attempt,
            )

    # -- public verbs --------------------------------------------------
    def fetch(self, path: str, *, method: str = "GET",
              params: Mapping[str, Any] | None = None,
              body: Mapping[str, Any] | None = None,
              cache_key: str | None = None) -> Response:
        """Fetch one endpoint, honouring the gate, throttle and cache."""
        url = _build_url(path, params)
        self._guard(url)
        if cache_key is not None:
            cached = self._cache.get(cache_key)
            if cached is not None:
                return cached
        payload = (
            json.dumps(body, ensure_ascii=False).encode("utf-8")
            if body is not None
            else None
        )
        response = self._fetch(url, cfg=self.cfg, method=method, payload=payload)
        if cache_key is not None:
            self._cache[cache_key] = response
        return response

    def clear_cache(self) -> None:
        self._cache.clear()

    # -- the four selection endpoints, declared as endpoints ------------
    def categories(self, *, cache_key: str | None = "kategori"):
        return self.fetch(CATEGORY_QUERY, cache_key=cache_key)

    def baseline_groups(self, *, cache_key: str | None = "child-items"):
        return self.fetch(CHILD_ITEMS_QUERY, cache_key=cache_key)

    def provinces(self, *, cache_key: str | None = "provinsi"):
        return self.fetch(PROVINCE_QUERY, cache_key=cache_key)

    def kabupaten(self, province_id: str | int, *, cache_key: str | None = None):
        if cache_key is None:
            cache_key = f"kabupaten:{province_id}"
        return self.fetch(KABUPATEN_QUERY.format(id=province_id),
                          cache_key=cache_key)

    def kecamatan(self, kabupaten_id: str | int, *,
                  cache_key: str | None = None):
        if cache_key is None:
            cache_key = f"kecamatan:{kabupaten_id}"
        return self.fetch(KECAMATAN_QUERY.format(id=kabupaten_id),
                          cache_key=cache_key)

    def kelurahan(self, kecamatan_id: str | int, *, cache_key: str | None = None):
        """Villages of one kecamatan. The live route is ``kelurahan``."""
        if cache_key is None:
            cache_key = f"kelurahan:{kecamatan_id}"
        return self.fetch(KELURAHAN_QUERY.format(id=kecamatan_id),
                          cache_key=cache_key)

    def desa(self, kecamatan_id: str | int, *, cache_key: str | None = None):
        """Legacy alias for :meth:`kelurahan`; the ``desa`` route 404s."""
        return self.kelurahan(kecamatan_id, cache_key=cache_key)

    def disasters(self, *, cache_key: str | None = "bencana"):
        """The hazard names the calculator accepts in ``bencana``."""
        return self.fetch(BENCANA_QUERY, cache_key=cache_key)

    def calculate(self, category_id: int | str, codes: Sequence[str],
                  *, bencana: str = "Banjir",
                  override_pop: int | None = None,
                  populations: Sequence[int | None] | None = None,
                  cache_key: str | None = None) -> Response:
        """Run the calculator for one category over many ADM codes, as the app does.

        This is the only step that produces numbers: ``POST
        /api-sadd/api/get-data/{categoryId}`` with
        ``{"bencana": <name>, "jumlah_penduduk": [{"kode_wilayah": code,
        "override_pop": <n>}, ...]}``. A single call carries **many codes** —
        villages and their coarser parents — and the response lists each code's
        rows under ``estimasi`` / ``bencana``. It is never called without the
        gate, and it is cached by the caller.
        """
        if not category_id and str(category_id) != "0":
            raise TransportError(f"refusing calculate with no category id {category_id!r}")
        if not codes:
            raise TransportError("refusing calculate with an empty selection")
        if populations is None:
            pops: list[int | None] = [override_pop] * len(codes)
        else:
            if len(populations) != len(codes):
                raise TransportError(
                    f"populations has {len(populations)} entries for {len(codes)} codes"
                )
            pops = list(populations)
        payload = {
            BENCANA_FIELD: bencana,
            SELECTION_FIELD: [
                {CODE_FIELD: str(code), POPULATION_FIELD: pop}
                for code, pop in zip(codes, pops)
            ],
        }
        if cache_key is None:
            cache_key = (
                f"get-data:{category_id}:"
                f"{bencana}:{pops}:"
                f"{_payload_fingerprint(payload)}"
            )
        return self.fetch(GET_DATA_PATH.format(category_id=category_id),
                          method="POST", body=payload, cache_key=cache_key)


def _build_url(path: str, params: Mapping[str, Any] | None) -> str:
    if not path.startswith("/"):
        path = "/" + path
    if not params:
        return ORIGIN + path
    query = "&".join(f"{k}={_query_value(v)}" for k, v in params.items())
    return f"{ORIGIN}{path}?{query}"


def _query_value(value: Any) -> str:
    from urllib.parse import quote

    return quote(str(value), safe="")


def _iso_now() -> str:
    import datetime

    return (
        datetime.datetime.now(datetime.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _payload_fingerprint(payload: Mapping[str, Any]) -> str:
    import hashlib

    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:16]


def build_url(path: str, params: Mapping[str, Any] | None = None) -> str:
    """Public helper for tests and callers that only need a URL."""
    return _build_url(path, params)


#: Every selection-list endpoint, verified live on 2026-12-03. They enumerate
#: regions only; :data:`GET_DATA_PATH` is the sole endpoint returning figures.
VERIFIED_REGION_ENDPOINTS: tuple[str, ...] = (
    PROVINCE_QUERY,
    KABUPATEN_QUERY.format(id="{id}"),
    KECAMATAN_QUERY.format(id="{id}"),
    KELURAHAN_QUERY.format(id="{id}"),
)

#: Routes probed and **not** served, kept so no caller retries them:
#: ``/desa/{id}`` 404s (villages are ``kelurahan``) and there is no HTTP export
#: endpoint (``/export-excel`` and ``/export`` both 404) — the page builds the
#: workbook client-side from the same ``get-data`` rows.
REFUTED_ENDPOINTS: tuple[str, ...] = (
    DESA_QUERY.format(id="{id}"),
    API_BASE + "/export-excel",
    API_BASE + "/export",
    GET_DATA_PATH.format(category_id=""),
)

#: The verified live calculator endpoint (category id in the path, body with
#: ``bencana`` + ``jumlah_penduduk``).
VERIFIED_GET_DATA_PATH = GET_DATA_PATH

#: Alias kept for callers that imported the old name.
UNVERIFIED_ENDPOINTS: tuple[str, ...] = REFUTED_ENDPOINTS


if __name__ == "__main__":  # pragma: no cover - manual smoke, never enabled by cron
    import sys

    print(f"access policy: {access.POLICY.reason}")
    print(f"gate enabled:   {sys.argv[1:2] == ['--enable']}")
    print("endpoints claimed by the app, none verified reachable on the capture host:")
    for endpoint in UNVERIFIED_ENDPOINTS:
        print(f"  POST/GET {endpoint}")