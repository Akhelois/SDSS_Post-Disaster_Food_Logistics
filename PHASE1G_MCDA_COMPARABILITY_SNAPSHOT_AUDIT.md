# PHASE 1G — MCDA Score Comparability & Data Snapshot Integrity

Tanggal: 2026-12-15
Mode: read-only audit + analisis independen + verifikasi regresi.
**Tidak ada berkas sumber yang diubah pada fase ini.**

## 1. Executive summary

| Pertanyaan | Jawaban | Bukti |
|---|---|---|
| Mengapa skor zona yang sama berubah? | Min-max **relatif terhadap pool**; zona lain menetapkan min/max | §5: `0.6667 → 0.98 → 0.15` |
| Apakah perubahan itu bug? | **Bukan** — konsekuensi matematis metode yang disetujui | §3, §5 |
| Apakah perbedaan snapshot karena perubahan kode? | **Bukan.** Karena pergeseran waktu (`elapsed_hours`) | §6: offset −0,45 jam mereproduksi snapshot lama |
| Apakah statistik benchmark konsisten? | **Ya.** n = histogram = kategori = 816 | §7 |
| Apakah benchmark reproducible? | **Tidak persis** — tidak ada snapshot beku/metadata waktu | §8 |
| Metode normalisasi mana yang stabil? | Absolut & fixed-reference stabil; min-max tidak | §4 |

## 2. File dan fungsi yang diaudit

| Berkas | Fungsi |
|---|---|
| `backend/services/logistics.py` | `calculate_priority_scores` — gerbang 3/3, `urgency_for`, min-max, rescale |
| `backend/main.py` | `_event_elapsed_hours`, `get_dashboard_data`, `_dashboard_cache` |
| `frontend/src/App.jsx` | `priorityStats`, `scoreHistogram`, `categoryCounts`, `drilldownZones` |
| `backend/integration/needs_view.py` | tidak terkait skor; diperiksa agar tidak ada regresi |

## 3. Formula normalisasi produksi saat ini

```
gerbang: hanya zona dengan 3/3 pilar (status observed|estimated) masuk pool
d_norm[i] = (log1p(count_i) − min_pool) / (max_pool − min_pool)      # 0.5 bila rentang nol
p_norm[i] = (log1p(pop_i)   − min_pool) / (max_pool − min_pool)
u_norm[i] = urgency(elapsed_hours_i)                                 # kurva Sphere 2018, absolut
raw[i]    = 1/3·d_norm + 1/3·p_norm + 1/3·u_norm
score[i]  = 0.15 + ((raw[i] − min_raw) / (max_raw − min_raw)) · 0.83  # skor = raw bila rentang nol
label     : ≥0.65 Kritis · ≥0.40 Siaga · <0.40 Waspada
```

Dua lapis min-max: **per pilar** (d, p) dan **pada skor akhir** (`raw`). Keduanya memakai
pool yang sama, sehingga skor adalah **posisi relatif di dalam pool**, bukan besaran absolut.

## 4. Hasil perbandingan metode

Pool uji: `(count,pop,elapsed)` = (80,5000,2.5), (40,3000,10), (20,1500,30), (5,400,60),
(400,20000,1.0). Bobot dan kurva urgensi identik untuk ketiga metode.

| Zona | Min-max (produksi) | Absolute (`log1p/log1p(1e5)`) | Fixed-reference |
|---|---:|---:|---:|
| c=80, e=2.5 | 0.7244 | 0.7370 | 0.9668 |
| c=40, e=10 | 0.5937 | 0.6853 | 0.9094 |
| c=20, e=30 | 0.4253 | 0.6116 | 0.8468 |
| c=5, e=60 | 0.1500 | 0.5066 | 0.7288 |
| c=400, e=1 | 0.9800 | 0.8087 | 0.9800 |
| **Zona c=80 dihitung sendiri** | **0.6667** (cabang degenerate) | **0.7370** (sama) | **0.9668** (sama) |

| Metode | Kelebihan | Kekurangan | Sensitivitas |
|---|---|---|---|
| Min-max produksi | memakai seluruh rentang; peringkat relatif jelas di dalam satu snapshot | **skor bergantung komposisi pool**; tidak sebanding antarperiode; rentang nol → cabang degenerate | **sangat tinggi** |
| Absolute (`log1p` berskala tetap) | stabil antarperiode/dataset; dapat dibandingkan | skala tetap adalah **pilihan subjektif**; nilai ekstrem menumpuk di ujung | rendah |
| Fixed-reference | stabil dan terkalibrasi ke baseline historis | **butuh baseline yang sahih**; baseline usang = bias sistematis | rendah–sedang |

