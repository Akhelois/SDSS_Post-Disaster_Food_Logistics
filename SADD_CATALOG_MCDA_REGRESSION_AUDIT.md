# SADD Catalog & MCDA Regression Audit

Tanggal: 2026-12-15
Mode: read-only audit + satu perbaikan yang diminta eksplisit (`dynamic DNN tidak tersedia`).
Artefak aktif: `v20261209_060357` (tidak diubah). Model/artefak, bobot MCDA, threshold,
preprocessing, dan data sumber tidak diubah.

## 0. Ringkasan keputusan

| Pertanyaan | Verdict | Bukti |
|---|---|---|
| Desa tanpa SADD ADM4 mendapat fallback? | Ya, dan benar | `fallback_for` → `provinsi ID82`, 214 baris |
| Fallback menyalin nilai provinsi ke desa? | **Tidak** | `items` kosong; baris hanya di `fallback.items` |
| Prediksi DNN desa ber-SADD | **Rusak → sudah diperbaiki** | 0 tersedia → 107/107 tersedia |
| Prediksi DNN baris fallback | **Rusak → sudah diperbaiki** | 0 dari 214 → 214 dari 214 |
| 214 baris = data desa? | Tidak, itu katalog induk | `level=provinsi`, `attributed_to=ID82` |
| Skor 0.9600 | Batas atas formula frontend | `0.18 + 0.78 = 0.96` |
| 80 KK / 320 jiwa | `sim_count` simulasi; `320 = 80×4` | `main.py:360`, `App.jsx:57` |

## 1. Katalog SADD — mengapa desa tidak dapat ADM4

`fact_needs` (batch `SADD-HTTP-COARSE-7a01eb60cdc6`, 122.762 baris) hanya memuat
**1.844 desa** ber-`granularity=adm4`, ditambah 3 kecamatan, 15 kabupaten, 34 provinsi.
`ID8204020015` (Desa Baru) **tidak ada** di dokumen itu — bukan bug pembacaan, memang
tidak dipublikasikan (`index_by_region` memuat 0 baris; diverifikasi dengan
`grep` baris `fact_households` = 0 untuk `ID82`).

Karena itu:

- `village_needs` → `status: no_records`, `local.items: []`.
- `build_allocation` (`region_allocation.py:674`) → jalur `no_records`, `items: []`,
  dan `fallback_for` (`needs_view.py:684`) menelusuri rantai
  desa→kecamatan→kabupaten→provinsi, berhenti di **provinsi `ID82`** dengan 214 baris.

### 1.1 Fallback benar, bukan penyamarataan

`_fallback_block` dan `fallback_for` menyimpan baris apa adanya dengan
`attributed_to` dan `level` milik leluhur. `build_allocation` (`:703-706`) menegaskan
leluhur tidak punya dampak terverifikasi sendiri: `affected_kk`/`damage_count`
dibiarkan `None`. Tidak ada nilai provinsi yang turun menjadi milik desa.

### 1.2 214 baris identik untuk seluruh desa satu provinsi

Diverifikasi: `ID8204020001`, `ID8204020002`, `ID8204020015`, `ID8201010001` → semuanya
`('provinsi','ID82',214)` dan **himpunan (kategori, subgroup, section, value, baseline)
identik** (`n=214`). Ini perilaku yang benar: satu katalog induk, dipakai bersama, tidak
diklaim sebagai kebutuhan desa. Masalahnya bukan duplikasi, melainkan **label**: tampilan
menulis "214 baris induk" — konsisten — tetapi prediksi yang menempel padanya tidak pernah
tersedia.

### 1.3 Fallback per kategori/subgroup/section/periode/unit

**Tidak.** `fallback_for` memakai satu kunci dedup:
`(category_code, subgroup_code, section)` (`needs_view.py:735-739`) — `horizon` dan
`unit` tidak ikut, dan seluruh rantai leluhur digabung jadi satu blok dengan `level`
dari **leluhur pertama yang punya baris**. Jadi fallback bersifat per-region, bukan
per-dimensi: satu kategori yang hanya ada di kabupaten tidak bisa diambil sementara
kategori lain dari provinsi.

### 1.4 Matriks 5 desa lintas provinsi

