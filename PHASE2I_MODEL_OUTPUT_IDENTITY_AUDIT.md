# PHASE 2I — Model Output Identity Audit

Tanggal: 2026-12-16
Mode: audit read-only sebelum implementasi.

---

## 1. Ringkasan eksekutif

**Temuan utama:** 17 nilai "prediksi" pada dashboard **bukan keluaran model apa pun**.
`services/itemized_logistics.py` memuat `model/itemized_logistics_dl_model.h5`, yang
**tidak ada** di repositori. `model_loaded()` mengembalikan `False`, sehingga fungsi
jatuh ke cabang formula deklaratif. Formula itu **cocok persis untuk 823/823 zona**.

**Temuan kedua:** input yang dipakai formula (`affected_kk`) adalah `sim_count`, dan
`sim_count` adalah **angka simulasi** pada 677 dari 830 zona (`25 + (hash desa % 56)`).

**Temuan ketiga:** CNN hanya memproses 1 scene pasca-bencana, **tanpa pasangan
pra-bencana** (`0` pasangan lengkap dari 10 citra). Output mask tidak dapat
diatribusikan ke ADM4.

**Kesimpulan:** tidak ada hasil inferensi model yang sah untuk ditampilkan per desa.
Bagian UI yang menampilkannya sebagai prediksi model harus dikoreksi.

---

## 2. Jalur inferensi DNN yang sebenarnya

### 2.1 Artefak

| Artefak | Keberadaan | Ada di kode | Dipakai payload |
|---|---|---|---|
| `model/model_logistics.h5` (47.633 param, 7→17) | **ada** | `region_prediction.ARTIFACT` | **tidak** |
| `model/itemized_logistics_dl_model.h5` | **TIDAK ADA** | `itemized_logistics.H5_MODEL_PATH` | dipanggil, gagal dimuat |
| `dynamic_dnn_v20261209_060357.keras` | ada | registry | tidak |

`main.py:830` memanggil `from services.itemized_logistics import predict_itemized_logistics_batch`
— bukan `region_prediction`, bukan `dynamic_dnn`.

### 2.2 Alur

```
main.py:830  predict_itemized_logistics_batch(batch_records)
  └─ itemized_logistics.py:147  model = _load_model()
       └─ :48  if os.path.exists(H5_MODEL_PATH)  →  False
       └─ returns None
  └─ :174  if model is not None:  →  False
  └─ :192  else:               →  FORMULA FALLBACK
```

`model_loaded()` diuji langsung: **`False`**.

### 2.3 Formula fallback (itemized_logistics.py:192-211)

```python
akk = affected_kk; dur_fac = emergency_duration / 10.0
beras_kg   = akk * 5.0 * dur_fac
minyak_ltr = akk * 1.0 * dur_fac
gula_kg    = akk * 1.0 * dur_fac
indomie    = akk * 5 * dur_fac
(roma_sari, malkist, kelapa, marie, sarden, kornet, susu_fc, susu_dancow) = akk * 1 * dur_fac
(matras, kasur_lipat, kompor, karpet, kipas) = akk
```

**Verifikasi:** 823 dari 823 zona cocok dengan formula ini pada toleransi 0,011.
Tidak ada satu pun zona yang menyimpang.

---

## 3. Asal `affected_kk` — simulasi

`main.py:836-846`:

```python
sc = z.get('sim_count', z.get('count', 1))
...
'damage_count': sc,
'affected_kk': sc,
```

`sim_count` dibentuk di `main.py:449-452`:

```python
sim_count = damage_count
if sim_count < 10:
    sim_count = 25 + (desa_seed % 56)
```

### 3.1 Distribusi

| Kondisi | Jumlah zona |
|---|---:|
| `sim_count != count` (simulasi diterapkan) | **677** (count < 10) |
| `sim_count == count` (observed) | **153** |
| Total zona berskor | 830 |

Provenance di payload sendiri menyatakannya:
`'sim_count': 'simulation', 'sim_rule': '25 + (desa_seed % 56) applied below 10; applied'`.

### 3.2 Bukti output digerakkan simulasi

Ambil 486 zona dengan `count = 1` (semua observed, satu titik laporan):

| Fakta | Nilai |
|---|---|
| `sim_count` berbeda | **56** nilai berbeda |
| `beras_kg` berbeda | **56** nilai berbeda |

Desa dengan **satu** titik laporan menghasilkan `beras_kg` 150, 155, 190, 195, 539, …
Perbedaan itu **tidak** berasal dari laporan, melainkan dari `hash(desa)`.

