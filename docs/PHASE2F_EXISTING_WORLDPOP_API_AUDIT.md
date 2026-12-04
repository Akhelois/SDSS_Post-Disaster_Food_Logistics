# Phase 2F — Existing WorldPop API Audit

Documentation only. **No live WorldPop request was issued, no quota probe was
made, and nothing under `backend/integration_store/` was written or modified
while producing this document.** Every claim below is tied to source code, a
stored artifact, or an offline planner run reproduced in this repository.

This audit answers one question: *can the existing WorldPop integration already
acquire all 81,912 Indonesian villages for 2020–2025, and if so, how?* It does
**not** propose a second data source or a redesign.

---

## 1. What actually exists in code

Three official WorldPop v3 endpoints are implemented. Nothing else is called.

| Endpoint | Constant | Used by | Purpose |
|---|---|---|---|
| `POST https://api.worldpop.org/v3/batch` | `identity.BATCH_ENDPOINT` / `identity.ENDPOINT` (`identity.py:40-41`) | `client.WorldPopClient.submit` (`client.py:238`) | Multi-feature population for up to 1,000 desa |
| `GET https://api.worldpop.org/v3/catalog` | `identity.CATALOG_ENDPOINT` (`identity.py:42`) | `client.WorldPopClient.fetch_catalog` (`client.py:223`) | Release identity + provenance (once per live `run`) |
| `POST https://api.worldpop.org/v3/population` | `population.ENDPOINT` (`population.py:42`) | `population.PopulationClient` via `runner.FallbackExecutor` | One over-limit desa (Sepatin) via disjoint-part chunks |

There is **no** `/v3/point`, `/v3/countries`, `/v3/raster`, STAC, download, or
bibtex call anywhere in `backend/integration/worldpop/`. The only endpoints in
the package are the three above; the only transport is
`client.UrllibTransport` (standard library `urllib`, no third-party HTTP).

---

## 2. How `/v3/batch` works in this architecture

`backend/integration/worldpop/client.py`, `WorldPopClient.submit` (`client.py:238-279`):

1. **Body** — `build_request_body` (`client.py:402-427`) emits a deterministic
   GeoJSON `FeatureCollection`: one feature per desa, `id` *and*
   `properties.id` both set to the `ADM4_PCODE`, plus the requested `years`.
   Compact separators, UTF-8. Identical inputs always produce identical bytes.
2. **Dispatch** — `_post_with_retry` (`client.py:281-315`) is the only path to
   the wire. Status handling:

   | Status | Action |
   |---|---|
   | `200` | Parse and assert exact coverage |
   | `413` `cost_limit_exceeded` | Return `Split` → executor halves the feature list |
   | `422` `invalid_geometry` | Return `Split` (or `Isolated` for one feature) |
   | `429` | Classify: `daily` → raise `RateLimited`; `minute`/`unknown` → bounded retry |
   | `502/503/504` | Bounded retry with backoff (`max_attempts`) |
   | other `4xx` | Permanent `Failed`, never retried |

3. **Acceptance** — `_accept` (`client.py:340-396`) rejects any response whose
   feature `id` set differs from the request (missing, extra, or duplicated id
   → `CoverageError`), and rejects any response whose returned year set differs
   (`YearCoverageError`). A partial or misaligned batch is never accepted.

The coverage strictness is the safety property that makes national acquisition
trustworthy: a desa cannot be silently dropped or zero-filled.

---

## 3. How `/v3/population` works (the single isolated desa)

`backend/integration/worldpop/population.py`:

- One desa geometry per request, validated against `MAX_VERTICES = 50_000`,
  `MAX_PARTS = 1_000`, `MAX_YEARS = 16`, years 2015–2030 (`population.py:47-51`).
- `plan_part_chunks` (`population.py:252-287`) splits an over-limit MultiPolygon
  into deterministic whole-part chunks under the vertex cap.
- `combine` (`population.py:366-414`) sums chunk totals only after a
  **verified-disjoint** assertion (`DisjointnessError` otherwise).

Only **one** desa in the national boundary needs this path:
`ID6403120001` (Sepatin), 68,824 vertices, 28 disjoint parts, split into **2**
chunks (48,513 + 20,311 vertices). The fallback cost is **geometry-driven, not
year-driven**: 2 POSTs whether the scope is 1 year or 6.

