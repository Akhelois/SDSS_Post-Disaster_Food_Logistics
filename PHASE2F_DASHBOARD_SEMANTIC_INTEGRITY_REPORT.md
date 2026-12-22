# PHASE 2F — Dashboard Semantic Integrity Report

Tanggal: 2026-12-16
Mode: **read-only**. Nol file produksi diubah.

---

## 1. Baseline

| Item | Nilai |
|---|---|
| Branch / HEAD | `main` / `352dd797` |
| `sdss_result.geojson` | `f563eafa70bd90a4ff4b204d2a8bcea2fe9a9b780ddbae06111a7192b4d8e64e` |
| Fitur GeoJSON | 12.301 |
| Boundary | `d417430ad925675f…` |
| Sidecar | `4b64ece26f96b625…` |
| Model | `5fed70321570443e…` / `6dfd7c59f3156f59…` |

---

## 2. Rekonsiliasi lengkap 12.301 → 11.904 (TERBUKTI)

Phase 2E gagal mereproduksi angka payload. Phase 2F menemukan **dua gerbang** yang
terlewat. Perintah: `python scratch/p2f/full_recon.py`, `rawpts.py`.

| # | Tahap | Jumlah | Keterangan |
|---|---|---:|---|
| 1 | GeoJSON + PetaBencana live | **12.318** | 12.301 + 17 |
| 2 | `confidence >= 0.2` | 12.318 | 0 dibuang |
| 3 | Sjoin `within` | 12.318 | |
| 4 | **`mask_keep`** (BMKG/PB **atau** `index_right` terisi) | **12.312** | **−6** ← `total_damage` |
| 5 | `desa_col != 'Tidak Diketahui'` | 12.312 | −0 |
| 6 | Zona setelah groupby | 1.220 | |
| 7 | Filter `count < 2` & tanpa BMKG/PB | 840 zona | −380 zona |
| 8 | **Gerbang `raw_pts`** (titik di dalam `buffer(0.0001)` poligon) | **828 zona / 11.904 record** | **−12 zona / −14 record** |

### 2.1 Dua gerbang yang terlewat di Phase 2E

| Gerbang | Lokasi | Efek |
|---|---|---|
| `mask_keep` | `main.py:359-360` | `total_damage` = 12.312, bukan 12.318 |
| `if not raw_pts: continue` | `main.py:473-474` | 12 zona dibuang |

### 2.2 Selisih 14 record — terjelaskan

12 zona dengan `raw_pts` kosong:

| Desa | `count` | Sumber |
|---|---:|---|
| Baleendah | 1 | PetaBencana |
| Bengkel | 1 | BMKG |
| Kehli | **2** | BMKG + NASA FIRMS |
| Lubuk Betung Inderapura | 1 | BMKG |
| Ndehes | 1 | BMKG |
| Sendangsari | 1 | BMKG |
| Surau Gadang | 1 | PetaBencana |
| Tamalanrea Indah | 1 | PetaBencana |
| Tamansari | 1 | PetaBencana |
| Telutu Jaya | 1 | BMKG |
| Tolinggula Pantai | **2** | BMKG + NASA FIRMS |
| Wimoni | 1 | BMKG |

**Jumlah record = 10×1 + 2×2 = 14.** Cocok persis dengan selisih 11.918 → 11.904.

**Penyebab:** titik-titik tersebut berada di dalam poligon boundary (lolos `within`),
tetapi **di luar** `Polygon(polygon).buffer(0.0001)` — poligon hasil `desa_to_polygon`
yang mungkin berbeda bentuknya (presisi/penyederhanaan) dari geometri asli.

---

## 3. `total_kk` dan `total_damage`

| Field | Nilai | Definisi sebenarnya | Klasifikasi |
|---|---:|---|---|
| `total_damage` | 12.312 | `len(df_raw)` setelah `mask_keep` | **VERIFIED** |
| `total_kk` | 12.312 | **identik** dengan `total_damage` | **SEMANTICALLY_INCORRECT** |

### 3.1 Mengapa `total_kk` salah makna

| Klaim yang disiratkan nama | Kenyataan |
|---|---|
| jumlah KK terdampak | tidak ada kolom KK per baris |
| dikonversi dari populasi | tidak ada konversi |
| berbeda dari `total_damage` | **nilainya sama persis** |

`total_kk` adalah **jumlah baris record**, bukan KK. Klasifikasi:
**SEMANTICALLY_INCORRECT**.

---

## 4. `total_logistics`

```python
"beras": total_damage * LOGISTIK_PER_KK['Beras (kg)'],   # × 5 komoditas
```

| Aspek | Temuan |
|---|---|
| Basis | **jumlah baris record** (12.312) |
| Konstanta | `LOGISTIK_PER_KK` (per KK) |
| Semantik | mengalikan **jumlah laporan** dengan **konstanta per-KK** |
| Dibandingkan SADD | SADD = kebutuhan per kategori/subgroup/unit dengan provenance |
| Kesimpulan | **bukan** kebutuhan, **bukan** alokasi berbasis SADD |

**Klasifikasi: SEMANTICALLY_INCORRECT** bila disajikan sebagai kebutuhan/alokasi.
**DESIGN_DECISION_REQUIRED** untuk menentukan apakah field ini dipertahankan.

---

## 5. Apakah memengaruhi keputusan?

| Field | Dipakai frontend aktif? | MemengaruhiUI? |
|---|---|---|
| `total_damage` | **tidak** | tidak |
| `total_kk` | **tidak** | tidak |
| `total_logistics` | **tidak** | tidak |
| `metrics.active_areas` | hanya di `MetricCards.jsx` (tidak diimpor) | tidak |
| `metrics.estimated_impacts` | hanya di `MetricCards.jsx` (tidak diimpor) | tidak |

Detail di `PHASE2F_FRONTEND_METRIC_USAGE_REPORT.md`.

---

## 6. Ringkasan klasifikasi

| Temuan | Klasifikasi |
|---|---|
| Rekonsiliasi 12.301 → 11.904 | **VERIFIED** (dua gerbang terbukti) |
| Selisih 14 record | **VERIFIED** (12 zona, 14 record teridentifikasi) |
| `total_damage` = `len(df_raw)` setelah mask_keep | **VERIFIED** |
| `total_kk` = `total_damage` | **SEMANTICALLY_INCORRECT** |
| `total_logistics` = count × konstanta | **SEMANTICALLY_INCORRECT** (bila disebut kebutuhan) |
| Field tersebut tidak dipakai UI aktif | **VERIFIED** |

---

## 7. Rekomendasi (belum diterapkan, butuh persetujuan)

1. Ganti nama `total_kk` → `total_source_records` atau hapus.
2. Jangan tampilkan `total_logistics` sebagai kebutuhan; bila dipakai, tandai sebagai
   ilustrasi, bukan alokasi.
3. Dokumentasikan `total_damage` = baris record **setelah `mask_keep`** (bukan seluruh
   GeoJSON, bukan `sum(count)`).
4. Dokumentasikan gerbang `raw_pts` karena ia membuang 12 zona tanpa jejak di UI.
