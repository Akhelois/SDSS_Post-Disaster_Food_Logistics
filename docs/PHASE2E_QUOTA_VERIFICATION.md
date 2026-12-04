# Phase 2E — WorldPop Quota Verification

Offline verification only. No live WorldPop request was issued while producing
this document. Every value below is tied to a stored artifact in this repository
or is explicitly marked **UNCONFIRMED**.

## 1. Verdict

| Question | Answer | Evidence class |
|---|---|---|
| Anonymous daily quota | **1,000 requests/day** | Verified — `x-ratelimit-limit: 1000` on two charged responses + `/v3/health` |
| Requests per minute (anonymous) | **60/min** | Verified — `x-ratelimit-minute-limit: 60` + health body |
| Concurrent requests (anonymous) | **3** | Declared by `/v3/health`; 4th concurrent → `429` (Phase 2B §T10). Note: the runner hard-codes `concurrency=3`. |
| Quota shared across endpoints | **Yes** — one account-wide daily bucket | Verified by header accounting (§4) |
| Catalogue requests consume the same quota | **Yes, `GET` counts** (1,000 → 995 after a `GET /v3/point`; → 992 after a `POST /v3/batch`; whole audit 1,000 → 965 for ~35 charged calls) | Verified by header accounting (§4) |
| API key configured | **No** | Verified — no key is wired into any entry point (§5) |
| Key quota (if one were used) | **10,000/day, 300/min, 6 concurrent** | `/v3/health` declaration; **UNCONFIRMED** by any keyed request |

**The "100 requests/day" figure attributed to Phase 2D.1 is not supported by any
artifact in this repository, and Phase 2D.1 itself says 1,000/day.** No file
states 100/day; every stored response and every prior audit states 1,000/day.
See §3 for the two candidate mis-readings.

## 2. Primary evidence

### 2.1 `/v3/health` — server-declared limits

Captured body: `backend/scratch/phase2b_audit/health.json` (HTTP 200,
`backend/scratch/phase2b_audit/headers_health.txt`, `Date: Tue, 24 Nov 2026
09:07:21 GMT`).

```json
"limits": {
  "anon_daily_requests": 1000,
  "key_daily_requests": 10000,
  "anon_max_area_km2": 100000.0,
  "key_max_area_km2": 1000000.0,
  "anon_requests_per_minute": 60,
  "key_requests_per_minute": 300,
  "anon_concurrent_requests": 3,
  "key_concurrent_requests": 6,
  "max_vertices": 50000,
  "max_batch_features": 1000,
  "max_years_per_request": 16,
  "anon_max_request_size": 250000000,
  ...
}
```

`/v3/health` is unauthenticated, but the repository does not establish that it is
free: the Phase 2B audit charged 35 of ~45 calls without identifying which were
exempt, so the plan counts every request at 1. `/v3/health` is also **not** a
per-request entitlement check: it declares the tier, it does not prove the
counter.

### 2.2 Per-request quota headers — one shared daily bucket

Two successful responses were captured with the full quota header set.

`h_point.txt` — `GET /v3/point?lon=&lat=&year=`, 2026-11-24 09:09:46 GMT:

```
x-ratelimit-limit: 1000
x-ratelimit-remaining: 995
x-ratelimit-reset: 2026-11-25T00:00:00Z
x-ratelimit-minute-limit: 60
x-ratelimit-minute-remaining: 59
```

`h_multi.txt` — `POST /v3/batch` (multi-year body), 2026-11-24 09:13:49 GMT:

```
x-ratelimit-limit: 1000
x-ratelimit-remaining: 992
x-ratelimit-minute-limit: 60
x-ratelimit-minute-remaining: 59
```

These are the only two captured responses carrying the bucket headers. They are
the strongest evidence available: a server-issued counter (`limit`/`remaining`/
`reset`) on the same day, resetting at `2026-11-25T00:00:00Z` (UTC midnight).

`h_yr.txt` — a `422` (out-of-range year) carries **no** `x-ratelimit-*` headers,
matching the Phase 2B audit's note that error responses omit them inconsistently.
Quota accounting therefore cannot be based on 4xx counts; it must use the
`remaining` counter or local accounting.

---

## 3. The 1,000 vs 100 discrepancy — resolved

Claim under audit: *"Latest Phase 2D.1 report: quota of 100 requests/day."*

Search of the entire repository (`100` near `day`/`request`/`quota`, across
`docs/`, `backend/`, config, and captured responses) returns **no 100/day claim**:

| Source | Statement |
|---|---|
| `docs/PHASE2D1_YEAR_SCOPE_COMPARISON.md:41` | "Catalogue: anonymous `1000/day`, API key `10000/day` (captured `/v3/health`)" |
| `docs/PHASE2D1_FINAL_READINESS_REPORT.md:100` | "Anonymous quota (1,000/day) needs 3 resumed days" |
| `docs/PHASE2D1_PREFLIGHT_AUDIT.md` | makes no quota claim; 492 is a request count, not a quota |
| `docs/PHASE2B_WORLDPOP_AUDIT.md:138` | requests/day 1,000 (anon) / 10,000 (key) |
| `docs/PHASE2C_OFFICIAL_SOURCE_DISCOVERY.md:64` | "1000 requests/day, 60 req/min, 3 concurrent" |
| `docs/PHASE2B_C3_C4_IMPLEMENTATION_REPORT.md:68` | "1,000 requests/day, 60/min, 3 concurrent" |

