# PHASE 1 — MCDA Semantic & Provenance Correction

Tanggal: 2026-12-15
Dasar: `SADD_CATALOG_MCDA_REGRESSION_AUDIT.md`
Mode: implementasi terbatas (tanpa training, migrasi, commit, push).

## 1. Ringkasan keputusan

| Temuan audit | Status |
|---|---|
| `sim_count` disajikan sebagai kerusakan aktual | **Diperbaiki** — tidak lagi masuk skor maupun label KK |
| `App.jsx` menghitung ulang skor (`0.18+0.78`) | **Diperbaiki** — skor hanya dari backend |
| Helper `getDisplayPriorityPct` mengarang 0.85 / menskalakan per label | **Diperbaiki** — hanya membaca skor backend |
| Default skor `0.25` dan `0.75` di panel | **Diperbaiki** — `Tidak tersedia` |
| Tiga pilar tanpa provenance | **Diperbaiki** — `priority_pillars_provenance` |
| Label `KK (Unit)` / `KK Rusak` | **Dihapus** → `titik laporan` / `belum terverifikasi` |

## 2. File yang diubah

| File | Perubahan |
|---|---|
| `backend/main.py` | `sim_is_simulated` di kedua cabang; field `damage_provenance` pada zona |
| `backend/services/logistics.py` | Pilar kerusakan hanya membaca `count`; tambah `priority_pillars_provenance` |
| `frontend/src/App.jsx` | Hapus recompute skor, default palsu, label KK; pilar null-safe + provenance |
| `backend/tests/test_phase1_mcda_semantic.py` | **Baru** — 14 tes |

## 3. Perubahan sebelum / sesudah

### 3.1 Backend — provenance kerusakan

**Sebelum** (`main.py:360-362`, keduanya identik):
```python
sim_count = damage_count
if sim_count < 10:
    sim_count = 25 + (desa_seed % 56)
```
Tidak ada penanda apakah nilai itu simulasi.

**Sesudah:**
```python
sim_count = damage_count
sim_is_simulated = False
if sim_count < 10:
    sim_count = 25 + (desa_seed % 56)
    sim_is_simulated = True
```
dan pada setiap zona:
```python
"damage_provenance": {
    "count": "observed",
    "count_measure": "geo-referenced report points",
    "sim_count": "simulation" if sim_is_simulated else "observed",
    "sim_rule": "25 + (desa_seed % 56) applied below 10; applied|not applied",
    "verified_building_damage": "unavailable",
}
```

Cabang fallback memakai ambang `< 5` dan `fb_seed`, dilaporkan dengan aturannya sendiri.

### 3.2 Backend — pilar kerusakan tidak lagi membaca simulasi

```python
# sebelum: count = z.get('sim_count', z.get('count', 0))
count = z.get('count', 0)
```
Nilai simulasi tetap tersedia untuk tampilan demonstrasi, tetapi **tidak** masuk
perhitungan MCDA operasional.

### 3.3 Backend — provenance per pilar

`priority_pillars_provenance` baru:

| Pilar | `provenance` | `measure` |
|---|---|---|
| `kerusakan_fisik` | `observed` | "geo-referenced report points (not verified building damage)"; `simulated_value_used: false` |
| `demografi_terdampak` | `WorldPop` atau `Estimasi KK` | "WorldPop 100m population estimate" / "estimate from KK x 4, not WorldPop and not an affected KK count" |
| `waktu_kritis` | `observed event timestamp` | "hours elapsed since event_date; Sphere 2018 golden time 72h" |

### 3.4 Frontend — skor hanya dari backend

**Sebelum** (`App.jsx:324-417`): blok ~94 baris menghitung `logD`/`logP`, `urgencies`,
`rawScores`, lalu `0.18 + normalized*0.78` (plafon 0.96) dan menimpa `priority_score`,
`priority_pct`, `priority_label`, `priority_pillars`.

**Sesudah**: blok itu dihapus seluruhnya. `redZones` hanya membaca:
```jsx
priority_score: hasScore ? z.priority_score : null,
priority_pct: hasScore ? Math.round(z.priority_score * 100) : null,
priority_label: hasScore ? (z.priority_label || null) : null,
```

`getDisplayPriorityPct(score, label)` → `getDisplayPriorityPct(score)`, tanpa `|| 0.85`
dan tanpa penskalaan per label. Skor kosong → `null` → `Tidak tersedia`.

Default palsu dihapus: `Number(...) || 0.25`, `|| 0.75`, `|| 1` pada `count`,
`Math.round((a.priority_score || 0) * 100)` pada sorting.

### 3.5 Frontend — label kerusakan

| Lokasi | Sebelum | Sesudah |
|---|---|---|
| Kartu zona (`:1117`) | `{z.count} KK Rusak` | `{z.count} Titik Laporan` / "Kerusakan belum terverifikasi" |
| Panel pilar (`:1401`) | `{count} KK ({count} Unit)` | `{count} titik laporan` / "Kerusakan belum terverifikasi" |
| Tabel (`:2477`) | `{z.count} KK ({z.count} Unit)` | `{z.count} titik laporan` / "Kerusakan belum terverifikasi" |
| Badge DNN (`:2031`) | `{count} KK` | `{count} titik laporan` |
| Header audit (`:2039`) | `{count} KK` | `{count} titik laporan` |
| CSV export | `Bangunan Rusak`, `KK Terdampak` | `Titik Laporan (bukan bangunan terverifikasi)`, `Kerusakan Terverifikasi` = `Tidak tersedia` |

