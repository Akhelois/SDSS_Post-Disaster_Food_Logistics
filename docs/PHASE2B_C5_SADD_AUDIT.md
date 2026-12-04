# Phase 2b — C5 InaLogPal SADD (needs calculator) Access & Semantics Audit

Status: **audit + isolated adapter.** No database, scheduler, model, output,
frontend, or C7 file was touched. No automated request was made to the live
service; the adapter ships **disabled** and reads only operator-saved payloads.
Nothing was staged, committed, or pushed.

Audit date: 2026-11-26 (Asia/Jakarta). Repository HEAD: `3b5525c5` (branch `main`).

Each claim is labelled **(verified)**, **(recommendation)**, or **(assumption)**.

---

## 1. Executive summary

1. **SADD is a calculator, not a data publisher.** Every `need_*` value is
   `baseline × formula × days` computed by the service, where `baseline` is the
   *affected population the operator typed in* — not an observed count
   *(verified: response body `get-data-2.json`, `backend/integration/inalogpal_sadd/export.py:12-20`)*.
   Nothing in the payload is aid delivered, stock on hand, or consumption observed.
2. **Access is manual export only.** The publisher's `robots.txt` carries a
   Content-Signal block that withholds AI input/train permission
   *(verified: `backend/scratch/phase2b_audit/sadd_robots.txt`)*. The C5 adapter
   therefore refuses any automated fetch (`access.ManualExportRequired`) and the
   CLI only accepts a locally saved JSON body.
3. **The published formula contradicts its own output.** The Air Minum category
   note says `first day 5 L / person / day`, but the observed `need_1d` for a
   baseline of 765 is `15300 = 765 × 20` *(verified: `get-kategori.json` vs
   `get-data-2.json`)*. The adapter keeps both raw numbers and never "corrects"
   the publisher; the discrepancy is recorded, not resolved.
4. **Category units are heterogeneous** (`Liter`, `Paket`, `Kg`, …), so the
   store unit is `calc_unit` and the original `satuan` is carried per row
   *(verified: published `fact_needs` row, §5)*. No cross-category sum is valid.

---

## 2. Access policy (why manual export)

### 2.1 robots.txt / Content-Signal

The saved `robots.txt` (2,701 bytes) opens with a Content-Signal preamble that
defines `search`, `ai-input`, and `ai-train` and states that a `no` forbids the
corresponding use *(verified: `backend/scratch/phase2b_audit/sadd_robots.txt`)*.
Acting as an AI system, the compliant posture is: **do not crawl, do not
auto-submit**. The legitimate path is a human exporting a response body from the
SADD UI and handing that file to the store.

### 2.2 Adapter gate

`inalogpal_sadd/access.py` centralizes the gate:
- `ManualExportRequired` is raised on any attempt to fetch, so the failure mode
  is explicit and testable.
- `source_cli needs --payload <file>` is the only caller path; it reads a
  local file and never touches the network *(verified: test
  `test_automated_fetch_is_refused`)*.

**(recommendation)** Record the operator identity and export time in
`provenance.note` for every manual import; the adapter already stores
`access_mode="manual_export"`.

---

## 3. Response schema (what the calculator returns)

One response body is:

```json
{"bencana": [], "estimasi": [
  {"kode_wilayah": "1101022001", "nama": "Air Minum", "satuan": "Liter",
   "unit": "daily", "show_parent": false,
   "child": [{"nama": "Umum", "baseline": 765, "estimasi": 765,
              "need_1d": 15300, "need_7d": 107100, "need_14d": 214200,
              "need_30d": 459000, "need_event": null}]}]}
```

| Field | Meaning | Adapter handling |
|---|---|---|
| `bencana` | disaster/event list | empty in the observed export → `disaster_type="unspecified"` unless the operator passes one |
| `kode_wilayah` | 10-digit village code | == `ADM4_PCODE[2:]`; emitted as `adm4="ID"+kode` |
| `nama` / `satuan` | category label / unit | `category_code` slug + `calc_unit` (lowercased `satuan`) |
| `child[].baseline` | affected population entered by operator | copied verbatim as `baseline` |
| `child[].estimasi` | intermediate service value | copied verbatim |
| `child[].need_*` | computed need per horizon | one row per **one** horizon (null horizons skipped, never zeroed) |