| ADM4 | Prov | Status | Baris ADM4 | Level fallback | Baris fallback | Prediksi tersedia | Sumber |
|---|---|---|---:|---|---:|---:|---|
| ID8204020015 | 82 | no_records | 0 | provinsi | 214 | **214/214** | SADD Prov. Maluku Utara (`ID82`) |
| ID1102011004 | 11 | published | 107 | — | 0 | **107/107** | SADD ADM4 (`ID11…`) |
| ID1202021018 | 12 | published | 107 | — | 0 | **107/107** | SADD ADM4 |
| ID3201010001 | 32 | no_records | 0 | provinsi | 214 | **214/214** | SADD Prov. (`ID32`) |
| ID7104030001 | 71 | published | 107 | — | 0 | **107/107** | SADD ADM4 |

Sebelum perbaikan kolom "Prediksi tersedia" bernilai **0** di kelima baris.

## 2. Root cause "prediksi DNN tidak tersedia"

Tiga fakta independen, semuanya terukur:

**Fakta 1 — gate fitur yang tidak sesuai kontrak latih.**
`region_allocation.py:807` mengirim `{"affected_kk": affected_kk, "damage_count": damage}`
yang bernilai `None` (tidak ada `fact_impact`); `dynamic_feature_gaps` lama menolak bila
**salah satu** dari empat fitur `None`. Seluruh 1.844 desa ber-SADD → `INPUT_UNAVAILABLE`.

**Fakta 2 — artefak dilatih dengan dua kolom konstan nol.**
`normalization` artefak aktif: `mean=[4113.53, 291.99, 0.0, 0.0]`,
`variance=[40311656, 1875141.6, 0.0, 0.0]`. `affected_kk` dan `damage_count` **varians
nol** → tidak pernah bervariasi saat latih (`impact_by_admin` default `{}`). Memberi nilai
non-nol di luar support: `affected_kk=500, damage_count=120` menggeser output hingga
**1.46e11**.

**Fakta 3 — ketersediaan fitur terukur.**
Dari 1.844 desa ber-SADD: `population` tersedia **1844**, `households` hanya **27**.
`build_training_dataset` hanya mengarantina baris bila **keduanya** kosong, lalu
zero-fill yang absen — jadi aturan inferensi harus sama.

### 2.1 Perbaikan yang diterapkan

`backend/services/region_prediction.py`:

| Simbol | Perubahan |
|---|---|
| `DYNAMIC_MEASURED` | baru: `("population","households")` — gate hanya pasangan ini |
| `DYNAMIC_TRAIN_CONSTANT` | baru: `("affected_kk","damage_count")` — selalu 0.0 |
| `dynamic_feature_gaps` | lolos bila **minimal satu** dari pasangan terukur ada |
| `dynamic_features_vector` | mengisi 0.0 untuk fitur absen/konstan, tanpa menyalin nilai dampak |
| `input_unavailable_reason` | pesan menyebut pasangan terukur, bukan empat fitur |
| `prediction_source` | `dynamic_fallback` → `dynamic_dnn` (label lama menyesatkan) |

`backend/tests/test_phase2y_dynamic_allocation.py::test_missing_damage_never_becomes_households`
diperbarui: `damage` tetap `null` di `inputs_basis`, tetapi baris kini servable.

Nilai dampak **tidak** dibuang: tetap tercatat di `provenance` dan `inputs_basis`; hanya
tidak masuk vektor karena artefak tidak punya support untuknya.

## 3. Keterbatasan artefak yang tersisa (bukan regresi)

- **132 dari 214 head selalu keluaran 0**, tak bergantung input (diverifikasi pada
  pop 500 / 3161.9 / 8000 / 58206). Ini sifat artefak, bukan bug pemanggilan.
- `population` ekstrem tetap masuk akal: pop 58.206 → maksimum 3.445; tidak ada
  output negatif/non-finite pada 1.370 prediksi sampel (min 0, median 0, p95 105.5, max 430).
- `SUPPORT` untuk jalur itemized (`damage_count` 1–240, `total_population` 3–1200) tidak
  menyentuh jalur dinamis; tidak diubah.
- Tidak ada artefak "Raw DNN" terpisah; hanya `dynamic_dnn_v20261209_060357.keras`.

## 4. MCDA — provenance setiap angka (contoh Desa Baru)

