# Model Kecerdasan Buatan (AI Models)

Sistem SDSS menggunakan **dua model AI produksi** yang memiliki fungsi berbeda serta sejumlah model pembanding dari eksperimen terdahulu.

## 1. Model Segmentasi Kerusakan Bangunan: ResNet50-UNet (`DualResNet50_UNet_6ch`)

- **Lokasi Implementasi**: `backend/pipeline/model.py` (`build_resnet_unet()`), `backend/pipeline/inference.py`, `backend/pipeline/training.py`.
- **Artefak Bobot**: `backend/model/model_sdss.h5` (~198.0 MB).
- **Fungsi**: Segmentasi semantik untuk mendeteksi kerusakan bangunan dari pasangan citra satelit *pre-disaster* dan *post-disaster*.
- **Arsitektur**:
  - **Input**: Tensor 6-channel `256 x 256 x 6` (`input_6ch`), yang dipecah menjadi `pre_img` (`[:, :, :, :3]`) dan `post_img` (`[:, :, :, 3:]`).
  - **Shared Encoder**: `ResNet50` (bobot awal `imagenet`, `include_top=False`) dengan *skip connections* pada layer `conv1_relu`, `conv2_block3_out`, `conv3_block4_out`, `conv4_block6_out`, dan `conv5_block3_out`.
  - **Bridge Fusion**: Penggabungan (`concatenate`) fitur `post_bridge` dan `pre_bridge`, diikuti `Conv2D(2048, 1x1)` + `BatchNormalization`.
  - **Decoder**: 5 tahap upsampling (`Conv2DTranspose` 512 → 256 → 128 → 64 → 32) yang digabungkan dengan *skip connections* dari `post_img`, diikuti `Conv2D(3x3)` + `BatchNormalization`.
  - **Output**: Mask probabilitas kerusakan 1-channel `256 x 256 x 1` (`activation='sigmoid'`, nama `output_mask`).
- **Loss Function**: `bce_dice_loss` dan `weighted_bce_dice_loss` (`pos_weight=15.0`) di `backend/pipeline/model.py`.
- **Catatan Metrik**: Angka metrik evaluasi historis/benchmark untuk tampilan *Audit Model AI* di frontend (`App.jsx`) disimpan sebagai baseline statis di sisi klien dan bukan dihitung ulang secara live dari dataset evaluasi pada setiap request.

## 2. Model Produksi Prediksi Logistik: DNN (`model_logistics.h5`)

- **Lokasi Implementasi**: `backend/services/region_prediction.py` (untuk *Detail Alokasi*) dan `backend/services/itemized_logistics.py` (untuk agregasi batch `CALC_ITEMS`).
- **Artefak Bobot**: `backend/model/model_logistics.h5` (~646 KB).
- **Fungsi**: Memprediksi kuantitas kebutuhan 17 komoditas logistik pangan/darurat (`CALC_ITEMS`: `beras_kg`, `minyak_liter`, `gula_kg`, `indomie_pcs`, ..., `kipas_angin_pcs`) berdasarkan kondisi terdampak desa.
- **Kontrak Input & Support Envelope (`SUPPORT` di `region_prediction.py`)**:
  - `damage_count`: `1.0 .. 240.0`
  - `affected_kk`: `1.0 .. 240.0`
  - `total_population`: `3.0 .. 1200.0`
  - `severity_level`: `1.0 .. 5.0`
  - `emergency_duration`: `3.0 .. 14.0` hari
  - `vulnerability_idx`: `0.1 .. 1.0`
- **Mekanisme Pengaman (`region_prediction.py`)**:
  1. **Pengecekan Envelope (`input_support()`)**: Jika ada input di luar rentang latih `SUPPORT`, prediksi ditolak (`prediction_unavailable`) beserta nama field dan nilainya agar tidak menghasilkan ekstrapolasi yang keliru.
  2. **Pemetaan Katalog & Satuan**: `category_code` SADD harus cocok dengan kolom `CALC_ITEMS` dan satuannya harus sama persis dengan `CALC_ITEM_UNITS`.
  3. **Konversi Horizon (`linear_daily`)**: Output model untuk `emergency_duration` hari dikonversi ke horizon baris SADD (misalnya `need_7d`) dengan rumus `qty * horizon_days / emergency_duration`.

## 3. Model Pembanding Historis (Bukan Model Produksi)

Di dalam `backend/model/` terdapat sejumlah notebook dan artefak eksperimen pembanding yang **tidak digunakan** pada jalur inferensi produksi:

- **ANN/MLP & DCN (`backend/model/compare_logistics_deep_learning.ipynb`)**: Digunakan sebagai pembanding eksperimental terhadap arsitektur DNN produksi pada tugas prediksi logistik.
- **Baseline Tabular**: HistGradientBoosting (`compare_logistics_hgb_baseline.ipynb`, `model_logistics_hgb.pkl`, `logistics_hgb_comparison.csv`) dan Random Forest (`compare_logistics_rf_baseline.ipynb`, `model_logistics_rf.pkl`, `logistics_rf_comparison.csv`).
- **Baseline Segmentasi/Klasifikasi Citra**: VGG16 (`compare_cnn_vgg16_baselines.ipynb`), ConvNeXt (`compare_convnext_classification.ipynb`), SigLIP (`compare_siglip_classification.ipynb`), ViT (`compare_vit_classification.ipynb`), dan Xception (`compare_xception_classification.ipynb`).

## 4. Hubungan Antarmodel

ResNet50-UNet menghasilkan titik kerusakan bangunan (`output/sdss_result.geojson`) yang diagregasi per desa menjadi `damage_count`. Nilai tersebut (bersama data kependudukan/KK dan parameter bencana yang valid) menjadi salah satu fitur input bagi model DNN `model_logistics.h5` dan perhitungan MCDA, sementara hasil akhirnya disajikan terpisah dari data SADD pada *Detail Alokasi*.
