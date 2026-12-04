# Phase 1 — Database Audit

## 1. Summary: there is no database

No DBMS, ORM, migration tool, or SQL access code exists in the repository (`grep` for `sqlite|sqlalchemy|psycopg|DATABASE_URL` → 0 hits outside `.git`). Persistence is a set of flat files under `backend/output/` and `backend/model/`, plus one large geospatial file pair.

This matters for Phase 2: integration work must be **additive file/table stores**, not schema mutations of a system that has no transactional layer.

## 2. Persistence inventory

| Artifact | Format | Schema (observed) | Writer | Reader |
|---|---|---|---|---|
| `output/sdss_result.geojson` | GeoJSON FeatureCollection, 10,013 features, 5.6 MB | `geometry: Point[lon,lat]`; props: `confidence`, `scene_id`, `processed_at`, `status`, `disaster_type`, `wilayah`, `source`, `event_date`, plus `ADM4_EN`, `ADM4_PCODE`, `ADM4_REF`, `ADM4ALT1EN`, `ADM4ALT2EN`, `ADM3_EN/PCODE`, `ADM2_EN/PCODE`, `ADM1_EN/PCODE`, `ADM0_EN/PCODE` | `scheduler.runner.write_event_to_geojson`, `pipeline.inference.run_pipeline` | `services.geodata.load_geodata`, `main.py` |
| `output/processed_events.json` | JSON array of event ids | `["bmkg_<dt>_<coords>", "nowcast_<guid>", "nasa_firms_...", "petabencana_<lat>_<lon>_<date>"]` | `scheduler.runner.save_processed_events` | same |
| `output/processed_scenes.json` | JSON array | satellite scene ids | `pipeline.inference` | same |
| `output/worldpop_cache.json` | JSON object | `{desa_name_lowercase: int_population}` | `services.population._save_cache` | same |
| `output/building_cache.json` | JSON object | `{"lat_lon": {buildings: [[lon,lat]...], time: epoch}}` | `core.disaster.save_building_cache` | same |
| `output/new_event.flag` | JSON | `{timestamp, event:{type,lat,lon,magnitude?,severity?}}` | `runner.write_event_flag` | `core.disaster.get_current_disaster_type`, `GET /status` |
| `output/hub_status.json` | — (declared in config) | not present on disk | — | `services.geodata.load_status` |
| `data/augmented_logistics_dataset.csv` | CSV, 50,000 rows × 21 cols | 7 inputs + 14 targets (see model audit) | offline | `model/train_logistics_model.ipynb` |
| `data/batas_desa/IDN_Final_WGS84.shp` | ESRI Shapefile, 81,912 polygons, EPSG:4326 | attributes in §3 | static | `load_desa_boundaries` |

**Concurrency hazard:** `write_event_to_geojson` does read-modify-write of the whole 5.6 MB GeoJSON with no lock; the API can read it at the same time (`_dashboard_cache` guards only the aggregation, with an mtime check).

## 3. The authoritative geographic key

`data/batas_desa/IDN_Final_WGS84.shp` — verified:

- 81,912 rows, one polygon per desa/kelurahan.
- 81,912 unique `ADM4_PCODE`, zero nulls, zero duplicates.
- Formats: `ADM0_PCODE` length 2 (`ID`), `ADM1` 4, `ADM2` 6, `ADM3` 9, `ADM4` 12 = `"ID"` + 10-digit kode wilayah.
- `ADM4_EN/ADM3_EN/ADM2_EN/ADM1_EN` carry Indonesian-style English names ("1 Ilir", "Ilir Timur II", "Kota Palembang", "Sumatera Selatan").
- `date`/`validOn` = 2019-12-20/2020-04-01; `validTo` empty. Regenerated from an older BPS vintage.

**Verified join rule:** `ADM4_PCODE[2:]` is byte-compatible with InaLogPal `kode_wilayah` (10 digits) — tested on `1101022001` (FAJAR HARAPAN, Kluet Utara, Aceh Selatan) present in both.

Everything downstream keys on desa name strings, not codes:

- `output/sdss_result.geojson` features carry `ADM4_PCODE` but **also** a free-text `wilayah` (e.g. `"42 km Tenggara PALU-SULTENG (Desa Astina)"`). Many satellite/BMKG features have `ADM4_PCODE: null` because they were written before the spatial join.
- `main.py` re-joins points to desa polygons at request time (`gpd.sjoin` predicate `within`), so codes are recovered when possible.
- `worldpop_cache.json` is keyed by **lowercased desa name**, which is not unique nationally (e.g. many "Sukamaju"). This is a latent correctness bug for population lookups.

## 4. Tables and relationships that Phase 2 would need (proposed, not created)

