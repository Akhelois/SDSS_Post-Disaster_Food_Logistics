# Phase 2M — Full-Stack Recovery Implementation Report

Date: 2026-12-18. Evidence is DOM/API/network text; no screenshot was sent to a
model. Every number below was measured on this machine in this session.

## 1. Root causes found

| Symptom | Root cause | Evidence |
|---|---|---|
| `ERR_CONNECTION_REFUSED`, `Gagal Memuat Data Wilayah`, service exit 1 | Three different servers fought for `:8000`: a `nohup` server I started earlier, then a stale `uvicorn --reload` tree (PID 34716/33436). The supervised service could not bind. | `netstat` showed `LISTENING` owned by a process whose command line was `uvicorn main:app --reload`; the supervised pid was gone |
| `timeout of 30000ms exceeded` | `GET /` rebuilt the 8 MB payload inline on every scheduler write (2 min), and each 12 s poll re-downloaded all of it | build measured 8,2 s in-process; payload 8,0 MB |
| `maxTextureDimension2D` of undefined | deck.gl reads the device during layer setup; no capability probe or boundary existed | probe added; error text now surfaces instead of killing the tree |
| Evaluation slow (20–49 s) | 214-head model evaluated inside the request | warm request now 0,22–1,8 s |
| API process 8,7 GB RAM | TensorFlow bound a CUDA context in the web process for a 214-head graph plus a 189 MB UNet | `CUDA_VISIBLE_DEVICES=""` set before TF import: 3,2 GB |
| `403 Access blocked` from OSM tiles | direct scraping of `tile.openstreetmap.org` by an application | policy-compliant Esri + Stadia sources with attribution; all tiles 200 |
| Blank right panel on first load | `data` was `null` until the 8 MB payload arrived, and the panel rendered before it | 847 cards now render after load |
| `damage` panel had mask only | no pre/post crop was written | pre/post/overlay/mask now saved and served |

## 2. Files changed

New:
- `integration/building_batch.py` — resumable national driver (size-ordered)
- `integration/registry_index.py` — paginated registry with village bounds
- `integration/dnn_batch.py`, `integration/dnn_lookup.py`
- `integration/coverage_batch.py`, `integration/coverage_lookup.py`
- `integration/building_tiled.py`, `integration/damage_eval.py`,
  `integration/dnn_actual.py`

Modified:
- `main.py` — CPU-only TF, gzip, ETag/304, stale-while-revalidate, single-flight
  build, startup warmup, `raw_points` de-duplication
- `services/allocation_api.py` — damage `{pre,post,mask,overlay}`, building
  GeoJSON, coverage, registry, DNN/segmentation summaries
- `services/region_evaluation.py` — building/damage/coverage/batch blocks,
  artefact caches, `allocation_lookup`
- `integration/adm4_prediction.py` — writes pre/post/overlay crops
- `integration/damage_eval.py` — four artifact kinds
- `integration/needs_view.py` — content-based cache key
- `frontend/src/components/DeckMap.jsx` — WebGL probe + boundary, derived theme,
  village-bounds fitting, ref-free tooltip, compliant basemap with fallback
- `frontend/src/components/RegionEvaluation.jsx` — request cancellation,
  `BatchPredictionPanel`, `SegmentationCaveats`, pre/post/overlay figures
- `frontend/src/components/EvaluationCharts.jsx` — `PredictionBars`
- `frontend/src/App.jsx` — ETag polling, single-flight, abort, honest errors,
  national registry search, `bounds` plumbing
- `frontend/src/components/MetricCards.jsx` — integer population
- `frontend/src/styles/App.css` — fallback, registry, caveats, prediction bars,
  three-up damage grid

## 3. Endpoints verified (body, not just status)

| Endpoint | Result |
|---|---|
| `GET /` | 200, 1,25–1,8 s, 8,26 MB; repeat with `If-None-Match` → **304, 0,03 s, 0 B** |
| `/api/allocation/registry/adm4?q=ID1371110021` | 1 match; `?q=terawan` 1; `?q=kuta badung` 17; `?q=loli oge` 2 |
| `/api/allocation/evaluation/{adm4}` | 200 for 6 pilots + 8 random villages, 0,22–1,8 s |
| `…/mask/{building,overlay}` | 200, 303 KB – 4,4 MB PNG |
| `…/building/geojson` | 200, 8,4 MB |
| `…/damage/{scene}/{pre,post,mask,overlay}` | 200, 134 / 124 / 0,6 / 124 KB |
| `/api/allocation/coverage/summary` | 81.912 / 33 / 38 / 81.912 |
| `/api/allocation/dnn/summary` | 81.912 predictions, 86 informative heads |
| `/api/allocation/segmentation/summary` | 33 villages in building index |

## 4. Coverage

| Dimension | Count |
|---|---|
| ADM4 with an evaluation record | **81.912 / 81.912** |
| With population (WorldPop 2025) | 81.912 |
| With footprint inventory | 81.912 |
| With building segmentation | **33** (31 at z18, 2 at z16), 27 with area > 0 |
| With damage segmentation | **38** (all Palu villages holding a real xBD pair) |
| With batch DNN prediction | **81.912**, 0 without input, 86 heads non-zero |
| With comparable ground truth | **0** — no village-level GT exists in the repo |

Random-village sample (8 of 81.912, every 3.000th record): all 200, 0,32–0,78 s,
`PREDICTION_AVAILABLE` batch, identity correct.

## 5. Five pilots + Loli Oge (live API)

