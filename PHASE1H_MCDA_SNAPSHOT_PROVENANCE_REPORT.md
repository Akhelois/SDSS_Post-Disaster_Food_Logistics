# PHASE 1H — MCDA Snapshot Provenance & Temporal Consistency

Tanggal: 2026-12-15
Mode: audit-first + implementasi terbatas + regression test.

## 1. Executive summary

| Kriteria | Status | Bukti |
|---|---|---|
| `generated_at` dari snapshot backend | **Ya**, UTC ISO 8601 `+00:00` | §5 |
| `pool_sha256` deterministik | **Ya** — 34 tes, urutan-independent | §3, §6 |
| Hash hanya memuat input skor | **Ya** — 4 field, tanpa field tampilan | §3 |
| Cache mempertahankan identitas | **Ya** — `generated_at` & hash sama saat cache hit | §7 |
| Snapshot baru → metadata baru | **Ya** — timestamp baru; hash berubah bila input berubah | §7 |
| Statistik/histogram/kategori/drilldown konsisten | **Ya** — tetap 816/816/816 | §7 |
| UI menampilkan provenance | **Ya** — 4 kartu + caveat | §8 |
| Formula/bobot/threshold/model/SADD/DNN/alokasi | **Tidak diubah** | §9, §10 |

## 2. Audit alur pembentukan snapshot sebelum perubahan

```
GET /  → get_dashboard_data()
   ├─ cache hit? _dashboard_cache["data"] dikembalikan apa adanya (identitas tidak ada)
   ├─ load_geodata → event_date per baris → _event_elapsed_hours(now)      ← waktu dihitung di sini
   ├─ _attach_village_catalog → adm4_code + allocation
   ├─ calculate_priority_scores(rz_data)  ← elapsed_hours dipakai → urgency_for → skor
   └─ response_data {disaster_info, metrics, total_logistics, map_data{red_zones,...}}
        _dashboard_cache["data"] = response_data
```

Temuan audit:

| # | Temuan |
|---|---|
| A1 | `elapsed_hours` **sudah** dihitung sekali per zona saat payload dibentuk dan disimpan di `rz_data`; skor dari nilai yang sama. Temporally consistent per payload. |
| A2 | **Tidak ada** identitas snapshot: tidak ada timestamp pembentukan, tidak ada hash pool, tidak ada versi. Konsumen tidak bisa membedakan dua payload. |
| A3 | Cache menyimpan payload utuh, sehingga bila metadata ditambahkan saat pembentukan, cache otomatis mempertahankannya — **tidak perlu mekanisme baru**. |
| A4 | Titik pembentukan paling tepat: **setelah** `calculate_priority_scores`, **sebelum** payload disimpan ke cache — karena di situ pool final sudah diketahui. |
| A5 | Payload menyimpan `priority_pillars_provenance` per zona, sehingga pool + nilai input dapat direkonstruksi tanpa query tambahan. |

**Pembekuan waktu lintas-snapshot belum dimungkinkan** tanpa menyimpan snapshot historis
(guardrail melarang penyimpanan baru). Karena itu `elapsed_hours` tetap dihitung per
pembentukan payload; hash dibuat untuk **menangkap** perbedaan itu, bukan menyembunyikannya.

## 3. Desain metadata dan skema hashing

Blok baru `payload["snapshot"]`:

| Field | Isi | Sumber |
|---|---|---|
| `generated_at` | `datetime.now(timezone.utc).isoformat(timespec="seconds")` | dibuat sekali per pembentukan payload |
| `snapshot_version` | `"1h.1"` | konstanta `SNAPSHOT_VERSION` |
| `normalization_method` | `"minmax_relative_pool_per_pillar_and_final"` | konstanta, menyatakan metode produksi sebenarnya |
| `pool_count` | jumlah zona yang masuk pool | dihitung dari pool |
| `excluded_count` | `len(zona) − pool_count` | dihitung dari pool |
| `pool_sha256` | SHA-256 pool kanonik | dihitung dari pool |
| `pool_serialization` | deskripsi skema | teks tetap |

**Skema hashing (dapat direproduksi):**

