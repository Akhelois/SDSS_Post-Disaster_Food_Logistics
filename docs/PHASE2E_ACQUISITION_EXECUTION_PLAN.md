# Phase 2E — WorldPop National Acquisition Execution Plan

Documentation only. **No acquisition has been executed.** This plan describes the
run an operator would perform *after* separate explicit authorization. Every
request count below was re-derived offline from the frozen boundary
(`planner.plan_batches(facts, years=…, batch_years=1)`); no HTTP request was
issued while producing this document.

Current state as of this document (read from the store, not assumed):
`backend/integration_store/published/fact_population.json` holds **4 rows**
(`ID6403120001`, 2020–2023 only) — a smoke-test artifact, not a national dataset.
`backups/fact_population/` is empty and `backend/integration_store.worldpop/`
(the completion index) does not exist. The plan below therefore starts from zero
indexed batches.

---

## 1. Frozen scope

| Item | Value | Source |
|---|---|---|
| Release | `R2025A_100m` (WorldPop Global2) | `identity.Release`, catalogue snapshot `7baa867d…` |
| Years | 2020, 2021, 2022, 2023, 2024, 2025 | this plan |
| Boundary | `backend/data/batas_desa/IDN_Final_WGS84.parquet` | frozen artifact |
| Boundary vintage | `validOn 2020-04-01` | `boundary.boundary_vintage_of(None)` |
| Features | 81,912 desa | `registry/desa_index.json: count` |
| Join key | `ADM4_PCODE` only | `ingest` primary key `(admin_code, source, year)` |
| `batch_years` | **1** (the `run_sync` default; never change it) | `runner.run_sync` |
| Endpoint mix | `POST /v3/batch` for 81,911 desa, `POST /v3/population` for 1 | `plan.isolated` |
| Isolated desa | `ID6403120001` (Sepatin, 68,824 vertices, 28 disjoint parts) | `plan.fallbacks` |
| Target dataset | `fact_population` | `runner.DATASET` |

Verified plan numbers (offline, this repo):

| Scope | `/batch` POSTs | fallback POSTs | `/v3/catalog` | Total HTTP | Rows |
|---|---|---|---|---|---|
| 2020 | 489 | 2 | 1 | 492 | 81,911 + 6 |
| 2020–2021 | 978 | 2 | 1 | 981 | — |
| 2020–2025 (6 y) | 2,934 | 2 | 1 | **2,937** | 491,466 + 6 = 491,472 |

