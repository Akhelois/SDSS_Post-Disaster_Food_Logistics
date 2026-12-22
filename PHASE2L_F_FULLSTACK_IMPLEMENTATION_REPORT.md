# Phase 2L-F — Full-Stack Implementation Report

Date: 2026-12-18. Scope: dashboard timeout, WebGL init, per-ADM4 segmentation and
DNN evaluation, national coverage batch, storage. Verified with live API calls,
browser DOM measurements and pytest. No screenshots were fed to a model.

## 0. TL;DR

| Symptom | Root cause | Status |
|---|---|---|
| `AxiosError: timeout of 30000ms` at `App.jsx:317` | `GET /` rebuilt an 8–9 MB payload inline whenever the scheduler touched `sdss_result.geojson` (every 2 min), and every 12 s poll re-downloaded all of it | Fixed: stale-while-revalidate + single-flight build + ETag/304 + gzip + per-zone `raw_points` removed |
| `Cannot read properties of undefined (reading 'maxTextureDimension2D')` | deck.gl touches the WebGL device during layer setup; no capability probe and no boundary existed, so a failed context killed the render tree | Fixed: WebGL probe, `MapErrorBoundary`, `onError` hook, honest `map-fallback` panel |
| Evaluation had no building overlay | Village bbox was resampled into one 256×256 tile (≈97 m/px); the model saw nothing | Fixed: tiled high-res inference (`building_tiled.py`) |
| DNN ran inside each request | 214-head artefact evaluated per page open | Fixed: national batch (81.912 records) + byte-offset lookup |
| 81.912 ADM4 not searchable | no registry endpoint | Fixed: paginated `registry/adm4` |
| Population decimals | `MetricCards` printed raw value | Fixed: `3.506.410 jiwa` |

## 1. Files audited

**Frontend (`frontend/src`)** — `App.jsx`; `components/` ×13 (`DashboardSummary`,
`DeckMap`, `DetailAlokasi`, `EmergencyLoadingScreen`, `EvaluationCharts`,
`LeftSidebar`, `LoadingOverlay`, `LoadingSkeleton`, `LogisticsTable`,
`MetricCards`, `NewsPanel`, `RegionEvaluation`, `SidebarHeader`); `styles/` ×18;
`data/` ×3 (`regionEvaluation.json`, `georeferenceAudit.json`,
`modelMeasured.json`); `package.json`, `vite.config.js`, `eslint.config.js`.
No `pages/`, no `services/`, no `hooks/` — the app is a single-page shell with
component-level fetching.

**Backend (`backend`)** — `main.py`; routers `services/needs_api.py`,
`services/allocation_api.py`; services `region_evaluation`, `region_allocation`,
`region_prediction`, `logistics`, `geodata`, `population`, `golden_time`,
`itemized_logistics`, `petabencana`; `integration/` ×49; `pipeline/` ×4;
`scheduler/runner.py`; `core/disaster.py`, `core/zone_builder.py`; `config.py`;
`tests/` ×47.

## 2. Files changed

New:
- `integration/building_tiled.py` — tiled building segmentation
- `integration/damage_eval.py` — xBD damage block + mask serving
- `integration/dnn_actual.py` — model vs reported-need comparison
- `integration/dnn_batch.py` — national prediction batch
- `integration/dnn_lookup.py` — byte-offset lookup
- `integration/coverage_batch.py` — 81.912 ADM4 coverage records
- `integration/coverage_lookup.py` — byte-offset lookup
- `integration/registry_index.py` — paginated national registry

Modified:
- `main.py` — gzip, ETag, background rebuild, single-flight, startup warmup,
  `raw_points` de-duplication
- `services/allocation_api.py` — damage/geojson masks, coverage, registry, DNN and
  segmentation summaries
- `services/region_evaluation.py` — building/damage/coverage/batch-DNN blocks,
  artefact caches, `allocation_lookup`
- `integration/needs_view.py` — content-based cache key (was `id(document)`)
- `frontend/src/App.jsx` — ETag polling, single-flight, abort, honest errors,
  registry search, dead-code removal
- `frontend/src/components/DeckMap.jsx` — WebGL probe, boundary, derived theme,
  ref-free tooltip
