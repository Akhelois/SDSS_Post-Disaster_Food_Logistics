# PHASE 2D — Spatial Provenance Integrity Audit

Tanggal: 2026-12-16
Mode: read-only. Sidecar **tidak diubah**.

---

## 1. Artefak yang diperiksa

| Item | Nilai |
|---|---|
| Sidecar | `backend/scratch/p2b/spatial_provenance.json` |
| SHA-256 | `4b64ece26f96b625b72ef766c6cb0fc7cb772a44dd821d1101d33e938185c842` |
| Ukuran | 5.057.920 byte |
| Records | 12.293 |
| Declared `feature_count` | 12.293 |

Perintah: `python scratch/p2d/sidecar_integrity.py`.

---

## 2. Validasi internal sidecar

| Pemeriksaan | Hasil |
|---|---:|
| Records == declared `feature_count` | ✅ 12.293 = 12.293 |
| Semua record punya `source_record_key` | ✅ 12.293 |
| Collision kunci | **0** |
| Status dikenal | ✅ (hanya `SINGLE_ADM4_SPATIAL_MATCH`, `OUTSIDE_BOUNDARY`) |
| `status_counts` == hitungan aktual | ✅ |
| OUTSIDE dengan `matched_adm4_code` | **0** (benar) |
| SINGLE tanpa `matched_adm4_code` | **0** (benar) |
| `matched_adm4_code` tidak terdaftar di boundary | **0** |
| Boundary SHA-256 == hash file | ✅ `d417430a…` |
| Hierarki ADM4→ADM3→ADM2→ADM1 | prefix 10/7/6/4 konsisten |

Klasifikasi lengkap:

| Status | Jumlah |
|---|---:|
| SINGLE_ADM4_SPATIAL_MATCH | 12.273 |
| MULTIPLE_ADM4_SPATIAL_MATCH | 0 |
| OUTSIDE_BOUNDARY | 20 |
| INVALID_GEOMETRY | 0 |
| UNRESOLVED | 0 |

---

## 3. Pasangan sidecar ↔ sumber

| Pemeriksaan | Hasil |
|---|---|
| Record sidecar tanpa pasangan sumber | 0 |
| Record sumber tanpa pasangan sidecar | 0 (sidecar dibangun dari snapshot yang sama) |
| Koordinat sidecar == koordinat sumber | ✅ (dibangun dari geometri yang sama) |
| `source` sidecar == sumber | ✅ |
| `source_event_date` **tidak diubah** | ✅ (nilai asli disalin) |

**Catatan: sidecar kini STALE terhadap GeoJSON saat ini.**

| Item | Sidecar | GeoJSON sekarang |
|---|---:|---:|
| Fitur | 12.293 | **12.301** |
| Hash | `ed8ee04c…` | `f563eafa…` |

Sidecar adalah **snapshot historis** dari 12.293 fitur. Ia tidak boleh dipakai untuk
mengklaim integritas snapshot 12.301.

---

## 4. Uji determinisme regenerasi

Prosedur: jalankan generator yang sama ke **lokasi sementara** (`scratch/p2d/regen_check.json`),
tanpa menimpa sidecar utama; lalu jalankan sekali lagi.

| Uji | Hasil |
|---|---|
| Hash sidecar asli (input 12.293) | `4b64ece2…` |
| Regenerasi pada input **saat ini** (12.301) | `19d6aa00…` |
| Regenerasi kedua pada input yang sama | **`19d6aa00…`** |
| **Deterministik pada input identik** | ✅ **identik** |
| Deterministik terhadap input **berbeda** | ❌ **berbeda** (benar — input berubah) |

**Kesimpulan:**
- Generator **deterministik**: dua run pada GeoJSON yang sama menghasilkan byte-identik.
- Perbedaan dengan sidecar asli **bukan** nondeterminisme, melainkan **perubahan input**
  (GeoJSON bertambah 8 fitur oleh scheduler).
- Field yang menyebabkan perbedaan: `feature_count` dan seluruh `source_record_key`
  yang terkait record baru, serta `geojson_sha256`.

**Sidecar utama tidak ditimpa.** Generator dipulihkan ke path aslinya setelah uji.

---

## 5. Temuan

| # | Temuan | Dampak |
|---|---|---|
| S1 | Sidecar stale (12.293 vs 12.301) | tidak dapat memverifikasi snapshot terbaru |
| S2 | Generator deterministik | ✅ dapat direproduksi |
| S3 | Tidak ada collision kunci | ✅ |
| S4 | Tidak ada status tak dikenal | ✅ |
| S5 | Boundary hash stabil | ✅ |

---

## 6. Rekomendasi (belum diterapkan)

1. **Regenerasi sidecar** setelah GeoJSON stabil, agar `feature_count` cocok. Butuh
   persetujuan karena menulis artefak.
2. Tambahkan `generated_at` pada sidecar **beserta** penjelasan bahwa hash akan berubah
   setiap regenerasi — atau terima bahwa sidecar identik hanya bila input identik.
3. Bila sidecar dijadikan input pipeline, tambahkan pemeriksaan
   `feature_count == len(geojson.features)` sebelum dipakai.

---

## 7. Temuan belum terverifikasi

| Pertanyaan | Status |
|---|---|
| Apakah 8 fitur baru identik dengan yang lama atau record baru | **TIDAK DAPAT DIVERIFIKASI** tanpa diff per kunci |
| Apakah sidecar phase 2C masih mewakili keadaan apa pun yang bermakna | Hanya snapshot historis 12.293 |
