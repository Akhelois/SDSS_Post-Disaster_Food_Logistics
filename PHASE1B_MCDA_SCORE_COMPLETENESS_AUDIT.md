# PHASE 1B — MCDA Score Completeness & Validity Audit

Tanggal: 2026-12-15
Mode: READ-ONLY AUDIT. Tidak ada kode, model, data, bobot, formula, konfigurasi, atau
artefak yang diubah. Tidak ada commit/push.

Dasar: `PHASE1_MCDA_SEMANTIC_CORRECTION_REPORT.md`, `SADD_CATALOG_MCDA_REGRESSION_AUDIT.md`.

## 0. Verdict

**Skor MCDA backend TIDAK valid ketika satu atau lebih pilar tidak tersedia.** Formula
tidak pernah menolak input yang hilang: nilai absen diganti `0` untuk kerusakan dan `1.0`
(tertinggi) untuk waktu, lalu tetap dinormalisasi dan dijumlahkan dengan bobot 1/3.

Tiga cacat terbukti:

| # | Cacat | Bukti terukur |
|---|---|---|
| C1 | Kerusakan hilang → `0` (nilai terburuk), bukan *unavailable* | `count = z.get('count', 0)` (`logistics.py:94`) |
| C2 | Waktu hilang → `urgency = 1.0` = **prioritas tertinggi** | `elapsed = z.get('elapsed_hours', 0)`; `if elapsed <= 0: urgency = 1.0` (`:110-112`) |
| C3 | Zona tidak lengkap **menggeser min-max seluruh wilayah** | zona A naik `0.75 → 0.98` hanya karena satu zona lain tanpa data masuk pool (lihat §2, N2) |

Ambang `< 2` pada `main.py:343` menyaring zona tanpa laporan *dan* tanpa BMKG/PetaBencana,
sehingga di produksi `count` tidak pernah absen — tetapi cacat C2 dan C3 **aktif hari ini**.

## 1. Bukti fungsi backend

`backend/services/logistics.py` — `calculate_priority_scores(zones)`:

| Baris | Peran |
|---|---|
| 94 | `count = z.get('count', 0)` — absen → 0 |
| 96-106 | `wp_pop` → `population = min(wp_pop, capped_max)`; jika tidak ada → `affected_est = max(count*4, 4)` |
| 110-112 | `elapsed = z.get('elapsed_hours', 0)`; `elapsed <= 0` → `urgency = 1.0` |
| 129-133 | min-max normalisasi **lintas seluruh `zones` yang diberikan** |
| 138-141 | `(W_DENSITY*d_norm + W_POPULATION*p_norm + W_URGENCY*urgency)` |
| 152-156 | rescale `0.15 + normalized * 0.83` (plafon **0.98**); jika `max_s == min_s` → `0.75` |
| 179-200 | `priority_pillars_provenance` (ditambahkan Phase 1) |

Tidak ada satu pun jalur yang memeriksa kelengkapan sebelum menjumlahkan.

## 2. Matriks delapan skenario

Dijalankan langsung pada `calculate_priority_scores` dengan populasi WorldPop di-stub
`None` agar pilar demografi jatuh ke estimasi. Kedelapan skenario **tidak ada yang
menghasilkan penolakan** (`null`/`unavailable`).

| # | Skenario | `dmg` | `pop` | `time` | skor | label |
|---|---|---:|---:|---:|---:|---|
| S1 | Ketiga pilar tersedia | 0.5000 | 0.5000 | 1.0000 | 0.7500 | Kritis |
| S2 | Kerusakan tidak tersedia | 0.5000 | 0.5000 | 1.0000 | 0.7500 | Kritis |
| S3 | Demografi tidak tersedia (lookup `None`) | 0.5000 | 0.5000 | 1.0000 | 0.7500 | Kritis |
| S4 | Waktu tidak tersedia | 0.5000 | 0.5000 | 1.0000 | 0.7500 | Kritis |
| S5 | Dua pilar tidak tersedia | 0.5000 | 0.5000 | 1.0000 | 0.7500 | Kritis |
| S6 | Semua pilar tidak tersedia | 0.5000 | 0.5000 | 1.0000 | 0.7500 | Kritis |
| S7 | `sim_count=80` dengan `count=3` | 0.7500\* | 0.7500\* | 1.0000 | 0.7500 | Kritis |
| S8 | `count=0` vs `count` absen | 0.5000 | 0.5000 | 1.0000 | 0.7500 | Kritis |

