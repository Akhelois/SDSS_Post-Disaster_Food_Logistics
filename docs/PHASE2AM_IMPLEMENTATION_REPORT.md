# Phase 2AM Implementation Report — Detail Alokasi UI, SADD–DNN Pipeline, Dukcapil–WorldPop Reconciliation & Startup Performance

## 1. Files Modified & Created

| File | Purpose |
| --- | --- |
| `frontend/src/components/DetailAlokasi.jsx` | Sticky header/identity, dedicated vertical scroll, human-readable category/subgroup labels, distinct Desa vs Fallback (`Data SADD <Tingkat> — <Wilayah>`) display, `KK Estimasi Terkoreksi` in `BasisBlock`, zero emoji/decorative icons |
| `frontend/src/styles/DetailAlokasi.css` | Dedicated `.da-body-scroll` container (`max-height: min(68vh, 560px)`), sticky `.da-sticky-top` & `.da-table thead th`, visible scrollbar, zero nested vertical scroll |
| `backend/integration/sadd_dnn_dataset.py` | Versioned & fingerprinted SADD → DNN dataset builder (`build_sadd_dnn_dataset`) and read-only evaluation gate (`evaluate_dnn_against_sadd`) using `model_logistics.h5` only |
| `backend/services/region_allocation.py` | Transparent Dukcapil–WorldPop KK reconciliation (`reconcile_dukcapil_worldpop`, `_dukcapil_population_for`) keeping official Dukcapil KK separate |
| `backend/services/logistics.py` | National `fact_population` (81,916 WorldPop 100m rows) lookup in `calculate_priority_scores` before `Estimasi KK` fallback |
| `backend/services/geodata.py` | Fast GeoJSON parsing via `json.load` + `gpd.GeoDataFrame.from_features` |
| `backend/main.py` | Propagated `ADM4_PCODE` from `sjoin` into `rz_data`, background pre-warming of `get_dashboard_data()`, and 30s delayed background scheduler start |
| `backend/tests/test_phase2am_integration.py` | Acceptance tests for zero/null handling, desa/kecamatan/kabupaten fallback, Dukcapil–WorldPop reconciliation, and SADD–DNN dataset versioning |

---

## 2. Detail Alokasi UI, Scroll & Layout

- **Single unified panel**: No separate "Kebutuhan per Wilayah" panel was created; all SADD details, fallback, estimates, data real, DNN predictions, and variance remain inside `DetailAlokasi`.
- **Readable labels**: `DetailAlokasi.jsx` displays `item_name` / `item_label` and `recipient_group` / `subgroup_label` (falling back to `humanizeSlug` only when labels are absent) instead of internal slugs like `bahan_pokok_lainnya_kg`.
- **Dedicated vertical scroll**: `.da-panel` constrains height to `min(68vh, 560px)` with `.da-sticky-top` fixed at the top and `.da-body-scroll` (`overflow-y: auto; overflow-x: auto; scrollbar-gutter: stable`) providing an independent vertical scrollbar and sticky table headers (`thead th`) without scrolling the entire page or introducing nested vertical scrollbars.
- **Frontend production build**: `vite build` in `frontend/` passed in `587ms` (`dist/index.html`, `dist/assets/index-CRkYS2rW.js`).
- **Browser visual check note**: Chrome remote debugging (`DevToolsActivePort`) was not active on the local profile, so automated browser attachment could not capture a screenshot; live HTTP endpoints (`http://127.0.0.1:8000/` and `http://127.0.0.1:5174/`) and the production Vite build were verified directly.

---

## 3. SADD → DNN Pipeline Integration

### Audit of Prior State
Previously, `fact_needs` (`inalogpal_sadd`) was only read by `needs_view.py` and `region_allocation.py` for the Allocation API, while `training_loader.py` only consumed `calculated_features.csv` from `sdss_calculator`.

### Implemented Flow (`backend/integration/sadd_dnn_dataset.py`)
`InaLogPal API → fact_needs → build_sadd_dnn_dataset → Versioned Dataset + Manifest → evaluate_dnn_against_sadd → model_logistics.h5`

Verified live execution on published `fact_needs`:
- **Dataset version**: `sadd-dnn-20261204T115845-84ec32-62e3a50aa4d5`
- **Dataset SHA-256**: `62e3a50aa4d5e58571edb492661e0e702d42399b93d46bfd77464e292137054f`
- **Raw `fact_needs` rows**: `122,762`
- **Valid `adm4` rows admitted**: `112,689` (`8,998` coarse `adm1`–`adm3` rows excluded; `1,075` duplicate keys excluded)
- **Villages**: `1,844` total (`590` mapped to `CALC_ITEMS` model output columns; `71` SADD categories; `18` subgroups)
- **Model contract**: `model_logistics_dnn` (`model_logistics.h5`, 7 inputs → 17 outputs). ANN/MLP and DCN are excluded.
- **Training & evaluation status**: `supervised_training_eligible_villages: 0`, `data_ready_for_supervised_training: false`, `retraining_triggered: false`, `production_model_replaced: false`, `acceptance_status: "blocked_no_observed_impact_or_reported_target"` — SADD `estimasi` rows are calculator formulas (not distribution ground truth) and `fact_impact` is absent, so `model_logistics.h5` is preserved unchanged.

