# PHASE 1F-R — Regression Recovery: SADD & Benchmark MCDA

Tanggal: 2026-12-15
Mode: audit regresi → akar penyebab → perbaikan minimal → regression test.

## 1. Penyebab pasti kedua regresi

**Satu akar, bukan dua.** Keduanya bukan akibat perubahan kode Phase 1F. Penyebabnya
adalah crash di endpoint dashboard yang diperkenalkan pada **Phase 1C**.

`backend/services/logistics.py` (Phase 1C) menetapkan `z['population'] = None` ketika
zona tidak punya nilai WorldPop. `backend/main.py:828` masih menjumlahkan nilai itu:

```python
"estimated_impacts": sum(z.get('population', z.get('count', 1) * 4) for z in rz_data)
```

`z.get('population', ...)` mengembalikan `None` (bukan default) karena *key-nya ada*
dengan nilai `None`, sehingga `sum()` menambahkan `float + None`:

```
TypeError: unsupported operand type(s) for +: 'float' and 'NoneType'
```

`GET /` lalu gagal 500. Bukti langsung sebelum perbaikan:

```
Traceback ... line 828, in get_dashboard_data
TypeError: unsupported operand type(s) for +: 'float' and 'NoneType'
```

### Mengapa gejalanya berbeda

| Regresi | Rantai sebab |
|---|---|
| **SADD** | `GET /` gagal → `data.map_data.red_zones` kosong → `selectedZone` tanpa `adm4_code` → `DetailAlokasi` masuk cabang `if (!adm4 && !data)` → pesan "katalog belum dipublikasikan" |
| **Benchmark** | `GET /` gagal → `redZones` kosong → `priorityStats.zones` kosong → `priorityStats.count === 0` → empty state, tidak ada grafik |

Keduanya **gejala dari satu kegagalan**, tetapi dampaknya berbeda dan tetap diuji
terpisah (§5).

Bukti bahwa payload cache juga basi: `backend/api_resp.json` berisi 23 zona dengan
`adm4_code: None` — diambil sebelum `_attach_village_catalog` berjalan sukses.

## 2. Perbandingan sebelum dan sesudah

