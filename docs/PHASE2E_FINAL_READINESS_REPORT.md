# Phase 2E — Final Readiness Report

Status: **ready to execute under a supervised multi-day plan. Not authorized to
execute.** No acquisition was performed. This report is the last Phase 2E
artifact; the national run requires a separate explicit authorization.

Evidence base: `docs/PHASE2E_QUOTA_VERIFICATION.md` (quota),
`docs/PHASE2E_ACQUISITION_EXECUTION_PLAN.md` (schedule and commands),
`docs/PHASE2D_RESUME_IDEMPOTENCY_AUDIT.md` (resume invariants, 18 passing tests),
and a direct read of `backend/integration/worldpop/{runner,client,planner,plan_cli}.py`
and `backend/integration/store.py` for this report. All plan arithmetic was
re-derived offline; no HTTP request was issued.

## 1. Verdict

| Dimension | Verdict | Basis |
| Quota sufficient | **Yes, for a 6-day plan** | 492 req/day vs 1,000/day; an unscoped 2,937-request run exceeds it |
| Scope frozen | **Yes** | release/years/boundary/join key fixed; replanning reproduces identical counts |
| One-day execution | **No** | 2,937 > 1,000/day at anonymous tier; no key exists |
| Three-day execution | **Arithmetically yes, unsafe** | 981 req/day leaves 19 spare; an overrun discards the day (§2.1 of plan) |
| Resume correctness | **Yes within a run** | `CompletionIndex.matching` + `ingest_result_covers` |
| Resume across an aborted day | **No — hard gap** | `RateLimited` returns before `_persist_new_batches` |
| Publish atomicity | **Yes** | `RunLock` → `_backup_document` → `_atomic_write` |
| Publish completeness gate | **Yes** | `assert_exact_coverage` → `_unaccounted_isolated` → `_blockers` → `_assert_unique_rows` |
| Post-publish read-back | **No — operator step required** | no code path re-reads the published file |
| Duplicate keys | **Impossible by construction** | deterministic `batch_id` per `(features, years, release)`; primary key asserted unique |
| Pre-acquisition rollback | **Not available** | `backups/fact_population/` is empty; nothing is overwritten until publish |
| Disk | **Sufficient** | ≈ 900 MB peak, 69 GB free |

## 2. What is verified, and how

### 2.1 Coverage

- 81,912 desa in the boundary; the plan requests all of them.
- 81,911 fit `/v3/batch` at one year per request; **one** does not:
  `ID6403120001` (Sepatin), 68,824 vertices.
- Sepatin is the single `plan.isolated` entry and the single `plan.fallbacks`
  entry. Its geometry hash in the plan
  (`6e3d7d0ec2ba7137fc9707328cdf9bbb642a0bb616ee86a960141ea06e4ab9ab`) **equals**
  its hash in the frozen boundary — the fallback is planned against the same
  geometry the batch path would have used.
- Fallback cost is 2 chunk POSTs for 6 years (geometry-driven, not year-driven).
- `assert_exact_coverage` runs over `requested_codes × plan.years` before anything
  is staged; a single unaccounted `(code, year)` refuses publication.

### 2.2 Unique keys

- Every plan carries 1 year per batch, so two batches cannot contribute the same
  `(adm4, year)`.
- `_assemble` reads rows only from batches `matching(plan)`. Batch identity is
  content-derived and **verified stable across scopes**: the 489 batch ids of the
  2020-only plan are a strict subset of the 6-year plan's 2,934 ids
  (`one ⊂ six`, checked offline). A year-scoped day therefore contributes to the
  6-year publish without a re-request. The fallback id is *not* stable
  (`wpop-pop-83be817c…` for 2020 vs `wpop-pop-82072447…` for 2020–2025), which is
  exactly why the publish run re-fetches Sepatin (2 POSTs).
- Primary key is `(admin_code, source, year)` — `(ADM4_PCODE, "worldpop", year)`
  — asserted by `_assert_unique_rows`; a duplicate raises `IdentityError` and
  nothing publishes.
- The four existing Sepatin rows are **not imported**. No code path reads
  `published/fact_population.json` as ingestion input — it is read only by
  `_load_cached_release` (release identity) and `_conflicting_keys` (accounting).
  Sepatin is re-acquired for all six years.

### 2.3 Missing values

A `null` population produces one `MissingValue(adm4, year, reason)` and **no
row** — never a `0`. Missing entries are persisted in
`integration_store.worldpop/missing/<batch_id>.jsonl` and counted in
`meta.provenance.missing` of the published document (`_publish_once` folds
`len(assembled.missing)` into the provenance block). A missing year does not
block publication; an *absent accounting* does.

### 2.4 Provenance

- Document level: `document_provenance` records `catalog_endpoint`, `endpoint`,
  `acquisition endpoints`, `catalogue_sha256`, `catalogue_retrieved_at_utc`,
  `release`, `resolution_m`, licence and DOI.