```
pool = [ {adm4, kerusakan_fisik, demografi_terdampak, waktu_kritis}, ... ]
  • hanya zona dengan status observed|estimated pada KETIGA pilar dan priority_score bukan None
  • adm4   = str(adm4_code or adm4).strip().upper()
  • nilai  = repr(round(float(value), 6)); None/NaN/±inf → null
  • urut   = pool.sort(key=(adm4, str(f1), str(f2), str(f3)))
canonical = json.dumps(pool, sort_keys=True, separators=(',',':'), ensure_ascii=True, allow_nan=False)
pool_sha256 = sha256(canonical.encode('utf-8')).hexdigest()
```

Field tampilan (`desa`, `priority_label`, `priority_score`, `logistics`, `image_url`, …)
**tidak** ikut.

## 4. File yang diubah dan alasan

| Berkas | Perubahan | Alasan |
|---|---|---|
| `backend/main.py` | `SNAPSHOT_VERSION`, `NORMALIZATION_METHOD`, `_canonical_number`, `_benchmark_pool`, `_snapshot_metadata`; `import timezone`; blok `"snapshot"` pada payload | satu titik pembentukan, tanpa menyentuh skoring |
| `frontend/src/App.jsx` | `snapshotMeta` dari payload; kartu "Identitas Snapshot"; caveat prioritas relatif | menampilkan provenance yang sudah ada |
| `backend/tests/test_phase1h_snapshot_provenance.py` | **baru** — 34 tes | bukti determinisme & temporal identity |

Tidak ada perubahan pada `logistics.py` (skor/normalisasi), `region_*` (SADD/DNN),
`geodata.py`, atau data sumber.

## 5. Implementasi `generated_at`

- Dibentuk **sekali** di `get_dashboard_data` saat menyusun `response_data`.
- Format ISO 8601 dengan offset eksplisit `+00:00` (UTC), bukan waktu lokal.
- Bukan waktu frontend: frontend hanya membaca `data?.snapshot`.
- Karena disimpan di dalam payload yang di-cache, cache hit mengembalikan timestamp
  yang sama; pembentukan ulang menghasilkan timestamp baru.

## 6. Implementasi `pool_sha256`

Properti yang dibuktikan 34 tes:

| Properti | Hasil |
|---|---|
| Input identik → hash identik | ✅ |
| Urutan berbeda → hash sama | ✅ |
| Tambah anggota → hash berubah | ✅ |
| Kurangi anggota → hash berubah | ✅ |
| Ubah nilai pilar → hash berubah | ✅ |
| Ubah `elapsed_hours` → hash berubah | ✅ |
| Ubah `adm4` → hash berubah | ✅ |
| Zona tidak lengkap tidak masuk | ✅ `pool_count=1, excluded=1` |
| Zona tanpa skor tidak masuk | ✅ |
| `int` vs `float` nilai sama → hash sama | ✅ |
| NaN/inf → `null` | ✅ |
| Skema terdokumentasi di payload | ✅ |

## 7. Hasil verifikasi temporal consistency

**Payload nyata** (`get_dashboard_data`):

```
generated_at            : 2026-12-15T13:47:05+00:00
snapshot_version        : 1h.1
normalization_method    : minmax_relative_pool_per_pillar_and_final
pool_count              : 816
excluded_count          : 7
pool_sha256             : 6d501377ce6101216361f0d40d02f2fb172e1c5db2a2d714520893edd8c7468a
```

`pool_count` = 816 = jumlah zona ber-`priority_score` ≠ None; `excluded_count` = 7 dari 823.

| Pemeriksaan | Hasil |
|---|---|
| Cache hit mempertahankan `generated_at` | ✅ sama |
| Cache hit mempertahankan `pool_sha256` | ✅ sama |
| Pembentukan ulang memberi `generated_at` baru | ✅ berbeda |
| Pembentukan ulang dengan pool berubah menghasilkan hash baru | ✅ berbeda |
| Statistik/histogram/kategori/drilldown | ✅ 816 / 816 / 816 |

**Drift nyata terukur:** antara dua pembentukan ulang berjarak 3 detik, **10 dari 816**
zona berubah `elapsed_hours` (contoh `ID7203021008`: `177.0 → 177.1`), sehingga hash
berubah. Ini membuktikan hash **menangkap** pergerakan temporal, bukan menyamarkannya.
Metadata lama dan baru tidak pernah tercampur karena keduanya berada di dalam satu objek
payload yang di-cache sebagai satu kesatuan.

