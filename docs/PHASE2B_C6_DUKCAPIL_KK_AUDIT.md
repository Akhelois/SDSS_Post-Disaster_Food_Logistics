# Phase 2b — C6 Dukcapil KK (households) Data Audit

Status: **audit + isolated adapter.** Two sub-national KK sources were examined:
the Jawa Barat open-data CSV and a Kabupaten Demak workbook. No database,
scheduler, model, output, frontend, or C7 file was touched. No live nationwide
ingest was run. Nothing was staged, committed, or pushed.

Audit date: 2026-11-26 (Asia/Jakarta). Repository HEAD: `3b5525c5` (branch `main`).

Each claim is labelled **(verified)**, **(recommendation)**, or **(assumption)**.

---

## 1. Executive summary

1. **No national KK publication was located.** Coverage is sub-national only:
   Jawa Barat (27 kab, 2020/2022/2023) and one Demak kabupaten workbook
   *(verified: `coverage.py`, §2/§3)*. KK is therefore a **partial** input to the
   household factor, never a national substitute.
2. **Jawa Barat joins cleanly, Demak does not.** The Jabar CSV uses 10-digit BPS
   village codes that equal `ADM4_PCODE[2:]` → **17,871 rows, 100% matched**
   *(verified: smoke run)*. Demak's workbook uses 4-digit suffixes in
   non-BPS order, so **no row can be joined** without guessing → all rows kept
   `join_status="unmatched"` and the batch is explicitly **unpublishable**
   *(verified: `source_cli households --demak-xls`, meta `publishable=False`)*.
3. **KK is never converted to population.** `fact_households` keeps unit `KK`;
   no multiplier is applied and missing digest/KK values are never back-filled
   from WorldPop *(verified: `sources.py` `fact_households`, adapter code)*.
4. **Jabar rows must not be summed across years.** Total KK across 2020/2022/2023
   is `48,918,017` — that is three annual snapshots summed, not a population or a
   single household count. Report **per-year** (`≈ 16.3 M KK` per year) only
   *(verified: `wjb_kk.csv` statistics, §2.2)*.

---

## 2. Jawa Barat (galura.jabarprov.go.id)

### 2.1 Source identity

| Field | Value |
|---|---|
| Dataset | Jumlah Kepala Keluarga per Desa/Kelurahan (Dukcapil) |
| Host | `galura.jabarprov.go.id` |
| Resource id | `5900fbb3-662f-44ce-a501-cc7393dffdd6` |
| Download URL | `//galura.jabarprov.go.id/api/bigdata/disdukcapil_2/od_15919_jumlah_kepala_keluarga_berdasarkan_desakelurahan_v3?download=csv` |
| `metadata_modified` | `2026-11-19T09:07:06.79158…` |
| Format | CSV |
| Access | open data portal, no authorization required |

*(verified: `backend/scratch/phase2b_audit/wjb_kk.csv`, portal metadata)*

### 2.2 Observed content

| Property | Value |
|---|---|
| Rows | 17,871 |
| Years | 2020, 2022, 2023 (5,957 rows each) |
| Province | JAWA BARAT only |
| Kabupaten / Kecamatan / Desa | 27 / 627 / 5,957 unique desa |
| Satuan | KEPALA KELUARGA |
| Sum of KK (3 years) | 48,918,017 → ≈16.3 M per year |
| Matching | 17,871 / 17,871 matched against the boundary registry (100%) |

*(verified: full smoke — `source_cli households --jabar-csv …`,
`validate` → `rows_valid=17871, error_count=0`, `publish` → `success`.)*

### 2.3 Years are non-contiguous

2021 is absent. Any time series must mark 2021 as **missing**, not interpolated
*(verified: distinct `tahun` values are exactly 2020/2022/2023)*.

### 2.4 Code system

