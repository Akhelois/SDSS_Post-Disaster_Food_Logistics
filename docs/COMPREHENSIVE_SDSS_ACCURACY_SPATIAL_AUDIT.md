# Audit Akurasi dan Validasi Spasial SDSS Post-Disaster Food Logistics

Tanggal audit: 2026-12-15
Mode: read-only terhadap source code, model, dataset, dan konfigurasi proyek.
Cakupan: seluruh 81.912 desa pada registry administrasi; periode pemeriksaan kejadian bencana 2020–2025.

## 1. Executive Summary

Audit menemukan bahwa rantai bukti dari kejadian bencana sampai kebutuhan logistik belum terverifikasi secara menyeluruh. Ringkasan temuan utama:

- Registry administrasi sehat: 81.912 ADM4 unik, 0 geometri kosong atau tidak valid, 0 kode duplikat, 0 duplikat geometri, dan tidak ada ketidakkonsistenan prefiks kode ADM4–ADM3–ADM2–ADM1.
- Dataset kejadian yang tersedia hanya berisi tanggal 2026, bukan 2020–2025. Periode audit tidak dapat dinyatakan tervalidasi terhadap sumber tersebut.
- Dari 12.179 titik kejadian, 1.171 (1,43%) dapat dikaitkan ke desa (CONFIRMED), 9.818 (11,98%) hanya sampai kecamatan (PROBABLE), dan 70.923 (86,58%) tidak cocok (NOT_MATCHED). Ini bukan bukti bahwa desa-desa tersebut tidak pernah terdampak; ini keterbatasan pencocokan.
- Bukti permukiman sangat tipis: footprint bangunan hanya 0,61 km² di 44 desa, dan 0 titik kejadian berada di dalam footprint.
- Akurasi segmentasi kerusakan belum terverifikasi: tidak ada GeoTIFF keluaran dan direktori label ground truth kosong.
- Prediksi Dynamic DNN dijalankan dengan fitur `affected_kk` dan `damage_count` diisi 0 ketika tidak tersedia, bukan dibiarkan hilang. Ini bertentangan dengan aturan bahwa input yang tidak tersedia tidak boleh diganti angka.
- Dashboard menggunakan jumlah kerusakan sebagai "KK terdampak" dan menampilkan catatan sumber yang tidak sesuai dengan formula yang benar-benar dipakai.

## 2. Scope dan Batasan Audit

Yang diperiksa:

- Registry administrasi 81.912 desa: kode, nama, hierarki, geometri, CRS, luas.
- Dataset kejadian bencana yang tersimpan di proyek dan keterkaitannya dengan ADM4.
- Dataset permukiman, footprint bangunan, land cover, dan hasil segmentasi kerusakan.
- Model segmentasi, model Dynamic DNN, target registry, dan artefak aktif.
- Sumber populasi: WorldPop, Dukcapil, SADD InaLogPal, dan dampak bencana.
- Jalur agregasi dashboard dan Detail Alokasi.

Batasan:

- Audit tidak mengunduh dataset eksternal dan tidak memanggil API produksi.
- Tidak ada retraining atau perubahan model.
- Kesimpulan akurasi hanya boleh diambil jika ada ground truth pembanding. Untuk sebagian besar desa, ground truth tidak tersedia.
- Data yang tidak tersedia dicatat sebagai tidak tersedia, bukan nol.

## 3. Dataset dan Sumber yang Benar-benar Tersedia

