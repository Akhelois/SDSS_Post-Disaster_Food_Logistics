# Referensi API (API Reference)

Seluruh endpoint internal didefinisikan di `backend/main.py`, `backend/services/needs_api.py`, dan `backend/services/allocation_api.py`.

## 1. Endpoint Internal FastAPI

### 1.1 Dashboard & Resolusi (`backend/main.py`)
| Metode | Path | Parameter | Fungsi & Respons |
| :--- | :--- | :--- | :--- |
| `GET` | `/` | - | Mengembalikan `disaster_info`, `metrics`, `total_logistics`, `map_data.red_zones` (dengan poligon, skor MCDA, populasi, logistik 17 item, bukti visual), dan `map_data.raw_points`. Mengembalikan `{"error": "standby" | "no_land_points" | "no_confident_points"}` jika kosong. |
| `DELETE` | `/resolve/{desa}` | `desa` (path, string) | Menandai fitur yang cocok pada `output/sdss_result.geojson` sebagai `status = "resolved"` dan menghapus cache dashboard. Mengembalikan `{"resolved": int, "desa": str}`. |
| `GET` | `/status` | - | Mengembalikan status scheduler dan isi `output/new_event.flag`: `{"scheduler": "running", "last_event": dict | null}`. |

### 1.2 Kebutuhan SADD (`backend/services/needs_api.py`, prefix `/api/needs`)
| Metode | Path | Parameter | Fungsi & Respons |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/needs` | - | Ringkasan `fact_needs` per desa (`status`, `document`, `regions_total`, `regions`, `region_codes`). |
| `GET` | `/api/needs/coverage` | - | Cakupan nasional `fact_needs` per tingkat administrasi (`levels`, `counts`, `local`, `geographic`, `missing`, `national`). |
| `GET` | `/api/needs/{admin_code}` | `admin_code` (path, string) | Kebutuhan SADD untuk satu wilayah; memisahkan `local` dan `fallback` (`DESA → KECAMATAN → KABUPATEN/KOTA → PROVINSI`). |
| `POST` | `/api/needs/export` | - | Mengekspor `fact_needs` ke `exports/needs_dynamic.csv` + `.meta.json` dan mengembalikan metadata (`csv_sha256`, `rows`). |

### 1.3 Alokasi & Detail Alokasi (`backend/services/allocation_api.py`, prefix `/api/allocation`)
| Metode | Path | Parameter | Fungsi & Respons |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/allocation` | - | Ringkasan cakupan `fact_needs` untuk alokasi serta `model_capability()`. |
| `GET` | `/api/allocation/{admin_code}` | `admin_code` (path, string) | Dokumen lengkap **Detail Alokasi** untuk satu desa: `estimasi`, `data_real`, `prediction` (DNN `model_logistics.h5`), `dukcapil`, `inputs`, `inputs_basis`, `input_support`, `provenance`, dan `fallback` (hanya tampil jika `status == "no_records"`). |

## 2. Endpoint Eksternal yang Dipanggil Sistem

| Sumber | Endpoint | Modul Pemanggil |
| :--- | :--- | :--- |
| InaLogPal SADD | `https://inalogpal.bnpb.go.id/api-sadd/api/{get-kategori,child-items,provinsi,kabupaten/{id},kecamatan/{id},kelurahan/{id},get-bencana,get-data/{category_id}}` | `backend/integration/inalogpal_sadd/http_client.py` |
| WorldPop v3 | `https://api.worldpop.org/v3/{catalog,batch,population}` | `backend/integration/worldpop/identity.py`, `client.py`, `population.py` |
| WorldPop v1 (Legacy) | `https://api.worldpop.org/v1/services/stats`, `/v1/tasks/{taskid}` | `backend/services/population.py` |
| BMKG TEWS & CAP | `https://data.bmkg.go.id/DataMKG/TEWS/{autogempa,gempaterkini,gempadirasakan}.json`, `https://www.bmkg.go.id/alerts/nowcast/id` | `backend/scheduler/bmkg.py` |
| NASA FIRMS & GIBS | `https://firms.modaps.eosdis.nasa.gov/data/active_fire/...`, `https://gibs.earthdata.nasa.gov/wmts/epsg3857/best` | `backend/services/nasa_earthdata.py` |
| PetaBencana | `https://api.petabencana.id/reports?timeperiod=...` | `backend/services/petabencana.py` |
| OSM Overpass & OSRM | Overpass API (`building`), `https://router.project-osrm.org` | `backend/core/disaster.py`, `backend/services/routing.py` |
| Basemap & Imagery | OSM Tiles, Esri World Imagery (`MapServer/export`), Esri World Street Map | `frontend/src/components/DeckMap.jsx`, `App.jsx` |
