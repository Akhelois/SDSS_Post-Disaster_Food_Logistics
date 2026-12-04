# Phase 2T — InaLogPal SADD Calculator Integration: Implementation Report

Status: **ADAPTER + INGESTION PATH IMPLEMENTED AND TESTED ON ONE REAL PAYLOAD
CAPTURE.** No automated acquisition; no production publication; no scheduler.
Every claim below is labelled **(verified)**, **(reconstructed)**, **(inference)**
or **(blocked)**.

Scope of the required source: `https://inalogpal.bnpb.go.id/sadd/` — "Kalkulator
Layanan Kebutuhan Dasar PB". The page's saved HTML (`backend/scratch/c56_sadd.html`)
carries exactly that `<title>` **(verified)**.

---

## 1. What was built

`backend/integration/inalogpal_sadd/` — an adapter that reads an **operator-saved**
SADD export and writes `fact_needs` rows through the existing store lifecycle.

| Module | Responsibility |
|---|---|
| `access.py` | Access policy. `PUBLISHER`, `EVIDENCE_FILE`, `AccessPolicy.automated_fetch=False`, `require_manual_export()` (rejects any string containing `://`). **Zero network code.** |
| `export.py` | `parse_export()` for a `get-data` JSON body; `load_file()` dispatches JSON vs `.xlsx`; stamps `payload_sha256` from the bytes actually read; `NeedsExport`/`Category`; `save_original()`. |
| `excel.py` | `workbook_to_payload()` — reconstructs a `get-data`-shaped payload from the page's "Export Excel" workbook; `split_value_and_unit()`, `parse_localized_number()`, `inspect_workbook()`. |
| `ingest.py` | `stage_payload()`, `plan()`, `known_payloads()`, `status()`. Stages rows; publishing stays with the caller so the normal validation gates apply. |

Store-side contract changes in `backend/integration/sources.py` for `fact_needs`
**(verified)**:

- primary key `(admin_code, disaster_type, category_code, subgroup_code, section, source, fetched_at)`
- allowed sources `{inalogpal_sadd, sdss_calculator}`
- `row_provenance["inalogpal_sadd"]` requires `section`, `measure_kind`,
  `source_payload_sha256`, `horizon`, `item_label`, with
  `section ∈ {estimasi, bencana}` and
  `measure_kind ∈ {calculator_estimate, reported_need}`.
- `row_provenance["sdss_calculator"]` requires `section`, `measure_kind`,
  `scenario_id`, `calculator_version`, `label_source`, with
  `section ∈ {komputasi}` and `measure_kind ∈ {calculated}` — the model's own
  output never reuses a publisher section name.

CLI: `python -m integration.source_cli needs --payload <file> --horizon <h>
--fetched-at <iso> [--kode-wilayah 10-digit] [--sheet NAME] [--disaster-type NAME]
[--cadence daily|event] [--estimasi-only] [--version LABEL]`. The file suffix
decides the reader, so the same subcommand stages either a JSON body or an Excel
export. `--cadence` is only needed when the workbook cannot reveal it;
`--estimasi-only` drops the Data Real table.

---

## 2. Source → target field mapping

Input is the `get-data` response body. Shape **(verified,
`backend/scratch/phase2b_audit/sadd_live/get-data-2.json`)**:

```json
{"bencana": [], "estimasi": [{"child": [{"baseline": 765, "estimasi": 765,
  "nama": "Umum", "need_1d": 15300, "need_7d": 107100, "need_14d": 214200,
  "need_30d": 459000, "need_event": null}], "kode_wilayah": "1101022001",
  "nama": "Air Minum", "satuan": "Liter", "show_parent": false, "unit": "daily"}]}
```

| `fact_needs` field | Source | Rule |
|---|---|---|
| `adm4` | `kode_wilayah` | `"ID" + kode_wilayah` (10-digit BPS → ADM4_PCODE) |
| `kode_wilayah` | `kode_wilayah` | kept verbatim for traceability |
| `admin_code` | derived by the store from `adm4` | registry-validated |
| `source` | constant | `inalogpal_sadd` |
| `disaster_type` | caller arg | body `bencana` is empty unless an event was selected |
| `category_code` | `slug(nama)` | item name → stable slug (`Air Minum` → `air_minum`) |
| `item_label` | `nama` | publisher's label verbatim |
| `subgroup_code` | `slug(child.nama)` | demographic row code (`Umum` → `umum`) |
| `subgroup_label` | `child.nama` | verbatim |
| `split_mode` | `show_parent` | `false` + one child → `aggregate`, else `per_demographic` |
| `value` | `child[<horizon>]` | numeric, never coerced; null → row **skipped**, not zero |
| `unit` | constant | `calc_unit` — units differ per category |
| `calc_unit` / `item_unit` | `satuan` | e.g. `Liter`, `Kg` |
| `horizon` | caller arg | `need_1d/7d/14d/30d/event` |
| `horizon_days` | derived | 1/7/14/30, `null` for event |
| `section` | block's list | `estimasi` (service estimate) vs `bencana` (Data Real) |
| `measure_kind` | section | `calculator_estimate` vs `reported_need` |
| `baseline`, `estimasi` | child | operator-typed affected population retained |
| `fetched_at` | caller arg | required; no row without it |
| `source_payload_sha256` | SHA-256 of saved file | stamped from bytes read |
| `access_mode` | constant | `manual_export` |

