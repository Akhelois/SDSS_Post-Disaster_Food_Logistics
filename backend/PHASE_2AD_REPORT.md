# Phase 2AD — Real-Data Village Coverage Through the Proven Chain

Date: 2026-12-01. Scope: expand provable SDSS village coverage (Dukcapil /
BNPB / InaLogPal SADD) and push only non-fabricated data through the existing
validation → staging → publication → store → calculator → API → dashboard chain.

## 1. Code changes

| Area | Change | Why |
|---|---|---|
| `integration/inalogpal_sadd/export.py` | Removed `_adm4_from_code`; `parse_export` no longer stamps any `adm4` on a row (keeps raw `kode_wilayah` only). | `"ID"+kode` is a *guess*: on a proven code collision it binds an unrelated BPS village. The parser cannot prove identity, so it must not assert one. |
| `integration/inalogpal_sadd/sadd_rows.py` | (unchanged) `bound_rows` is the only place `adm4` is set — from a `VERIFIED` crosswalk link; unproven codes stay `adm4=""`. | Single translation point; fail-closed. |
| `integration/sources.py` | New `IMPACT_KABUPATEN` dataset spec (`fact_impact_kabupaten`, `geo_levels=("adm2",)`); registered in `DATASETS`. | BNPB kabupaten aggregates must never be split into village rows or share the `fact_impact` adm4 key space. |
| `integration/source_cli.py` | `impact_rows(..., geo_level=...)` and `cmd_impact` gained `--level {adm4,adm2}`. Village path still runs `ImpactLedger`; the kabupaten path does not (a different record class). | Route one CLI to two isolated datasets without a second convention. |
| `frontend/src/components/DetailAlokasi.jsx` | `BasisBlock` now renders a value whose provenance `status` is `published` (previously only `available`). | Backend marks a present adopted value `published`; the dashboard was blanking it to "tidak tersedia". Real display bug fixed. |

### Hardening already present (verified, not newly added)
- **Crosswalk-only identity**: `batch.py` loads `KemendagriCrosswalk`, accepts only `VERIFIED`, quarantines gaps with the crosswalk's own reason; absent cache → empty crosswalk → every file quarantines.
- **Cross-village contamination fingerprint**: `contamination_reason()` requires every item block of one file to share one `baseline` vector; divergent vectors quarantine the whole file. Enforced at `batch.py:445`.
- **`identity_evidence` validator**: mandatory SADD row field, checked shape `<kemendagri …> == <bps …>`.

## 2. Per-source results

| Source | Dataset | Status |
|---|---|---|
| Dukcapil | `fact_households` | **Published**: 17,871 rows, Jawa Barat, `DUKCAPIL-JABAR-2020-2023-v1`. Only province present locally. |
| BNPB / BPBD | `fact_impact` (adm4) / `fact_impact_kabupaten` (adm2) | **Pipeline ready, spec isolated.** No BNPB payload on disk — admits only via `--source bnpb_dibi` with a real record; nothing fabricated. |
| InaLogPal SADD | `fact_needs` | **Proven end-to-end** on real exports (see §3). Production store still holds a legacy doc (see §6). |

National Dukcapil coverage for other provinces is **blocked on official access** — not claimed.

## 3. Per-village results (real SADD exports, hardened path)

Real payloads: `scratch/sadd_getdata5.json` and `sadd_getdata5b.json`, both
`kode_wilayah=1101022001` (Kemendagri). Dry-run against a **fresh temp store**
(real registry/crosswalk copied, production untouched):

```
DRY counts: {"files":2,"accepted":2,"duplicate":0,"quarantined":0,"rejected":0,"rows_accepted":64}
DRY verdict: dry_run
  sadd_getdata5.json   → accepted (32 rows)
  sadd_getdata5b.json  → accepted (32 rows)
```

Published single-file run (fresh store):

```
COUNTS: {"files":1,"accepted":1,"duplicate":0,"quarantined":0,"rejected":0,"rows_accepted":32}
VERDICT: published
  sadd_getdata5.json → accepted
fact_needs published: 32 rows → all adm4 = ID1103040015 (Fajar Harapan, Kluet Utara)
```

- Kemendagri `1101022001` binds, via crosswalk, to BPS **`ID1103040015`** (Fajar Harapan) — *not* `ID1101022001` (Kahat, a different village). This is the collision the old `"ID"+kode` guess got wrong.
- Quarantine/reject paths proven by tests: crosswalk gaps (`1101022015 RUAK`) and uncovered codes quarantine with the crosswalk's reason; parser-guessed adm4 never stamped; divergent block baselines quarantine.

