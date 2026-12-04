# Phase 2b — C5 + C6 Implementation Report

Status: **implemented and smoke-verified.** Scope: two isolated source adapters
(C5 InaLogPal SADD needs, C6 Dukcapil KK households), coverage inventory, and
reproducible CSV export, wired into the existing Phase 2a store without changing
its contract. No database, scheduler activation, live nationwide ingest, model,
output, frontend, or C7 file was touched. Nothing staged, committed, or pushed.

Date: 2026-11-26 (Asia/Jakarta). Repository HEAD: `3b5525c5` (branch `main`).

Companion audits: `docs/PHASE2B_C5_SADD_AUDIT.md`,
`docs/PHASE2B_C6_DUKCAPIL_KK_AUDIT.md`.

---

## 1. Files added

| Module | Lines | Responsibility |
|---|---|---|
| `backend/integration/dukcapil/columns.py` | 30 | source constants (`SOURCE`, `UNIT="kk"`, `STATUS_UNMATCHED`, `DEMAK_PUBLISHER`, `DEMAK_SEMESTER`) |
| `backend/integration/dukcapil/jabar.py` | 126 | Jabar CSV → `fact_households`; matched/unmatched split by registry code membership |
| `backend/integration/dukcapil/demak.py` | 179 | SpreadsheetML 2003 workbook → `fact_households`; column-index parsing (honours `ss:Index`/`ss:MergeAcross`); all rows unmatched |
| `backend/integration/dukcapil/__init__.py` | 32 | re-exports |
| `backend/integration/inalogpal_sadd/access.py` | 51 | manual-export gate (`ManualExportRequired`); no network |
| `backend/integration/inalogpal_sadd/export.py` | 205 | saved response → one-horizon `fact_needs` rows; keeps baseline/estimasi/null-horizon semantics |
| `backend/integration/inalogpal_sadd/__init__.py` | 22 | re-exports |
| `backend/integration/source_cli.py` | 214 | operator CLI: `needs`, `households`, `coverage`, `export` |
| `backend/integration/coverage.py` | 139 | static source inventory joined with published store coverage |
| `backend/integration/export_csv.py` | 159 | `export_dataset` (per-family) + `export_join` (explicit inner join of two published datasets) |
| `backend/tests/test_phase2b_c5_c6.py` | 368 | 12 tests |

Existing modules (`sources.py`, `store.py`, `validation.py`, `registry.py`,
`cli.py`, `scheduler.py`, `audit.py`, `paths.py`, `inspect.py`) are **unchanged in
contract**.

---

## 2. Status by component

| Component | Status | Evidence |
|---|---|---|
| C5 SADD adapter (manual, disabled) | **PASS** | `needs --payload` → 1 row validated, publish success |
| C6 Jabar KK | **PASS (sub-national)** | 17,871 rows, 100% matched, `error_count=0`, publish success |
| C6 Demak KK | **BLOCKED for publication** | parses 249 rows / 378,125 KK, all unmatched, 0 adm4 → publish `rejected` |
| Coverage inventory | **PASS** | `coverage` on real store reports per-family published rows/periods/unmatched/unit |
| CSV export (per-family) | **PASS** | twice-exported Jabar byte-identical (`csv_sha256=ec0d28fc…`) |
| CSV export (join) | **PASS (gated)** | refuses when either side unpublished (verified) |
| Cross-family separation | **PASS** | three datasets remain distinct published documents |
| Test suite | **PASS** | 135 tests OK (was 123; +12) |

---

## 3. Contract enforcement (verified)

1. **Geo key.** `ADM4_PCODE` only. Jabar `kode` → `ID`+kode if the registry knows
   it; SADD `kode_wilayah` → `ID`+kode likewise. Unknown codes keep their original
   value and `join_status="unmatched"`; **no name matching, no guessed codes**.
2. **No KK→population conversion.** `fact_households` unit stays `kk`; no
   multiplier, no WorldPop back-fill.
3. **No fabricated needs.** `fact_needs` carries only service-returned values;
   null horizons are skipped, never zeroed; `measure_kind="calculator_estimate"`.
4. **Per-record provenance.** Each import passes institution, source URL, original
   code, period, retrieval time, dataset version, licence, unit, transformation
   note, validation status, and content hash into `meta.provenance` and/or the row.
5. **JSON canonical / CSV derived.** Every export writes a sibling `.meta.json`
   (batch id, payload hash, row count, column order, `csv_sha256`).

---

## 4. Smoke runs (fixed temp store)

Store: `C:/Users/Jase.LAPTOP-UM736EL9/AppData/Local/Temp/sdss_c5c6_smoke/store`.

```
source_cli households --jabar-csv scratch/phase2b_audit/wjb_kk.csv --version DUKCAPIL-JABAR-2020-2023
  → 17,871 rows, 100% matched; validate rows_valid=17871 error_count=0; publish success
source_cli needs --payload <saved SADD body> --horizon need_1d --fetched-at ...
  → 1 row; validate ok; publish success
source_cli households --demak-xls scratch/phase2b_audit/demak_kk.xls --period 2023
  → 249 rows, meta.publishable=False, note=…; validate error_count=249; publish rejected
source_cli coverage  → fact_households {rows:17871, periods:[2020,2022,2023], unit:kk},
                       fact_needs {rows:1, unit:calc_unit}, fact_population {published:false}
source_cli export --dataset fact_households --out hh1/hh2.csv → identical csv_sha256
source_cli export --dataset fact_households --join-with fact_population → ExportError (unpublished)
```

---

## 5. Demak explicit-unpublishable change

`source_cli.cmd_households` now sets, for the Demak branch only:

```python
meta["publishable"] = False
meta["note"] = ("Demak cannot be published: the workbook's 4-digit village codes "
                "are not BPS-ordered, so no ADM4_PCODE join is verified. Auditor artifacts only.")
```

so an operator sees the unpublishable outcome at **stage** time instead of only at
`publish` *(verified: Demak stage output carries both keys)*.

---

## 6. Protected trees untouched

`backend/output/`, `backend/model/`, `frontend/`, `backend/scratch/c7_hash/`, and
the C1-C4 WorldPop implementation were not modified. WorldPop national
publication remains **blocked** by oversized desa `ID6403120001` (Sepatin) — not
bypassed here.

---

## 7. Known limitations

1. **No national coverage.** Both KK sources are sub-national; SADD has no
   national dataset (calculator only).
2. **Jabar years non-contiguous** (2020/2022/2023; 2021 missing — not interpolated).
3. **Demak cannot be joined** until a verified administrative crosswalk exists.
4. **SADD manual export only**; adapter disabled by default.
5. **5 L vs 20 L discrepancy** in SADD "first day" note is documented, not corrected.

---

## 8. Operator approval needed before production use

- SADD: every import must capture operator-selected `disaster_type` and
  `fetched_at`; automated fetch stays prohibited.
- KK: per-year reporting only (never sum the three Jabar years as one figure).
- Demak: obtain a custodian-verified code crosswalk before any join/publish.

---

## 9. Git

Nothing staged, committed, or pushed. Pre-existing modifications and untracked
trees were preserved as found.
