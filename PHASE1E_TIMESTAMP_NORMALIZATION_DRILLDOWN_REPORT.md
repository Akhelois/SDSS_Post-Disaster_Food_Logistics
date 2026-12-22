# PHASE 1E — Timestamp Provenance, MCDA Normalization & Benchmark Drilldown

Tanggal: 2026-12-15
Mode: audit + implementasi terbatas + regression test.
Dasar: Phase 1D (`PHASE1D_POPULATION_PROVENANCE_BENCHMARK_REPORT.md`).

## 1. Temuan audit dan file yang diperiksa

File yang diperiksa: `backend/main.py`, `backend/services/geodata.py`,
`backend/services/petabencana.py`, `backend/services/logistics.py`,
`backend/integration/evidence.py`, `backend/output/sdss_result.geojson`,
`frontend/src/App.jsx`.

| # | Temuan | Bukti |
|---|---|---|
| T1 | `extract_event_date` mengembalikan `datetime.datetime.now()` bila scene_id & processed_at tidak memberi tanggal | `geodata.py:66` (sebelum perbaikan) |
| T2 | **651–655 baris BMKG ber-`event_date` tz-aware** → `now - stamp` melempar `TypeError` | uji: 651 gagal / 11575 ok |
| T3 | Exception itu ditangkap `except Exception: continue` sehingga **seluruh zona hilang**, bukan hanya waktunya | `main.py` blok pembentukan zona |
| T4 | `age_days` akan gagal bila `event_date` menjadi `None` | `geodata.py:98` |
| T5 | `processed_at` tidak pernah dipakai sebagai waktu kejadian di `main.py` | grep: 0 kemunculan |
| T6 | PetaBencana memakai `created_at` (waktu laporan warga), bukan waktu publikasi | `petabencana.py:59` |
| T7 | NASA FIRMS memakai tanggal akuisisi satelit (`date`) | `nasa_earthdata.py:137` |

## 2. Asal-usul dan validitas timestamp per sumber

| Sumber | Field | Jenis waktu | Validitas |
|---|---|---|---|
| BMKG TEWS | `event_date` dari `scene_id` (ISO atau nowcast `YYYY.MM.DD.HH.MM`) | waktu kejadian gempa | **valid**, tz-aware untuk 651 baris |
| PetaBencana | `props.created_at` | waktu laporan warga dibuat | **valid** sebagai waktu observasi |
| NASA FIRMS | `date` akuisisi | tanggal deteksi termal | **valid** (resolusi harian) |
| `processed_at` | metadata ingestion | waktu proses — **bukan** waktu kejadian | tidak dipakai sebagai event |
| `datetime.now()` | fallback lama | waktu server saat request | **direkayasa → dihapus** |

Setelah perbaikan: 655 baris BMKG dapat dihitung; 11.437 FIRMS; 134 PetaBencana;
**22 baris tanpa `event_date` tetap `None`** dan ditampilkan "Waktu tidak tersedia".

## 3. Perbandingan normalisasi dan rekomendasi

Diuji langsung pada `calculate_priority_scores` (WorldPop distub 5000).

| Kasus | Hasil |
|---|---|
| 1 zona (`count=80,t=2.5`) | `0.6667` |
| 2 zona | `0.98` / `0.15` |
| 5 zona | `0.98` … `0.15` |
| Ganti anggota (B↔C) | pemimpin tetap `0.98` |
| Nilai identik | `0.6667` keduanya |
| + zona tidak lengkap | skor zona lengkap **tidak berubah** |

**Skor tidak sebanding antar-pool.** Zona yang sama bernilai `0.6667` saat sendirian
dan `0.98` dalam pool — min-max merentangkan ke `[0.15, 0.98]` **di dalam pool**.

Alternatif yang dipertimbangkan (tidak diterapkan, butuh persetujuan):

| Alternatif | Sifat | Catatan |
|---|---|---|
| Status quo min-max per pool | relatif | peringkat antar-zona dalam satu periode, tidak stabil antarperiode |
| Normalisasi absolut (skala tetap `log1p`) | stabil antarperiode | contoh: `d_norm(count=80)=0.3817`, `count=500=0.5400` — konstan tanpa pool |
| Persentil terhadap baseline historis | semi-absolut | butuh baseline yang dapat dibuktikan |

**Rekomendasi:** laporkan skor sebagai *peringkat relatif dalam pool periode yang sama*
dan tambahkan skala absolut sebelum skor dipakai lintas periode. Metode produksi
**tidak diubah** pada fase ini.

## 4. Perubahan backend/frontend

### Backend — `main.py`
Helper `_event_elapsed_hours(event_date_value, now)`:
- `None`/kosong/tidak dapat diparse → `None`
- tz-aware → dikonversi ke `Asia/Jakarta` lalu `tz_localize(None)`
- `delta < 0` (tanggal masa depan) → `None`
- dipakai di **kedua** cabang pembentukan zona (menggantikan `(now - zone_event_date)`).

### Backend — `services/geodata.py`
- `extract_event_date`: `return datetime.datetime.now()` → `return None`
- `age_days`: `pd.to_datetime(gdf['event_date'], errors='coerce')` agar `None` tidak menggagalkan kolom.