- `frontend/src/components/RegionEvaluation.jsx` — cancellation, batch panel,
  `SegmentationCaveats`
- `frontend/src/components/MetricCards.jsx` — integer population
- `frontend/src/styles/App.css` — fallback, registry, caveats
- `tests/test_phase1h_snapshot_provenance.py`, `tests/test_phase2a.py`,
  `tests/test_phase2a_sadd_empty_state.py` — assertions updated to the new
  contracts (source-text pins replaced by behaviour-level checks)

## 3. Endpoint latency (measured, warm server)

| Endpoint | Before | After |
|---|---|---|
| `GET /` first | 6,8–36,9 s (after every scheduler write) | 1,5–1,8 s (warmed at startup) |
| `GET /` 12 s poll | 1,8 s + 8,0 MB | **0,025 s, 304, 0 bytes** |
| `GET /api/allocation/evaluation/{adm4}` | 20–49 s | **0,33–0,9 s** |
| `GET /api/allocation/registry/adm4?q=…` | did not exist | 0,44 s (first), 0,005 s paged |
| `GET /api/allocation/coverage/summary` | did not exist | 0,017 s |
| `GET /api/allocation/dnn/summary` | did not exist | 0,005 s |

## 4. Coverage

| Dimension | Result |
|---|---|
| ADM4 records | 81.912 / 81.912 (`coverage/adm4_evaluation.jsonl`, 101 MB, built 4,8 s) |
| Population (WorldPop 2025) | 81.912 |
| Footprint inventory | 81.912 |
| Building segmentation | 5 (pilot set only) |
| Damage segmentation | 38 (all Palu villages with a real xBD pre/post pair) |
| DNN batch prediction | **81.912 / 81.912**, 0 without input, 500,6 s |
| DNN heads with non-zero output | 86 of 214 nationally (83–85 per village) |
| Ground-truth comparison exists | 0 villages (no village-level GT in the repo) |

## 5. Five pilot villages (live API, 2026-12-18)

| ADM4 | Desa | Populasi | Mask px | Luas terdeteksi | Poligon | m/px | p̄ | Footprint | Rasio |
|---|---|---|---|---|---|---|---|---|---|
| `ID1371110021` | Lubuk Buaya | 21.507 | 2.894.895 | 1.032.119 m² | 1.356 | 0,597 | 0,1723 | 3.322 bld / 750.508 m² | 138% |
| `ID6208021004` | Terawan | 8.274 | 124.063 | 706.518 m² | 1.616 | **2,386** | **0,0038** | 2.481 / 411.687 m² | **172%** |
| `ID8106010010` | Waesala | 9.263 | 335.830 | 1.910.237 m² | 2.422 | **2,385** | **0,0066** | 0 / 0 | n/a |
| `ID3671042002` | Gebang Raya | 34.624 | 1.220.107 | 430.063 m² | 2.272 | 0,594 | 0,1743 | 3.480 / 873.981 m² | 49% |
| `ID5103020003` | Kuta | 32.984 | 6.725.229 | 2.343.111 m² | 3.870 | 0,590 | 0,2488 | 0 / 0 | n/a |

Each returned: identity, population + source/year, mask/overlay/GeoJSON paths,
model name and test metrics, polygon count, probability statistics, threshold,
independent footprint check, damage status, and the batch DNN record with its
feature vector.

**Damage for all five:** `NO_VERIFIED_PAIR` — none is inside an xBD scene.
Damage masks exist for 38 Palu villages; e.g. `ID7205080013` Loli Oge —
556 px / 2.216,8 m², 6 scenes, georeferenced WGS84, served at
`…/evaluation/ID7205080013/damage/palu-tsunami_00000001` (200, 639 B PNG,
256×256 rendered in the browser).

## 6. Damage model evidence (Phase E)

- Label rule `mask >= 2` (minor/major/destroyed); old `mask > 0` produced
  173.800.360 positive px instead of 45.564.544.
- Split `sha256(scene_id) 70/15/15`, no scene in two splits; **423** test scenes.
- Dice 41,29% · IoU 35,08% · Precision 46,95% · Recall 66,90% · F1 46,02%.
- Per-class recall: minor 51,98%, major 68,86%, destroyed 63,70%.
- Input dependence: zero-input diff 0,0031, random-input 0,0109 — the model
  responds to its input (unlike `model_sdss.h5`, verdict `MODEL_INPUT_INVARIANT`,
  positional variance 99,977%).
