# Pedoman Interpretasi Operasional Skor MCDA SDSS

**Untuk:** BNPB, BPBD, Bapanas
**Berlaku untuk:** snapshot `1h.1` dan seterusnya
**Dasar:** `PHASE1I_MCDA_METHODOLOGY_DOCUMENTATION.md`

---

## 0. Aturan tunggal yang harus diingat

> **Skor MCDA menjawab "zona mana yang lebih dulu dipantau di antara zona lain pada
> snapshot ini", bukan "berapa banyak bantuan yang dibutuhkan".**

Jika satu kalimat hanya boleh diingat, itu kalimatnya.

---

## 1. Empat hal berbeda yang sering tertukar

| # | Hal | Sumber yang sah |
|---|---|---|
| 1 | **Prioritas spasial** — zona mana yang dipantau lebih dulu | Skor MCDA |
| 2 | **Kebutuhan komoditas** — apa dan berapa yang dibutuhkan | Katalog SADD (`fact_needs`) |
| 3 | **Jumlah penerima bantuan** — siapa dan berapa KK/jiwa | Data dampak terverifikasi (`fact_impact`) / Dukcapil untuk universe administratif |
| 4 | **Kapasitas & kelayakan distribusi** — jalur, gudang, waktu tempuh | Data logistik & geospasial |

Skor MCDA **hanya** untuk nomor 1. Mengonversi skor langsung ke nomor 2, 3, atau 4
adalah kesalahan metodologis.

---

## 2. BNPB — penggunaan yang benar

### 2.1 Konteks

BNPB memerlukan gambaran cepat zona mana yang perlu perhatian lebih dulu ketika
laporan masuk dari banyak lokasi sekaligus.

### 2.2 Yang boleh dilakukan

- Menyusun urutan **pemantauan** zona berdasarkan skor dalam satu snapshot.
- Membaca kartu **Identitas Snapshot** (waktu pembentukan, jumlah zona valid,
  jumlah dikecualikan, hash pool) sebelum mengambil keputusan.
- Membandingkan posisi zona **di dalam** snapshot yang sedang tampil.
- Memakai `completeness_ratio` untuk menandai zona yang datanya tidak lengkap (3/3).

### 2.3 Yang tidak boleh dilakukan

- Menyatakan "zona X mengalami kerusakan 98%".
- Menyamakan label "Kritis" dengan status darurat resmi BNPB.
- Menyimpulkan tren naik/turun prioritas dengan membandingkan skor antarhari.
- Menetapkan alokasi anggaran atau bantuan berdasarkan skor saja.

### 2.4 Contoh interpretasi yang benar

> "Pada snapshot 2026-12-15 13:47 UTC, dari 816 zona dengan tiga pilar lengkap,
> Kecamatan A berada pada peringkat 1. Ini menandakan zona tersebut perlu
> diprioritaskan untuk pemantauan dan verifikasi lapangan, bukan bahwa kerusakannya
> paling parah."

### 2.5 Contoh interpretasi yang keliru

> ❌ "Skor Kecamatan A 0.98, jadi 98% bangunan rusak dan butuh bantuan dua kali lipat
> Kecamatan B yang skornya 0.49."

**Koreksi:** 0.98 dan 0.49 adalah posisi relatif dalam pool, bukan persentase kerusakan,
dan rasionya tidak berarti rasio kebutuhan. Kebutuhan harus dibaca dari katalog SADD dan
data dampak terverifikasi.

---

## 3. BPBD — penggunaan yang benar

### 3.1 Konteks

BPBD di daerah perlu menentukan desa mana yang diperiksa lebih dulu oleh tim lapangan.

### 3.2 Yang boleh dilakukan

- Menyaring daftar desa untuk **pemeriksaan lanjutan**, bukan untuk keputusan final.
- Memakai pilar kerusakan sebagai indikator **keberadaan laporan**, lalu memverifikasi
  jumlah bangunan rusak secara langsung.
- Memakai pilar waktu untuk melihat laporan mana yang paling baru.
- Memakai drilldown per kategori (Kritis/Siaga/Waspada) untuk membagi beban kerja tim.

### 3.3 Yang tidak boleh dilakukan

