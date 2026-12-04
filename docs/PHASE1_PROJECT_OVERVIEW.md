# Phase 1 — Project Overview

Audit scope: repository as found on 2026-11-24. Every claim below was read from source or observed by direct request; estimates are marked `[INFERENCE]`.

## 1. Purpose of the system

SDSS (Spatial Decision Support System) for post-disaster food logistics. It is not merely a population-data integration system, and not merely a logistics inventory dashboard: it is decision support that connects disaster impact to the planning of relief.

Fused inputs (as built):

1. disaster events (BMKG earthquakes/CAP weather alerts, PetaBencana citizen reports, NASA FIRMS hotspots),
2. building-damage points from a satellite change-detection model ("DualResNet50-UNet", 6-channel),
3. per-desa population (WorldPop) and damage density to rank villages by priority,
4. per-item logistics quantities from a 7→17 regression model,

rendered as one GeoJSON + JSON payload to a React/Deck.gl dashboard.

### 1.1 Operational purpose (interview-derived requirement)

The system is intended to support post-disaster food-logistics decision making by connecting:

1. **Disaster impact and affected-population estimation** — how many people/households are affected, and where.
2. **Minimum humanitarian and logistics requirements** — what minimum service levels and commodity quantities apply for the affected population and the planning horizon.
3. **Available local logistics resources and buffer stocks** — what the affected local government and nearby actors already hold.
4. **Logistics supply-demand gap** — requirements minus confirmed available resources, in compatible units, commodities, and periods.
5. **Potential assistance sources** — the tiered set of actors that could fill the gap (affected regency → nearby regencies → province → central/BNPB → business/BUMN/BUMD/other).
6. **Distribution planning** — moving assistance under geographic and operational constraints (origin, destination, procurement location, transport mode, accessibility, delivery limits).

The existing **InaLogPal SADD Local Calculator** (BNPB) is an important operational reference for questions 2 and 3; see §1.2 and `PHASE1_EXTERNAL_DATA_ASSESSMENT.md`.

### 1.2 What the current application actually does

Four stages are routinely conflated. Their current implementation status:

| Stage | Question | Current implementation | Status |
|---|---|---|---|
| Damage assessment | Where are damaged structures? | DualResNet50-UNet satellite change detection → 16×16 point grid | implemented (self-modifying weights; see model audit) |
| Population estimation | How many people are in each desa? | WorldPop v1 call (retired → cache-only) + KK×4 fallbacks | partially implemented, defective |
| Needs / requirements calculation | What is required, for which horizon? | 17-item rule fallback (ML model never loads) + per-KK constants | partially implemented; **not** horizon-aware; not standards-driven |
| Logistics allocation | What is available, what is the gap, who fills it? | not implemented | **missing** |

The interview findings add the missing allocation layer: requirement standards, available resources, gap analysis, assistance sources, and distribution constraints. These are documented as **requirements** in the architecture and roadmap documents, not as existing features.

## 2. Repository layout

| Path | Role | State |
|---|---|---|
| `backend/main.py` | FastAPI app: dashboard aggregation, zone building, priority & logistics invocation, background scheduler startup | 767 lines, active |
| `backend/config.py` | All paths, thresholds, API URLs, per-KK logistics constants, island bboxes, BNPB warehouse list | active |
| `backend/services/` | `geodata`, `population` (WorldPop), `logistics` (priority scoring), `itemized_logistics` (ML), `petabencana`, `nasa_earthdata`, `routing` (OSRM) | active |
| `backend/core/` | `zone_builder` (desa polygon fit, overlap removal), `disaster` (event-type resolution, OSM building footprints) | active |
| `backend/scheduler/` | `bmkg` (gempa + CAP nowcast), `runner` (event loop, GeoJSON writer, dedup, pipeline trigger) | active |
| `backend/pipeline/` | `model` (DualResNet50-UNet), `inference` (mask→points), `training` (incremental fine-tune + backup) | active |
| `backend/data/` | `batas_desa/IDN_Final_WGS84.shp` (81,912 ADM4 polygons), satellite PNGs, augmented logistics CSV (50,000 rows) | data |
| `backend/model/` | weights + notebooks + evaluation PNGs/CSVs | artifacts |
| `backend/output/` | runtime state: `sdss_result.geojson` (10,013 features, 5.6 MB), `processed_events.json` (1,098 ids), `worldpop_cache.json`, `building_cache.json`, `new_event.flag` | state |
| `backend/scratch/` | benchmark/experiment scripts, not imported by the app | dev only |
| `frontend/src/App.jsx` | single-page dashboard (2,976 lines), polls `GET /` every 12 s | active |
| `api/index.py` | minimal Vercel read-only API that converts `sdss_result.geojson` to a dashboard stub | deployed variant |
| `vercel.json` | Vercel build: `api/**/*.py` + `frontend/package.json` static build | active |
| `training/`, `agent/`, `comparison_baselines/` | raw training data (16,794 files), thesis drafts, empty comparison dir | not runtime |