**Semantic separation (verified by test).** `estimasi` and `bencana` are emitted
as separate rows under distinct `measure_kind`s, so a calculator estimate can
never appear as an operator-observed Data Real entry. `section` participates in
the primary key, so the same item/horizon in both tables is two rows, not a
collision.

---

## 3. The Excel path and why it is labelled "reconstructed"

The page offers "Export Excel". Its generator lives in the bundle
`backend/scratch/node_2.BzQyFREd.js` (`zk`/`Jc`/`Zc` in the minified build). From
it, the layout is **(reconstructed from the exporter code — not from a sample
file, because none exists in the repository)**:

- Two header rows (0-based rows 1–2). `Kategori` starts each table.
- Left table columns 0–7: item name, child name, baseline, estimasi, 1/7/14/30
  days. Row 0 is the region title; rows 1–2 are headers; data from row 3.
- Right table ("Data Real") columns 9–15: same shape offset by 9, present only
  when a disaster was selected.
- Population/item headers are merged vertically, so with openpyxl
  `read_only=True` only the anchor cell holds the label.
- Day cells are strings formatted with `toLocaleString("de-DE")` plus the
  `satuan`, e.g. `"1.344 Kg"`, `"459.000 Liter"`.
- Event workbooks merge the four day columns and write the event value there.

`excel.py` implements exactly that: `_group_spans` finds `Kategori` columns;
`_table_slots` maps item/child/population/day columns; `_sheet_blocks` reads
blocks then children; `_detect_cadence` refuses a workbook whose only populated
column is the first day (daily-with-empty-7/14/30 vs event is undecidable);
`--cadence` overrides that refusal.
The workbook carries **no village code**, so `--kode-wilayah` is mandatory
(`kode_wilayah_by_sheet` exists for multi-sheet workbooks but is module-API
only, not yet exposed on the CLI); a multi-sheet workbook with a single
`kode_wilayah` is refused.

---

## 4. Dynamic item schema

There is no fixed commodity list anywhere in the adapter **(verified by the test
fixtures: items come from the payload)**:

- `Category(category_code, label, unit)` objects are built per run and returned
  in `NeedsExport.categories`; `subgroups` likewise.
- `category_code` is `slug(label)`; two different labels that slug to the same
  code raise `ExportError` instead of silently aliasing.
- Units are per item (`Liter`, `Kg`, `Paket`, …); the store column is
  `calc_unit`, so cross-category sums are not meaningful and are not attempted.
- Horizons are columns, not rows: one payload yields up to five horizons' worth
  of rows, and rows for an absent horizon are recorded in `skipped`, never
  zero-filled.

---

## 5. Validation and test report

### 5.1 Real payload, end-to-end into a temporary store **(verified, this session)**

Source: `backend/scratch/phase2b_audit/sadd_live/get-data-2.json` (the genuine
saved response, 1 estimasi block, 1 child).

```
ingest.stage_payload(store, get-data-2.json, horizon="need_1d",
                     fetched_at="2026-11-26T00:00:00Z", disaster_type="Banjir")
  batch_id = 20261130T072350-b186ce   rows_staged = 1   skipped = []
validate_batch → ok=True publishable=True errors=[] provenance_errors=[]
publish_union  → status='success' rows_valid=1 dataset_version=SADD-need_1d-fae969b3c1ee
read_published → 1 row:
  admin_code=ID1101022001  disaster_type=Banjir  category_code=air_minum
  subgroup_code=umum  section=estimasi  horizon=need_1d  value=15300.0
  unit=calc_unit  item_label="Air Minum"  measure_kind=calculator_estimate
  source_payload_sha256=fae969b3c1ee99f0c47ab8e25d20454f469c53bac519127c83be63b386f5fda9
```

Re-staging the identical file produced a second batch whose publication returned
`status='skipped_duplicate'` and the document still held **1 row** **(verified)**
— the payload hash is the idempotency key.

### 5.2 Synthetic workbook **(verified, `backend/tests/test_phase2t_sadd_excel.py`, explicitly synthetic)**

The workbook is built in the test to match the reconstructed exporter layout; it
is **not** a genuine SADD export.

12 tests pass:

- both tables read; dynamic item labels (`Air Minum`, `Makanan`/`Beras`); units
  split (`"1.344 Kg"` → `1344.0` + `Kg`); nulls preserved (no zero substitution)
- `load_file` on `.xlsx` emits `estimasi` + `bencana` rows with the right
  `measure_kind`s and the SHA-256 of the actual file bytes
- `need_30d` absent → row skipped with reason, not zero
- multi-sheet workbook with one `kode_wilayah` refused; `sheet=` selects one;
  per-sheet code map must cover every sheet; `Rumus` sheet refused
- ambiguous cadence refused
- `.xlsx` without `kode_wilayah` refused
- staged → validated (`publishable`) → published → read back, 3 rows
  `(air_minum, estimasi)`, `(makanan, estimasi)`, `(air_minum, bencana)`

