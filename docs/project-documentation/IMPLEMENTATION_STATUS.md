# Status Implementasi (Implementation Status)

Status berikut membedakan implementasi kode, cakupan pengujian unit/integrasi (`backend/tests/`), dan keterbatasan operasional yang teramati di repository.

## 1. Sudah Diimplementasikan & Teruji (Offline/Fixture di `backend/tests/`)

- **`IntegrationStore` & Publikasi Terkelola** (`backend/integration/store.py`, `validation.py`): *Staging*, validasi skema/provenance, *atomic publish*, backup SHA-256, *union merge*, dan *retract/restore* telah diuji pada `test_phase2a.py`, `test_phase2b_c1_c2.py`, `test_phase2c_hardening.py`, `test_phase2i_b3_publication.py`, `test_phase2m_publication.py`.
- **InaLogPal SADD, Crosswalk & Fallback Administratif**: Parsing ekspor, *crosswalk* Kemendagri–BPS, fallback `DESA → KECAMATAN → KABUPATEN/KOTA → PROVINSI`, serta API `/api/needs` dan `/api/allocation` telah diuji secara offline/mocked pada `test_phase2ae_sadd_coverage.py`, `test_phase2af_fallback.py`, `test_phase2ai_r_http_sadd.py`, `test_phase2am_integration.py`, dll.
- **WorldPop v3 Pipeline**: Perencanaan batch, pemecahan poligon besar (`/v3/population`), *completion index*, dan publikasi ke `fact_population.json` (~54.35 MB) telah diuji dengan *mock transport* (`ScriptedTransport`/`FakeTransport`).
- **Dukcapil Jawa Barat & Rekonsiliasi**: Adapter CSV Jawa Barat (`jabar.py`) dan rekonsiliasi Dukcapil–WorldPop telah diuji pada `test_phase2b_c5_c6.py` dan `test_phase2am_integration.py`.

## 2. Sudah Diimplementasikan, Belum Memiliki Tes Otomatis di `backend/tests/`

- **Scheduler Bencana Live** (`backend/scheduler/bmkg.py`, `runner.py`), **NASA FIRMS** (`services/nasa_earthdata.py`), **PetaBencana** (`services/petabencana.py`), **Overpass OSM** (`core/disaster.py`), **MCDA** (`services/logistics.py`), **WorldPop v1 async** (`services/population.py`), dan **SADD Cron CLI** (`inalogpal_sadd/cron.py`) belum memiliki unit test di `backend/tests/`.
- **Frontend UI (`frontend/`)**: Build produksi (`npm run build`) terverifikasi berhasil, namun belum ada *automated E2E browser test* di repository (pada sesi sebelumnya Chrome remote debugging `DevToolsActivePort` tidak aktif).

## 3. Parsial, Dalam Pengembangan, atau Terhambat Otorisasi

- **Dukcapil Demak (`backend/integration/dukcapil/demak.py`)**: Seluruh baris ditahan di `unmatched` dan ditolak publikasi karena akhiran kode 4 digit tidak sesuai urutan BPS.
- **Dukcapil Nasional (`backend/integration/dukcapil/national.py`)**: Terhambat gerbang otorisasi `NATIONAL_AUTHORIZATION_GATE = "E4"`; `national_status()` melaporkan `complete_national = False`.
- **Cron Otomatis SADD (`inalogpal_sadd/cron.py`) & Integration Scheduler (`integration/scheduler.py`)**: Terkunci secara default oleh gate `SADD_ACCESS_ENABLED=1` + file `SADD_AUTHORIZATION` serta `SDSS_INTEGRATION_SCHEDULER_ENABLED` (`auto_start_on_app_startup: False`).
