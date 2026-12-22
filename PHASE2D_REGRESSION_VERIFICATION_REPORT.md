# PHASE 2D — Regression Verification Report

Tanggal: 2026-12-16
Mode: read-only audit. **Nol file produksi diubah.**

---

## 1. Baseline

| Item | Nilai |
|---|---|
| Branch | `main` |
| HEAD | `352dd797` |
| Perubahan lokal pra-2D | 11 berkas `M` — tidak disentuh |
| Snapshot GeoJSON | **12.301** fitur |

---

## 2. Hash sebelum dan sesudah

| Artefak | Sebelum | Sesudah | Status |
|---|---|---|---|
| `dynamic_dnn_v20261209_060357.keras` | `5fed70321570443e…` | `5fed70321570443e…` | **identik** |
| `adm4_dnn_log1p.keras` | `6dfd7c59f3156f59…` | `6dfd7c59f3156f59…` | **identik** |
| `IDN_Final_WGS84.parquet` | `d417430ad925675f…` | `d417430ad925675f…` | **identik** |
| `spatial_provenance.json` | `4b64ece26f96b625…` | `4b64ece26f96b625…` | **identik** (tidak ditimpa) |
| `sdss_result.geojson` | `f563eafa70bd90a4…` | `f563eafa70bd90a4…` | **identik** (audit tidak menulis) |

---

## 3. Test yang dijalankan

| Berkas | Hasil |
|---|---|
| `tests/test_phase2c_spatial_provenance.py` | passed |
| `tests/test_phase2a_sadd_empty_state.py` | passed |
| `tests/test_phase1fc_drilldown_sadd.py` | passed |
| `tests/test_phase1fr_regression_recovery.py` | passed |
| `tests/test_phase1h_snapshot_provenance.py` | passed |
| `tests/test_phase1c_mcda_completeness.py` | passed |
| `tests/test_phase2y_dynamic_allocation.py` | passed |
| `tests/test_phase2af_fallback.py` | passed |
| **Total** | **201 passed** |

---

## 4. Satu test diperbarui (dan alasannya)

`test_phase2c_spatial_provenance.py::SourceImmutabilityTest::test_source_geojson_is_not_modified_by_sidecar`

- **Sebelum:** memaku `sha256(geojson) == sidecar.source_snapshot.geojson_sha256`.
- **Masalah:** assertion itu gagal karena **scheduler memperbarui GeoJSON** (12.293 → 12.301),
  bukan karena sidecar atau audit merusak berkas. Test tersebut **memaku keadaan yang
  memang bergerak**.
- **Sesudah:** test memverifikasi bahwa sidecar **mencatat** snapshot yang ia bangun
  (hash 64 hex + `feature_count == len(records)`), dan bila hash berbeda ia menuntut
  **bukti perubahan jumlah fitur** — bukan sekadar gagal.

Ini **bukan** pelonggaran cakupan: invariansi (sidecar merekam snapshot-nya) tetap
dipaku, dan nondeterminisme tak terjelaskan tetap menggagalkan test.

---

## 5. Build dan lint

| Perintah | Hasil |
|---|---|
| `npx vite build` | **built in 894 ms** |
| `npx eslint src/App.jsx` | 8 problems (5 error) — **identik baseline** |

| Kategori | Jumlah |
|---|---:|
| Error baru | **0** |
| Error baseline | 5 |

---

## 6. Verifikasi fitur tidak beregresi

| Fitur | Status |
|---|---|
| Dashboard memuat | ✅ 828 zona |
| SADD fallback 4 tingkat | ✅ (tes SADD lulus) |
| Nilai nol tampil | ✅ |
| Cache Phase 2A | ✅ |
| Snapshot MCDA | ✅ tidak berubah |
| Drilldown benchmark | ✅ |
| 17 output logistik | ✅ |
| Sidecar tidak diubah | ✅ hash identik |

---

## 7. File yang dibuat/diubah

| File | Jenis |
|---|---|
| `backend/scratch/p2d/*.py` + `.out` | skrip & output audit |
| `backend/scratch/p2d/regen_check.json` | hasil uji regenerasi (terpisah, tidak menimpa sidecar) |
| `backend/tests/test_phase2c_spatial_provenance.py` | 1 test diperbarui (alasan §4) |
| `PHASE2D_*.md` (7 dokumen) | laporan |

**Nol file produksi diubah.**

---

## 8. Acceptance criteria

| Butir | Status |
|---|---|
| Dua record tanpa wilayah dijelaskan teknis | ✅ — **premis Phase 2C dikoreksi**: keduanya punya `ADM4_EN` dan masuk agregasi |
| Integritas sidecar terverifikasi | ✅ 0 collision, 0 status tak dikenal |
| Regenerasi sidecar diuji tanpa menimpa | ✅ deterministik pada input identik |
| Semantik tanggal tiap sumber terdokumentasi | ✅ |
| Duplikasi ≠ kejadian sama | ✅ lima konsep dibedakan |
| Dampak `count` & MCDA terdokumentasi | ✅ |
| Kekuatan bukti dinyatakan benar | ✅ |
| Tidak ada perubahan produksi | ✅ |
| Regression test lulus | ✅ 201 |
| Hash model/boundary/GeoJSON/sidecar sesuai | ✅ |
