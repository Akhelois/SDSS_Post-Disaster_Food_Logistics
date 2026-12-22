# PHASE 1C — MCDA Completeness & Normalization Correction

Tanggal: 2026-12-15
Mode: implementasi terbatas + regression test.
Dasar: `PHASE1B_MCDA_SCORE_COMPLETENESS_AUDIT.md`.

## 1. Root cause yang diperbaiki

| # | Cacat (dari Phase 1B) | Perbaikan |
|---|---|---|
| RC1 | Tidak ada gerbang kelengkapan; pilar tidak pernah bisa `unavailable` | Setiap pilar kini objek `{value,status,source,reason}`; skor `null` bila kurang dari 3/3 |
| RC2 | `elapsed` absen → `urgency = 1.0` (maksimum) | `elapsed_hours=None` → `unavailable`; hanya nilai terukur masuk kurva |
| RC3 | `count` absen → `0` (minimum pool) | `count=None` → `unavailable`; bukan nol |
| RC4 | Populasi sintetis `max(count*4, 4)` | Dihapus; `population=None` bila WorldPop tidak ada |
| RC5 | Zona tidak lengkap menggeser min-max | Pool normalisasi **hanya** zona 3/3 |
| RC6 | Default `0.75` saat rentang nol | Skor = weighted sum apa adanya; tidak ada angka palsu |
| RC7 | Benchmark memakai semua zona | Hanya zona 3/3; `n` ditampilkan; kosong → `Tidak tersedia` |
| RC8 | Kosakata label ganda (`Rendah/Tinggi/Sedang`) | `normalizePriorityLabel` memetakan eksplisit |

**Akar data yang ditemukan saat implementasi:** `main.py` menulis `elapsed_hours = 0`
ketika `event_date` tidak ada, sehingga "tidak diketahui" dan "baru terjadi" tak bisa
dibedakan. Diperbaiki di sumber: `None` bila tidak ada tanggal.

## 2. File yang berubah

| File | Perubahan |
|---|---|
| `backend/services/logistics.py` | 3 pilar berstatus; gerbang 3/3; pool normalisasi terfilter; skor/label `null` aman; `itemized_population` dipisah |
| `backend/main.py` | `elapsed_hours=None` saat tanggal absen (2 cabang); serialisasi null-safe; batch logistik memakai `itemized_population`, zona tanpa populasi dilewati |
| `frontend/src/App.jsx` | benchmark 3/3 + `n`; label benchmark tidak mengklaim nasional; pilar menampilkan status/sumber/alasan + `n/3`; `formatDecimal` → `—`; pemetaan label legacy |
| `backend/tests/test_phase1c_mcda_completeness.py` | **Baru** — 31 tes |
| `backend/tests/test_phase1_mcda_semantic.py` | Diperbarui ke kontrak gerbang (14 tes) |

## 3. Perubahan perilaku sebelum / sesudah

| Kasus | Sebelum | Sesudah |
|---|---|---|
| `count` absen | `kerusakan=0.0`, skor ada | `status=unavailable`, skor `null` |
| `elapsed` absen | `urgency=1.0`, skor ada | `status=unavailable`, skor `null` |
| WorldPop absen | `population=max(count*4,4)`, `pop_source='Estimasi KK'` | `population=null`, `pop_source=null` |
| Zona tidak lengkap di pool | Menggeser min-max; A naik 0.75→0.98 | Skor zona lengkap **tidak berubah** (0.98 tetap 0.98) |
| Pool satu zona | `0.75` (palsu) | `0.6667` = weighted sum nyata |
| Pool semua nilai sama | `0.75` | weighted sum apa adanya |
| Benchmark | mean semua zona (termasuk kosong) | hanya zona 3/3, dengan `n` |
| Label legacy | `Rendah/Tinggi/Sedang` tampil apa adanya | dipetakan → `Waspada/Kritis/Siaga` |
| Nilai logistik absen di UI | `0.00` | `—` |

## 4. Definisi status setiap pilar

| Pilar | `observed` | `estimated` | `unavailable` | `simulation` |
|---|---|---|---|---|
| `kerusakan_fisik` | `count` angka ≥ 0 terukur (`source='geo-referenced report points'`) | — (tidak dipakai) | `count` `None`/NaN/negatif | `sim_count` **tidak pernah** dipakai |
| `demografi_terdampak` | — | WorldPop > 0 (`source='WorldPop 100m'`) | tidak ada WorldPop | — |
| `waktu_kritis` | `elapsed_hours` angka ≥ 0 dari `event_date` | — | `elapsed_hours` `None`/NaN/negatif | — |