---

## 4. Dukcapil KK & WorldPop Population Consistency

### Actual Coverage in `IntegrationStore`
- **Dukcapil (`fact_households.json`)**: `17,871` rows, **province `ID32` (Jawa Barat) only**, period `2020`, source `dukcapil`, unit `kk`. Coverage is **not** national.
- **WorldPop (`fact_population.json`)**: `81,916` rows across **34 provinces (`ID11`–`ID94`)**, release `R2025A_100m`, year `2025`, unit `people`, `population_status: "estimated"`.

### Reconciliation Logic (`reconcile_dukcapil_worldpop`)
- Formula: `KK estimasi terkoreksi = KK Dukcapil × (Populasi WorldPop / Penduduk Dukcapil)`, applied **only** when official Dukcapil KK, matching-period Dukcapil population denominator, and WorldPop population are all present for the same `admin_code`.
- **Example (unit-tested with matching Dukcapil population)**: `KK Dukcapil = 1000`, `Penduduk Dukcapil (2020) = 4000`, `Populasi WorldPop (2025, 100m, R2025A_100m) = 4400` → `KK estimasi terkoreksi = 1100.0`, while `official_dukcapil_kk` remains `1000.0`.
- **Example (live `ID3201010001` Malasari, Jawa Barat)**: `total_households = 2926.0` (official Dukcapil 2020), `reconciled.status = "unavailable"` because the Dukcapil population denominator for period `2020` is absent in `fact_population`.
- **Example (live `ID7104030011` Melonguane Timur)**: `total_households = None` (`unavailable`), `reconciled.status = "unavailable"` (WorldPop population is never multiplied/divided by 4 to fabricate Dukcapil KK).

---

## 5. Zero & Null Data Handling

- Value `0.0` (e.g., `bencana` / Data Real rows) renders as `0` with `status: "available"`.
- `null` / absent values remain `None` with `status: "unavailable"` and display `"tidak tersedia"`, never coerced to `0`.

---

## 6. Startup & Dashboard Performance Profiling

| Stage | Before | After |
| --- | --- | --- |
| `load_geodata(OUTPUT_GEOJSON)` (13,083 features) | `7.63 s` | `3.66 s` |
| `get_dashboard_data()` cold (751 red_zones) | `22.21 s` (up to `180–240 s` under TF CUDA JIT + startup scheduler contention) | `13.39 s` cold / `0.0 s` pre-warmed |
| Live `GET http://127.0.0.1:8000/` | `> 120 s` timeout on cold contention | `1.92 s` (`200 OK`, `761` red_zones) |
| Live `GET /api/allocation/{adm4}` (warm) | `> 15 s` | `0.11 s – 0.21 s` |

Key causes fixed: TensorFlow CUDA PTX JIT contention (`CUDA_VISIBLE_DEVICES=-1` for lightweight inference), synchronous startup scheduler contention (delayed 30s), `gpd.read_file` GeoJSON driver overhead, and 751 redundant `gdf_desa.contains` scans eliminated by propagating `ADM4_PCODE` from `sjoin`.

---

## 7. Verification & Test Results

- **Unit & Integration Tests**: `129` tests across `test_phase2am_integration`, `test_phase2ai_r_http_sadd`, `test_phase2af_fallback`, `test_phase2ag_dynamic_sadd_coverage`, `test_phase2u_sadd_dynamic`, `test_phase2x_sadd_batch`, `test_phase2ae_sadd_coverage`, and `test_phase2y_dynamic_allocation` — **129 passed (`OK`)** in `24.300s`.
- **Live HTTP API Checks**:
  - `GET http://127.0.0.1:8000/` → `200 OK` (`1.92s`, `761` zones)
  - `GET /api/allocation/ID7104030011` (Melonguane Timur) → `200 OK`, `status="published"`, `items_total=107`
  - `GET /api/allocation/ID3301110005` (Kamulyan) → `200 OK`, `status="published"`, `items_total=107`
  - `GET /api/allocation/ID7104030002` (Mala) → `200 OK`, `status="no_records"`, `fallback: kecamatan Melonguane (ID7104030)`
  - `GET /api/allocation/ID3201010001` (Malasari) → `200 OK`, `dk_kk=2926.0`, `reconciled="unavailable"`, `fallback: provinsi Jawa Barat`

---

## 8. Remaining Constraints

- Dukcapil household data (`fact_households`) currently covers Jawa Barat (`ID32`) only; national Dukcapil KK and matching-period Dukcapil population denominators require authorized operator deliveries (gate E4).
- Supervised DNN retraining remains gated until `fact_impact` / observed distribution targets are published.
- Chrome remote debugging (`DevToolsActivePort`) was not enabled on the local machine during this session, so interactive browser screenshot capture was not possible.
