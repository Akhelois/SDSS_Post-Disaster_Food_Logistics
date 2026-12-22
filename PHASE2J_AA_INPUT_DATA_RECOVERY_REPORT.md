# Phase 2J-AA ResNet50-UNet Input Data Recovery & Inference Readiness Report

Tanggal: 2026-12-17

## 1. Sumber Dataset Lokal yang Ditemukan (`training/`)
Berbeda dengan `backend/data/citra/input/` (`0` pasangan), direktori **`training/images/`** dan **`training/labels/`** di root repository menyimpan dataset xBD/xView2 asli:
- **Total citra di `training/images/`**: `5.598` file PNG.
- **Total label di `training/labels/`**: `5.598` file JSON (mencakup poligon `lng_lat` tergeoreferensi WGS84).
- **Pasangan valid (`pre_disaster` + `post_disaster` pada scene yang sama)**: **`2.799` pasangan**.
- **Pasangan wilayah Indonesia (`palu-tsunami` / `sunda-tsunami`)**: **`113` pasangan**.

## 2. Validasi Kontrak Model & Inferensi Aktual (`model_sdss.h5`)
- **Artefak Model**: `backend/model/model_sdss.h5` (`SHA-256` 16 hex awal: `15111febdba088e1`, arsitektur `DualResNet50_UNet_6ch`, input `256×256×6`, output `256×256×1`, tidak diubah/dilatih ulang).
- **Scene Uji Aktual**: `palu-tsunami_00000000` (`training/images/palu-tsunami_00000000_pre_disaster.png` + `_post_disaster.png`).
- **Waktu Eksekusi**: Load model `3,87 detik`, inferensi `2,305 detik`.
- **Output Aktual**: `prob_min = 0,4717`, `prob_max = 0,6868`, `px >= 0.5 = 65.310`, `px >= 0.9 = 0` (dari `65.536` piksel).

## 3. Georeferensi & Atribusi ADM4
- **Georeferensi Sumber**: `training/labels/palu-tsunami_00000000_post_disaster.json` memuat `91` poligon bangunan dalam koordinat WGS84 (`119.799502, -0.790274`).
- **Overlay ADM4 (`IDN_Final_WGS84.parquet`)**: **`ID7205080031`** — **Desa Loli Saluran, Kec. Banawa, Kab. Donggala, Prov. Sulawesi Tengah**.
- **Catatan Ilmiah**: Dataset `training/` adalah *training split* xBD, sehingga tidak diklaim sebagai evaluasi independen tanpa holdout/test split terpisah.
