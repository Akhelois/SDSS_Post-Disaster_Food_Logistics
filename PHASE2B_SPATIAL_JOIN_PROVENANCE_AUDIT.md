# PHASE 2B — Spatial Join & Provenance Audit

Tanggal: 2026-12-15
Mode: **read-only**. Tidak ada metadata yang ditulis ke produksi.

---

## 1. File dan fungsi yang diperiksa

| Berkas/Fungsi | Peran |
|---|---|
| `backend/output/sdss_result.geojson` | 12.293 titik kejadian |
| `backend/data/batas_desa/IDN_Final_WGS84.parquet` | 81.912 poligon ADM4 |
| `backend/main.py` → `load_geodata`, join `gpd.sjoin(..., predicate='within')` | join spasial runtime |
| `backend/main.py` → `_adm4_for_polygon(coords)` | resolusi ADM4 dari poligon zona |
| `backend/services/geodata.py` → `extract_event_date` | provenance tanggal |

Perintah: `python scratch/p2b/join2.py`, `scratch/p2b/prov.py`.

---

## 2. CRS dan validitas geometri

| Item | Nilai |
|---|---|
| CRS GeoJSON | WGS 84 (EPSG:4326), dari `from_features(crs="EPSG:4326")` |
| CRS boundary | **WGS 84 (EPSG:6326 datum, geographic)** — sesuai, tanpa reproyeksi |
| Baris boundary | 81.912 |
| Geometri boundary valid | **81.912 / 81.912 (100%)** |
| Geometri titik valid | 12.293 / 12.293 (100%) |

Tidak ada perbedaan CRS yang memerlukan transformasi.

---

## 3. Hasil klasifikasi join

Predikat yang dipakai produksi: **`within`**.

| Klasifikasi | Jumlah | Persentase |
|---|---:|---:|
| **EXACT_SINGLE_MATCH** | **12.273** | **99,84%** |
| **MULTIPLE_MATCH** | **0** | 0,00% |
| **OUTSIDE_BOUNDARY** | **20** | **0,16%** |
| **INVALID_GEOMETRY** | **0** | 0,00% |
| **UNRESOLVED** | **0** | 0,00% |

ADM4 unik yang tercocokkan: **1.206** desa.

### 3.1 Temuan penting

- **MULTIPLE_MATCH = 0** → tidak ada titik yang jatuh di dua poligon. Predikat `within`
  tidak menghasilkan ambiguitas pada dataset ini.
- **OUTSIDE_BOUNDARY = 20** → titik di luar seluruh poligon (kemungkinan di laut atau di
  luar cakupan batas desa). Titik ini **tidak dipaksakan** ke desa terdekat; mereka tidak
  memperoleh ADM4.
- **Tidak ada pemaksaan ke desa terdekat** dalam kode produksi: join memakai `within`,
  bukan `nearest`.

---

## 4. Provenance waktu

| Field | Sumber | Semantik | Ketersediaan | Keterbatasan |
|---|---|---|---|---|
| `event_date` (BMKG) | `scene_id` / nowcast | **waktu kejadian gempa** | 671/697 | 20 kosong; tz-aware pada 179+494 baris |
| `event_date` (PetaBencana) | `created_at` | **waktu laporan warga dibuat** | 134/134 | naive (tz dilucuti) |
| `event_date` (FIRMS) | tanggal citra | **tanggal akuisisi sensor (harian)** | 11.456/11.460 | bukan waktu kejadian; resolusi 1 hari |
| `event_date` (tanpa source) | — | tidak diketahui | 0/2 | **TIDAK DAPAT DIVERIFIKASI** |
| `processed_at` | pipeline | waktu ingest/proses | 12.266/12.293 (99,8%) | **bukan** waktu kejadian, tidak dipakai MCDA |

Distribusi zona waktu `event_date`:

| Format | Baris |
|---|---:|
| naive (tanpa offset) | 11.598 |
| dengan offset (`+07:00` dll) | 494 |
| UTC (`+00:00`/`Z`) | 179 |
| kosong | 22 |

**`processed_at` tidak pernah dipakai sebagai waktu kejadian.** `_event_elapsed_hours`
membaca `event_date` saja; timestamp tz-aware dikonversi ke `Asia/Jakarta`.

### 4.1 Keterbatasan waktu

- 22 baris tanpa `event_date` → `elapsed_hours = None` (tidak diisi waktu sekarang).
- FIRMS: tanggal akuisisi **bukan** tanggal kejadian kebakaran.
- 11.598 baris naive: diasumsikan waktu lokal Jakarta; bila sebenarnya UTC, selisih 7 jam
  tidak terdeteksi.

---

## 5. Rancangan metadata provenance join (rekomendasi, belum diimplementasikan)

Diusulkan sebagai **metadata turunan** yang terpisah dari data sumber:

| Field | Isi | Catatan |
|---|---|---|
| `source_record_id` | ID stabil dari sumber (bila ada) | FIRMS/BMKG tidak menyediakan ID resmi → `null` |
| `source` | `BMKG` / `PetaBencana` / `NASA FIRMS` | sudah ada |
| `original_coordinates` | `[lon, lat]` dari geometri sumber | tidak diubah |
| `matched_adm4_code` | kode hasil join | null bila OUTSIDE_BOUNDARY |
| `matched_adm3_code` / `matched_adm2_code` | prefix 7/4 digit | null bila tidak cocok |
| `spatial_match_status` | `EXACT_SINGLE_MATCH` \| `OUTSIDE_BOUNDARY` \| … | sesuai §3 |
| `boundary_dataset_version` | hash/versi `IDN_Final_WGS84` | belum tersedia |
| `matching_method` | `within` + nama fungsi | |
| `processing_timestamp` | waktu join dijalankan | |

**Status: TIDAK diimplementasikan.** Alasan: menambah field ke `red_zones` mengubah
payload `/` (kontrak API), dan audit ini belum membuktikan bahwa perubahan itu diperlukan
untuk memperbaiki bug. Sesuai §8 instruksi, perubahan kontrak harus menunggu persetujuan.

---

## 6. Konsistensi hierarki

| Pemeriksaan | Hasil |
|---|---|
| ADM4 → ADM3 → ADM2 → ADM1 prefix konsisten | ✅ (prefix 10/7/4/2 digit dari boundary yang sama) |
| `adm4_code` pada payload dashboard | **822/822** terisi |
| Zona dengan `adm4` tapi tanpa `adm4_code` | 0 |
| Titik OUTSIDE_BOUNDARY memengaruhi zona | 0 (tidak membuat zona) |

---

## 7. Temuan yang belum terverifikasi

| Pertanyaan | Status |
|---|---|
| Apakah 20 titik OUTSIDE_BOUNDARY berada di laut atau di luar cakupan BIG? | **TIDAK DAPAT DIVERIFIKASI** tanpa inspeksi manual |
| Versi dataset boundary | **TIDAK TERCATAT** (nama berkas saja, tanpa hash/versi) |
| Apakah ada titik di wilayah sengketa batas? | **TIDAK DAPAT DIVERIFIKASI** |

---

## 8. Kesimpulan

- Join spasial berjalan **bersih**: 99,84% exact single match, 0 multiple match,
  0 geometri invalid.
- 20 titik di luar batas **tidak dipaksakan**.
- Waktu kejadian terpisah tegas dari waktu ingest.
- Metadata provenance join **belum** ada; rancangan disediakan untuk keputusan lanjutan.
