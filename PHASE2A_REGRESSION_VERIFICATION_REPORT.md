# PHASE 2A — Regression Verification Report

Tanggal: 2026-12-15
Cakupan: verifikasi bahwa perbaikan bug SADD tidak merusak fitur lain.

---

## 1. Test yang dijalankan

| Berkas | Hasil |
|---|---|
| `tests/test_phase2a_sadd_empty_state.py` (**baru**, 18 tes) | **18 passed** |
| `tests/test_phase1fc_drilldown_sadd.py` | passed |
| `tests/test_phase1fr_regression_recovery.py` | passed |
| `tests/test_phase1h_snapshot_provenance.py` | passed |
| `tests/test_phase1f_benchmark_tab.py` | passed |
| `tests/test_phase1c_mcda_completeness.py` | passed |
| `tests/test_phase1_mcda_semantic.py` | passed |
| `tests/test_phase2y_dynamic_allocation.py` | passed |
| `tests/test_phase2af_fallback.py` | passed |
| `tests/test_phase2ae_sadd_coverage.py` | passed |
| **Total** | **224 passed** |

---

## 2. Jumlah passed/failed

| Kategori | Jumlah |
|---|---:|
| Passed | **224** |
| Failed (baru) | **0** |
| Failed (baseline diketahui) | 0 dalam set ini |
| Skipped | 0 |

Satu kegagalan muncul **selama proses** dan sudah diperbaiki dengan benar:

- `test_phase1fr_regression_recovery.py::SaddCatalogTest::test_empty_message_only_when_no_adm4_and_no_data`
  memaku teks lama `"belum dipublikasikan"` — teks yang justru **diperbaiki** karena
  menyesatkan. Assertion diperbarui ke teks baru `"kode ADM4-nya belum tersedia pada
  data dashboard"`. Ini **bukan** pelonggaran cakupan: tes tetap memastikan pesan hanya
  muncul di cabang `if (!adm4 && !data)`, dengan teks yang akurat.

---

## 3. Build frontend

| Perintah | Hasil |
|---|---|
| `npx vite build` | **built in 543 ms** |
| `npx eslint src/App.jsx` | 8 problems (5 error) — **identik baseline HEAD** |

Tidak ada error build baru.

---

## 4. Error baru versus error baseline

| Kategori | Jumlah |
|---|---:|
| Lint error baru | **0** |
| Lint error baseline (pra-ada) | 5 (`damagePoints`, `metrics`, `error`, `no-empty`, `react-refresh`) |
| Build error | **0** |
| Test error baru | **0** |

---

## 5. File yang berubah

| File | Perubahan |
|---|---|
| `frontend/src/App.jsx` | `isUsableCachedPayload()` + penghapusan cache yang tidak sesuai skema |
| `frontend/src/components/DetailAlokasi.jsx` | pesan cabang `!adm4` menyebut sebab nyata (1 baris) |
| `backend/tests/test_phase2a_sadd_empty_state.py` | **baru** — 18 tes |
| `backend/tests/test_phase1fr_regression_recovery.py` | 2 assertion disesuaikan ke teks baru |
| `PHASE2A_SADD_EMPTY_STATE_ROOT_CAUSE_FIX.md` | laporan |
| `PHASE2A_SPATIAL_EVIDENCE_ACCURACY_AUDIT.md` | laporan |
| `PHASE2A_REGRESSION_VERIFICATION_REPORT.md` | laporan ini |

**Tidak ada perubahan backend produksi.** `needs_view.py`, `region_allocation.py`,
`region_prediction.py`, `logistics.py`, `main.py`, dan `geodata.py` **tidak disentuh
pada fase ini** (entri `M` di `git status` berasal dari Phase 1C–1H).

---

## 6. Konfirmasi model dan artefak tidak berubah

| Artefak | SHA-256 (16 hex awal) | Status |
|---|---|---|
| `dynamic_dnn_v20261209_060357.keras` | `5fed70321570443e` | **tidak berubah** |
| `adm4_dnn_log1p.keras` | `6dfd7c59f3156f59` | **tidak berubah** |

Tidak ada perubahan pada:
- bobot dan formula MCDA (`1/3`, `0.15 + x×0.83`, ambang `0.65`/`0.40`);
- normalisasi dan snapshot Phase 1H;
- threshold/preprocessing model;
- 17 output logistik;
- data `fact_needs`, `fact_households`, `fact_population`, `fact_impact`;
- boundary ADM4;
- kontrak API `/api/allocation/{code}` dan `/`.

---

## 7. Verifikasi fungsional (bukti eksekusi)

### 7.1 Fallback SADD tiga level

```
kecamatan: desa=ID1103040003 origin=ID1103040 rows=214 | api fb_level=kecamatan fb_rows=214
kabupaten: desa=ID1102010003 origin=ID1102   rows=214 | api fb_level=kabupaten fb_rows=214
provinsi : desa=ID1101010001 origin=ID11     rows=214 | api fb_level=provinsi  fb_rows=214
```

### 7.2 Desa dengan data ADM4

```
ID6404010001: status=published rows=107 categories=71
```

### 7.3 Nilai nol dipertahankan

```
ID1102011004: view rows=214 zeros preserved=102
sample zero item=air_minum value=0.0 status=available
```

### 7.4 Dashboard utuh

```
zones=822  adm4_code present=822  scored=816  excluded=7
```

### 7.5 Teks `**svg**`

| Pemeriksaan | Hasil |
|---|---|
| Literal `**svg**` di `frontend/src/**/*.jsx` | **0** |
| Literal di seluruh repo | **0** |
| Library markdown di `package.json` | **tidak ada** |
| `svg` di JSX | **0** (hanya CSS `background-image` dan aset `react.svg`/`vite.svg`) |

---

## 8. Pernyataan status

- Bug SADD: **akar penyebab ditemukan dan diperbaiki** (cache tanpa validasi skema +
  cabang tanpa fetch + pesan yang menyesatkan).
- Fallback ADM4→ADM3→ADM2→ADM1: **tetap berfungsi**, terbukti pada tiga level.
- Nilai nol: **tetap tampil**.
- Atribusi parent: **tetap benar**.
- Tidak ada regresi pada dashboard, Detail Alokasi, benchmark MCDA, snapshot provenance,
  alokasi, maupun SADD coverage.
- `**svg**`: **tidak berasal dari aplikasi**; tidak ada perubahan yang diperlukan.
- Tidak ada commit/push/branch change.