`batch_years > 1` was measured and rejected: 2 → 2,289 batches, 3 → 2,096, 6 →
1,985, and 1 fallback becomes 4 / 18 / 81. The cause is the **pixel budget**, not
vertices: `pixels_for` multiplies each desa's area by the year count, and
`CLIENT_PIXEL_BUDGET = 200_000_000` px (`planner.py:66`, a 20 % margin under
`anon_max_request_size 250,000,000`). Above 6,711 km² a desa cannot fit even one
year-multiple, so at 2 years 3 desa overflow (>3,356 km²), at 3 years 17
(>2,237 km²), at 6 years 80 (>1,119 km²). Each overflow becomes a separate
`/v3/population` acquisition with its own disjointness proof. It saves ~30 % of
requests for 4–81 extra fallback desa and much larger failure units (one 413/422
loses six years of a batch's work). **One year per batch.**

Client-side body cap is `MAX_BODY_BYTES = 2,000,000` (`planner.py:68`, proxy
patience, not the documented 10,485,760). The largest 1-year batch is estimated at
1,264,960 bytes — 63 % of that cap.

---

## 2. The binding constraint: the daily bucket, not the clock

Anonymous tier: **1,000 requests/day, 60/min, 3 concurrent** (see
`docs/PHASE2E_QUOTA_VERIFICATION.md`). The daily bucket resets at
`2026-11-25T00:00:00Z`-style **UTC midnight**, i.e. 07:00 Asia/Jakarta.

At 60/min, 2,937 requests is ≈ 49 minutes of wire time. The acquisition takes
days because of the bucket, not the network.

### 2.1 Why a day must finish under the cap — the discard rule

Read from `backend/integration/worldpop/runner.py`:

- `Executor(...).run(...)` (line 198) is the only writer of completed batches, and
  its result is persisted by `_persist_new_batches(...)` (line 239) — **after**
  `_assemble(...)`.
- `pending` / `pending_fallbacks` (lines 184-185) are computed **up front**, and
  `Executor.run(plan.batches, skip=set(done))` receives the *whole* batch list.
  The skip set is a snapshot; nothing shrinks mid-run.
- A `RateLimited` raised inside any worker propagates out of the future loop at
  line 199-202, and `run_sync` **returns before `_persist_new_batches` runs**.

Consequence: a run that exhausts the daily bucket mid-flight persists **nothing**
from that run. Batches it already fetched are re-requested on the next day. The
completion index makes *runs* resumable; it does not make *days* resumable.

> The Phase 2D audit's "rows are written before the completion line" invariant is
> about `CompletionIndex.record` (planner.py:509-541). It does not change the
> fact that the runner calls `record` only after the whole executor finishes.

Therefore each scheduled day must be scoped so its whole request set completes in
one process, with headroom for 413/422 subdivisions.

### 2.2 Schedule A — 6 days (recommended)

One year per day. Headroom absorbs a full year's worth of splits.

| Day | `--years` | `/batch` | fallback | catalog | **Total** | Headroom |
|---|---|---|---|---|---|---|
| 1 | 2020 | 489 | 2 | 1 | **492** | 508 |
| 2 | 2021 | 489 | 2 | 1 | **492** | 508 |
| 3 | 2022 | 489 | 2 | 1 | **492** | 508 |
| 4 | 2023 | 489 | 2 | 1 | **492** | 508 |
| 5 | 2024 | 489 | 2 | 1 | **492** | 508 |
| 6 | 2025 | 489 | 2 | 1 | **492** | 508 |
| 7 | 2020–2025 (**publish**) | 0 | 2 | 1 | **3** | 997 |

Total 2,955 requests over 7 days. Day *n*'s fallback id
(`wpop-pop-83be817c…` for 2020) is not the 6-year id (`wpop-pop-82072447…`), so
days 1–6 each index a different Sepatin record and the publish run re-acquires it
once for all six years (2 POSTs).

Sepatin is 28 disjoint parts, 68,824 vertices, split at `max_vertices 50,000`
into 2 whole-part chunks of 22 + 6 parts (`population.plan_part_chunks`; verified
offline). Those 2 POSTs are geometry-driven and identical for every year scope.

### 2.3 Schedule B — 3 days (aggressive, only with a confirmed quiet bucket)

Two years per day. Request counts verified for the 2020–2021 pair (978 batches).

| Day | `--years` | `/batch` | fallback | catalog | **Total** | Headroom |
|---|---|---|---|---|---|---|
| 1 | 2020 2021 | 978 | 2 | 1 | **981** | 19 |
| 2 | 2022 2023 | 978 | 2 | 1 | **981** | 19 |
| 3 | 2024 2025 | 978 | 2 | 1 | **981** | 19 |
| 4 | 2020–2025 (**publish**) | 0 | 2 | 1 | **3** | 997 |

Total 2,946 requests over 4 days. **19 requests of headroom is not enough to
survive an unbudgeted 422 split at national scale** — a single desa that trips
`max_vertices` costs a split pair, and §2.1 says an overrun discards the whole
day. Use only if the bucket is observed at `remaining: 1000` at 07:00 WIB and the
run is supervised to completion. Three days is the arithmetic floor, not the safe
plan.

### 2.4 Days are not interchangeable with the publish run

- A year-scoped run publishes **only that year's rows** (`_publish_once` stages
  whatever `_assemble` produced). Days 1–6 must therefore run with
  **`--dry-run`**, which executes and records the index but never publishes
  (a `--dry-run` that hits the cap still discards its day, per §2.1).
- Day 7 runs the full 6-year scope with publication enabled. Every batch is
  already in the index, so it costs 1 catalogue GET + 2 fallback POSTs and
  publishes 491,472 rows once.

