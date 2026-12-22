# PHASE 2B — Regression Verification Report

Tanggal: 2026-12-15
Mode: verifikasi read-only. **Tidak ada kode produksi yang diubah pada fase ini.**

---

## 1. Baseline yang dicatat sebelum bekerja

| Item | Nilai |
|---|---|
| Branch aktif | `main` |
| HEAD | `352dd797` |
| Perubahan pra-Phase 2B (tidak disentuh) | 11 berkas `M` termasuk `backend/main.py`, `frontend/src/App.jsx`, `backend/output/*` |
| Snapshot dataset uji | **12.293 fitur** pada `sdss_result.geojson` |

---

## 2. SHA-256 artefak model sebelum dan sesudah

| Artefak | Sebelum | Sesudah | Status |
|---|---|---|---|
| `dynamic_dnn_v20261209_060357.keras` | `5fed70321570443e2fcca25871c09426d228fdf32df51ab48bfec1b84093b341` | **identik** | tidak berubah |
| `adm4_dnn_log1p.keras` | `6dfd7c59f3156f597c63e4afe72285713a8135c1637b83f8d8c30a06fd597796` | **identik** | tidak berubah |

---

## 3. Test yang dijalankan

| Berkas | Hasil |
|---|---|
| `tests/test_phase2a_sadd_empty_state.py` | passed |
| `tests/test_phase1fc_drilldown_sadd.py` | passed |
| `tests/test_phase1fr_regression_recovery.py` | passed |
| `tests/test_phase1h_snapshot_provenance.py` | passed |
| `tests/test_phase1c_mcda_completeness.py` | passed |
| `tests/test_phase2y_dynamic_allocation.py` | passed |
| `tests/test_phase2af_fallback.py` | passed |
| **Total** | **176 passed** |

---

## 4. Jumlah passed/failed

| Kategori | Jumlah |
|---|---:|
| Passed | **176** |
| Failed | **0** |
| Failed baseline diketahui | 0 dalam set ini |
| Skipped | 0 |

---

## 5. Build dan lint

| Perintah | Hasil |
|---|---|
| `npx vite build` | **built in 586 ms** |
| `npx eslint src/App.jsx` | 8 problems (5 error) — **identik baseline HEAD** |

| Kategori error | Jumlah |
|---|---:|
| Error baru | **0** |
| Error baseline pra-ada | 5 (`damagePoints`, `metrics`, `error`, `no-empty`, `react-refresh`) |

---

## 6. Verifikasi fungsi yang harus tetap utuh

| Fungsi | Status | Bukti |
|---|---|---|
| Dashboard memuat | ✅ | 822 zona, 822 ber-`adm4_code`, 816 scored, 7 excluded |
| SADD fallback ADM4→ADM3→ADM2→ADM1 | ✅ | `ID1103040003`→kecamatan, `ID1102010003`→kabupaten, `ID1101010001`→provinsi |
| Nilai nol tetap tampil | ✅ | `ID1102011004`: 102 baris `value=0.0`, `status=available` |
| Cache Phase 2A tetap tervalidasi | ✅ | 18 tes Phase 2A lulus |
| Snapshot MCDA tidak berubah | ✅ | tidak ada penulisan ke payload/cache pada fase ini |
| Detail Alokasi | ✅ | tes drilldown/SADD lulus |
| Model & artefak | ✅ | hash identik |

**Catatan:** angka 822 adalah snapshot pada saat pengujian ini; tidak diklaim permanen.

---

## 7. File yang berubah

| File | Jenis |
|---|---|
| `backend/scratch/p2b/dup.py`, `dup.out` | skrip & output audit (scratch, bukan produksi) |
| `backend/scratch/p2b/join2.py`, `join2.out` | idem |
| `backend/scratch/p2b/impact.py`, `impact.out` | idem |
| `backend/scratch/p2b/rank.py`, `rank.out` | idem |
| `backend/scratch/p2b/prov.py`, `prov.out` | idem |
| `PHASE2B_EVENT_IDENTITY_DUPLICATION_AUDIT.md` | laporan |
| `PHASE2B_SPATIAL_JOIN_PROVENANCE_AUDIT.md` | laporan |
| `PHASE2B_MCDA_DUPLICATION_IMPACT_ANALYSIS.md` | laporan |
| `PHASE2B_REGRESSION_VERIFICATION_REPORT.md` | laporan ini |

**Tidak ada file produksi (backend/frontend) yang diubah pada Phase 2B.**

---

## 8. Konfirmasi yang diminta instruksi

| Butir acceptance | Status |
|---|---|
| Duplikasi diklasifikasikan transparan | ✅ 6 kategori, per sumber |
| Tidak ada data asli dihapus | ✅ 12.293 fitur tetap |
| Waktu kejadian ≠ waktu akuisisi ≠ ingestion | ✅ tabel provenance §4 |
| Hasil spatial join dapat diaudit | ✅ 99,84% EXACT_SINGLE_MATCH, 20 OUTSIDE |
| Titik tidak cocok tidak dipaksakan | ✅ tidak ada `nearest` |
| Tiga jenis jumlah dibedakan | ✅ 12.273 / 1.693 / 0 |
| Dampak duplikasi dianalisis tanpa mengubah produksi | ✅ pergeseran 101,5, top-10 0/10 |
| SADD/DNN/MCDA/model/17 output utuh | ✅ 176 tes, hash identik |
| Regression test relevan lulus | ✅ |
| Semua perubahan terdokumentasi | ✅ |

---

## 9. Pernyataan batas

- Audit ini **read-only**; tidak ada perubahan perilaku produksi.
- Angka duplikasi dan dampak MCDA adalah **hasil analisis**, bukan hasil MCDA resmi.
- Beberapa pertanyaan tidak dapat dijawab dengan data yang ada dan ditandai
  **TIDAK DAPAT DIVERIFIKASI** pada masing-masing laporan.
