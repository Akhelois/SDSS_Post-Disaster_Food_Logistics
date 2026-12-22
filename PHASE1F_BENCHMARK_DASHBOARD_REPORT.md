# PHASE 1F — Benchmark MCDA Dashboard Tab (Frontend Only)

Tanggal: 2026-12-15
Mode: audit singkat + implementasi frontend + regression test.
Ruang lingkup: **hanya `frontend/src/App.jsx`**.

## 1. Struktur tab sebelum dan sesudah

| | Sebelum | Sesudah |
|---|---|---|
| 1 | Peta Operasi Spasial (`activeNav='peta'`) | sama |
| 2 | Matriks Komoditas (`'prediksi'`) | sama |
| 3 | Audit Model (`'model'`) | sama |
| 4 | — | **Benchmark MCDA (`'benchmark'`)** |

Tab lama tidak dihapus: `activeNav === 'peta'`, `'prediksi'`, `'model'` masih utuh
(dipaku `TabStructureTest.test_existing_tabs_still_render`).

## 2. Komponen yang digunakan kembali

Tidak ada perhitungan baru, tidak ada state baru untuk data, tidak ada fetching.

| Yang dipakai ulang | Asal |
|---|---|
| `priorityStats` (count/mean/median/max/stdDev/min + `zones`) | Phase 1C–1D, satu memo |
| `scoreHistogram` (10 bin tetap) | Phase 1D |
| `categoryCounts` (Kritis/Siaga/Waspada) | Phase 1D |
| `benchmarkCategory` + `drilldownZones` | Phase 1E |
| `bar-track` / `bar-fill`, `panel-box`, `detail-header-card` | CSS dashboard yang sudah ada |

## 3. Visualisasi yang ditambahkan

**A. Ringkasan statistik** — 4 kartu: `Zona valid` (n), `Rerata skor`, `Median skor`,
`Skor tertinggi`. Grid `repeat(auto-fit, minmax(120px,1fr))`.

**B. Histogram** — 10 interval tetap `0.0–0.1 … 0.9–1.0`, label sumbu eksplisit
("Distribusi Skor MCDA · 10 interval 0.0–1.0 · jumlah zona"), batang CSS + angka per bin.

**C. Distribusi kategori** — 3 batang `<button>` (Kritis/Siaga/Waspada) dengan
`aria-pressed` dan tooltip berisi jumlah zona.

**D. Drilldown** — daftar zona: nama, skor 4 desimal, label kategori, status tiga pilar
(`kerusakan_fisik`, `demografi_terdampak`, `waktu_kritis`), dengan tombol **Tutup**.
Kontainer `maxHeight: 240px` + `overflowY: 'auto'`.

**E. Informasi kualitas data** — `n` zona masuk benchmark, jumlah zona tidak memenuhi
3/3 pilar, empty state, dan disclaimer "prioritas indikatif berbasis proxy, bukan bukti
kerusakan bangunan atau jumlah penduduk terdampak terverifikasi".

**Duplikasi dihapus:** kartu benchmark yang sebelumnya ada di sidebar tab *Statistik*
(151 baris) dihapus agar visualisasi tidak dirender dua kali. Sidebar Statistik tetap
menampilkan "Sebaran Bencana per Provinsi" dan statistik bencana.

## 4. Strategi optimasi performa

| Persyaratan | Implementasi |
|---|---|
| Library yang ada saja | CSS `bar-track`/`bar-fill`; tidak ada dependency baru |
| SVG/CSS sederhana | div + lebar persentase |
| Tanpa canvas/blur/3D | tidak ada |
| Tanpa polling/request baru | dibuktikan `git diff` 0 `axios.`/`fetch(` baru |
| Tidak reload saat pindah tab | tab hanya membaca memo yang sudah ada |
| `useMemo` untuk kalkulasi | `priorityStats`, `scoreHistogram`, `categoryCounts`, `drilldownZones` |
| Render hanya saat tab aktif | `{activeNav === 'benchmark' && (...)}` — konten tidak dimount saat tab lain |
| Tanpa listener/timer global | dibuktikan `DrilldownTest`/`ReuseTest` |
| Render ulang minimal saat pilih kategori | hanya state `benchmarkCategory` berubah; memo lain tidak dihitung ulang (dependensi tidak berubah) |
| Batas tinggi drilldown | `maxHeight: 240px`, `overflowY: 'auto'` |
| Tanpa duplikasi data besar ke state | `drilldownZones` adalah turunan memo, bukan salinan state |
| Navigasi tetap responsif | grid `auto-fit`, lebar `minmax`, `overflowWrap: 'anywhere'` |

