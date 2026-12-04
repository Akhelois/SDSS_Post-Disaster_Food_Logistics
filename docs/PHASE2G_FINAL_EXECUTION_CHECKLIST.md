# Phase 2G — Final Execution Checklist

Status legend: `[ ]` not met · `[x]` verified offline · `[!]` blocked (needs a
decision or an authorized dataset). This checklist is documentation only; no
production code, store, or published record was modified.

**Current verdict: NOT READY - BLOCKERS REMAIN** (see §H and §I).
Source audit: `docs/PHASE2G_NATIONAL_VILLAGE_SETTLEMENT_COVERAGE_AUDIT.md`.
Phase 2H verification: `docs/PHASE2H_FINAL_NATIONAL_READINESS_VERIFICATION.md`.

---

## A. National village coverage (all 81,912 villages)

- [x] Boundary dataset is the frozen `backend/data/batas_desa/IDN_Final_WGS84.parquet` (81,912 rows).
- [x] Every feature has a valid, unique `ADM4_PCODE` matching `^ID\d{10}$` (81,912 / 81,912).
- [x] CRS is EPSG:4326; single vintage `validOn 2020-04-01`.
- [x] All geometries valid, non-empty, polygon/multipolygon (0 defects).
- [x] Geometry hashes in the plan match the boundary file (Sepatin hash verified equal to the published row).
- [x] Every village appears in the acquisition plan: 81,912 distinct villages at `batch_years=1` and `batch_years=2`.
- [x] Plan capacity covers 491,472 village-year records (`81,912 × 6`).
- [x] No village is silently excluded from the national plan.

## B. Geometry exceptions (identified individually)

- [x] Special-handling villages enumerated individually, not just Sepatin:
  - `ID6403120001` Sepatin — 68,824 vertices > 50,000 (all scopes)
  - `ID6210011001`, `ID6404020001`, `ID6501040004` — oversized area, isolated at `batch_years=2`
- [x] Each isolated village routed through `/population` fallback; runner refuses publication if any isolated village lacks a row/missing/failure.
- [x] Geometry-defect exception list is empty (no invalid/empty/non-polygon).

## C. Settlement dataset availability

- [x] Repository-wide search performed for settlement / built-up / urban / land-cover data.
- [x] No suitable settlement dataset exists in the repository (only display PNG tiles under `data/citra/input/`).
- [!] Settlement presence **cannot be independently verified** offline — no in-repo layer; no download permitted this phase.
- [x] No external settlement source invented or silently introduced.
- [x] Settlement overlap results (area per village, with/without settlement) correctly reported as **unavailable**.

## D. WorldPop population coverage validation

- [x] Status set defined and mapped to existing code: `positive`, `zero`, `nodata`, `missing_response`, `invalid_response`, `failed`/`geometry_failure`, `unaccounted`.
- [x] NoData (`null`/NaN/inf) is never converted to zero (`client._number` → `None`; ingest records a miss).
- [x] Genuine `0.0` is preserved exactly as `zero`, never dropped.
- [x] No assumption that every village must have a positive estimate.
- [x] Exact-coverage enforcement exists (`ingest.assert_exact_coverage`), so no requested village-year vanishes silently.

## E. National coverage matrix

- [x] Matrix keyed by `(ADM4_PCODE, year)`; expected maximum 491,472 records.
- [x] Design reports: villages in plan / acquired / positive / zero / NoData / failed-missing / settlement-overlap / no-settlement / duplicate keys.
- [!] Duplicate-key count must be 0 at acquisition time (enforced; not yet measurable with 4 rows only).
- [!] National acquisition NOT complete: 4 of 491,472 village-year keys filled (Sepatin 2020–2023 only); all others `unaquired`, not zero.

## F. Separation of spatial concepts

- [x] Documented: settlement footprint ≠ administrative boundary ≠ population estimate.
- [x] No detectable settlement does NOT imply uninhabited.
- [x] Zero population does NOT imply no settlement.
- [x] Settlement footprint does NOT represent full administrative area.

## G. Restrictions honored this phase

- [x] No live WorldPop API request; no quota probe; no national acquisition.
- [x] No staging/publication; no write to `backend/integration_store/`.
- [x] Published Sepatin records unchanged (4 rows, 2020–2023).
- [x] No new external provider/dataset download.
- [x] No model/training/inference/frontend/scoring changes.
- [x] No scheduler/cron activation.
- [x] No Git staging/commit/push/reset/checkout.
- [x] No production code modified (documentation only).

## H. Blockers before national execution

- [!] Requires an authorized settlement dataset to fill settlement-overlap columns.
- [!] Requires explicit authorization to run national acquisition (2,325 requests over 4 days, Option B in `PHASE2F_NATIONAL_ACQUISITION_RECOMMENDATION.md`).
- [!] Sepatin 2024–2025 remain unacquired; treat as `missing acquisition`, never zero.
- [!] National run must retain the isolated-village refusal gate and the exact-coverage assertion.

## I. Phase 2H cross-reference

Phase 2H re-verified four requirements offline. Verdicts and blockers:

- [x] Sepatin `ID6403120001` vertex-limit fallback: **PASS** — 6-year request is
  55.7 M pixels / 1.65 MB body, ~28 disjoint parts.
- [!] **B1** — `ID6210011001`, `ID6404020001`, `ID6501040004` are isolated for
  *area*, not vertices. `PopulationClient.fetch` (`population.py:532`) chunks
  only geometry, never years, and re-checks no pixel/body budget, so all six
  years go in one body: 634.3 M / 601.4 M / 895.9 M pixels — over the 250 M
  server cap. One-year requests would fit (105.7 / 100.2 / 149.3 M).
- [!] **B2** — no durable per-key status ledger. `assert_exact_coverage` is
  run-local; `worldpop/missing/` is unpublished and only counted in
  `meta.provenance.missing`; `failed`/`invalid`/`missing_response` are in-memory
  only. 4 of 491,472 keys are filled.
- [!] **B3** — publication safety: `meta.payload_sha256` cannot be recomputed
  from published rows (verified mismatch `24940d…` vs `8958ce…`);
  `_backup_integrity` never runs at publish time; no read-back after
  `_write_published`; nodata keys do not block publication.
- [x] Settlement minimum requirements documented (Phase 2H §5); dataset
  **NOT VERIFIED** — no in-repo layer, no download.
- [x] Offline suites: 93 tests OK (`test_phase2a test_phase2c_hardening
  test_phase2b_c8 test_phase2c_worldpop_population`) and 50 tests OK
  (`test_phase2d_worldpop_fallback test_phase2c_worldpop_population`).

## J. Blocker remediation required before national execution

- [ ] B1: year chunking + client pixel/body re-check in
  `PopulationClient.fetch`, failing at plan time rather than per-desa.
- [ ] B2: append-only `(adm4, year)` status ledger over all 491,472 keys,
  written as keys resolve, linked from published `meta`, consulted pre-publish.
- [ ] B3: verify backup integrity pre-replace, read back and re-hash the written
  document, hash normalized published rows, refuse publication when the
  missing-key ledger is absent.

**Stop point:** audit and documentation complete. Await explicit authorization
after B1–B3 remediation.
