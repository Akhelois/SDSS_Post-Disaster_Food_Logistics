# Phase 2F — National Acquisition Recommendation

Documentation and planning only. **No acquisition was executed.** No live
WorldPop request, no quota probe, no store write, no index creation, no staging,
no publication. Every count below was re-derived offline
(`planner.plan_batches` over the frozen boundary). Execution is a separate,
explicitly authorized act.

Scope: all **81,912** desa, release **`R2025A_100m`**, years **2020–2025** (6),
endpoint mix **`POST /v3/batch` + `POST /v3/population`**, anonymous tier
(1,000/day, 60/min, 3 concurrent) — the only tier available, since no API key is
wired (`PHASE2F_EXISTING_WORLDPOP_API_AUDIT.md` §7).

---

## 1. The three options

| | A — reuse national batch runner, minimal change | B — reuse API, more efficient schedule | C — narrow code change |
|---|---|---|---|
| What it is | `batch_years=1`, one year per (dry-run) day, then a 6-year publish run | `batch_years=2`, two-year day scopes, then a 6-year publish run | Fix gap **G1** so a `RateLimited` run persists its completed batches, then a single 3-bucket acquisition |
| Requests | **2,955** | **2,325** | **2,937** (but resumable across buckets) |
| Days | **7** | **4** | 3 (one per UTC day, no scheduling of scopes) |
| Requests / acquisition day | 492 | **772** | ≤ 1,000 (self-paced, resumes) |
| Headroom / day under 1,000 | **508** | **228** | n/a (resumes) |
| Interrupted-execution risk | Low — each day is 49 % of the bucket | Low–moderate — each day is 77 % of the bucket | Low, if G1 fixed; **high if not** (a mid-run 429 discards the run) |
| Resume behavior | Within a day: yes. Across an aborted day: **no** (G1) | Same as A | Across an aborted run: **yes** (that is the fix) |
| Publication safety | Same for all: validate → backup → atomic swap → `skipped_duplicate` on rerun | Same | Same |
| Rollback | Automatic pre-publish backup + `restore` | Same | Same |
| Required code change | **None** | **None** (`--batch-years` already exists) | `runner.run_sync`: persist completed batches before returning on `RateLimited`; tests; review |
| Preserves the 4 Sepatin rows | Yes (backed up, re-acquired) | Yes | Yes |
| New dependency / architecture | None | None | None |

All three reuse **only** the existing official WorldPop endpoints and the
existing `planner` / `CompletionIndex` / `client` / `population` code. None
introduces a database, a second provider, or a scheduler.

---

## 2. Why G1 forces a scheduled day (not a single long run)

`runner.run_sync` (`runner.py:198-202`) returns on `RateLimited` **before**
`_persist_new_batches` (`runner.py:239`). A run that exceeds the daily bucket
persists **zero** completed batches; next day re-requests them. The full
`batch_years=1` six-year plan is 2,937 requests — three buckets' worth — so it can
never complete in one anonymous process. The only safe way to accumulate the
whole plan without a code change is to run **scopes that each finish under 1,000
requests in one process** and let `_persist_new_batches` write the index.

Key enabling fact (verified offline this phase): **plan batch ids are stable
across scopes.**
- 1-year scopes: the 489 ids of `years=(2020)` are all 489/489 present in the
  2,934 ids of `years=(2020…2025)`.
- 2-year scopes at `batch_years=2`: each pair's 763 ids are all 763/763 present
  in the 2,289 ids of the six-year plan.

So a scoped **dry run** (`--dry-run`, which executes, records the index, and does
not publish — `_persist_new_batches` runs before the `publish` gate at
`runner.py:274`) pre-populates the index, and the final publish run skips every
covered batch.

---

## 3. Recommendation: **Option B** (2-year day scopes at `batch_years=2`)

Use the existing `--batch-years` flag. Three dry-run days, each covering a
two-year pair at `batch_years=2`, then one publish run over all six years at
`batch_years=2`. No code change.

| Day | `--years` | `--batch-years` | `/batch` | fallback POSTs | catalogue | **Total** | Headroom |
|---|---|---|---|---|---|---|---|
| 1 | 2020 2021 | 2 | 763 | 8 | 1 | **772** | 228 |
| 2 | 2022 2023 | 2 | 763 | 8 | 1 | **772** | 228 |
| 3 | 2024 2025 | 2 | 763 | 8 | 1 | **772** | 228 |
| 4 (publish) | 2020 2021 2022 2023 2024 2025 | 2 | 0 (all covered) | 8 | 1 | **9** | 991 |

