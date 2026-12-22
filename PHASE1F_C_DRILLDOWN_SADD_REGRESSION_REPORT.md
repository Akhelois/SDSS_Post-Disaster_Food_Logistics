# PHASE 1F-C — Drilldown & SADD Regression Verification

Tanggal: 2026-12-15
Mode: audit + verifikasi + regression test. **Tidak ada kode sumber yang diubah.**

## 1. Baseline dan file yang diperiksa

Baseline perilaku setelah recovery Phase 1F-R (endpoint `/` pulih, 823 zona
ber-`adm4_code`).

| File | Diperiksa untuk |
|---|---|
| `frontend/src/App.jsx` | tab Benchmark, filter valid, `drilldownZones`, `categoryCounts`, nav 4 tab |
| `frontend/src/components/DetailAlokasi.jsx` | tampilan baris ADM4, fallback induk, pesan kosong |
| `backend/integration/needs_view.py` | `village_needs`, `fallback_for`, `index_by_level` |
| `backend/integration/region_hierarchy.py` | `fallback_chain`, urutan desa→kecamatan→kabupaten→provinsi |
| `backend/services/allocation_api.py` | kontrak `/api/allocation/{admin_code}` |
| `backend/services/logistics.py` | gerbang 3/3 (tidak diubah) |

## 2. Hasil uji drilldown ketiga kategori

Data aktual dari `GET /` (823 zona), difilter persis seperti frontend
(`available_pillars.length === 3`, skor finite, label valid, bukan simulation):

| Kategori | n | Zona teratas | Skor teratas | Pilar |
|---|---:|---|---:|---:|
| Kritis | **205** | Cipageran | 0.9800 | 3/3 |
| Siaga | **518** | Kandrakai | 0.6491 | 3/3 |
| Waspada | **93** | Para Lando | 0.3999 | 3/3 |
| **Total** | **816** | — | — | — |

Bukti konsistensi:

- `205 + 518 + 93 = 816` = `priorityStats.count` = jumlah bin histogram.
- 7 zona `Tidak tersedia` (skor `null`, `completeness_ratio = 0.6667`) **tidak** masuk
  daftar mana pun, dan **tidak** diperlakukan sebagai 0.
- 0 zona ber-`prediction_source === 'simulation'` di dalam populasi valid.
- Drilldown diurutkan menurun berdasarkan skor; baris menampilkan nama, skor 4 desimal,
  label kategori, dan status tiga pilar.
- Tombol Tutup dan toggle (`setBenchmarkCategory(isActive ? null : cat)`) berfungsi;
  berpindah kategori mengganti daftar karena filter memakai `benchmarkCategory`.

**Kesimpulan: drilldown sudah berfungsi. Tidak ada perubahan diperlukan.**

## 3. Hasil uji tiga skenario SADD

### A. Desa dengan data ADM4 — `ID6404010001`

| Aspek | Hasil |
|---|---|
| Status | `published` |
| Baris | **107** (katalog lengkap) |
| Fallback | `None` — data ADM4 tidak tertimpa induk |
| Baris bernilai nol | **102** dipertahankan sebagai nol |

### B. Desa tanpa data ADM4 tetapi punya induk

Fallback berjenjang terbukti, bukan langsung ke provinsi:

| Kode uji | Level fallback | Origin | Baris |
|---|---|---|---:|
| `ID1103040003` | **kecamatan** | `ID1103040` | 214 |
| `ID3301110001` | **kecamatan** | `ID3301110` | 214 |
| `ID7104030002` | **kecamatan** | `ID7104030` | 214 |
| `ID1103020002` | **kabupaten** | `ID1103` | 214 |
| `ID3277030004` | **provinsi** | `ID32` | 214 |
| `ID1212230006` | **provinsi** | `ID12` | 214 |

Setiap baris fallback membawa `admin_code` = kode induk, bukan kode desa.

### C. Kategori parsial — `ID7201030007`

| Aspek | Hasil |
|---|---|
| Status | `published` |
| Baris | **1** (katalog sebagian) |
| Item | `air_minum` |
| Katalog seluruh dataset | 71 item |
| Item yang tidak ada di desa ini | 70 |

Ketiadaan 70 kategori **tidak** menghilangkan kategori yang ada, dan tidak ada kategori
kosong yang dikarang untuk mengisi tampilan.

## 4. Bukti provenance dan fallback

- Fallback memakai `fallback_chain` desa→kecamatan→kabupaten→provinsi dan berhenti di
  **level pertama yang benar-benar punya baris**; level yang kosong dilewati, tidak
  dibuat.
- `attributed_to` selalu kode induk; `requested_code` tetap kode desa. UI menampilkan
  `Data SADD {fbLevelLabel} — {fbOrigin} ({attributed_to})` + keterangan `baris induk`.
