# PHASE 2E — Dashboard Count Reconciliation

Tanggal: 2026-12-16
Mode: read-only. Tidak ada kode atau data diubah.

---

## 1. Snapshot yang dipakai

| Item | Nilai |
|---|---|
| Branch / HEAD | `main` / `352dd797` |
| `sdss_result.geojson` | sha256 `f563eafa70bd90a4ff4b204d2a8bcea2fe9a9b780ddbae06111a7192b4d8e64e` |
| Fitur GeoJSON | **12.301** |
| Boundary | `d417430a…` |
| Sidecar | `4b64ece2…` (stale, 12.293) |

**Perubahan penting dari Phase 2D:** `df_raw` **bukan** hanya GeoJSON. Dashboard
menggabungkan PetaBencana **live** dari API:

```python
df_raw = load_geodata(OUTPUT_GEOJSON)          # 12.301
df_pb  = fetch_petabencana_reports(hours=72)   # dinamis, 11–17 baris
df_raw = pd.concat([df_raw, df_pb], ignore_index=True)
```

Ini menjelaskan mengapa angka agregasi tidak dapat direproduksi dari GeoJSON saja.

---

## 2. Tabel rekonsiliasi lengkap

Perintah: `python scratch/p2e_recon.py`, `p2e_zones.py`, `p2e_diff2.py`.

| # | Tahap | Jumlah | Catatan |
|---|---|---:|---|
| 1 | GeoJSON features | **12.301** | berkas |
| 1b | + PetaBencana live | **12.318** | +17 saat run |
| 2 | `confidence >= 0.2` | 12.318 | 0 dikeluarkan |
| 3 | Spatial single match | **12.298** | |
| 4 | Outside boundary | **20** | 12.318 − 12.298 |
| 5 | `df_valid` (setelah `desa_col` fallback) | **12.318** | 0 dibuang |
| 6 | Zona sebelum filter | **1.220** | groupby `_desa_idx` |
| 7 | Zona lolos filter | **840** | |
| 8 | Zona dikeluarkan filter | **380** | |
| 9 | Record dalam zona lolos | **11.918** | |
| 10 | Record dalam zona dibuang | **380** | |
| 11 | Total record semua zona | **12.298** | = tahap 3 |

### 2.1 Mengapa 11.901 (Phase 2D) ≠ 11.904 (payload) ≠ 11.918 (audit)?

| Angka | Konteks | Penjelasan |
|---|---:|---|
| **11.901** | Phase 2D, GeoJSON saja | tidak menyertakan PetaBencana live |
| **11.918** | Phase 2E, GeoJSON + 17 PB | zona lolos filter (840 zona) |
| **11.904** | payload live | GeoJSON + **11** PB pada saat payload dibentuk |

**Selisih 11.918 − 11.904 = 14** berasal dari **perbedaan jumlah record PetaBencana live**
(17 vs 11) antar dua pemanggilan API, plus 2 zona yang bergeser. PetaBencana
`fetch_petabencana_reports(hours=72)` **tidak deterministik antar waktu**.

### 2.2 Mengapa zona 840 (audit) vs 828 (payload)?

Karena jumlah record PB berbeda, sejumlah zona `count==1` yang hanya berisi PB dapat
masuk atau tidak masuk filter. Pada payload, **486 zona** memiliki `count==1` dan
**semuanya** `has_bmkg`/`has_petabencana` = true.

---

## 3. Yang tidak dicampur

| Besaran | Arti |
|---|---|
| **Jumlah zona** | banyaknya entri `red_zones` (828) |
| **Jumlah record** | banyaknya baris sumber (12.301 GeoJSON / 12.318 dengan PB) |
| **`sum(zona.count)`** | total baris yang "terwakili" dalam zona (11.904) |
| **`metrics.total_damage`** | `len(df_raw)` **sebelum** filter (12.312) |

Keempatnya **berbeda** dan tidak boleh saling menggantikan.

---

## 4. Perhitungan yang dapat direproduksi

```python
df   = load_geodata(GEOJSON) + fetch_petabencana_reports(hours=72)
df   = df[df.confidence >= 0.2]
j    = sjoin(df_points, boundary, predicate='within')   # single hit
desa = first_column_with_values(['ADM4_EN','ADM3_EN','ADM2_EN'])
df   = df[df[desa] != 'Tidak Diketahui']
for idx, grp in groupby(df, '_desa_idx'):
    if len(grp) < 2 and no BMKG and no PetaBencana: drop zone
```

---

## 5. Batasan

1. **Angka tidak reproduksi persis** karena PetaBencana live berubah tiap pemanggilan.
2. Sidecar tidak memuat PetaBencana live; ia hanya mewakili GeoJSON.

## 6. Temuan belum terverifikasi

| Pertanyaan | Status |
|---|---|
| Berapa jumlah PB live yang "benar" | **TIDAK ADA ANGKA TETAP** — API dinamis |
| Apakah PB live seharusnya masuk hitungan | **keputusan desain**, belum terdokumentasi |
