# PHASE 2D — Timestamp & Source Semantics Audit

Tanggal: 2026-12-16
Mode: read-only. Tidak ada timestamp diubah atau dinormalisasi.

---

## 1. Snapshot

`sdss_result.geojson` — **12.301** fitur, sha256
`f563eafa70bd90a4ff4b204d2a8bcea2fe9a9b780ddbae06111a7192b4d8e64e`.

Perintah: `python scratch/p2d/time.py`.

---

## 2. Semantik per sumber

| Sumber | Baris | `event_date` | `processed_at` | Semantik waktu |
|---|---:|---|---|---|
| NASA FIRMS | 11.464 | 11.464 (0 null) | 11.464 | **tanggal akuisisi sensor (harian)** |
| BMKG | 701 | **681** (20 null) | 674 | **waktu kejadian gempa** (dari `scene_id`) |
| PetaBencana | 134 | 134 (0 null) | 134 | **waktu laporan dibuat** (`created_at`) |
| tanpa `source` | 2 | **0** (2 null) | 2 | **tidak diketahui** |

---

## 3. Format dan timezone

| Sumber | Format | Timezone |
|---|---|---|
| NASA FIRMS | `date-only` 11.180, `space-sep` 284 | **naive** 11.464 (tanpa offset) |
| BMKG | `iso-T` 679, `space-sep` 1, `date-only` 1, kosong 20 | **utc 179, offset 498, naive 4** |
| PetaBencana | `space-sep` 134 | **naive** 134 |
| tanpa source | kosong 2 | — |

### 3.1 Implikasi timezone

- **BMKG**: 179 baris UTC (`+00:00`) dan 498 baris dengan offset (mis. `+07:00`).
  `_event_elapsed_hours` sudah mengonversi ke `Asia/Jakarta` sebelum pengurangan.
- **FIRMS & PetaBencana**: naive. Diasumsikan waktu lokal Jakarta; bila sebenarnya UTC,
  selisih 7 jam **tidak terdeteksi**. **TIDAK DAPAT DIVERIFIKASI** dari data.

---

## 4. Yang dibuktikan dan tidak dibuktikan

### 4.1 NASA FIRMS

| Klaim | Status |
|---|---|
| Titik hotspot terdeteksi pada tanggal tersebut | ✅ sesuai sumber |
| Kebakaran terjadi pada tanggal itu | ❌ **tidak dibuktikan** — tanggal akuisisi harian hanya menyatakan sensor melihat anomali termal |
| Waktu kejadian dalam jam | ❌ **tidak tersedia** (resolusi harian) |
| Bangunan rusak | ❌ tidak dibuktikan |

### 4.2 BMKG

| Klaim | Status |
|---|---|
| Ada kejadian seismik pada waktu tersebut | ✅ sesuai sumber (`scene_id` memuat waktu) |
| Gempa dirasakan/merusak di desa tersebut | ❌ tidak dibuktikan |
| Timestamp adalah waktu pembaruan data, bukan kejadian | **TIDAK DAPAT DIVERIFIKASI** — pola `nowcast` `YYYY.MM.DD.HH.MM` dibaca sebagai waktu kejadian |
| Seluruh titik dalam satu scene = satu gempa | **PROBABLE** (scene_id sama) tetapi tidak terbukti |

### 4.3 PetaBencana

| Klaim | Status |
|---|---|
| Laporan dibuat pada waktu tersebut | ✅ (`created_at`) |
| Kejadian terjadi pada waktu tersebut | ❌ **tidak dibuktikan** — laporan bisa dibuat setelah kejadian |
| Isi laporan benar | ❌ tidak dibuktikan (laporan warga) |

### 4.4 Tanpa source

Kedua record: `source=null`, `event_date=null`, `disaster_type=null`,
`scene_id=evt_7.0s_107.5e_20260803`. **Asal tidak dapat diverifikasi.**

---

## 5. Pemeriksaan anomali

| Pemeriksaan | Hasil |
|---|---|
| `event_date` di masa depan relatif `processed_at` (>1 hari) | **0** di semua sumber |
| Timestamp kosong | 22 (`BMKG` 20 + tanpa source 2) |
| Format tidak valid | 0 terdeteksi |
| `processed_at` dipakai sebagai `event_date` | **tidak** (dipisah di `_event_elapsed_hours`) |

---

## 6. Terminologi yang harus dijaga

| Istilah | Arti |
|---|---|
| **waktu kejadian** | waktu fenomena terjadi (BMKG scene, ideal) |
| **waktu observasi sensor** | waktu satelit melihat (FIRMS = tanggal) |
| **waktu laporan dibuat** | `created_at` PetaBencana |
| **waktu ingestion/proses** | `processed_at` |

Sistem **tidak** mengubah, mengonversi, atau menormalkan nilai sumber. `processed_at`
tidak pernah dipakai sebagai waktu kejadian.

---

## 7. Temuan belum terverifikasi

| Pertanyaan | Status |
|---|---|
| Apakah timestamp naive FIRMS/PetaBencana adalah UTC | **TIDAK DAPAT DIVERIFIKASI** |
| Apakah BMKG `scene_id` nowcast = waktu kejadian atau pembaruan | **TIDAK DAPAT DIVERIFIKASI** dari kode |
| Apakah laporan PetaBencana mendahului atau mengikuti kejadian | **TIDAK DAPAT DIVERIFIKASI** |
| Asal record `evt_*` | **TIDAK DAPAT DIVERIFIKASI** |
