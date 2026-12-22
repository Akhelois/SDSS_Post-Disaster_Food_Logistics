# Phase 2J SADD Dynamic Needs Report

Tanggal: 2026-12-16

- **Katalog SADD Dinamis**: `fact_needs` (`122.762` baris, `214` target unik) disajikan melalui `GET /api/allocation/{adm4}` (`backend/services/region_allocation.py`) dan `DetailAlokasi.jsx` tanpa dibatasi 17 `CALC_ITEMS` lama.
- **Fallback Administratif**: Berjalan berurutan `ADM4 → ADM3 → ADM2 → ADM1` per `(category_code, subgroup_code, section)` pada `backend/integration/needs_view.py`.
- **Pemisahan Sumber**: Estimasi SADD, Data Real SADD, Prediksi Model SDSS (`DNN Multi-Output Regression` `v20261209_060357`), dan formula cadangan (`itemized_logistics.py`) dipisahkan secara eksplisit.