## 4. Calculator example — real-data village `ID1103040015`

`services.region_allocation.build_allocation(store, "ID1103040015")`:

```json
"status": "published",
"inputs_basis": {
  "affected_people": {
    "value": 765.0,
    "measure": "people",
    "provenance": {"status": "published", "rule": "umum", "measure": "people",
                   "row_baseline": 765.0,
                   "note": "SADD 'Umum' affected-population baseline (jiwa)"}
  }
}
```

`affected_people=765` is the SADD `Umum` baseline (jiwa), kept distinct from
`affected_households` (adopted impact only) and `total_households` (Dukcapil
universum).

## 5. API / dashboard evidence

Route `GET /api/allocation/{admin_code}` (`services/allocation_api.py` →
`build_allocation`), invoked for `ID1103040015` against the published temp store:

```
status: published | admin_code: ID1103040015
document: {"published": true, "dataset": "fact_needs", "rows": 32,
           "batch_id": "sadd-20261201T073917-8b38cb", ...}
affected_people: {"value": 765.0, "measure": "people", "provenance": {"status": "published", ...}}
items: 16 | categories: ['estimasi', 'data_real', 'prediction']
```

Dashboard: `frontend/src/components/DetailAlokasi.jsx` fetches
`/api/allocation/{adm4}` and renders `inputs_basis.affected_people` in the
"Jiwa terdampak (SADD)" cell. After the `published`-status fix the 765 now
renders instead of "tidak tersedia". `vite build` succeeds.

### Aggregate isolation
- `fact_impact_kabupaten` rows have `granularity=="adm2"`; `integrated.py:155`,
  `calculator.py:571`, `needs_view.py:254` all skip non-`ADM4` rows, so a
  published kabupaten aggregate leaves village allocations byte-identical
  (regression test asserts equality before/after).

## 6. Regression tests

- Full suite: **535 passed** (`cd backend && python -m pytest tests/ -q`).
- New/updated:
  - `test_phase2ac_impact_ingestion.py::KabupatenImpactTest` — adm2 publishes only to `fact_impact_kabupaten`, absent from `fact_impact`; village allocation unchanged; adm2 record refused by the adm4 spec.
  - `test_phase2x_sadd_batch.py::test_parser_never_stamps_the_guessed_adm4` — parser leaves `adm4` unset.
  - `test_phase2x_sadd_batch.py::test_cross_village_block_baselines_are_quarantined` — divergent block baselines quarantine the file.
  - `test_phase2t_sadd_excel.py`, `test_phase2o_semantic_integrity.py` — retargeted away from the retired parser guess.

## 7. Remaining official-access decisions

1. **Production legacy `fact_needs`**: published doc `sadd-20261130T121947-e254c5` holds 64 rows all under the **legacy** `adm4=ID1101022001` (Kahat — the wrong village) from a pre-crosswalk import. The hardened path now binds the same payloads to `ID1103040015`. **Decision required**: retract the legacy doc via quarantine + documented republish under `ID1103040015` (no silent overwrite/delete of history).
2. **Dukcapil beyond Jawa Barat**: only Jabar 2020 exists locally. National coverage needs official Dukcapil access — not fabricated.
3. **BNPB/BPBD impact**: pipeline + isolated adm2 spec ready; needs an authorized BNPB/BPBD record set to actually populate.
4. **SADD village `1101022002` (Krueng Batee / `ID1103040013`)**: crosswalk-proven; import pending a corroborated export.

## 8. Phase 2AE — Legacy retraction + dynamic per-level SADD coverage

Phase 2AE closes item 1 of §7 and generalises the coverage view to every admin
level. Nothing here touches the 17-output model, Dukcapil/WorldPop/BNPB/BPBD,
or the Phase 2AD ADM4/ADM2 separation.

### 8.1 Legacy publication corrected (retract + republish)

- **Retracted** `sadd-20261130T121947-e254c5` — 64 rows were mis-bound to the
  legacy `adm4=ID1101022001` (Kahat). Retraction is `IntegrationStore.retract`
  (new, `integration/store.py`): it removes the selected rows from the published
  document, **backs the exact prior bytes up** to
  `backups/fact_needs/sadd-20261130T121947-e254c5.json` (+ verified `.sha256`),
  appends a `source:"retract"` audit line with the reason, replacement and actor,
  and writes a `meta.retractions[]` tombstone. Nothing is deleted.
