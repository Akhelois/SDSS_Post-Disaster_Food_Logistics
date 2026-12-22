# Phase 2J-T Regression Verification Report

Tanggal: 2026-12-17

- **Vite Production Build**: `npm run build` di `frontend/` → **berhasil** (`vite v8.0.5`, `770 modules transformed`, `1.13s`, exit code `0`).
- **Backend Regression Tests**: `53 passed in 25.49s` (`test_phase2af_fallback.py`, `test_phase2am_integration.py`, `test_phase2o_semantic_integrity.py`, `test_phase2y_dynamic_allocation.py`).
- **Verifikasi Gebang Raya (`ID3671042002`) & Graha Indah (`ID6471030006`)**: Terverifikasi mengembalikan `214` item fallback provinsi masing-masing (`Banten` dan `Kalimantan Timur`) dengan `DNN Multi-Output Regression`.