Aturan `count=0`: nol **terukur** → `observed` (bukan unavailable). Dibuktikan
`test_s8_measured_zero_differs_from_null`.

## 5. Aturan kelengkapan skor

- Wajib **3/3** pilar berstatus `observed` atau `estimated`.
- Kurang dari 3/3 → `priority_score=None`, `priority_pct=None`,
  `priority_label='Tidak tersedia'`, `priority_pillars=None`, `priority_rank=None`.
- Setiap zona membawa `available_pillars`, `required_pillars`, `completeness_ratio`.
- Pilar `simulation` tidak memenuhi syarat.
- `unavailable` tidak pernah dikonversi ke minimum/maksimum.

## 6. Metode normalisasi dan benchmark

**Normalisasi.** Pool = zona 3/3 saja. `log1p` lalu min-max per pilar di dalam pool itu.
Zona di luar pool tidak menjadi min/max, sehingga menambah atau menghapusnya tidak
mengubah skor zona lengkap (dibuktikan `PoolIsolationTest`).

| Kondisi pool | Perilaku |
|---|---|
| Kosong | semua skor `null` |
| 1 zona | `d_norm=p_norm=0.5`, `urgency` dari kurva; skor = weighted sum (0.6667 untuk `elapsed=5`) |
| Semua nilai sama | `d_norm=p_norm=0.5`; skor = weighted sum |
| Rentang ada | `0.15 + ((raw-min)/(max-min))*0.83` (tidak diubah) |

**Benchmark.** Frontend hanya menghitung dari `available_pillars.length === 3` dan
`priority_score` finite. `n` ditampilkan. Tanpa zona valid → `Tidak tersedia`.
Judul "Rata-rata Nasional" diganti "Rerata Zona Lengkap" + `n`, agar tidak mengklaim
cakupan nasional.

## 7. Hasil regression tests

| File | Hasil |
|---|---|
| `test_phase1c_mcda_completeness.py` (31 tes: S1–S8, M1–M4, N2, pool, benchmark, label, guardrail) | **31 passed** |
| `test_phase1_mcda_semantic.py` (14 tes, diperbarui) | **14 passed** |
| 7 file lain (allocation, SADD coverage, dynamic DNN, fallback, semantic integrity, SADD dynamic) | **78 passed** |
| **Total** | **123 passed** |
| `npx vite build` | **built in 0.895s** |
| `npx eslint src/App.jsx` | 5 error — **semua pra-ada di HEAD** (baseline sama) |

Kegagalan pra-ada (tidak tersentuh fase ini): `test_phase2v_needs_downstream` 2 gagal
(jalur importer `needs_view`); `test_phase2w_regional_identity` 26 error karena fixture
hilang `backend/scratch/sadd_getdata5.json`.

## 8. Hasil empat kasus integrasi

SADD, fallback, dan prediksi **tidak berubah** dibanding Phase 1:

| Kasus | ADM4 | Status | Baris sendiri | Fallback | Prediksi tersedia | `damage` | `population` | Dukcapil |
|---|---|---|---:|---|---:|---|---|---|
| Desa Baru | `ID8204020015` | `no_records` | 0 | provinsi `ID82`, 214 | 214/214 | `null` | `null` | unavailable |
| Ber-SADD ADM4 | `ID1102011004` | `published` | 107 | — | 107/107 | `null` | 439.2 | unavailable |
| Ber-Dukcapil | `ID3201010001` | `no_records` | 0 | provinsi `ID32`, 214 | 214/214 | `null` | `null` | published |
| Tanpa kerusakan terverifikasi | `ID7104030001` | `published` | 107 | — | 107/107 | `null` | 4586.73 | unavailable |

Ketiadaan skor MCDA tidak menghilangkan data kebutuhan SADD — katalog tetap 107/214 baris
dengan prediksi penuh.

Bukti dashboard (pool campuran):

```json
[{"desa":"A","priority_score":0.98,"priority_label":"Kritis","priority_rank":1,
  "available_pillars":["kerusakan_fisik","demografi_terdampak","waktu_kritis"],"completeness_ratio":1.0},
 {"desa":"C","priority_score":0.15,"priority_label":"Waspada","priority_rank":2,
  "available_pillars":["kerusakan_fisik","demografi_terdampak","waktu_kritis"],"completeness_ratio":1.0},
 {"desa":"B","priority_score":null,"priority_label":"Tidak tersedia","priority_rank":null,
  "available_pillars":["kerusakan_fisik"],"completeness_ratio":0.3333}]
```

