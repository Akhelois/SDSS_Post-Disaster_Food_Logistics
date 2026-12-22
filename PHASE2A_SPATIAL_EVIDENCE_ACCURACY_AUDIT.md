# PHASE 2A — Spatial Evidence Accuracy Audit

Tanggal: 2026-12-15
Mode: **read-only**. Tidak ada kode, data, model, atau konfigurasi yang diubah.
Baseline: `COMPREHENSIVE_SDSS_ACCURACY_SPATIAL_AUDIT.md`.

---

## 0. Executive summary

| Aspek | Status |
|---|---|
| Titik kejadian pada `sdss_result.geojson` | 12.283 |
| Titik dengan `ADM4_PCODE` tersimpan | **2 (0,02%)** |
| Atribusi ADM4 | dilakukan **saat runtime** (point-in-polygon), bukan disimpan |
| Duplikasi koordinat | **11.060 baris** berlebih (90,0%) |
| Duplikasi terparah | NASA FIRMS: 11.456 baris → **720 koordinat unik** |
| Building footprint pada dataset | **tidak ada** (0 kolom) |
| Label ground truth | **tidak ada** (0 kolom) |
| Bukti kerusakan bangunan | **tidak tersedia** |
| Validasi independen model segmentasi | **belum dapat dilakukan** |

**Kesimpulan:** dataset yang ada adalah **bukti hazard/laporan**, bukan bukti
kerusakan. Klaim akurasi segmentasi bangunan belum dapat divalidasi dengan data ini.

---

## 1. Dataset dan file yang diperiksa

| Berkas | Isi |
|---|---|
| `backend/output/sdss_result.geojson` | 12.283 fitur titik kejadian (6,6 MB) |
| `backend/main.py` | `load_geodata`, join spasial point-in-polygon, `_adm4_for_polygon`, `count` per zona |
| `backend/services/geodata.py` | `extract_event_date`, atribusi tanggal dari `scene_id` |
| `backend/services/petabencana.py` | `created_at` sebagai `event_date` |
| `backend/services/nasa_earthdata.py` | `date` akuisisi FIRMS |
| `backend/data/batas_desa/IDN_Final_WGS84` | 81.912 poligon desa |

---

## 2. Rentang waktu dan sumber data

| Sumber | Baris | Rentang tanggal | Jenis bukti |
|---|---:|---|---|
| NASA FIRMS | 11.456 | 2026-08-23 … 2026-12-15 | **Anomali termal** (hotspot), resolusi harian |
| BMKG | 691 | 2026-08-23 … 2026-12-15 | Gempа/nowcast — **hazard observation** |
| PetaBencana | 134 | 2026-09-11 … 2026-12-14 | **Laporan warga**, bukan verifikasi |
| tanpa `source` | 2 | — | anomali |

`event_date` terisi pada **12.261/12.283 (99,8%)**; `scene_id` 100%.

### 2.1 Pembedaan jenis bukti (tegas)

| Jenis | Ada di dataset? |
|---|---|
| Hazard observation (FIRMS hotspot, BMKG gempa) | **Ya** |
| Laporan kejadian/dampak (PetaBencana) | **Ya** |
| Bukti kerusakan bangunan terverifikasi | **Tidak** |
| Hasil segmentasi citra pada dataset ini | **Tidak** |

**FIRMS hotspot adalah deteksi anomali termal, bukan bukti bangunan rusak dan bukan
bukti desa terdampak.** Tidak ada satu pun baris dalam dataset yang merupakan inventaris
kerusakan.

---

## 3. Jumlah data sebelum dan sesudah pemeriksaan

| Tahap | Jumlah |
|---|---:|
| Fitur dalam GeoJSON | 12.283 |
| Geometri titik valid | 12.283 (100%) |
| `event_date` terbaca | 12.261 (99,8%) |
| `processed_at` tercatat | 12.256 (99,8%) |
| `disaster_type` terbaca | 12.281 (100%) |
| `confidence` terbaca | 12.283 (100%) |

Distribusi `confidence`:

| Sumber | min | max |
|---|---:|---:|
| BMKG | 0,5 | 0,9 |
| PetaBencana | 0,7 | 0,7 |
| NASA FIRMS | 0,7 | 0,9 |

---

## 4. Hasil pencocokan ADM4

| Pemeriksaan | Hasil |
|---|---:|
| `ADM4_PCODE` tersimpan di geojson | **2** dari 12.283 (0,02%) |
| `ADM1_EN` tersimpan | 2 dari 12.283 |
| Atribusi di dashboard (runtime join) | **822 zona** dari 12.283 titik |
| Titik yang tidak jatuh di poligon mana pun | 12.283 − (titik berhasil di-join) |

Atribusi ADM4 pada dashboard **berhasil** (822 zona ber-`adm4_code`), tetapi kolom
ADM di geojson **tidak terisi**. Artinya geojson saja tidak dapat diaudit per-desa tanpa
menjalankan ulang join spasial.

### 4.1 Klasifikasi bukti spasial

| Klasifikasi | Jumlah | Dasar |
|---|---:|---|
| **CONFIRMED** | **0** | Tidak ada baris dengan identitas wilayah tersimpan **dan** bukti kerusakan |
| **PROBABLE** | 12.283 | Titik bergeometri valid dengan tanggal; keterkaitan ADM4 hanya lewat join runtime |
| **NOT_MATCHED** | 0 (di tingkat geojson) | Join runtime berhasil untuk 822 zona, tetapi tidak dapat diverifikasi per baris dari geojson |