- No village-level GT exists, so no village accuracy is claimed.

## 7. DNN audit — what is actually true

Measured on the active artefact `v20261209_060357` (4 inputs → 214 heads):

| Probe | Result |
|---|---|
| Determinism | max abs diff 0,0 |
| population 0 → 1.000.000 | 208 → 55.823 (monotone, proportional) |
| households +500 | max diff 42,0 (responds) |
| affected_kk/damage_count +500/+120 | **max diff 1,46e11** → confirmed untrainable, always fed 0,0 |
| heads ever non-zero | 86 of 214; 83–85 per village |
| Dukcapil coverage | 5.957 of 81.912 villages (7,3%) → 0,0 constant elsewhere |

**Scale defect (found, not fixed):** outputs are ~0,4–1,0% of Sphere minima.

| Item | Model per person / 7 d | Sphere 2018 | Ratio |
|---|---|---|---|
| Air minum | 0,062 L | ≥15 L | 0,4% |
| Beras | 0,022 kg | 2,1 kg | 1,0% |

The ratio water:rice is 2,83 versus the standard's 7,14, so it is not one global
scale factor either. The UI now states this with the exact numbers next to the
table instead of presenting the rows as usable allocations.

Candidate v2 (`v20261217_221340`, province-grouped split, population+households)
has median R² −3,40 over 101 defined targets, 32 targets above 0,3, and is
`promoted: false`. Production was **not** replaced.

## 8. Frontend verification (DOM, text)

- `/` → 843 zone cards, 2 canvases, no `map-fallback`, telemetry
  `3.751.394 … jiwa` (integer, Indonesian format).
- Tab switching 5× (`Matriks → Audit → Peta → Matriks → Peta`): canvases stay 2,
  no fallback, camera preserved.
- Registry search: `kuta badung` → `17 cocok` (Benoa, Canggu, Dalung, Jimbaran,
  Kedonganan, Kerobokan…); `ID5103020003` → 1 hit; clicking it opens Detail
  Alokasi for **Kuta**, panel shows `Populasi 32.984 jiwa · worldpop 2025`,
  `Bangunan terdeteksi 2.343.111 m²`.
- Kuta evaluation sections: Segmentasi Bangunan, Segmentasi Kerusakan (xBD),
  Riwayat Model Produksi, Evaluasi DNN Logistik, Prediksi Batch Nasional,
  Kebutuhan Bantuan SADD.
- Batch table rows: `air minum / umum / 7 hari / 2.042,56 liter`,
  `lauk pauk kkal / umum / 7 hari / 800,83 kkal`, …
- Terawan caveats rendered: resolution 2,39 m/px, p̄ 0,0038, ratio 172% of
  footprint.
- Kuta caveats: no footprint reference; water 0,062 L/jiwa vs Sphere ≥15.
- Images: overlay 1183×1600, mask 8704×11776, both `naturalWidth > 0`.
- Layout at 1440 / 1024 / 768: doc overflow **0**, panel overflow **0**,
  figures 457 / 976 / 720 px.

## 9. Tests, build, lint

- `pytest tests/` → **900 passed, 1 skipped, 2 failed**. The 2 failures
  (`test_phase2v_needs_downstream.py::DynamicItemsTest::test_item_count_follows_the_payload`,
  `…::SectionsAndProvenanceTest::test_missing_value_is_not_zero`) reproduce with
  `needs_view.py` stashed — pre-existing, unrelated to this phase.
- Focused suites: `test_phase2ah_validated_predictions`, `test_phase2ag_evaluation_honesty`,
  `test_phase2af_fallback`, `test_phase2ai_buildings_and_models` → 43–64 passed.
- `vite build` → success (~0,6–1,0 s). ESLint: 3 errors remain, all pre-existing
  in `App.jsx`/`DeckMap.jsx` (react-refresh export rule, set-state-in-effect on
  existing hover effects).

## 10. Storage

| | Before | After |
|---|---|---|
| C: used | 437 GB | 417 GB |
| C: free | 39 GB | 59 GB |

