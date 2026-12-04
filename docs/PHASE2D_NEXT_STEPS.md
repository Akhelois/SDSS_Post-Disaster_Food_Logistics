# Phase 2D — Next Steps

Phase 2D is complete and verified offline. The remaining work is operational and requires explicit authorisation; nothing below was executed.

## Ready to run, needs authorisation

### 1. National mixed-path acquisition (live)

cd backend && python -m integration.worldpop.plan_cli run --years 2025 --confirm-network
```

- 489 `/batch` requests + 1 `/population` fallback (`ID6403120001`, 2 chunked requests).
- Preconditions already satisfied: release identity resolved from the catalogue snapshot; boundary `validOn = 2020-04-01`; plan hits no limits.
- **Blocker for use:** the publish path refuses a mixed dataset whose release provenance block is empty. Run with a real catalogue fetch (not a `release="R2025A_100m"` string), or `assert_publishable_release` refuses.
- **Risk:** rate limits. A `RateLimited` stops the run with `status="rate_limited"` and `retry_after_seconds`; resume by rerunning — the completion index skips everything already completed, so no work is redone.
- **Production effect:** on success, the real store gains a national `fact_population` document. This is a deliberate, authorised write, not a test.

### 2. Backfill years for the national dataset

The plan is per-year. The Sepatin record in the real store covers 2020–2023. A national 2025 run and the Sepatin 2020–2023 record are different years of the same source; reconcile the intended year range before publishing so the store does not mix scopes silently. Decide the canonical year window first (e.g. 2020–2025) and plan it in one pass.

## Deferred by design

| Item | Why deferred |
|---|---|
| Concurrent fallback acquisition | Sequential is deterministic and resume-safe; the isolated set is 1 desa, so parallelism buys nothing |
| Schema change for a per-row `path` column | `endpoint` + `derivation` already distinguish the paths; no migration justified |
| Boundary release bump | Current boundary is `2020-04-01`; a new release changes geometry hashes and invalidates matching completion records by design |
| Scheduler / cron | Out of scope; acquisition is an operator command |

## Open questions for the operator

1. **Year window:** is 2025 the only year for the national dataset, or 2020–2025 to match the existing Sepatin rows?
2. **Existing Sepatin record:** keep it and let the national publish supersede via a new whole-dataset `batch_id`, or reconcile into one? (Phase 2D does not delete or overwrite; a new publish supersedes by id.)
3. **Live quota:** confirm the WorldPop quota allows 490 requests before starting the national run.

## Regression guard

Any change to `planner.py`/`runner.py` must keep these green:

```bash
cd backend && python -m unittest tests.test_phase2c_worldpop_population tests.test_phase2d_worldpop_fallback -v
cd backend && python -m unittest discover -s tests   # expect 217
```

Do not modify `batch_signature`: it fixes every recorded `batch_id`, including the Sepatin record in the real store and the completion-index content ids.
