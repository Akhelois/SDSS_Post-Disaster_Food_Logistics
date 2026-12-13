# Alur Kerja Sistem (How We Work)

Dokumen ini menggambarkan alur kerja *end-to-end* SDSS dari akuisisi data hingga dukungan keputusan di dashboard.

```mermaid
flowchart TB
    A["1. Akuisisi Data Bencana (BMKG, NASA FIRMS, PetaBencana) tiap 2 menit"] --> B["2. Segmentasi Citra ResNet50-UNet (jika ada citra baru)"]
    B --> C["3. Pembaruan Titik Kerusakan (output/sdss_result.geojson)"]
    D["4. Integrasi Data Terkelola (InaLogPal SADD, WorldPop v3, Dukcapil)"] --> E["5. Validasi & Publikasi SHA-256 (IntegrationStore)"]
    C --> F["6. Agregasi Spasial & MCDA (GET / di backend/main.py)"]
    E --> F
    E --> G["7. Prediksi DNN & Detail Alokasi (GET /api/allocation/{adm4})"]
    F --> H["8. Visualisasi Peta & Matriks Komoditas (App.jsx + DeckMap.jsx)"]
    G --> I["9. Panel Detail Alokasi (DetailAlokasi.jsx)"]
```

## Tahapan Kerja

1. **Pemantauan Bencana Otomatis**: Saat FastAPI menyala, `scheduler/runner.py` memeriksa BMKG (gempa & cuaca ekstrem), NASA FIRMS (hotspot), dan PetaBencana setiap 2 menit, lalu menulis titik kejadian ke `output/sdss_result.geojson`.
2. **Deteksi Kerusakan Bangunan**: Jika ada citra satelit baru di `data/citra/input/`, `pipeline/inference.py` menjalankan `model_sdss.h5` (ResNet50-UNet) untuk mengekstrak titik kerusakan.
3. **Integrasi Data Kebutuhan & Demografi**: Data InaLogPal SADD (`fact_needs`), WorldPop (`fact_population`), dan Dukcapil (`fact_households`) divalidasi melalui `IntegrationStore` sebelum dipublikasikan.
4. **Agregasi Spasial & MCDA**: `GET /` melakukan *spatial join* titik bencana ke batas desa BIG (`IDN_Final_WGS84.parquet`), membangun poligon zona, dan menghitung skor prioritas MCDA 3 pilar (*Kerusakan Fisik*, *Demografi Terdampak*, *Waktu Kritis*).
5. **Dukungan Keputusan di Frontend**: Pengguna melihat peta prioritas di `DeckMap.jsx`, mengklik desa untuk membuka `DetailAlokasi.jsx` (memanggil `GET /api/allocation/{adm4}` yang menampilkan *Estimasi SADD*, *Data Real SADD*, *Prediksi DNN*, dan *fallback* administratif), serta dapat menandai desa selesai via `DELETE /resolve/{desa}`.