| Nilai tampilan | Asal terbukti | Verdict |
|---|---|---|
| Skor prioritas **0.9600** | `App.jsx:383` `0.18 + normalized*0.78` → plafon persis 0.96; backend `logistics.py` memakai `0.15+0.83` (plafon 0.98). Dua formula berbeda. | **Root cause: dua implementasi skor** |
| Pilar kerusakan **80 KK** | `main.py:340` `damage_count = int(row['count'])`; `:360-362` `sim_count = 25 + (desa_seed % 56)` (25–80) bila `damage_count < 10` | **Simulasi, bukan kerusakan terukur** |
| Pilar demografi **320 jiwa** | `App.jsx:338` `population = kk * AVG_KK_SIZE`, `AVG_KK_SIZE = 4` (`:57`) | **Estimasi KK×4**, bukan WorldPop; `320 = 80×4` terbukti |
| Waktu kritis **2,5 jam** | `main.py:434` `zone_elapsed_hours` dari `event_date`; `urgency = 1.0` untuk `elapsed ≤ 6` (`logistics.py:113`) | Konsisten |
| Validasi BMKG ShakeMap | `main.py:167-176` hanya `image_url` + `report_text`; tidak ada PGA/intensitas numerik yang masuk pilar | **Referensi visual, bukan bukti kerusakan** |

Tidak ada pelanggaran provenans yang terbukti pada pilar: intensitas BMKG tidak dipakai
sebagai jumlah bangunan, `damage_count` tidak dipakai sebagai KK terdampak, total
Dukcapil tidak dipakai sebagai KK terdampak (`region_allocation.py:637-642, 671`),
WorldPop ditandai `worldpop` dan tidak menggantikan KK
(`reconcile_dukcapil_worldpop` → `"KK Dukcapil tidak tersedia; WorldPop tidak dapat
menggantikan KK"`).

**Dua temuan nyata pada MCDA:**

1. **Dua formula skor** — `frontend/src/App.jsx:383` (`0.18..0.96`) vs
   `backend/services/logistics.py:151` (`0.15..0.98`). Skor 0.9600 adalah plafon
   frontend, bukan hasil backend.
2. **`sim_count` disajikan sebagai kerusakan** — `App.jsx:1450` menampilkan
   `{selectedZone.count} KK ({...} Unit)`; `count` sudah diganti `sim_count` untuk nilai
   < 10. Angka 80 KK adalah simulasi deterministik dari `md5(desa_idx)`, bukan kerusakan.

## 5. Perubahan yang direkomendasikan (belum diterapkan)

1. Satukan formula skor MCDA ke satu modul; frontend membaca `priority_score` backend
   alih-alih menghitung ulang (`App.jsx:380-410`).
2. Tandai `sim_count` secara eksplisit di UI sebagai simulasi (mis. `is_simulation`), dan
   jangan menampilkannya dengan label "KK (Unit)".
3. Fallback per-dimensi: sertakan `horizon`/`unit` pada kunci dedup, dan izinkan level
   berbeda per kategori (`needs_view.py:735`).
4. Retrain/keluarkan `affected_kk`+`damage_count` dari artefak, atau latih ulang dengan
   `fact_impact` nyata; 132 head konstan-nol perlu ditinjau sebelum klaim produksi.
5. Lengkapi `fact_households` ke luar Jawa Barat (hanya `ID32`; 27/1844 desa ber-SADD).
6. Perbaiki 2 tes pra-ada yang gagal: `test_phase2v_needs_downstream.py`
   (`test_item_count_follows_the_payload`, `test_missing_value_is_not_zero`) — kegagalan
   di jalur importer `needs_view`, tidak menyentuh `region_prediction`.
7. `test_phase2w_regional_identity.py` bergantung pada fixture hilang
   `backend/scratch/sadd_getdata5.json` (26 error `FileNotFoundError`).

## 6. Verifikasi yang dijalankan

| Perintah | Hasil |
|---|---|
| `pytest tests/test_phase2y_dynamic_allocation.py test_phase2ag_dynamic_sadd_coverage.py test_phase2u_sadd_dynamic.py test_dynamic_dnn_pipeline.py test_phase2af_fallback.py test_phase2ae_sadd_coverage.py` | **67 passed** |
| `region_prediction` edge cases (both-missing, pop-only, hh-only, NaN, empty, with-impact) | semua sesuai kontrak |
| `allocation_for_village('ID8204020015')` | `no_records`, fallback `provinsi/ID82`, **214/214 available** |
| `allocation_for_village('ID1102011004')` | `published`, **107/107 available** |
| Distribusi 1.370 prediksi | min 0, median 0, p95 105.5, max 430, 0 negatif, 0 non-finite |
| Pra-ada, tidak terkait: `test_phase2v_needs_downstream` | 2 failed (importer) |

Larangan dipatuhi: model/warisan `.keras`, bobot MCDA, threshold, preprocessing, data
sumber, dan `registry.json` tidak diubah; tidak ada training/benchmark ulang; tidak ada
commit/push.
