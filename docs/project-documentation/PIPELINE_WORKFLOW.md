# Alur Pipeline (Pipeline Workflow)

Repository memiliki dua pipeline utama yang berjalan terpisah: (1) **Pipeline Segmentasi Citra & Bencana**, dan (2) **Pipeline Integrasi Data & Prediksi Logistik**.

## 1. Pipeline Segmentasi Citra & Incremental Training (ResNet50-UNet)

```mermaid
flowchart LR
    TRIG["Trigger: Scheduler (BMKG / NASA / PetaBencana)"] --> SUB["subprocess: python -m pipeline.inference"]
    IN["data/citra/input/ & data/citra/labels/"] --> INF["pipeline/inference.py (predict_mask, mask_to_points)"]
    MOD["model/model_sdss.h5"] --> INF
    INF --> FILT["Filter Indonesia Land & IDN_Final_WGS84"]
    FILT --> GEO["Append output/sdss_result.geojson & processed_scenes.json"]
    INF -->|"Jika ada label baru"| TRN["pipeline/training.py (incremental_train)"]
    TRN -->|"Backup & Update"| MOD
```

- **Pemicu**: `backend/scheduler/runner.py` memanggil `run_pipeline()` (`python -m pipeline.inference`) ketika poller BMKG, NASA FIRMS, atau PetaBencana mendeteksi kejadian baru yang memerlukan pemindaian.
- **Inferensi (`backend/pipeline/inference.py`)**: Membaca pasangan citra pre/post-disaster dari `data/citra/input/`, menjalankan `model_sdss.h5`, mengekstrak titik kerusakan (`mask_to_points`), memfilter terhadap poligon daratan Indonesia (`IDN_Final_WGS84`), lalu menambahkan titik ke `output/sdss_result.geojson` dan mencatat scene di `output/processed_scenes.json`.
- **Incremental Training (`backend/pipeline/training.py`)**: Jika file label JSON tersedia di `data/citra/labels/`, `incremental_train()` melatih ulang `model_sdss.h5` secara inkremental menggunakan `INCREMENTAL_LR` dan `INCREMENTAL_EPOCHS` dari `backend/config.py`, serta membuat backup model di `MODEL_BACKUP_DIR`.

## 2. Pipeline Data SADD, WorldPop, Dukcapil & Prediksi Logistik (DNN)

```mermaid
flowchart TB
    SADD["InaLogPal HTTP API / Manual Export"] --> VAL["validation.py (Skema, Crosswalk, Provenance)"]
    WP["WorldPop v3 API"] --> VAL
    DUK["Dukcapil CSV"] --> VAL
    VAL -->|"stage_rows -> validate_batch -> publish_batch/union"| STORE["IntegrationStore (published/*.json)"]
    STORE -->|"fact_needs, fact_population, fact_households"| ALLOC["region_allocation.py & region_prediction.py"]
    DNN["model/model_logistics.h5"] --> ALLOC
    ALLOC -->|"GET /api/allocation/{adm4}"| UI["DetailAlokasi.jsx"]
```

- **Staging & Validasi (`backend/integration/store.py`, `validation.py`)**: Setiap batch data baru ditulis ke `staging/<dataset>/<batch_id>/rows.jsonl`, divalidasi (kode wilayah `DesaRegistry`, satuan, `primary_key`, `source_payload_sha256`, `identity_evidence`), lalu dipublikasikan secara atomik ke `published/<dataset>.json` dengan backup `.sha256` dan catatan audit di `audit/sync_run.jsonl`.
- **Mekanisme Pembaruan Model Logistik**: Model DNN `model_logistics.h5` dilatih secara offline melalui notebook (`backend/model/train_logistics_model.ipynb`). Data `fact_needs` yang baru dipublikasikan **tidak** memicu retraining otomatis pada setiap record yang masuk; `integration/jobs.py` hanya menyediakan job `validate_training_input` untuk memvalidasi CSV hasil ekspor (`exports/*.csv`) tanpa menjalankan training.
