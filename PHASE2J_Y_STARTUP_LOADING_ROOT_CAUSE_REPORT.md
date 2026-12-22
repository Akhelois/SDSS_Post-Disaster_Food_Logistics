# Phase 2J-Y Application Startup Hang & Loading Screen Root-Cause Report

Tanggal: 2026-12-17

## 1. Pengukuran Runtime Backend (`backend/main.py`)
- **`GET /status`**: `0,00s`
- **`GET /` (Cold Start)**: `11,89 detik` (`851` zona aktif `red_zones`, `81.912` poligon desa dimuat dari Parquet).
- **`GET /` (Warm Cache)**: `0,00 detik` (`851` zona aktif).
- **Catatan Eksternal**: PetaBencana API mengembalikan `HTTP 403`, tetapi ditangani non-blokir oleh backend.

## 2. Akar Masalah Loading Screen di Frontend (`frontend/src/App.jsx`)
1. `axios.get(\`${API_URL}/\`)` pada `fetchData()` tidak memiliki `timeout`, sehingga bila request bootstrap lambat atau koneksi terputus/pending, state `loading` tetap `true` tanpa batas waktu.
2. Meskipun `localStorage` (`sdss_data_cache_v3`) sudah menyimpan `data` dari sesi sebelumnya, `useEffect` startup tetap menahan layar di `<EmergencyLoadingScreen isVisible={loading} />` sampai `fetchData(true)` selesai.

## 3. Perbaikan yang Diterapkan ([App.jsx](file:///c:/Users/Jase.LAPTOP-UM736EL9/Documents/Binus/Thesis%20S2/SDSS_Post-Disaster_Food_Logistics/frontend/src/App.jsx#L316-L343))
- Menambahkan `timeout: 30000` (30 detik) pada `axios.get(\`${API_URL}/\`, { timeout: 30000 })` agar error jaringan/server selalu masuk ke blok `catch`/`finally` dan membuka dashboard/pesan error.
- Ketika cache `sdss_data_cache_v3` sudah tersedia (`data`), `setLoading(false)` langsung dipanggil saat mount sementara `fetchData(true)` memperbarui data di latar belakang.

## 4. Hasil Verifikasi
- **Backend Bootstrap**: `GET /status` (`0,00s`), `GET /` cold (`11,89s`, `851` zona), `GET /` warm (`0,00s`, `851` zona).
- **Vite Production Build**: `npm run build` di `frontend/` → **berhasil** (`vite v8.0.5`, `770 modules transformed`, exit code `0`).
