# Phase 2K — Implementation Report

Offline preflight for the national WorldPop acquisition (81,912 villages × 6
years = 491,472 keys, release `R2025A_100m`, boundary
`backend/data/batas_desa/IDN_Final_WGS84.parquet`, key `ADM4_PCODE`).

**No live WorldPop request. No quota probe. No national acquisition. No
staging/publication to `backend/integration_store/`. No external download. No
scheduler activation. No git command.**

---

## 1. Verdict

> **READY WITH EXPLICIT LIMITATIONS**

The planner, runner, publication store and ledger are proven offline to handle
the exact national key product (491,472 keys, 2,934 `/batch` batches, 2,937 HTTP
requests), with the real Sepatin publication left byte-identical. Three limits
are explicit rather than cleared:

1. **Live quota is unprobed** (BLOCKED by constraint). The daily tier is a plan
   input, not a measured fact; the first live year pass must confirm the 429
   boundary.
2. **Legacy published document** predates the three-hash contract and must be
   republished under authorization (`PHASE2K_NEXT_STEPS.md` §1).
3. **No settlement/independent validation set**, so no cross-source accuracy
   claim is made.

One real defect was found at national scale and fixed in `backend/` (§8).

## 2. Readiness matrix

| Area | Question | Evidence | Verdict |
|---|---|---|---|
| Planner | Does the plan cover all 491,472 keys with no exclusion? | B1: planned ∪ isolated = 491,472; `n_excluded 0`; violations `[]` | **READY** |
| Planner | Deterministic? | B1: re-plan → identical batch ids | **READY** |
| Planner | Limits respected? | B1: max body 1,652,456 < 2,000,000; vertices within cap; only the by-design fallback exceeds `/batch` vertex cap | **READY** |
| Boundary | 81,912 unique ADM4, no orphans? | B1: 81,912 = 81,912, 0 duplicate, 0 not-in-registry, 0 not-in-boundary | **READY** |
| Runner | Normal run publishes? | B2-A: `published`, 6 rows, coverage `complete` | **READY** |
| Runner | Crash + resume safe? | B2-B: 0 duplicate rows after resume; 12 rows | **READY** |
| Runner | 429 stops cleanly and resumes? | B2-C + §8 defect: stops after the in-flight window; 8 rows after resume; no premature acquisition | **READY (after fix)** |
| Runner | Partial failure refuses? | B2-D: `refused`, nothing published | **READY** |
| Runner | Idempotent re-run? | B2-E: 0 requests, document sha unchanged | **READY** |
| Publication | Real store untouched? | B3-F: three hashes identical, `writes_performed false` | **READY** |
| Publication | Three recomputable hashes? | B3-G: payload/document/staged/file all match `run.details` | **READY** |
| Publication | Backup verified + named in audit? | B3-G: sidecar matches, `_backup_integrity` intact, audit names file sha | **READY** |
| Publication | Refusal leaves bytes identical? | B3-H: sha and bytes unchanged after 2 refusals | **READY** |
| Publication | Restore retains history? | B3-H: `pre_restore_gen2-synthetic.json` created; corrupt backup refused | **READY** |
| Publication | Live document matches current hash contract? | B3-F §1.1: no `document_sha256`/`staged_payload_sha256`/`coverage`; `payload_sha256` = staged digest | **LIMITATION** |
| Completeness | Status arithmetic reconciles to 491,472? | B4: sum 491,472; 8 statuses; `complete` vs `acquired_complete` distinct | **READY** |
| Completeness | Real national ledger scope written? | B6: real planner + real ledger via `run_sync` → 491,472 `planned`, `status rate_limited`, `published {}` | **READY** |
| Quota | Request envelope known? | B5: 2,937 HTTP requests; 2,934 `/batch` + 2 + 1 | **READY** |
| Quota | Real quota confirmed? | never probed (out of scope) | **LIMITATION** |
| Schedule | Staged schedule derived, fits 1,000/day? | B5: 7 days, max 490/day; per-year runs keep each publish inside one day | **READY** |
| Schedule | Scheduler inert? | B5: disabled, no handlers, probe `dry_run` | **READY** |
| Settlement data | Independent validation set? | not obtained | **LIMITATION** |

## 3. Harness and probe results

| Run | Command | Result |
|---|---|---|
| B1–B5 scenarios | `python scratch/phase2k/b2_b5.py` | exit `0`, 66.07 s, 10/10 `[ok]` |
| 429 stop probe (pre-fix) | `python scratch/phase2k/probe_rate_limit_stop.py` | **defect**: 2,934 POSTs in 268.9 s after a 429 on request 1 |
| 429 stop probe (post-fix) | same | stops within the in-flight window |
| National ledger scope | `python scratch/phase2k/b6_national_ledger_scope.py` | `rate_limited`, 2,934 batches, 491,472 `planned`, `published {}` |
| Backend suite | `cd backend && python -m unittest discover -s tests -q` | **293 tests OK, 100.2 s** (final re-run after the doc edits) |