\* S7 dijalankan zona tunggal; nilai `dmg`/`pop` 0.5 berasal dari cabang degenerate
`max_s == min_s`, bukan dari simulasi. **Simulasi tidak masuk skor** — dibuktikan
terpisah di M4.

**S1–S6 identik karena cabang degenerate.** Dengan satu zona, `max_s == min_s` selalu
benar, sehingga `scaled_score = 0.75` (baris 156) dan `d_norm`/`p_norm` = 0.5
(baris 132-133). Itu **bukan** bukti formula aman — hanya tanda bahwa satu zona tidak
bisa dinormalisasi. Perilaku sebenarnya terlihat pada uji multi-zona di bawah.

### 2.1 Uji multi-zona (perilaku nyata)

| # | Setup | Hasil |
|---|---|---|
| M1 | `A(count=80,t=2.5)`, `B(count absen,t=10)`, `C(count=0,t=60)` | A **0.9800 Kritis**; B 0.2558 Waspada; C 0.1500 Waspada |
| M2 | `A(count=80,t=2.5)`, `B(count=40, t absen)` | A **0.9800**; B **0.1500 Waspada** |
| M3 | `A(count=80,t=2.5)`, `B(semua absen)` | A **0.9800**; B **0.1500 Waspada** |
| M4 | `A(count=3,sim=80,t=2.5)`, `B(count=80,t=2.5)` | B **0.9800 Kritis**; A **0.1500 Waspada** |

M1–M3: plafon 0.98 tercapai hanya karena satu zona memiliki `count` maksimum **dan**
waktu minimum secara bersamaan. M2 membuktikan C2: zona **tanpa** `elapsed_hours`
mendapat `waktu_kritis = 1.0000` (tertinggi) tetapi skor **terendah** 0.1500 — pilar
waktu memberi nilai terbaik pada data yang tidak ada, lalu ditekan oleh pilar lain
yang juga 0.

M4 membuktikan **simulasi tidak dipakai**: A (`count=3`, `sim_count=80`) dihitung
seperti `count=3` (terendah), bukan seperti `count=80`.

### 2.2 N2 — kontaminasi min-max (bukti C3)

| Kondisi | Skor zona A (`count=50`, `t=10`) |
|---|---|
| Baseline: dua zona lengkap identik | **0.7500** |
| Satu zona lain tanpa `count` ikut masuk pool | **0.9800** |

Zona A tidak berubah sedikit pun, tetapi skornya naik **+0.23** hanya karena satu
zona tanpa data masuk sebagai nilai minimum 0. Skor bersifat **relatif terhadap pool**,
bukan absolut.

## 3. Audit normalisasi dan benchmark

| Pertanyaan | Jawaban (terbukti) |
|---|---|
| Normalisasi seluruh wilayah atau subset? | **Seluruh array `zones` yang diberikan ke fungsi**, termasuk zona input tidak lengkap |
| Min-max berubah bila sebagian wilayah tanpa data? | **Ya** — lihat N2: 0.75 → 0.98 |
| Rata-rata nasional mencakup zona tidak lengkap? | **Ya.** `priorityStats` (`App.jsx:668-681`) menghitung mean/std dari **semua** `redZones`, termasuk yang pilarnya kosong |
| Perbandingan memakai jumlah pilar sama? | **Tidak.** Tidak ada penanda jumlah pilar tersedia; zona 3-pilar dan 1-pilar dibandingkan setara |
| Skor 0.96 bisa muncul saat satu pilar tidak tersedia? | **Ya, bahkan 0.98.** Plafon backend 0.98 (S/M2–M3); 0.96 adalah plafon frontend lama yang sudah dihapus Phase 1 |
| Label Kritis konsisten dengan skor? | **Ambang konsisten** (`>=0.65` Kritis, `>=0.40` Siaga, else Waspada), tetapi **salah bila input kosong** — label mengklaim 3 pilar padahal 1–3 pilar tidak ada |

### 3.1 Dua degradasi yang tersembunyi

1. **`elapsed <= 0` → `urgency = 1.0`** (baris 112). `elapsed = 0` (absen) dan `elapsed = 0`
   (kejadian baru) menghasilkan perlakuan identik: prioritas tertinggi. Tidak ada cara
   membedakan "baru terjadi" dari "waktu tidak diketahui".
