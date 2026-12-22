# PHASE 2A — SADD Empty-State Root Cause Fix

Tanggal: 2026-12-15
Mode: audit-first + perbaikan terisolasi + regression test.
Cakupan perubahan: **2 berkas frontend**, 2 perubahan kecil.

---

## 1. Penyebab asli pesan kosong

Pesan muncul dari cabang di `frontend/src/components/DetailAlokasi.jsx`:

```jsx
const adm4 = zone?.adm4_code || '';
...
if (!adm4 && !data) { ... "belum dipublikasikan" ... }
```

**Cabang ini tidak pernah memanggil API.** Jika `zone.adm4_code` kosong, komponen
langsung menyimpulkan katalog "belum dipublikasikan" **tanpa** memeriksa ADM4, ADM3,
ADM2, maupun ADM1.

### 1.1 Mengapa `adm4_code` bisa kosong

`App.jsx` memulihkan dashboard dari `localStorage`:

```js
const cached = localStorage.getItem('sdss_data_cache_v3');
return cached ? JSON.parse(cached) : null;
```

**Tidak ada validasi skema.** Payload lama (dibuat sebelum Phase 1F-R, ketika endpoint
`/` masih gagal 500 akibat `sum(population=None)`) berisi zona **tanpa `adm4_code`**:

```json
{"desa": "Aniungan", "adm4": null, "adm4_code": null, "allocation": null, "count": 2}
```

Bukti: `backend/api_resp.json` (payload tersimpan) memuat 23 zona dengan
`adm4_code` terisi **0**. Payload tersebut bertahan di browser dan dipakai kembali
setiap kali aplikasi dibuka.

### 1.2 Rantai sebab lengkap

```
endpoint / gagal 500 (Phase 1C: sum(population=None))
   → payload tanpa adm4_code tersimpan di localStorage
   → App memulihkannya tanpa validasi
   → selectedZone.adm4_code = ''
   → DetailAlokasi masuk cabang `if (!adm4 && !data)`
   → pesan "belum dipublikasikan"   ← padahal API tidak pernah dipanggil
```

Kondisi ini **bukan** masalah backend: endpoint `/` kini benar (822 zona, semuanya
ber-`adm4_code`), dan `/api/allocation/{code}` mengembalikan fallback dengan benar.

### 1.3 Mengapa pesannya menyesatkan

Pesan lama menyatakan "katalog **belum dipublikasikan**". Itu klaim tentang status
publikasi, padahal kondisi sebenarnya adalah "kode ADM4 tidak tersedia pada payload
yang sedang dipakai". Dua hal berbeda; yang kedua tidak boleh disajikan sebagai yang
pertama.

---

## 2. File dan fungsi penyebab

| Berkas | Bagian | Peran dalam bug |
|---|---|---|
| `frontend/src/App.jsx` | `useState` inisialisasi `data` | memulihkan cache tanpa validasi skema |
| `frontend/src/components/DetailAlokasi.jsx` | `const adm4 = zone?.adm4_code \|\| ''`; cabang `if (!adm4 && !data)` | menyimpulkan "belum dipublikasikan" tanpa query |

---

## 3. Alur data sebelum dan sesudah perbaikan

### 3.1 Sebelum

```
buka aplikasi
  → baca localStorage (tanpa validasi)
  → zona tanpa adm4_code
  → DetailAlokasi: !adm4 → "belum dipublikasikan"      ← tidak ada fetch
  → fetchData() berjalan di background, tetapi panel tetap di cabang kosong
    sampai pengguna memilih ulang zona
```

### 3.2 Sesudah

```
buka aplikasi
  → baca localStorage
  → isUsableCachedPayload():
       • red_zones harus array tidak kosong
       • minimal satu zona punya adm4_code
       • payload.snapshot harus objek
     gagal → localStorage.removeItem(...) → state = null
  → fetchData(true) mengambil payload baru
  → zona punya adm4_code
  → DetailAlokasi memanggil /api/allocation/{adm4}
  → fallback ADM4→ADM3→ADM2→ADM1 berjalan
  → baris SADD tampil dengan label tingkat yang benar
```

Jika `adm4_code` tetap kosong karena satu dan lain hal, pesan kini menyatakan sebab
yang sebenarnya:

> "Nama desa ini dikenali, tetapi kode ADM4-nya belum tersedia pada data dashboard,
> sehingga katalog SADD tidak dapat ditanyakan."

Bukan lagi klaim bahwa katalog belum dipublikasikan.

---

## 4. Kode administratif dan batch yang diuji

Batch `fact_needs` aktif: `SADD-HTTP-COARSE-7a01eb60cdc6`, 122.762 baris,
`granularity` mencakup `adm4` (1.844 desa), `kecamatan` (3), `kabupaten` (15),
`provinsi` (34).

| Kode diuji | Hasil |
|---|---|
| `ID6404010001` | `published`, 107 baris desa, 71 kategori |
| `ID1102011004` | 214 baris, **102 nilai nol** (`value=0.0`, `status=available`) |
| `ID1103040003` | `no_records` → fallback **kecamatan** `ID1103040`, 214 baris |
| `ID1102010003` | `no_records` → fallback **kabupaten** `ID1102`, 214 baris |
| `ID1101010001` | `no_records` → fallback **provinsi** `ID11`, 214 baris |
| `ID3277030004`, `ID6205040007`, `ID1212230006` | dashboard nyata, fallback provinsi 214 baris |