Sepatin's geometry hash in the plan equals its hash in the published document:
`6e3d7d0ec2ba7137fc9707328cdf9bbb642a0bb616ee86a960141ea06e4ab9ab` (verified
offline this phase from `boundary.load_features(None)` and from
`published/fact_population.json`).

---

## 4. Does the runner already support national acquisition?

**Yes for planning and execution; conditionally for resumption.** `runner.run_sync`
(`runner.py:128-288`) plans every boundary feature, executes the batches through
`Executor`, runs the `/population` fallback, assembles, validates coverage, and
publishes once. For 81,912 desa and 6 years this produces 2,934 `/batch` batches
+ 1 fallback (2 POSTs) + 1 catalogue GET = **2,937 HTTP requests** — see
`PHASE2F_REQUEST_EFFICIENCY_ANALYSIS.md`.

The single structural limitation is **G1** (from Phase 2E, re-verified here):

- `run_sync` calls `Executor(...).run(plan.batches, skip=set(done))` at
  `runner.py:198` inside `try/except RateLimited`.
- On `RateLimited` it returns at `runner.py:199-202`, **before**
  `_persist_new_batches` (`runner.py:239`).
- Therefore a run that exhausts the daily bucket mid-flight persists **nothing**
  from that run; already-fetched batches are re-requested next day.

Within a single run, resume is correct: `CompletionIndex.matching` (`planner.py:575`)
skips batches whose id, release, years and every geometry hash still match *and*
whose `rows/<id>.jsonl` exists.

Consequence for the national run: the whole 2,937-request plan cannot complete
inside one anonymous daily bucket (1,000/day), so the work must be split into
scopes that each finish under the cap **and** whose completed batches can be
persisted to the index. See the recommendation document for the safe sequence.

---

## 5. Can the planner and completion index be reused unmodified?

**Yes.** No modification is required for any option in
`PHASE2F_NATIONAL_ACQUISITION_RECOMMENDATION.md`.

| Component | Reuse verdict | Evidence |
|---|---|---|
| `planner.plan_batches` | Unmodified | Reproduces 489 / 978 / 2,934 for 1/2/6 years at `batch_years=1` |
| `planner.CompletionIndex` | Unmodified | `matching` skips only content-matched ids with rows present |
| `client.WorldPopClient` | Unmodified | Handles 413/422/429/5xx already |
| `population.PopulationClient` | Unmodified | Sepatin already acquired through it |
| `runner.run_sync` | Unmodified for the plan; the **schedule** changes, not the code | G1 only bites an *over-budget* run, which the schedule avoids |

Batch ids are content-addressed and **stable across scopes** (verified offline
this phase): the 489 ids of a single-year 2020 plan are a strict subset
(489 / 489) of the 2,934 ids of the 2020–2025 plan. The fallback id is *not*
stable (`wpop-pop-08f2ea42…` for 2020 vs `wpop-pop-42dc14f3…` for 2020–2025),
so a publish run re-acquires Sepatin once (2 POSTs) after year-scoped dry runs.

---

## 6. Existing quota, retry, concurrency and pacing controls

Read from `client.WorldPopClient.__init__` (`client.py:196-220`):

| Control | Default | Notes |
|---|---|---|
| `concurrency` | **3** | `ThreadPoolExecutor(max_workers=3)`; client raises if in-flight exceeds it (`client.py:321-331`) |
| `max_attempts` (5xx) | 3 | backoff = `backoff_seconds * attempt` |
| `backoff_seconds` | 2.0 | |
| `max_transient_retries` (429 minute/unknown) | 5 | exponential backoff `backoff_seconds * 2^(n-1)` |
| proactive rate pacer | **none** | the client never reads `x-ratelimit-remaining` before dispatch; it only reacts to `429` |
| per-minute pacing | **none explicit** | concurrency 3 + the API's own 60/min ceiling bound the wire rate; the client does not sleep to stay under 60/min |

`classify_quota` (`client.py:610-645`) and `_quota_remaining`/`_quota_reset`
helpers parse `x-ratelimit-*` headers — but only **after** a 429 is received, to
decide whether to wait (minute) or stop (daily). There is **no pre-dispatch
counter read**. This is gap **G2** in Phase 2E; it is an operational
constraint, not a correctness defect.

