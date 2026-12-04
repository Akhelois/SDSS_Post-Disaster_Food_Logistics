# Phase 2b — C8 Implementation Report

Status: **implemented and verified.** C8 adds a derived, reproducible integrated
analytical view over the three published measurement families in the existing
integration store, plus a data-quality/coverage report, deterministic CSV exports
with metadata sidecars, operator CLI commands, and tests.

No database. No scheduler activation (dry-run only). No model, training,
inference, `backend/output/`, `backend/model/`, frontend-scoring or C7 change. No
change to the C1–C4 WorldPop implementation, C5 SADD semantics or C6 Dukcapil
semantics. Nothing staged, committed or pushed.

Date: 2026-11-26 (Asia/Jakarta).

Companions: `docs/PHASE2B_C8_ARCHITECTURE_SCHEMA.md`,
`docs/PHASE2B_C8_QUALITY_COVERAGE_AUDIT.md`,
`docs/PHASE2B_C8_PIPELINE_READINESS.md`.

---

## 1. Files

### Added

| File | Lines | Responsibility |
|---|---|---|
| `backend/integration/integrated.py` | 520 | `build_integrated`, `quality_report`, `export_integrated`, `ADMIN_COLUMNS`, `NEEDS_COLUMNS` — the whole C8 surface |
| `backend/tests/test_phase2b_c8.py` | 289 | 20 tests over an isolated temp store and in-memory registry |

### Modified

| File | Change |
|---|---|
| `backend/integration/source_cli.py` | three subparsers (`quality`, `integrated`, `export-integrated`), a shared `_add_period_flags`, three handlers, three `COMMANDS` entries. Existing commands (`needs`, `households`, `coverage`, `export`, …) unchanged; `ingest` remains disabled. |

No other file changed. `backend/integration_store/` was not created and not
written by C8.

---

## 2. Status by component

| Component | Status | Evidence |
|---|---|---|
| Integration view builder (`build_integrated`) | **PASS** | fixture-tested: `test_full_join_on_adm4`, `test_missing_population_keeps_households_only`, `test_missing_households_keeps_population_only`, `test_needs_only_village_absent_from_admin_view` |
| `ADM4_PCODE`-only join, no name matching, coarse granularity dropped | **PASS** | `test_coarse_granularity_is_dropped_not_attributed`, `test_unknown_code_is_kept_but_without_identity` |
| Ambiguity excludes, never aggregates | **PASS** | `test_duplicate_periods_excluded_not_summed`, `test_households_periods_never_summed` |
| Period selection resolves ambiguity; absent period excludes | **PASS** | `test_period_selection_resolves_ambiguity`, `test_selected_period_absent_excludes_code` |
| Temporal flag `differing_periods` | **PASS** | `test_differing_periods_flagged` |
| Null SADD horizon not emitted | **PASS** | `test_null_horizon_need_not_emitted` |
| Unpublished source reported as `published: false`, zero rows | **PASS** | `test_quality_report_reports_unpublished`, `test_unpublished_needs_do_not_block_scalar_join` |
| Quality report counts / units / periods | **PASS** | `test_quality_report_counts_and_units` |
| Deterministic export + hash sidecar | **PASS** | `test_export_is_byte_identical_and_hashed`, `test_export_needs_view_deterministic` |
| Stable column contract | **PASS** | `test_admin_columns_are_stable` |
| CLI `quality` / `integrated` / `export-integrated` | **PASS** | real-record smoke, §4 |
| Test suite (full) | **PASS** | 155 tests OK (was 135; +20) |

---

## 3. Test results (run, not asserted)

```
cd backend && python -m unittest tests.test_phase2b_c8
  Ran 20 tests in 0.634s
  OK

cd backend && python -m unittest discover -s tests -p "test_*.py" -t tests -q
  Ran 155 tests in ~21.1s
  OK
```

The 20 C8 tests use a synthetic temporary store and an in-memory registry only.
No project file, network call, model or live service is touched.

---

## 4. Real-record verification

Store: temporary directory built from real source files. The repository
`backend/integration_store/` remains uninitialized; these runs are **not** a
statement about the repository store.

Inputs staged and published:

- `fact_households` ← `backend/scratch/phase2b_audit/wjb_kk.csv` (Dukcapil KK,
  Jawa Barat) — **17,871 rows** published, 3 periods (2020/2022/2023).
- `fact_needs` ← `backend/scratch/phase2b_audit/sadd_post_test.json` (InaLogPal
  SADD saved response, `horizon=need_7d`, `fetched_at=2026-11-20T10:00:00+07:00`,
  `disaster_type=Banjir`) — **1 row** published.
