# PHASE 1D — Population Provenance, MCDA Integrity & Benchmark Visualization

Tanggal: 2026-12-15
Mode: audit + implementasi terbatas + regression test.
Dasar: `PHASE1B_MCDA_SCORE_COMPLETENESS_AUDIT.md`, `PHASE1C_MCDA_COMPLETENESS_CORRECTION_REPORT.md`,
`PHASE1_MCDA_SEMANTIC_CORRECTION_REPORT.md`.

## 1. Peta aliran populasi → 17 keluaran logistik

```
fact_population (WorldPop 100m, 81.912 ADM4)
        │  store_pop_map / get_population_for_desa()
        ▼
logistics.calculate_priority_scores()
        ├─► pilar demografi_terdampak   : population = wp_pop, status=estimated
        │                                   (None bila WorldPop tidak ada → pilar unavailable)
        └─► itemized_population = min(wp_pop, max(count*4, count*4.5))
                    │                + itemized_pop_source
                    ▼
        main.py: predict_itemized_logistics_batch([... 'total_population': itemized_population ...])
                    ▼
        17 keluaran logistik (TARGET_COLUMNS)
```

`count` (jumlah titik laporan) hanya memengaruhi **batas atas** `itemized_population`.
Pilar MCDA tidak pernah memakai `count × 4` maupun `count × 4.5`.

## 2. Sumber dan provenance setiap input

| Input | Sumber | Dipakai oleh | Provenance |
|---|---|---|---|
| `count` | titik laporan BMKG/PetaBencana tergeoreferensi | pilar kerusakan + batas atas `itemized_population` | `observed`, `'geo-referenced report points'` |
| `population` (pilar) | WorldPop 100m | pilar demografi | `estimated`, `'WorldPop 100m'` |
| `itemized_population` | WorldPop, di-cap oleh `max(count*4, count*4.5)` | 17 keluaran logistik | `'WorldPop'` atau **`'estimated_from_report_points'`** |
| `elapsed_hours` | `event_date` | pilar waktu | `observed`; `None` → `unavailable` |
| `sim_count` | deterministik `25 + seed%56` | UI demonstrasi saja | `simulation`, tidak masuk skor |
| KK Dukcapil | `fact_households` (Jabar saja) | **tidak** dipakai `logistics.py` | universe administratif |

## 3. Masalah semantik yang ditemukan dan diperbaiki

| # | Temuan | Perbaikan |
|---|---|---|
| A1 | `itemized_pop_source = 'Estimasi KK'` — label KK untuk angka yang berasal dari titik laporan | → `'estimated_from_report_points'` |
| A2 | Docstring menyebut pilar populasi memakai `estimasi KK x 4 (pop_source 'Estimasi KK')` | Docstring ditulis ulang: pilar = **WorldPop saja** |
| A3 | Telemetri: `{totalKK} KK Terdampak · Estimasi KK × 4` — `totalKK` adalah jumlah titik laporan | → `{totalKK} titik laporan · bukan KK terdampak` |
| A4 | `populationSourceTag` fallback → `Estimasi KK × 4` | → `Populasi tidak tersedia` |
| A5 | `populationBreakdown` masih mencampur `estimate`/`household`/`dukcapil` | Hanya WorldPop; tidak ada cabang estimasi |
| A6 | Overlay label: `Jiwa terukur + Jiwa estimasi KK` | `Total N jiwa WorldPop 100m … estimasi populasi wilayah, bukan penduduk terdampak` |
| A7 | Deskripsi kartu pilar MCDA: `estimasi populasi terdampak (KK × 4)` | WorldPop 100m, bukan penduduk terdampak; Dukcapil hanya universe administratif |
| A8 | CSV: `Sumber Populasi` = `Estimasi KK x 4` | `WorldPop 100m (estimasi wilayah, bukan terdampak)` / `Tidak tersedia` |
| A9 | Footer telemetri mengklaim `estimasi KK terdampak × 4` | Satu sumber: WorldPop 100m |

Sisa pemakaian `count × 4` / `count × 4.5` **hanya** di `itemized_population`
(kompatibilitas 17 keluaran), dan kini berlabel `estimated_from_report_points`.

Tidak ada lagi string `Estimasi KK` di `frontend/src/App.jsx` (diverifikasi `rg`).

## 4. Hasil audit konsistensi skor

Diuji langsung terhadap `calculate_priority_scores` (WorldPop di-stub 5000).

| Pool | Hasil |
|---|---|
| Satu zona lengkap | `0.6667` (d_norm=p_norm=0.5, urgency 1.0) |
| Dua zona lengkap | `A=0.98`, `B=0.15` |
| Empat zona lengkap | `A=0.98`, `B=0.7163`, `C=0.4161`, `D=0.15` |
| Lengkap + unavailable | `A=0.98`, `B=0.15`, `U=null` |
| Nilai identik | keduanya `0.6667` |
| Kosong | `[]` |

**Skala relatif (dokumentasi, bukan perubahan).** Zona yang sama (`count=80`, `elapsed=2.5`)
bernilai `0.6667` saat sendirian, tetapi `0.98` ketika ada zona lain di pool. Min-max
merentangkan hasil ke `[0.15, 0.98]` **di dalam pool**, jadi skor tidak sebanding
antar-pool dengan ukuran berbeda. Metode dan formula rescaling **tidak diubah**
sesuai instruksi; dicatat di §9 sebagai keterbatasan.

## 5. Statistik benchmark aktual

Filter: `available_pillars.length === 3` **dan** `Number.isFinite(priority_score)`
**dan** label ∈ {Kritis, Siaga, Waspada} **dan** bukan simulation.

