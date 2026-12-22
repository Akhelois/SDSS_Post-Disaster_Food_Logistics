# PHASE 2F — Audit Model Label Report

Tanggal: 2026-12-16
Mode: read-only. Nol teks UI diubah.

---

## 1. Metrik yang ditampilkan di tab Audit Model

Sumber: `frontend/src/App.jsx`, blok `activeNav === 'model'`.

| Metrik | Nilai tampil | Asal |
|---|---:|---|
| R² / Adj R² | 98,16 / 97,82 | **hardcoded** di `localAuditData` |
| Pearson | 0,9908 | hardcoded |
| Explained Variance | 98,20 | hardcoded |
| MAE | 4,09 | hardcoded |
| RMSE | 8,18 | hardcoded |
| MAPE | 5,12 | hardcoded |
| MSE | 66,93 | hardcoded |
| Dice / F1 / IoU | dihitung dari `delta` berbasis hash nama desa | **pseudo-acak deterministik** |
| BCE / Pixel Err / FNR | hardcoded + `delta` | |
| Confidence | `91.5 + pScore*5` | **turunan skor MCDA**, bukan akurasi model |
| "10k Sampel" | literal | |

### 1.1 Temuan kritis

**Metrik model pada tab Audit Model bukan hasil evaluasi.** Nilainya adalah konstanta
yang ditulis di frontend, dengan variasi kecil dari `delta` (hash nama desa):

```js
const r2Num = Math.min(99.2, Math.max(97.2, 98.16 + delta * 25));
```

`delta = ((seed % 30) - 15) / 1000` — hanya ±0,015.

| Klaim yang disiratkan | Kenyataan |
|---|---|
| "Evaluasi & Audit Kinerja Dua Model" | angka **tidak** berasal dari evaluasi model |
| R² 98,16 | konstanta di frontend |
| "10k Sampel" | literal |
| Confidence 91,5–96,8 | turunan **skor MCDA**, bukan metrik CNN |

**Klasifikasi: SEMANTICALLY_INCORRECT** — UI menyajikan angka tetap sebagai hasil
evaluasi.

---

## 2. Apakah UI menyiratkan validasi lapangan?

| Elemen | Kesan |
|---|---|
| Judul: "Evaluasi & Audit Kinerja Dua Model Deep Learning" | menyiratkan evaluasi nyata |
| "Goodness of Fit Alokasi Desa" | menyiratkan uji lapangan |
| Metrik R²/MAE/RMSE | menyiratkan evaluasi terukur |
| "Kepatuhan: Klasifikasi JITUPASNA" | menyiratkan validasi terhadap standar |

**Tidak ada** indikasi di UI bahwa angka adalah ilustrasi.

**Klasifikasi: SEMANTICALLY_INCORRECT.**

---

## 3. Ketersediaan ground truth

| Kebutuhan | Status |
|---|---|
| Label kerusakan bangunan | **tidak ada** (0 kolom di GeoJSON) |
| Ground truth segmentasi | **tidak ada** (`backend/data/citra/labels` = **0 file**) |
| Data dampak terverifikasi (`fact_impact`) | **0 baris** |
| Validasi lapangan | **tidak ada** |

**Klasifikasi: UNVERIFIED** — tidak ada dasar untuk mengklaim akurasi.

---

## 4. Label "Tercile Klasifikasi"

Lokasi: `frontend/src/App.jsx:1613` (kartu "Metode Pembobotan").

| Aspek | Kenyataan |
|---|---|
| Implementasi | ambang **absolut** `≥0.65` Kritis, `≥0.40` Siaga, `<0.40` Waspada |
| Label UI | "**Tercile** Klasifikasi" |
| Makna tercile | membagi populasi menjadi tiga bagian **sama banyak** (~33% tiap kategori) |
| Distribusi aktual (snapshot) | Kritis 205 / Siaga 520 / Waspada 91 → **25% / 64% / 11%** |

Distribusi **jauh dari tercile** (bukan 33/33/33).

Klasifikasi: **SEMANTICALLY_INCORRECT.**

Docstring backend (`logistics.py:64-65`) juga menyebut "tercile" — sama salahnya.

---

## 5. Usulan label yang lebih tepat (belum diterapkan)

| Lokasi | Usulan |
|---|---|
| `App.jsx:1613` | "**Ambang Tetap 0,65 / 0,40**" |
| `logistics.py` docstring | "3 level berdasarkan ambang tetap pada skor relatif dalam pool" |
| Judul tab Audit Model | "**Ilustrasi Metrik Model**" (bukan "Evaluasi") |
| "10k Sampel" | hapus atau ganti dengan jumlah sampel nyata bila ada |
| Confidence | ganti label menjadi "indikator turunan skor" atau hapus |

---

## 6. Ringkasan klasifikasi

| Temuan | Klasifikasi |
|---|---|
| Metrik model hardcoded di frontend | **SEMANTICALLY_INCORRECT** |
| UI menyiratkan evaluasi nyata | **SEMANTICALLY_INCORRECT** |
| Ground truth tidak tersedia | **UNVERIFIED** |
| Label "Tercile Klasifikasi" | **SEMANTICALLY_INCORRECT** |
| Ambang 0,65/0,40 → distribusi 25/64/11 | **VERIFIED** (bukan tercile) |

---

## 7. Batasan laporan ini

- Tidak menilai kualitas model; hanya menilai **apa yang diklaim UI**.
- Tidak memeriksa artefak model (hash tidak berubah).
- Angka distribusi kategori berasal dari snapshot saat audit.

---

## 8. Rekomendasi prioritas

1. **Tinggi:** ubah judul/label Audit Model agar tidak menyiratkan evaluasi tervalidasi.
2. **Tinggi:** ganti label "Tercile Klasifikasi".
3. **Sedang:** tandai metrik sebagai ilustrasi atau hubungkan ke metrik nyata bila ada.
4. Semua butuh persetujuan; Phase 2F tidak mengubah UI.
