# PHASE 2C — Regression Verification Report

Tanggal: 2026-12-15
Mode: verifikasi. Satu artefak audit baru; **nol file produksi diubah**.

---

## 1. Baseline

| Item | Nilai |
|---|---|
| Branch | `main` |
| HEAD | `352dd797` |
| Perubahan lokal pra-Phase 2C | 11 berkas `M` (tidak disentuh) |
| Snapshot GeoJSON | **12.293 fitur** |

---

## 2. SHA-256 artefak model sebelum dan sesudah

| Artefak | Sebelum | Sesudah | Status |
|---|---|---|---|
| `dynamic_dnn_v20261209_060357.keras` | `5fed70321570443e2fcca25871c09426d228fdf32df51ab48bfec1b84093b341` | identik | tidak berubah |
| `adm4_dnn_log1p.keras` | `6dfd7c59f3156f597c63e4afe72285713a8135c1637b83f8d8c30a06fd597796` | identik | tidak berubah |
| Boundary `IDN_Final_WGS84.parquet` | `d417430ad925675fb55cee8721e50bfb470671054b6af1244eb3866639bd909a` | identik | tidak berubah |
| GeoJSON `sdss_result.geojson` | dicatat di sidecar | hash sama dengan sidecar | tidak diubah oleh Phase 2C |

---

## 3. Test yang dijalankan

| Berkas | Hasil |
|---|---|
| `tests/test_phase2c_spatial_provenance.py` (**baru**, 25 tes) | **passed** |
| `tests/test_phase2a_sadd_empty_state.py` | passed |
| `tests/test_phase1fc_drilldown_sadd.py` | passed |
| `tests/test_phase1fr_regression_recovery.py` | passed |
| `tests/test_phase1h_snapshot_provenance.py` | passed |
| `tests/test_phase1c_mcda_completeness.py` | passed |
| `tests/test_phase2y_dynamic_allocation.py` | passed |
| `tests/test_phase2af_fallback.py` | passed |
| **Total** | **201 passed** |

---

## 4. Jumlah passed/failed

| Kategori | Jumlah |
|---|---:|
| Passed | **201** |
| Failed | **0** |
| Failed baseline diketahui | 0 dalam set ini |
| Skipped | 0 |

---

## 5. Build dan lint

| Perintah | Hasil |
|---|---|
| `npx vite build` | **built in 563 ms** |
| `npx eslint src/App.jsx` | 8 problems (5 error) — **identik baseline** |

| Kategori | Jumlah |
|---|---:|
| Error baru | **0** |
| Error baseline pra-ada | 5 |

---

## 6. Cakupan tes baru (`test_phase2c_spatial_provenance.py`)

| Kelompok | Yang dipaku |
|---|---|
| Sidecar shape | `is_derived=true`, `is_official_event_id=false`, disclaimer di `notes` |
| Terminologi | `SINGLE_ADM4_SPATIAL_MATCH` dipakai; `EXACT_SINGLE_MATCH` **tidak** muncul |
| Denominator | `single + outside == total` record |
| Integritas atribusi | OUTSIDE tidak punya ADM4; SINGLE punya ADM4 + hierarki prefix benar |
| Determinisme kunci | input sama → kunci sama; urutan acak → himpunan kunci sama |
| Pemisahan record | koordinat sama + tanggal beda → kunci beda; sumber beda → kunci beda |
| Collision | `source_record_key_collisions == 0` |
| ID resmi | tidak ada `source_record_id` yang dikarang |
| Boundary | hash 64 hex, cocok dengan file, CRS & predicate tercatat |
| Immutability | hash GeoJSON di sidecar == hash file saat tes |
| Isolasi produksi | `main.py`/`App.jsx` tidak menyebut `spatial_provenance`; payload tidak memuat `spatial_match_status` |
| Lokasi artefak | sidecar di `scratch/`, bukan `output/` |

---

## 7. Verifikasi integrasi

| Fitur | Status |
|---|---|
| Dashboard memuat | ✅ (825 zona saat verifikasi) |
| SADD fallback 4 tingkat | ✅ (tes Phase 1F-C/2A lulus) |
| Nilai nol tetap tampil | ✅ |
| Cache Phase 2A | ✅ (18 tes lulus) |
| Snapshot MCDA | ✅ (tidak berubah; tes 1H lulus) |
| Drilldown benchmark | ✅ |
| 17 output logistik | ✅ (tes allocation lulus) |
| Model & artefak | ✅ (hash identik) |

**Catatan:** jumlah zona 825 adalah snapshot saat verifikasi; GeoJSON terus diperbarui
scheduler. Angka ini bukan kontrak permanen.

---

## 8. File yang berubah

| File | Jenis |
|---|---|
| `backend/scratch/p2b/sidecar.py` | generator (audit) |
| `backend/scratch/p2b/spatial_provenance.json` | artefak (~5,1 MB) |
| `backend/scratch/p2b/verify_sidecar.py` | verifikasi (audit) |
| `backend/scratch/p2b/{recon,uniq,uniq2,crs,crs2,crs3}.py` + `.out` | skrip & output audit |
| `backend/tests/test_phase2c_spatial_provenance.py` | **baru** — 25 tes |
| `PHASE2C_DENOMINATOR_RECONCILIATION.md` | laporan |
| `PHASE2C_UNIQUE_OBSERVATION_DEFINITION_AUDIT.md` | laporan |
| `PHASE2C_CRS_AND_SPATIAL_PROVENANCE_DESIGN.md` | laporan |
| `PHASE2C_IMPLEMENTATION_REPORT.md` | laporan |
| `PHASE2C_REGRESSION_VERIFICATION_REPORT.md` | laporan ini |

**Nol file produksi** (`backend/main.py`, `backend/services/*`, `frontend/src/*`) diubah
pada Phase 2C.

---

## 9. Acceptance criteria

| Butir | Status |
|---|---|
| Denominator 12.293 vs 12.273 direkonsiliasi | ✅ (12.293 → 12.273 → 12.271) |
| Definisi unique observation terdokumentasi & dapat direproduksi | ✅ (1.693 / 1.713 / 1.566) |
| Spatial match tidak diklaim validasi faktual | ✅ (disclaimer + tes) |
| CRS boundary terverifikasi dari metadata asli | ✅ EPSG:4326 dari GeoParquet `crs.id` |
| Rancangan metadata tidak mengubah data sumber | ✅ hash GeoJSON dipaku |
| Source record key bukan event ID resmi | ✅ `is_official_event_id: false` |
| Tidak ada perubahan MCDA & kontrak API | ✅ |
| Tidak ada regresi SADD/DNN/alokasi/dashboard | ✅ 201 tes |
| Hash model identik | ✅ |
| Perubahan lokal sebelumnya utuh | ✅ tidak ada reset/checkout |