## 3. Technology stack (verified from files)

| Layer | Technology | Evidence |
|---|---|---|
| API | FastAPI 0.109.0 + uvicorn, CORS `*` | `backend/main.py:12-24`, local import check |
| ML | TensorFlow/Keras 2.x (local env loads `model_sdss.h5`), scikit-learn, XGBoost artifacts on disk | `pipeline/model.py`, `model/*.pkl` |
| Geo | GeoPandas, Shapely, pyproj, pyogrio | imports in `services/geodata.py`, `core/zone_builder.py` |
| Vision | OpenCV, NumPy, Pillow (implicit) | `pipeline/inference.py` |
| Frontend | React 19, Deck.gl 9, react-map-gl, MapLibre GL, axios, Vite 8 | `frontend/package.json` |
| Deployment | Vercel (Python serverless + static build); local `uvicorn main:app --reload` on :8000 | `vercel.json`, `backend/main.py:766` |

Dependency manifests are inconsistent and incomplete:

- `requirements.txt` / `requirements-vercel.txt` / `api/requirements.txt`: `fastapi`, `uvicorn[standard]` only.
- `requirements copy.txt`: pinned numpy 1.24.3 / tensorflow 2.13.0 / geopandas 0.14.4 / pandas 2.0.3 / opencv 4.8.1 / scikit-learn 1.3.2 … plus fastapi.

There is **no single canonical, fully pinned manifest**. Observed risk, not changed in Phase 1.

## 4. Runtime components

```mermaid
flowchart LR
  subgraph ext [External sources]
    BMKG[BMKG TEWS + CAP]
    PB[PetaBencana]
    FIRMS[NASA FIRMS]
    WP[WorldPop v1 API v3 API]
    OSM[OSM Overpass]
    OSRM[OSRM routing]
  end
  subgraph sched [scheduler thread 2 min]
    R[runner.check_all_sources]
  end
  subgraph pipe [pipeline]
    INF[inference.py mask to points]
    TR[incremental_train 3 epochs]
  end
  subgraph api [FastAPI main.py]
    DASH[GET / dashboard aggregation]
    PRI[priority scoring]
    LOG[itemized logistics 7 to 17]
    RES[DELETE /resolve]
    ST[GET /status]
  end
  GJ[(output/sdss_result.geojson)]
  FE[React Deck.gl frontend]
  BMKG --> R
  PB --> R
  FIRMS --> R
  R --> GJ
  R -->|subprocess| INF
  INF --> GJ
  INF --> TR
  TR -->|overwrites| M[(model/model_sdss.h5)]
  GJ --> DASH
  WP --> PRI
  DASH --> PRI --> LOG --> FE
  GJ --> RES --> GJ
  OSM --> DASH
  OSRM --> R
```

## 5. Deployment structure

- **Vercel path** (`api/index.py`): read-only; loads `backend/output/sdss_result.geojson`, emits `{disaster_info, metrics, total_logistics:{}, map_data.red_zones}` with bbox polygons per Point. No scheduler, no ML, no WorldPop.
- **Local/full path** (`backend/main.py`): full pipeline + in-process background scheduler thread. Scheduler is started from `@app.on_event("startup")`.
- Deployment assumption for Phase 2: full stack runs on a persistent host (VM/container), because the scheduler is a process-lifetime thread, not a cron daemon. The Vercel variant cannot host scheduled jobs (`[INFERENCE]` from architecture: serverless has no durable loop).

## 6. Architectural findings relevant to integration

| # | Finding | Impact on Phase 2 |
|---|---|---|
| A1 | **No database.** State = GeoJSON + JSON caches; concurrent writes are unguarded (append-rewrite of a 5.6 MB file). | Any new data store must be add-only and transactional; import validation must not rewrite `sdss_result.geojson`. |
| A2 | Scheduler is a bare `while True: sleep(120)` thread inside the API process. No timezone awareness (`datetime.now()`), no retry, no run history, no jitter, no locking. | New jobs need a real scheduler (APScheduler with `Asia/Jakarta`) and must not share this thread. |
| A3 | Event ingestion is deduplicated by an ever-growing `processed_events.json` set and by a 0.05° coordinate threshold in `write_event_to_geojson`. | New sources must use the same idempotency discipline (source-scoped natural key). |
| A4 | Population fetch is **fire-and-forget**: `get_population_for_desa` starts a thread and returns `None`; callers fall back to KK×4 estimates. | Dukcapil/WorldPop preload must be a batch job, not request-path. |
| A5 | `services/population.py` targets `https://api.worldpop.org/v1/services/stats` — **v1 is retired (302→404, verified)**. Effective behavior: cache-only. | Phase 2 must migrate to `/v3` (see external assessment). |
| A6 | `services/itemized_logistics.py` looks for `model/itemized_logistics_dl_model.h5`, which **does not exist**; the real file is `model_logistics.h5`. Model is therefore never loaded and all outputs come from the rule-based fallback. | Must be reported, not silently "fixed" (outputs are a function of this bug). |
| A7 | `pipeline/training.py` fine-tunes and **overwrites** `model_sdss.h5` on every pipeline run that produced images. | Phase 2 integration must not add anything that triggers `run_pipeline`. |
| A8 | `resolve_visual_evidence` builds external ESRI/BMKG image URLs in the response; frontend loads them client-side. | No server credential involved; note for governance only. |
| A9 | No authentication anywhere in `backend/main.py`; `DELETE /resolve/{desa}` is publicly writable. | Any new endpoint must add auth even if existing ones are not retrofitted in this phase. |
| A10 | All times use naive `datetime.now()` (host-local), while the frontend and data reference `Asia/Jakarta`. | New jobs must explicitly set `Asia/Jakarta`; do not inherit host clock. |

