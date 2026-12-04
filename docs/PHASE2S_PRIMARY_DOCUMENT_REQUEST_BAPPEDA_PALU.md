# Surat Permohonan Data — Bappeda Kota Palu

> **Status: TEMPLATE — BELUM DITANDATANGANI.** Dokumen ini adalah draf surat resmi
> yang siap untuk telaah administrasi dan penandatanganan. Seluruh nilai dalam
> `{{...}}` adalah *placeholder* yang **wajib** diisi oleh penanda tangan yang
> berwenang. Tidak ada identitas, alamat, kontak, nomor surat, atau dasar hukum yang
> dikarang di dalam dokumen ini. Rujukan peraturan pada §2.1 bersifat faktual dan harus
> dikonfirmasi kelayakannya oleh bagian hukum penanda tangan sebelum surat dikirim.
>
> Konteks: permintaan ini menindaklanjuti kajian
> `docs/PHASE2S_PRIMARY_SOURCE_ELIGIBILITY.md` (status `SECONDARY AGGREGATE ONLY`).
> Surat ini **tidak** mengklaim bahwa data primer telah diperoleh atau terverifikasi.

---

## 1. Kop Surat (placeholder)

```
{{KOP_SURAT_INSTITUSI}}
{{ALAMAT_INSTITUSI}}
{{KONTAK_EMAIL_INSTITUSI}} | {{KONTAK_TELEPON_INSTITUSI}}
```

---

## 2. Surat

```
                                                        {{KOTA}}, {{TANGGAL}}

Nomor      : {{NOMOR_SURAT}}
Lampiran   : 1 (satu) berkas
Hal        : Permohonan Data dan Salinan Dokumen
             Data Kondisi Bangunan Akibat Gempa Bumi, Tsunami dan
             Likuifaksi Kota Palu (Tahap III Tahun 2019)

Kepada Yth.
Kepala Badan Perencanaan Pembangunan Daerah
Kota Palu
di {{ALAMAT_TUJUAN}}
```

### 2.1 Dasar Permohonan

> *Bagian ini bersifat rujukan faktual. Penanda tangan wajib mengonfirmasi
> keberlakuannya bagi instansi pemohon sebelum surat dikirim.*

1. Undang-Undang Nomor 14 Tahun 2008 tentang Keterbukaan Informasi Publik.
2. Undang-Undang Nomor 24 Tahun 2007 tentang Penanggulangan Bencana.
3. Peraturan Kepala Badan Nasional Penanggulangan Bencana Nomor 8 Tahun 2011
   tentang Standarisasi Data Kebencanaan.
4. Kebutuhan pemohon dalam kegiatan {{NAMA_KEGIATAN_PENELITIAN}} di
   {{INSTITUSI_PEMOHON}} yang memerlukan data primer sebagai dasar verifikasi,
   bukan sebagai pengganti data resmi instansi.

### 2.2 Maksud dan Tujuan

Sehubungan dengan kegiatan kajian di atas, kami memohon kesediaan Bapak/Ibu untuk
memberikan salinan dan/atau akses atas dokumen serta data sebagaimana diuraikan pada
§2.3. Data yang dimohon akan digunakan **hanya** untuk keperluan kajian akademik
{{NAMA_KEGIATAN_PENELITIAN}} dan tidak akan dipublikasikan dalam bentuk yang memuat
data pribadi.

### 2.3 Dokumen dan Data yang Dimohon

| No | Dokumen / Data | Rincian yang dimohon |
|---:|---|---|
| 1 | **Keputusan Wali Kota Palu Nomor 050/237/Bappeda/2019** tentang Data Kondisi Bangunan Akibat Gempa Bumi, Tsunami dan Likuifaksi di Kota Palu (Tahap III Tahun 2019) | Salinan lengkap yang telah ditandatangani, termasuk seluruh lampiran |
| 2 | **Lampiran data kondisi bangunan Tahap III** | Daftar rekapitulasi per kecamatan/kelurahan dan, apabila tersedia, per bangunan/rumah |
| 3 | **Inventarisasi kondisi bangunan asli** yang mendasari keputusan tersebut, apabila disimpan terpisah dari lampiran keputusan | Basis data atau berkas inventarisasi asli |
| 4 | **Riwayat revisi / perubahan** | Tanggal penetapan, keputusan pengganti (bila ada), tahap-tahap pendataan sebelumnya (Tahap I, II, III), dan alasan perubahan antar tahap |
| 5 | **Kamus data / definisi variabel** | Definisi kategori Rusak Ringan, Rusak Sedang, Rusak Berat, dan Hilang; satuan hitung (unit rumah / KK) |
| 6 | **Metodologi asesmen** | Metode pendataan lapangan, instrumen, tim asesmen, dan tanggal pelaksanaan asesmen |
| 7 | **Rujukan dokumen sumber** | Dokumen/surat yang diteruskan ke Pemerintah Provinsi dan BNPB, beserta nomor dan tanggalnya |

### 2.4 Pertanyaan Klarifikasi atas Isi Data

Kami memohon penjelasan tertulis atas pertanyaan berikut. Kami **tidak** mengasumsikan
bahwa angka-angka di bawah ini berasal dari populasi atau periode pendataan yang sama:

1. Apakah data pada Keputusan Wali Kota Nomor 050/237/Bappeda/2019 merupakan **hasil
   asesmen kondisi bangunan**, jumlah **pengaju bantuan**, jumlah **penerima bantuan
   yang disetujui**, atau **alokasi administratif**?