- Menyamakan **jumlah titik laporan** dengan **jumlah bangunan rusak**.
  - `count = 2` berarti "ada 2 titik laporan", bukan "2 rumah rusak".
- Menganggap pilar demografi sebagai jumlah pengungsi.
  - Nilai itu adalah **estimasi populasi wilayah** dari WorldPop 100 m.
- Menganggap total KK Dukcapil sebagai KK terdampak.
  - Dukcapil adalah universe administratif, bukan dampak bencana.

### 3.4 Contoh interpretasi yang benar

> "Desa B masuk kategori Kritis dengan 2 titik laporan dan populasi wilayah 8.000 jiwa.
> Tim dikirim untuk memverifikasi jumlah bangunan rusak dan jumlah KK terdampak, karena
> sistem hanya menandai adanya laporan, bukan besaran kerusakan."

### 3.5 Contoh interpretasi yang keliru

> ❌ "Desa B punya 2 titik laporan sehingga 2 KK terdampak, jadi kirim bantuan untuk 2 KK."

**Koreksi:** titik laporan bukan KK. Jumlah penerima harus berasal dari data dampak
terverifikasi atau pendataan lapangan.

> ❌ "Populasi 8.000 jiwa berarti 8.000 orang mengungsi."

**Koreksi:** WorldPop adalah estimasi populasi **wilayah**, bukan jumlah terdampak.

---

## 4. Bapanas — penggunaan yang benar

### 4.1 Konteks

Bapanas merencanakan distribusi pangan pascabencana.

### 4.2 Yang boleh dilakukan

- Memakai skor sebagai **salah satu masukan** untuk menentukan urutan wilayah yang
  direncanakan distribusinya.
- Mengambil **jumlah kebutuhan komoditas** dari katalog SADD yang benar-benar tersedia
  untuk desa tersebut.
- Membedakan dengan jelas apakah data SADD berasal dari **level desa** atau **fallback
  induk** (kecamatan/kabupaten/provinsi) — label tingkatnya selalu ditampilkan.

### 4.3 Yang tidak boleh dilakukan

- Mengalikan skor dengan faktor apa pun untuk memperoleh ton beras, liter air, atau
  jumlah paket.
- Menggunakan katalog SADD tingkat provinsi sebagai kebutuhan aktual desa.
  - Jika desa tidak punya data ADM4, panel menampilkan **baris induk** dengan label
    tingkatnya. Itu referensi wilayah, bukan kebutuhan desa.
- Menganggap skor tinggi selalu berarti kebutuhan pangan besar.

### 4.4 Contoh interpretasi yang benar

> "Desa C berperingkat tinggi pada snapshot ini dan memiliki katalog SADD level desa
> (107 baris). Kebutuhan komoditas diambil dari baris tersebut; skor hanya dipakai untuk
> menentukan urutan perencanaan."

> "Desa D tidak memiliki baris SADD level desa. Sistem menampilkan 214 baris induk dari
> Provinsi X, berlabel tingkat provinsi. Angka ini **bukan** kebutuhan Desa D dan tidak
> dapat dipakai untuk menghitung alokasi Desa D."

### 4.5 Contoh interpretasi yang keliru

> ❌ "Skor Desa C 0.85, maka kebutuhan beras = 0.85 × 1.000 kg = 850 kg."

**Koreksi:** skor bukan pengali kebutuhan. Kebutuhan beras berasal dari katalog SADD atau
perhitungan kebutuhan yang memiliki provenance.

> ❌ "Skor Desa D rendah, jadi Desa D tidak butuh pangan."

**Koreksi:** skor rendah hanya berarti prioritas relatif rendah di dalam pool; kebutuhan
pangan tetap harus dibaca dari data kebutuhan yang sahih.

---

## 5. Membaca kartu Identitas Snapshot

Pada tab **Benchmark MCDA** tersedia empat kartu:

| Kartu | Cara membaca |
|---|---|
| **Dibentuk** | Waktu UTC saat snapshot dihitung. Dua angka skor hanya boleh dibandingkan bila `generated_at` sama. |
| **Zona valid / dikecualikan** | Berapa zona masuk pool dan berapa yang tidak lengkap 3/3. Jika `dikecualikan` besar, cakupan benchmark terbatas. |
| **Metode normalisasi** | `minmax_relative_pool_per_pillar_and_final` — menegaskan skor bersifat relatif. |
| **Hash pool (SHA-256)** | Identitas isi pool. Dapat disalin untuk dicocokkan dengan laporan lain. **Bukan** ID kejadian bencana. |