2. **`affected_est = max(count * 4, AVG_KK_SIZE)`** (baris 99). Dengan `count = 0` dan
   tanpa WorldPop, populasi menjadi **4** (bukan 0, bukan *unavailable*), dan
   `pop_source = 'Estimasi KK'`. Terbukti: `pop0 → population=4`.

### 3.2 Data produksi nyata (`backend/api_resp.json`, 23 zona)

| Field | Status |
|---|---|
| `count` None | 0 (disaring ambang `< 2` di `main.py:343`) |
| `count == 0` | 0 |
| `elapsed_hours` None | **23 dari 23** |
| `population` None | 0 |
| `pop_source` None | **23 dari 23** |
| `priority_pillars_provenance` | **0 dari 23** (payload lama, sebelum Phase 1) |
| `priority_pillars` | **0 dari 23** |
| Skor | min 0.0, max 0.9338, mean 0.2858 |

**23 dari 23 zona tidak punya `elapsed_hours`.** Menurut C2 setiap zona mendapat
`urgency = 1.0` — pilar waktu **seragam maksimum untuk seluruh Indonesia**, sehingga
pilar itu tidak membedakan apa pun (variannya nol) dan hanya menambah konstanta 1/3.
Skor efektifnya = `0.15 + 0.83 * normalized( (d_norm + p_norm + 1.0) / 3 )`.

Label pada payload: `Rendah` 16, `Kritis` 4, `Tinggi` 1, `Sedang` 2 — **kosakata label
berbeda** dari backend (`Kritis`/`Siaga`/`Waspada`), menandakan payload berasal dari
versi skoring yang lebih lama.

## 4. Audit kasus nyata (empat desa)

Sumber: `build_allocation` (backend, setelah Phase 1) + zona MCDA dari payload.

| Kasus | ADM4 | 3 pilar | Provenance | Skor backend | Klasifikasi |
|---|---|---|---|---|---|
| Desa Baru | `ID8204020015` | `no_records`; fallback provinsi `ID82`, 214 baris | `damage=null`, `affected_kk=null`, `population=null`, `dukcapil=unavailable` | **tidak ada** (tidak masuk peta MCDA) | **Tidak tersedia** |
| Ber-SADD ADM4 | `ID1102011004` | 107 baris, 107 prediksi tersedia | `damage=null`, `affected_kk=null`, `population=439.2` (WorldPop) | tidak diskor di payload | — |
| Ber-Dukcapil | `ID3201010001` | `no_records`; fallback `ID32` 214 baris | `dukcapil=published`, `damage=null`, `population=null` | tidak diskor | — |
| Tanpa kerusakan terverifikasi | `ID7104030001` | 107 baris | `damage=null` (`fact_impact` kosong), `population=4586.73` | tidak diskor | — |

**Catatan penting:** keempat desa **tidak muncul** di `red_zones` MCDA. MCDA hanya
memuat zona yang punya titik laporan BMKG/PetaBencana (`main.py:343`), sedangkan katalog
SADD dan pilar provenance hidup di `/allocation`. Kedua jalur **tidak berbagi** satu
record — ini sumber utama inkonsistensi interpretasi: "skor tidak tersedia" untuk Desa
Baru bukan karena backend menolak, melainkan karena ia tidak pernah masuk pool skor.

Zona MCDA nyata (contoh, dari payload terakhir):

| Desa | `count` | `elapsed` | `pop` | `pop_src` | Skor | Label |
|---|---:|---|---:|---|---:|---|
| Aniungan | 2 | `None` | 8 | `None` | 0.9338 | Kritis |
| Sebabi | 2 | `None` | 8 | `None` | 0.9038 | Kritis |
| Mekar Sari Mukti | 2 | `None` | 8 | `None` | 0.7952 | Kritis |

Ketiganya: `count=2`, `elapsed_hours=None`, `pop=8` (= 2×4 estimasi). Skor "Kritis"
0.93 dibangun dari 2 titik laporan dan waktu yang tidak diketahui.

## 5. Daftar zona dengan input tidak lengkap

| Kategori | Jumlah | Bukti |
|---|---:|---|
| `elapsed_hours` absen | 23/23 (100%) | `api_resp.json` |
| `pop_source` absen | 23/23 | idem |
| `priority_pillars` / provenance absen | 23/23 | payload pra-Phase 1 |
| `count` absen / nol | 0/23 | disaring `main.py:343` |
| Desa ber-SADD tanpa `damage`/`affected_kk` | 4/4 kasus uji | `build_allocation` |

## 6. Root cause