Data produksi nyata (`backend/api_resp.json`, 23 zona, ADM4 di-resolve live 23/23):

| Metrik | Nilai |
|---|---|
| `n` zona valid 3/3 | **0** |
| Zona unavailable | **23** |
| Alasan dominan | `event timestamp not published for this zone` (23/23) |
| Statistik | `Tidak tersedia` (mean/median/stdDev/min/max = `null`) |

**Tidak ada angka contoh.** Karena seluruh 23 zona tidak punya `event_date`, benchmark
menampilkan empty state. Ini konsekuensi sah dari gerbang 3/3 dan tidak diisi nilai
sintetis.

## 6. Bukti grafik menggunakan data aktual

- `scoreHistogram` membaca `priorityStats.zones` — populasi zona valid yang sama
  dengan kartu statistik (`for (const z of priorityStats.zones || [])`).
- 10 bin tetap `0.0–0.1 … 0.9–1.0`; lebar bin 0.1 terdokumentasi di kode.
- `categoryCounts` menghitung `Kritis/Siaga/Waspada` dari array yang sama; jumlahnya
  identik dengan `n` (dipaku `CategorySumTest`).
- Kartu menampilkan `n = 0` dan teks `Dari 23 zona pada dataset ini, 0 memiliki 3/3
  pilar dan skor valid; sisanya tidak diskor dan tidak masuk statistik.` plus
  `Benchmark ini hanya mewakili zona berpilar lengkap, bukan seluruh Indonesia.`
- Grafik memakai `bar-track`/`bar-fill` yang sudah ada, tanpa library baru.

## 7. File yang berubah

| File | Perubahan |
|---|---|
| `backend/services/logistics.py` | Label `estimated_from_report_points`; docstring pilar diperbaiki |
| `frontend/src/App.jsx` | Benchmark card (A–D); `priorityStats` + median + daftar zona; histogram; kategori; label populasi A3–A9 |
| `backend/tests/test_phase1d_provenance_benchmark.py` | **Baru** — 26 tes |
| `backend/tests/test_phase1_mcda_semantic.py` | Perbaikan false-positive substring (`rpi` ∈ "berpilar") |

Tidak ada perubahan pada `region_allocation.py`, `region_prediction.py` pada fase ini
(keduanya sudah berubah di fase DNN sebelumnya).

## 8. Hasil regression tests dan build

| Perintah | Hasil |
|---|---|
| `pytest tests/test_phase1d_provenance_benchmark.py` | **26 passed** |
| `pytest` 9 file (phase1d, phase1c, phase1, allocation, SADD coverage, dynamic DNN, fallback, semantic integrity) | **149 passed** |
| `npx vite build` | **built in 0.641 s** |
| `npx eslint src/App.jsx` | 8 problems (5 error) — **baseline HEAD sama** |

Kegagalan pra-ada di luar cakupan: `test_phase2v_needs_downstream` 2 gagal (importer
`needs_view`), `test_phase2w_regional_identity` 26 error (fixture `sadd_getdata5.json`
hilang).

Guardrail: sha256 artefak `5fed70321570443e` / `6dfd7c59f3156f59` tidak berubah; tidak
ada `*.keras`, `fact_*`, atau `integration_store` di `git status`; bobot 1/3 dan formula
`0.15 + ... * 0.83` dipaku tes; tanpa retraining/commit/push.

## 9. Keterbatasan yang belum terselesaikan

1. **Skor tidak sebanding antar-pool.** `0.6667` (solo) vs `0.98` (dalam pool). Metode
   min-max relatif sesuai instruksi tidak diubah. Perlu keputusan eksplisit bila ingin
   skala absolut.
2. **`itemized_population` masih berakar pada titik laporan.** Dipertahankan agar 17
   keluaran tidak berubah; `count=0` → `itemized_population=4`. Labelnya sudah benar
   (`estimated_from_report_points`), tetapi angkanya tetap bukan pengukuran populasi.
3. **Benchmark produksi kosong.** 23/23 zona tidak punya `event_date`; `elapsed_hours`
   bernilai `None` (bukan 0) sejak Phase 1C. Statistik hanya akan terisi setelah sumber
   laporan menyediakan timestamp kejadian.
4. **Payload lama.** Cache tanpa `available_pillars`/`completeness_ratio` tidak lolos
   filter → semua "Tidak tersedia" sampai payload dibuat ulang.
5. **`elapsed_hours = 0` di UI.** Backend membedakan 0 (kejadian baru) dari `None`,
   tetapi label depan masih menampilkan "0.0j sejak …". Perlu pemisahan tampilan.
6. **Interaksi §5E (klik kategori → daftar zona) belum diimplementasikan.** Grafik
   menampilkan angka yang terbaca, tetapi belum ada drill-down per kategori. Tidak ada
   library baru yang ditambahkan, sesuai batasan.

## 10. Acceptance criteria

- [x] Tidak ada salah label WorldPop, Dukcapil, atau titik laporan
- [x] Kontrak 17 keluaran tidak berubah (`predict_itemized_logistics_batch` utuh)
- [x] Skor MCDA tetap gerbang 3/3
- [x] Grafik benchmark menggunakan data aktual (bukan fixture/angka contoh)
- [x] Statistik dan grafik memakai populasi zona valid yang sama
- [x] Jumlah kategori sama dengan `n` (dipaku tes)
- [x] Empty state benar saat tidak ada zona valid
- [x] Semua regression tests lulus (149)
- [x] Build frontend berhasil

Butir 6 §5E (drill-down interaktif) dinyatakan **tidak dikerjakan** dan dicatat di §9.6,
bukan diklaim selesai.
