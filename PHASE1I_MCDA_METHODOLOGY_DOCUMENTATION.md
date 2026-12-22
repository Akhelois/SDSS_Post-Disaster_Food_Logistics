# Metodologi Skor Prioritas MCDA SDSS

**Sistem:** SDSS Post-Disaster Food Logistics (Spatial Decision Support System)
**Versi metodologi yang didokumentasikan:** snapshot `1h.1`
**Tanggal penyusunan:** 2026-12-15
**Sumber kebenaran:** kode aktif `backend/services/logistics.py`, `backend/main.py`,
`frontend/src/App.jsx` — bukan dokumentasi lama.

---

## 1. Ringkasan

Skor prioritas MCDA adalah **indeks ordinal relatif** yang dihitung dari tiga pilar
proxy untuk setiap desa (zona) yang datanya lengkap. Skor ini memeringkat zona di dalam
**satu snapshot** berdasarkan:

1. jumlah titik laporan kejadian tergeoreferensi,
2. estimasi populasi wilayah (WorldPop 100 m),
3. waktu yang telah berlalu sejak kejadian.

Skor **bukan** probabilitas, **bukan** persentase kerusakan, **bukan** jumlah jiwa atau
KK terdampak, dan **bukan** estimasi kebutuhan pangan.

---

## 2. Tiga pilar

### 2.1 Pilar kerusakan fisik

| Aspek | Keterangan |
|---|---|
| Variabel | `count` — jumlah **titik laporan kejadian tergeoreferensi** yang jatuh di dalam poligon desa |
| Sumber | Laporan BMKG, PetaBencana, atau hasil join spasial titik ke batas desa |
| Status | `observed` bila `count` berupa angka ≥ 0; `unavailable` bila `None`, NaN, atau negatif |
| Bukan | Bukan jumlah bangunan rusak, bukan inventaris kerusakan, bukan keluaran CNN |

**Penting:** `count` adalah bukti **adanya laporan** pada suatu lokasi, bukan bukti
kerusakan fisik. Dua titik laporan tidak berarti dua bangunan rusak. Nilai `0` yang
terukur dipertahankan sebagai `0` (bukan dianggap tidak tersedia), sedangkan `None`
berarti tidak ada data.

Kontribusi `count × 4` dan `count × 4,5` **tidak** dipakai pilar ini. Keduanya hanya
menentukan `itemized_population`, yaitu masukan model logistik 17 keluaran yang terpisah.

### 2.2 Pilar demografi terdampak

| Aspek | Keterangan |
|---|---|
| Variabel | `population` — populasi wilayah desa |
| Sumber | **WorldPop 100 m** (zonal statistics raster), dibaca dari `fact_population` atau cache WorldPop |
| Status | `estimated` bila bernilai > 0; `unavailable` bila tidak ada |
| Bukan | Bukan KK, bukan KK terdampak, bukan jumlah penduduk terdampak terverifikasi |

**Penting:** WorldPop adalah **estimasi populasi wilayah**, bukan jumlah penduduk yang
terdampak bencana. Pilar ini mengukur *besaran populasi yang terpapar di wilayah*, bukan
jumlah korban atau penerima bantuan.

Dua kuantitas lain sengaja tidak dipakai pilar ini:

| Data | Peran sebenarnya |
|---|---|
| Total KK Dukcapil (`fact_households`) | Universe administratif; **bukan** KK terdampak, **bukan** masukan model |
| `count × 4` (estimasi dari titik laporan) | Hanya `itemized_population` untuk model logistik; berlabel `estimated_from_report_points` |

Jika WorldPop tidak tersedia, pilar ini `unavailable` — tidak ada nilai pengganti yang
dikarang.

### 2.3 Pilar waktu kritis

| Aspek | Keterangan |
|---|---|
| Variabel | `elapsed_hours` — jam sejak `event_date` |
| Sumber | Timestamp **kejadian/observasi** dari sumber (BMKG `scene_id`, PetaBencana `created_at`, NASA FIRMS tanggal akuisisi) |
| Status | `observed` bila `elapsed_hours` angka ≥ 0 dari tanggal yang dapat dibandingkan; `unavailable` bila tanggal kosong, tidak dapat diparse, atau di masa depan |
| Bukan | Bukan waktu *ingestion*, bukan `processed_at`, bukan `datetime.now()` saat tanggal tidak diketahui |