```
dim_desa          (adm4_pcode PK, adm3_pcode, adm2_pcode, adm1_pcode,
                   desa_name, kec_name, kab_name, prov_name, geom)
                    ← source: IDN_Final_WGS84.shp (81,912 rows)

fact_population   (adm4_pcode, source, year, value, unit='people', fetched_at)
                   PK (adm4_pcode, source, year)
                    ← sources: WorldPop (spatial estimate), keep separate from KK

fact_households   (adm4_pcode, period, semester, value, unit='kk', published_at)
                   PK (adm4_pcode, period, semester)
                    ← source: Dukcapil aggregate (annual/quarterly, semestral)

fact_logistics    (facility_id, adm1..adm4_pcode, item_code, qty, unit,
                   snapshot_ts, status)
                   PK (facility_id, item_code, snapshot_ts)
                    ← source: InaLogPal (only if authorized)

event_log         (source, event_key, first_seen, last_seen, payload_hash)
                    ← replaces processed_events.json growth
sync_run          (source, run_id, started_at, finished_at, status,
                   rows_read, rows_valid, rows_rejected, error)
```

Relationship rule that must be encoded, not just documented:

- `fact_population`, `fact_households`, `fact_logistics` are **three different quantities**; they share `adm4_pcode` (or `adm2`/`adm1` when finer is unavailable) as the join key only. No derived column may divide or combine them without an explicit, labeled metric.

## 5. Existing data quality findings

| # | Finding | Evidence |
|---|---|---|
| D1 | Population cache key is desa name, not `ADM4_PCODE`. | `services/population.py:78` `cache_key = desa_name.strip().lower()` |
| D2 | `population` values in the API response are frequently *estimates* (`count*4 / count*4.5`) because the WorldPop fetch is async and the API is retired. | `services/logistics.py:60-70` |
| D3 | GeoJSON has mixed vintages: features with full ADM columns (spatially joined) and features with all-null ADM columns, indistinguishable except by null test. | observed first feature (BMKG, all ADM null) |
| D4 | `scene_id` is overloaded: satellite scene id, ISO timestamp, or BMKG composite. `extract_event_date` has 6 fallback parsers. | `services/geodata.py:15-66` |
| D5 | `logistics` in the dashboard response is per-KK constants × a **synthetic** `sim_count` (deterministic hash RNG, `sim_count = 25 + seed%56` when damage < 10), not measured damage. | `main.py:290-310` |
| D6 | `total_logistics` in the response multiplies per-KK constants by the **number of raw points**, not by affected households. | `main.py:710-717` |

D5/D6 are pre-existing behaviors. They are out of scope for modification in Phase 1, but they are exactly the labels that a Dukcapil/InaLogPal integration would be tempted to overwrite. Do not.

## 6. Integration points summary

| Integration need | Correct anchor in current system |
|---|---|
| Geographic join for all new data | `ADM4_PCODE[2:]` ↔ 10-digit `kode_wilayah`; fall back to `ADM3_PCODE[2:]` ↔ 7-digit |
| New population values | new store keyed by `adm4_pcode` + `year` + `source`; do **not** touch `worldpop_cache.json` format in place |
| New household values | separate store keyed by `adm4_pcode` + `period` + `semester` |
| Logistics stock | separate store keyed by facility + item + snapshot timestamp |
| Audit of imports | see proposed `sync_run` |
| Serving to frontend | **new** read-only endpoints; `GET /` schema must remain byte-compatible (frontend at `App.jsx:332` consumes it unchanged) |

## 7. Proposed operational data structures (interview-derived, NOT created)

The BNPB interview adds operational entities the current persistence layer has no equivalent for. Everything below is a **proposal for later phases**; no table, file, or migration is created in this revision. They extend (never replace) the structures in §4 and preserve all existing files exactly as found, including the verified fact that **the project still has no DBMS**.

### 7.1 `dim_standard` — configurable humanitarian / minimum-service standards

Drives the requirement calculation. Values are **dynamic** and may be adjusted by the responsible institution; therefore the table stores parameters and provenance, never logic. **No standard value is hardcoded** in the application.

| Column | Type | Notes |
|---|---|---|
| `standard_id` | PK | surrogate key |
| `sector` | text | one of: sanitation, shelter, food, clothing, hygiene, psychosocial, healthcare (interview list; may grow) |
| `commodity_or_service` | text | e.g. rice, drinking water, tarpaulin, toilet |
| `unit` | text | e.g. `gram/person/day`, `litre/person/day`, `unit/household` |
| `requirement_value` | numeric | per person or per household, per the `applies_per` column |
| `applies_per` | enum | `person` / `household` / `affected_population` |
| `applies_period` | enum | one of the planning horizons: `d3` (first 3 days), `d7`, `d14`, `m1` (first month) |
| `source_institution` | text | e.g. ministry/agency responsible for the sector |
| `regulation_reference` | text | document/regulation identifier |
| `effective_date` | date | when this value becomes binding |
| `version` | text | standards version label |
| `validation_status` | enum | `unverified` / `pending_official_check` / `verified` |

