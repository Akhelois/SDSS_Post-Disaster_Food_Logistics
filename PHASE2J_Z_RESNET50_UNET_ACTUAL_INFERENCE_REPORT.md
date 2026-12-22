# Phase 2J-Z Actual ResNet50-UNet Inference & ADM4 Segmentation Output Report

Tanggal: 2026-12-17

## 1. Inventarisasi Scene & Pasangan Input Aktual (`backend/data/citra/input/`)
Berdasarkan pemeriksaan langsung terhadap direktori `backend/data/citra/input/` dan `backend/data/citra/labels/`:
- **Total file citra tersedia**: `10` file PNG dari `10` scene berbeda.
- **Jumlah pasangan input valid (`pre_disaster` + `post_disaster` untuk scene yang sama)**: **`0` pasangan**.
  - `9` scene hanya memiliki `_pre_disaster.png`: `evt_6.0s_106.8e_20260619`, `evt_6.2s_106.3e_20260619`, `evt_6.5s_107.3e_20260619`, `evt_7.0s_107.5e_20260803`, `evt_7.0s_112.2e_20260621`, `evt_7.5s_112.2e_20260621`, `evt_7.5s_112.7e_20260620`, `evt_8.1s_113.7e_20260623`, `evt_8.6s_116.2e_20260620`.
  - `1` scene hanya memiliki `_post_disaster.png`: `evt_6.5s_106.8e_20260619`.
- **Ground truth (`backend/data/citra/labels/`)**: `0` file.
- **Output historis pada `output/sdss_result.geojson`**: Ditemukan `2` fitur historis dengan `scene_id: "evt_7.0s_107.5e_20260803"` pada `ADM4_PCODE: "ID3204050003"` (Tarumajaya, `confidence: 0.3774` dan `0.3837`), namun citra `_post_disaster.png` untuk scene tersebut tidak tersedia di `data/citra/input/`.

## 2. Kepatuhan Guardrails & Status Inferensi
- Sesuai aturan ketat Phase 2J-Z, citra `post_disaster` **tidak** digandakan menjadi `pre_disaster`, tidak ada kanal buatan yang dibuat, dan tidak ada masker prediksi/metrik sintetis yang dihasilkan.
- Karena terdapat `0` pasangan `pre+post` valid dan `0` GeoTIFF tergeoreferensi, jumlah inferensi baru yang sah dijalankan adalah **`0`**, dan status seluruh ADM4 tanpa pasangan valid tetap **`NO_VALID_SCENE` / `INPUT_PAIR_INVALID`** secara jujur.

## 3. Data yang Diperlukan agar Inferensi & Evaluasi Berjalan
1. Pasangan citra `*_pre_disaster.png` dan `*_post_disaster.png` (atau GeoTIFF tergeoreferensi CRS `EPSG:4326`) dengan `scene_id` yang cocok di `backend/data/citra/input/`.
2. Masker referensi ground truth independen di `backend/data/citra/labels/` untuk perhitungan metrik Dice, IoU, Precision, Recall, dan F1.