---

## 7. Is an API key configured?

**No.** Both clients accept an optional `api_key` and, if set, send `X-API-Key`
(`client.py:333-337`, `population.py:560`). **Nothing wires it**:

- `plan_cli.cmd_run` (`plan_cli.py:117-144`) builds `UrllibTransport` and calls
  `run_sync(...)` with no `api_key` and no `client` override.
- `run_sync` builds `WorldPopClient(transport)` with default `api_key=None`
  (`runner.py:154`).
- `FallbackExecutor` builds `PopulationClient(self._transport)` with no key
  (`runner.py:219`).

Therefore the national run is **anonymous tier**: 1,000 req/day, 60/min,
3 concurrent (Phase 2E quota verification, re-checked against the captured
`backend/scratch/phase2b_audit/health.json` this phase — `anon_daily_requests:
1000`, `anon_requests_per_minute: 60`, `anon_concurrent_requests: 3`).

---

## 8. Is the existing Sepatin integration compatible with national acquisition?

**Yes, and it is already the same code path** used by the national fallback.

- The four published rows (`ID6403120001`, 2020–2023) were produced by
  `PopulationClient` with `derivation: "disjoint-part-chunks"` and
  `endpoint: https://api.worldpop.org/v3/population` — exactly the
  `FallbackExecutor` path the national run uses for the same desa.
- The national run does **not import** those published rows as input. No code
  reads `published/fact_population.json` as ingestion data; it is read only for
  the cached release identity (`plan_cli._load_cached_release`). Sepatin is
  re-acquired for every planned year through the fallback.
- Because the release (`R2025A_100m`) and the Sepatin geometry hash are
  unchanged, a re-acquisition yields the **same estimated values**; only the
  per-row `request_id`, `response_sha256`, and `retrieved_at_utc` provenance
  fields will differ (new responses).

The preservation contract for those four rows is therefore **backup + rollback**,
not in-place merge — see `PHASE2F_NATIONAL_ACQUISITION_RECOMMENDATION.md` §5.

---

## 9. Verified state of the real store (read-only)

Read this phase, not assumed:

| Item | Value |
|---|---|
| `published/fact_population.json` SHA-256 | `bfd4073ad45bc07b049ffadb251ce6afd158d34978154dbccb64441dd8e34cdb` (matches Phase 2E) |
| Document `batch_id` | `20261126T210347-fda7df` |
| `payload_sha256` | `24940ddbdcf704eb39c70f2045a88f70e89c9e237f882ab829f94032881e35e9` |
| Rows | 4 — `ID6403120001` 2020 (3231.9), 2021 (3249.8), 2022 (3261.73), 2023 (3279.87) |
| Row endpoint | `https://api.worldpop.org/v3/population` |
| `registry/desa_index.json` | present |
| `audit/sync_run.jsonl` | 2 lines (`phase2c-sepatin-integration` success; `phase2c-rollback-test` failed) |
| `staging/fact_population/20261126T210347-fda7df/` | 4 rows, matches published |
| Completion index `backend/integration_store.worldpop/` | **absent** — first live run creates it |
| `backups/fact_population/` | **absent/empty** — restore is unavailable until the first publish creates a backup |

Git working tree: clean (`git status --short` empty at audit start).

---

## 10. Findings summary

| # | Question | Answer |
|---|---|---|
| 1 | Official endpoints implemented | `/v3/batch`, `/v3/catalog`, `/v3/population` — only these |
| 2 | How `/batch` and `/population` work | §2, §3 |
| 3 | Runner supports national acquisition | Yes for planning + execution; resume across an aborted over-budget run is the only gap (G1) |
| 4 | Planner / index reusable unmodified | Yes |
| 5 | Quota/retry/concurrency/pacing controls | concurrency 3, bounded retry; **no proactive pacer, no key** |
| 6 | API key configured | No — anonymous tier |
| 7 | Sepatin integration compatible | Yes — same `/population` path; re-acquired, preserved via backup |

**No code change is required to acquire all 81,912 desa for 2020–2025** using the
existing official WorldPop API. The constraint is the anonymous daily bucket,
addressed by scheduling, not by new architecture.