| Aspek | Sebelum perbaikan (regresi) | Sesudah |
|---|---|---|
| `GET /` | 500 `TypeError` | 200 |
| Zona pada payload | 0 (cache lama 23, tanpa `adm4_code`) | **823** |
| `adm4_code` terisi | 0 | **823** |
| Zona dengan skor | 0 | **816** |
| Label kategori | — | Kritis/Siaga/Waspada/**Tidak tersedia** |
| Desa ber-SADD ADM4 | tidak tampil | **418 desa × 107 baris** |
| Desa tanpa SADD ADM4 | pesan "belum dipublikasikan" | **fallback 214 baris induk** |
| Benchmark | grafik kosong | **816 zona**, histogram berisi |
| `metrics.estimated_impacts` | crash | `3.669.052` (jumlah populasi yang terukur saja) |

## 3. Perbaikan yang dilakukan

Satu perubahan, di `backend/main.py`:

```python
"estimated_impacts": sum(
    float(z['population']) for z in rz_data
    if isinstance(z.get('population'), (int, float))
),
```

Zona tanpa populasi tidak lagi dijumlahkan, tidak diganti nol, dan tidak diganti
`count × 4`. Agregat hanya mencakup nilai yang benar-benar terukur.

**Tidak ada perubahan lain.** Frontend, `logistics.py`, `region_allocation.py`,
`region_prediction.py`, dan `DetailAlokasi.jsx` tidak disentuh pada fase ini.

## 4. Bukti data SADD dan fallback

Diuji langsung lewat `allocation_for_village` pada 823 zona nyata:

| ADM4 | Status | Baris sendiri | Fallback | Sumber |
|---|---|---:|---|---|
| `ID6404010001` | `published` | 107 | — | SADD ADM4 |
| `ID3277030004` | `no_records` | 0 | provinsi, 214 | `ID32` |
| `ID1212230006` | `no_records` | 0 | provinsi, 214 | `ID12` |

- 823 zona: **418** memiliki baris ADM4 sendiri, **405** mendapat fallback induk.
- Fallback tetap per kategori/subkategori/seksi/periode/unit sesuai `fallback_for`
  (tidak diubah), dan tetap diberi label tingkat administrasi (`Data SADD {fbLevelLabel}
  — {fbOrigin} ({attributed_to})`) serta keterangan `baris induk`.
- Tidak ada data induk yang disalin menjadi data desa; `items` desa tetap kosong.

## 5. Bukti statistik dan visualisasi benchmark

Filter frontend direplikasi pada payload nyata (`available_pillars.length === 3`,
skor finite, label valid, bukan simulation):

| Metrik | Nilai |
|---|---|
| Zona valid 3/3 | **816** dari 823 |
| Rerata | `0.5546` |
| Median | `0.5341` |
| Minimum / maksimum | `0.1500` / `0.9800` |
| Kritis / Siaga / Waspada | **205 / 518 / 93** (jumlah = 816) |
| Histogram (10 bin) | `[0, 1, 13, 79, 233, 222, 132, 83, 45, 8]` (jumlah = 816) |
| Dikecualikan | 7 zona `Tidak tersedia` dengan `completeness_ratio = 0.6667` |

Jumlah kategori (816) dan jumlah histogram (816) sama dengan `n`, sehingga statistik,
grafik, dan drilldown memakai satu populasi yang identik.

## 6. Hasil tes dan build

| Perintah | Hasil |
|---|---|
| `pytest tests/test_phase1fr_regression_recovery.py` | **23 passed** |
| `pytest` 14 file (1fr, 1f, 1e, 1d, 1c, 1, allocation, SADD coverage/dynamic, DNN pipeline, fallback, semantic, needs downstream) | **235 passed, 2 failed**, 3 skipped |
| `npx vite build` | **built in 542 ms** |
| `npx eslint src/App.jsx` | 8 problems (5 error) — baseline HEAD identik |

Dua kegagalan adalah **pra-ada dan tidak terkait** (`test_phase2v_needs_downstream`:
`test_item_count_follows_the_payload`, `test_missing_value_is_not_zero`), jalur importer
`needs_view` yang tidak mengimpor `region_prediction`.

Cakupan tes 1FR: agregasi toleran `None`, tidak ada `sum(population)` telanjang, SADD
merender baris sendiri vs fallback, label tingkat induk, pesan kosong hanya di cabang
tanpa `adm4`, tidak ada angka palsu, gerbang 3/3, zona unavailable dikecualikan (bukan
dinolkan), `...z` mempertahankan `available_pillars`, histogram = jumlah valid, kategori
= jumlah valid, drilldown per label, empty state hanya saat `n=0`, tanpa request/model
load tambahan, dan keempat tab tetap ada.

## 7. Daftar file yang berubah

| File | Perubahan |
|---|---|
| `backend/main.py` | `estimated_impacts` menjumlahkan hanya populasi numerik |
| `backend/tests/test_phase1fr_regression_recovery.py` | **baru** — 23 tes |

## 8. Konfirmasi guardrails

| Guardrail | Bukti |
|---|---|
| Bobot & formula MCDA | `logistics.py` tidak disentuh pada fase ini |
| Normalisasi skor | tidak diubah |
| Model/preprocessing/artefak | sha256 `5fed70321570443e` / `6dfd7c59f3156f59` tidak berubah |
| Sumber data & timestamp | `git status` nol `fact_*`; `geodata.py`/`petabencana.py` tidak disentuh |
| Pipeline SADD/DNN | `region_allocation.py`/`region_prediction.py` tidak disentuh |
| Katalog komoditas & alokasi | tidak disentuh; 235 tes lulus |
| Refactor luas | tidak ada — satu ekspresi agregasi |
| Fitur lama | keempat tab + SADD utuh |
| Commit/push | tidak dilakukan |

## 9. Status

Kedua regresi **terbukti pulih** dengan bukti eksekusi nyata, bukan asumsi:
`GET /` mengembalikan 823 zona ber-`adm4_code`, SADD menampilkan 107 baris ADM4 atau
214 baris fallback berlabel, dan benchmark menampilkan 816 zona dengan histogram dan
kategori yang konsisten.
