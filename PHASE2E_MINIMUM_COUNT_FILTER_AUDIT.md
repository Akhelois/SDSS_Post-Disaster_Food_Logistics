# PHASE 2E — Minimum Count Filter Audit

Tanggal: 2026-12-16
Mode: read-only. Filter **tidak diubah**.

---

## 1. Lokasi dan bentuk implementasi

`backend/main.py`, di dalam loop pembentukan zona:

```python
damage_count = int(row['count'])
is_bmkg = row.get('has_bmkg', False)
has_pb  = row.get('has_petabencana', False)
if damage_count < 2 and not is_bmkg and not has_pb:
    continue
```

Cabang fallback memakai ambang berbeda: `if sim_count < 5:` (bukan filter zona).

---

## 2. Definisi variabel

| Variabel | Definisi | Sumber |
|---|---|---|
| `damage_count` | `row['count']` dari `groupby('_desa_idx').agg(count=('lat','count'))` | **jumlah baris** dalam zona |
| `is_bmkg` | `any(source == 'BMKG')` di grup | kolom `source` |
| `has_pb` | `any(source.lower() == 'petabencana')` | kolom `source` |
| Level operasi | **per zona** (`_desa_idx`), bukan per record | |

---

## 3. Dampak (snapshot: GeoJSON 12.301 + PB live)

| Metrik | Nilai |
|---|---:|
| Zona sebelum filter | **1.220** |
| Zona lolos | **840** |
| Zona dikeluarkan | **380** |
| Record dalam zona lolos | 11.918 |
| Record dalam zona dikeluarkan | **380** |

**Semua 380 zona yang dikeluarkan memiliki `count == 1`**, dan tidak satu pun berisi
BMKG/PetaBencana (jika berisi, filter tidak berlaku).

### 3.1 Distribusi source pada zona yang dikeluarkan

| Source | Zona |
|---|---:|
| NASA FIRMS (sendirian, 1 titik) | **380** |
| BMKG | 0 |
| PetaBencana | 0 |
| `source=null` | 0 |

### 3.2 Efek pada zona satu-record FIRMS

Zona dengan **satu hotspot FIRMS** **dihapus seluruhnya** dari dashboard. Ini berarti:
- desa tersebut tidak muncul di peta,
- tidak masuk pool MCDA,
- tidak tampil di benchmark.

### 3.3 Efek pada zona `source=null`

Kedua record `evt_*` berada di zona dengan `count == 2`, sehingga **lolos** filter
(2 tidak kurang dari 2). Zona `ID3204050003` **masuk** dashboard.

---

## 4. Simulasi offline — `NON_PRODUCTION_ANALYSIS`

| Threshold | Zona lolos | Zona dikeluarkan | Record terwakili | Record dikeluarkan |
|---|---:|---:|---:|---:|
| 1 | 1.220 | 0 | 12.298 | 0 |
| **2 (baseline)** | **840** | **380** | **11.918** | **380** |
| 3 | 828 | 392 | 11.894 | 404 |

Perintah: `python scratch/p2e_filter.py`.

### 4.1 Zona yang berubah status (2 → 3)

Sebanyak **12 zona** yang memiliki `count == 2` dan hanya berisi FIRMS akan **hilang** bila
threshold dinaikkan ke 3. Ini menjelaskan mengapa payload (828 zona) setara dengan
threshold 3 **hanya kebetulan** — payload memakai threshold 2 tetapi jumlah PB live lebih
sedikit.

### 4.2 Catatan label

Seluruh angka pada §4 adalah **`NON_PRODUCTION_ANALYSIS`**. Tidak boleh dikutip sebagai
hasil dashboard.

---

## 5. Justifikasi metodologis

| Pemeriksaan | Hasil |
|---|---|
| Filter `count < 2` dijelaskan di dokumen metodologi? | **TIDAK** |
| Threshold 2 berasal dari referensi ilmiah? | **TIDAK ADA** di repo |
| Ada komentar kode yang menjelaskan alasannya? | **TIDAK** |
| Ada variabel konfigurasi? | **TIDAK** — angka literal |

**Klasifikasi:**
`IMPLEMENTATION_RULE_WITHOUT_DOCUMENTED_METHODOLOGICAL_JUSTIFICATION`

Alasan yang **mungkin** (tidak terbukti): mengurangi noise satu-titik FIRMS. Namun ini
**inferensi**, bukan bukti dari kode atau dokumen.

---

## 6. Konsekuensi metodologis

1. **Seluruh zona satu-hotspot FIRMS tidak pernah masuk MCDA.** Pilar fisik tidak pernah
   menilai zona yang hanya punya 1 titik.
2. **Ambang berlaku pada jumlah baris, bukan pengamatan unik.** Dua baris FIRMS identik
   pada koordinat sama membuat zona lolos, walau hanya satu lokasi.
3. **Determinisme:** jumlah zona bergantung pada jumlah PB live, yang berubah.

---

## 7. Rekomendasi (belum diterapkan)

1. Dokumentasikan aturan `count < 2` sebagai **aturan implementasi**, atau hapus bila
   tidak disengaja — **butuh persetujuan**.
2. Jika tujuan adalah menekan noise FIRMS, pertimbangkan aturan berbasis
   **pengamatan unik**, bukan baris.
3. Jadikan threshold sebagai konfigurasi eksplisit, bukan literal tersembunyi.

---

## 8. Temuan belum terverifikasi

| Pertanyaan | Status |
|---|---|
| Apakah threshold 2 disengaja | **TIDAK TERCATAT** |
| Apakah menghapus filter memperbaiki kualitas prioritas | **TIDAK DAPAT DIBUKTIKAN** (tanpa ground truth) |
| Apakah 380 zona FIRMS tunggal penting secara operasional | **TIDAK DAPAT DIVERIFIKASI** |