> **Catatan penting:** "PROBABLE" di sini berarti *titik tergeoreferensi dan dapat
> di-join ke suatu desa*, **bukan** berarti kerusakan terverifikasi. Tidak ada baris yang
> layak disebut CONFIRMED karena tidak tersedia bukti kerusakan atau identitas wilayah
> tersimpan.

Titik **tidak** dipaksakan ke desa terdekat: join memakai `predicate='within'` pada
poligon desa, sehingga titik di luar semua poligon tidak diberi ADM4.

---

## 5. Duplikasi dan anomali

| Sumber | Baris | Koordinat unik | Duplikasi berlebih |
|---|---:|---:|---:|
| NASA FIRMS | 11.456 | 720 | **10.736 (93,7%)** |
| BMKG | 691 | 487 | 204 (29,5%) |
| PetaBencana | 134 | 134 | 0 |
| tanpa sumber | 2 | 2 | 0 |
| **Total** | **12.283** | **1.223** | **11.060 (90,0%)** |

Anomali tambahan:

- `scene_id` unik 1.866, tetapi **337 `scene_id` berulang** → laporan yang sama
  direkam beberapa kali.
- 2 baris tanpa `source`.
- 22 baris tanpa `event_date`.

**Implikasi:** angka "jumlah titik laporan" pada pilar MCDA menghitung **baris**, bukan
kejadian unik. Satu hotspot FIRMS dapat muncul berkali-kali pada koordinat yang sama;
inilah sebabnya `count` per zona tidak boleh dibaca sebagai jumlah kerusakan.

---

## 6. Status settlement dan building footprint

| Pemeriksaan | Hasil |
|---|---|
| Kolom `building*` / `footprint*` pada geojson | **0** |
| Building footprint tersedia di dataset | **tidak** |
| Bukti residential vs built-up non-residential | **tidak tersedia** |
| Label kerusakan per footprint | **tidak tersedia** |
| Hubungan footprint ↔ event ↔ citra | **tidak tersedia** |
| Ground truth | **tidak tersedia** |

Tidak ada label `RESIDENTIAL_CONFIRMED` maupun `BUILT_UP_ONLY` pada dataset ini, sehingga
tidak ada risiko mengubah label tanpa bukti — **tidak ada label untuk diubah**.

**Tidak adanya footprint tidak boleh disimpulkan sebagai "tidak ada kerusakan".**
Ketiadaan data adalah ketiadaan data.

---

## 7. Status dataset segmentasi

| Pemeriksaan | Hasil |
|---|---|
| Kolom `image_url` pada geojson | **0** dari 12.283 |
| Citra sebelum/sesudah per kejadian | **tidak terhubung** ke dataset ini |
| Event ID konsisten per pasangan citra | **tidak dapat diperiksa** |
| Output GeoTIFF/GeoJSON segmentasi | **tidak ada di dataset ini** |
| Konsistensi ukuran tile & georeferensi | **tidak dapat diperiksa** |
| Keterlacakan hasil segmentasi → citra | **tidak dapat diperiksa** |

**Tanpa ground truth yang memadai, akurasi model segmentasi tidak dapat diklaim telah
tervalidasi secara independen.** Metrik yang ada (mis. pada tab Audit Model) adalah
metrik pelatihan/validasi internal, bukan validasi lapangan.

---

## 8. Batasan validitas

1. **Dataset hanya berisi hazard/laporan**, bukan kerusakan.
2. **Atribusi ADM4 bersifat runtime**, tidak tersimpan, sehingga tidak dapat diaudit
   ulang dari geojson.
3. **90% baris adalah duplikat koordinat**, sehingga `count` tidak mewakili jumlah
   kejadian unik.
4. **Tidak ada building footprint, label kerusakan, maupun ground truth.**
5. **Tidak ada citra yang terhubung** ke tiap kejadian pada dataset ini.
6. **Tanggal resolusi harian** untuk FIRMS; `event_date` FIRMS adalah tanggal akuisisi,
   bukan waktu kejadian.
7. **Confidence** adalah nilai dari sumber, bukan probabilitas kebenaran yang terkalibrasi.

---

## 9. Rekomendasi evidence closure

Kebutuhan minimum untuk memperoleh bukti validasi independen:

| # | Kebutuhan | Status saat ini |
|---|---|---|
| 1 | Identitas kejadian resmi (nomor kejadian BNPB/BMKG) | tidak ada |
| 2 | Tanggal kejadian resmi (bukan tanggal akuisisi) | sebagian (BMKG, PetaBencana) |
| 3 | Lokasi + kode administratif tersimpan per baris | **tidak ada** (hanya 2) |
| 4 | Data dampak/kerusakan terverifikasi (`fact_impact`) | **kosong** (0 baris) |
| 5 | Building footprint yang relevan | tidak ada |
| 6 | Label ground truth untuk evaluasi segmentasi | tidak ada |
| 7 | Referensi sumber & tanggal akuisisi citra | tidak ada |

**Tidak ada satu pun dari tujuh kebutuhan tersebut yang boleh diisi dengan data
perkiraan atau sintetis.** Selama #1–#7 belum tersedia, sistem hanya dapat menyatakan
*prioritas relatif pemantauan*, bukan akurasi kerusakan.

---

## 10. Kesimpulan audit

- Bukti spasial yang tersedia: **hazard observation + laporan kejadian**.
- Bukti kerusakan bangunan: **tidak tersedia**.
- Validasi akurasi segmentasi: **belum mungkin**.
- Rekomendasi berikutnya: lengkapi #1–#7, terutama `fact_impact` dan kode ADM4 tersimpan
  per baris, sebelum klaim kerusakan dibuat.

Tidak ada perubahan kode, data, atau model yang dilakukan dalam audit ini.
