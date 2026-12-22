# PHASE 2C — Denominator Reconciliation

Tanggal: 2026-12-15
Mode: read-only.
Snapshot GeoJSON: **12.293 fitur** (`sdss_result.geojson`, sha256 dicatat di sidecar).

---

## 1. Baseline dan perbedaan snapshot

| Item | Nilai |
|---|---|
| Branch | `main` |
| HEAD | `352dd797` |
| Fitur GeoJSON saat audit | **12.293** |
| Baseline Phase 2B | 12.293 (sama) |

Tidak ada perbedaan snapshot dengan Phase 2B.

---

## 2. Tabel rekonsiliasi

Perintah: `python scratch/p2b/recon.py` → `scratch/p2b/recon.out`.

| Tahap | Jumlah awal | Dikeluarkan | Jumlah akhir | Alasan |
|---|---:|---:|---:|---|
| 0. Fitur GeoJSON | 12.293 | — | 12.293 | — |
| 1. Geometri `Point` valid | 12.293 | **0** | 12.293 | semua fitur bertipe Point |
| 2. `confidence >= 0.2` | 12.293 | **0** | 12.293 | seluruh baris lolos ambang |
| 3. Spatial join `within` | 12.293 | **20** | **12.273** | 20 titik di luar seluruh poligon |
| 4. `mask_keep` (source BMKG/PetaBencana **atau** `index_right` terisi) | 12.273 | **0** | 12.273 | semua yang match punya `index_right` |
| 5. `desa_col != 'Tidak Diketahui'` | 12.273 | **2** | **12.271** | 2 baris tanpa `wilayah`/ADM |
| 6. Agregasi per ADM4 (dashboard) | 12.271 | — | **12.271** | jumlah baris per zona |

**Jawaban atas pertanyaan §2.1:**

| Pertanyaan | Jawaban |
|---|---|
| Apakah 20 titik dikeluarkan dari agregasi ADM4? | **Ya** — tidak punya `index_right` |
| Apakah seluruh 12.273 titik yang cocok masuk agregasi? | **12.271**, bukan 12.273 (2 tanpa nama wilayah) |
| Filter tambahan berdasarkan source/tanggal/geometri? | Ambang `confidence ≥ 0.2` (0 baris terdampak) dan filter `Tidak Diketahui` (2 baris) |
| Record valid terbuang karena agregasi? | **2 baris** — valid secara geometri tetapi tanpa atribut wilayah |
| Jumlah per ADM4 = total record teratribusikan? | **Ya** — 12.271 tersebar ke 1.206 ADM4 |

---

## 3. Klarifikasi angka 12.273 pada simulasi Phase 2B

Simulasi Phase 2B memakai **12.273** = jumlah titik yang berhasil di-join ke ADM4
(stage 3), bukan jumlah fitur GeoJSON (12.293) dan bukan jumlah baris yang masuk
agregasi dashboard (12.271).

Tiga denominator yang berbeda dan **tidak boleh disamakan**:

| Denominator | Nilai | Arti |
|---|---:|---|
| `geojson_feature_count` | **12.293** | seluruh baris sumber |
| `adm4_attributable_count` | **12.273** | baris yang punya ADM4 hasil join |
| `dashboard_aggregated_count` | **12.271** | baris yang benar-benar masuk `count` per zona |

---

## 4. Perhitungan yang dapat direproduksi

```python
n0 = len(geojson['features'])                                   # 12.293
n1 = [f for f in feats if f['geometry']['type'] == 'Point']    # 12.293
n2 = [f for f in n1 if f['properties']['confidence'] >= 0.2]    # 12.293
# sjoin within, single hit
inside, outside = partition(n2)                                # 12.273 / 20
n4 = [f for f in inside if f['properties'].get('source') in ('BMKG','PetaBencana')
      or f['properties'].get('ADM4_PCODE')]                     # 12.273
n5 = [f for f in n4 if f['properties'].get('wilayah') != 'Tidak Diketahui']  # 12.271
```

---

## 5. Batasan dan asumsi

1. Filter `desa_col` pada produksi memakai kolom pertama yang tersedia di antara
   `ADM4_EN`/`ADM3_EN`/`ADM2_EN`; karena kolom ADM di GeoJSON kosong, produksi jatuh ke
   kolom `wilayah`.
2. Audit memakai join `within` dengan hit tunggal — identik dengan predikat produksi.
3. Batas 5 desimal koordinat tidak dipakai pada tahap ini; koordinat asli dipakai.

## 6. Temuan yang belum terverifikasi

| Pertanyaan | Status |
|---|---|
| Apakah 2 baris tanpa `wilayah` seharusnya punya wilayah? | **TIDAK DAPAT DIVERIFIKASI** |
| Apakah 20 titik di luar batas berada di laut atau di luar cakupan BIG? | **TIDAK DAPAT DIVERIFIKASI** |