| Sumber | Baris | Cakupan | Catatan |
|---|---:|---|---|
| Registry administrasi | 81.912 | 34 provinsi, 522 kabupaten/kota, 7.069 kecamatan | ADM4 unik, geometri valid |
| WorldPop | 81.916 | 81.912 ADM4 (4 duplikat), tahun 2025 | Sum 284.334.815 jiwa |
| Dukcapil (`fact_households`) | 17.871 | 5.957 desa (7,27%), hanya prefiks ID32 | Periode 2020, 2022, 2023; tidak ada 2021 |
| SADD InaLogPal | 122.762 | ADM4 1.844 desa; ADM3 3 kode; ADM2 15; ADM1 34 | 214 target; 54.149 nilai nol (44,1%) |
| Kejadian bencana (`sdss_result.geojson`) | 12.179 | NASA FIRMS 11.395, BMKG 651, PetaBencana 131, sumber null 2 | Semua tanggal 2026-08-23 s.d. 2026-12-14 |
| Footprint bangunan (cache) | 3.692 bangunan | 76 tile, 44 desa, 0,61 km² | Median 89 m² per bangunan |
| Ground truth segmentasi | 0 | `data/citra/labels` kosong | Tidak ada GeoTIFF keluaran |

Tidak tersedia: label ground truth segmentasi, GeoTIFF hasil segmentasi, dataset kejadian periode 2020–2025.

## 4. Metodologi Pemeriksaan

- Identitas: cek keunikan kode, duplikasi geometri, konsistensi prefiks hierarki, tipe geometri, CRS, dan sebaran luas.
- Kejadian: titik kejadian diuji terhadap poligon desa (point-in-polygon, STRtree), lalu dicocokkan ke tingkat kecamatan jika tidak berada di dalam desa.
- Permukiman: footprint bangunan diiriskan dengan batas desa dan dengan titik kejadian.
- Model: membaca registry, artefak aktif, metrik tersimpan, dan melakukan uji sensitivitas fitur tanpa mengubah bobot.
- Logistik: membandingkan nilai dashboard, SADD, dan prediksi DNN pada wilayah yang sama; perhitungan MAPE/MAE hanya dilakukan jika target, satuan, periode, dan wilayah sebanding.
- Setiap kegagalan data dicatat sebagai status, bukan dianggap nol.

Status yang dipakai: VERIFIED, PARTIALLY_VERIFIED, UNVERIFIED, FAILED, NOT_APPLICABLE.

## 5. Audit Identitas dan Geometri

Status: VERIFIED untuk identitas kode; PARTIALLY_VERIFIED untuk geometri.

- 81.912 ADM4, seluruhnya unik. Tidak ada kode duplikat.
- Tipe geometri: Polygon 78.857, MultiPolygon 3.055.
- 0 geometri kosong, 0 geometri tidak valid, 0 pasangan geometri duplikat.
- Tidak ada pasangan batas yang overlap melebihi ambang pemeriksaan.
- Ketidakkonsistenan prefiks ADM4 terhadap ADM3, ADM2, dan ADM1: 0.
- Luas: median 5,675 km², minimum 4,9e-9 derajat persegi (12 poligon sangat kecil), maksimum 5.047 km².
- Rentang koordinat: lon 95,011–141,019; lat -11,008–6,077.
- CRS konsisten; registry berlaku per 2020-04-01 dengan tanggal data 2019-12-20.

Temuan yang bukan kesalahan data:

- 7.342 nama desa lengkap yang identik muncul lebih dari sekali, dan 27.268 desa memiliki nama yang sama dengan desa lain. Nama tidak boleh dipakai sebagai identitas; kode ADM4 wajib dipakai.
- 12 poligon sangat kecil perlu dicek apakah akibat kesalahan digitasi, tetapi tidak diperbaiki dalam audit.

## 6. Audit Kejadian Bencana

Status: UNVERIFIED untuk periode 2020–2025; PARTIALLY_VERIFIED untuk keterkaitan titik–desa.

Klasifikasi seluruh 81.912 desa:

| Status | Jumlah desa | Persentase |
|---|---:|---:|
| CONFIRMED (titik kejadian di dalam poligon desa) | 1.171 | 1,43% |
| PROBABLE (bukti hanya di tingkat kecamatan) | 9.818 | 11,98% |
| NOT_MATCHED (tidak ada kejadian cocok) | 70.923 | 86,58% |
| UNVERIFIED | 0 | 0% |
| DATA INSUFFICIENT | 0 | 0% |

