# Phase 2I — B1: `/population` Fallback Acquisition Safety

Implementation + offline verification only. **No live WorldPop request, no
quota probe, no national acquisition, no staging/publication to
`backend/integration_store/`, no git command.** The four published Sepatin rows
are untouched.

Resolves Phase 2H blocker **B1**: *"no pixel-budget re-check or year chunking in
the `/population` fallback"* (`docs/PHASE2H_FINAL_NATIONAL_READINESS_VERIFICATION.md` §1).

---

## 1. Defect as found

`PopulationClient.fetch` submitted one body per planned chunk covering **all**
requested years. `planner` isolates a desa for *area* (pixels even at one year)
and hands the fallback all six years, so a village such as `ID6210011001`
(3,547 km² → 105.7 M pixels/year) would compose a **634 M-pixel, six-year**
request — ~2.5× the server cap — and learn about it only from an HTTP 413 after
the quota was spent. No client-side cost existed between planning and the POST.

## 2. Remediation

File: `backend/integration/worldpop/population.py`.

| Symbol | Line | Role |
|---|---|---|
| `RequestBudgetError(PopulationError)` | 86 | Carries `year`, `pixels`, `body_bytes`, `reasons`; raised **before** a body is built. |
| `PartialFailureError(PopulationError)` | 107 | Carries `outcomes` (resolved `Observation`s) and `failures` (`(index, years, exc)`), so a multi-chunk desa never discards a successful part. |
| `RequestMetrics` (frozen) | 119 | `years, vertices, pixels, estimated_body_bytes, body_bytes, body_upper_bound`. |
| `request_metrics(geometry, years)` | 474 | Body size measured on the **real serialised body** (`len(build_request_body(...))`); pixels from `_geo_part_cost` (box-bounded, never under-reported). |
| `budget_reasons(metrics)` | 496 | Returns `{"pixels":…, "server_pixels":…, "body_bytes":…}`; strict `>` so exactly-at-limit passes. |
| `_geo_part_cost(geometry, adm4)` | 439 | Geodesic bbox area → `max(MIN_PART_SIZE, area_km2 × PIXELS_PER_KM2)`; degenerate parts cost `MIN_PART_SIZE`, matching `FeatureFact.pixel_cost`; `not geom.is_valid` → `GeometryError`. |
| `plan_requests(geometry, years)` | 508 | Greedy ascending-year packing; each candidate chunk is **re-costed**; a single year that alone overflows raises `RequestBudgetError` with the measured reason. |
| `plan_budget_chunks(geometry, years)` | 415 | Preserved Sepatin path: partition into disjoint parts (`plan_part_chunks`), pixel budget divided per year, then body-split. |
| `assert_single_coverage(observations, requested, parts=)` | 675 | Every requested year appears exactly once per part; no year lost, none double-counted. |
| `combine(..., parts_disjoint=)` | 624 | Sums multi-part totals **only** when `parts_disjoint` is true. |
| `PopulationClient._post_planned` | 790 | Costs the request immediately before the first POST; raises `RequestBudgetError` locally or delegates to `_post`. |
| `PopulationClient.fetch` | 851 | Per-chunk × per-year-chunk loop from `plan_requests`; successes collected; failures recorded; `PartialFailureError` on any failure; `combine` + `assert_single_coverage` only on full success. |
| `examine(...)` guard | 726 | Routes an over-cap geometry to `plan_budget_chunks`; an invalid geometry raises `GeometryError` instead of being simplified. |

### Ordering guarantee

`plan_requests` → per chunk → `_post_planned` → `request_metrics` →
`budget_reasons`. An oversized request is therefore **never serialised onto the
wire**: the 634 M-pixel case becomes three 211 M-pixel two-year requests, each
passing, or — if a year alone cannot fit — a `RequestBudgetError` naming
`pixels`/`body_bytes`, with the boundary left unsimplified.

### Determinism

Year order is `validate_years(years)` (ascending, de-duplicated, range-checked
2015–2030). Packing is greedy over that order, so the same geometry + years
always produces the same chunk tuple — a resumable national run re-plans
identically.

## 3. Constants (unchanged — reused, not redefined)

| Constant | Value | Source |
|---|---|---|
| `MIN_PART_SIZE` | 262,144 | `planner.py:61` |
| `PIXELS_PER_KM2` | 29,800.0 | `planner.py:62` |
| `SERVER_PIXEL_CAP` | 250,000,000 | `planner.py:63` |
| `CLIENT_PIXEL_BUDGET` | 200,000,000 | `planner.py:64` |
| `MAX_VERTICES` | 50,000 | `planner.py:66` |
| `MAX_BODY_BYTES` | 2,000,000 | `planner.py:67` |

`population.py` imports all six from `planner`; `test_phase2i_b1_population_fallback`
asserts identity (`population.CLIENT_PIXEL_BUDGET is planner.CLIENT_PIXEL_BUDGET`,
same for `MAX_BODY_BYTES`), so the adapter and planner cannot drift.
`tests/test_phase2c_worldpop_population.py:262-268` asserts `pack.pixels <=
planner.DEFAULT_LIMITS.client_pixel_budget` for the Sepatin geometry.

## 4. Verification

`backend/tests/test_phase2i_b1_population_fallback.py` — **15 tests, all pass**
(part of the 37-test run below).
`population.py` imports all six from `planner`.
`BudgetSourcingTest` asserts object identity for `CLIENT_PIXEL_BUDGET`,
`MAX_BODY_BYTES` and `SERVER_PIXEL_CAP` against `planner`, and
`test_measured_cost_matches_the_planner_model` asserts that
`request_metrics(...).estimated_body_bytes` equals
`planner.estimated_body_bytes(...)` for the same cost input, so the adapter and
planner cannot drift.

| Class | Proves |
|---|---|
| `BudgetReasonTest` | exactly-at pixel budget passes; one pixel over → `RequestBudgetError`; exactly-at / one-over body bytes likewise. |
| `YearChunkingTest` | a six-year over-budget geometry splits deterministically; each chunk re-costs within limits; a single over-budget year raises before send. |
| `FetchCoverageTest` | a multi-year fetch covers every requested year exactly once; a partially failed fetch raises `PartialFailureError` carrying its resolved `outcomes`. |
| `BudgetSourcingTest` | the client limits are the planner's own objects; the measured body matches the planner's model; planning is deterministic. |
| `ChunkedCoverageTest` | a 28-part disjoint desa survives chunking with every part and year covered once; duplicate year coverage is refused. |

Preserved Sepatin behaviour:

- `test_phase2c_worldpop_population` — chunked derivation, 28-part disjoint
  splitting, `parts_disjoint` sum, `assert_single_coverage`.
- `test_phase2d_worldpop_fallback.ChunkedFallbackTest` — four-part desa → two
  requests, summed exactly (15.0), `DERIVATION_CHUNKED`.

## 5. Residual limit (unchanged by design)

A single part whose **one-year** cost exceeds `CLIENT_PIXEL_BUDGET` has no legal
request shape. B1 reduces this to a deterministic, recorded
`RequestBudgetError` before any POST — it does not invent a simplification. For
the four planner-isolated villages, no single year overflows (§2.1 of
`PHASE2H_FINAL_NATIONAL_READINESS_VERIFICATION.md`), so all six years are
reachable as split requests.
