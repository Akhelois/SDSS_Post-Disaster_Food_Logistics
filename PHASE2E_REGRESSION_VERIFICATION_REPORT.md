# PHASE 2E — Regression Verification Report

Tanggal: 2026-12-16
Mode: read-only audit. **Nol file produksi diubah.**

---

## 1. Baseline

| Item | Nilai |
|---|---|
| Branch | `main` |
| HEAD | `352dd797` |
| Perubahan lokal pra-2E | 11 berkas `M` (tidak disentuh) |
| Snapshot GeoJSON | **12.301** |

---

## 2. Hash sebelum dan sesudah

| Artefak | Sebelum | Sesudah | Status |
|---|---|---|---|
| `sdss_result.geojson` | `f563eafa70bd90a4…` | `f563eafa70bd90a4…` | **identik** |
| `spatial_provenance.json` | `4b64ece26f96b625…` | `4b64ece26f96b625…` | **identik** |
| `IDN_Final_WGS84.parquet` | `d417430ad925675f…` | `d417430ad925675f…` | **identik** |
| `dynamic_dnn_v20261209_060357.keras` | `5fed70321570443e…` | `5fed70321570443e…` | **identik** |
| `adm4_dnn_log1p.keras` | `6dfd7c59f3156f59…` | `6dfd7c59f3156f59…` | **identik** |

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

**Tidak ada test yang diubah pada Phase 2E** (sesuai instruksi §8).

---

## 4. Build dan lint

| Perintah | Hasil |
|---|---|
| `npx vite build` | **built in 861 ms** |
| `npx eslint src/App.jsx` | 8 problems (5 error) — **identik baseline** |

| Kategori | Jumlah |
|---|---:|
| Error baru | **0** |
| Error baseline | 5 |

---

## 5. Verifikasi fitur

| Fitur | Status |
|---|---|
| Dashboard memuat | ✅ 828 zona |
| SADD fallback 4 tingkat | ✅ |
| Nilai nol tampil | ✅ |
| Cache Phase 2A | ✅ |
| Snapshot MCDA | ✅ tidak berubah |
| Drilldown benchmark | ✅ |
| 17 output logistik | ✅ |
| Sidecar tidak digenerasi ulang | ✅ hash identik |

---

## 6. File yang dibuat

| File | Jenis |
|---|---|
| `backend/scratch/p2e_*.py` + `.out` | skrip & output audit |
| `PHASE2E_DASHBOARD_COUNT_RECONCILIATION.md` | laporan |
| `PHASE2E_TOTAL_DAMAGE_METRIC_TRACE.md` | laporan |
| `PHASE2E_MINIMUM_COUNT_FILTER_AUDIT.md` | laporan |
| `PHASE2E_UNREGISTERED_EVENT_PROVENANCE_AUDIT.md` | laporan |
| `PHASE2E_MCDA_COUNT_SEMANTICS_AUDIT.md` | laporan |
| `PHASE2E_REGRESSION_VERIFICATION_REPORT.md` | laporan ini |

**Nol file produksi diubah.**

---

## 7. Acceptance criteria

| Butir | Status |
|---|---|
| Selisih 11.901 vs 11.904 dijelaskan | ✅ perbedaan jumlah PetaBencana live (17 vs 11) + 2 zona |
| Selisih 12.312 vs 12.301 dijelaskan | ✅ 12.301 + 11 PetaBencana live = 12.312 |
| Filter minimum count dipahami sampai kode & dampak | ✅ 380 zona/380 baris, semua FIRMS tunggal |
| Asal `evt_*` ditemukan atau unresolved | ✅ **ditemukan**: nama file citra `pipeline/inference.py:197` |
| Perlakuan source tidak dikenal terdokumentasi | ✅ `count` menghitung baris; tanpa skor karena waktu unavailable |
| Hubungan `count` & MCDA dijelaskan | ✅ rantai lengkap |
| Tidak ada perubahan produksi | ✅ |
| Hash artefak tidak berubah | ✅ |
| Tidak ada kegagalan test baru | ✅ 201 passed |

---

## 8. Temuan penting yang harus ditindaklanjuti

| # | Temuan | Klasifikasi |
|---|---|---|
| 1 | `total_kk == total_damage` — label "KK" tidak didukung data | **label tidak akurat** |
| 2 | Filter `count < 2` tanpa justifikasi metodologis | `IMPLEMENTATION_RULE_WITHOUT_DOCUMENTED_METHODOLOGICAL_JUSTIFICATION` |
| 3 | PetaBencana live membuat angka tidak reproducible | **nondeterminisme sumber** |
| 4 | 380 zona FIRMS tunggal hilang dari dashboard | **dampak cakupan** |
| 5 | Label "Tercile Klasifikasi" tidak sesuai ambang absolut | **label tidak akurat** (dari Phase 1I) |

Semua temuan **dilaporkan, tidak diperbaiki** — perbaikan memerlukan persetujuan.
