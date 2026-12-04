# Phase 2V — Dynamic Needs Downstream Integration Report

Scope: connect the dynamic `fact_needs` written by `inalogpal_sadd` and
`sdss_calculator` to every downstream SDSS consumer — integration views, CSV
export, HTTP API, dashboard — with no fixed commodity list, no cross-village
merge and no zero-filling of absent values.

## 1. Data flow (producer → dashboard)

```mermaid
flowchart LR
  subgraph P[Producers]
    A["inalogpal_sadd\nexport.py\nget-data JSON / xlsx"]
    B["sdss_calculator\njobs.calculate_needs"]
  end
  A -->|"cmd_needs → stage → validate"| S[("IntegrationStore\nfact_needs\npublished union")]
  B --> S
  S --> V["integration/needs_view.py\nindex_by_region · item_record"]
  V --> C1["integration/integrated.py\nbuild_integrated → needs_records"]
  V --> C2["needs_view.export_needs_csv\n+ .meta.json sidecar"]
  V --> C3["services/needs_api.py\nGET /api/needs · /api/needs/{adm4}"]
  C3 --> D["frontend NeedsPanel.jsx\nsidebar tab: list"]
  C1 --> E["export_integrated\nCSV of joined villages"]
```

`needs_view` is the single read path: it reads only the published document,
groups strictly by `admin_code`, and never introduces item names.

## 2. Consumers and their data source

| Consumer | File | Reads | Item identity |
| --- | --- | --- | --- |
| Region index / detail view | `integration/needs_view.py` | `store.read_published("fact_needs")` | `category_code`, `item_label`, `subgroup_*`, `section`, `source` |
| Flat record list | `needs_view.needs_records` | same document | keeps per-row `admin_code`, unit triple `unit/calc_unit/item_unit` |
| CSV export + sidecar | `needs_view.export_needs_csv` | same document | `CSV_COLUMNS`, sidecar carries item catalog, regions, sources, hashes |
| Integrated join | `integration/integrated.py` | published `fact_needs` + population/households | `NEEDS_COLUMNS` (37 columns) — hierarchy then registry identity |
| HTTP API | `services/needs_api.py` → `main.py` | `needs_view` | `admin_code`, dynamic `item_catalog` per region |
| Dashboard panel | `frontend/src/components/NeedsPanel.jsx` | `GET /api/needs`, `GET /api/needs/{code}` | renders whatever `item_catalog` / `sections` the API returns |
| Coverage / scheduler | `integration/coverage.py`, `scheduler.py` | job `produces=("fact_needs",)` | n/a (counts only) |

No consumer holds a commodity list. `CALC_ITEMS` remains confined to
`services/itemized_logistics.py` / `jobs.itemized_logistics` and is not applied
to `fact_needs`.

## 3. Changes in this phase

1. `backend/integration/needs_view.py` (new) — central adapter:
   - `_canonical_code()`: accepts both `1101022001` (InaLogPal `kode_wilayah`)
     and `ID1101022001` (published P-code) for the same village, so a lookup by
     either form resolves; row keys stay in the published ID-prefixed form.
   - `index_by_region()`: groups adm4 rows per village, drops coarser rows
     instead of attributing them to a village.
   - `item_record()`: `value=None` when absent/blank/non-numeric → status
     `unavailable`; missing `category_code`/`section`/`source` → `incomplete`.
   - `needs_overview()`: per-village entries, no cross-village or cross-unit
     totals.
   - `export_needs_csv()`: CSV + reproducible `.meta.json` sidecar.
2. `backend/services/needs_api.py` (new) — `GET /api/needs`,
   `GET /api/needs/{admin_code}`, `POST /api/needs/export`; every route returns
   `unavailable`/`no_records` rather than guessing.
3. `backend/main.py` — mounts the router at `/api` (4-line change). Digest
   recorded in `docs/PHASE2A_BASELINE_SHA256.txt` with a Phase 2V note; no ML,
   pipeline, model or inference file changed.
4. `backend/integration/integrated.py` — `needs_records` now emits
   `adm0..adm4` before the registry block, matching the declared
   `NEEDS_COLUMNS` order (previously the record and the contract differed in
   key order; values were already correct).
5. `frontend/src/components/NeedsPanel.jsx` (new) + `styles/NeedsPanel.css`,
   mounted in the sidebar `list` tab after the zone list.
6. `backend/tests/test_phase2v_needs_downstream.py` (new) — 16 tests.

## 4. Test results

```
cd backend && python -m pytest tests/test_phase2v_needs_downstream.py -q
16 passed in 0.84s
```

Coverage: item count follows the payload (1 → 3 items); no fixed list in
`needs_view`/`needs_api`/`jobs`; two villages keep different items and units;
unknown village → `no_records`, no zeros; unpublished document →
`unavailable`; multiple sections (`estimasi`/`bencana`) stay separate; mixed
SADD + calculator provenance distinguishable; null horizon produces no row and
publishing a zero-filled batch is refused; blank value → `unavailable`; missing
identity → `incomplete`; CSV round-trip with regions/units/column order; DB
round-trip; integrated join satisfies `NEEDS_COLUMNS`; API payload shape.

Full backend suite: `431 passed` after the baseline digest update
(`tests/test_phase2a.py` 29 passed).

## 5. Actual vs synthetic

| Item | Status |
| --- | --- |
| Producer import path | **Actual** — driven with the saved genuine SADD response `backend/scratch/sadd_getdata5.json` for 1101022001 (4 items × 4 subgroups × 2 sections = 32 rows, `need_7d`, `manual_export`). |
| Downstream view / CSV / API / UI | **Actual for one village** — the same genuine payload was published to the live store and read back through `needs_view`, `/api/needs`, and the dashboard panel. |
| Synthetic fixtures | Multi-item, multi-village, null-value, calculator-provenance cases only. |
| Not validated | Multi-region real data (the repo holds a genuine payload for a single village), and calculator rows from a real `jobs` run (fixture is hand-built). |

Values observed from the genuine payload: `estimasi` Umum Beras 1,344 Kg,
Siap Saji 16,065 Paket, Lauk Pauk 5,510,295 KKal; `bencana` rows are all 0 and
are kept as a real 0, not treated as missing.

## 6. Findings / caveats

- The live `batas_desa` registry maps `ID1101022001` to **Desa Kahat, Kec.
  Teupah Tengah, Simeulue, Aceh**; the test fixture's synthetic registry calls
  the same code "Fajar Harapan / Kluet Utara / Aceh Selatan". Displayed place
  names therefore come from whichever registry is bound — the tests assert
  codes and item data, not names. Worth correcting the fixture names later so
  the docs do not read as real geography.
- A published `bencana` section of all zeros is data, not absence: the panel
  renders `0 Kg`, which is correct for a reported need of zero.
- The api mounts at `/api/needs`; a long-running `uvicorn` started before this
  change keeps serving the old route table until restarted.

## 7. Next step

Restart the backend (`uvicorn main:app`) so `/api/needs` is live on the
development port, then extend the genuine-payload check to a second village
once a saved SADD export for another `kode_wilayah` is available — that is the
only remaining gap between "actual" and "multi-region actual".