**Metode produksi TIDAK diubah.** Tidak ada metode baru dipilih; keputusan butuh
persetujuan eksplisit.

## 5. Hasil uji sensitivitas skor

Zona uji tetap: `count=80, elapsed=2.5`.

| # | Kondisi | Skor A | Penyebab matematis |
|---|---|---:|---|
| 1 | Sendiri | **0.6667** | Dua lapis min-max degenerate → `raw` dipakai apa adanya (`0.5·d + 0.5·p + 1.0·u` = 0.6667) |
| 2 | Bersama zona lebih rendah (c=20,e=30) | **0.9800** | A menjadi `max_d` **dan** `max_raw` → `0.15 + 1.0·0.83` |
| 3 | Bersama zona lebih tinggi (c=400,e=1.0) | **0.1500** | A kehilangan posisi maksimum → `0.15 + 0.0·0.83` |
| 4 | Bersama zona tidak lengkap | **0.6667** | Zona tidak lengkap **tidak masuk pool** (gerbang 3/3) → tidak ada perubahan |
| 5 | Semua nilai identik | **0.6667** | Rentang nol pada kedua lapis → `raw` dipakai |
| 6 | Rentang ekstrem (`count=1e9`) | **0.1500** | A menjadi minimum relatif |
| 6b | Rentang ekstrem bawah (`count=0`) | **0.9800** | A menjadi maksimum relatif |

Zona yang sama bergerak dari **0.6667 → 0.98 → 0.15** hanya karena keanggotaan pool.
Penyebabnya: `(x − min)/(max − min)` menormalkan terhadap **pool**, bukan terhadap skala
tetap. Cabang degenerate (`max == min`) menjelaskan mengapa skenario 1, 4, dan 5 identik.

## 6. Rekonsiliasi perbedaan snapshot

| Metrik | Snapshot sebelumnya | Snapshot 1F-C | Tercatat saat audit | Selisih |
|---|---:|---:|---:|---:|
| Zona valid | 816 | 816 | **816** | 0 |
| Mean | 0.5547 | 0.5552 | 0.5551–0.5553 | ±0.0005 |
| Median | 0.5343 | 0.5349 | 0.5349–0.5351 | ±0.0006 |
| Kritis | 205 | 205 | 205–207 | 0–2 |
| Siaga | 518 | 520 | 518–520 | 0–2 |
| Waspada | 93 | 91 | 91 | 0–2 |

**Jumlah zona valid tetap 816** — tidak ada zona yang masuk/keluar, sehingga **data
keanggotaan tidak berubah**. Yang bergeser hanya komposisi kategori dan statistik.

**Penyebab: `elapsed_hours` adalah fungsi waktu nyata, bukan nilai beku.**
`main.py` menghitung `(now − event_date)` pada setiap pembentukan payload, dan
`urgency_for` menurunkan nilai kontinu dari jam tersebut:

```
+1 jam pada elapsed 30h → Δu = −0.00521
```

Rescore pool nyata dengan pergeseran waktu:

| Pergeseran | Mean | Median | Kritis | Siaga | Waspada |
|---|---:|---:|---:|---:|---:|
| +0 h (sekarang) | 0.5551 | 0.5349 | 205 | 520 | 91 |
| −0,45 h | **0.5547** | **0.5342** | **205** | **518** | **93** |
| −1 h | 0.5536 | 0.5329 | 204 | 517 | 95 |

Pada offset **−0,45 jam**, ketiga hitungan kategori **tepat** sama dengan snapshot
sebelumnya (205 / 518 / 93) dan mean/median dalam 0,0001. Artinya snapshot lama diambil
≈27 menit lebih awal daripada snapshot 1F-C, dan selisihnya **bukan** akibat perubahan
kode maupun perubahan data.

**Kesimpulan:** perbedaan disebabkan **ketidaksinkronan waktu snapshot**, bukan bug dan
bukan perubahan perhitungan. Angka tidak dapat direproduksi persis karena tidak ada
snapshot beku.

## 7. Konsistensi statistik dan kategori benchmark

Diukur pada satu payload yang sama:

| Pemeriksaan | Hasil |
|---|---|
| `priorityStats.count` | 816 |
| Total histogram (10 bin) | **816** |
| Total kategori (Kritis+Siaga+Waspada) | **816** |
| Ketiganya sama | **True** |
| Drilldown per kategori | Kritis 207, Siaga 518, Waspada 91 → total 816 |
| Mean / median / min / maks | `0.5553` / `0.5351` / `0.15` / `0.98` |
| Zona `null` dikecualikan | 7 |
| Zona `simulation` di dalam valid | 0 |