### 5.1 Mengapa hash bisa berubah tanpa perubahan data kejadian

Hash mencakup `elapsed_hours`, yang bertambah setiap saat. Pada audit Phase 1G,
10 dari 816 zona berubah `elapsed_hours` (177,0 → 177,1 jam) dalam 3 detik, dan hash
ikut berubah.

Jika hash berbeda, periksa **`generated_at`** lebih dulu. Hash berbeda dengan waktu
berbeda adalah normal; hash **sama** dengan waktu berbeda menandakan pool dan waktu
tidak berubah.

---

## 6. Perbedaan prioritas relatif vs keparahan absolut

| Pertanyaan | Dapat dijawab skor? |
|---|---|
| Zona mana yang lebih dulu dipantau? | ✅ |
| Berapa persen bangunan rusak? | ❌ |
| Berapa jiwa terdampak? | ❌ |
| Berapa KK penerima bantuan? | ❌ |
| Berapa ton beras dibutuhkan? | ❌ |
| Apakah zona ini lebih parah dari tahun lalu? | ❌ |

Contoh angka yang membuktikan poin ini: zona dengan **data identik** (`count=80`,
`elapsed=2.5`) bernilai **0.6667** saat diukur sendirian, **0.98** bersama zona yang lebih
rendah, dan **0.15** bersama zona yang lebih tinggi. Kondisi fisik tidak berubah; hanya
komposisi pool yang berubah.

---

## 7. Batas keputusan yang dapat didukung

### 7.1 Dapat didukung

| Keputusan | Dasar |
|---|---|
| Urutan pemantauan zona dalam satu snapshot | Skor + peringkat |
| Alokasi tim verifikasi lapangan | Skor + drilldown kategori |
| Prioritas pemeriksaan data yang belum lengkap | `completeness_ratio` < 1 |
| Penelusuran asal angka | Kartu snapshot + provenance pilar |

### 7.2 Tidak dapat didukung

| Keputusan | Alasan |
|---|---|
| Besaran bantuan pangan | Butuh katalog SADD dengan provenance |
| Jumlah penerima bantuan | Butuh data dampak terverifikasi |
| Klaim kerusakan bangunan | Butuh inventaris kerusakan lapangan |
| Perbandingan antarperiode | Normalisasi relatif |
| Klaim efektivitas distribusi | Belum diuji |
| Status darurat resmi | Kewenangan BNPB, bukan sistem |

---

## 8. Daftar periksa sebelum memakai angka

1. Buka **Identitas Snapshot** dan catat `generated_at`.
2. Periksa `pool_count` dan `excluded_count`.
3. Untuk zona tertentu, periksa `available_pillars` (harus 3/3 agar ada skor).
4. Baca `priority_pillars_provenance` untuk memastikan status tiap pilar.
5. Jika butuh angka kebutuhan, ambil dari katalog SADD dan **periksa label tingkatnya**.
6. Jangan membandingkan skor dengan snapshot lain tanpa mencatat `generated_at`.

---

## 9. Kalimat siap pakai untuk laporan

**Boleh:**

> "Berdasarkan snapshot 2026-12-15 13:47 UTC yang mencakup 816 zona dengan tiga pilar
> lengkap, Desa X berada pada peringkat 12 dari 816. Angka ini dipakai untuk menentukan
> urutan pemantauan."

**Tidak boleh:**

> "Desa X memiliki tingkat kerusakan 98% dan membutuhkan 850 kg beras."

---

## 10. Rujukan

| Dokumen | Isi |
|---|---|
| `PHASE1I_MCDA_METHODOLOGY_DOCUMENTATION.md` | formula, provenance, keterbatasan |
| `PHASE1I_DOCUMENTATION_AUDIT_REPORT.md` | kecocokan dokumentasi dengan kode |
| `PHASE1G_MCDA_COMPARABILITY_SNAPSHOT_AUDIT.md` | bukti sensitivitas skor |
| `PHASE1H_MCDA_SNAPSHOT_PROVENANCE_REPORT.md` | metadata & hash snapshot |
