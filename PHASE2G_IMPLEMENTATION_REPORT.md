# PHASE 2G — Implementation Report

Tanggal: 2026-12-16
Mode: **TARGETED IMPLEMENTATION + REGRESSION VERIFICATION**

---

## 1. Baseline sebelum implementasi

| Item | Nilai |
|---|---|
| Branch / HEAD | `main` / `352dd797` |
| Perubahan lokal pra-2G | 11 berkas `M` (tidak disentuh) |
| `sdss_result.geojson` (2F) | `f563eafa70bd90a4…` (12.301 fitur) |
| `spatial_provenance.json` | `4b64ece26f96b625…` |
| `IDN_Final_WGS84.parquet` | `d417430ad925675f…` |
| `dynamic_dnn_v20261209_060357.keras` | `5fed70321570443e…` |
| `adm4_dnn_log1p.keras` | `6dfd7c59f3156f59…` |
| `model_sdss.h5` (CNN) | `15111febdba088e1…` |
| `model_logistics.h5` (DNN) | `2681d10ea542070e…` |

---

## 2. File yang diubah

| File | Perubahan |
|---|---|
| `frontend/src/App.jsx` | 3 koreksi teks + penghapusan metrik ilustratif (sidebar & tab) |
| `backend/services/logistics.py` | docstring kategori prioritas (komentar/docstring saja) |

Tidak ada file backend lain yang disentuh. Tidak ada perubahan pada data, model, MCDA, filter, atau kontrak API.

---

## 3. Koreksi A — Header populasi

**`App.jsx:943`**

| Sebelum | Sesudah |
|---|---|
| `POPULASI TERDAMPAK` | `POPULASI WILAYAH (WorldPop)` |

Dipertahankan: nilai `populationBreakdown.worldpop`, satuan "Jiwa (estimasi WorldPop)",
tooltip, dan footer "11.904 titik laporan · bukan KK terdampak".

**Bukti runtime:** dashboard menampilkan `POPULASI WILAYAH (WORLDPOP)` / `3,666,916` /
`Jiwa (estimasi WorldPop)` / `Sumber populasi: 3,666,916 jiwa WorldPop 100m dari 821 desa
— estimasi populasi wilayah, bukan penduduk terdampak.`

---

## 4. Koreksi B — Label Tercile

**`App.jsx:1538`**

| Sebelum | Sesudah |
|---|---|
| `Tercile Klasifikasi` | `Ambang Tetap 0,65 / 0,40` |

**`backend/services/logistics.py:65-67`** — docstring:

| Sebelum | Sesudah |
|---|---|
| `3 level: Kritis, Siaga, Waspada -- berdasarkan distribusi skor tercile.` | `3 level: Kritis, Siaga, Waspada -- ambang tetap pada skor relatif: >= 0.65 Kritis, >= 0.40 Siaga, < 0.40 Waspada. Bukan tercile: distribusi tiap kategori tidak dipaksa menjadi tiga bagian sama banyak.` |

Ambang 0,65 / 0,40, bobot 1/3, formula rescaling, normalisasi, dan snapshot **tidak diubah**.

**Bukti runtime:** `Metode Pembobotan / Equal Weighting MCDA (Dawes, 1979) / Ambang Tetap 0,65 / 0,40`; pencarian teks `Tercile` di seluruh UI = 0 hasil.

---

## 5. Koreksi C — Tab Audit Model

### 5.1 Angka yang dihapus

Dihapus total dari UI (sidebar dan tab), tidak diganti nilai perkiraan:

| Kelompok | Metrik dihapus |
|---|---|
| Segmen CNN | F1-Score (Dice), IoU, ROC-AUC, Overall Accuracy, Presisi, Recall, Dice Loss, BCE, Combined Total Loss, Pixel Error Rate, FNR, FDR |
| DNN | R², Adjusted R², Pearson r, Explained Variance, MAE, RMSE, MAPE, MSE, Stochastic Noise Ratio, Residual Bias, Latensi Inferensi |
| Lainnya | `10k Sampel`, `Test Set: 27.525.120 Piksel`, `Test Set: 10.000 Sampel Uji`, `Optimal Thresh: 0.8917`, `Thresh 0.89` |
| Turunan skor | `confidence` turunan skor MCDA, `Goodness of Fit Alokasi Desa`, `Deviasi Regresi Alokasi Desa`, `Kebutuhan Nutrisi SPHERE 100.0% Terpenuhi`, `Durasi Logistik Aman` |
| Panel samping | `Presisi Standar vs AI` (perbandingan vs konstanta BNPB `count×10`, `count×2`, `count×80`, `count×4`), `Distribusi Residual (Y - Ŷ)` |

`localAuditData` dipangkas: `cnn`, `dnn`, `comparison`, `residuals`, serta seluruh
konstanta `delta`/`seed`/`bnpbBeras` dihapus. Yang tersisa hanya nilai terukur dan faktual:
`zName`, `count`, `pop`, `population_source`, `pScore`, `pLabel`, `disaster`, `elapsed`, `item`.

### 5.2 Yang dipertahankan (faktual, terbukti dari artefak)

| Fakta | Bukti |
|---|---|
| `model/model_sdss.h5` | `config.py:4 MODEL_PATH` |
| Input `256×256×6`, output masker biner | `keras.load_model` → `[None,256,256,6]` → `[None,256,256,1]` |
| 49.403.201 parameter | `m.count_params()` |
| ResNet50 backbone + U-Net decoder | layer `shared_resnet50`, `bridge_fusion`, `bridge_reduce` |
| `model/model_logistics.h5` | `services/region_prediction.py:51` |
| Normalization → Dense 256-128-64-32 → 17 keluaran | layer `Normalization`, `Dense 256/128/64/32/17` |
| 47.633 parameter | `m.count_params()` |
| 17 keluaran logistik | output shape `[None,17]` |
| 0 berkas label ground truth | `backend/data/citra/labels` kosong |

### 5.3 Judul dan label

| Lokasi | Sebelum | Sesudah |
|---|---|---|
| Tab (`App.jsx:2175`) | `Evaluasi & Audit Kinerja Dua Model Deep Learning SDSS` | `Status Evaluasi Model` |
| Badge tab (`App.jsx:2182`) | `Validasi Independen Test Set` | `Ground Truth Belum Tersedia` |
| Sidebar lokal (`App.jsx:1811`) | `Audit Model` | `Status Evaluasi Model` |
| Sidebar global (`App.jsx:1811`) | `Audit Performa Model` | `Status Validasi Model` |
| Sidebar subteks (`App.jsx:1817`) | `Status Evaluasi Model` | `Metrik akurasi belum terverifikasi` |
| Link sidebar (`App.jsx:1975`) | `Buka Komparasi Lengkap di Evaluasi Model` | `Buka Status Evaluasi Model` |
| Header grup | `Metrik Kinerja & Overlap Spasial` | `Status Validasi` |
| Header grup | `Metrik Kinerja & Goodness of Fit` | `Status Validasi` |
| Keterangan CNN | — | `Akurasi segmentasi belum divalidasi secara independen karena tidak ada label ground truth. Statusnya TIDAK DAPAT DIVERIFIKASI, bukan hasil evaluasi.` |
| Keterangan DNN | — | `Tidak ada evaluasi test set terverifikasi untuk artefak aktif. Metrik performa tidak dapat diklaim dan tidak ditampilkan.` |

Nama tab navigasi **`Audit Model` tetap** (diwajibkan `tests/test_phase1f_benchmark_tab.py`
dan `test_phase1fc_drilldown_sadd.py`; urutan empat tab tidak berubah).

### 5.4 Bukti runtime tab