The `kode` column is a 10-digit BPS desa code; the adapter derives
`adm4 = "ID" + kode` and only accepts codes the registry knows. Unknown codes go
to the `unmatched` ledger with the original code preserved and are never matched
by village name *(verified: `jabar.py`, test `test_matches_known_codes_and_flags_the_rest`)*.

---

## 3. Kabupaten Demak (workbook)

### 3.1 Source identity

| Field | Value |
|---|---|
| File | `backend/scratch/phase2b_audit/demak_kk.xls` (408,441 bytes) |
| Format | SpreadsheetML 2003 (`ss:Worksheet`) |
| Scope | Kab. 33.21 DEMAK; first kec 33.21.01 MRANGGEN |
| Period | one reporting period; semester not stated → operator must pass `--period` |
| Declared total | Jumlah KK = **378,125** (320,028 P / 58,097 W); ownership total 375,994 |

### 3.2 Parse result (verified)

| Property | Value |
|---|---|
| Desa rows parsed | 249 |
| Sum of `Jumlah KK` | 378,125 (== declared total) |
| Rows skipped | blank KK cells (missing, kept in ledger, never zero) |
| Match to registry | 0 — no verified ADM4 join |

### 3.3 Why it cannot be published

The `Kode` column holds 4-digit suffixes (e.g. `2001`) that are **not** the BPS
municipality ordering — Banyumeneng's BPS code is `3321010001`, not `…2001`.
Reconstructing ADM4 would require assuming the kecamatan prefix and the suffix
order simultaneously; both are guesses. The rule "never match by village name,
never guess codes" therefore binds: all rows are `join_status="unmatched"`, each
one fails the `adm4` requirement, `validate` returns `error_count=249`, and
`publish` returns `status="rejected"` *(verified: full smoke)*.

`source_cli households --demak-xls` now sets `meta["publishable"]=False` and an
operator `note` so the unpublishable outcome is explicit at staging time, not a
surprise at publish *(verified)*.

---

## 4. Contract compliance

| Rule | Status |
|---|---|
| Geographic key `ADM4_PCODE`; ambiguous → unmatched, original code kept | enforced (Jabar matched, Demak unmatched) |
| Never match by village name alone | enforced (`join_status` only from code membership) |
| Never convert KK → population | enforced (unit stays `KK`) |
| Never fill missing KK from WorldPop | enforced (no cross-source write) |
| `fact_population` / `fact_households` / `fact_needs` physically separate | enforced (distinct published documents) |
| Per-record provenance (institution, URL, code, period, fetched_at, version, license, unit, transformation, validation, hash) | enforced (document `meta.provenance` + per-row fields) |
| JSON canonical, CSV derived/reproducible | enforced (`export_csv.py`, §5) |

---

## 5. Export reproducibility

`export_csv.export_dataset` writes a sibling `.meta.json` with batch id, payload
hash, exported row count, column order, and `csv_sha256`. Exporting Jabar twice
produced **byte-identical CSV** (`csv_sha256=ec0d28fc…`) with 17,871 rows and 12
columns *(verified)*. `export_join` refuses unless **both** named datasets are
published — cross-family joins are explicit and cannot imply coverage one side
lacks *(verified: joining households with the unpublished population raises
`ExportError`)*.

---

## 6. Go / No-Go

### **GO for Jabar KK as a sub-national `fact_households` source.**
### **BLOCKED for Demak KK publication** (no verified ADM4 join; parseable and auditable only).

### Blockers to close before wider use

1. No national KK figure exists — national household coverage stays **partial**.
2. 2021 is a documented gap, not an interpolation target.
3. Demak needs a verified administrative-code crosswalk (signed off by data
   custodian) before any join.

---

## 7. Files

- `backend/integration/dukcapil/{__init__,columns,jabar,demak}.py`
- `backend/integration/source_cli.py` (`cmd_households`, Demak `publishable=False`)
- `backend/integration/export_csv.py`, `backend/integration/coverage.py`
- `backend/tests/test_phase2b_c5_c6.py` — Jabar/Demak/export cases.