## 8. Perubahan UI Benchmark MCDA

Kartu **"Identitas Snapshot"** (grid `auto-fit minmax(150px,1fr)`, gaya panel yang sudah
ada):

| Kartu | Isi |
|---|---|
| Dibentuk | `generated_at` (mono) |
| Zona valid / dikecualikan | `pool_count / excluded_count` |
| Metode normalisasi | `normalization_method` |
| Hash pool (SHA-256) | `<input readOnly>` — dapat diblok dan disalin; tooltip "bukan ID kejadian bencana" |

Bila payload tidak memuat metadata: "Metadata snapshot tidak tersedia pada payload ini."

Caveat ditambahkan di kaki kartu:

> "Skor merupakan prioritas relatif terhadap zona valid dalam snapshot yang sama. Skor
> tidak dimaksudkan sebagai ukuran absolut tingkat kerusakan atau kebutuhan pangan."

Histogram, kategori, drilldown, KPI, dan formula **tidak disentuh**. Empat tab dan
urutannya tetap.

## 9. Regression tests dan build

| Perintah | Hasil |
|---|---|
| `pytest tests/test_phase1h_snapshot_provenance.py` | **34 passed** |
| `pytest` 15 berkas (1h, 1fc, 1fr, 1f, 1e, 1d, 1c, 1, allocation, SADD coverage/dynamic, DNN pipeline, fallback, semantic) | **289 passed** (255 baseline + 34 baru) |
| `npx vite build` | **built in 588 ms** |
| `npx eslint src/App.jsx` | 8 problems (5 error) — baseline HEAD identik |

Tidak ada kegagalan baru. Kegagalan baseline yang sudah diketahui
(`test_phase2v_needs_downstream` 2, jalur importer `needs_view`;
`test_phase2w_regional_identity` 26 error, fixture `sadd_getdata5.json` hilang) tidak
dijalankan dalam set ini dan tetap tidak terkait. Tidak ada tes lama yang diubah.

## 10. Hash artefak model sebelum dan sesudah

| Artefak | SHA-256 (16 hex awal) | Status |
|---|---|---|
| `dynamic_dnn_v20261209_060357.keras` | `5fed70321570443e` | **tidak berubah** |
| `adm4_dnn_log1p.keras` | `6dfd7c59f3156f59` | **tidak berubah** |

## 11. Keterbatasan dan risiko yang tersisa

1. **Snapshot tidak beku lintas waktu.** `elapsed_hours` dihitung ulang tiap pembentukan
   payload, sehingga `pool_sha256` berubah walau anggota pool tetap. Hash karena itu
   mengidentifikasi **isi pool pada suatu saat**, bukan sekadar keanggotaan.
2. **Tidak ada riwayat snapshot.** Hanya snapshot terakhir (cache/proses) yang dapat
   diidentifikasi; snapshot lama tidak dapat diaudit ulang tanpa penyimpanan historis
   (di luar cakupan, butuh persetujuan).
3. **Hash bukan checksum payload.** Ia hanya mencakup 4 input skor; perubahan pada
   `logistics`, `image_url`, atau field tampilan tidak mengubahnya — disengaja, agar
   hash menandai perubahan **input scoring** saja.
4. **`generated_at` bergantung jam server.** Bila jam server tidak akurat, timestamp
   ikut tidak akurat.
5. **Skala tetap relatif.** Kategori tetap dapat berpindah karena drift waktu; Phase 1G
   sudah mendokumentasikan dan merekomendasikan keputusan metodologis.
6. **`snapshot_version` masih manual.** Naikkan bila skema serialisasi berubah, jika
   tidak hash lama dan baru tidak dapat dibedakan asal skemanya.

## 12. Daftar file berubah

| File | Status |
|---|---|
| `backend/main.py` | diubah (metadata snapshot + helper) |
| `frontend/src/App.jsx` | diubah (kartu provenance + caveat) |
| `backend/tests/test_phase1h_snapshot_provenance.py` | baru (34 tes) |

Tidak ada commit, push, atau perubahan branch. Tidak ada file yang dihapus.