1. **RC1 — Tidak ada gerbang kelengkapan.** `calculate_priority_scores` menerima apa pun
   dan mengisi default (`0` untuk kerusakan, `1.0` untuk waktu) tanpa menandai
   `unavailable`. Pilar tidak pernah bisa "tidak tersedia".
2. **RC2 — Absen disamakan dengan nilai ekstrem.** `elapsed=0` (absen) ≡ `elapsed=0`
   (baru) → `urgency=1.0`; `count` absen ≡ `count=0` → `d_norm` minimum.
3. **RC3 — Normalisasi relatif tanpa kontrol komposisi.** Min-max memakai pool apa adanya,
   sehingga zona tidak lengkap menggeser skor zona lengkap (N2: +0.23).
4. **RC4 — Benchmark nasional tidak memfilter.** Mean/std dihitung di semua zona, termasuk
   yang pilarnya kosong, lalu ditampilkan sebagai "Rata-rata Nasional".
5. **RC5 — Dua jalur data terpisah.** MCDA (`main.py`) dan katalog SADD/provenance
   (`region_allocation`) tidak berbagi record; desa tanpa titik laporan tidak punya skor
   sama sekali, desa dengan 2 titik laporan mendapat "Kritis".

## 7. Risiko interpretasi

| Risiko | Dampak |
|---|---|
| `waktu_kritis = 1.0` untuk 100% zona | Pilar waktu tidak informatif; skor tampak "3 pilar" padahal efektif 2 |
| 2 titik laporan → "Kritis" 0.93 | Prioritas tertinggi diberikan pada bukti paling tipis |
| Zona tanpa data menurunkan skor zona lain | Peringkat antarwilayah tidak stabil saat kumpulan zona berubah |
| "Rata-rata Nasional" menyertakan zona kosong | Benchmark menyesatkan; pembanding tidak sebanding |
| `population = 4` saat `count=0` | Pilar demografi mengarang nilai minimum, bukan menyatakan ketiadaan |
| Label `Rendah`/`Tinggi`/`Sedang` di payload | Kosakata berbeda dari backend → pemetaan ambang tidak konsisten |

## 8. Rekomendasi (belum diterapkan)

1. **Gerbang kelengkapan** — setiap pilar mengembalikan `{value, status}` dengan status
   `observed|estimated|simulation|unavailable`; skor hanya dihitung bila ambang minimum
   pilar tersedia terpenuhi (mis. ≥2 pilar `observed|estimated`), selain itu `null`.
2. **Hentikan default diam-diam** — `elapsed_hours` absen tidak boleh menjadi `1.0`;
   `count` absen tidak boleh menjadi `0`; `population` tidak boleh menjadi `4`.
3. **Normalisasi dengan kontrol komposisi** — hitung min-max pada subset zona lengkap,
   atau gunakan normalisasi absolut yang tidak bergantung pool.
4. **Benchmark terfilter** — mean/std hanya dari zona dengan himpunan pilar yang sama;
   tampilkan `n` dan komposisi pilar di samping "Rata-rata Nasional".
5. **Satu jalur record** — satukan zona MCDA dengan `adm4` dari katalog SADD agar
   provenance pilar dan skor merujuk record yang sama.
6. **Selaraskan kosakata label** — satu set `Kritis|Siaga|Waspada` di backend dan payload.
7. **Tampilkan jumlah pilar tersedia** di setiap kartu/baris (mis. `3/3`, `1/3`).

## 9. Verifikasi yang dijalankan

| Uji | Hasil |
|---|---|
| 8 skenario pilar (S1–S8) | semua menghasilkan skor; **tidak ada** yang menolak |
| 4 uji multi-zona (M1–M4) | M2: waktu absen → `urgency=1.0` tapi skor 0.1500; M4: simulasi **tidak** dipakai |
| Kontaminasi min-max (N2) | zona A `0.7500 → 0.9800` akibat zona tidak lengkap |
| Populasi `count=0` tanpa WorldPop | `population = 4`, `pop_source = 'Estimasi KK'` |
| Payload produksi 23 zona | `elapsed_hours` absen 23/23; provenance 0/23 |
| Kasus 4 desa | `damage=null` di semua; Desa Baru tidak masuk pool skor |

Guardrail dipatuhi: bobot 1/3, formula `0.15+0.83`, model/artefak, data sumber, dan
fallback SADD tidak diubah; tidak ada retraining; tidak ada commit/push.