**Resolution: the anonymous daily quota is 1,000 requests/day.** The Phase 2D.1
documents themselves say 1,000. The only `100` in that doc set is `492`-adjacent
arithmetic and the `100,000 km²` area cap. The "100/day" figure is a
transcription error against no source; it is **retracted**.

Two candidate mechanisms for such a mis-reading, both visible in this repo, are
recorded so the error is not repeated:

1. `1000` truncated to `100` (`x-ratelimit-limit: 1000` → "100"). The header is
   unambiguous: `limit: 1000`.
2. Conflation with `anon_max_area_km2: 100000.0` or with `492` planned requests.

Neither yields 100 requests/day. **Do not plan against 100/day.**

---

## 4. Is the quota shared? Does `/catalog` consume it?

Yes to both, on the captured evidence:

- **Shared across endpoints.** `GET /v3/point` at 09:09:46 reports
  `remaining: 995`; `POST /v3/batch` at 09:13:49 reports `remaining: 992`. The
  same `limit: 1000` / `reset: 2026-11-25T00:00:00Z` bucket decrements across two
  different endpoints. One daily bucket for the whole anonymous peer.
- **`GET` consumes quota.** The `/v3/point` decrement is a `GET`. A `GET
  /v3/catalog` is therefore charged the same as any other request. (The straddle
  between the two captures includes catalogue/health calls from the same audit
  session; the Phase 2B audit at §3.5 records the bucket falling 1,000 → 965 over
  a whole session of mixed `GET` + `POST`, confirming one counter.)
- **`/v3/health` is not separately exempted.** The audit's "~45 calls, 35
  charged" note (`PHASE2B_WORLDPOP_AUDIT.md` §3.5) shows *some* calls are free,
  but the repository does not establish which; plan as if every `GET`/`POST`,
  catalogue included, costs 1.

Why this matters for Phase 2E: the planned run's cost is **2,934 batch POSTs +
2 fallback chunk POSTs + 1 catalogue GET = 2,937 requests** (plus one split pair
if a 413/422 forces subdivision), and all of them draw on the same 1,000/day
bucket regardless of endpoint.

---

## 5. Is an API key configured?

**No.**

- `WorldPopClient` (`backend/integration/worldpop/client.py:205,335`) and
  `PopulationClient` (`backend/integration/worldpop/population.py:488,560`)
  accept an optional `api_key` and, if set, send `X-API-Key`.
- **Nothing passes it.** `plan_cli.cmd_run` (`plan_cli.py:117-144`) constructs
  `UrllibTransport` and calls `run_sync(...)` with no `api_key` and no `client`
  override. `run_sync` builds `WorldPopClient(transport)` with the default
  `api_key=None`. `FallbackExecutor` builds `PopulationClient(self._transport)`
  with no key.
- No environment variable or config file supplies a key:
  `rg 'WORLDPOP_API_KEY|X-API-Key|api_key'` finds only the accept-and-send code
  paths above; `backend/config.py` has no WorldPop key.

Consequence: **the national run is an anonymous run — 1,000/day, 60/min, 3
concurrent.** The key tier (10,000/day) is declared by `/v3/health` but is
**UNCONFIRMED for this deployment**: no key exists to verify it, and no keyed
request has ever been captured. Do not plan a one-day execution on the key tier.

---

## 6. What is UNCONFIRMED

| Item | Status | Why |
|---|---|---|
| Current live anonymous quota on the day of the run | **UNCONFIRMED** | Cannot be established without a live request, which is prohibited. The last capture is 2026-11-24; quota may have changed since. |
| Exact per-day reset boundary for a future run | UNCONFIRMED local-time mapping | `x-ratelimit-reset` is UTC midnight (`T00:00:00Z`); the run host is UTC+7, so the local day boundary is 07:00 local. Planner must use UTC. |
| Whether `GET /v3/catalog` is charged | **Charged by planning assumption** — every request counts as 1; no capture isolates a catalogue call | — |
| Concurrency ceiling observed live | Partially verified | Phase 2B measured 3 concurrent OK, the 4th/5th → `429 concurrency_limit_exceeded` (`Retry-After: 1`). The runner hard-codes `concurrency=3`. |
| Which audit calls were free | **UNCONFIRMED** | 1,000 → 965 over ~45 calls (35 charged); the repository does not identify the exempt subset, so none is assumed free. |
| Key-tier quota | UNCONFIRMED in practice | No key configured. |

**Operational stance:** treat 1,000/day, 60/min, 3 concurrent as the planning
budget. The client itself never reads `x-ratelimit-remaining` before dispatch —
only the operator can. Check the counter (or the day's own request count) at the
start of every day's process; if a live run observes `x-ratelimit-limit != 1000`,
abort and revise this document before resuming.

---

## 7. Reproduction

```
# server-declared limits
python -c "import json;print(json.load(open('backend/scratch/phase2b_audit/health.json'))['limits'])"

# per-request counters
cat backend/scratch/phase2b_audit/h_point.txt
cat backend/scratch/phase2b_audit/h_multi.txt

# no key wired anywhere
rg -n 'api_key' backend/integration/worldpop/*.py backend/integration/cli.py
```