```
STATUS EVALUASI MODEL
Ground Truth Belum Tersedia
1. Deteksi Kerusakan Bangunan (ResNet50-UNet)
STATUS VALIDASI · Tidak tersedia · Metrik Akurasi Segmentasi
0 Berkas · Label Ground Truth
model/model_sdss.h5 · 49.403.201 · Masukan 256×256×6, keluaran masker biner 256×256×1
2. Prediksi Alokasi Logistik Kemanusiaan (DNN)
STATUS VALIDASI · Tidak tersedia · Metrik Goodness of Fit
model/model_logistics.h5 · 47.633 · 17 Keluaran Logistik
```

Sidebar global: `STATUS VALIDASI MODEL / Metrik akurasi belum terverifikasi`.
Sidebar lokal: `STATUS EVALUASI MODEL Desa Cipageran`.
Sidebar DNN: `DNN Regresi · Desa Cipageran / 2 titik laporan · 63,980 Jiwa (WorldPop 100m) /
Output Logistik Tersedia: 17 item`.

---

## 6. Field yang tidak dipakai UI aktif — tidak diubah

Sesuai §4 instruksi:

| Item | Status |
|---|---|
| `total_kk`, `total_damage`, `total_logistics` | **tidak diubah** di backend |
| `MetricCards.jsx` | **tidak diubah**, tetap tidak dirender |
| `DashboardSummary.jsx` | **tidak diubah**, tetap tidak dirender |
| Kontrak API / struktur payload | **tidak berubah** |

Temuan Phase 2F tetap berlaku sebagai dokumentasi untuk tahap tersendiri.

---

## 7. Kesalahan yang terjadi dan diperbaiki

Satu edit menghasilkan struktur JSX rusak (`<div>` pembuka hilang pada kartu DNN,
`</div>` penutup salah tempat). Ditemukan oleh `vite build` gagal, diperbaiki dengan
satu edit perbaikan struktur, lalu build lulus. Tidak ada perubahan perilaku lain
yang terpengaruh.

---

## 8. Temuan yang belum terselesaikan

| # | Temuan | Klasifikasi |
|---|---|---|
| 1 | `backend/output/sdss_result.geojson` berubah 12.301 → **12.310** fitur selama sesi (mtime 08:21:09, `new_event.flag` 08:18:17) | **disebabkan scheduler**, bukan Phase 2G. Hash `462c1f534eb88a2b…`. Tidak ada kode Phase 2G yang menulis file ini. |
| 2 | Payload dashboard saat audit 828 zona / 11.904 record; setelah scheduler 822 zona / 11.909 record (teks telemetri) | konsekuensi sah dari perubahan data sumber, bukan regresi kode |
| 3 | `metric` ilustratif masih ada di komponen dead code? | **tidak** — nilai palsu hanya ada di `App.jsx` yang kini dihapus |
| 4 | Angka `100.0% Sesuai` (STANDARISASI PANGAN SPHERE) di telemetri atas | **belum diaudit** — di luar ruang lingkup §3, perlu keputusan eksplisit |
| 5 | `0 Berkas` Ground Truth ditulis sebagai literal di UI | berasal dari `ls backend/data/citra/labels` = 0, bukan dinamis |

---

## 9. Konfirmasi guardrail

| Larangan | Status |
|---|---|
| Model / arsitektur / bobot / preprocessing / threshold | **tidak diubah** (hash identik) |
| Formula MCDA / normalisasi / gerbang 3/3 | **tidak diubah** |
| Filter `count < 2` | **tidak diubah** |
| Data GeoJSON / boundary / sidecar / sumber | **tidak diubah oleh kode** (GeoJSON berubah oleh scheduler) |
| Cache & pengambilan PetaBencana | **tidak diubah** |
| SADD / fallback / alokasi dinamis | **tidak diubah** |
| 17 output logistik | **tidak diubah** |
| Backend API / struktur payload | **tidak diubah** |
| Angka evaluasi/ground truth dikarang | **tidak ada**; angka palsu dihapus, tidak diganti |
| Komponen dead code dihapus | **tidak** |
| Refactor luas | **tidak** |
| Commit / push | **tidak** |