## 9. Bukti guardrail

| Guardrail | Bukti |
|---|---|
| Bobot 1/3 | `GuardrailsTest.test_weights_are_one_third`; `W_* = 1.0 / 3.0` utuh |
| Formula rescaling | `test_rescaling_formula_unchanged` memaku `0.15 + ... * 0.83` |
| Golden Time 72 jam | `test_golden_time_curve_unchanged` memaku nilai 1.0 / 0.70 / 0.3433 |
| Model & artefak | sha256 `5fed70321570443e` / `6dfd7c59f3156f59` **tidak berubah**; tidak ada `.keras` di `git status` |
| Data sumber | tidak ada `fact_*` di `git status` |
| Registry ADM4 / fallback SADD | tidak disentuh |
| 17 keluaran logistik | `predict_itemized_logistics_batch` tidak diubah; input `itemized_population` = formula lama (`min(WorldPop, max(count*4, count*4.5))`) |
| Tanpa retraining / commit / push | tidak dijalankan |

## 10. Risiko dan konflik yang belum terselesaikan

1. **Kontrak `itemized_population` dipertahankan, bukan diperbaiki.** Agar 17 keluaran
   tidak berubah, model logistik tetap menerima `min(WorldPop, max(count*4, count*4.5))`
   — formula yang sama seperti sebelumnya. Nilai ini **bukan** pilar MCDA dan tidak
   dipakai untuk skor, tetapi ia masih berasal dari jumlah titik laporan. Konsekuensi:
   untuk `count=0`, `itemized_population = 4` (dulu juga begitu). Ini konflik eksplisit
   antara "jangan ubah 17 keluaran" dan "jangan buat estimasi dari titik laporan";
   diselesaikan dengan memisahkan nama field dan mendokumentasikannya di sini untuk
   keputusan lanjutan.
2. **Zona tanpa populasi kini tanpa prediksi logistik.** `main.py` melewati zona dengan
   `itemized_population=None`; UI menampilkan `—`. Di produksi semua 23 zona berhasil
   resolve ADM4 → WorldPop (23/23), jadi tidak ada zona yang kehilangan output saat ini,
   tetapi jalur ini belum pernah diuji dengan data nyata yang benar-benar kosong.
3. **`elapsed_hours=0` kini ambigu di UI.** Backend benar (0 = kejadian baru, `None` =
   tidak diketahui), tetapi label depan masih menampilkan "0.0j sejak …". Perlu
   pemisahan tampilan untuk kasus ini.
4. **Payload lama tidak berisi `available_pillars`/`completeness_ratio`.** UI menampilkan
   "Tidak tercatat pada payload" dan benchmark menganggapnya tidak valid (n=0), sehingga
   dashboard dengan cache lama akan menampilkan semua skor "Tidak tersedia" sampai
   payload dibuat ulang. Ini konsekuensi disengaja: lebih baik kosong daripada palsu.
5. **`adm4` di payload produksi `None`.** Kode produksi mengisi `adm4_code` lewat
   `_adm4_for_polygon` (terverifikasi 8/8, lalu 23/23 resolve WorldPop), tetapi payload
   tersimpan tidak memuatnya — cache harus diregenerasi agar kolom itu ada.
6. **Ambang 3/3 konservatif.** Zona dengan 2 pilar valid sekarang tidak mendapat skor
   sama sekali. Sesuai instruksi fase ini, tetapi mengurangi cakupan skor secara nyata
   bila data waktu tidak lengkap.

## 11. Acceptance criteria

- [x] Tidak ada skor operasional saat pilar wajib unavailable
- [x] Tidak ada urgensi maksimum akibat waktu hilang
- [x] Tidak ada populasi sintetis akibat `count=0` (pilar demografi)
- [x] Zona incomplete tidak mengubah skor zona complete
- [x] Benchmark hanya zona valid 3/3
- [x] Simulasi tidak berkontribusi ke skor
- [x] SADD, fallback, model, bobot, preprocessing, 17 keluaran tidak berubah
- [x] Regression tests lulus (123 passed)
- [x] Build frontend berhasil

Satu konflik kontrak didokumentasikan tanpa diubah diam-diam (§10.1).