### 3.3 Uji sensitivitas model nyata (untuk konteks)

`model_logistics.h5` diuji pada 8 varian input dari satu basis:

| Perubahan | Δ beras (maks) |
|---|---:|
| population ×10 | 359,80 |
| population ×100 | 905,09 |
| duration 16→3 | 762,48 |
| vulnerability 0,89→0,1 | 135,42 |
| damage 98→99 | 8,08 |
| disaster_type | 12,81 |
| severity | 8,26 |

Model **memang responsif**. Namun model itu tidak dipanggil oleh payload.

### 3.4 Mengapa output berulang

| Ukuran | Nilai |
|---|---:|
| Tensor input unik | **492** |
| Vektor output unik | **102** |
| `damage_count` unik | 102 |
| Grup `damage_count` → >1 output | **0 dari 102** |

Output **sepenuhnya ditentukan oleh `affected_kk` (= `sim_count`)** dan `duration`
(yang juga turunan `sim_count`: `7 + sim/10`). Populasi, tipe bencana, severity,
dan vulnerability **tidak** memengaruhi hasil formula.

Jadi 476 tensor berbeda → 102 output bukan "kebetulan model", melainkan **konsekuensi
aritmetika formula**: banyak zona berbagi `sim_count` yang sama.

---

## 4. Tabel audit 10 desa

| Desa | ADM4 | count | sim_count | damage_count | affected_kk | total_population | pop source | disaster | sev | dur | vuln | beras_kg | matras_pcs |
|---|---|---:|---:|---:|---:|---:|---|---|---:|---:|---:|---:|---:|
| Benangin 5 | ID6205040007 | 98 | 98 | 98 | 98 | 441.0 | estimated_from_report_points | Kebakaran Hutan | 2 | 16 | 0.89 | 784.0 | 98 |
| Cipageran | ID3277030004 | 2 | 33 | 33 | 33 | 9.0 | estimated_from_report_points | Banjir | 3 | 10 | 0.465 | 165.0 | 33 |
| Tambakreja | ID3301710001 | 1 | 38 | 38 | 38 | 4.0 | estimated_from_report_points | Banjir | 4 | 10 | 0.49 | 190.0 | 38 |
| Senyiur | ID6404010001 | 220 | 220 | 220 | 220 | 990.0 | estimated_from_report_points | Kebakaran Hutan | 2 | 29 | 1.0 | 3190.0 | 220 |
| Simpang Tiga Jaya | ID1602030027 | 88 | 88 | 88 | 88 | 396.0 | estimated_from_report_points | Kebakaran Hutan | 2 | 15 | 0.84 | 660.0 | 88 |
| Sungai Cabang | ID6201060001 | 715 | 715 | 715 | 715 | 698.0 | WorldPop | Kebakaran Hutan | 2 | 30 | 1.0 | 10725.0 | 715 |
| Baru | ID8204020015 | 4 | 80 | 80 | 80 | 18.0 | estimated_from_report_points | Banjir | 4 | 15 | 0.7 | 600.0 | 80 |
| Alaku | ID9401020009 | 94 | 94 | 94 | 94 | 254.0 | WorldPop | Kebakaran Hutan | 2 | 16 | 0.87 | 752.0 | 94 |
| Bumi Harapan | ID7203042004 | 3 | 55 | 55 | 55 | 13.0 | estimated_from_report_points | Banjir | 3 | 12 | 0.675 | 330.0 | 55 |
| Merapun | ID6405010001 | 5 | 59 | 59 | 59 | 22.0 | estimated_from_report_points | Kebakaran Hutan | 2 | 12 | 0.695 | 354.0 | 59 |

**Perhatikan kolom `count` vs `affected_kk`:** Baru punya 4 titik laporan tetapi
`affected_kk = 80` (simulasi). Bumi Harapan: 3 titik → 55 KK. Merapun: 5 titik → 59 KK.

**Nilai bukan nol palsu:** semua angka berasal dari aritmetika nyata, tetapi
**inputnya bukan pengukuran kerusakan**.

### 4.1 Status validitas per desa

| Desa | Status |
|---|---|
| Benangin 5, Senyiur, Simpang Tiga Jaya, Sungai Cabang, Alaku | input = jumlah titik laporan (observed), tetapi masih formula |
| Cipageran, Tambakreja, Baru, Bumi Harapan, Merapun | input = simulasi |
| **Semua** | **bukan keluaran model** |

---

## 5. Audit CNN

### 5.1 Pasangan citra

