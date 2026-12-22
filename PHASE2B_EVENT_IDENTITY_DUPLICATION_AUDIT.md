# PHASE 2B — Event Identity & Duplication Audit

Tanggal: 2026-12-15
Mode: **read-only**. Tidak ada baris dihapus, dide-duplikasi, atau diubah.

---

## 0. Baseline yang dipakai

| Item | Nilai |
|---|---|
| Branch | `main` |
| HEAD | `352dd797` |
| File diperiksa | `backend/output/sdss_result.geojson` |
| Ukuran | 6,6 MB |
| Fitur saat audit | **12.293** (baseline Phase 2A mencatat 12.283) |

Selisih 10 fitur berasal dari `processed_events.json`/`new_event.flag` yang berubah
sebelum Phase 2B (sudah termodifikasi di `git status` sebelum pekerjaan ini). **Snapshot
pengujian dicatat: 12.293 fitur.**

| Sumber | Baris |
|---|---:|
| NASA FIRMS | 11.460 |
| BMKG | 697 |
| PetaBencana | 134 |
| tanpa `source` | 2 |

---

## 1. Metode

```python
# per sumber
identical = sha256(json.dumps(props_without_geometry, sort_keys=True))
same_coord_date = (round(lon,5), round(lat,5), event_date)
coords_multi_date = set(event_date) per (lon,lat)
scene_id = Counter(props['scene_id'])
```

Perintah: `python scratch/p2b/dup.py` → `scratch/p2b/dup.out`.

---

## 2. Klasifikasi duplikasi

### 2.1 NASA FIRMS — 11.460 baris

| Kategori | Jumlah | Penafsiran |
|---|---:|---|
| Duplikasi identik (semua atribut sama) | **0** | Tidak ada rekaman identik byte-per-byte |
| Koordinat + tanggal **sama** | **10.478 baris berlebih** | Pengamatan ulang pada piksel & tanggal yang sama |
| Koordinat dengan **>1 tanggal berbeda** | 118 koordinat | Pengamatan berulang lintas hari pada lokasi sama |
| `scene_id` berulang | 336 dari 1.042 unik | Pengulangan ID scene |

**Kesimpulan FIRMS:** duplikasi bukan "salinan identik", melainkan **pengamatan berulang
pada piksel yang sama** (kemungkinan dari beberapa satelit/overpass per hari). Ini
pengamatan valid, tetapi **bukan 11.460 kejadian berbeda**.

### 2.2 BMKG — 697 baris

| Kategori | Jumlah |
|---|---:|
| Duplikasi identik | 0 |
| Koordinat + tanggal sama | **102 baris berlebih** |
| Koordinat dengan >1 tanggal | 47 koordinat |
| `scene_id` berulang | **0** (697 unik) |

**Kesimpulan BMKG:** `scene_id` unik per baris, sehingga tidak ada pengulangan ingestion
yang terlihat dari ID. Duplikasi 102 baris berasal dari **beberapa titik dalam satu
gempa** (satu kejadian, banyak lokasi/estimasi), bukan ingestion ganda.

### 2.3 PetaBencana — 134 baris

| Kategori | Jumlah |
|---|---:|
| Duplikasi identik | 0 |
| Koordinat + tanggal sama | **0** |
| Koordinat dengan >1 tanggal | 0 |
| `scene_id` berulang | 0 (134 unik) |

**Kesimpulan PetaBencana:** tidak ada duplikasi. Setiap laporan unik pada koordinat dan
waktunya.

### 2.4 Tanpa `source` — 2 baris

Keduanya `scene_id` sama (1 unik, 1 berulang); keduanya memiliki `ADM4_PCODE`
`ID3204050003`. Tidak dapat dipastikan asalnya — **TIDAK DAPAT DIVERIFIKASI**.

---

## 3. Enam kategori duplikasi (sesuai instruksi)

| # | Kategori | FIRMS | BMKG | PetaBencana |
|---|---|---:|---:|---:|
| 1 | Duplikasi identik | 0 | 0 | 0 |
| 2 | Pengamatan berulang (koordinat sama, waktu beda) | 118 koordinat | 47 koordinat | 0 |
| 3 | Pengamatan dari sumber berbeda | tidak terdeteksi | tidak terdeteksi | tidak terdeteksi |
| 4 | Pengulangan scene/event ID | 336 | 0 | 0 |
| 5 | Dugaan duplikasi ingestion | 10.478 baris | 102 baris | 0 |
| 6 | Belum dapat dipastikan | 2 baris tanpa `source` | — | — |

**Catatan penting:** kategori 5 diberi label "dugaan" karena **tidak dapat dibuktikan
sebagai ingestion ganda** tanpa log ingestion. Yang terbukti hanya bahwa baris tersebut
berbagi koordinat dan tanggal yang sama.

---

## 4. Yang dilakukan dan tidak dilakukan

| Tindakan | Status |
|---|---|
| Menghapus baris dari GeoJSON | **tidak dilakukan** |
| Deduplikasi permanen | **tidak dilakukan** |
| Mengganti koordinat | **tidak dilakukan** |
| Mengubah tanggal | **tidak dilakukan** |
| Menggabungkan event berbeda | **tidak dilakukan** |
| Membuat event ID sintetis yang diklaim resmi | **tidak dilakukan** |

Tidak ada metadata pengelompokan yang ditulis ke produksi pada fase ini. Rancangan
metadata turunan (jika dibutuhkan) ada di `PHASE2B_SPATIAL_JOIN_PROVENANCE_AUDIT.md` §5.

---

## 5. Keterbatasan

1. **Tidak dapat dibuktikan ingestion ganda** — tidak ada log ingestion per baris.
2. **Tidak dapat dibedakan sensor** — FIRMS tidak membawa nama instrumen pada payload.
3. **`scene_id` FIRMS berulang** mungkin menandakan satu scene banyak piksel, bukan
   duplikasi; tidak dapat dipastikan dari data yang ada.
4. **2 baris tanpa `source`** tidak dapat direkonstruksi asalnya.
5. **Batas geometri (5 desimal)** dapat menyatukan dua piksel yang sebenarnya berbeda
   ~1 m; tidak memengaruhi hitungan secara material.

---

## 6. Temuan yang belum terverifikasi

| Pertanyaan | Status |
|---|---|
| Apakah `scene_id` FIRMS berulang = satu overpass? | **TIDAK DAPAT DIVERIFIKASI** |
| Apakah 10.478 baris FIRMS adalah ingestion ganda? | **TIDAK DAPAT DIVERIFIKASI** |
| Apakah BMKG 102 baris = satu gempa banyak titik? | **PROBABLE**, tidak terbukti |
| Asal 2 baris `source=null` | **TIDAK DAPAT DIVERIFIKASI** |

---

## 7. Rekomendasi (belum diimplementasikan)

1. Simpan ID sumber asli per baris (`firms_confidence`, `satellite`, `overpass_time`)
   agar duplikasi dapat dipisahkan analitis.
2. Tambahkan `source_record_id` stabil bila API sumber menyediakannya.
3. Bila deduplikasi ingin dipakai operasional, jadikan **tahap terpisah** dengan aturan
   yang dapat diuji dan tidak menyentuh `count` MCDA sebelum disetujui.
