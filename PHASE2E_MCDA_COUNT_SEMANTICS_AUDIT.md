# PHASE 2E — MCDA `count` Semantics Audit

Tanggal: 2026-12-16
Mode: read-only. Formula, bobot, threshold, snapshot **tidak diubah**.

---

## 1. Rantai `count` → skor

```
GeoJSON + PetaBencana live
   └─ groupby(_desa_idx).agg(count=('lat','count'))   ← count = JUMLAH BARIS
        └─ filter count < 2 (kecuali BMKG/PB)
             └─ zona['count']
                  └─ pilar kerusakan_fisik  value = count (status=observed)
                       └─ d_norm = minmax(log1p(count) dalam pool)
                            └─ raw = ⅓·d + ⅓·p + ⅓·u
                                 └─ priority_score = 0.15 + normalized(raw)·0.83
                                      └─ priority_pct = round(score·100, 2)
                                           └─ priority_label = Kritis/Siaga/Waspada
```

**Bukti:** `count` benar-benar menghitung baris yang lolos agregasi. Nilai 1 (satu baris)
menghasilkan `log1p(1) = 0.693`; nilai 100 menghasilkan `4.615`.

---

## 2. Konsekuensi metodologis

### 2.1 FIRMS berulang pada koordinat sama

| Aspek | Dampak |
|---|---|
| Satu piksel hotspot diulang 100 kali | `count = 100` → `log1p` besar → `d_norm` tinggi |
| Pengamatan unik | hanya **1** |
| Efek | pilar fisik **100× lebih tinggi** daripada satu pengamatan |

Snapshot 12.301: FIRMS 11.464 baris → **984** pengamatan unik (91,4% reduksi).
Zona yang banyak menerima FIRMS berulang mendapat prioritas tinggi karena **frekuensi
deteksi**, bukan karena lebih banyak lokasi terdampak.

### 2.2 Satu scene BMKG dengan banyak titik

| Aspek | Dampak |
|---|---|
| Satu gempa, banyak titik estimasi | `count` = jumlah titik |
| Pengamatan unik | 701 → 598 (14,7% reduksi) |
| Efek | zona dengan banyak titik BMKG dari **satu gempa** mendapat `count` lebih tinggi |

### 2.3 Source tidak dikenal

| Aspek | Dampak |
|---|---|
| `source=null` (2 record `evt_*`) | ikut dihitung dalam `count` |
| Efek pada skor | **tidak ada skor** karena `event_date=null` → pilar waktu unavailable → gagal 3/3 |

### 2.4 Zona dengan satu titik

| Kondisi | Hasil |
|---|---|
| 1 baris FIRMS, tanpa BMKG/PB | **zona dihapus** oleh filter `count < 2` |
| 1 baris BMKG/PB | **zona masuk**, `count=1`, skor dihitung (jika 3/3) |

Pada payload: **486 zona** memiliki `count==1`, semuanya BMKG/PB.

---

## 3. Apakah `count` = jumlah baris yang lolos agregasi?

**Ya.** Bukti numerik:

| Pemeriksaan | Nilai |
|---|---:|
| `sum(zona.count)` payload | 11.904 |
| Record dalam zona lolos (audit) | 11.918 |
| `count` per zona == `len(group)` | ✅ |

Selisih 14 dijelaskan oleh perbedaan jumlah PetaBencana live antar pemanggilan (§2
`PHASE2E_DASHBOARD_COUNT_RECONCILIATION.md`).

---

## 4. Label UI terkait (tidak diubah)

Sudah benar sejak Phase 1D–1E:

| Lokasi | Teks |
|---|---|
| Kartu zona | "Titik Laporan" / "Kerusakan belum terverifikasi" |
| Pilar kerusakan | "titik laporan tergeoreferensi, bukan bangunan rusak terverifikasi" |
| Telemetri | "titik laporan · bukan KK terdampak" |

**Yang belum dinyatakan eksplisit:** `count` menghitung **baris**, dan satu lokasi dapat
muncul berkali-kali.

---

## 5. Analisis sensitivitas (bukan produksi)

Phase 2B (`NON_PRODUCTION_ANALYSIS`) menyimpulkan: mengganti `count` dengan pengamatan
unik menggeser rata-rata peringkat **101,5 posisi**, **top-10 overlap 0/10**.

Angka itu **tidak diulang** di Phase 2E karena snapshot berubah. Tetap indikatif, bukan
hasil resmi.

---

## 6. Rekomendasi (belum diterapkan)

1. Tambahkan keterangan: "jumlah baris laporan; satu lokasi dapat muncul beberapa kali."
2. Tampilkan `unique_observation_count` sebagai metadata **pendamping**.
3. Jika deduplikasi diinginkan, jadikan tahap terpisah dengan aturan terdokumentasi.

---

## 7. Temuan belum terverifikasi

| Pertanyaan | Status |
|---|---|
| Apakah `count` baris adalah unit yang tepat untuk prioritas | **BELUM DIBUKTIKAN** (tanpa ground truth) |
| Apakah deduplikasi memperbaiki akurasi | **TIDAK DAPAT DIBUKTIKAN** |