- Row level (required, validated): `release`, `retrieved_at_utc`, `endpoint`,
  `response_sha256`, `geometry_sha256`, `boundary_vintage`,
  `population_status ∈ {estimated}`.
- `identity.IdentityError` on any response whose release contradicts the
  catalogue → `status="refused"`, nothing published.
- `assert_publishable_release` blocks publication if the release block is
  incomplete. Observed live already: the current published document carries a
  complete provenance block from a real `/v3/batch` + `/v3/population` acquisition.

### 2.5 Atomicity and idempotency

`_publish_once` → `store.publish_batch` →:

1. `RunLock` (duplicate-run prevention),
2. `_same_payload` → `skipped_duplicate` on an identical payload,
3. `_backup_document` (old document + `.sha256` sidecar),
4. `_write_published` → `_atomic_write` (temp → fsync → `os.replace` → dir fsync).

A crash before `os.replace` leaves the old document intact. A crash after leaves
the new one complete. There is no partial published state.

## 3. Gaps that constrain execution

| # | Gap | Severity | Effect on this plan |
|---|---|---|---|
| G1 | **`RateLimited` mid-run discards the run's completed batches.** `run_sync` returns at `runner.py:199-202` before `_persist_new_batches` (line 239). | High | A day that exceeds the bucket loses that day's work. Drives the ≤ 492/day schedule. |
| G2 | **No proactive quota pacer.** `_post_guarded` enforces only the in-process concurrency lock; the client never reads `x-ratelimit-remaining` before dispatch. | Medium | The operator must trust the day's budget, not the client. |
| G3 | **Concurrency fixed at 3.** `WorldPopClient.concurrency` defaults to 3, no CLI flag changes it; `ThreadPoolExecutor(max_workers=3)`. | Low | 60/min binds before concurrency does: a 492-request day takes ≥ 8.2 min of paced wire time. No risk. |
| G4 | **No read-back validation after `_atomic_write`.** | Medium | §7.4 of the plan is a mandatory manual step. |
| G5 | **Completion index does not exist** (`backend/integration_store.worldpop/` absent). | Low | Created by the first run; must be backed up after each day. |
| G6 | **No backup exists yet** (`backups/fact_population/` is empty), so `restore` fails today with `no backups available` (audit log `459bcf77…`). | Medium | Pre-publication rollback is by *not* publishing. Post-publication rollback becomes available automatically. Current published SHA-256 recorded: `bfd4073a…e34cdb`. |
| G7 | **`run` has no `--release` flag**, so every invocation spends 1 `GET /v3/catalog`. | Low | 1 request/day, budgeted. |
| G8 | **A 429 without usable headers** classifies as `kind="unknown"` → bounded exponential retries → a run-ending `RateLimited`. Same consequence as G1. | Medium | Same mitigation. |
| G9 | **`--dry-run` days that hit the cap still discard their work** — the discard happens before the `publish` check. | Medium | Days must be sized correctly; a partially-completed dry-run day is not resumable. |

None of these is a correctness defect in the published artifact. G1, G2, G8 and G9
are all the same operational rule: **never exceed the daily budget inside one
process.**

## 4. Required pre-run hardening (recommended, not performed)

Ordered by risk removed per line changed:

1. **Persist completed batches on `RateLimited`** — move `_persist_new_batches`
   into the `except RateLimited` path (or wrap `Executor.run` so partial
   `ExecutionResult`s are returned rather than dropped). Removes G1/G9; makes the
   3-day plan safe and multi-day resume real.
2. **Read `x-ratelimit-remaining` before dispatch** and stop cleanly at a
   low-water mark. Removes G2.
3. **Read back the published file and compare `payload_sha256` / row count**
   inside `publish_batch`. Removes G4.

None is a prerequisite for the 6-day supervised plan, which stays under the cap by
construction. All three should be done before any *unattended* run.

## 5. Authorization boundary

Not done and not permitted without a new instruction:

- no live WorldPop request, no quota probe;
- no national ingestion, no store write, no staging/publication;
- no scheduler/cron, no Git staging/commit/push;
- no model, frontend, scoring or training change.

## 6. Verdict

Proceed to automation only after G1 is fixed. Proceed to the national run now, if
authorized, with **Schedule A (6 dry-run days + 1 publish run)** and the operator
present for each day. Do not attempt the acquisition in one or three days.

## 7. Verified closed item

Cross-run batch-id stability, the one inference in earlier drafts, is now verified
offline: `plan_batches(years=(2020,))` produces 489 ids, all of which appear among
the 2,934 ids of `plan_batches(years=(2020…2025))`. Consequence: after six
single-year dry-run days, the publish run re-requests only the 6-year fallback
(2 POSTs) plus 1 catalogue GET — 3 requests — and publishes 491,472 rows.

Confirm the same fact on the live index before day 1 with the free, offline
`plan_cli status`; `completed_batches` must read `2934` and `pending_batches` `1`
(the 6-year fallback id).