`--dry-run` is the only supported way to accumulate index state without a
publication. Do **not** publish a single-year document as a step.

---

## 3. Command sequence

All commands from `backend/`. No `--release` flag exists on `run`, so every
`run` fetches `/v3/catalog` (counted above).

```bash
# 0. Pre-flight (offline, free)
python -m integration.worldpop.plan_cli status --years 2020 2021 2022 2023 2024 2025 --release R2025A_100m
python -m integration.cli backups --dataset fact_population

# 1. Dry-run days (one per year, Schedule A)
python -m integration.worldpop.plan_cli run \
    --years 2020 --batch-years 1 --dry-run --confirm-network --actor phase2e-day1
#   … repeat for 2021, 2022, 2023, 2024, 2025, one per UTC day …

# 2. Verify the index covers the whole plan before publishing (offline, free)
python -m integration.worldpop.plan_cli status --years 2020 2021 2022 2023 2024 2025 --release R2025A_100m
#    expect: "completed_batches": 2934, "pending_batches": 1   (the 6-year fallback)

# 3. Single publication run
python -m integration.worldpop.plan_cli run \
    --years 2020 2021 2022 2023 2024 2025 --batch-years 1 --confirm-network --actor phase2e-publish
```

Expected final outcome: `"status": "published"`, `ingest.rows` 491,472,
`ingest.missing` ≥ 0 (see §6), `execution.fallbacks` 1.

### 3.1 Timing rule

Start each day at **07:05 Asia/Jakarta** (00:05 UTC), immediately after reset, and
leave ≥ 8 h before the next reset. The client reports nothing about quota before
dispatching, so the operator must check `x-ratelimit-remaining` (a single
`/v3/point` request, 1 unit) or trust the day's own budget before starting.

### 3.2 Abort conditions

Stop the day and do not retry in the same UTC day if the outcome is:

| Outcome | Meaning | Action |
|---|---|---|
| `rate_limited` | bucket spent or an unclassifiable 429 | Day void; resume next UTC day |
| `refused` with `provenance:` | a response's release contradicts the catalogue | Halt the whole campaign; investigate |
| `refused` with coverage/blocker text | incomplete coverage, nothing published | Halt; the refusal text names the codes |
| `failed`/`refused` naming a fallback desa | Sepatin not acquired | Halt; do not substitute a value |

---

## 4. Resume semantics

- Work is identified by content, not order: `/batch` id
  `wpop-<sha256(features, years, release)[:20]>`, fallback id
  `wpop-pop-<sha256(feature, years, release)[:20]>`.
- `CompletionIndex.matching(plan)` (`planner.py:575`) returns a record only when
  id, release, years **and every geometry hash** still match *and*
  `rows/<id>.jsonl` exists. A torn write is never trusted.
- `run_sync` skips every matching id, so a resumed day re-requests only the
  remainder — **within the same run**, not across an aborted day (§2.1).
- Index location: `backend/integration_store.worldpop/` (sibling of the store, not
  inside it, per `CompletionIndex.for_store`):
  `completed.jsonl`, `rows/<batch_id>.jsonl`, `missing/<batch_id>.jsonl`.
  **It does not exist yet** — the first live run creates it; delete it and the
  campaign restarts from zero requests.
- Re-planning with a different boundary moves geometry hashes → every batch
  invalidates. Freeze the parquet.

---

## 5. Publication and rollback

### 5.1 Single publication, guaranteed

- `_publish_once` derives `batch_id = wpop-sync-<sha256(features, years, release, endpoints)[:20]>`.
- `store.publish_batch` → `RunLock` → if the identical payload is already
  published, `skipped_duplicate`; otherwise the previous document is copied to
  `backups/fact_population/<previous_batch_id>.json` + `.sha256` sidecar **before**
  the atomic swap (`_atomic_write`: temp → fsync → `os.replace` → dir fsync).
- A second day-7 run therefore costs 3 requests and changes nothing.

### 5.2 Pre-acquisition state to record

