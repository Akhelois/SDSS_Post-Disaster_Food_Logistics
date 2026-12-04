# Phase 2D — Implementation Report

**Objective:** complete the national WorldPop population acquisition by routing every desa the `/v3/batch` planner isolates through the existing `/v3/population` adapter as a deterministic fallback, inside `runner.run_sync`, and prove the mixed-path dataset covers, resumes, and publishes exactly once with honest provenance.

**Result:** implemented and verified offline. No live WorldPop request was made. No production record was written.

## Deliverables

| Requirement | Where | Evidence |
|---|---|---|
| Fallback planned for each isolated desa | `planner.py`: `Plan.fallbacks`, `fallback_signature`, `_build_fallback`, `_apply_fallbacks` | `PlanRoutingTest` (3 tests); geometry audit |
| Fallback executed with the existing adapter | `runner.py`: `FallbackExecutor` over `PopulationClient` | `ChunkedFallbackTest`, `EndToEndTest` |
| Completion index / resume | `runner.py`: `_persist_fallbacks`; `CompletionIndex.matching` over `batches + fallbacks` | `ResumeTest` (2 tests) |
| Idempotent republish | `runner.py`: `_sync_batch_id` incl. endpoints, deterministic staging | `EndToEndTest.test_publish_is_idempotent_across_reruns` |
| Mixed-path provenance | `runner.py`: `_acquisition_endpoints`, `_publish_once` provenance block | `EndToEndTest` (2 tests) |
| Missing stays missing | `FallbackExecutor._accept`, `MissingValue` ledger | `MissingValueTest` |
| Failure blocks, never partial | `FallbackResult.failed`, `_blockers`, `_unaccounted_isolated` | `FailureTest` (3 tests) |

## Coverage proof (national plan offline)

Boundary `IDN_Final_WGS84.parquet`, `validOn = 2020-04-01`, 81,912 desa, release `R2025A_100m`, year 2025:

| Quantity | Value |
|---|---|
| `/batch` requests | 489 |
| Features via `/batch` | 81,911 |
| Isolated desa | 1 (`ID6403120001`, Sepatin) |
| `/population` fallbacks | 1 |
| Total accounted | 81,912 = 81,911 + 1 |

`assert_exact_coverage` is asserted over `plan.batch_ids()` (batches + fallbacks), so a desa absent from both paths is a refusal, not a gap.

## Test delta

| Suite | Before Phase 2D | After |
|---|---|---|
| `test_phase2c_worldpop_population` | 32 (1 fixture broken) | 32/32 OK |
| `test_phase2d_worldpop_fallback` | — | 18/18 OK |
| `discover -s tests` (all backend) | 199 OK | **217 OK** |

The Phase-2C fixture failure was a genuine test bug: the over-cap geometry was built from **overlapping** circles, which the adapter's `DisjointnessError` correctly rejects. The fix makes the parts disjoint while preserving the 2-chunk / 4-part assertions. The guard was **not** weakened.

## Production data integrity

Real store `backend/integration_store/` — hashes taken before and after the whole Phase 2D effort are identical:

```
c8fe92ab…  audit/sync_run.jsonl
bfd4073a…  published/fact_population.json
4557efc7…  registry/desa_index.json
560a10ab…  staging/fact_population/20261126T210347-fda7df/batch.json
cf3c6472…  staging/fact_population/20261126T210347-fda7df/rows.jsonl
```

The store still holds exactly its prior **4 Sepatin rows** (years 2020–2023), endpoint `https://api.worldpop.org/v3/population`, `derivation=disjoint-part-chunks`, one `request_id` — all from the earlier authorised Sepatin integration, unchanged by Phase 2D. Every Phase 2D test writes to a `TemporaryDirectory`; `ProtectedStoreTest` pins this.

The completion index `<store_root>.worldpop/completed.jsonl` was never deleted or reset. `backend/output/`, `backend/model/`, model weights, and source datasets were not touched.

## Files changed (uncommitted)

- `backend/integration/worldpop/planner.py`
- `backend/integration/worldpop/runner.py`
- `backend/tests/test_phase2c_worldpop_population.py` (fixture fix only)
- `backend/tests/test_phase2d_worldpop_fallback.py` (new, 18 tests)
- `docs/PHASE2D_ISOLATED_GEOMETRY_AUDIT.md`
- `docs/PHASE2D_WORLDPOP_RUNNER_ARCHITECTURE.md`
- `docs/PHASE2D_RESUME_IDEMPOTENCY_AUDIT.md`
- `docs/PHASE2D_IMPLEMENTATION_REPORT.md`
- `docs/PHASE2D_NEXT_STEPS.md`

Nothing staged, committed, or pushed. Pre-existing uncommitted `backend/output/*` changes were left as found.

## Scope explicitly not entered

No live WorldPop calls, no national ingestion into the real store, no scheduler/cron, no service start/stop, no model training or weight changes, no frontend/scoring edits, no DBMS, no schema migration.

## Known limits

- Fallback execution is sequential by design; no fork-safety or concurrent-fallback claim is made.
- The national mixed-path acquisition has not been run against the live API. The readiness of that run is the subject of `PHASE2D_NEXT_STEPS.md`.