## 7. Operational requirements introduced by the BNPB interview

The following are recorded as **requirements to be built**, derived from a stakeholder interview with BNPB (2026-11-24). None of them is claimed to exist in the current application. Each is a candidate for later phases and is gated where external data or authorization is required.

| # | Requirement | Nature | Verification needed |
|---|---|---|---|
| O1 | Requirement estimation per planning horizon: first 3 days, 7 days, 14 days, first month | new operational component; must work **without changing existing ML models** | proposed; horizons confirmed by interview, formulas not yet specified |
| O2 | Configurable humanitarian standards (per commodity/service, per sector) driving the requirement calculation | new configurable reference store; **no hardcoded values** in this phase | standards must be verified against the responsible ministry's official regulation |
| O3 | Affected-population estimation feeding O1 (distinct from raw population) | uses WorldPop/Dukcapil + rapid-assessment input | affected-population field semantics to be defined |
| O4 | Rapid assessment capture across the administrative hierarchy (village/gampong → district → regency/city → province) | data model for progressive impact reporting | only fields the interview supports; no invented fields |
| O5 | Local buffer-stock and available-resource assessment (affected local government first) | new inventory/availability layer | InaLogPal inventory is `BLOCKED`; availability semantics to be defined |
| O6 | Logistics gap = total requirements − confirmed available resources, in compatible units/commodities/periods | new decision-support calculation | formula is conceptual; unit/commodity/period matching rules required |
| O7 | Tiered assistance-source prioritization (affected regency → nearby regencies → province → central/BNPB → business/BUMN/BUMD/other) | decision-support workflow, **not** a rigid rule | operational guidance only |
| O8 | Distribution and geographic constraints (origin, destination, procurement location, transport mode, accessibility, delivery limits) | future planning input; shown as constraints, not computed ETAs | no real routes/delivery times invented; use only when reliable data exists |

### 7.1 InaLogPal Local Calculator as operational reference

The BNPB SADD **Local Calculator** is an existing operational tool for estimating disaster-related needs. Its observed capabilities (from the interview and public endpoint probing; internal engine not assumed accessible):

- select province, regency, district, village;
- select disaster type;
- enter or estimate affected population;
- calculate needs for different periods;
- apply standards originating from the responsible ministries/institutions.

It is treated as a **reference for capability and standards shape**, not as an embeddable engine. The project must not assume the Local Calculator's internal calculation engine or data is publicly accessible (see `PHASE1_EXTERNAL_DATA_ASSESSMENT.md` §1 for `BLOCKED` / `REQUIRES AUTHORIZATION` status).

## 8. Data distinctions that must never be conflated

Each quantity below has a distinct source, unit, geographic scope, and reporting period. The schema and UI must keep them separate (`PHASE1_DATABASE_AUDIT.md` §4, `PHASE1_INTEGRATION_ARCHITECTURE.md` §10).

| Quantity | Meaning | Typical unit | Source class |
|---|---|---|---|
| Population estimate | residents in an area (spatial model) | people | WorldPop |
| Number of households (KK) | registered household units | KK | Dukcapil |
| Affected population | people impacted by the event | people | rapid assessment / estimation |
| Logistics requirements | commodity/service quantity needed | per commodity unit | standards × affected population × horizon |
| Logistics inventory | stock held | per commodity unit | InaLogPal / local buffer (if authorized) |
| Confirmed assistance | assistance committed and confirmed | per commodity unit | assistance-source tracking |
| Unmet logistics requirement (gap) | requirements − confirmed available | per commodity unit | derived, explicitly labelled |

Rule: KK is **not** population; an estimate is **not** a measurement; inventory is **not** confirmed assistance; a requirement is **not** stock. No automatic conversion between any two without an explicit, versioned, labelled metric.