`elapsed_hours` dihitung sebagai:

```
elapsed_hours = (sekarang − event_date) dalam jam
```

dengan normalisasi zona waktu: timestamp timezone-aware dikonversi ke `Asia/Jakarta`
lalu dijadikan naive sebelum pengurangan. Nilai negatif (tanggal masa depan) → `None`.

**Fungsi urgensi** (kurva peluruhan, Sphere 2018 Golden Time 72 jam):

| Rentang `elapsed_hours` | `urgency` |
|---|---|
| `≤ 6` | `1.0000` |
| `6 < e ≤ 24` | `0.95 − ((e − 6)/18) × 0.15` |
| `24 < e ≤ 72` | `0.80 − ((e − 24)/48) × 0.25` |
| `72 < e ≤ 168` | `0.55 − ((e − 72)/96) × 0.20` |
| `> 168` | `max(0.20, 0.35 − ((e − 168)/720) × 0.15)` |

Nilai urgensi turun terus seiring waktu. Pada `e = 30` jam, setiap tambahan 1 jam
menurunkan `urgency` sebesar **0.00521**.

---

## 3. Formula dan bobot

### 3.1 Gerbang kelengkapan 3/3

Skor hanya dihitung bila **ketiga** pilar berstatus `observed` atau `estimated` dengan
nilai bukan `None`. Jika satu pilar saja `unavailable`:

- `priority_score = null`
- `priority_pct = null`
- `priority_label = "Tidak tersedia"`
- `priority_rank = null`
- `priority_pillars = null`

Setiap zona tetap melaporkan `available_pillars`, `required_pillars`, dan
`completeness_ratio`.

### 3.2 Bobot pilar

Equal weighting (Dawes, 1979):

```
W_DENSITY    = 1/3
W_POPULATION = 1/3
W_URGENCY    = 1/3
```

### 3.3 Transformasi logaritmik

Dua pilar dinormalkan setelah transformasi `log1p`:

```
log_d = ln(1 + count)
log_p = ln(1 + population)
```

Logaritma meredam pengaruh nilai ekstrem (satu desa dengan populasi sangat besar tidak
mendominasi seluruh skala).

### 3.4 Normalisasi per pilar — min-max **relatif terhadap pool**

Pool = himpunan zona yang lolos gerbang 3/3 **pada snapshot itu**.

```
d_norm[i] = (log_d[i] − min(log_d)) / (max(log_d) − min(log_d))
p_norm[i] = (log_p[i] − min(log_p)) / (max(log_p) − min(log_p))
```

Jika rentang nol (`max == min`), nilai 0.5 dipakai sebagai titik netral.

`urgency` **tidak** dinormalkan (sudah berskala tetap 0–1 dari kurva).

### 3.5 Skor gabungan mentah

```
raw[i] = (1/3)·d_norm[i] + (1/3)·p_norm[i] + (1/3)·urgency[i]
```

### 3.6 Normalisasi akhir — min-max **relatif terhadap pool** (lapis kedua)

```
priority_score[i] = 0.15 + ((raw[i] − min(raw)) / (max(raw) − min(raw))) × 0.83
```

Bila `max(raw) == min(raw)` (mis. satu zona saja), skor = `raw[i]` apa adanya.

Konsekuensi: nilai minimum pool selalu **0.15** dan maksimum selalu **0.98**.

### 3.7 Ambang kategori

```
priority_score ≥ 0.65          → "Kritis"
0.40 ≤ priority_score < 0.65   → "Siaga"
priority_score < 0.40          → "Waspada"
```

Ambang ini adalah **nilai tetap** yang diterapkan pada skor relatif. Kode lama menyebut
"tercile" pada docstring, tetapi implementasi aktif memakai ambang absolut tersebut —
dokumen ini mengikuti implementasi.

### 3.8 Peringkat

Zona lengkap diurutkan menurun berdasarkan skor dan diberi `priority_rank` 1..n. Zona
tidak lengkap diletakkan di belakang tanpa peringkat.