Temuan pada dataset kejadian:

- Seluruh 12.179 fitur bertanggal 2026-08-23 sampai 2026-12-14. Jumlah kejadian pada 2020–2025: 0. Pernyataan "periode 2020–2025 tervalidasi" tidak boleh dibuat.
- 12.177 fitur tidak memiliki atribut ADM4.
- Hanya 1.171 koordinat unik dari 12.179 titik; maksimum satu identitas kejadian dicatat 221 kali.
- 20 titik berada di luar seluruh poligon desa.
- Sumber kejadian adalah deteksi hazard (NASA FIRMS = anomali termal, BMKG, PetaBencana), bukan inventaris kerusakan. Titik panas kebakaran tidak sama dengan desa terdampak.
- Hanya 2 titik berasal dari alur segmentasi.

NOT_MATCHED bukan bukti tidak terjadi bencana. Ini menunjukkan keterbatasan dataset kejadian dalam proyek.

## 7. Audit Permukiman dan Penggunaan Lahan

Status: UNVERIFIED; kategori permukiman hanya BUILT_UP_ONLY pada sebagian kecil desa.

| Metrik | Nilai |
|---|---:|
| Desa dengan footprint bangunan | 44 dari 81.912 (0,05%) |
| Luas footprint total | 0,61 km² |
| Jumlah bangunan | 3.692 |
| Titik kejadian di dalam footprint | 0 |
| Desa dengan bukti RESIDENTIAL_CONFIRMED | 0 |
| Desa dengan BUILT_UP_ONLY | 44 |
| Desa NO_SETTLEMENT_EVIDENCE | 81.868 |
| Desa DATA_INSUFFICIENT | Tidak dapat dipisahkan untuk desa lain |

- Cakupan footprint terhadap luas desa sangat kecil (rata-rata sekitar 0,0537% pada desa yang memiliki footprint), sehingga sebagian besar desa tidak memiliki bukti permukiman sama sekali.
- Area terbangun tidak otomatis berarti rumah. Bangunan nonhunian tidak dapat dipisahkan tanpa data fungsi bangunan.
- Tidak ada data land cover per kelas yang dapat dipakai untuk memisahkan sawah, perkebunan, hutan, badan air, dan permukiman secara kuantitatif dalam audit ini.

## 8. Audit Model Segmentasi

Status: UNVERIFIED.

- Artefak segmentasi aktif tidak menghasilkan keluaran GeoTIFF yang tersimpan. 0 file GeoTIFF ditemukan.
- Direktori label `data/citra/labels` kosong; hanya ada 10 file input citra. Tanpa ground truth, Dice, IoU, precision, recall, F1, dan confusion matrix tidak dapat dihitung secara sah.
- Angka Dice maksimum 0,62 hanya berasal dari nama checkpoint, bukan evaluasi ulang terhadap data pembanding. Angka tersebut tidak boleh dianggap akurasi model aktif.
- Keterkaitan hasil segmentasi ke ADM4 hanya terbukti untuk 2 titik kejadian yang berasal dari alur segmentasi.

Yang dapat dinyatakan:

- Akurasi model pada dataset pengujian: tidak dapat diverifikasi.
- Kesesuaian spasial hasil prediksi: hanya sebagian kecil yang dapat ditelusuri.
- Kebenaran kerusakan aktual di lapangan: tidak tersedia bukti.

## 9. Audit Prediksi Logistik

Status: FAILED untuk sebagian aturan input; UNVERIFIED untuk akurasi.

Registry Dynamic DNN:

- Versi aktif: `v20261209_060357`.
- Target yang didukung: 214.
- Artefak aktif ada (793.792 byte) dan dimuat secara lazy.
- Metrik tersimpan per target: seluruhnya n_test 46; median MAE 1,12; maksimum 25.596.060; 90 target dengan MAE tepat 0 (label bencana konstan nol), 32 target dengan MAE > 1.000, 3 target dengan MAE > 1.000.000.