**Total 2,325 requests over 4 days.** Days 1–3 are `--dry-run`; day 4 publishes
491,472 rows once.

- **Fallback accounting.** At `batch_years=2`, four desa are isolated — Sepatin
  (`ID6403120001`, 68,824 vertices) plus three whose area exceeds the two-year
  pixel budget (`>3,356 km²`). Each is `/population` with **2** whole-part chunk
  POSTs ⇒ 8 POSTs per day. The fallback id is scope-specific
  (`wpop-pop-…` over 2 years vs 6 years), so the publish run re-acquires all four
  (8 POSTs) rather than skipping them — already counted in day 4's 9.
- **Why not `batch_years=1` two-year days** (Phase 2E "Schedule B"): that is
  981/day with only **19** headroom, which one unbudgeted `422` split can
  overrun and, by G1, discard the whole day. `batch_years=2` packs the same two
  years into 763 batches (pixel budget) for 772/day and **228** headroom.
- **Why not three-year days at `batch_years=3`**: 1,085/day — **over** the
  bucket. Rejected.

### 3.1 If maximum headroom is preferred over speed: **Option A**

Six dry-run days at `batch_years=1` (492/day, 508 headroom) + a publish run
(3 requests) = 2,955 over 7 days. Identical code path, only more days. Choose A
if the operator wants each day to use under half the bucket and is willing to
spend three more days. **Both A and B are correct and safe; B is 21 % cheaper and
3 days shorter with 228 headroom.**

### 3.2 Option C is available but not necessary

Fixing G1 (persist completed batches on `RateLimited`) would allow a **single
unscheduled 3-day acquisition** without per-day scoping. It is the right change
before any **unattended** run. It is **not required** for a supervised A/B
execution, and this phase does not make it (code changes are out of scope).

---

## 4. Exact proposed acquisition sequence (Option B)

All commands from `backend/`. `run` has no `--release`; each live run spends one
`GET /v3/catalog` (counted above). Store root defaults to
`backend/integration_store` — do not override it.

```bash
# 0. Pre-flight (offline, free, no network)
python -m integration.worldpop.plan_cli status \
    --years 2020 2021 2022 2023 2024 2025 --batch-years 2 --release R2025A_100m
#   expect recorded=0, matching=0 on a fresh index (index absent today)
python -m integration.cli backups --dataset fact_population
#   expect: no backups yet; the pre-acquisition SHA is bfd4073a…e34cdb

# 1. Dry-run day 1 — 2020–2021, publish disabled, index written
python -m integration.worldpop.plan_cli run \
    --years 2020 2021 --batch-years 2 --dry-run --confirm-network \
    --actor phase2f-day1-2020-2021

# 2. Dry-run day 2 — 2022–2023   (next UTC day after reset, ≥8 h before next reset)
python -m integration.worldpop.plan_cli run \
    --years 2022 2023 --batch-years 2 --dry-run --confirm-network \
    --actor phase2f-day2-2022-2023

# 3. Dry-run day 3 — 2024–2025
python -m integration.worldpop.plan_cli run \
    --years 2024 2025 --batch-years 2 --dry-run --confirm-network \
    --actor phase2f-day3-2024-2025
# 4. Verify the index covers the whole plan before publishing (offline, free)
python -m integration.worldpop.plan_cli status \
    --years 2020 2021 2022 2023 2024 2025 --batch-years 2 --release R2025A_100m
#   expect: recorded ≈ 2292, matching = 2289, pending_batches = 4 (6-year fallbacks)

# 5. Single publication run — all six years, publishes once
python -m integration.worldpop.plan_cli run \
    --years 2020 2021 2022 2023 2024 2025 --batch-years 2 --confirm-network \
    --actor phase2f-publish
#   expect: status "planned", ingest.rows = 491472, execution.fallbacks = 4
```

Expected final outcome: `"status": "published"`, `execution.fallbacks` = 4,
`ingest.rows` = 491,472 (a `null` year yields a `missing` entry, not a `0`),
`meta.batch_id` begins `wpop-sync-`.

### 4.1 Timing

Start each day at **07:05 Asia/Jakarta** (00:05 UTC), immediately after the
`T00:00:00Z` reset, and stop well before the next reset. The client has **no
proactive pacer** (gap G2): it never reads `x-ratelimit-remaining` before
dispatch. On the first response of each day, read `x-ratelimit-limit`; if it is
not `1000`, **abort the day** and revise this plan — do not probe separately.

### 4.2 Abort conditions (stop the day, do not retry same UTC day)