2. Bagaimana hubungan antara:
   - data kompilasi Januari 2019 yang menyebut **42.864 unit** rumah terdampak untuk
     Kota Palu;
   - penetapan Wali Kota Palu yang menyebut **55.102 unit** (Rusak Berat 11.603,
     Rusak Sedang 15.917, Rusak Ringan 21.078); dan
   - angka **65.673 unit** untuk Kota Palu pada Lampiran Peraturan Gubernur Nomor
     10 Tahun 2019?
   Apakah ketiganya merujuk pada populasi dan periode asesmen yang sama, atau
   merupakan snapshot pendataan yang berbeda?
3. Apakah terdapat **tanggal asesmen/observasi** per record atau per kelurahan?
4. Apakah data disusun pada **tingkat bangunan/rumah individual**, atau hanya
   agregat pada tingkat kelurahan/kecamatan?
5. Apakah setiap entri memiliki **pengenal record unik** (nomor urut entri, kode
   bangunan, atau kode aset) yang memungkinkan penelusuran satu entri ke dokumen
   sumbernya tanpa menggunakan data pribadi?
6. Apakah klasifikasi kerusakan (Rusak Ringan / Sedang / Berat / Hilang) memiliki
   **definisi resmi** dan **satuan hitung** (unit rumah, bangunan, atau KK) yang
   ditetapkan dalam dokumen?
7. Apakah lembaga dan **metode asesmen** (pendataan lapangan, interpretasi citra,
   atau penetapan administratif) dicantumkan untuk setiap dataset?

### 2.5 Permohonan atas Data yang Mengandung Informasi Pribadi

Apabila dokumen atau basis data yang dimohon memuat data pribadi dan/atau data yang
terhubung dengan Nomor Induk Kependudukan (NIK), kami **tidak memohon** data tersebut
dalam bentuk yang dapat diidentifikasi. Kami memohon diberikan:

- **ekstrak teragregasi** (per kelurahan/kecamatan), dan/atau
- **ekstrak teranonimisasi** pada tingkat bangunan/rumah, dengan penghapusan nama,
  NIK, nomor telepon, alamat lengkap, dan pengenal pribadi lain yang tidak diperlukan.
- **koordinat lokasi atau geometri bangunan** (titik/poligon) dan/atau **kode aset
  non-pribadi** tetap dipertahankan agar setiap entri teranonimisasi tetap dapat
  diidentifikasi secara spasial tanpa mengungkap identitas pribadi.

Kami tidak memohon NIK, nama pemilik, nomor telepon, atau data pribadi lain yang tidak
relevan dengan tujuan kajian.

### 2.6 Batasan Penggunaan

Data yang diperoleh akan digunakan semata-mata untuk keperluan kajian
{{NAMA_KEGIATAN_PENELITIAN}}, tidak diperjualbelikan, dan tidak disebarluaskan dalam
bentuk yang memuat informasi pribadi. Apabila instansi mensyaratkan pernyataan
kerahasiaan atau perjanjian penggunaan data, kami bersedia menandatanganinya.

### 2.7 Penutup

Demikian permohonan ini kami sampaikan. Atas perhatian, bantuan, dan kerja sama
Bapak/Ibu, kami mengucapkan terima kasih.

```
                                                        Hormat kami,

                                                        {{NAMA_PEMOHON}}
                                                        {{JABATAN_PEMOHON}}
                                                        {{INSTITUSI_PEMOHON}}

                                                        (tanda tangan & cap)
```

**Tembusan:**
1. {{TEMBUSAN_1}}
2. {{TEMBUSAN_2}}

---

## 3. Daftar Placeholder yang Wajib Diisi

| Placeholder | Keterangan |
|---|---|
| `{{KOP_SURAT_INSTITUSI}}` | Kepala surat resmi institusi pemohon |
| `{{ALAMAT_INSTITUSI}}`, `{{KONTAK_EMAIL_INSTITUSI}}`, `{{KONTAK_TELEPON_INSTITUSI}}` | Identitas institusi pemohon |
| `{{KOTA}}`, `{{TANGGAL}}` | Tempat dan tanggal surat |
| `{{NOMOR_SURAT}}` | Nomor surat dari tata usaha pemohon |
| `{{ALAMAT_TUJUAN}}` | Alamat lengkap Bappeda Kota Palu |
| `{{NAMA_PEMOHON}}`, `{{JABATAN_PEMOHON}}`, `{{INSTITUSI_PEMOHON}}` | Identitas penanda tangan berwenang |
| `{{NAMA_KEGIATAN_PENELITIAN}}` | Nama kegiatan kajian/penelitian pemohon |
| `{{TEMBUSAN_1}}`, `{{TEMBUSAN_2}}` | Pihak tembusan (bila diperlukan) |

---

## 4. Catatan untuk Penelaah Administrasi

- Surat ini **belum ditandatangani** dan **belum dikirim**.
- Rujukan peraturan pada §2.1 harus diverifikasi oleh bagian hukum sebelum dikirim.
- Alamat dan kontak tujuan **belum diisi** dan tidak dikarang.
- Apabila Bappeda mengarahkan permohonan ke BPBD Kota Palu untuk inventarisasi asli,
  surat susulan dengan format yang sama dapat disiapkan tanpa mengubah substansi.
- Tidak ada data primer yang telah diperoleh; status sumber tetap
  `SECONDARY AGGREGATE ONLY`.