### 5.3 Whole-suite check

**Regression found and fixed by this work.** Making `subgroup_code` and
`section` required on `fact_needs` broke the calculator producer:
`jobs.calculate_needs` emitted rows without them, so `validate_batch` rejected
all 697 rows and `SchedulerChainTest` hung on the default retry backoff
(`scheduler.run_job` line 251). Rows from `sdss_calculator` now carry
`subgroup_code="all"` and `section="komputasi"`
(`inalogpal_sadd.export.COMPUTED_SECTION`, added to the `sdss_calculator`
`section` enum), keeping model output distinct from both publisher sections.

`python -m pytest tests/test_phase2n_pipeline.py -q` — **22 passed** (verified).
Targeted re-runs over every suite that touches `fact_needs` or publication:
`test_phase2b_c1_c2, test_phase2b_c8, test_phase2t_sadd_excel,
test_phase2o_semantic_integrity, test_phase2p_evidence, test_phase2m_publication,
test_phase2m_fallback, test_phase2i_b3_publication` — **169 passed**.
`test_phase2a, test_phase2b_c3_c4, test_phase2c_hardening,
test_phase2i_b1_population_fallback, test_phase2i_b2_ledger,
test_phase2n_acquisition` — **140 passed**. The SADD selection
`-k "sadd or inalogpal or phase2t"` — **24 passed**.

Not run as one batch: `test_phase2q_pilot`, `test_phase2r_georeferencing` and
`test_phase2d_worldpop_fallback` exceed the batch deadline (each passed
individually in the earlier per-file sweep).

---

## 6. Actual-data availability and access status

| Question | Answer |
|---|---|
| Is the required page reachable? | Page HTML saved with `<title>Kalkulator Layanan Kebutuhan Dasar PB - InaLogpal</title>` **(verified)**. |
| Is automated acquisition permitted? | No. `backend/scratch/phase2b_audit/sadd_robots.txt` defines Cloudflare Content-Signal and states `Content-Signal: search=yes,ai-train=…` — AI training/input **not** granted; read as withholding automated use **(verified, robots.txt)**. Adapter performs zero network I/O. |
| What real data exists in the repo? | One saved JSON response body, one village, one category (`1101022001`, Air Minum), plus 8 disaster types and 8 category definitions under `backend/scratch/phase2b_audit/sadd_live/` **(verified)**. |
| Any genuine Excel export? | **No.** None exists anywhere in the repo **(verified)**. The Excel reader is a reconstruction of the exporter code and is proven only against synthetic workbooks. |
| Was anything published to the production store? | **No.** The only publication was into a throwaway `tempfile.mkdtemp()` store **(verified)**. |
| Is the refresh job active? | **No.** `inalogpal_needs_refresh` in `integration/scheduler.py` remains inactive; BNPB written authorization would be required to enable it. |

### Host discrepancy (stated exactly, not resolved)

- The **required** page is `https://inalogpal.bnpb.go.id/sadd/` — the saved page's
  title confirms it **(verified)**.
- The adapter constant (`access.HOST`) and the coverage entry
  (`integration/coverage.py`) record `https://satudata.inalogpal.go.id`; the HTTP
  evidence (`backend/scratch/sadd_hdr.txt`) is an HTTP 200 JSON response served
  through Cloudflare **(verified: that header file)**.
- That header file has **no** `Host`/`:authority` line, and no request log was
  preserved, so it does not prove which host served the `get-data` body
  **(blocked: request host not recorded)**. The two hostnames are reported as
  observed labels; no claim of identity between them is made.

---

## 7. Remaining blockers

1. **No genuine Excel export** — the `.xlsx` reader is proven only against a
   synthetic workbook built from the exporter code. A real export would confirm
   merge/anchor behaviour and the exact `satuan` strings.
2. **Only one real payload captured** — one village, one category, one horizon,
   empty `bencana` list. Multi-category, per-demographic, event and Data Real
   real samples are absent, so those paths are tested synthetically only.
3. **Written authorization** from InaLogPal/BNPB absent, so automated acquisition
   and the scheduler job stay off. No substitute endpoint was added.
4. **Host identity unproven** (§6).

## 8. Verdict

| Part | Verdict |
|---|---|
| 1. Implementation | Adapter, CLI, and store contract implemented; no dead code paths; `fact_needs` semantics preserved. **DONE.** |
| 2. Field mapping | Documented field-by-field, from a real payload, with null-preservation and section separation. **DONE.** |
| 3. Dynamic schema | Items/subgroups/units derived per run; no fixed commodity count. **DONE.** |
| 4. Validation/tests | Real payload staged→validated→published→read back in a temp store; 12 synthetic-workbook tests; existing suite green. **DONE for these paths.** |
| 5. Actual-data access | Manual export only; robots/Content-Signal respected; no genuine Excel; one real body captured. **PARTIAL — limited by source, not code.** |
| 6. Production readiness | Not activated: no authorization, no scheduler, no production row. **BLOCKED by §7.1–7.4.** |