| ADM4 | Desa | Pop | Building | Damage | DNN |
|---|---|---|---|---|---|
| `ID1371110021` | Lubuk Buaya | 21.507 | 1.356 polys, 1.032.119 m² | NO_VERIFIED_PAIR | 83 heads |
| `ID6208021004` | Terawan | 8.274 | 1.616 polys, 706.518 m² (z16) | NO_VERIFIED_PAIR | 83 heads |
| `ID8106010010` | Waesala | 9.263 | 2.422 polys, 1.910.237 m² (z16) | NO_VERIFIED_PAIR | 83 heads |
| `ID3671042002` | Gebang Raya | 34.624 | 2.272 polys, 430.063 m² | NO_VERIFIED_PAIR | 83 heads |
| `ID5103020003` | Kuta | 32.984 | 3.870 polys, 2.343.111 m² | NO_VERIFIED_PAIR | 83 heads |
| `ID7205080013` | Loli Oge | 3.096 | none (no record) | **6 scenes, 556 px, 2.216,8 m²** | 82 heads |

## 6. Visualisation proof (DOM)

Per village, six sections render: Segmentasi Bangunan, Segmentasi Kerusakan,
Riwayat Model Produksi, Evaluasi DNN Logistik, Prediksi Batch Nasional, SADD.

| Village | Sections | Prediction bars | Images loaded | Warnings |
|---|---|---|---|---|
| Lubuk Buaya | 6 | 12 | 2 | 1 |
| Terawan | 6 | 12 | 2 | 4 |
| Waesala | 6 | 12 | 2 | 4 |
| Gebang Raya | 6 | 12 | 2 | 2 |
| Kuta | 6 | 12 | 2 | 2 |
| Loli Oge | 6 | 12 | **4** (pre, post, overlay, mask @256×256) | 1 |

Map: selecting Kuta from the national registry moved the basemap from z7 to
**z13** (bounds fit), canvas alive, no fallback. Tab switching 5× kept 2 canvases.

Layout 1440 / 1024 / 768: document overflow **0**, panel overflow **0**, all 12
bars visible at every width.

Console steady state: **0 errors, 0 failed API requests**. The `ERR_ABORTED`
entries seen only during `reload()` are the cancelled in-flight poll, not errors.

## 7. Honesty surfaced in the UI (not smoothed over)

- Terawan: `2,39 m/px` (zoom reduced to fit the tile budget), `p̄ 0,0038`,
  area `172%` of the independent footprint — three warnings under the mask.
- Waesala/Kuta: "footprint release contains no buildings for this village, so no
  independent comparison exists".
- Every DNN page: water `0,062 L/jiwa` vs Sphere ≥15 L/jiwa → explicit
  "skala output tidak masuk akal" warning with the computed ratio.
- Batch panel states which heads are zero everywhere and that this is a
  prediction, not an accuracy claim.

## 8. Tests, build, lint

- `pytest tests/` → **900 passed, 1 skipped, 2 failed** (315 s). The two are
  `test_phase2v_needs_downstream.py` (item count, missing-value-not-zero) and
  reproduce with `needs_view.py` stashed — pre-existing, not caused here.
- Focused suites (`2ah`, `2ag`, `2af`, `2ai`) → 43 passed.
- `vite build` → success. ESLint: 5 errors, all pre-existing patterns
  (react-refresh export rule in `RegionEvaluation.jsx`, set-state-in-effect in
  existing components).

## 9. Resources

| | Before | After |
|---|---|---|
| API process RAM | 8,7 GB | **3,2 GB** |
| Disk free (C:) | 39 GB | 59 GB |
| `integration_store` | 22 GB | 2,6 GB |

Deleted this phase: `integration_store/segmentation/imagery_catalog.json`
(166 MB, written by `national_segmentation` but read by nothing — verified by
grep across `main.py`, `services/`, `tests/`). Earlier phases removed 15 legacy
checkpoints (8,3 GB), 4 model backups, 6 npz caches (2,5 GB), 601 footprint
tiles (4,6 GB), 2.190 old SADD backups (5 GB), the STAC catalog (403 MB), 120 MB
of scratch pickles, notebook backups, and the imagery tile cache (75 MB).

Kept: production models, active DNN, experiment models + reports, published
`fact_needs`/`fact_population`/`fact_households`, ADM4 boundaries, `training/`
(8,1 GB), the 1,5 GB national DNN batch, `coverage/` (80 MB),
`adm4_segmentation.jsonl` (250 MB, still referenced by `region_evaluation`).

## 10. Remaining limitations (technical reasons)

1. **Building segmentation: 33 of 81.912 villages.** Measured cost: 0,164 s per
   tile, 5,8 M tiles at z16 nationally ≈ 250 h of downloads; 25 villages took
   111,9 s. The driver `integration/building_batch.py` is resumable and ordered
   by village area, so it fills progressively without touching a request path.
2. **Damage: 38 villages.** Only Palu villages have real xBD pre/post pairs in
   `training/images`; the other 81.874 have no pair, so no mask is invented.
3. **DNN scale is not operational** (0,4–1,0% of Sphere minima; water:rice
   ratio 2,83 vs 7,14). It is labelled in the UI. The v2 candidate
   (`v20261217_221340`) is `promoted: false` with median R² −3,40 and was not
   promoted; production weights unchanged.
4. **Zero village-level ground truth** for either segmentation task, so no
   accuracy metric is claimed per village.
5. Waesala/Terawan run at z16 (2,39 m/px) because z18 needs 26.000 tiles for a
   25 km village; the degraded resolution is recorded in every record.
6. Two pre-existing pytest failures in `test_phase2v_needs_downstream.py`.

## 11. Not done (deliberate)

No MCDA weight, threshold, 17-output or production-model change; no synthetic
actual/ground-truth data; no commit or push.