- **Republished** the same payload (`sha 1edff262…`) under `--allow-reimport` as
  batch `sadd-20261201T081347-6292c0`; all 32 rows (×2 sections) carry the
  crosswalk-VERIFIED `adm4=ID1103040015` (Fajar Harapan). Ledger now holds a
  second `accepted` line for the same digest; the original line is untouched.
- **Republished** a genuine new commodity: `get-data-2.json`
  (`sha fae969b3…`, Air Minum / Liter, `need_7d` estimasi 107100) as batch
  `sadd-20261201T081719-3f5530` at its own period (`fetched_at 2026-11-26`).
  This grows the dynamic catalog to five items without a code change.
- **Quarantined** `sadd_getdata5b.json` (`sha 0a201bcb…`): same identity as
  `getdata5` but irreconcilably different estimasi values (e.g. Beras/Umum
  175 vs 1344) with no documented scenario or period difference. Not imported →
  fail-closed; the conflict is recorded here, not published.
- **Final published `fact_needs`**: 33 rows, all `adm4=ID1103040015`
  (`ID1101022001` count = 0), `meta.retractions` carries the legacy tombstone.

### 8.2 Dynamic per-level coverage

- `integration/region_catalog.py::coverage(document)` groups published rows by
  the admin level their code names (`desa/kecamatan/kabupaten/provinsi` from the
  digit count, never guessed from a row) and reports any absent level as
  `missing` + `unavailable` (never `0`). It is built from the published store,
  never a hardcoded list.
- `integration/needs_view.py` now emits `level` and `granularity` on each item
  and region, plus a `provenance` summary (source / measure_kind / …) on both
  `needs_overview` and `village_needs`; `index_by_region` still excludes any
  non-`adm4` row, so a province row can never appear as a village.

### 8.3 API / dashboard

- `GET /api/needs/coverage` → `region_catalog.coverage` (levels + `missing`).
- `GET /api/needs` / `GET /api/needs/{code}` carry `level`, `granularity`,
  `provenance`.
- `frontend/src/components/NeedsPanel.jsx` shows a level badge for non-desa
  regions and labels each region by its own level (Prov./Kab./Kec./Desa) so an
  adm1–adm3 record is never rendered as a village.

### 8.4 Verification

- `python -m pytest tests/test_phase2ae_sadd_coverage.py` — **9 passed**.
- Existing SADD suites (`2t/2u/2x/2y`) — **66 passed**.
- Live store: `needs_coverage()` → `{desa:1, kecamatan:0, kabupaten:0,
  provinsi:0}`, missing `[kecamatan, kabupaten, provinsi]`; `needs_index()`
  region = `ID1103040015 / desa / adm4`; `build_allocation('ID1103040015')`
  → `published`, `items_total 17` model outputs + dynamic SADD items including
  `air_minum`.

---

## Phase 2AE — Retract & correctly republish the known-bad SADD publication

The publication `sadd-20261130T121947-e254c5` carried 64 rows all bound to the
legacy `adm4 = ID1101022001`, which is the *BPS* village Desa Kahat (Simeulue),
not the Kemendagri village the export names (Fajar Harapan, Kluet Utara, Aceh
Selatan). It was retracted through the store's own mechanism — a `meta.retractions`
entry recording actor, reason, retracted row count (`64`), and the replacement
batch — rather than deleted.

- Replacement batch: `sadd-20261201T081347-6292c0`, published under the
  crosswalk-VERIFIED `adm4 = ID1103040015` (Fajar Harapan). Crosswalk proof:
  `1101022001 -> ID1103040015`. The old archive, backup and ledger line are
  retained; the retraction is traceable from the live `meta.retractions`.
- A conflicting duplicate export (`getdata5b`, sha `5a5f…`, same identity,
  divergent values) was fail-closed quarantined under
  `integration_store/quarantine/getdata5b-20261201/` with a `quarantine.json`
  recording its sha, reason and the replacement batch.
- The Air Minum export (`get-data-2`, sha `faa86…`) was republished as its own
  batch `sadd-20261201T081719-3f5530` — a union, not a replacement — so the
  Phase 2AD `765 kg beras` baseline and the 17-output model are untouched.

