# Phase 2M — Fallback Idempotency (F2) Report

Offline only. Every count below is an observed HTTP *attempt* recorded by a
scripted fake transport — no socket is opened, no probe is sent, no catalogue is
read. Each case builds a throwaway `CompletionIndex` under `tempfile` and drives
the production `FallbackExecutor.run` with the production `_persist_fallbacks`
installed through `on_resolved`, so the tested seam is the shipping one.

Test file: `backend/tests/test_phase2m_fallback.py` — 12 tests, classes
`PerYearCompletionTest`, `IdempotencyTest`, `FailureIsolationTest`,
`CoverageProofTest`, `RecordShapeTest`.

Setup: one isolated desa `ID6403120001`, geometry `a…a`, release
`R2025A_100m`, years 2020–2025, one `/population` part → one request per
attempt.

---

## 1. Before (Phase 2L)

| Run shape | Fallback HTTP requests |
|---|---|
| one run, years 2020–2025 | 2 |
| six per-year runs | **12** — one fallback batch per year, each with its own `fallback_signature`, each costing 2 requests |

Cause: the completion was keyed by the whole multi-year batch id, so a
per-year id never matched a completed all-year id.

---

## 2. After — request counts per scenario

| # | Scenario | Test | Observed requests | Index state |
|---|---|---|---|---|
| 1 | one run, years 2020–2025 | `test_single_all_year_run_issues_one_request_per_part_and_records_each_year` | `calls == [(2020…2025)]` → **1 part** (= 2 HTTP on a chunked desa, unchanged from before) | one record, `years == (2020…2025)`, 6 rows persisted |
| 2 | partial answer (2021 omitted) | `test_partial_response_records_only_the_answered_years` | 1 request | **empty index** — `failed[0].status == "failed"`, `failed_years == [2020, 2021]`, `resolved_years == []` |
| 3 | six per-year runs after one all-year run | `test_per_year_runs_after_one_all_year_run_request_nothing` | `0` per run (6 × `calls == []`) | each run `skipped == 1`, `outcomes == []` |
| 4 | 2020-only run, then all-years run | `test_one_year_run_then_all_year_run_requests_only_the_uncovered_years` | first `[(2020,)]`; second `[(2021…2025)]` | only uncovered years requested |
| 5 | six per-year runs from empty, then all-years | `test_six_per_year_runs_issue_one_request_each_then_none` | 6 total, then `0` | one request per year, no duplication |
| 6 | geometry redrawn after completion | `test_geometry_change_requeues_the_completed_years` | `[(2020…2025)]` — full re-request | a new boundary is a new identity |
| 7 | release changed after completion | `test_release_change_requeues_the_completed_years` | `[(2020…2025)]` | a new catalogue release is a new identity |
| 8 | one desa fails (422), the other succeeds | `test_one_failing_desa_leaves_the_other_completed` | first run 2 requests; retry `[(2020…2025)]` for the failed desa only | exactly one completion record |
| 9 | the only desa fails | `test_failed_fallback_records_no_completion` | 1 request | **empty index**, no rows file — a failure never marks completion |
| 10 | record lists 2021 but persists only 2020's row | `test_listed_year_without_rows_is_not_coverage` | — | `fallback_coverage == ({2020}, set())`; not covered |
| 11 | missing entry for 2020 | `test_missing_entry_counts_as_resolved_but_never_as_a_row` | — | `covered == {2020}`, `missing == {2020}`; `rows_for == []` |
| 12 | record round-trip | `test_record_round_trips_through_the_index` | — | `years`, `release`, `geometry`, `path` preserved |

**Net effect on the per-year schedule:** 12 fallback requests → **0 additional**
after the first all-year run. A cold six-year schedule costs 6 requests instead
of 12.

---

## 3. Coverage rule (why a partial answer claims nothing)

`CompletionIndex.fallback_coverage(batch)` counts a year only when a record for
the same `(adm4, geometry_sha256, release)` lists it in `years` **and** persists
it as either a row or a missing entry. `_fallback_years_cover` unions the same
proof across the desa's history.

Consequences, each pinned by a test:

- a listed year with no row and no missing entry is **not** coverage (scenario
  10) — a torn rows file cannot fake completion;
- a missing entry resolves the year but is **never** turned into a `0` row
  (scenario 11);
- a rejected body resolves nothing (scenario 2) — the adapter raises
  `CoverageError`, `_failure_status` maps it to `missing_response`, and
  `_persist_fallbacks` records no completion.

---

## 4. Failure isolation

`FallbackExecutor.run` catches per desa and continues; `_persist_fallbacks`
is called through `on_resolved` after every desa, so a later `RateLimited`
cannot discard work already acquired. A failure carries `failed_years` and
`resolved_years` for audit and records no completion, so the next run retries
exactly that desa.

---

## 5. Test totals

| File | Tests | Result |
|---|---|---|
| `test_phase2m_fallback.py` | 12 | `Ran 12 tests in 0.630s — OK` |
| `test_phase2m_publication.py` | 14 | `Ran 14 tests in 0.646s — OK` |
| full suite (`discover -s tests`) | 319 | `Ran 319 tests in 95.062s — OK` |
