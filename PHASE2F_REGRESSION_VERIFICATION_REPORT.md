# PHASE 2F — Regression Verification Report

Tanggal: 2026-12-16
Mode: read-only audit. **Nol file produksi diubah.**

---

## 1. Baseline dan hasil akhir

| Item | Sebelum | Sesudah | Status |
|---|---|---|---|
| `sdss_result.geojson` | `f563eafa70bd90a4…` | `f563eafa70bd90a4…` | **identik** |
| `spatial_provenance.json` | `4b64ece26f96b625…` | `4b64ece26f96b625…` | **identik** |
| `IDN_Final_WGS84.parquet` | `d417430ad925675f…` | `d417430ad925675f…` | **identik** |
| `dynamic_dnn_v20261209_060357.keras` | `5fed70321570443e…` | `5fed70321570443e…` | **identik** |
| `adm4_dnn_log1p.keras` | `6dfd7c59f3156f59…` | `6dfd7c59f3156f59…` | **identik** |
| Branch / HEAD | `main` / `352dd797` | sama | **tidak berubah** |

Perubahan lokal pra-2F (11 berkas `M`) **tidak disentuh**.

---

## 2. Test yang dijalankan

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
| **Total** | **201 passed**, 0 failed |

**Tidak ada test yang diubah pada Phase 2F.**

---

## 3. Build dan lint

| Perintah | Hasil |
|---|---|
| `npx vite build` | **built in 630 ms** |
| `npx eslint src/App.jsx` | 8 problems (5 error) — **identik baseline** |

| Kategori | Jumlah |
|---|---:|
| Error baru | **0** |
| Error baseline | 5 |

---

## 4. Verifikasi fitur

| Fitur | Status | Bukti |
|---|---|---|
| Dashboard dimuat | ✅ | 828 zona, `sum(count)` 11.904 |
| SADD fallback 4 tingkat | ✅ | tes Phase 1F-C/2A lulus |
| Nilai nol tampil | ✅ | tes Phase 2A lulus |
| Cache Phase 2A tervalidasi | ✅ | 18 tes lulus |
| Snapshot MCDA tidak berubah | ✅ | `logistics.py` tidak disentuh |
| Benchmark drilldown | ✅ | tes 1F-C lulus |
| 17 output logistik | ✅ | tes allocation lulus |
| Model/boundary/GeoJSON/sidecar | ✅ | hash identik |

---

## 5. File yang dibuat

| File | Jenis |
|---|---|
| `backend/scratch/p2f/{pb,recon14,sweep,coincide,full_recon,zonediff,rawpts,explain14}.py` + `.out` | skrip & output audit |
| `PHASE2F_DASHBOARD_SEMANTIC_INTEGRITY_REPORT.md` | laporan |
| `PHASE2F_FRONTEND_METRIC_USAGE_REPORT.md` | laporan |
| `PHASE2F_PETABENCANA_REPRODUCIBILITY_REPORT.md` | laporan |
| `PHASE2F_AUDIT_MODEL_LABEL_REPORT.md` | laporan |
| `PHASE2F_REGRESSION_VERIFICATION_REPORT.md` | laporan ini |

**Nol file produksi diubah.**

---

## 6. Acceptance criteria

| Butir | Status |
|---|---|
| Tidak ada perubahan produksi | ✅ |
| Seluruh penggunaan metrik frontend terlacak | ✅ (`total_kk`/`total_damage`/`total_logistics` = 0 pemakaian; `metrics` tidak dipakai; 2 komponen dead) |
| Selisih 14 record dijelaskan | ✅ **VERIFIED** — 12 zona, gerbang `raw_pts` |
| Seluruh regression test dilaporkan | ✅ 201 passed |

---

## 7. Ringkasan temuan Phase 2F

| # | Temuan | Klasifikasi |
|---|---|---|
| 1 | Rekonsiliasi 12.301 → 11.904 | **VERIFIED** (dua gerbang: `mask_keep` & `raw_pts`) |
| 2 | Selisih 14 record = 12 zona gagal `raw_pts` | **VERIFIED** |
| 3 | Phase 2E salah mengaitkan selisih dengan variasi PB | **dikoreksi** |
| 4 | `total_kk` = `total_damage` (label KK salah) | **SEMANTICALLY_INCORRECT** |
| 5 | `total_logistics` = count × konstanta | **SEMANTICALLY_INCORRECT** |
| 6 | Header "POPULASI TERDAMPAK" (UI aktif) | **SEMANTICALLY_INCORRECT** |
| 7 | `MetricCards`/`DashboardSummary` = dead code dengan label salah | **VERIFIED tidak tampil** |
| 8 | Metrik Audit Model hardcoded | **SEMANTICALLY_INCORRECT** |
| 9 | Ground truth tidak ada | **UNVERIFIED** |
| 10 | "Tercile Klasifikasi" vs distribusi 25/64/11 | **SEMANTICALLY_INCORRECT** |
| 11 | PetaBencana tanpa snapshot ID | **PARTIALLY_VERIFIED** |

---

## 8. Menunggu persetujuan

Semua rekomendasi perbaikan (label `total_kk`, header telemetri, label "Tercile",
judul Audit Model, snapshot PB) **belum diterapkan**. Tidak ada commit/push.