```
[ok] A_normal                   [ok] F_real_store_read_only
[ok] B_process_interruption     [ok] G_publish_backup_hashes
[ok] C_rate_limit_429           [ok] H_failed_publish_and_restore
[ok] D_partial_batch_failure    [ok] I_ledger_491472
[ok] E_duplicate_run            [ok] J_quota_schedule
```

## 4. Files

### 4.1 Backend code changed (defect fix only)

| File | Change | Current SHA-256 |
|---|---|---|
| `backend/integration/worldpop/client.py` | on `RateLimited` (daily, or retries exhausted) every not-yet-started future is cancelled; already-dispatched in-flight requests still resolve and reach `on_resolved` | `724319055ab7548fd1340eb21880a10a9f71b0cea2f755c66479c5f7f0fb565f` |
| `backend/tests/test_phase2b_c3_c4.py` | real WKB payloads via `shapely.wkb.dumps`; tight post-call request-count assertions | `2c4191e182c3247fb0d607135f301252af4734ecbab17b7300a69ea0fbc49e15` |

Pre-change digests are not recoverable offline: no snapshot was taken before the
edit and `git` was off-limits this phase.

### 4.2 Harness and artifacts

| File | Lines / bytes | SHA-256 |
|---|---|---|
| `scratch/phase2k/b1_national_plan.py` | 273 | `f7caee1084c4722c97b57c94204c7088981950ced2049b025974cf5b010eac6f` |
| `scratch/phase2k/b1_summary.json` | — | `e3013d40b38f02dbe72d723d9f31e3a0321c339b1247276ed9f4354545df5dc9` |
| `scratch/phase2k/b2_b5.py` | 1,254 | `0b87018fc842009a249271edd5e9596a2c9b4935e1ca455dada10854b74a7697` |
| `scratch/phase2k/b2_b5_results.json` | 14,612 | `10f3b6083565d54da789708bc19660b635f879de467db7f29e0902b9fcde7e9d` |
| `scratch/phase2k/b2_b5_stdout.txt` | 14,872 | `f16abc77d6c82a03df1dd3b5f15d084da04bf834f91c2eb58acdd07cfe86b4cb` |
| `scratch/phase2k/b6_national_ledger_scope.py` | — | `840a250ddc000c286903d306a4cfccab331274690c9c051fd63958e61a3ab6a6` |
| `scratch/phase2k/probe_rate_limit_stop.py` | — | `9a9b63cbf24fede8e26841b1c7970efe7e9f055f90372d79ead869a92806b0aa` |

Documents in this phase: `PHASE2K_NATIONAL_PLANNER_AUDIT.md`,
`PHASE2K_RUNNER_RECOVERY_AUDIT.md`, `PHASE2K_PUBLICATION_PREFLIGHT.md`,
`PHASE2K_DATA_COMPLETENESS_AUDIT.md`, `PHASE2K_QUOTA_SCHEDULING_PLAN.md`,
`PHASE2K_IMPLEMENTATION_REPORT.md`, `PHASE2K_NEXT_STEPS.md`.

Deleted harness leftovers: `scratch/phase2k/rows_raw.txt`, `t.txt`, `_dbg_g.py`,
`b6_national_execution.py`.

## 5. Real store — before vs after

| Artifact | SHA-256 before | SHA-256 after | Status |
|---|---|---|---|
| `published/fact_population.json` | `bfd4073a…34cdb` | `bfd4073a…34cdb` | **identical** |
| `staging/fact_population/20261126T210347-fda7df/rows.jsonl` | `cf3c6472…64c5a` | `cf3c6472…64c5a` | **identical** |
| `registry/desa_index.json` | `4557efc7…0e6cb` | `4557efc7…0e6cb` | **identical** |

4 Sepatin rows, years 2020–2023, batch `20261126T210347-fda7df` — unchanged.

## 6. Functions inspected

- `integration/worldpop/planner.py`: `plan_batches`, `Limits`, `MIN_PART_SIZE`,
  `SERVER_PIXEL_CAP`, `CLIENT_PIXEL_BUDGET`, `MAX_*`.
- `integration/worldpop/boundary.py`: `load_features`, `boundary_vintage_of`,
  `geometry_object`, `features_by_code`, `PCODE_RE`.
- `integration/worldpop/population.py`: `examine`, `plan_budget_chunks`,
  `plan_requests`, `request_metrics`, `budget_reasons`, budget/geometry errors.