---

## 5. Level fallback yang benar-benar digunakan

Diuji langsung lewat `allocation_for_village` pada katalog nyata:

```
kecamatan: desa=ID1103040003 origin=ID1103040 rows=214 | api fb_level=kecamatan fb_rows=214
kabupaten: desa=ID1102010003 origin=ID1102   rows=214 | api fb_level=kabupaten fb_rows=214
provinsi : desa=ID1101010001 origin=ID11     rows=214 | api fb_level=provinsi  fb_rows=214
```

Ketiga level terbukti dapat dicapai; urutan ADM4→ADM3→ADM2→ADM1 tidak diubah.

---

## 6. Jumlah kategori/komoditas yang tampil

| Kasus | Baris | Kategori/komoditas |
|---|---:|---:|
| Desa ADM4 `ID6404010001` | 107 | **71** item unik |
| Desa parsial `ID7201030007` | 1 | 1 (`air_minum`) |
| Fallback induk | 214 | sesuai isi induk |

Katalog **tidak** dibatasi 17 komoditas: 71 item unik berasal dari data yang
dipublikasikan, dan desa dengan 1 item tetap menampilkan 1 item (kategori lain tidak
"menghilangkan" yang ada).

---

## 7. Bukti nilai nol tetap tampil

`ID1102011004` (214 baris):

```
view rows=214   zeros preserved=102
sample zero item=air_minum  value=0.0  status=available
```

`value = 0.0` dengan `status = available` — nol yang terukur diperlakukan sebagai nilai,
bukan sebagai ketiadaan. `formatQty` di panel mengembalikan `null` hanya untuk
`null`/`undefined`/`''`/non-finite, sehingga `0` dicetak sebagai `0`.

---

## 8. Bukti atribusi parent tetap benar

- `fallback.attributed_to` = kode induk (`ID1103040`, `ID1102`, `ID11`).
- `fallback.requested_code` = kode desa yang diminta.
- Setiap baris fallback membawa `admin_code` = kode induk, bukan kode desa.
- Panel menampilkan `Data SADD {fbLevelLabel} — {fbOrigin} ({attributed_to})` plus
  keterangan `baris induk`.
- `items` milik desa tetap kosong pada kasus fallback; tidak ada data induk yang disalin
  menjadi record desa.

---

## 9. Bukti `**svg**` tidak lagi terlihat

Investigasi:

| Pemeriksaan | Hasil |
|---|---|
| Literal `**svg**` di seluruh repo (`--glob '!node_modules'`) | **0 kemunculan** |
| Literal `**svg` di `frontend/src` | 0 |
| Library markdown (`react-markdown`, `marked`, `remark`) | **tidak ada** di `package.json` |
| Kemunculan `svg` di berkas `.jsx` | **0** |
| Kemunculan `svg` di CSS | hanya `background-image` (ikon), bukan teks |
| Kemunculan `svg` di aset | `react.svg`, `vite.svg` |

**Kesimpulan:** teks `**svg**` **tidak berasal dari kode aplikasi** dan tidak dapat
dihasilkan oleh UI. Tidak ada perubahan yang diperlukan; tidak ada ikon yang dihapus.

Kemungkinan paling masuk akal: artefak dari penyalinan pesan/dokumentasi eksternal saat
insiden dilaporkan, bukan keluaran aplikasi. Regression test memaku bahwa tidak ada
literal tersebut yang masuk ke JSX.

---

## 10. Perubahan yang dilakukan

| Berkas | Perubahan |
|---|---|
| `frontend/src/App.jsx` | tambah `isUsableCachedPayload()`; cache lama yang tidak memenuhi skema dihapus dan diganti payload baru |
| `frontend/src/components/DetailAlokasi.jsx` | pesan cabang `!adm4` menyebut sebab sebenarnya (kode ADM4 belum tersedia), bukan klaim "belum dipublikasikan" |

Tidak ada perubahan pada: `needs_view.py` (fallback), `region_allocation.py`,
`fact_needs`, model, MCDA, DNN, alokasi, atau kontrak API.

---

## 11. Acceptance criteria

- [x] Penyebab pesan ditemukan (cache tanpa validasi + cabang tanpa fetch), bukan disembunyikan
- [x] Data parent yang tersedia ditemukan dan ditampilkan dengan atribusi benar
- [x] Data desa tidak tercampur data parent
- [x] Kategori lain tetap tampil saat ada kategori kosong
- [x] Nilai nol dipertahankan (102 baris `value=0.0`)
- [x] Tidak ada data sintetis
- [x] `**svg**` terbukti tidak berasal dari aplikasi
- [x] Regression test SADD lulus (18 tes baru)
- [x] Dashboard & Detail Alokasi tidak mengalami regression (224 tes lulus)
- [x] Tidak ada perubahan model, data sumber, MCDA, threshold, atau 17 output logistik