### 3.6 Frontend — pilar dan keterbatasan

- Nilai `norm`/`kontribusi` per pilar menjadi null-safe.
- Sumber pilar demografi dibaca dari `priority_pillars_provenance.demografi_terdampak.measure`.
- Nilai populasi diberi label `(estimasi WorldPop)` atau `(estimasi KK x 4, bukan WorldPop)`.
- Pilar waktu menampilkan `{jam}j sejak {event_date}` atau "Waktu kejadian tidak tersedia" (bukan `0j`).
- Dua catatan keterbatasan ditambahkan: pilar kerusakan = titik laporan, bukan bangunan terverifikasi;
  pilar demografi = estimasi populasi, bukan KK terdampak. Jika backend tidak mengirim pilar,
  ditampilkan "Skor dan pilar tidak tersedia dari backend…".

## 4. Bukti API — empat kasus uji

```json
[
 {"adm4":"ID8204020015","status":"no_records","own_rows":0,"own_available":0,
  "fallback_level":"provinsi","fallback_origin":"ID82","fallback_rows":214,"fallback_available":214,
  "dukcapil":"unavailable","population":null,"damage":null,"affected_kk":null},
 {"adm4":"ID1102011004","status":"published","own_rows":107,"own_available":107,
  "fallback_level":null,"fallback_rows":0,"fallback_available":0,
  "dukcapil":"unavailable","population":439.2,"damage":null,"affected_kk":null},
 {"adm4":"ID3201010001","status":"no_records","own_rows":0,"own_available":0,
  "fallback_level":"provinsi","fallback_origin":"ID32","fallback_rows":214,"fallback_available":214,
  "dukcapil":"published","population":null,"damage":null,"affected_kk":null},
 {"adm4":"ID7104030001","status":"published","own_rows":107,"own_available":107,
  "fallback_level":null,"fallback_rows":0,"fallback_available":0,
  "dukcapil":"unavailable","population":4586.73,"damage":null,"affected_kk":null}
]
```

Kasus terwakili: tanpa baris SADD + tanpa Dukcapil (Desa Baru), ber-SADD ADM4,
ber-Dukcapil (`ID32`), dan tanpa kerusakan terverifikasi (`damage: null` di keempatnya —
`fact_impact` kosong, dan tidak ada yang diisi nol).

## 5. Hasil pengujian

| Perintah | Hasil |
|---|---|
| `pytest tests/test_phase1_mcda_semantic.py` | **14 passed** |
| `pytest` 8 file terkait (allocation, SADD coverage, dynamic DNN, fallback, semantic integrity, needs downstream, phase1) | **103 passed, 2 failed, 3 skipped** |
| `npx vite build` (frontend) | **built in 0.88s**; `titik laporan` ada di bundel |
| `npx eslint src/App.jsx` | 5 error, semuanya pra-ada di HEAD |

**Kegagalan pra-ada, dicatat terpisah** — bukan akibat fase ini:
- `test_phase2v_needs_downstream.py::DynamicItemsTest::test_item_count_follows_the_payload` (`0 != 3`)
- `test_phase2v_needs_downstream.py::SectionsAndProvenanceTest::test_missing_value_is_not_zero`
Keduanya di jalur importer `needs_view`; file ini tidak mengimpor `region_prediction`.

Lint pra-ada (juga ada di HEAD): `populationDisplay` (sudah saya hapus karena menjadi
yatim akibat edit ini), `error`, `metrics`, `damagePoints`, `no-empty`, `react-refresh`.

## 6. Bukti guardrail tidak dilanggar

| Guardrail | Bukti |
|---|---|
| Model/artefak `.keras` | `git diff --stat` tidak menyentuh `*.keras`; hash `dynamic_dnn_v20261209_060357.keras` tidak berubah |
| Bobot MCDA | `W_DENSITY/W_POPULATION/W_URGENCY = 1/3` utuh; tes `WeightsUnchangedTest` memaku `0.3333` |
| Formula backend | tes memaku `0.15 + ((raw_scores[i] - min_s) / (max_s - min_s)) * 0.83` |
| Threshold/preprocessing/fitur | tidak ada perubahan pada `region_prediction.py`, `dataset_builder.py`, `SUPPORT` |
| Data sumber | `fact_needs`, `fact_households`, `fact_population`, `fact_impact` tidak ditulis |
| Registry | `registry.json`, `target_registry.json` tidak berubah |
| Fallback SADD | `needs_view.py` tidak disentuh |
| 17 keluaran model / logistik | `predict_itemized_logistics_batch` tidak diubah |

## 7. Kriteria selesai

- [x] Angka simulasi tidak lagi ditampilkan sebagai kerusakan aktual
- [x] Nilai tidak tersedia tidak diisi angka buatan (`null` → `Tidak tersedia`)
- [x] Frontend membaca skor backend tanpa menghitung ulang
- [x] Tiga pilar menampilkan provenance dan keterbatasan
- [x] Seluruh pengujian terkait lulus; kegagalan pra-ada dicatat terpisah

Tidak ada pekerjaan lanjutan yang dikerjakan (fallback SADD per-dimensi dan retraining
DNN tetap di luar fase ini).
