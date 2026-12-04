# Phase 2I — National Acquisition Safety Remediation: Implementation Report

Implementation and isolated verification only.

**Not authorised, not performed:** any live WorldPop request, quota probe,
national acquisition, scheduler/cron activation, staging or publication to
`backend/integration_store/`, or git operation. The four published Sepatin rows
are unchanged.

Scope: close the three Phase 2H blockers
(`docs/PHASE2H_FINAL_NATIONAL_READINESS_VERIFICATION.md` §1) so a national run
becomes *possible*, and stop there.

---

## 1. Verdict

| Blocker | Phase 2H status | Phase 2I status | Evidence |
|---|---|---|---|
| **B1** `/population` pixel/body budget and year chunking | BLOCKED | **REMEDIATED** (offline) | `docs/PHASE2I_B1_POPULATION_FALLBACK_REMEDIATION.md`, 15 tests |
| **B2** 491,472-key persistent status ledger | BLOCKED | **REMEDIATED** (offline) | `docs/PHASE2I_B2_PERSISTENT_STATUS_LEDGER.md`, 20 + 4 tests |
| **B3** publication integrity (hash, backup, read-back, coverage gate) | BLOCKED | **REMEDIATED** (offline) | `docs/PHASE2I_B3_PUBLICATION_INTEGRITY.md`, 17 tests |

National acquisition remains **not executed** and **not authorised**.

## 2. Files changed

### Production

| File | Change |
|---|---|
| `backend/integration/worldpop/population.py` | `RequestBudgetError`, `PartialFailureError`, `RequestMetrics`, `_geo_part_cost`, `request_metrics`, `budget_reasons`, `plan_requests`, `plan_budget_chunks`, `combine(parts_disjoint=)`, `assert_single_coverage`, `PopulationClient._post_planned`; `fetch` now plans per client limit and raises `PartialFailureError` with resolved outcomes. |
| `backend/integration/worldpop/ledger.py` | **New.** `StatusLedger` append-only per-key status log (`events.jsonl` + `.lock`), `status_for`, `national_keys`, `TERMINAL_STATUSES`, `ACQUIRED_STATUSES`, `coverage_report` with `complete` / `acquired_complete`. |
| `backend/integration/worldpop/runner.py` | `_record_ledger` (302) called at 249; `_failure_status` (501); `PartialFailureError` handling; `RunOutcome.ledger` populated from `coverage_report`. |
| `backend/integration/store.py` | `_canonical_hash` (50); `payload_sha256` recomputable over normalized rows; `staged_payload_sha256`; `document_sha256`; verified backup + `.sha256` sidecar before atomic replace (`_backup_document`, `_backup_integrity`); read-back verification (`_verify_published`); restore-on-failure (`_restore_previous`); coverage gate emitting `"status": "partial"`. |

### Tests

| File | Change |
|---|---|
| `backend/tests/test_phase2i_b1_population_fallback.py` | **New**, 15 tests: budget boundary, single-year-impossible, year splitting, partial failure, part chunking, limit identity, deterministic planning. |
| `backend/tests/test_phase2i_b2_ledger.py` | **New**, 20 tests: key space, durability/crash recovery, resume, audit history, NoData≠zero, protection, national-scale sum. |
| `backend/tests/test_phase2i_b3_publication.py` | **New**, 17 tests: hash recomputability, backup integrity, read-back restore, coverage gate, duplicate publish, replaced-document retention. |
| `backend/tests/test_phase2d_worldpop_fallback.py` | +`LedgerWiringTest` (4 tests): runner→ledger end-to-end. |
| `backend/tests/test_phase2a.py` | Contract updated for B3 hash semantics (`_canonical_hash`, `staged_payload_sha256`, recomputed `payload_sha256`, `document_sha256`). |

## 3. Test results

Run from `backend/tests`, `python -m unittest <module>`:

| Suite | Tests | Result |
|---|---|---|
| `test_phase2a` | 29 | OK |
| `test_phase2b_c1_c2` | 54 | OK |
| `test_phase2b_c3_c4` | 40 | OK |
| `test_phase2b_c5_c6` | 12 | OK |
| `test_phase2b_c8` | 20 | OK |
| `test_phase2c_hardening` | 12 | OK |
| `test_phase2c_worldpop_population` | 32 | OK |
| `test_phase2d_worldpop_fallback` | 22 | OK |
| `test_phase2i_b1_population_fallback` | 15 | OK |
| `test_phase2i_b2_ledger` | 20 | OK |
| `test_phase2i_b3_publication` | 17 | OK |
| **Total** | **273** | **0 failures, 0 errors, 0 skips** |

Source backlog run as two batches, both green:

- `test_phase2a test_phase2b_c1_c2 test_phase2b_c3_c4 test_phase2b_c5_c6
  test_phase2b_c8 test_phase2c_hardening test_phase2c_worldpop_population` →
  `Ran 199 tests … OK`.
- `test_phase2d_worldpop_fallback test_phase2i_b1_population_fallback` →
  `Ran 37 tests … OK`.
- `test_phase2i_b2_ledger test_phase2i_b3_publication` → `Ran 37 tests … OK`.

## 4. Invariants preserved

- **Sepatin chunking**: `plan_budget_chunks` still uses
  `plan_part_chunks`/`examine`, so the 28-part disjoint split, the
  `parts_disjoint` sum and `assert_single_coverage` are intact
  (`test_phase2c_worldpop_population`, `ChunkedCoverageTest`).
- **NoData ≠ zero**: `status_for(None) == "nodata"`; missing values never enter a
  row (`test_phase2d_worldpop_fallback.MissingValueTest`,
  `NoDataNeverZeroTest`).
- **Publication is all-or-nothing per desa**: a `PartialFailureError` publishes
  no rows; its years are ledgered individually
  (`test_failed_fallback_records_failed_status`).
- **Provenance**: WorldPop R2025A source block, `ADM4_PCODE` join and
  `source`-separated rows unchanged; `check_provenance` still runs in read-back.
- **Store protection**: the ledger refuses any path inside `PROTECTED_TREES`;
  `ProtectedStoreTest` proves the store tree hash is unchanged by the suite.

## 5. Deliberately not done

- No live call, no quota probe, no `plan_cli` run against the real API.
- No national run, no scheduler, no cron, no daemon.
- No staging or publication into `backend/integration_store/`.
- No change to CNN/DNN training, weights, inference, or logistics scoring.
- No new population provider.

Continue with `docs/PHASE2I_NEXT_STEPS.md`.