Statistik, histogram, kategori, dan drilldown berasal dari **satu array**
(`priorityStats.zones`), sehingga tidak ada jalur kedua yang bisa menyimpang.

## 8. Reproducibility dan provenance

Yang **tersedia**: pool zona (dari payload), jumlah masuk (816) dan dikecualikan (7),
versi formula (kode `calculate_priority_scores`), hasil statistik dan distribusi.

Yang **belum tersedia** (dibutuhkan untuk reproduksi penuh):

| Metadata hilang | Dampak |
|---|---|
| Timestamp pembentukan snapshot | tidak bisa membandingkan dua snapshot |
| `elapsed_hours` beku per zona | skor bergeser setiap jam |
| Hash pool (daftar `adm4_code` + nilai pilar) | tidak bisa membuktikan pool yang sama dipakai |
| Versi skema payload | tidak bisa mendeteksi payload lama |
| `generated_at` pada payload | penyebab utama selisih §6 tidak terlihat oleh pengguna |

Tidak ada sistem penyimpanan baru yang ditambahkan (sesuai guardrail). Rekomendasi
metadata dicatat di §11.

## 9. Regression test dan build results

| Perintah | Hasil |
|---|---|
| `pytest` 4 berkas MCDA/SADD (1fc, 1c, 1, 1e) | **104 passed** |
| `pytest` 14 berkas (1fc, 1fr, 1f, 1e, 1d, 1c, 1, allocation, SADD coverage/dynamic, DNN pipeline, fallback, semantic) | **255 passed** |
| `npx vite build` | **built in 584 ms** |
| Hash artefak | `5fed70321570443e` / `6dfd7c59f3156f59` — tidak berubah |

**Kegagalan:** tidak ada kegagalan baru. Kegagalan baseline yang sudah diketahui
(`test_phase2v_needs_downstream` 2 berkas jalur importer `needs_view`,
`test_phase2w_regional_identity` 26 error karena fixture `sadd_getdata5.json` hilang)
tidak dijalankan dalam set ini dan tetap tidak terkait; tidak ada test yang diubah.

## 10. Risiko dan keterbatasan

1. **Skor tidak sebanding antarperiode.** Zona yang sama bisa 0.6667/0.98/0.15 — prioritas
   *relatif dalam pool*, bukan tingkat keparahan absolut.
2. **Kategori dapat berpindah tanpa perubahan data.** Pergeseran ±1 jam mengubah
   Kritis 205→209 dan Waspada 91→89 (bukti §6). Ambang 0.65/0.40 diterapkan pada skor
   relatif, sehingga label ikut bergerak.
3. **Snapshot tidak reproducible.** Tanpa `generated_at` dan `elapsed_hours` beku, angka
   tidak dapat diaudit ulang oleh pihak ketiga.
4. **Cabang degenerate `max == min`** memberi 0.6667 untuk zona tunggal, bukan 0.75 —
   sudah benar secara matematis, tetapi tidak sebanding dengan skor zona dalam pool besar.
5. **Simulasi offline** pada §4 memakai `1e5` sebagai skala tetap; itu **pilihan
   ilustratif**, bukan kalibrasi.

## 11. Rekomendasi fase berikutnya (belum diimplementasikan)

1. **Tambahkan `generated_at` dan `pool_sha256`** pada payload dashboard/benchmark agar
   snapshot dapat diidentifikasi (perubahan payload — perlu persetujuan).
2. **Bekukan `elapsed_hours`** pada saat kejadian+snapshot, atau kirim `event_date` mentah
   dan hitung sekali di satu tempat (perubahan kontrak — perlu persetujuan).
3. **Putuskan metode skala**: tetap min-max relatif (dan dokumentasikan sebagai peringkat
   dalam periode) atau migrasi ke absolut/fixed-reference (perubahan metodologis — perlu
   persetujuan eksplisit).
4. **Tampilkan label metode** di UI: "Skor relatif terhadap N zona pada snapshot yang sama".
5. Pertimbangkan ambang kategori berbasis **peringkat** (desil) alih-alih nilai absolut,
   agar label tidak bergerak hanya karena drift waktu.

## 12. Daftar file yang berubah

**Tidak ada.** Fase ini read-only.

Entri `M` pada `git status` untuk `main.py`, `geodata.py`, `logistics.py`,
`region_allocation.py`, `region_prediction.py`, dan `App.jsx` berasal dari Phase
1C–1F-R, bukan fase ini. Tidak ada commit/push/branch change.