---

## 4. Semantics that must survive

1. **Baseline ≠ observation.** `baseline` is operator input; it must never be
   promoted to `fact_population`. The adapter keeps it as a per-row integer and
   labels the row `measure_kind="calculator_estimate"` *(verified: published row, §5)*.
2. **Null is data.** If the service returns `need_event: null`, that horizon is
   *absent* for that category, not zero. The adapter records it in
   `rows_skipped` and emits no row *(verified: test `test_null_horizon_is_absent_not_zero`)*.
3. **One horizon per batch.** `fact_needs` is keyed on
   `(admin_code, disaster_type, category_code, source, fetched_at)`; mixing
   horizons or fetch times in one batch would collapse distinct rows. The CLI
   therefore takes a single `--horizon` and a single `--fetched-at`.
4. **Disaster provenance.** The observed export has an empty `bencana` list
   (driver run without an event). `disaster_type` defaults to `"unspecified"`
   and the operator must pass the real value when one was selected.

---

## 5. Verified smoke result

| Property | Value |
|---|---|
| Input | saved body for desa `1101022001` (Aceh), category Air Minum |
| Horizon staged | `need_1d` (`horizon_days=1`) |
| Row emitted | `admin_code=ID1101022001`, `category_code=air_minum`, `value=15300.0` |
| Baseline / estimasi | `765` / `765` |
| Unit | `unit=calc_unit`, `calc_unit=liter` |
| Provenance | `measure_kind=calculator_estimate`, `access_mode=manual_export`, `file_hash=fae969b3…` |
| Validation | `rows_valid=1, error_count=0`; publish `success` |

*(verified: `python -m integration.source_cli needs --payload …` then
`validate`/`publish` on the fixed temp store.)*

---

## 6. Formula discrepancy (documented, not fixed)

The Air Minum `catatan` in `get-kategori.json` states:

> hari pertama 5 liter / orang / hari; hari selanjutnya 20 liter / orang / hari

For `baseline=765` on day 1 the service returns `15300 L`, i.e. `765 × 20`, so
the "first day 5 L" rule was **not applied** *(verified: `get-data-2.json`)*.
Interpretations:

- **(assumption)** The service applies the 20 L/day rate uniformly and the note
  is aspirational/legacy text.
- **(recommendation)** Any downstream use must treat `need_1d` as a 20 L/p/d
  estimate and cite this discrepancy in the thesis methods, rather than
  re-deriving a "first-day" correction the publisher did not make.

---

## 7. Coverage

- **Granularity:** any desa the operator enters (10-digit `kode_wilayah`).
- **Period:** derived per request — `1/7/14/30` days or event duration.
- **Bound:** there is no national SADD dataset; coverage is exactly the set of
  villages an operator chose to estimate. `coverage.py` records this source as
  `measure="calculator estimate per category (not aid delivered)"`,
  `download_status="evidence saved for one desa (1101022001, Air Minum)"`,
  `eligibility="manual export only; adapter disabled by default"`.

---

## 8. Go / No-Go

### **GO for C5 as an isolated, disabled, manual-export adapter.**

### Blockers to close before any live ingest

1. Operator-supplied `disaster_type` and `fetched_at` must be captured per import
   (no defaults in production reports).
2. The 5 L vs 20 L discrepancy must be stated wherever `need_1d` is used.
3. Automated fetch remains prohibited; do not add a crawler without renewed
   robots/Content-Signal review.

---

## 9. Files

- `backend/integration/inalogpal_sadd/{__init__,access,export}.py` — gate, parser.
- `backend/integration/source_cli.py` (`cmd_needs`) — operator entry point.
- `backend/tests/test_phase2b_c5_c6.py` — SADD cases (`test_estimates_*`,
  `test_null_horizon_*`, `test_automated_fetch_is_refused`, `test_publishes_to_fact_needs`).