| Item | Value |
|---|---|
| Published file | `backend/integration_store/published/fact_population.json` |
| File SHA-256 | `bfd4073ad45bc07b049ffadb251ce6afd158d34978154dbccb64441dd8e34cdb` |
| Document `batch_id` | `20261126T210347-fda7df` |
| `payload_sha256` | `24940ddbdcf704eb39c70f2045a88f70e89c9e237f882ab829f94032881e35e9` |
| Rows | 4 (Sepatin 2020–2023 only) |
| `backups/fact_population/` | **empty** — no backup exists yet |

### 5.3 Rollback

After the first successful publish, the pre-acquisition document is at
`backups/fact_population/20261126T210347-fda7df.json` (created automatically by
`_backup_document`; verify the `.sha256` sidecar exists).

```bash
python -m integration.cli backups --dataset fact_population
python -m integration.cli restore --dataset fact_population --label 20261126T210347-fda7df --actor phase2e-rollback
```

`restore` verifies the sidecar digest, backs up the currently published document
as `pre_restore_<batch_id>.json`, then atomically replaces. Rollback after the
publication is therefore always available; rollback **before** it is not needed
(nothing has been overwritten).

---

## 6. Coverage and missing values

Publication is gated, in order:

1. `ingest.assert_exact_coverage(assembled, requested_codes, plan.years)` — every
   `(ADM4_PCODE, year)` accounted for.
2. `_unaccounted_isolated` — the isolated desa must have a row, a missing entry or
   a failure record.
3. `_blockers` — no split child failed silently.
4. `_assert_unique_rows` on `(admin_code, source, year)`.

Nothing stages before all four pass, and `_atomic_write` is the only writer.

A year the API returns `null` for yields a `missing` entry, never a `0` row. If
`ingest.missing > 0` after day 7, record the counts; do not backfill.

---

## 7. Known gaps this plan works around

| # | Gap | Mitigation here |
|---|---|---|
| 7.1 | No proactive quota pacer — the client never reads `x-ratelimit-remaining` before dispatch; it only reacts to 429 | Keep every day ≤ 492 requests; the operator checks the counter |
| 7.2 | A `RateLimited` discards the whole run's completed batches (§2.1) | Plan days far under the cap; never run an unscoped 6-year acquisition |
| 7.3 | No read-back validation after publication | §7.4 below — operator step |
| 7.4 | No completion index yet | Created by the first run; back it up after each day |
| 7.5 | `run` cannot accept `--release`; each run spends 1 catalogue GET | Budgeted (1/day) |
| 7.6 | 429 with no usable headers → `kind="unknown"` → bounded retries then a run-ending `RateLimited` | Same as 7.2 |
| 7.7 | A split (413/422) recurses inside one worker and adds requests without bound visibility | Day budgets carry ≥ 500 spare, so a year's splits fit |

### 7.4 Mandatory post-publication verification

```bash
cd backend
python - <<'EOF'
import json, hashlib
p = "integration_store/published/fact_population.json"
doc = json.load(open(p, encoding="utf-8"))
print(doc["meta"]["batch_id"], doc["meta"]["rows"], doc["meta"]["payload_sha256"])
EOF
```

Re-read `published/fact_population.json` and confirm `meta.rows == 491472`,
`meta.batch_id` starts with `wpop-sync-`, and the row count in the file equals
`meta.rows`. There is no code path that does this for you.

---

## 8. Disk

| Path | Size at 6 years |
|---|---|
| `staging/fact_population/<id>/` | ≈ 278 MB (`rows.jsonl` at 566.5 B/row) |
| `published/fact_population.json` | ≈ 316.8 MB |
| `backups/fact_population/<old>.json` | ≈ 4 KB (pre-acquisition document) |
| `integration_store.worldpop/rows/` | ≈ 278 MB |
| **Peak** | **≈ 900 MB** |

Free space on `C:` at plan time: **69 GB**. Sufficient.

---

## 9. What this plan does not include

- Any execution. Authorization is a separate, explicit act.
- Scheduler or cron activation. Every invocation is manual.
- Import of the four existing Sepatin rows. They are re-acquired for all six
  years by the fallback; the published document is replaced wholesale.
- `batch_years > 1`, API-key use, or concurrency above 3.