Live state after 2AE: `fact_needs` = 33 rows, **all** `admin_code = ID1103040015`,
`granularity = adm4`; commodities `beras_kg ×8, bahan_pokok_lainnya_kg ×8,
lauk_pauk_kkal ×8, siap_saji_paket ×8, air_minum ×1`; one retraction recorded.

## Phase 2AF — Explicit geographic coverage + administrative fallback

### Design
- New module `integration/region_hierarchy.py`: builds provinsi / kabupaten /
  kecamatan / desa code→name maps from the repository's own boundary file
  (`data/batas_desa/IDN_Final_WGS84.parquet`, the same source `registry` trusts).
  Levels are kept in separate maps, so a province name can never answer for a
  kabupaten. Codes are read from the file, never invented. A compact cache is
  written to `integration_store/registry/region_hierarchy.json`
  (34 provinsi, 522 kabupaten, 7 069 kecamatan, 81 912 desa).
- `ancestor_codes()` / `fallback_chain()` derive the ancestor chain purely from
  the code's digits (2/4/7/10). No code is padded or guessed.
- `needs_view.index_by_level()` files each published row under the level its
  `admin_code` names; a province row lands under `provinsi`, never `desa`.
- `needs_view.fallback_for()` walks the ancestor chain (kecamatan → kabupaten →
  provinsi) and returns the nearest ancestor that actually carries published
  rows, labelled with its own level, origin code, name, period
  (`fetched_at`, `measure_kind`) and provenance. It is returned as a separate
  `fallback` block: records keep the *ancestor's* `admin_code`, `requested_code`
  is the village, so a fallback is always visibly not the village.
- `village_needs()` now returns `local` (the region's own rows) and `fallback`
  (separate). A region with no rows anywhere is `no_records`, never zeros.

### Isolation
- Fallback is display-only. `services/region_allocation.py` reads only
  `needs_view.index_by_region` (village-only, drops `granularity != adm4`); the
  fallback path is never imported into the allocation maths or the 17 outputs.
- `services/needs_api.py` `GET /api/needs/{code}` returns `local` + `fallback`;
  `GET /api/needs/coverage` reports per-level coverage with `missing` naming
  each absent level (`unavailable`, not `0`).
- `frontend/src/components/NeedsPanel.jsx` renders a region's local items, and
  when there are none shows the fallback at its own level with an explicit
  "not this village's number" note plus source period; unavailability reads as
  text, never `0`.

### Coverage findings (live store)
- Only `desa` has rows: 1 region (`ID1103040015`). `kecamatan`, `kabupaten`,
  `provinsi` have **no published rows** and are reported `missing`
  (`no rows published at this level`). No coarser source has been ingested, so
  no fallback currently resolves — the honest answer is `no_records`, not a
  fabricated ancestor figure.
- Access requirements: SADD data is manual-export from
  `inalogpal.bnpb.go.id/sadd/` (authorization gate E1); no login/CAPTCHA/robots
  bypass is performed. Coarser-level SADD exports are not yet obtained.

### Files changed
- `backend/integration/region_hierarchy.py` (new)
- `backend/integration/needs_view.py` (`index_by_level`, `fallback_for`,
  `village_needs` local/fallback, period summary)
- `backend/services/needs_api.py` (contract docs; error payload carries
  `local`/`fallback`)
- `frontend/src/components/NeedsPanel.jsx` (fallback block, local/fallback split)
- `frontend/src/styles/NeedsPanel.css` (fallback note styles)
- `backend/tests/test_phase2af_fallback.py` (new)
- `backend/tests/test_phase2x_sadd_batch.py` (assertions updated to the
  `local`/`fallback` shape)

### Test results
- `pytest tests/test_phase2af_fallback.py` → 7 passed.
- `pytest tests/test_phase2af_fallback.py tests/test_phase2x_sadd_batch.py
  tests/test_phase2u_sadd_dynamic.py tests/test_phase2t_sadd_excel.py
  tests/test_phase2y_dynamic_allocation.py` → 73 passed.
- `vite build` → success (770 modules).
- Regressions pinned: pointer never fabricated from `"ID"+kode`; every
  republished row `adm4 == ID1103040015`; a province row never indexed as a
  village; fallback labelled at its own level and never attributed to the
  village; absence is `no_records`/`None`, never `0`; old publication
  retraction traceable in `meta.retractions`.
