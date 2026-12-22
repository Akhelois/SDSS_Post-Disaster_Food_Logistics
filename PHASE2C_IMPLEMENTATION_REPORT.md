# PHASE 2C — Implementation Report

Tanggal: 2026-12-15
Mode: implementasi **satu artefak audit terpisah**, tidak menyentuh produksi.

---

## 1. Keputusan implementasi

Delapan syarat §4 instruksi diperiksa satu per satu:

| # | Syarat | Status | Bukti |
|---|---|---|---|
| 1 | Tidak mengubah GeoJSON sumber | ✅ | hash GeoJSON identik sebelum/sesudah (dipaku tes) |
| 2 | Tidak mengubah `red_zones` produksi | ✅ | payload tidak memuat `spatial_match_status` |
| 3 | Tidak mengubah endpoint yang ada | ✅ | tidak ada perubahan `main.py` |
| 4 | Tidak mengubah `count` | ✅ | `count` tetap `int` dari `damage_count` |
| 5 | Tidak mengubah MCDA | ✅ | `logistics.py` tidak disentuh |
| 6 | Tidak mengubah SADD/alokasi | ✅ | `region_*` tidak disentuh |
| 7 | Tidak mengubah model/artefak | ✅ | hash `.keras` identik |
| 8 | Tidak menambah beban dashboard | ✅ | sidecar tidak dibaca oleh aplikasi |
| 9 | Dapat dibuat sebagai artefak terpisah & diregenerasi | ✅ | `scratch/p2b/spatial_provenance.json` |

**Semua syarat terpenuhi** → sidecar dibuat.

---

## 2. Artefak yang dibuat

| Item | Nilai |
|---|---|
| Lokasi | `backend/scratch/p2b/spatial_provenance.json` |
| Ukuran | 5.057.920 byte (~5,1 MB) |
| Records | **12.293** |
| Generator | `backend/scratch/p2b/sidecar.py` (dapat dijalankan ulang) |
| Konsumen produksi | **tidak ada** |

**Mengapa di `scratch/`, bukan `output/`:** `output/` dianggap bagian siklus dashboard
(`sdss_result.geojson` dibaca setiap payload). Menaruh sidecar di sana berisiko terbaca
oleh pipeline. `scratch/` adalah pola repo yang sudah ada untuk audit sementara
(`scratch/p2b/` dari Phase 2B), dan tidak di-ignore git sehingga tetap dapat diaudit.

---

## 3. Isi sidecar

```json
{
  "provenance_version": "spatial-provenance/1.0",
  "source_snapshot": {"geojson_file": "output/sdss_result.geojson",
                      "geojson_sha256": "<hash>", "feature_count": 12293},
  "boundary": {"dataset_id": "IDN_Final_WGS84.parquet",
               "sha256": "d417430ad925675fb55cee8721e50bfb470671054b6af1244eb3866639bd909a",
               "crs": "EPSG:4326", "row_count": 81912},
  "matching": {"method": "geopandas.sjoin predicate=within, single hit",
               "predicate": "within", "crs_source": "EPSG:4326",
               "crs_boundary": "EPSG:4326",
               "algorithm_version": "spatial-provenance/1.0"},
  "is_derived": true,
  "is_official_event_id": false,
  "notes": "Derived audit artifact. Not an official event identity. Not consumed by production.",
  "status_counts": {"OUTSIDE_BOUNDARY": 20, "SINGLE_ADM4_SPATIAL_MATCH": 12273},
  "source_record_key_collisions": 0,
  "records": [ ... 12293 entri ... ]
}
```

Setiap record:

| Field | Contoh |
|---|---|
| `source_record_key` | SHA-256 64 hex |
| `source` | `"BMKG"` |
| `original_lon`, `original_lat` | koordinat asli |
| `spatial_match_status` | `SINGLE_ADM4_SPATIAL_MATCH` |
| `matched_adm4_code` | `"ID3277030004"` |
| `matched_adm3_code` / `adm2` / `adm1` | prefix 7 / 6 / 4 digit |
| `source_event_date` | nilai asli, **tidak** diubah |
| `processed_at` | nilai asli |

**Tidak ada** `source_record_id` (tidak tersedia di sumber) dan **tidak ada**
`provenance_created_at` (agar sidecar byte-identik).

---

## 4. Source record key

```
payload = {source, scene_id, event_date, processed_at,
           lon: repr(round(lon,7)), lat: repr(round(lat,7)),
           disaster_type, confidence: repr(round(conf,4))}
source_record_key = sha256(json.dumps(payload, sort_keys=True, separators=(',',':')))
```

Sifat yang terbukti:

| Sifat | Hasil |
|---|---|
| Deterministik | ✅ |
| Tidak bergantung urutan baris | ✅ (`random.shuffle` → himpunan kunci sama) |
| Tidak berbasis koordinat saja | ✅ (tanggal/sumber/scene berbeda → kunci berbeda) |
| Collision | **0** pada 12.293 record |
| Diklaim sebagai ID resmi | ❌ (`is_official_event_id: false`) |

**Risiko collision:** dua record dengan **seluruh** field di atas identik akan memiliki
kunci sama. Bila terjadi, keduanya adalah rekaman identik secara atribut sehingga
penggabungan tidak kehilangan informasi. Pada dataset ini collision = 0.

---

## 5. Verifikasi dampak terhadap sistem

Perintah: `python scratch/p2b/verify_sidecar.py` dan pemanggilan `main.get_dashboard_data()`.

| Aspek | Hasil |
|---|---|
| `count` per zona | tetap `int` dari `damage_count`, tidak berubah |
| `priority_score` | tidak berubah (logika tidak disentuh) |
| `snapshot.pool_sha256` | tidak berubah karena sidecar tidak masuk payload |
| Field `spatial_match_status` di payload | **tidak ada** (0 zona) |
| SADD fallback | tidak tersentuh |
| 17 output logistik | tidak tersentuh |
| Dynamic DNN | tidak tersentuh |
| Dashboard | tidak membaca sidecar |

Catatan: jumlah zona pada payload saat verifikasi adalah **825** (bukan 822) karena
`sdss_result.geojson` terus diperbarui oleh scheduler — pergerakan data yang sah, bukan
akibat Phase 2C.

---

## 6. Yang **tidak** diimplementasikan

| Item | Alasan |
|---|---|
| Menulis metadata ke `red_zones` | mengubah kontrak `/` → butuh persetujuan |
| Menambah endpoint provenance | dilarang tanpa persetujuan |
| Menyalakan deduplikasi | dilarang; dampak MCDA besar (Phase 2B) |
| `source_record_id` | tidak ada di sumber; tidak boleh dikarang |
| Database/sistem penyimpanan baru | dilarang |

---

## 7. Perubahan file

| File | Status |
|---|---|
| `backend/scratch/p2b/sidecar.py` | baru (generator) |
| `backend/scratch/p2b/spatial_provenance.json` | baru (artefak) |
| `backend/scratch/p2b/verify_sidecar.py` | baru (verifikasi) |
| `backend/tests/test_phase2c_spatial_provenance.py` | baru (25 tes) |
| `PHASE2C_*.md` (5 dokumen) | baru |

**Tidak ada file produksi yang diubah.**

---

## 8. Temuan yang belum terverifikasi

| Pertanyaan | Status |
|---|---|
| Apakah 20 titik OUTSIDE seharusnya masuk wilayah lain | **TIDAK DAPAT DIVERIFIKASI** |
| Apakah kunci harus dinaikkan versinya bila skema berubah | **prosedur belum diuji** |
| Apakah sidecar layak dijadikan input pipeline | **butuh persetujuan** |
