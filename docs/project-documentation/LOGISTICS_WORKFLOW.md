# Alur Logistik dan Detail Alokasi (Logistics Workflow)

## 1. Perbedaan Data Aktual, Estimasi, dan Prediksi

Sistem secara ketat memisahkan tiga kategori kuantitas pada `backend/services/region_allocation.py` dan `frontend/src/components/DetailAlokasi.jsx` (tidak pernah dijumlahkan atau saling menimpa):

1. **Estimasi SADD (`estimasi`, `measure_kind="calculator_estimate"`)**: Angka kebutuhan standar yang dihitung oleh kalkulator resmi InaLogPal SADD berdasarkan parameter bencana dan jumlah penduduk/KK.
2. **Data Real SADD (`data_real`, `measure_kind="reported_need"`)**: Angka kebutuhan aktual yang dilaporkan/diterbitkan pada bagian `bencana` di InaLogPal SADD.
3. **Prediksi Model SDSS (`prediction`, `model_prediction`)**: Kuantitas yang diprediksi oleh model DNN produksi (`model/model_logistics.h5`) melalui `backend/services/region_prediction.py`, setelah lolos pengecekan *support envelope* (`SUPPORT`), kecocokan kolom `CALC_ITEMS`, kecocokan satuan, dan konversi horizon `linear_daily`.

## 2. Alur SADD, Fallback Administratif, dan Detail Alokasi

```mermaid
flowchart TD
    REQ["Request: GET /api/allocation/{adm4_code}"] --> CHECK{"Ada record fact_needs tingkat DESA (adm4)?"}
    CHECK -->|"Ya (status: published)"| LOCAL["Tampilkan Estimasi SADD & Data Real SADD Desa"]
    LOCAL --> DNN["Jalankan region_prediction.py (model_logistics.h5)"]
    DNN -->|"Input dalam SUPPORT & unit cocok"| PRED["Tampilkan Prediksi Model SDSS + Selisih (Estimasi - Real)"]
    DNN -->|"Di luar SUPPORT / input kosong"| UNAVAIL["Tampilkan prediction_unavailable + alasan"]
    CHECK -->|"Tidak (status: no_records)"| FB["Cari Fallback: KECAMATAN -> KABUPATEN/KOTA -> PROVINSI"]
    FB -->|"Ditemukan di tingkat induk"| SHOWFB["Tampilkan label sumber (mis. Data SADD Kecamatan) sebagai display-only"]
    FB -->|"Tidak ditemukan di semua tingkat"| EMPTY["Tampilkan status unavailable secara jujur"]
```

## 3. Alur WorldPop, Dukcapil, dan Estimasi KK

- **Jalur Terkelola (`region_allocation.py`)**:
  - `fact_households` (Dukcapil) menyediakan `total_households` (`kk`), sedangkan `fact_population` (WorldPop/Dukcapil) menyediakan `population` (`people`).
  - `reconcile_dukcapil_worldpop()` menghitung `KK Dukcapil * (Populasi WorldPop / Penduduk Dukcapil)` hanya jika kedua sumber tersedia pada periode yang sama; jika tidak, statusnya `unavailable`.
  - Modul ini **tidak pernah** menggunakan `total_households` sebagai `affected_households` dan **tidak pernah** mengalikan/membagi dengan ukuran rata-rata KK.
- **Jalur MCDA Dashboard (`backend/services/logistics.py`)**:
  - Pada `calculate_priority_scores(zones)`, populasi diambil dari `fact_population` berdasarkan `adm4_code`, atau fallback ke `services/population.py` (cache WorldPop v1).
  - Jika populasi tidak tersedia atau melebihi batas wajar terhadap jumlah kerusakan, digunakan estimasi `affected_est = max(count * AVG_KK_SIZE, AVG_KK_SIZE)` dengan `AVG_KK_SIZE = 4` dan diberi label `pop_source = "Estimasi KK"` (bukan WorldPop).

## 4. Prioritas MCDA (`backend/services/logistics.py` & `App.jsx`)

Prioritas zona dihitung menggunakan 3 pilar berbobot sama (`1/3` masing-masing, metode *equal-weight* Dawes 1979):
1. **Kerusakan Fisik**: `log1p(damage_count)` ternormalisasi min-max.
2. **Demografi Terdampak**: `log1p(population)` ternormalisasi min-max.
3. **Waktu Kritis**: Peluruhan bertahap berdasarkan `elapsed_hours` (termasuk *Golden Time* 24–72 jam).

Skor akhir diskalakan ke `[0.15, 0.98]` di backend (dan `[0.18, 0.96]` di frontend) dengan kategori: **Kritis** (`>= 0.65`), **Siaga** (`0.40 – 0.64`), dan **Waspada** (`< 0.40`).
