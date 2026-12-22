# Audit Dokumentasi Metodologi MCDA

**Tanggal:** 2026-12-15
**Mode:** read-only audit + dokumentasi
**Baseline:** Phase 1H (snapshot `1h.1`)

---

## 1. File dan fungsi yang diperiksa

| Berkas | Fungsi/bagian yang diverifikasi |
|---|---|
| `backend/services/logistics.py` | `calculate_priority_scores`: ekstraksi tiga pilar, `urgency_for`, gerbang 3/3, `d_norm`/`p_norm`, `raw_scores`, rescale, ambang kategori, `priority_pillars_provenance` |
| `backend/main.py` | `count` per zona, `_event_elapsed_hours`, `_attach_village_catalog`, `SNAPSHOT_VERSION`, `NORMALIZATION_METHOD`, `_canonical_number`, `_benchmark_pool`, `_snapshot_metadata`, perakitan `response_data` |
| `frontend/src/App.jsx` | `redZones`, `priorityStats`, `scoreHistogram`, `categoryCounts`, `drilldownZones`, kartu Identitas Snapshot, caveat prioritas relatif |
| `backend/services/region_allocation.py` | provenance `population`, peran Dukcapil (`_role`), `reconcile_dukcapil_worldpop` |
| `backend/services/region_prediction.py` | `SUPPORT` (jalur itemized, bukan MCDA) |
| `backend/tests/test_phase1c_mcda_completeness.py` | gerbang 3/3, bobot, formula rescale |
| `backend/tests/test_phase1_mcda_semantic.py` | pemisahan semantik pilar |
| `backend/tests/test_phase1h_snapshot_provenance.py` | metadata & hash snapshot |
| `backend/tests/test_phase1fc_drilldown_sadd.py` | drilldown & SADD |

---

## 2. Kesesuaian dokumentasi dengan kode aktif

Setiap klaim formula di `PHASE1I_MCDA_METHODOLOGY_DOCUMENTATION.md` diverifikasi
terhadap kode aktif.

| Klaim dokumentasi | Lokasi kode | Hasil |
|---|---|---|
| Bobot `1/3` per pilar | `logistics.py:205-207` | ✅ cocok |
| `log1p` pada `count` dan `population` | `logistics.py:239-240` | ✅ cocok |
| `d_norm`/`p_norm` min-max per pilar | `logistics.py:247-248` | ✅ cocok |
| Titik netral `0.5` saat rentang nol | `logistics.py:247-248` (`else 0.5`) | ✅ cocok |
| `raw = 1/3·d + 1/3·p + 1/3·u` | `logistics.py:252` | ✅ cocok |
| Rescale `0.15 + normalized × 0.83` | `logistics.py:272` | ✅ cocok |
| Skor = `raw` bila `max_s == min_s` | `logistics.py:272-275` | ✅ cocok |
| Ambang Kritis `≥ 0.65` | `logistics.py:354` | ✅ cocok |
| Ambang Siaga `≥ 0.40` | `logistics.py:356` | ✅ cocok |
| Ambang Waspada `< 0.40` | `logistics.py:357-359` | ✅ cocok |
| Kurva urgensi lima band | `logistics.py:210-220` | ✅ cocok persis |
| `urgency` tidak dinormalkan | `logistics.py:249` | ✅ cocok |
| Gerbang 3/3, `null` bila kurang | `logistics.py:227-235`, `:262-284` | ✅ cocok |
| `count` = titik laporan, bukan bangunan | `logistics.py:96-123` (`source: 'geo-referenced report points'`) | ✅ cocok |
| Pilar populasi = WorldPop saja | `logistics.py:125-137` (`source: 'WorldPop 100m'`, `status: estimated`) | ✅ cocok |
| `count × 4` hanya `itemized_population` | `logistics.py:143-151` | ✅ cocok |
| Dukcapil bukan masukan pilar/model | `region_allocation.py:671` (`_role: administrative universe; not an impact count and not a model input`) | ✅ cocok |
| `elapsed_hours` dari tanggal kejadian, bukan ingestion | `main.py:_event_elapsed_hours` | ✅ cocok |
| Timestamp tz-aware dikonversi `Asia/Jakarta` | `main.py:66-70` | ✅ cocok |
| Tanggal masa depan → `None` | `main.py:71-73` | ✅ cocok |
| `SNAPSHOT_VERSION = "1h.1"` | `main.py:77` | ✅ cocok |
| `NORMALIZATION_METHOD` minmax relative pool | `main.py:78` | ✅ cocok |
| Skema hash dan serialisasi | `main.py:82-133` + `pool_serialization` | ✅ cocok |
| Caveat prioritas relatif di UI | `App.jsx:3144` | ✅ cocok |
| Tidak ada riwayat snapshot historis | hanya `_dashboard_cache["data"]` (satu payload) | ✅ cocok |