- `integration/worldpop/runner.py`: `run_sync`, `_record_ledger`,
  `FallbackExecutor`, `_failure_status`, `_fallback_failure`.
- `integration/worldpop/client.py`: `WorldPopClient`, `HttpTransport`,
  `BatchResponse`, `Split`, `Isolated`, `Failed`, `YearCoverageError`.
- `integration/worldpop/ledger.py`: `StatusLedger.*`, `national_keys`,
  `STATUSES`, `ACQUIRED_STATUSES`, `TERMINAL_STATUSES`, `status_for`.
- `integration/worldpop/ingest.py`: `assemble`, `assert_exact_coverage`,
  `rows_for_response`.
- `integration/store.py`: `publish_batch`, `_write_published`,
  `_verify_published`, `_backup_document`, `_backup_integrity`,
  `_restore_previous`, `_coverage_verdict`, `_conflicting_keys`, `_same_payload`,
  `restore`, `list_backups`, `document_hash`, `canonical_document_bytes`,
  `_canonical_hash`, `UNRESOLVED_STATUSES`.
- `integration/validation.py`: `validate_rows`, `ValidationResult`, `RowError`,
  `_pick_level`, `check_geography`, `normalize_admin_code`.
- `integration/scheduler.py`: `JOBS`, `describe`, `run_job`, `is_enabled`,
  `job_enabled`, `register_handler`, `_HANDLERS`.
- `integration/registry.py`: `DesaRegistry`.
- `integration/paths.py`: `StorePaths`, protected trees.

## 7. Findings and corrections made in this phase

1. **B1 quadratic hang** — feature lookup per batch was O(n²); replaced with a
   dict map. Plan time 24.1 s (was >hours). Harness-only change.
2. **Legacy published document** — re-measured the Phase 2J §7.1 finding: the
   live document predates the three-hash contract (`payload_sha256` is the
   staged digest; `document_sha256`, `staged_payload_sha256`, `coverage` absent).
   Not corruption; not repairable read-only.
3. **First publication creates no backup** — `publish_batch` backs up only an
   existing document, so `backups/` is empty and the store's single `restore`
   audit record is a failure. Scenario H was corrected to publish twice before
   restoring instead of assuming a backup exists.
4. **Harness expectation corrections** (all measured, not assumed): resolved
   ledger has no `planned` key; `acquired` = 491,472 − 4 (zero/NoData are
   acquired); `UNRESOLVED_STATUSES` lives in `integration.store`; the planner
   emits one fallback *batch* that splits into two `/population` *requests*;
   `Registry` length is `len(registry)`, not `registry.records`.
5. **Merged-row re-validation** — a national publication must re-add `adm4` from
   `admin_code` (validation drops the former), otherwise every previously
   published row fails the geography field requirement.
6. **429 did not stop the queued plan (real defect, fixed)** — before the fix a
   429 on request 1 still issued 2,934 POSTs in 268.9 s: the pool kept
   submitting queued work after the limit signal.
   Fix in `client.py::{Executor.run,_recurse}`: a
   `RateLimited` raised by any future cancels every not-yet-started future and
   re-raises, while already-dispatched requests still resolve and reach
   `on_resolved`. `test_phase2b_c3_c4.py` was corrected to build real WKB
   (`shapely.wkb.dumps`, the old fake bytes raised `GEOSException`) and to assert
   the post-stop request count tightly. Details:
   `PHASE2K_RUNNER_RECOVERY_AUDIT.md` §8–§9.

## 8. Remaining risks

| Risk | Direction | Mitigation |
|---|---|---|
| Quota tier is assumed (1,000/day anonymous), not measured | could force 18 days if retries are quota-charged | probe after the first live year pass; retries are bounded at 5 |
| Stopping on 429 burns the already-served requests | a stop late in a day leaves that day partly spent | run one year per day; publish only at the end of a completed pass |
| Request serialization is host-dependent (≈180.8 s serial for 2,934 bodies) | slower/older host lengthens the pass | per-year runs bound each run |
| Residual `geometry_failure`/`invalid_response` rates unknown | a live run may refuse publication on unresolved keys | operator reclassification to `nodata` path proven in `PHASE2K_DATA_COMPLETENESS_AUDIT.md` §4 |
| Legacy published document fails the current hash contract | `verify` mismatch on the first national republish | authorized republish (condition 2) |
| No 200-path national run was executed | only the 429 stop and small synthetic publishes are proven end-to-end at scale | first live year pass is the acceptance test |

## 9. Authorization

None of the conditions in `PHASE2K_NEXT_STEPS.md` §1 can be cleared without an
explicit instruction to spend WorldPop quota. This phase stops before that
boundary.
