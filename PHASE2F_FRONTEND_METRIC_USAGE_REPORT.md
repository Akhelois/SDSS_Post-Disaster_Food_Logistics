# PHASE 2F — Frontend Metric Usage Report

Tanggal: 2026-12-16
Mode: read-only. Nol kode diubah.

---

## 1. Hasil pencarian lengkap

Perintah: `rg -n "total_kk|total_damage|total_logistics|metrics\\." frontend/src`

| Pencarian | Hasil |
|---|---|
| `total_kk` di `frontend/src` | **0 kemunculan** |
| `total_damage` di `frontend/src` | **0 kemunculan** |
| `total_logistics` di `frontend/src` | **0 kemunculan** |
| `data.metrics` / `data?.metrics` | `App.jsx:345` → `const metrics = data?.metrics \|\| {}` |
| `metrics?.active_areas` | `components/MetricCards.jsx:7` |
| `metrics?.estimated_impacts` | `components/MetricCards.jsx:8` |

---

## 2. Apakah `metrics` di `App.jsx` dipakai?

**Tidak.** `const metrics = data?.metrics || {}` dideklarasikan di `App.jsx:345`, tetapi
tidak ada referensi lanjutan di seluruh file (hanya nama variabel; token `metrics` lain
adalah komentar `// Local CNN metrics`, `// Local DNN metrics`, dan CSS class
`prov-item-metrics`).

Klasifikasi: **VERIFIED** — nilai `metrics` **tidak** memengaruhi UI.

---

## 3. Apakah `MetricCards.jsx` dirender?

**Tidak.**

| Bukti | Hasil |
|---|---|
| `import MetricCards` di repo | **0** |
| `<MetricCards` di repo | **0** |

File tersebut adalah **dead component**. Klasifikasi: **VERIFIED** — tidak tampil.

Namun bila suatu saat dipasang, ia akan menampilkan:

```jsx
{ label: 'Terdampak', value: `${metrics?.estimated_impacts || 0} Jiwa` }
```

`estimated_impacts` = jumlah populasi WorldPop terukur (Phase 1F-R), dilabeli
"**Terdampak**" dan "**Jiwa**". Itu **SEMANTICALLY_INCORRECT** bila dipakai.

---

## 4. Apakah `DashboardSummary.jsx` dirender?

**Tidak.**

| Bukti | Hasil |
|---|---|
| `import DashboardSummary` | **ada** (`App.jsx:10`) |
| `<DashboardSummary` | **0** |

Komponen diimpor tetapi **tidak pernah dirender**. Klasifikasi: **VERIFIED** — tidak tampil.

Bila dipasang, ia akan menampilkan:

| Prop | Label | Klasifikasi |
|---|---|---|
| `totalKK` | `"KK Terdampak · Estimasi KK × {avgKkSize} jiwa"` | **SEMANTICALLY_INCORRECT** |
| `totalBeras` | `"…"` (tanpa satuan kebutuhan) | perlu peninjauan |

---

## 5. UI aktif yang menampilkan metrik terkait

| Lokasi | Teks | Nilai | Klasifikasi |
|---|---|---|---|
| `App.jsx:1033` | "**POPULASI TERDAMPAK**" | WorldPop (`populationBreakdown.worldpop`) | **SEMANTICALLY_INCORRECT** |
| `App.jsx:1035` | "Jiwa (estimasi WorldPop)" | idem | **VERIFIED** |
| `App.jsx:1043` | "{totalKK} titik laporan · bukan KK terdampak" | jumlah titik | **VERIFIED** |
| `App.jsx:1199` | tooltip "Jumlah titik laporan tergeoreferensi, bukan kerusakan bangunan terverifikasi" | `count` | **VERIFIED** |
| `App.jsx:1523` | "titik laporan" | pilar kerusakan | **VERIFIED** |
| `App.jsx:1616` | catatan pilar | — | **VERIFIED** |
| `App.jsx:2636` | "{count} titik laporan" | `count` | **VERIFIED** |

**Satu-satunya label yang salah pada UI aktif:** header **"POPULASI TERDAMPAK"**
(`App.jsx:1033`). Nilai di bawahnya adalah **estimasi populasi wilayah WorldPop**, bukan
populasi terdampak. Unit dan footer sudah menjelaskan, tetapi header-nya menyesatkan.

---

## 6. Ekspor CSV

| Kolom | Sumber | Klasifikasi |
|---|---|---|
| `Titik Laporan (bukan bangunan terverifikasi)` | `count` | **VERIFIED** |
| `Kerusakan Terverifikasi` = `'Tidak tersedia'` | literal | **VERIFIED** |
| `Populasi (jiwa)` + `Sumber Populasi` | WorldPop | **VERIFIED** |
| `Skor Prioritas` | backend | **VERIFIED** |

Tidak ada kolom `total_kk`/`total_damage`/`total_logistics` dalam ekspor.

---

## 7. Ringkasan

| Kelompok | Klasifikasi |
|---|---|
| `total_kk` / `total_damage` / `total_logistics` dipakai frontend | **VERIFIED tidak dipakai** |
| `MetricCards` dirender | **VERIFIED tidak** |
| `DashboardSummary` dirender | **VERIFIED tidak** |
| Header "POPULASI TERDAMPAK" (UI aktif) | **SEMANTICALLY_INCORRECT** |
| Footer "titik laporan · bukan KK terdampak" | **VERIFIED** |
| Label `count` sebagai "titik laporan" | **VERIFIED** |

---

## 8. Rekomendasi (belum diterapkan)

1. Ubah header `App.jsx:1033` menjadi "**POPULASI WILAYAH (WorldPop)**" —
   satu baris, butuh persetujuan.
2. Hapus atau perbaiki `MetricCards.jsx` dan `DashboardSummary.jsx` bila tidak dipakai
   (dead code dengan label salah).
3. Pastikan tidak ada rencana memasang kedua komponen tanpa koreksi label.

---

## 9. Temuan belum terverifikasi

| Pertanyaan | Status |
|---|---|
| Apakah `MetricCards`/`DashboardSummary` dipakai di build lama | **TIDAK DAPAT DIVERIFIKASI** tanpa artifact lama |
| Apakah ada konsumen eksternal API yang membaca `total_kk` | **TIDAK DAPAT DIVERIFIKASI** |
