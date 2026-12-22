# PHASE 2F — PetaBencana Reproducibility Report

Tanggal: 2026-12-16
Mode: read-only. Cache, API, dan pengambilan data **tidak diubah**.

---

## 1. Mekanisme

`backend/main.py:314-334`

```python
_pb_cache_ttl = 120
if (not hasattr(app,'_pb_cache') or app._pb_cache is None
    or now_ts - getattr(app,'_pb_cache_time',0) > _pb_cache_ttl):
    df_pb = fetch_petabencana_reports(hours=72)
    app._pb_cache = df_pb
    app._pb_cache_time = now_ts
else:
    df_pb = app._pb_cache
if not df_pb.empty:
    df_raw = pd.concat([df_raw, df_pb], ignore_index=True)
```

| Properti | Nilai |
|---|---|
| Fungsi | `services.petabencana.fetch_petabencana_reports(hours=72)` |
| Cache | `app._pb_cache`, TTL **120 s** |
| Penggabungan | `pd.concat` → baris ditambahkan ke GeoJSON |
| Filter sesudahnya | `confidence >= 0.2`, lalu `mask_keep` |
| Snapshot ID | **tidak ada** |
| Timestamp pencatatan | **tidak ada** di payload |

---

## 2. Uji determinisme

`python scratch/p2f/pb.py` — 3 pemanggilan berurutan:

| Run | Baris | Hash kunci |
|---|---:|---|
| 1 | 17 | `9abd215eebde3903` |
| 2 | 17 | `9abd215eebde3903` |
| 3 | 17 | `9abd215eebde3903` |

**Stabil dalam hitungan detik.** Klasifikasi: **PARTIALLY_VERIFIED** — stabil dalam jendela
pendek, tetapi **tidak** dijamin stabil sepanjang hari karena `hours=72` bergeser
seiring waktu.

---

## 3. Batas reproduksibilitas

| Aspek | Status |
|---|---|
| Snapshot ID | **tidak ada** |
| Timestamp pengambilan PB | **tidak ada** |
| Hash kumpulan PB | **tidak ada** |
| Jumlah PB tercatat di payload | hanya tersirat lewat `total_damage` |
| Reproduksi setelah 120 s | **TIDAK DIJAMIN** |
| Reproduksi setelah jam berubah | **TIDAK DIJAMIN** (jendela 72 jam bergeser) |

**Cara menyimpulkan jumlah PB yang dipakai:** `len(df_raw) - len(load_geodata())`
**tidak berlaku** karena `mask_keep` membuang baris. Angka yang benar hanya dapat
diperoleh dengan mereplikasi seluruh jalur.

---

## 4. Dampak pada angka dashboard

| Angka | Dipengaruhi PB live? |
|---|---|
| `total_damage` | **ya** (setelah `mask_keep`) |
| `total_kk` | **ya** (identik) |
| `total_logistics` | **ya** (turunan `total_damage`) |
| Jumlah zona | **ya** (PB dapat menambah zona) |
| `sum(count)` | **ya** |
| `snapshot.pool_sha256` | **ya** (bila PB menambah zona berskor) |
| Metrik MCDA | **ya**, karena `count` mencakup PB |

---

## 5. Bukti selisih 14 record (Phase 2E)

Phase 2E melaporkan audit 17 PB → 11.918 record, payload 11 PB → 11.904, selisih 14.

**Phase 2F membuktikan selisih itu bukan karena jumlah PB.**

| Tahap | Nilai |
|---|---:|
| PB live saat audit | 17 |
| GeoJSON + PB | 12.318 |
| Setelah `mask_keep` | 12.312 |
| Zona lolos filter | 840 |
| Setelah gerbang `raw_pts` | **828 zona / 11.904 record** |

**Selisih 11.918 → 11.904 = 14** berasal dari **12 zona yang gagal `raw_pts`**, bukan
dari perbedaan jumlah PB. Phase 2E salah mengaitkannya dengan variasi PB.

Klasifikasi: **VERIFIED** (dengan dua gerbang baru).

---

## 6. Rekomendasi (belum diterapkan)

1. Catat `pb_snapshot: {count, fetched_at, sha256}` pada payload agar reproducible.
2. Pertimbangkan `hours` tetap + tanggal acuan tetap agar jendela tidak bergeser.
3. Jika dashboard dipakai untuk keputusan, pertimbangkan membekukan PB per snapshot.

---

## 7. Temuan belum terverifikasi

| Pertanyaan | Status |
|---|---|
| Apakah `fetch_petabencana_reports` stabil 24 jam | **TIDAK DAPAT DIVERIFIKASI** |
| Apakah API menyediakan snapshot historis | **TIDAK DAPAT DIVERIFIKASI** |