---

## 4. Interpretasi skor

### 4.1 Apa yang **dapat** dikatakan

- "Zona ini berada pada urutan prioritas tertinggi **di antara N zona lengkap** pada
  snapshot ini."
- "Zona ini memiliki skor lebih tinggi daripada zona lain dalam snapshot yang sama."

### 4.2 Apa yang **tidak dapat** dikatakan

| Klaim keliru | Alasan |
|---|---|
| "Skor 0.98 berarti 98% kerusakan" | Skor adalah posisi relatif, bukan persentase |
| "Skor 0.90 berarti peluang bencana 90%" | Bukan probabilitas |
| "Skor 0.8 = 800 jiwa terdampak" | Populasi pilar adalah estimasi wilayah |
| "Skor tinggi = kebutuhan beras tinggi" | Kebutuhan berasal dari katalog SADD, bukan skor |
| "Skor 0.7 tahun ini setara 0.7 tahun lalu" | Tidak sebanding antarperiode |

### 4.3 Contoh perubahan skor tanpa perubahan kondisi fisik

Zona dengan `count=80`, `elapsed=2.5` jam (identik secara fisik) diukur dalam pool berbeda:

| Kondisi pool | Skor |
|---|---:|
| Zona dihitung sendirian | **0.6667** |
| Bersama zona yang lebih rendah | **0.9800** |
| Bersama zona yang lebih tinggi | **0.1500** |

Penyebabnya: `(x − min)/(max − min)` menormalkan terhadap **pool**, bukan skala tetap.
Zona yang sama menjadi maksimum atau minimum relatif hanya karena keanggotaan pool
berubah. Kondisi fisik zona tidak berubah sedikit pun.

### 4.4 Pengaruh waktu

`elapsed_hours` bertambah setiap saat. Karena `urgency` menurun kontinu:

- skor dan kategori dapat berubah **tanpa perubahan data kejadian**;
- pada audit Phase 1G, pergeseran ±1 jam mengubah Kritis 205→209 dan Waspada 91→89.

### 4.5 Rentang nilai yang mungkin

Skor selalu berada pada `[0.15, 0.98]` untuk pool berisi > 1 zona. Nilai `0` atau `1`
tidak akan muncul kecuali melalui cabang degenerate.

---

## 5. Snapshot provenance

Setiap payload dashboard membawa blok `snapshot`:

| Field | Makna |
|---|---|
| `generated_at` | Waktu UTC pembentukan snapshot, ISO 8601 dengan offset `+00:00` |
| `snapshot_version` | Versi skema snapshot (`1h.1`) |
| `normalization_method` | `minmax_relative_pool_per_pillar_and_final` |
| `pool_count` | Jumlah zona yang masuk pool skor |
| `excluded_count` | Jumlah zona pada payload yang tidak masuk pool |
| `pool_sha256` | Hash SHA-256 atas isi pool |
| `pool_serialization` | Deskripsi skema serialisasi yang dapat direproduksi |

### 5.1 Empat jenis identitas yang berbeda

| Jenis | Isi | Dapat berubah karena |
|---|---|---|
| Identitas snapshot | `generated_at` + `snapshot_version` | pembentukan payload baru |
| Identitas anggota pool | daftar `adm4` pada `pool_sha256` | zona masuk/keluar pool |
| Identitas input scoring | nilai tiga pilar per zona | data sumber berubah |
| Hash input scoring | `pool_sha256` | anggota, nilai pilar, **atau** `elapsed_hours` |

### 5.2 Skema `pool_sha256`

```
pool = [{adm4, kerusakan_fisik, demografi_terdampak, waktu_kritis}, ...]
  • hanya zona 3/3 dengan priority_score bukan null
  • nilai = repr(round(float(v), 6)); None/NaN/±inf → null
  • urut berdasarkan (adm4, f1, f2, f3)
canonical   = json.dumps(pool, sort_keys=True, separators=(',',':'), ensure_ascii=True)
pool_sha256 = sha256(canonical.encode('utf-8')).hexdigest()
```