| Outcome | Meaning | Action |
|---|---|---|
| `rate_limited` | bucket spent / unclassifiable 429 | Day void; resume the same scope next UTC day (G1 discards the day's work) |
| `refused` with `provenance:` | response release contradicts catalogue | Halt the whole campaign |
| `refused` with coverage / blocker text | incomplete coverage, nothing published | Halt; the text names the codes |
| `failed`/`refused` naming a fallback desa | Sepatin or an area-overflow desa not acquired | Halt; never substitute a value |

---

## 5. Preservation and rollback safeguards

### 5.1 The four existing Sepatin rows

`published/fact_population.json` currently holds 4 rows (`ID6403120001`,
2020–2023; SHA-256 `bfd4073a…e34cdb`). The national publish **replaces the whole
document**; it does **not** read those rows as input. Preservation is therefore
by **backup**, and the values are preserved **by re-acquisition**:

- `store.publish_batch` → `_backup_document` copies the current document to
  `backups/fact_population/20261126T210347-fda7df.json` (+ `.sha256` sidecar)
  **before** the atomic swap. After the first successful national publish the
  pre-acquisition document is recoverable.
- Sepatin is re-acquired for 2020–2025 through the same `/population` path at the
  same release and geometry hash, so the estimates are unchanged; only
  `request_id` / `response_sha256` / `retrieved_at_utc` differ (fresh responses).

Nothing is lost. Verify the backup exists **before** the publish day:

```bash
python -m integration.cli backups --dataset fact_population   # after day 1 dry-run
```

### 5.2 Rollback (available after publication)

```bash
python -m integration.cli backups  --dataset fact_population
python -m integration.cli restore  --dataset fact_population \
    --label 20261126T210347-fda7df --actor phase2f-rollback
```

`restore` verifies the `.sha256` sidecar, backs up the currently published
document as `pre_restore_<batch_id>.json`, then atomically replaces. Rollback
before publication is unnecessary: nothing was overwritten.

### 5.3 Index and boundaries

- Index lives at `backend/integration_store.worldpop/` (sibling of the store,
  outside protected trees). It does **not** exist today; the first live run
  creates it. **Back it up after each day** —
  `cp -r backend/integration_store.worldpop backend/integration_store.worldpop.bak-dayN`.
- Freeze the boundary parquet. Re-planning with different geometry changes every
  hash and invalidates the index.
- Never delete `integration_store/registry/desa_index.json` or
  `integration_store/audit/sync_run.jsonl`.

### 5.4 Post-publication verification (mandatory; no code does it)

```bash
cd backend
python - <<'EOF'
import json
d = json.load(open("integration_store/published/fact_population.json", encoding="utf-8"))
rows = d["rows"]; meta = d["meta"]
assert meta["batch_id"].startswith("wpop-sync-"), meta["batch_id"]
assert meta["rows"] == len(rows), (meta["rows"], len(rows))
print("published", meta["batch_id"], meta["rows"], "rows; missing =", meta["provenance"].get("missing"))
EOF
```

There is no read-back validation inside `publish_batch` (gap G4); this step is the
operator's responsibility.

---

## 6. Why the six-day schedule of Phase 2E is not the minimum

Phase 2E's Schedule A (seven invocations at `batch_years=1`) is **correct** and
remains the conservative fallback (Option A). It is not **minimal**: the same
safety margin can be had in four invocations at `batch_years=2` because:
- the pixel budget, not the batch count, is what splits a day (772 < 1,000);
- plan ids are stable across year scopes (verified), so two-year dry runs feed the
  six-year publish exactly as one-year dry runs do;
- the only added cost is 3 extra fallback desa per two-year day (8 POSTs), which
  is more than offset by 215 fewer `/batch` requests per day.

The Phase 2E "three-day / 981-per-day" schedule stays rejected: 19 headroom is not
enough to survive a single unbudgeted `422` split at national scale, and by G1 an
overrun discards the day.

---

## 7. A single source of truth for the decision

| Question | Answer |
|---|---|
| Does the existing implementation suffice? | Yes — no code change needed |
| Recommended option | **B**: 3 dry-run days of 2-year scope at `--batch-years 2`, then one 6-year publish |
| Total requests | 2,325 |
| Acquisition days | 4 |
| Per-day headroom | 228 |
| Risk of interrupted execution discarding work | Present (G1) but bounded: a day that stays under the bucket is persisted; 772/day leaves 228 spare |
| Sepatin rows preserved | Yes — backed up; values re-acquired identically |
| Rollback | Automatic post-publish backup + `restore` |
| Code changes | None |

**Stop here. No acquisition is authorized by this document.** Execution requires a
new, explicit instruction.