**Interview finding requiring verification (not a fact):** an interview participant stated a rice requirement adjustment from **400 g to 300 g per person per day**. This is recorded as `validation_status = pending_official_check`; it must be confirmed against the responsible ministry's official regulation before being used. Do **not** hardcode either value.

### 7.2 `fact_rapid_assessment` — progressive impact reporting

Captures impact information collected progressively down the hierarchy: **village/gampong → district (kecamatan) → regency/city → province**. Only fields the interview supports are modelled; missing data is stored as `NULL`, never invented.

| Column | Type | Notes |
|---|---|---|
| `assessment_id` | PK | |
| `adm4_pcode` / `adm3_pcode` / `adm2_pcode` / `adm1_pcode` | FK | whichever level reported; finest available set |
| `level` | enum | `village` / `district` / `regency` / `province` |
| `event_key` | text | links to the disaster event |
| `affected_areas` | text[] | affected administrative areas named in the report |
| `affected_population` | int NULL | people; only if reported |
| `deaths` | int NULL | only if data available |
| `displaced` | int NULL | only if data available |
| `reporting_period` | daterange | |
| `data_source` | text | who reported (local BPBD, field report, etc.) |
| `recorded_at` | timestamp | |

Rule: absence of `deaths`/`displaced` is represented as `NULL` + `data_source`, never as `0` and never inferred.

### 7.3 `fact_resource_availability` — available local and external resources

Distinguishes *estimated requirement*, *available local buffer stock*, *available resources from other institutions*, *confirmed incoming assistance*, and the derived *remaining gap*. Kept separate from requirements and from confirmed assistance.

| Column | Type | Notes |
|---|---|---|
| `avail_id` | PK | |
| `adm4_pcode` (or coarser) | FK | location of the resource |
| `commodity_code` | text | must map to a `fact_requirement.commodity_code` for comparison |
| `qty` | numeric | |
| `unit` | text | must be compatible with the requirement unit before any subtraction |
| `availability_class` | enum | `inventory` / `other_institution` / `confirmed_assistance` |
| `usable_now` | boolean | **not** all inventory is immediately usable/deliverable |
| `planning_period` | enum | same horizons as requirements |
| `source` | text | institution/facility |
| `snapshot_ts` | timestamp | |

### 7.4 `dim_assistance_source` + `fact_assistance_plan` — assistance-source prioritization

Models the tiered approach as a **decision-support workflow**, not a rigid override rule.

| Table | Columns | Notes |
|---|---|---|
| `dim_assistance_source` | `source_id` PK, `tier` (1 affected regency, 2 nearby regencies, 3 province, 4 central/BNPB, 5 business/BUMN/BUMD/other), `name`, `adm2_pcode`, `contact_ref`, `active` | tier order is guidance, not enforcement |
| `fact_assistance_plan` | `plan_id` PK, `event_key`, `gap_ref`, `source_id` FK, `qty`, `unit`, `status` (`proposed`/`confirmed`), `confirmed_at` | `status='confirmed'` is the only state that counts as confirmed assistance |

### 7.5 `fact_requirement` and `fact_logistics_gap` — the calculation outputs

| Table | Columns | Notes |
|---|---|---|
| `fact_requirement` | `req_id` PK, `event_key`, `adm4_pcode`, `sector`, `commodity_code`, `qty`, `unit`, `planning_period`, `standard_id` FK, `affected_population_used`, `computed_at` | each row is traceable to the standard and to the affected-population input |
| `fact_logistics_gap` | `gap_id` PK, `req_id` FK, `available_confirmed_qty`, `gap_qty`, `unit`, `planning_period`, `computed_at` | `gap_qty = requirement − confirmed available`, **only** when commodity, unit, and period are compatible |

**Compatibility rule (must be encoded):** a gap row may subtract availability from a requirement only when `commodity_code`, `unit`, and `planning_period` match (after explicit unit normalization). Incompatible records are held, not silently summed.

### 7.6 Relationship contract (extends §4)

```
dim_standard            ─┐
fact_rapid_assessment   ─┼─► fact_requirement ─► fact_logistics_gap ─► fact_assistance_plan
fact_resource_availability ┘        (gap = req − confirmed avail)         │
                                                                         └► dim_assistance_source
```

The seven quantities in `PHASE1_PROJECT_OVERVIEW.md` §8 (population, KK, affected population, requirements, inventory, confirmed assistance, gap) each live in a distinct table or distinct `availability_class`; none is derived from another without a labelled, versioned rule.

## 8. Preserved findings (unchanged by this revision)

- **No DBMS exists.** Verified by `grep` (§1); still true after this documentation-only revision.
- `worldpop_cache.json` remains name-keyed (non-unique) — see D1; not fixed here.

