# PHASE 2B — MCDA Duplication Impact Analysis

Tanggal: 2026-12-15
Mode: **read-only simulation**. Produksi `count`, skor, bobot, threshold, dan snapshot
**tidak diubah**.

---

## 1. Tujuan

Mengukur seberapa besar duplikasi koordinat memengaruhi:
- jumlah laporan per ADM4,
- nilai pilar fisik MCDA,
- peringkat relatif zona.

Simulasi **bukan** hasil MCDA resmi.

---

## 2. Tiga jenis jumlah

| # | Nama | Definisi | Nilai pada dataset ini |
|---|---|---|---:|
| 1 | `source_record_count` | jumlah baris sumber | **12.273** |
| 2 | `unique_observation_count` | distinct `(source, lon, lat, event_date)` | **1.693** |
| 3 | `verified_damage_count` | bangunan rusak terverifikasi | **0 (tidak tersedia)** |

Reduksi:

| Ukuran | Nilai | Reduksi vs #1 |
|---|---:|---:|
| `unique_observation_count` | 1.693 | **−86,2%** |
| `candidate_event_group_count` (distinct `(source, scene_id, event_date)`) | 1.858 | −84,9% |

**Konsekuensi:** `count` yang dipakai MCDA hari ini adalah **#1**, bukan #2. Untuk 12.273
baris, pilar fisik menghitung **7,25× lebih banyak** baris daripada pengamatan unik.

---

## 3. Distribusi `count` per ADM4

| Metrik | Nilai |
|---|---:|
| ADM4 dengan ≥1 titik | **1.206** |
| Total `source_record_count` | 12.273 |
| Total `unique_observation_count` | 1.693 |
| Median selisih per ADM4 (`source − unique`) | **0** |
| Selisih maksimum per ADM4 | **709** |
| ADM4 dengan selisih 0 (tidak terpengaruh) | **949** dari 1.206 (78,7%) |
| ADM4 terpengaruh duplikasi | **257** (21,3%) |

Artinya: duplikasi **terkonsentrasi**. Mayoritas desa tidak terpengaruh, tetapi sebagian
desa memiliki ratusan baris pada koordinat yang sama — justru desa-desa itu yang
peringkatnya paling terdistorsi.

---

## 4. Dampak pada peringkat relatif

Simulasi: dua pool dibentuk dari `source_record_count` dan `unique_observation_count`,
dengan populasi WorldPop dan `elapsed_hours` **konstan** (10 jam) agar yang dibandingkan
hanya efek pilar fisik.

| Metrik | Hasil |
|---|---|
| Zona diskor (kedua pool) | 1.206 |
| Rata-rata pergeseran peringkat absolut | **101,5 posisi** |
| Pergeseran maksimum | **1.096 posisi** |
| Overlap top-10 | **0 / 10** |

**Kesimpulan:** bila `count` diganti dengan pengamatan unik, **tidak ada satu pun** zona
dari top-10 lama yang bertahan di top-10 baru. Peringkat saat ini sangat ditentukan oleh
berapa kali sebuah piksel diulang, bukan oleh berapa banyak pengamatan berbeda.

> Ini **bukan** klaim bahwa deduplikasi lebih benar. Ini hanya bukti kuantitatif bahwa
> keputusan deduplikasi akan sangat mengubah prioritas — karena itu harus diputuskan
> secara eksplisit, bukan diterapkan diam-diam.

---

## 5. Batasan simulasi

1. `elapsed_hours` dan populasi dibuat **konstan** agar efek terisolasi; hasil tidak
   mewakili skor produksi sebenarnya.
2. `unique_observation_count` memakai 5 desimal koordinat; dua piksel berbeda < 1 m
   dianggap sama.
3. Simulasi **tidak** memakai ambang kategori atau snapshot aktif.
4. Hasil **tidak boleh** dikutip sebagai MCDA resmi.

---

## 6. Dampak pada MCDA produksi

| Aspek | Status |
|---|---|
| Produksi `count` | **tidak diubah** |
| Skor | **tidak diubah** |
| Threshold 0.65/0.40 | **tidak diubah** |
| Bobot 1/3 | **tidak diubah** |
| Normalisasi min-max | **tidak diubah** |
| Snapshot aktif (`1h.1`) | **tidak diubah** |

Tidak ada klaim hasil alternatif sebagai hasil MCDA resmi.

---

## 7. Label UI yang perlu diperiksa

Pilar kerusakan sudah berlabel "titik laporan" dan "bukan bangunan rusak terverifikasi"
(Phase 1D–1E). Yang **belum** dinyatakan eksplisit kepada pengguna adalah bahwa angka itu
menghitung **baris**, bukan pengamatan unik.

**Usulan koreksi minimal (belum diterapkan):**

> Tambahkan pada keterangan pilar kerusakan: "jumlah baris laporan; satu lokasi dapat
> muncul beberapa kali."

Perubahan ini hanya teks pada satu tooltip dan tidak menyentuh angka.

---

## 8. Rekomendasi

1. **Jangan** deduplikasi untuk produksi sebelum ada keputusan eksplisit — dampaknya
   terbukti menggeser seluruh top-10.
2. Bila deduplikasi diinginkan, jadikan **tahap terpisah** dengan aturan terdokumentasi,
   dapat diuji, dan **tidak** mengubah `count` MCDA sampai disetujui.
3. Simpan `source_record_id`, `satellite`, dan `overpass_time` agar aturan deduplikasi
   dapat dibuktikan, bukan diasumsikan.
4. Pertimbangkan memakai `unique_observation_count` sebagai **metadata turunan** yang
   ditampilkan berdampingan dengan `count` sumber, tanpa menggantikan nilai produksi.

---

## 9. Temuan yang belum terverifikasi

| Pertanyaan | Status |
|---|---|
| Apakah 10.478 baris FIRMS benar-benar ingestion ganda? | **TIDAK DAPAT DIVERIFIKASI** |
| Apakah deduplikasi meningkatkan akurasi prioritas? | **TIDAK DAPAT DIVERIFIKASI** (tidak ada ground truth) |
| Apakah `unique_observation_count` adalah unit yang tepat? | **Belum terbukti** — hanya salah satu kandidat aturan |
