# Phase 2K — B5 Quota & Scheduling Plan

Offline only. **No quota probe, no live request, no scheduler activation, no
cron job created.** Every number below is derived from the real plan
(`scratch/phase2k/b1_summary.json`) and the code's own limits, and is asserted in
scenario `J_quota_schedule`.

Inputs: `planner.SERVER_PIXEL_CAP = 250_000_000`,
`planner.CLIENT_PIXEL_BUDGET = 200_000_000`, `MAX_VERTICES = 50_000`,
`MAX_BODY_BYTES = 2_000_000`, `MAX_FEATURES = 1_000`,
`client.MAX_TRANSIENT_RETRIES` behaviour, `scheduler.py`.

---

## 1. Request envelope (measured)

| Quantity | Value |
|---|---|
| villages | 81,912 |
| key product | 491,472 |
| years | 2020–2025 |
| `/batch` requests | **2,934** |
| fallback (`/population`) requests | **2** (one isolated desa, 2 disjoint chunks) |
| catalogue requests | 1 |
| **total HTTP requests** | **2,937** |
| `/batch` jobs per year pass | 489 |
| requests per year pass (HTTP) | 491 (489 `/batch` + 2 fallback chunks) |
| max request body | 1,652,456 bytes (limit 2,000,000) |
| total pixels | 387,503,456,602 |

Accounting note: `requests_by_year` counts planned **batch executions** — 489
`/batch` jobs per year plus the single fallback batch registered once under each
of its six years — whereas the HTTP ledger is 2,934 + 2 + 1 = 2,937. The two
counts are reconciled explicitly in the harness, not conflated.

## 2. Pixel floor

| Quantity | Value |
|---|---|
| total pixels | 387,503,456,602 |
| server per-request cap | 250,000,000 |
| requests if the server cap were the binder | 1,551 |
| actual `/batch` requests | 2,934 |

The 250 M figure is a **per-request** cap, not a monthly budget. The planner's
200 M client budget (a 20 % margin below the server cap) is what packs 2,934
requests, so the server cap is not the request-count binder.

## 3. Tier comparison

| Tier | Daily | Per-minute | Concurrency | Minute cap/day | Effective/day | Days for 2,937 |
|---|---|---|---|---|---|---|
| anonymous | 1,000 | 60 | 3 | 86,400 | 1,000 | **3** |
| keyed | 10,000 | 300 | 6 | 432,000 | 10,000 | **1** |

Neither tier is minute-limited at these volumes.

## 4. Staged schedule (anonymous tier, 1,000/day)

Derived from the plan: one year pass per day; the catalogue fetch rides day 1.

| Day | Year | `/batch` | fallback | catalogue | requests |
|---|---|---|---|---|---|
| 1 | 2020 | 489 | 0 | 1 | 490 |
| 2 | 2021 | 489 | 0 | 0 | 489 |
| 3 | 2022 | 489 | 0 | 0 | 489 |
| 4 | 2023 | 489 | 0 | 0 | 489 |
| 5 | 2024 | 489 | 0 | 0 | 489 |
| 6 | 2025 | 489 | 0 | 0 | 489 |
| 7 | — | 0 | 2 | 0 | 2 (isolated desa fallback) |
| **total** | | **2,934** | **2** | **1** | **2,937** |

Every day is under the 1,000/day anonymous budget. The fallback is listed on its
own day only because the current runner publishes at the end of each year pass;
it is 2 requests and folds into any pass.

## 5. Retry budget and stop semantics

| Quantity | Value |
|---|---|
| max transient retries | 5 |
| worst-case requests per batch | 6 |
| worst-case requests total | 17,606 |
| worst-case days, anonymous tier | 18 |

A 429 no longer queues the rest of the plan (defect found and fixed this phase;
`PHASE2K_RUNNER_RECOVERY_AUDIT.md` §8): every not-yet-started future is cancelled
and the pool stops, so the run stops near the request that hit the limit instead
of issuing all 2,934 POSTs. Requests already dispatched still resolve.

Stop semantics are **per-request quota charging**, not a refund: the request
that returns 429 and every request served before it are still charged. A stop
at request *N* therefore burns up to *N* requests of the daily allowance; the
17,606 ceiling is a request-count bound, not a "zero requests spent on abort"
claim. Under retry churn the anonymous tier would need 18 days instead of 3.

## 5.1 Measured CPU cost per phase

All figures measured on this workstation with the real boundary and the real
plan, not estimated from code reading:

| Phase | Measurement |
|---|---|
| `boundary.load_features` (once per run) | 55.8 s |
| request-body build | 0.097 s per request; 3.08 s for 50 → **≈180.8 s** for 2,934 serial |
| ledger `set_many` of 491,472 `planned` lines | 2.16 s |
| ledger `fold` of the same log | 2.53 s (≈194 k lines/s) |
| ledger file size | 47.2 MB (`planned` only) |
| `coverage_report` | 2.95 s |

Wall time is dominated by boundary load and request serialization
(≈236 s serial CPU before any HTTP), so a single all-year run is bounded by
CPU, not by network.

## 5.2 Per-year staged runs

Instead of one all-year pass, run `years=(Y,)` per day. Each pass produces 489
`/batch` jobs and a ledger scope of exactly that year's 81,912 keys, so a
publish at the end of day *Y* commits 81,912 keys rather than 491,472. This
keeps every publish inside one day's quota, bounds the retry blast radius to
one year, and lets an operator inspect a year before spending the next.

## 6. Scheduler inertness (measured)

| Property | Value |
|---|---|
| `enabled` | **false** |
| env var | `SDSS_INTEGRATION_SCHEDULER_ENABLED` (unset) |
| auto-start on app startup | **false** |
| executes in phase 2a | **false** |
| registered handlers | `[]` |
| `main.py` imports `integration.scheduler` | **false** |
| legacy `scheduler/runner.py` mentions worldpop | **false** |

Configured jobs (all disabled, none has a handler):

| Job | Enabled | Cron |
|---|---|---|
| `worldpop_refresh` | false | `0 2 1 * *` |
| `dukcapil_import` | false | `0 3 1 4,10 *` |
| `inalogpal_needs_refresh` | false | — |
| `health_check` | false | `0 6 * * *` |

A forced probe of `worldpop_refresh` returns `dry_run` blocked by exactly:
`phase_2a_force_dry_run`, `scheduler_disabled`, `job_disabled`,
`no_handler_registered`. **There is no code path that starts an acquisition.**
Activation requires: a handler to be registered for `worldpop_refresh`, the job
enabled, and `SDSS_INTEGRATION_SCHEDULER_ENABLED=1` — all three absent.

## 7. Blocker: real quota is unprobed

`CLIENT_PIXEL_BUDGET` is enforced client-side against measured costs. The actual
per-window request quota of the WorldPop API has never been probed (out of scope
by constraint), so the tier assumption — anonymous 1,000/day — is a plan input,
not a verified fact. The first live year pass must confirm the 429 boundary
before the schedule is treated as authoritative.
