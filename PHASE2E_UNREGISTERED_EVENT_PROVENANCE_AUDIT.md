# PHASE 2E — Unregistered Event (`evt_*`) Provenance Audit

Tanggal: 2026-12-16
Mode: read-only. Record **tidak dihapus, tidak dikecualikan, tidak diubah**.

---

## 1. Status Phase 2D

Phase 2D menyatakan asal record `evt_*` **TIDAK DAPAT DIVERIFIKASI**. Phase 2E menemukan
sumbernya.

---

## 2. Bukti pencarian

| Pencarian | Hasil |
|---|---|
| `rg "evt_"` di seluruh repo (kecuali data) | hanya laporan audit Phase 2D + file `.tmp` |
| `rg "evt_\{"` di `backend`/`frontend` | 0 hasil (tidak ada generator literal) |
| `git log -S "evt_"` | muncul di commit `5a6209d0`, `9671a89f`, `b5b192b1` |
| `git grep "evt_7"` seluruh revisi | hanya `output/processed_scenes.json` dan `output/sdss_result.geojson` |

---

## 3. Asal yang ditemukan

**`scene_id` adalah nama berkas citra**, dibentuk di:

`backend/pipeline/inference.py:197`

```python
scene_id = fname.replace('_post_disaster.png', '')
```

Berkas citranya ada di repo:

```
backend/data/citra/input/evt_7.0s_107.5e_20260803_pre_disaster.png
backend/data/citra/input/evt_6.5s_106.8e_20260619_post_disaster.png
...
```

`backend/output/processed_scenes.json` memuat:

```json
["evt_8.1s_113.7e_20260623", "evt_7.0s_107.5e_20260803"]
```

**Rantai:**

```
nama file citra  ->  scene_id (inference.py:197)
                 ->  processed_scenes.json (manifest)
                 ->  record di sdss_result.geojson
```

Pola `evt_{lat}s_{lon}e_{YYYYMMDD}` mengodekan **koordinat pusat dan tanggal** pada nama
berkas — bukan nomor kejadian resmi.

---

## 4. Apakah dari CNN/UNet?

| Klaim | Status |
|---|---|
| Record ditulis oleh `pipeline/inference.py` (segmentasi) | **PROBABLE** — format `scene_id` hanya dihasilkan di sana |
| Record dihasilkan oleh model CNN/UNet yang sama | **TIDAK DAPAT DIPASTIKAN** — label ground truth **kosong** (`backend/data/citra/labels` = 0 file), sehingga pipeline tidak dapat memproses citra tersebut sekarang |
| Model yang dipakai saat record dibuat | **TIDAK TERCATAT** |

**Tidak disimpulkan** bahwa record berasal dari CNN/UNet hanya berdasarkan pola ID.
Yang terbukti: format ID berasal dari pipeline segmentasi dan nama file citra.

---

## 5. Atribut kedua record

| Aspek | Nilai | Implikasi |
|---|---|---|
| `source` | **`null`** | bukan salah satu sumber terdaftar |
| `event_date` | **`null`** | `elapsed_hours = None` → pilar waktu **unavailable** |
| `disaster_type` | `null` | tidak dipakai MCDA |
| `wilayah` | `null` | tidak dipakai sebagai `desa_col` (ADM4_EN tersedia) |
| `ADM4_EN` | `Tarumajaya` | **terisi**, sehingga lolos filter |
| `confidence` | 0.3774 / 0.3837 | < 0.5 |

---

## 6. Apakah memengaruhi MCDA?

| Pertanyaan | Jawaban |
|---|---|
| `source=null` dihitung sebagai laporan? | **Ya** — `count` menghitung baris, tanpa filter source |
| `event_date=null` memengaruhi elapsed? | **Ya** — `_event_elapsed_hours(None)` → `None` → pilar waktu `unavailable` |
| Metadata tidak lengkap memengaruhi skor? | **Ya, secara struktural** — tanpa `elapsed_hours`, zona gagal gerbang 3/3 → **tanpa skor** (`Tidak tersedia`) |
| Ada perlakuan khusus? | **Tidak** — diperlakukan seperti record lain |

**Konsekuensi:** zona `ID3204050003` (2 record `evt_*`) masuk dashboard tetapi
**tidak mendapat skor MCDA** karena pilar waktu unavailable. Ini konsisten dengan gerbang
3/3 Phase 1C.

---

## 7. Temuan

| # | Temuan |
|---|---|
| E1 | `evt_*` berasal dari **nama file citra** pipeline segmentasi |
| E2 | Manifest `processed_scenes.json` mencatat scene yang diproses |
| E3 | `source=null` diperlakukan sebagai laporan biasa dalam `count` |
| E4 | `event_date=null` membuat zona tidak berskor |
| E5 | Label ground truth **kosong** → pipeline tidak dapat mereproduksi record sekarang |
| E6 | Tidak ada nomor kejadian resmi — `evt_*` bukan ID bencana |

---

## 8. Rekomendasi (belum diterapkan)

1. Ganti `source=null` menjadi label eksplisit (mis. `segmentation_pilot`) agar dapat
   dibedakan dari data sumber resmi — **butuh persetujuan**.
2. Dokumentasikan bahwa `evt_*` adalah **nama berkas citra uji**, bukan ID kejadian.
3. Simpan label ground truth agar record dapat direproduksi.
4. Pertimbangkan apakah record tanpa `event_date` sebaiknya tetap masuk dashboard.

---

## 9. Temuan belum terverifikasi

| Pertanyaan | Status |
|---|---|
| Model mana yang menghasilkan record `evt_*` | **TIDAK TERCATAT** |
| Apakah record berasal dari citra yang masih ada | citra `evt_7.0s_107.5e_20260803` **ada** (`_pre_disaster`); pasangan post-disaster **tidak ada** |
| Kapan record dibuat | `processed_at` = `2026-08-24T12:02:47` |