**Kesimpulan: seluruh formula dan provenance yang didokumentasikan sesuai dengan kode
aktif.** Tidak ada klaim yang melampaui implementasi.

---

## 3. Temuan inkonsistensi

Ditemukan **dua** inkonsistensi dokumentasi lama terhadap implementasi aktif. Keduanya
adalah **teks/klaim**, bukan logika perhitungan. **Tidak diperbaiki** sesuai guardrail
read-only; dilaporkan untuk keputusan terpisah.

| # | Lokasi | Isi yang bermasalah | Kenyataan di kode | Dampak |
|---|---|---|---|---|
| I1 | `backend/services/logistics.py:64-65` (docstring) | "3 level: Kritis, Siaga, Waspada — berdasarkan distribusi skor **tercile**" | Ambang **absolut** `0.65` / `0.40`, bukan tercile | Menyesatkan pembaca kode: mengira kategori berbasis kuantil |
| I2 | `frontend/src/App.jsx:1613` (label UI) | "Tercile Klasifikasi" | Sama seperti I1 — klasifikasi berbasis ambang absolut | Pengguna dapat menyimpulkan kategori bersifat kuantil relatif |

**Dampak numerik:** tidak ada. Keduanya tidak memengaruhi skor, label, atau payload.
Kategori yang benar-benar dihasilkan tetap mengikuti ambang `0.65`/`0.40`.

**Usulan perbaikan (belum diterapkan, menunggu persetujuan):**

- I1: ubah docstring menjadi "berdasarkan ambang tetap 0.65 / 0.40 pada skor relatif
  dalam pool".
- I2: ubah label UI menjadi "Ambang 0.65 / 0.40".

Keduanya adalah perubahan teks satu baris, di luar cakupan Phase 1I yang melarang
perubahan source code.

---

## 4. Daftar file yang dibuat

| File | Isi |
|---|---|
| `PHASE1I_MCDA_METHODOLOGY_DOCUMENTATION.md` | formula lengkap, definisi variabel, provenance, interpretasi, metadata snapshot, keterbatasan ilmiah |
| `PHASE1I_MCDA_OPERATIONAL_INTERPRETATION.md` | pedoman BNPB/BPBD/Bapanas, contoh benar & keliru, batas keputusan |
| `PHASE1I_DOCUMENTATION_AUDIT_REPORT.md` | dokumen ini |

**Tidak ada file source code, data, atau konfigurasi yang diubah.**

---

## 5. Status verifikasi

| Kriteria penerimaan | Status | Bukti |
|---|---|---|
| Formula terdokumentasi cocok dengan kode aktif | ✅ | §2, 23 klaim diverifikasi |
| Tiga pilar punya definisi & provenance jelas | ✅ | §2 baris `count`, `population`, `elapsed_hours` |
| Makna skor & kategori tidak menyesatkan | ✅ | dokumen metodologi §4, pedoman §6 |
| Keterbatasan metodologis transparan | ✅ | metodologi §7 (8 butir) |
| Pedoman operasional tidak melampaui sistem | ✅ | pedoman §7.2 (6 keputusan yang tidak didukung) |
| Tiga dokumen dibuat | ✅ | §4 |
| Tidak ada perubahan kode sumber atau data | ✅ | `git status` hanya berkas `PHASE1I_*.md` baru |

### 5.1 Regression test (verifikasi tidak ada regresi)

| Perintah | Hasil |
|---|---|
| `pytest` 4 berkas MCDA/SADD (1c, 1, 1h, 1fc) | **110 passed** |
| `npx vite build` | **built in 605 ms** |

### 5.2 Hash artefak model

| Artefak | SHA-256 (16 hex awal) |
|---|---|
| `dynamic_dnn_v20261209_060357.keras` | `5fed70321570443e` |
| `adm4_dnn_log1p.keras` | `6dfd7c59f3156f59` |

Tidak berubah.

---

## 6. Catatan tentang klaim yang sengaja tidak dibuat

Dokumentasi ini **tidak** menyatakan:

- akurasi atau validitas skor MCDA;
- bahwa kategori Kritis setara status darurat BNPB;
- bahwa WorldPop adalah jumlah penduduk terdampak;
- bahwa total KK Dukcapil adalah KK terdampak;
- bahwa fallback SADD tingkat induk adalah kebutuhan desa;
- bahwa sistem menyimpan riwayat snapshot historis;
- bahwa skor meningkatkan efektivitas distribusi pangan.

Semua klaim tersebut tidak didukung oleh kode maupun data yang tersedia.

---

## 7. Batas audit ini

- Audit bersifat **statis terhadap kode dan payload**; tidak ada uji lapangan.
- Angka contoh (`0.6667 → 0.98 → 0.15`) berasal dari eksekusi Phase 1G terhadap
  `calculate_priority_scores`, bukan dari data lapangan.
- Tidak ada perubahan perilaku produksi yang dilakukan atau disarankan untuk
  diterapkan pada fase ini.
