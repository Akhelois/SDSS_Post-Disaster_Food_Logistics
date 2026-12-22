# PHASE 2D — Baseline & Source Integrity Audit

Tanggal: 2026-12-16
Mode: read-only.

---

## 1. Baseline Git

| Item | Nilai |
|---|---|
| Branch | `main` |
| HEAD | `352dd797` |
| Perubahan lokal pra-2D | 11 berkas `M` (tidak disentuh) |

---

## 2. Hash snapshot saat audit dimulai

| Artefak | SHA-256 |
|---|---|
| `sdss_result.geojson` | `f563eafa70bd90a4ff4b204d2a8bcea2fe9a9b780ddbae06111a7192b4d8e64e` |
| `spatial_provenance.json` (sidecar) | `4b64ece26f96b625b72ef766c6cb0fc7cb772a44dd821d1101d33e938185c842` |
| `IDN_Final_WGS84.parquet` | `d417430ad925675fb55cee8721e50bfb470671054b6af1244eb3866639bd909a` |
| `dynamic_dnn_v20261209_060357.keras` | `5fed70321570443e2fcca25871c09426d228fdf32df51ab48bfec1b84093b341` |
| `adm4_dnn_log1p.keras` | `6dfd7c59f3156f597c63e4afe72285713a8135c1637b83f8d8c30a06fd597796` |

---

## 3. Perubahan snapshot sejak Phase 2C

| Item | Phase 2C | Phase 2D | Selisih |
|---|---:|---:|---:|
| Fitur GeoJSON | 12.293 | **12.301** | **+8** |
| Sidecar `feature_count` | 12.293 | 12.293 (tidak diregenerasi) | — |
| Hash GeoJSON di sidecar | `ed8ee04c…` | `f563eafa…` | **berbeda** |

**Penyebab:** `output/sdss_result.geojson` diperbarui oleh scheduler
(`processed_events.json`/`new_event.flag` sudah `M` sebelum Phase 2D). Ini **pergerakan
data yang sah**, bukan perubahan yang disebabkan audit.

**Konsekuensi:** sidecar Phase 2C kini **stale** — ia memuat snapshot 12.293, sedangkan
GeoJSON berisi 12.301. Sidecar **tidak** diperbarui pada Phase 2D (dilarang).

---

## 4. Jumlah record per sumber (snapshot 12.301)

| Sumber | Baris |
|---|---:|
| NASA FIRMS | 11.464 |
| BMKG | 701 |
| PetaBencana | 134 |
| tanpa `source` | 2 |
| **Total** | **12.301** |

## 5. Jumlah berdasarkan `spatial_match_status`

Dihitung ulang terhadap GeoJSON saat ini (join `within`, hit tunggal):

| Status | Jumlah |
|---|---:|
| SINGLE_ADM4_SPATIAL_MATCH | **12.281** |
| MULTIPLE_ADM4_SPATIAL_MATCH | **0** |
| OUTSIDE_BOUNDARY | **20** |
| INVALID_GEOMETRY | 0 |
| **Total** | **12.301** |

ADM4 unik: **1.209**.

## 6. Zona dashboard

| Item | Nilai |
|---|---:|
| Zona pada payload `/` | **828** |
| `sum(zona.count)` | **11.904** |
| `metrics.total_damage` | **12.312** |

---

## 7. Temuan penting — koreksi terhadap Phase 2C

Phase 2C menyatakan dashboard mengagregasi **12.271** baris (12.273 dikurangi 2 karena
`wilayah == 'Tidak Diketahui'`). **Hasil itu keliru.**

Replikasi jalur produksi membuktikan:

| Tahap | Baris |
|---|---:|
| Fitur GeoJSON | 12.301 |
| Inside boundary (sjoin) | **12.281** |
| Setelah `wilayah == 'Tidak Diketahui'` | **12.281** (0 dikeluarkan) |
| Setelah filter `count < 2 & tanpa BMKG/PetaBencana` | **11.901** |
| `sum(zona.count)` aktual | **11.904** |

**Mengapa 2 record tidak dikeluarkan:** kolom `desa_col` yang dipilih produksi adalah
**`ADM4_EN`** (kolom pertama yang `notna`), bukan `wilayah`. Kedua record bermasalah
memiliki `ADM4_EN = "Tarumajaya"`, sehingga lolos filter. Hanya 20 baris yang memerlukan
fallback ke `wilayah`, dan semuanya berhasil diisi.

**Mengapa 380 baris tidak muncul di `count`:** filter
`if damage_count < 2 and not is_bmkg and not has_pb: continue` membuang **seluruh zona**
yang hanya punya 1 titik laporan dan tidak berasal dari BMKG/PetaBencana. Ini juga
menjelaskan selisih `metrics.total_damage` (12.312 = jumlah baris mentah `len(df_raw)`)
dengan `sum(count)` (11.904).

Rincian lengkap di `PHASE2D_TWO_RECORD_ATTRIBUTION_AUDIT.md`.

---

## 8. Batasan

1. Angka 828 zona dan 11.904 `sum(count)` adalah snapshot **saat audit**; scheduler dapat
   mengubahnya.
2. Sidecar Phase 2C tidak dapat dipakai untuk memverifikasi snapshot 12.301.
3. `metrics.total_damage` ≠ `sum(count)` karena definisi berbeda (baris mentah vs baris
   dalam zona yang lolos filter).

## 9. Temuan belum terverifikasi

| Pertanyaan | Status |
|---|---|
| Apakah filter `count < 2` disengaja secara metodologis | **TIDAK TERCATAT** di dokumentasi |
| Apakah 8 fitur baru mengubah peringkat MCDA | **TIDAK DAPAT DIBANDINGKAN** (snapshot berbeda) |