Temuan kritis:

- `region_allocation.py` mengisi fitur prediksi `affected_kk = 0.0` dan `damage_count = 0.0` ketika tidak tersedia; `region_prediction.py` memakai `float(dyn.get("affected_kk") or 0.0)`. Input yang tidak tersedia diubah menjadi nol, bukan dibiarkan hilang.
- Uji sensitivitas: mengubah households dari 100 menjadi 1.000 mengubah 84 dari 214 target (maksimum Δ 67,2). Dengan seluruh fitur nol, 81 dari 214 target tetap menghasilkan keluaran bukan nol (contoh air minum estimasi 208,4). Artinya prediksi dapat tampak valid walaupun tidak ada input.
- Tidak ada bukti bahwa nilai SADD disalin ke kolom prediksi, tetapi 116 dari 214 prediksi bernilai nol untuk desa tanpa record, dan status input tidak dibedakan dari prediksi nol yang sah.
- MAE 2,24e9 yang muncul saat membandingkan prediksi dengan nilai fallback provinsi tidak sebanding (satuan dan tingkat administratif berbeda); angka itu tidak dipakai sebagai ukuran akurasi.
- 2 dari 25 test pada `tests/test_phase2y_dynamic_allocation.py` gagal (`test_dukcapil_total_is_not_the_affected_count`, `test_prediction_bound_to_village_and_item`), menunjukkan semantik pemetaan data belum konsisten.

## 10. Audit SADD, Dukcapil, dan WorldPop

Status: PARTIALLY_VERIFIED untuk sumber; FAILED untuk pelabelan silang.

| Sumber | Nilai | Arti yang sah |
|---|---|---|
| WorldPop | 81.912 desa, sum 284,33 juta jiwa, 2025 | Estimasi populasi, bukan jumlah KK |
| Dukcapil | 5.957 desa, 17.871 baris, sum 48,9 juta KK, ID32 saja | KK administratif, bukan KK terdampak |
| SADD | 122.762 baris, 214 target | Referensi kebutuhan; tingkat induk bukan kebutuhan desa |
| Dampak bencana | 12.179 titik 2026 | Bukti hazard, bukan jumlah kerusakan bangunan |

- SADD tingkat desa hanya tersedia di 1.844 desa (2,25%). Tingkat provinsi mencakup seluruh provinsi, sehingga nilai induk selalu dapat ditemukan; nilai itu adalah referensi, bukan kebutuhan desa.
- Dukcapil hanya mencakup Jawa Barat. Untuk desa di luar Jawa Barat, KK Dukcapil tidak tersedia.
- Contoh tidak konsisten: Sumur Batu `ID3201140004` memiliki 2.833 KK Dukcapil 2023 tetapi populasi WorldPop 283 jiwa; Warasiwa `ID8103141001` memiliki 1.000 KK dan populasi 4.100. Rasio KK terhadap populasi tidak konsisten antar desa dan perlu diverifikasi.
- Nilai Aku Minum provinsi Jawa Barat: estimasi 7.184.292.864 Liter; bencana 4.585.140 Liter. Angka provinsi tidak boleh diperlakukan sebagai kebutuhan desa.
- SADD memiliki 54.149 nilai nol (44,1%). Nol pada sumber harus dibedakan dari tidak tersedia.

## 11. Hasil Audit Seluruh 81.912 Desa

Rekapitulasi cakupan per tahapan:

