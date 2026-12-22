# PHASE 2D — Two-Record Attribution Audit

Tanggal: 2026-12-16
Mode: read-only. Tidak ada kode yang diperbaiki.

---

## 1. Kedua record yang bermasalah

Snapshot: 12.301 fitur (`sdss_result.geojson`).

Perintah: `python scratch/p2d/tworec.py`.

| Field | Record #1 | Record #2 |
|---|---|---|
| `source_record_key` (sidecar formula) | `f5fd7cd45b639bd4…` | `c90662d35ac10d28…` |
| `source` | **`null`** | **`null`** |
| `scene_id` | `evt_7.0s_107.5e_20260803` | sama |
| `original_lon` / `original_lat` | `107.66465…` / `-7.24050…` | `107.69590…` / `-7.24050…` |
| `event_date` | **`null`** | **`null`** |
| `processed_at` | `2026-08-24T12:02:47.235828` | sama |
| `confidence` | 0.3774 | 0.3837 |
| `disaster_type` | **`null`** | **`null`** |
| `wilayah` | **`null`** | **`null`** |
| `ADM4_EN` | `Tarumajaya` | `Tarumajaya` |
| `ADM3_EN` | `Kertasari` | `Kertasari` |
| `ADM2_EN` | `Bandung` | `Bandung` |
| `ADM1_EN` | `Jawa Barat` | `Jawa Barat` |
| `ADM4_PCODE` | `ID3204050003` | `ID3204050003` |
| hit `within` | **1 (SINGLE)** | **1 (SINGLE)** |
| `matched_adm4_code` | `ID3204050003` | `ID3204050003` |

---

## 2. Temuan utama — klaim Phase 2C dikoreksi

Phase 2C menyimpulkan kedua record "dikeluarkan karena `wilayah == 'Tidak Diketahui'`".
**Itu tidak benar.**

Bukti:

| Uji | Hasil |
|---|---|
| `desa_col` yang dipilih produksi | **`ADM4_EN`** (kolom pertama yang `notna`), bukan `wilayah` |
| `ADM4_EN` kedua record | **terisi** (`Tarumajaya`) |
| Baris yang memerlukan fallback `wilayah` | 20 — **bukan** 2 |
| Baris menjadi `'Tidak Diketahui'` setelah fallback | **0** |
| `df_valid` | **12.301 baris** (tidak ada yang dibuang) |

Perintah pembuktian: `python scratch/p2d/aggregate.py` →

```
after sjoin: 12301
index_right notna: 12281
chosen desa_col: ADM4_EN
rows needing wilayah fallback: 20
df_valid rows: 12301
dropped rows: 0
```

---

## 3. Mengapa `wilayah` kosong tetapi `ADM4_EN` terisi

Kedua record berasal dari `scene_id` `evt_7.0s_107.5e_20260803` (pola ID kejadian hasil
proses segmentasi/pilot), **bukan** dari FIRMS/BMKG/PetaBencana:

- `source = null` → bukan salah satu sumber terdaftar.
- `event_date = null` → tidak ada tanggal kejadian.
- `disaster_type = null` → tidak ada jenis bencana.
- `wilayah = null` → tidak ada teks wilayah.
- Namun `ADM4_EN`/`ADM3_EN`/… **terisi**: record ini mendapat atribut administratif dari
  jalur lain (bukan `wilayah`).

**Asal atribut ADM pada record ini: TIDAK DAPAT DIVERIFIKASI** dari kode saat ini
(pipeline yang menulis `evt_*` tidak ditemukan dalam repo ini).

---

## 4. Apakah keduanya masuk agregasi?

**Ya.** Keduanya lolos karena `ADM4_EN` terisi. Namun zona `ID3204050003` hanya
memperoleh **2 titik**, keduanya tanpa source BMKG/PetaBencana → **zona tersebut
kemungkinan besar dibuang oleh filter `count < 2`**.

Perhitungan filter (snapshot ini):

| Item | Nilai |
|---|---:|
| Zona dengan `count < 2` dan tanpa BMKG/PB | banyak |
| Baris dibuang filter tersebut | **380** |
| `sum(count)` setelah filter | 11.901 |

> Kedua record tersebut berada di zona dengan `count = 2`, sehingga **lolos** ambang
> `count < 2` (2 tidak kurang dari 2). Mereka tetap masuk agregasi.

---

## 5. Jawaban atas pertanyaan §2

| Pertanyaan | Jawaban |
|---|---|
| Mengapa record tidak dapat diatribusikan? | **Premis salah** — keduanya **dapat** diatribusikan (`ADM4_EN` terisi) |
| Apakah masalahnya atribut nama wilayah kosong? | `wilayah` kosong, tetapi **bukan** kolom yang dipakai produksi |
| Kolom administratif tidak tersedia? | Tersedia (`ADM4_EN`…`ADM1_EN`) |
| Pemilihan fallback kolom salah? | Tidak — `ADM4_EN` dipilih lebih dulu dan sudah terisi |
| Crosswalk/hierarchy tidak lengkap? | Tidak — `ADM4_PCODE` ada di registry boundary |
| Alasan lain? | Record berasal dari sumber tak terdaftar (`source=null`) dengan metadata kejadian tidak lengkap |

---

## 6. Rekomendasi (belum diterapkan)

1. **Dokumentasikan asal record `evt_*`.** Record dengan `source=null` dan `event_date=null`
   tidak dapat ditelusuri ke sumber mana pun.
2. **Pertimbangkan filter sumber tak terdaftar.** Saat ini record `source=null` ikut
   diagregasi. Bila diinginkan, tambahkan validasi eksplisit — **butuh persetujuan**.
3. **Perjelas perbedaan `metrics.total_damage` vs `sum(count)`.** Keduanya berbeda
   (12.312 vs 11.904) karena definisi berbeda; UI sebaiknya menjelaskan ini.
4. **Perbaiki laporan Phase 2C** agar tidak menyatakan 2 record dibuang — sudah dikoreksi
   di dokumen ini.

---

## 7. Temuan belum terverifikasi

| Pertanyaan | Status |
|---|---|
| Pipeline yang menulis `scene_id` `evt_*` | **TIDAK DITEMUKAN** di repo |
| Apakah `ADM4_EN` pada record itu hasil join atau input manual | **TIDAK DAPAT DIVERIFIKASI** |
| Apakah record tersebut layak masuk dashboard | **Belum diputuskan** |
