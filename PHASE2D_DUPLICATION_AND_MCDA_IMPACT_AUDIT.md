# PHASE 2D — Duplication & MCDA Impact Audit

Tanggal: 2026-12-16
Mode: read-only. Tidak ada deduplikasi, tidak ada perubahan `count` atau MCDA.

---

## 1. Snapshot

`sdss_result.geojson` — **12.301** fitur
(`f563eafa70bd90a4ff4b204d2a8bcea2fe9a9b780ddbae06111a7192b4d8e64e`).

Perintah: `python scratch/p2d/dup2.py`.

---

## 2. Definisi tiga alternatif (ULANG, snapshot baru)

| Definisi | Unique | Reduksi |
|---|---:|---:|
| **A** — koordinat persis + `event_date` persis | **1.718** | 86,0% |
| **B** — koordinat bulat 5dp + `event_date` persis | **1.718** | 86,0% |
| **C** — koordinat bulat 5dp + tanggal saja | **1.570** | 87,2% |

Perbandingan dengan Phase 2C: A/B 1.713 → 1.718, C 1.566 → 1.570 (8 fitur baru).

---

## 3. Perbandingan per sumber (definisi B)

| Sumber | Records | Unique B | Reduksi |
|---|---:|---:|---:|
| NASA FIRMS | 11.464 | **984** | **91,4%** |
| BMKG | 701 | 598 | 14,7% |
| PetaBencana | 134 | 134 | 0,0% |
| tanpa source | 2 | 2 | 0,0% |

**FIRMS menyumbang hampir seluruh duplikasi** (11.464 → 984).

---

## 4. Sifat duplikasi

| Pemeriksaan | Hasil |
|---|---:|
| Koordinat yang berulang | **345** |
| Baris berlebih dari koordinat berulang | **11.071** |
| Koordinat dengan >1 tanggal berbeda | **152** |
| Record yang identik secara atribut | **0** |

---

## 5. Lima hal yang harus dibedakan tegas

| # | Konsep | Pada dataset ini |
|---|---|---|
| 1 | Record duplikat **atribut** | **0** — tidak ada salinan byte-identik |
| 2 | Observasi pada **koordinat & waktu sama** | 11.071 baris berlebih |
| 3 | Beberapa **pengamatan sensor** pada lokasi sama | FIRMS: banyak overpass/piksel per hari |
| 4 | Beberapa **laporan** tentang lokasi sama | PetaBencana: 0 duplikasi |
| 5 | Beberapa record dari **satu kejadian** | BMKG: 701 → 598 (satu gempa, banyak titik) |

**Tidak satu pun dari kelima hal ini disebut "duplicate event".** Istilah yang benar
untuk #2 adalah *pengamatan berulang pada lokasi dan waktu yang sama*.

---

## 6. Dampak terhadap `count` dan MCDA

### 6.1 Apa yang menjadi `count`?

`count` = **jumlah baris** laporan per zona (bukan pengamatan unik, bukan kejadian unik).

| Ukuran | Nilai |
|---|---:|
| Fitur GeoJSON | 12.301 |
| Inside boundary | 12.281 |
| Setelah filter `count < 2` & tanpa BMKG/PB | **11.901** |
| `sum(zona.count)` pada payload | **11.904** |
| `metrics.total_damage` | **12.312** |

> Tiga angka berbeda karena **definisi berbeda**: baris mentah (`total_damage`), baris
> dalam zona yang lolos filter (`sum(count)`), dan baris yang diatribusikan.

### 6.2 Dampak duplikasi pada nilai pilar fisik

Karena `count` menghitung baris, satu lokasi FIRMS yang berulang 100 kali memberi
kontribusi pilar fisik **100× lebih besar** daripada satu pengamatan unik.

Simulasi Phase 2B (label **NON_PRODUCTION_ANALYSIS**) menunjukkan: mengganti `count`
dengan pengamatan unik menggeser rata-rata peringkat **101,5 posisi** dan
**top-10 overlap 0/10**.

**Simulasi tersebut tidak diulang di Phase 2D** karena snapshot berubah; angka Phase 2B
tetap menjadi rujukan indikatif, bukan hasil resmi.

### 6.3 Yang tidak diubah

| Item | Status |
|---|---|
| `count` produksi | **tidak diubah** |
| `priority_score` / `pct` / `label` | **tidak diubah** |
| `snapshot.pool_sha256` | **tidak diubah** |
| Bobot 1/3, threshold 0.65/0.40, normalisasi | **tidak diubah** |
| Deduplikasi produksi | **tidak dilakukan** |

---

## 7. Rekomendasi (belum diterapkan)

1. **Jangan** deduplikasi untuk produksi tanpa keputusan eksplisit; dampaknya besar.
2. Tampilkan `unique_observation_count` sebagai **metadata pendamping**, bukan pengganti.
3. Simpan `satellite`/`overpass_time` FIRMS agar duplikasi dapat dibuktikan, bukan diduga.
4. Perjelas di UI bahwa `count` adalah **baris**, dan satu lokasi dapat muncul berkali-kali.

---

## 8. Temuan belum terverifikasi

| Pertanyaan | Status |
|---|---|
| Apakah 11.071 baris berlebih adalah ingestion ganda | **TIDAK DAPAT DIVERIFIKASI** tanpa log |
| Definisi deduplikasi mana yang tepat untuk operasional | **BELUM DIPUTUSKAN** |
| Apakah deduplikasi memperbaiki akurasi prioritas | **TIDAK DAPAT DIBUKTIKAN** (tanpa ground truth) |