- `fact_population` — **not published** (no `ADM4_PCODE` in the available
  material; see the coverage audit).

CLI runs and results:

```
source_cli quality
  → fact_population {published:false, rows:0}
    fact_households {published:true, rows:17871, periods:[2020,2022,2023], unit:kk}
    fact_needs      {published:true, rows:1, unit:calc_unit}
    join: admin_rows 0, needs_rows 1, exclusions {fact_households.multiple_periods: 5957}

source_cli quality --households-period 2023
  → join: admin_rows 5957, needs_rows 1, join_status {households: 5957}, exclusions none

source_cli export-integrated --out i2.csv --needs-out n2.csv --households-period 2023
  → admin: 5,957 rows  csv_sha256 = 4a1f76cb823e3ad322a43c78c1a75ff66585af41b857e9a7033cfa0473b5720c
  → needs:     1 row   csv_sha256 = d4ce45766345ecd6b9dc6a350eab9ed4b38697b58a93acabd0063e60f5ad5be8
```

Re-export on unchanged inputs reproduced **both** hashes exactly — the
determinism contract holds on real data.

Sidecar keys (admin CSV): `view, csv, rows, columns, sources, join_status,
exclusions, csv_sha256, exported_at, selected_periods`.

Sample admin row:

```
ID3201010001,adm4,Malasari,Nanggung,Bogor,Jawa Barat,,,,,,,2926,kk,dukcapil,2023,NA,0,households,single_source
```

Sample needs row:

```
ID1101022001,adm4,Kahat,Teupah Tengah,Simeulue,Aceh,air_minum,107100.0,calc_unit,liter,Banjir,need_7d,7,2026-11-20T10:00:00+07:00,calculator_estimate,765,inalogpal_sadd,,,,,needs_only
```

Cross-family joins observed at real coverage: **0** population×households,
**0** households×needs. This is coverage, not a join defect.

---

## 5. What is implemented vs proven vs blocked

| claim | tag |
|---|---|
| join key is `ADM4_PCODE` only; coarse rows dropped | implemented + fixture-tested |
| ambiguity excludes with a counted reason | implemented + **real-record-verified** (5,957 exclusions with no period selected) |
| period selection is explicit, never defaulted | implemented + **real-record-verified** (0 vs 5,957 admin rows) |
| exports are byte-identical on re-run | **real-record-verified** (both hashes reproduced) |
| missing scalar stays blank, not zero | implemented + real-record-verified (`population_*` blank) |
| needs carry context and are not aggregated | implemented + **real-record-verified** (`context_status="needs_only"`) |
| `different_periods` flagged, not reconciled | implemented + fixture-tested |
| WorldPop publication | **blocked** (cache has no `ADM4_PCODE`) |
| Demak KK publication | **blocked** (no verified crosswalk) |
| Sepatin `ID6403120001` | **blocked** (carried over from C1–C4) |
| scheduler activation | **not attempted** (out of scope; remains disabled) |
| ML training feasibility | **not attempted** (see readiness doc) |

---

## 6. Protected trees untouched

`backend/output/`, `backend/model/`, `frontend/`, the C1–C4 WorldPop
implementation, the C5/C6 adapters' semantics and all C7 work were not modified.
Pre-existing uncommitted changes (`.gitignore`, `backend/output/new_event.flag`,
`backend/output/processed_events.json`, `backend/output/sdss_result.geojson`,
`backend/services/logistics.py`, `frontend/src/App.jsx`,
`frontend/src/components/DeckMap.jsx`,
`frontend/src/components/EmergencyLoadingScreen.jsx`) were left as found.

---

## 7. Known limitations

1. **No national coverage.** Population unpublished; households Jawa Barat only;
   needs one published village.
2. **Jabar periods non-contiguous** (2020/2022/2023; 2021 absent). The view
   requires an explicit period because three rows per code are otherwise
   ambiguous.
3. **Demak cannot be joined** without a custodian-verified crosswalk.
4. **SADD is manual-export only**; automated fetch stays disabled.
5. **5 L vs 20 L first-day drinking-water** discrepancy documented, not corrected.

---

## 8. Operator approvals required before production use

- Choosing a `--population-year` / `--households-period` is an analytical
  decision that must be recorded; C8 will not default it.
- Any publication of population requires new source material carrying
  `ADM4_PCODE`.
- Demak publication requires an authoritative crosswalk.
- Scheduler activation is **not** approved by this increment.

---

## 9. Git

Nothing staged, committed or pushed. All pre-existing modified and untracked
trees were preserved as found.