| Tahapan | Desa dengan data | Persentase | Status |
|---|---:|---:|---|
| Identitas ADM4 valid | 81.912 | 100% | VERIFIED |
| Bukti kejadian di tingkat desa | 1.171 | 1,43% | PARTIALLY_VERIFIED |
| Bukti kejadian tingkat kecamatan | 9.818 | 11,98% | PROBABLE |
| Bukti permukiman (bangunan hunian) | 0 | 0% | UNVERIFIED |
| Bukti area terbangun | 44 | 0,05% | BUILT_UP_ONLY |
| Hasil segmentasi tersimpan | Tidak ada GeoTIFF | 0% | UNVERIFIED |
| Ground truth segmentasi | 0 | 0% | NOT_APPLICABLE |
| Data Dukcapil | 5.957 | 7,27% | PARTIALLY_VERIFIED |
| Data SADD tingkat desa | 1.844 | 2,25% | PARTIALLY_VERIFIED |
| Data SADD tingkat induk | Seluruh desa dapat mencapai provinsi | 100% referensi | PARTIALLY_VERIFIED |
| Populasi WorldPop | 81.912 | 100% | PARTIALLY_VERIFIED |
| Prediksi logistik | 777 zona dashboard | 0,95% | UNVERIFIED |

Catatan penting:

- 81.912 desa tidak berarti 81.912 desa terdampak bencana. Hanya 1.171 desa yang memiliki bukti titik kejadian di dalam batasnya.
- Data yang tidak tersedia tidak dihitung sebagai nol dan tidak dihitung sebagai tervalidasi.
- Dashboard menampilkan 777 zona dengan nilai itemized, tetapi alokasi dashboard kosong (`allocation_nonempty = 0`).

## 12. Daftar Temuan Kritis

| ID | Temuan | Bukti | Status |
|---|---|---|---|
| C1 | Dataset kejadian tidak mencakup 2020–2025 | Seluruh tanggal 2026-08-23 s.d. 2026-12-14 | FAILED |
| C2 | Fitur `affected_kk` dan `damage_count` diisi 0 saat tidak tersedia | `region_allocation.py`, `region_prediction.py` | FAILED |
| C3 | Prediksi dapat bukan nol walaupun seluruh fitur nol | 81 dari 214 target | FAILED |
| C4 | Tidak ada ground truth segmentasi | Direktori label kosong, 0 GeoTIFF | UNVERIFIED |
| C5 | Tidak ada titik kejadian di dalam footprint bangunan | 0 dari 12.179 | UNVERIFIED |
| C6 | Dashboard menyamakan jumlah kerusakan dengan KK terdampak | total_kk 12.070 = total_damage 12.070 | FAILED |
| C7 | Catatan sumber dashboard tidak sesuai formula aktual | Populasi = min(WorldPop, count×4,5) atau count×4, dilabeli "Estimasi KK" | FAILED |
| C8 | Jumlah KK sintetis dipakai | sim_count = 25 + seed%56 untuk damage_count < 10 | FAILED |
| C9 | Model itemized tidak ada, fallback aritmetika dipakai tanpa label | `itemized_logistics_dl_model.h5` tidak ditemukan | UNVERIFIED |
| C10 | Dukcapil hanya Jawa Barat | 5.957 desa, prefiks ID32 | PARTIALLY_VERIFIED |
| C11 | Rasio KK terhadap populasi tidak konsisten | Sumur Batu 2.833 KK vs 283 jiwa | UNVERIFIED |
| C12 | Dua test semantik alokasi gagal | `tests/test_phase2y_dynamic_allocation.py` | FAILED |

## 13. Daftar Desa yang Perlu Verifikasi Lapangan

Sampel dipilih untuk mewakili kondisi berbeda; ini bukan validasi seluruh desa.

| ADM4 | Desa | Alasan |
|---|---|---|
| ID3201140004 | Sumur Batu (Bogor) | SADD desa tidak ada, fallback provinsi; Dukcapil 2.833 KK tetapi populasi 283 |
| ID8103141001 | Warasiwa (Maluku Tengah) | SADD tingkat desa ada (107 item), Dukcapil tidak tersedia |
| ID3201271005 | Cokop | Zona dengan prediksi model dan waktu muat tercatat |
| ID3201210003 | Nanggewer Mekar | Satu-satunya desa dengan irisan kejadian dan footprint |
| ID6201060001 | Sungai Cabang (Kalteng) | Populasi WorldPop 698 lebih kecil dari count×4 |
| ID1602020028 | Makarti Mulya (Sumsel) | Zona "Estimasi KK" dengan populasi hasil cap |
| ID3201130001 | Sukajaya (Bogor) | Menampilkan referensi provinsi dan prediksi "Input belum tersedia" |