- Pesan "katalog SADD untuk desa itu belum dipublikasikan" hanya dirender di cabang
  `if (!adm4 && !data)` — yaitu saat kode desa belum diketahui, **bukan** saat fallback
  tersedia. Bila `data.status !== 'published'` tetapi `fallback.items` terisi, panel
  merender tabel induk.
- Tidak ada nilai induk yang disalin menjadi `items` desa: pada respons fallback,
  `items` desa tetap kosong dan baris induk hanya ada di `fallback.items`.

## 5. Penyebab regresi jika ditemukan

**Tidak ada regresi baru pada kedua fitur.** Keduanya sudah benar setelah Phase 1F-R.
Gejala yang dilaporkan pada Phase 1F-R berasal dari satu crash agregasi `dashboard`
(`estimated_impacts` menjumlahkan `population=None`) yang sudah diperbaiki; tidak ada
sisa kerusakan pada drilldown maupun SADD.

## 6. Perbaikan minimal yang dilakukan

**Tidak ada perubahan kode sumber.** Yang ditambahkan hanya berkas tes:
`backend/tests/test_phase1fc_drilldown_sadd.py`.

## 7. Hasil regression test dan build aktual

| Perintah | Hasil |
|---|---|
| `pytest tests/test_phase1fc_drilldown_sadd.py` | **31 passed** (8,08 s) |
| `pytest` 14 file (1fc, 1fr, 1f, 1e, 1d, 1c, 1, allocation, SADD coverage/dynamic, DNN pipeline, fallback, semantic) | **255 passed** |
| `npx vite build` | **built in 523 ms** |
| `npx eslint src/App.jsx` | 8 problems (5 error) — baseline HEAD identik |

Cakupan tes 1FC:

**Benchmark** — tiga kategori membuka/menutup, zona per kategori, jumlah kategori = n,
hanya 3/3 pilar, `null` tidak dianggap nol, zona parsial & simulation dikecualikan,
empty state per kategori, urutan menurun, baris memuat nama/skor/status pilar, tanpa
request atau state baru di view.

**SADD** — katalog published, baris ADM4 menang atas induk, fallback kecamatan /
kabupaten / provinsi terbukti pada katalog nyata, level kosong dilewati, `attributed_to`
≠ kode desa, kategori parsial mempertahankan item yang ada, nilai nol bertahan,
pesan kosong hanya setelah fetch, tanpa angka sintetis.

## 8. Daftar file yang berubah

| File | Perubahan |
|---|---|
| `backend/tests/test_phase1fc_drilldown_sadd.py` | **baru** — 31 tes |

Tidak ada berkas sumber (backend maupun frontend) yang diubah pada fase ini.
Entri `M` pada `git status` untuk `main.py`, `logistics.py`,
`region_allocation.py`, `region_prediction.py`, dan `App.jsx` berasal dari Phase
1C–1F-R, bukan fase ini.

## 9. Konfirmasi guardrails

| Guardrail | Bukti |
|---|---|
| Model/arsitektur/bobot/preprocessing/artefak | sha256 `5fed70321570443e` / `6dfd7c59f3156f59` tidak berubah |
| Formula, bobot, normalisasi MCDA | `logistics.py` tidak disentuh |
| Data sumber & timestamp | `git status` nol `fact_*`; `geodata.py`/`petabencana.py` tidak disentuh |
| Struktur katalog komoditas dinamis | tidak disentuh; 71 item tetap dari data |
| Prediksi DNN & alokasi logistik | tidak disentuh; 255 tes lulus |
| `fact_needs` / IntegrationStore | tidak disentuh |
| Pipeline akuisisi SADD | tidak disentuh (tidak ada bukti masalah backend baru) |
| Request API tambahan | tidak ada; view benchmark nol `axios`/`fetch`/`useEffect` |
| Pemuatan model saat buka tab | tidak ada |
| Navigasi empat tab | `Peta Operasi Spasial`, `Matriks Komoditas`, `Audit Model`, `Benchmark MCDA` — urutan dipaku tes |
| Refactor luas / hapus fitur | tidak ada |
| Komentar kode baru | tidak ada |
| Commit/push | tidak dilakukan |

## 10. Status

- Drilldown tiga kategori: **terverifikasi** (205 / 518 / 93, total 816 = n).
- SADD: **terverifikasi** untuk ADM4, fallback kecamatan/kabupaten/provinsi, kategori
  parsial, dan nilai nol.
- Tidak ada angka sintetis, data induk tidak diklaim sebagai data desa.
- Tidak ada perubahan formula MCDA, model, atau pipeline logistik.
