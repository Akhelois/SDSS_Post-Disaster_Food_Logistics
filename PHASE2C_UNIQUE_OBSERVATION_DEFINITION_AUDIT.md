# PHASE 2C — Unique Observation Definition Audit

Tanggal: 2026-12-15
Mode: read-only, offline computation.

---

## 1. Definisi Phase 2B yang harus diverifikasi

Phase 2B memakai:

```
distinct (source, round(lon,5), round(lat,5), event_date)
```

dengan total **1.693**.

---

## 2. Reproduksi angka 1.693

Perintah: `python scratch/p2b/uniq2.py`.

| Basis | Unique | Catatan |
|---|---:|---|
| Seluruh 12.293 fitur | **1.713** | semua baris |
| Hanya 12.273 baris yang match ADM4 | **1.693** | **angka Phase 2B tereproduksi persis** |
| 12.273, koordinat+tanggal tanpa `source` | **1.693** | source tidak menambah pemisahan pada subset ini |

**Kesimpulan: 1.693 dapat direproduksi**, dengan syarat jelas bahwa basisnya adalah
**subset 12.273 baris yang berhasil di-join ke ADM4**, bukan seluruh GeoJSON.
Angka untuk seluruh GeoJSON adalah **1.713**.

---

## 3. Tiga alternatif definisi

Perintah: `python scratch/p2b/uniq.py` (seluruh 12.293 baris).

| # | Definisi | Unique | Reduksi | Baris tergabung |
|---|---|---:|---:|---:|
| A | Koordinat **persis** + `event_date` persis | **1.713** | 86,1% | 10.580 |
| B | Koordinat **dibulatkan 5 desimal** + `event_date` persis | **1.713** | 86,1% | 10.580 |
| C | Koordinat dibulatkan 5 desimal + **tanggal saja** (10 karakter) | **1.566** | 87,3% | 10.727 |

### 3.1 Detail teknis

| Aspek | Perilaku |
|---|---|
| Presisi koordinat | A memakai nilai asli (float penuh); B/C membulatkan ke 5 desimal (~1,1 m di ekuator) |
| Pembandingan tanggal | A/B memakai **string** `event_date` apa adanya; C memotong 10 karakter pertama (`YYYY-MM-DD`) |
| Nilai kosong | 22 baris tanpa `event_date` → string `''`/`None`; tidak digabung dengan baris bertanggal |
| Timezone | A/B: string berbeda (`+00:00` vs `+07:00`) dianggap **berbeda** walaupun instan sama; C: potongan tanggal **tidak** dikonversi timezone |
| Timestamp berbeda pada hari yang sama | A/B menghitung **berbeda**; C menggabungkan |
| FIRMS | hanya punya **tanggal akuisisi harian** — tidak ada timestamp overpass |

### 3.2 Mengapa A dan B identik (1.713)

Koordinat pada GeoJSON sudah tersimpan dengan presisi yang sama di bawah 5 desimal,
sehingga pembulatan tidak menyatukan pasangan tambahan. Perbedaan A/B baru akan muncul
pada koordinat dengan >5 desimal signifikan.

### 3.3 Mengapa C berbeda (1.566)

C menggabungkan baris yang sama koordinatnya tetapi berbeda **jam** dalam hari yang sama.
Selisih 147 pengamatan (1.713 → 1.566) menunjukkan bahwa sebagian data membawa
timestamp intra-hari (BMKG dan PetaBencana), sementara FIRMS hanya tanggal.

---

## 4. Keterbatasan setiap definisi

| Definisi | Keterbatasan |
|---|---|
| A | Timezone tidak dinormalisasi → dua representasi instan yang sama dianggap berbeda |
| B | Membulatkan 5 desimal dapat menyatukan dua piksel berbeda ~1 m; tidak material untuk dataset ini |
| C | Membuang jam → tidak dapat membedakan dua laporan berbeda di hari yang sama; **tidak** menormalkan timezone (UTC vs WIB dapat bergeser hari) |

**Tidak ada alternatif yang dipilih sebagai standar produksi.** Sesuai instruksi,
pemilihan memerlukan persetujuan eksplisit.

---

## 5. Perhitungan yang dapat direproduksi

```python
def key_A(r): return (r['source'], r['lon'], r['lat'], str(r['event_date']))
def key_B(r): return (r['source'], round(r['lon'],5), round(r['lat'],5), str(r['event_date']))
def key_C(r): return (r['source'], round(r['lon'],5), round(r['lat'],5),
                      (str(r['event_date'])[:10] or None))
len({key_B(r) for r in inside_boundary_rows}) == 1693   # Phase 2B
len({key_B(r) for r in all_rows}) == 1713
len({key_C(r) for r in all_rows}) == 1566
```

---

## 6. Temuan yang belum terverifikasi

| Pertanyaan | Status |
|---|---|
| Apakah dua baris dengan `event_date` berbeda offset timezone adalah instan yang sama? | **TIDAK DAPAT DIVERIFIKASI** tanpa normalisasi eksplisit |
| Apakah FIRMS dapat menyediakan timestamp overpass? | **TIDAK TERSEDIA** pada payload saat ini |
| Mana definisi yang "benar" untuk operasional? | **BELUM DIPUTUSKAN** — memerlukan persetujuan |