## 14. Keterbatasan Data

- Dataset kejadian hanya periode 2026 dan berasal dari deteksi hazard, bukan laporan kerusakan.
- Tidak ada ground truth segmentasi, sehingga akurasi model tidak dapat diukur.
- Footprint bangunan mencakup 44 desa saja.
- Dukcapil hanya Jawa Barat dan tidak memiliki periode 2021.
- SADD didominasi nilai nol dan hanya 2,25% desa memiliki data tingkat desa.
- Tidak ada data lapangan jumlah KK terdampak.
- Pengukuran waktu bergantung pada mesin dan cache proses; hasil dapat berbeda antar lingkungan.

## 15. Kesimpulan Kesiapan SDSS

Kesiapan: BELUM SIAP untuk klaim akurasi end-to-end.

Yang sudah kuat:

- Registry administrasi lengkap dan konsisten.
- Model Dynamic DNN memiliki registry target dan artefak aktif yang dapat dimuat.
- Sumber data terpisah secara struktur (WorldPop, Dukcapil, SADD, kejadian).

Yang belum memenuhi syarat:

- Bukti kejadian tidak mencakup periode audit dan tidak membuktikan dampak tingkat desa.
- Bukti permukiman dan kerusakan belum cukup untuk menghubungkan kejadian ke bangunan hunian.
- Akurasi segmentasi dan prediksi logistik belum terverifikasi terhadap ground truth.
- Input yang hilang masih diganti nol dalam prediksi.
- Dashboard mencampur jumlah kerusakan dengan KK terdampak dan mengambil populasi sintetis.

Kesimpulan: sistem dapat dijalankan, tetapi belum dapat dinyatakan akurat untuk setiap desa di Indonesia. Klaim akurasi hanya boleh dibuat untuk komponen yang memiliki bukti pembanding.

## 16. Rekomendasi Pemeriksaan Lanjutan

1. Lengkapi dataset kejadian untuk 2020–2025 dengan identitas kejadian unik dan atribut kode wilayah resmi.
2. Bedakan bukti kejadian di tingkat desa, kecamatan, dan kabupaten; jangan menyimpulkan dampak desa dari lokasi kabupaten.
3. Jangan pernah mengisi fitur yang tidak tersedia dengan nol; kembalikan status "Input belum tersedia" per target.
4. Sediakan ground truth segmentasi dan hitung ulang Dice, IoU, precision, recall, dan F1 terhadap artefak aktif.
5. Perluas footprint bangunan dan pisahkan bangunan hunian dari nonhunian.
6. Pisahkan kolom KK terdampak, jumlah kerusakan, dan estimasi populasi; hentikan penggunaan jumlah kerusakan sebagai KK.
7. Hapus angka KK sintetis atau beri label eksplisit sebagai simulasi.
8. Tampilkan metadata sumber per zona: sumber populasi, periode, nilai, sumber KK, dan formula yang benar-benar dipakai.
9. Selesaikan dua test semantik alokasi yang gagal sebelum menyatakan fitur selesai.
10. Untuk SADD, selalu tampilkan tingkat administratif sumber dan jangan memperlakukan nilai induk sebagai kebutuhan desa.

## Verifikasi Akhir Audit

- Tidak ada source code yang diubah selama audit; `git status` hanya menunjukkan tiga file output yang sudah berubah sebelum audit dimulai.
- Tidak ada model yang diubah atau dilatih ulang.
- Tidak ada dataset atau integration store yang diubah.
- Skrip sementara audit telah dihapus.
- Hanya satu file laporan Markdown yang dibuat, yaitu dokumen ini.