## 5. Hasil regression test dan build aktual

| Perintah | Hasil |
|---|---|
| `pytest tests/test_phase1f_benchmark_tab.py` | **24 passed** |
| `pytest` 12 file (1f, 1e, 1d, 1c, 1, allocation, SADD coverage, dynamic DNN, fallback, semantic integrity, SADD dynamic) | **201 passed** |
| `npx vite build` | **built in 575 ms** |
| `npx eslint src/App.jsx` | 8 problems (5 error) — **identik baseline HEAD** |

Cakupan tes 1F: urutan 4 tab, tab lama utuh, `setActiveNav('benchmark')`, reuse memo,
nol `axios`/`fetch`/`useState`/`useEffect`/`addEventListener`/`setInterval`/`setTimeout`
di dalam view, 10 bin histogram, label sumbu, batang kategori clickable, isi drilldown,
tombol tutup, batas tinggi, empty state, informasi kualitas data, larangan data dummy,
dan tidak ada duplikasi blok benchmark.

Tiga tes Phase 1D/1E disesuaikan karena teks kartu pindah dari sidebar ke tab
(`priorityStats.min` tidak lagi ditampilkan, label empty state berubah imbuhan
"pada dataset ini") — penyesuaian teks, bukan pelonggaran cakupan.

## 6. Perbandingan request/API dan perilaku loading

| Aspek | Sebelum | Sesudah |
|---|---|---|
| `axios.get` di App.jsx | 1 (saat mount) | **1 — tidak bertambah** |
| `fetch(` | 0 | **0** |
| Request saat membuka tab | tidak ada | **tidak ada** |
| `useEffect` | jumlah tetap | **tidak bertambah** |
| Pemuatan model saat buka tab | tidak ada | **tidak ada** |
| State data besar baru | — | **tidak ada** |
| Payload `/api` yang dibaca | sama | **sama** |

Tab Benchmark tidak memicu loading skeleton, tidak menyentuh `EmergencyLoadingScreen`,
dan tidak mengubah `data/map_data/red_zones` yang sudah dimuat.

## 7. Daftar file yang berubah

| File | Perubahan |
|---|---|
| `frontend/src/App.jsx` | nav button ke-4; blok tab `benchmark`; hapus kartu benchmark duplikat di sidebar Statistik |
| `backend/tests/test_phase1f_benchmark_tab.py` | **baru** — 24 tes |
| `backend/tests/test_phase1d_provenance_benchmark.py` | 2 assertion disesuaikan ke teks tab |
| `backend/tests/test_phase1e_timestamp_benchmark.py` | 1 assertion disesuaikan ke teks tab |

`backend/services/*` dan `backend/main.py` tercatat di `git diff` total karena Phase
1B–1E, **bukan** perubahan fase ini. Pada Phase 1F tidak ada file backend yang disentuh.

## 8. Konfirmasi guardrail

| Guardrail | Bukti |
|---|---|
| Model/artefak | sha256 `5fed70321570443e` / `6dfd7c59f3156f59` tidak berubah; `git status` nol `*.keras` |
| Bobot & formula MCDA | `logistics.py` tidak disentuh pada fase ini; tes guardrail 1C tetap lulus |
| Normalisasi | tidak diubah |
| Data sumber / `fact_*` | nol perubahan |
| Timestamp provenance | `main.py`/`geodata.py` tidak disentuh pada fase ini |
| SADD/DNN/prediksi/alokasi | tidak disentuh; tes SADD & allocation 78 lulus |
| Katalog komoditas dinamis | tidak disentuh |
| API/backend untuk visualisasi | tidak ada perubahan backend |
| Data dummy/skor sintetis | tidak ada (`rg` nol) |
| Tab lama | utuh dan teruji |
| Komentar kode baru | tidak ada komentar yang ditambahkan di blok baru |
| Commit/push | tidak dilakukan |

## 9. Acceptance criteria

- [x] Tab Benchmark MCDA tersedia tepat setelah Audit Model
- [x] Visualisasi memakai data aktual dari memo yang ada
- [x] Interaksi drilldown berfungsi (klik kategori, daftar zona, tombol tutup)
- [x] Tab tetap ringan (tanpa request/listener/timer/dependency baru)
- [x] Tidak ada perubahan perhitungan atau pipeline operasional SDSS