| scene_id | pre | post |
|---|---|---|
| evt_6.0s_106.8e_20260619 | ✅ | — |
| evt_6.2s_106.3e_20260619 | ✅ | — |
| evt_6.5s_106.8e_20260619 | — | ✅ |
| evt_6.5s_107.3e_20260619 | ✅ | — |
| evt_7.0s_107.5e_20260803 | ✅ | — |
| evt_7.0s_112.2e_20260621 | ✅ | — |
| evt_7.5s_112.2e_20260621 | ✅ | — |
| evt_7.5s_112.7e_20260620 | ✅ | — |
| evt_8.1s_113.7e_20260623 | ✅ | — |
| evt_8.6s_116.2e_20260620 | ✅ | — |

**Pasangan lengkap: 0.** Satu-satunya `post` tidak punya `pre` dengan `scene_id` yang sama.

### 5.2 Akibat pada inferensi

`prediction.py:93-95`:

```python
if pre_img_path and os.path.exists(pre_img_path):
    combined = np.concatenate([pre_img, post_img], axis=-1)
else:
    combined = np.concatenate([post_img, post_img], axis=-1)
```

Kanal pra-bencana diisi citra pasca-bencana → **tidak ada perbedaan temporal yang bisa
dideteksi**. Hasil 65.310/65.536 piksel (99,66%) adalah konsekuensi input semacam itu.

**Status: `INPUT_PAIR_INVALID`.** Angka ini tidak boleh dibaca sebagai kerusakan.

### 5.3 Atribusi ADM4

Record CNN di GeoJSON (`source=null`, `scene_id=evt_7.0s_107.5e_20260803`) punya
`ADM4_PCODE=ID3204050003` dan `confidence` 0,3774/0,3837. Namun:

- Scene yang berbeda di `input/` (`evt_6.5s_106.8e_20260619`)
- Hanya 2 titik, bukan mask per desa
- Mask tidak pernah disimpan per ADM4

**Tidak ada output CNN yang dapat diatribusikan ke desa tertentu.**

---

## 6. Jawaban atas pertanyaan audit

| Pertanyaan | Jawaban |
|---|---|
| Apakah output DNN benar-benar berbeda sesuai input desa? | **Tidak.** Berbeda hanya karena `affected_kk` (simulasi), bukan karena input desa yang bermakna. |
| Desa mana yang valid / tidak valid? | Semua tidak valid sebagai output model. 153 zona memakai `count` observed, 677 memakai simulasi. |
| Apakah ada hasil berulang karena pipeline? | **Ya.** 476 tensor → 102 output; `damage_count` tunggal menentukan satu output. |
| Mengapa nilai tertentu sama? | Formula hanya memakai `affected_kk` dan `duration`; semua fitur lain diabaikan. |
| Informasi global yang dipisahkan? | Lihat laporan implementasi §3. |
| Status CNN setelah audit pasangan? | `INPUT_PAIR_INVALID`, 0 pasangan, tidak dapat diatribusikan ke ADM4. |
| Apakah prediksi dapat dipercaya? | **Tidak.** Bukan keluaran model, dan inputnya simulasi pada mayoritas zona. |

---

## 7. Keputusan audit

**Bagian implementasi yang menampilkan 17 nilai sebagai "prediksi model" harus
dikoreksi**, bukan dipaksakan. Yang dipertahankan: nilai numeriknya tetap ditampilkan
(faktual dan dapat direproduksi), tetapi dilabeli sebagai **formula cadangan** dengan
input yang dinyatakan jelas, dan tidak diklaim sebagai inferensi model.

Metrik akurasi tetap **tidak ditampilkan** karena tidak ada ground truth.

---

## 8. Rekomendasi (belum diterapkan)

| # | Rekomendasi | Dampak |
|---|---|---|
| 1 | Sediakan `model/itemized_logistics_dl_model.h5` (atau arahkan ke `model_logistics.h5`) | 17 nilai menjadi keluaran model sesungguhnya |
| 2 | Hentikan pemakaian `sim_count` sebagai `affected_kk` | output tidak lagi digerakkan hash desa |
| 3 | Sediakan pasangan citra pra/post per scene | CNN dapat mendeteksi perubahan |
| 4 | Simpan mask per scene + atribusi ADM4 | hasil CNN per desa menjadi mungkin |
| 5 | Sediakan label ground truth | metrik akurasi dapat dihitung |

Semua rekomendasi memerlukan persetujuan; Phase 2I tidak mengubah kode model atau
formula mana pun.