### Frontend — `App.jsx`
- `benchmarkCategory` state + `drilldownZones` memo dari `priorityStats.zones`.
- Baris kategori menjadi `<button>` dengan `aria-pressed` dan toggle.
- Daftar drilldown: nama zona, skor 4 desimal, label, status tiga pilar.
- Kartu zona: `0` → "Baru saja terjadi", `null`/"tidak tersedia"; `'Terdata'` dihapus.
- Pilar waktu: `0` → "Baru saja terjadi (timestamp)", `null` → "Waktu kejadian tidak tersedia".
- Catatan benchmark menambah: "Skor merupakan prioritas indikatif berbasis proxy, bukan bukti kerusakan bangunan atau jumlah penduduk terdampak terverifikasi."

Tidak ada komentar kode baru yang ditambahkan (sesuai larangan §5); satu-satunya
docstring baru adalah `_event_elapsed_hours` yang menjelaskan kontrak fungsi.

## 5. Bukti interaksi category drilldown

| Aspek | Bukti di kode |
|---|---|
| Klik kategori | `onClick={() => setBenchmarkCategory(isActive ? null : cat)}` |
| Toggle nonaktif | `setBenchmarkCategory(null)` pada tombol "Tutup" |
| Populasi sama dengan statistik | `(priorityStats.zones \|\| []).filter(z => z.priority_label === benchmarkCategory)` |
| Isi baris | nama (`z.desa \|\| 'Wilayah Teridentifikasi'`), skor (`toFixed(4)`), `z.priority_label`, `statusOf('kerusakan_fisik'/…)` |
| Empty state | `Tidak ada zona pada kategori ini.` + `Tidak tersedia — belum ada zona dengan 3/3 pilar.` |
| Data dummy | tidak ada (`rg` nol untuk `DUMMY`/`sampleZones`/`benchmarkDemo`) |

## 6. Regression test dan hasil build aktual

| Perintah | Hasil |
|---|---|
| `pytest tests/test_phase1e_timestamp_benchmark.py` | **28 passed** |
| `pytest` 10 file (1e, 1d, 1c, 1, allocation, SADD coverage, dynamic DNN, fallback, semantic integrity, SADD dynamic) | **177 passed** |
| `npx vite build` | **built in 587 ms** |
| `npx eslint src/App.jsx` | 8 problems (5 error) — **baseline HEAD identik** |

Cakupan tes 1E: tz-aware UTC/Jakarta, naive, `null`, string kosong, string rusak,
tanggal masa depan, `elapsed=0` vs `None`, tidak ada `now()` di geodata, `processed_at`
tidak dipakai, perbandingan normalisasi (1/2/5 zona, identik, ganti anggota, zona tidak
lengkap), drilldown memakai populasi sama, empty state, larangan data dummy, tampilan
waktu, dan disclaimer prioritas indikatif.

Kegagalan pra-ada di luar cakupan: `test_phase2v_needs_downstream` (2, importer
`needs_view`), `test_phase2w_regional_identity` (26, fixture `sadd_getdata5.json` hilang).

## 7. Keterbatasan yang masih tersisa

1. **Normalisasi tetap relatif** — skor tidak stabil antarperiode/antar-dataset. Butuh
   keputusan metodologis (§3).
2. **22 baris tanpa `event_date`** tetap tidak dapat diskor; itu perilaku benar, bukan bug.
3. **`elapsed_hours` dihitung terpisah per zona dari `event_date.min()`**, sehingga satu
   desa dengan beberapa laporan memakai laporan paling awal. Belum diuji apakah itu
   memang kejadian yang sama.
4. **Timezone:** stamp naive diasumsikan sudah waktu lokal Jakarta. Bila sumber naive
   sebenarnya UTC, selisih 7 jam tidak terdeteksi.
5. **Payload cache lama** tetap menampilkan "Tidak tersedia" hingga dibuat ulang.
6. **Drilldown hanya per kategori**, belum per bin histogram (permintaan §4 hanya
   menyebut distribusi skor/kategori).

## 8. Daftar file yang berubah

| File | Perubahan |
|---|---|
| `backend/main.py` | helper `_event_elapsed_hours`; dipakai di 2 cabang pembentukan zona |
| `backend/services/geodata.py` | `now()` → `None`; `age_days` null-safe |
| `frontend/src/App.jsx` | state/memo drilldown; kategori clickable; daftar zona; tampilan waktu; disclaimer |
| `backend/tests/test_phase1e_timestamp_benchmark.py` | **baru** — 28 tes |

`backend/services/logistics.py` tercatat di `git diff` karena perubahan Phase 1C/D,
bukan perubahan baru di fase ini.

Guardrail: sha256 artefak `5fed70321570443e` / `6dfd7c59f3156f59` **tidak berubah**;
tidak ada `*.keras`, `fact_*`, atau `integration_store` di `git status`; bobot 1/3 dan
formula `0.15 + ... * 0.83` dipaku tes; 17 keluaran logistik tidak disentuh; tanpa
retraining/commit/push.

## 9. Acceptance criteria

- [x] Timestamp tidak direkayasa — `now()` dihapus, `processed_at` bukan waktu kejadian
- [x] Nilai nol tidak disamakan dengan data hilang — `0` → "Baru saja terjadi", `None` → "Waktu tidak tersedia"
- [x] Normalisasi tidak diubah tanpa persetujuan — hanya dilaporkan, dengan alternatif
- [x] Benchmark drilldown hanya memakai zona valid 3/3
