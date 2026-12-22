# Phase 2J-R UI Refinement & Semantic Consistency Correction Report

Tanggal: 2026-12-16

## 1. Masalah UI yang Ditemukan & Perbaikan
- **Header Fallback SADD pada `DetailAlokasi.jsx`**: Ketika desa seperti **Graha Indah (`ID6471030006`)** tidak memiliki data SADD tingkat desa (`status: "no_records"`) dan menggunakan referensi induk (`Provinsi Kalimantan Timur`), header `.da-head-title` sebelumnya menampilkan `Katalog SADD · Graha Indah`.
- **Perbaikan**: [DetailAlokasi.jsx](file:///c:/Users/Jase.LAPTOP-UM736EL9/Documents/Binus/Thesis%20S2/SDSS_Post-Disaster_Food_Logistics/frontend/src/components/DetailAlokasi.jsx#L372-L374) kini menampilkan `Referensi SADD {fbLevelLabel} · {fbOrigin}` (mis. `Referensi SADD Provinsi · Kalimantan Timur`) agar konsisten dengan pill dan pemberitahuan fallback.

## 2. Konsistensi DNN & Formula Cadangan
- `build_allocation()` mengembalikan `model_id: "DNN Multi-Output Regression"` (`v20261209_060357`, `214` target aktif) pada seluruh 10 ADM4 yang diuji, terpisah dari `itemized_logistics.py` (formula cadangan 17 item).

## 3. Hasil Pemeriksaan 10 ADM4 Aktual
| Kode ADM4 | Desa | `status` | `items` | `fallback.level` | `fallback.origin_name` | `fallback.items` |
|---|---|---|---:|---|---|---:|
| `ID6471030006` | Graha Indah | `no_records` | 0 | `provinsi` | Kalimantan Timur | 214 |
| `ID8103141001` | Warasiwa | `published` | 107 | `None` | - | 0 |
| `ID3201140004` | Sumur Batu | `no_records` | 0 | `provinsi` | Jawa Barat | 214 |
| `ID7502070009` | Hepuhulawa | `published` | 107 | `None` | - | 0 |
| `ID5203100004` | Sugian | `no_records` | 0 | `provinsi` | Nusa Tenggara Barat | 214 |
| `ID7104030008` | Ambela | `no_records` | 0 | `kecamatan` | Melonguane | 214 |
| `ID1105181010` | Abeuk Geulanteu | `no_records` | 0 | `kabupaten` | Aceh Timur | 214 |
| `ID8201090023` | Gufasa | `published` | 107 | `None` | - | 0 |
| `ID1671060006` | 1 Ilir | `no_records` | 0 | `provinsi` | Sumatera Selatan | 214 |
| `ID3201010001` | - | `no_records` | 0 | `provinsi` | Jawa Barat | 214 |

## 4. Hasil Pengujian
- **Vite Production Build**: `npm run build` di `frontend/` → **berhasil** (`770 modules transformed`, `831ms`, exit code `0`).
- **ESLint (`npm run lint`)**: `19 problems (15 errors, 4 warnings)` pada file yang sudah ada sebelumnya (`App.jsx`, `DeckMap.jsx`, `RegionEvaluation.jsx`); `0` error pada `DetailAlokasi.jsx`.
- **Backend Regression Tests**: `53 passed in 25.49s` (`test_phase2af_fallback.py`, `test_phase2am_integration.py`, `test_phase2o_semantic_integrity.py`, `test_phase2y_dynamic_allocation.py`).
