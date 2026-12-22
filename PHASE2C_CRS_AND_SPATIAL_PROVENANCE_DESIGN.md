# PHASE 2C — CRS Verification & Spatial Provenance Design

Tanggal: 2026-12-15
Mode: read-only audit + rancangan. Implementasi sidecar dilaporkan terpisah.

---

## 1. Verifikasi CRS dari metadata asli

Perintah: `python scratch/p2b/crs.py`, `crs3.py`.

### 1.1 GeoParquet metadata (`IDN_Final_WGS84.parquet`)

| Item | Nilai |
|---|---|
| Format | GeoParquet `version 1.0.0` |
| `primary_column` | `geometry` |
| `encoding` | WKB |
| `crs.id` | **`{"authority": "EPSG", "code": 4326}`** |
| `crs.name` | `WGS 84` |
| `crs` | PROJJSON lengkap (datum_ensemble, coordinate_system, bbox, scope) |
| `coordinate_system.subtype` | `ellipsoidal` |
| GeoPandas `.crs` | `EPSG:4326` (`is_geographic=True`, `to_epsg()=4326`) |
| Bounds | `[95.0108, -11.0076, 141.0194, 6.0769]` — konsisten dengan Indonesia |

**Authority code dibaca dari metadata**, bukan disimpulkan dari nama berkas. Hasil:
**EPSG:4326 terverifikasi**.

### 1.2 GeoJSON sumber

| Item | Nilai |
|---|---|
| Dibaca dengan | `gpd.GeoDataFrame.from_features(..., crs="EPSG:4326")` |
| CRS dideklarasikan | EPSG:4326 (dipaksakan saat pembacaan) |
| Coordinate order | lon, lat (GeoJSON spec) |

### 1.3 Kesimpulan kompatibilitas

| Pertanyaan | Jawaban |
|---|---|
| Kedua dataset CRS sama? | **Ya** — EPSG:4326 / EPSG:4326 |
| Perlu reproyeksi? | **Tidak** |
| Axis order | GeoPandas selalu x=lon, y=lat untuk EPSG:4326; tidak ada swap |
| Satuan | derajat |
| Status | **VERIFIED** (bukan UNRESOLVED) |

Tidak ada reproyeksi atau perubahan geometri dilakukan.

---

## 2. Terminologi spatial match

Nama `EXACT_SINGLE_MATCH` **tidak dipakai lagi** karena kata "exact" menyiratkan
kebenaran faktual. Diganti:

| Istilah baru | Arti |
|---|---|
| **SINGLE_ADM4_SPATIAL_MATCH** | titik berada di dalam tepat satu poligon ADM4 |
| **MULTIPLE_ADM4_SPATIAL_MATCH** | titik berada di dalam >1 poligon |
| **OUTSIDE_BOUNDARY** | titik di luar seluruh poligon |
| **INVALID_GEOMETRY** | geometri tidak dapat diproses |
| **UNRESOLVED** | bukti tidak cukup |

### 2.1 Yang **dibuktikan** dan **tidak dibuktikan** oleh spatial match

| Klaim | Status |
|---|---|
| Hubungan geometris titik ↔ poligon ADM4 | ✅ **dibuktikan** |
| Kejadian benar-benar terjadi di desa tersebut | ❌ **tidak dibuktikan** |
| Ada kerusakan bangunan | ❌ **tidak dibuktikan** |
| Ada penduduk terdampak | ❌ **tidak dibuktikan** |
| Jumlah korban/KK | ❌ **tidak dibuktikan** |

Spatial match adalah **bukti lokasi**, bukan bukti dampak.

---

## 3. Model metadata turunan (desain)

### 3.1 Pemisahan konseptual

| Lapisan | Isi | Boleh diubah? |
|---|---|---|
| **A. Source record** | field asli FIRMS/BMKG/PetaBencana | **tidak** |
| **B. Derived spatial provenance** | hasil join + atribusi | ya, sebagai artefak terpisah |
| **C. Provenance versioning** | identitas proses | ya |

### 3.2 Field lapisan B

| Field | Fungsi | Diimplementasikan? |
|---|---|---|
| `source_record_key` | kunci internal deterministik (SHA-256) | ✅ |
| `source_record_id` | ID resmi sumber | ❌ **tidak ada di sumber** → tidak dibuat |
| `source` | nama sumber | ✅ |
| `original_lon`, `original_lat` | koordinat asli | ✅ |
| `matched_adm4_code` … `matched_adm1_code` | hierarki hasil join | ✅ |
| `spatial_match_status` | status (lihat §2) | ✅ |
| `matching_method` | `geopandas.sjoin predicate=within` | ✅ |
| `boundary_dataset_id` | nama berkas | ✅ |
| `boundary_sha256` | hash berkas | ✅ |
| `source_event_date` | waktu sesuai semantik sumber | ✅ |
| `acquisition_date` | hanya bila tersedia terpisah | ❌ tidak tersedia |
| `processed_at` | waktu ingest | ✅ |
| `provenance_created_at` | waktu metadata dibuat | ❌ tidak ditulis (akan membuat hash sidecar berubah setiap regenerasi) |

**Catatan penting:** `source_record_id` sengaja **tidak dibuat** karena tidak ada ID resmi
pada ketiga sumber. `provenance_created_at` juga tidak ditulis agar sidecar dapat
direproduksi byte-identik dari input yang sama.

### 3.3 Lapisan C — provenance versioning

| Field | Nilai |
|---|---|
| `provenance_version` | `spatial-provenance/1.0` |
| `source_snapshot.geojson_sha256` | hash file GeoJSON saat dibuat |
| `boundary.sha256` | `d417430ad925675fb55cee8721e50bfb470671054b6af1244eb3866639bd909a` |
| `matching.predicate` | `within` |
| `matching.crs_source` / `crs_boundary` | `EPSG:4326` |
| `matching.algorithm_version` | `spatial-provenance/1.0` |

Tujuan: bila boundary atau algoritma berubah, hash/versi berubah dan hasil join lama tidak
dapat disalahartikan sebagai hasil baru.

---

## 4. Batasan desain

1. **Kunci internal bukan event ID.** Satu kejadian dapat memiliki banyak baris dengan
   kunci berbeda (lokasi berbeda).
2. **Tidak ada validasi faktual.** Status hanya menyatakan hubungan geometris.
3. **Urutan baris tidak memengaruhi kunci**, tetapi **urutan records di sidecar**
   diurutkan berdasarkan kunci agar deterministik.
4. **Timezone** pada `source_event_date` tidak dinormalisasi; nilai asli dipertahankan.

---

## 5. Temuan yang belum terverifikasi

| Pertanyaan | Status |
|---|---|
| Versi/nama resmi dataset BIG | **TIDAK TERCATAT** (hanya nama berkas) |
| Apakah 20 titik OUTSIDE berada di laut | **TIDAK DAPAT DIVERIFIKASI** |
| ID resmi sumber untuk FIRMS/BMKG | **TIDAK TERSEDIA** |
