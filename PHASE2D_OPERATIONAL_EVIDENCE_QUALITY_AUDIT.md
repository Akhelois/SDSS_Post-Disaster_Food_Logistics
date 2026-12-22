# PHASE 2D — Operational Evidence Quality Audit

Tanggal: 2026-12-16
Mode: read-only. Tidak ada teks UI yang diubah.

---

## 1. Matriks kekuatan bukti

| Jenis bukti | Sumber | **Dapat membuktikan** | **Tidak dapat membuktikan** |
|---|---|---|---|
| Titik FIRMS | NASA FIRMS | adanya anomali termal pada tanggal akuisisi | kerusakan bangunan, KK terdampak, waktu kebakaran |
| Titik BMKG | BMKG TEWS | adanya informasi kejadian seismik pada waktu tertentu | kerusakan di setiap desa, jumlah korban |
| Laporan PetaBencana | PetaBencana | adanya laporan warga pada waktu tertentu | kebenaran seluruh isi laporan, kerusakan terverifikasi |
| Spatial match ADM4 | Boundary BIG | **hubungan geometris** titik↔poligon | kebenaran kejadian, kerusakan, penduduk terdampak |
| Building footprint | — | **tidak tersedia pada dataset ini** | — |
| Segmentation output | CNN/UNet | prediksi model untuk input tertentu | **akurasi** tanpa ground truth |
| SADD katalog | InaLogPal | kebutuhan terpublikasi pada tingkat administratif tertentu | kebutuhan aktual desa bila hanya level induk |

---

## 2. Audit terhadap klaim UI/dokumentasi

| Lokasi | Klaim | Kekuatan bukti | Status |
|---|---|---|---|
| Pilar kerusakan MCDA | "titik laporan tergeoreferensi, bukan bangunan rusak terverifikasi" | ✅ tepat | sudah benar (Phase 1D) |
| Pilar demografi | "estimasi populasi wilayah WorldPop, bukan KK/penduduk terdampak" | ✅ tepat | sudah benar (Phase 1D) |
| Benchmark | "prioritas relatif terhadap zona valid dalam snapshot yang sama" | ✅ tepat | sudah benar (Phase 1H) |
| Detail Alokasi | "baris induk" untuk fallback | ✅ tepat | sudah benar |
| Telemetri | `{totalKK} titik laporan · bukan KK terdampak` | ✅ tepat | sudah benar (Phase 1D) |
| Audit Model | metrik CNN/DNN | ⚠️ metrik **pelatihan/validasi internal** | **perlu dicek apakah UI menyiratkan validasi lapangan** |

### 2.1 Temuan UI yang perlu diperiksa (tidak diperbaiki)

Dua label berikut menyiratkan metode yang tidak sesuai implementasi aktif
(ditemukan di Phase 1I, masih ada):

| Lokasi | Teks | Masalah |
|---|---|---|
| `backend/services/logistics.py` docstring | "berdasarkan distribusi skor **tercile**" | implementasi memakai ambang **absolut** 0.65/0.40 |
| `frontend/src/App.jsx` | label "**Tercile Klasifikasi**" | klaim kuantil yang tidak benar |

**Dampak:** tidak mengubah angka; hanya menyesatkan pembaca.
**Rekomendasi:** ubah teks menjadi "ambang 0.65 / 0.40" — **butuh persetujuan**, karena
Phase 2D melarang perubahan UI.

---

## 3. Klaim yang tidak boleh dibuat dengan bukti saat ini

| Klaim | Alasan |
|---|---|
| "Desa X rusak 98%" | tidak ada inventaris kerusakan |
| "Skor MCDA = probabilitas" | bukan probabilitas |
| "WorldPop = penduduk terdampak" | estimasi populasi wilayah |
| "Dukcapil = KK terdampak" | universe administratif |
| "CNN tervalidasi akurat" | tidak ada ground truth lapangan |
| "FIRMS hotspot = kebakaran terdampak" | anomali termal, bukan dampak |
| "Fallback SADD provinsi = kebutuhan desa" | itu data induk |
| "Skor terbukti meningkatkan distribusi" | belum diuji |

---

## 4. Kesiapan operasional

| Pertanyaan operasional | Dapat dijawab? | Dasar |
|---|---|---|
| Zona mana yang dipantau lebih dulu? | ✅ | skor relatif dalam snapshot |
| Berapa bangunan rusak? | ❌ | tidak ada data |
| Berapa KK terdampak? | ❌ | tidak ada data |
| Berapa kebutuhan beras? | ⚠️ | hanya bila SADD level desa tersedia |
| Apakah citra segmentasi akurat? | ❌ | tidak ada ground truth |
| Apakah kejadian benar terjadi di desa itu? | ⚠️ | hanya hubungan geometris |

---

## 5. Temuan belum terverifikasi

| Pertanyaan | Status |
|---|---|
| Apakah Tab Audit Model menyiratkan validasi lapangan | **perlu peninjauan teks UI** |
| Apakah ada dataset footprint di repo lain | **TIDAK DITEMUKAN** di `backend/data` |
| Apakah output segmentasi tersimpan | **TIDAK DITEMUKAN** pada artefak yang diperiksa |