Removed (all regenerable or duplicated): 15 legacy `model/checkpoints/*.h5`
(8,3 GB), 4 `model/backup` snapshots, 6 `.npz` training caches (2,5 GB),
601 footprint tiles (4,6 GB, inventory JSONL kept), 2.190 old `fact_needs`
backups (5 GB, newest + published kept), STAC `catalog/` (403 MB), 120 MB of
scratch pickles, `model/train_model.ipynb.backup{,2}`, `__pycache__`,
`.pytest_cache`, `node_modules/.vite`, `dist`, and the 75 MB image tile cache
(masks, overlays, GeoJSON and records kept).

Kept: `model_sdss.h5`, `model_logistics.h5`, active `dynamic_dnn_v20261209_060357`,
building/damage experiment models + reports, published `fact_needs` /
`fact_population` / `fact_households`, ADM4 boundaries, `training/` (8,1 GB),
`dnn_batch/` (1,5 GB national predictions), `coverage/` (101 MB).

Current footprint: `integration_store` 2,8 GB, `model` 235 MB, `training` 8,1 GB.

## 11. Endpoints (contracts verified by body, not status)

| Endpoint | Body |
|---|---|
| `GET /` | `disaster_info`, `metrics`, `total_logistics`, `snapshot`, `map_data.red_zones[843]`, `raw_points[12.4k]`, ETag |
| `GET /api/allocation/registry/adm4` | `total`, `matched`, `limit`, `offset`, `rows[]`, `has_more` |
| `GET /api/allocation/coverage/{adm4}` | identity, population, footprint, building/damage status, legacy verdict |
| `GET /api/allocation/coverage/summary` | counts for 81.912 |
| `GET /api/allocation/dnn/summary` | `with_prediction`, `informative_heads`, `model_version`, `top_heads` |
| `GET /api/allocation/segmentation/summary` | `building.villages`, damage experiment |
| `GET /api/allocation/evaluation/{adm4}` | identity, badges, `cnn`, `damage`, `dnn` (+`batch`,`reported_reference`), `sadd`, `building`, `coverage`, `mcda` |
| `GET …/evaluation/{adm4}/mask/{building\|overlay}` | PNG (200, 303 KB – 4,4 MB) |
| `GET …/evaluation/{adm4}/building/geojson` | GeoJSON (200, 8,4 MB for Gebang) |
| `GET …/evaluation/{adm4}/damage/{scene}` | PNG (200, 639 B) |

## 12. Remaining limitations

1. **Building segmentation covers 5 villages, not 81.912.** At z18 a 25 km
   village needs 26.000 tiles; the tile budget forces z16 there, which is why
   Terawan/Waesala report 2,39 m/px, p̄ < 0,01 and a 172% area overshoot. The UI
   states this; the fix is a native Sentinel-2/Landsat STAC re-fetch, blocked by
   the Planetary Computer 403 (`The GeoCatalog does not sign this container`).
2. **DNN output scale is not usable** (0,4–1,0% of Sphere minima, ratio mismatch
   water:rice 2,83 vs 7,14). Labeled in the UI. Fixing it requires retraining on
   real targets; v2 candidate exists but is not promoted.
3. **No village-level ground truth** for either segmentation task in Indonesia,
   so 0 villages have accuracy metrics. No value was invented.
4. **The API process was restarted externally three times** (exit
   `0x40010004`, then exit 1 twice). The first two were the harness hour limit;
   the third was a port conflict: an earlier `nohup` server I launched while
   diagnosing the timeout held `:8000`, so the supervised service could not bind
   and exited. The orphan was stopped and the supervised service now owns the
   port (`ready`, pid 22504). Endpoints re-verified after the restart: `/`
   1,35 s, poll 304 in 0,19 s, evaluation 0,33–10 s, registry 0,11 s warm.
5. **2 pre-existing pytest failures** in `test_phase2v_needs_downstream.py`
   (see §9), untouched by this phase.
6. `m/px` for Waesala/Terawan and the footprint `0` reference for Waesala/Kuta
   are real disagreements, displayed rather than smoothed.

## 13. Not done (deliberately)

No MCDA, threshold, 17-output or production-model change; no national building
batch (storage/plan gate); no commit or push.