Karena `waktu_kritis` (yaitu `elapsed_hours`) termasuk input, **hash berubah ketika
waktu bergeser**, meskipun anggota pool dan data kejadian tidak berubah. Ini disengaja:
hash menandai isi input scoring, bukan hanya daftar peserta.

### 5.3 Yang **tidak** tersedia

Sistem **tidak menyimpan riwayat snapshot historis**. Hanya snapshot terakhir
(cache/proses) yang dapat diidentifikasi. `pool_sha256` tidak dapat dipakai untuk
mengambil kembali snapshot lama.

---

## 6. Batas penggunaan operasional

### 6.1 Yang dapat didukung sistem

- Peringkat prioritas zona **dalam satu snapshot**.
- Identifikasi zona yang layak diperiksa lebih lanjut.
- Distribusi spasial beban laporan.
- Katalog kebutuhan SADD yang benar-benar tersedia (jalur terpisah).

### 6.2 Yang **tidak** dapat didukung sistem

- Klaim jumlah bangunan rusak terverifikasi.
- Klaim jumlah penduduk atau KK terdampak.
- Konversi langsung skor menjadi ton beras, liter air, atau jumlah paket.
- Perbandingan peringkat antarperiode tanpa mekanisme normalisasi absolut.
- Klaim efektivitas distribusi pangan.

---

## 7. Keterbatasan ilmiah

1. **Belum ada ground truth kerusakan bangunan** yang cukup untuk validasi.
2. **Titik laporan bukan inventaris kerusakan.** `count` hanya menandai keberadaan laporan.
3. **Populasi pilar adalah estimasi wilayah**, bukan jumlah terdampak terverifikasi.
4. **Data Dukcapil bersifat administratif** dan tidak dipakai pilar maupun model.
5. **Data SADD level induk** (kecamatan/kabupaten/provinsi) bukan kebutuhan aktual desa;
   fallback ditampilkan berlabel tingkatnya.
6. **Normalisasi relatif** membatasi perbandingan antarperiode dan antarsnapshot.
7. **Snapshot historis tidak disimpan**, sehingga audit ulang tidak mungkin.
8. **Belum ada bukti** bahwa skor meningkatkan efektivitas distribusi pangan.

### 7.1 Klaim yang tidak boleh dibuat

- Akurasi prediksi kerusakan.
- Validitas operasional skor.
- Efektivitas distribusi yang disebabkan skor.
- Kesetaraan skor lintas tahun.
- Bahwa kategori "Kritis" setara status darurat resmi BNPB.

---

## 8. Ringkasan simbol

| Simbol | Arti |
|---|---|
| `count` | jumlah titik laporan kejadian tergeoreferensi |
| `population` | estimasi populasi wilayah WorldPop 100 m |
| `elapsed_hours` | jam sejak `event_date` |
| `d_norm`, `p_norm` | normalisasi min-max relatif pool dari `log1p(count)`, `log1p(population)` |
| `urgency` | nilai kurva Sphere 2018 dari `elapsed_hours` |
| `raw` | rata-rata berbobot ketiga pilar sebelum rescale |
| `priority_score` | `0.15 + normalized(raw) × 0.83` |
| `pool` | zona 3/3 pada snapshot yang sama |
| `pool_sha256` | hash isi pool dan nilai input scoring |

---

## 9. Rujukan internal

| Dokumen | Isi |
|---|---|
| `PHASE1_MCDA_SEMANTIC_CORRECTION_REPORT.md` | pemisahan semantik pilar |
| `PHASE1B_MCDA_SCORE_COMPLETENESS_AUDIT.md` | audit gerbang kelengkapan |
| `PHASE1C_MCDA_COMPLETENESS_CORRECTION_REPORT.md` | implementasi gerbang 3/3 |
| `PHASE1D_POPULATION_PROVENANCE_BENCHMARK_REPORT.md` | provenance populasi |
| `PHASE1E_TIMESTAMP_NORMALIZATION_DRILLDOWN_REPORT.md` | provenance timestamp |
| `PHASE1G_MCDA_COMPARABILITY_SNAPSHOT_AUDIT.md` | sensitivitas & rekonsiliasi snapshot |
| `PHASE1H_MCDA_SNAPSHOT_PROVENANCE_REPORT.md` | metadata snapshot & hash |
