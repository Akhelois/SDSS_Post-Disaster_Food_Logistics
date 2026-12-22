# Phase 2J-T Reference Recovery Audit

Tanggal: 2026-12-17

- **Inventarisasi Citra & Scene**: `backend/output/processed_scenes.json` mencatat `2` scene terproses, `backend/data/citra/input/` berisi `10` citra, dan `backend/data/citra/labels/` berisi `0` file label ground truth.
- **Kesimpulan**: Tidak ada referensi masker ground truth yang hilang akibat filter split atau CRS; ketiadaan metrik evaluasi per desa disebabkan oleh belum tersedianya masker referensi di `data/citra/labels/`, sehingga status `NO_REFERENCE_SCENE` / `NO_GROUND_TRUTH` adalah jujur sesuai bukti aktual.
