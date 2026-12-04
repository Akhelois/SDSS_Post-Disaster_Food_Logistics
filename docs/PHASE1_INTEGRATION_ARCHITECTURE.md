# Phase 1 — Integration Architecture (Proposed)

Design only. No table created, no endpoint added, no job scheduled in Phase 1. Everything here is a proposal to be approved before Phase 2 begins.

## 1. Principles

| # | Principle | Consequence |
|---|---|---|
| P1 | **Additive only** | New stores in a side directory; `backend/output/*` and `backend/model/*` are read-only to the integration. |
| P2 | **Never rewrite `GET /`** | The dashboard response must stay byte-compatible (`App.jsx:331`). New data is served by **new** read-only endpoints. |
| P3 | **One geographic key** | All joins go through `ADM4_PCODE[2:]` ↔ 10-digit `kode_wilayah`; degrade to `ADM3_PCODE[2:]` ↔ 7-digit when needed. |
| P4 | **Measurements stay separate** | Residents (WorldPop), households (Dukcapil), need-estimate (SADD), inventory (InaLogPal) are distinct columns in distinct tables with explicit units. |
| P5 | **Validate before publish** | Every import lands in a staging area, is schema/range-checked, then atomically swapped in. A failed run leaves the previous good data intact. |
| P6 | **Idempotent + audited** | Every run writes `sync_run`; duplicate prevention by natural key. |
| P7 | **No secrets on the wire** | Credentials only in server env vars; never logged, never in the frontend bundle. |
| P8 | **Asia/Jakarta** | All scheduling and timestamps in `Asia/Jakarta`; store UTC alongside for clarity. |

## 2. Logical architecture

```mermaid
flowchart TB
  subgraph ext [External sources]
    WP[WorldPop v3]
    SADD[InaLogPal SADD<br/>authorized]
    DUK[Dukcapil PDFs<br/>authorized manual]
  end
  subgraph ingest [Ingestion layer - new]
    WS[worldpop_job]
    SS[sadd_job proxy]
    DS[dukcapil_import CLI]
    VL[validator + normalizer]
  end
  subgraph store [Additive store - new, side dir]
    STG[(staging/)]
    PUB[(published/)]
    RUN[(sync_run log)]
  end
  subgraph serve [New read-only API - additive]
    N1[GET /api/v2/population/{pcode}]
    N2[GET /api/v2/households/{pcode}]
    N3[GET /api/v2/needs/{pcode}]
    N4[GET /api/v2/sync-status]
  end
  subgraph existing [Existing - untouched]
    DASH[GET / dashboard]
    GJ[(output/sdss_result.geojson)]
    SHP[(batas_desa shp)]
  end
  WP --> WS
  SADD --> SS
  DUK --> DS
  WS --> VL
  SS --> VL
  DS --> VL
  VL --> STG
  STG -->|validate ok, atomic swap| PUB
  STG -->|error| RUN
  PUB --> RUN
  PUB --> N1
  PUB --> N2
  PUB --> N3
  RUN --> N4
  SHP --> WS
  SHP --> VL
  GJ --> DASH
  N1 --> FE[Frontend new panels]
  N2 --> FE
  N3 --> FE
  N4 --> FE
  DASH --> FE
```

## 3. Data flow per source

### 3.1 WorldPop (population)

1. `worldpop_job` reads desa polygons from `batas_desa` (read-only).
2. `POST /v3/population` in batches (`FeatureCollection`, 25–50 desa each `[INFERENCE]`), under the 1,000/day limit or with an API key.
3. Response totals → staging rows `(adm4_pcode, year, population, unit='people', source='worldpop', data_source, fetched_at)`.
4. Validator: every `adm4_pcode` exists in `batas_desa`; value > 0; year == requested; no missing polygons → else run marked `partial`.
5. Atomic swap into `published/fact_population`.

### 3.2 InaLogPal SADD (need estimate — only if authorized)

1. `sadd_job` (server-side proxy) builds payloads `{kode_wilayah, override_pop}` from **our** population store (not SADD's internal baseline).
2. Calls `POST /api-sadd/api/get-data/{categoryId}` with the disaster type from the current event.
3. Maps `estimasi` per category → staging rows `(adm4_pcode, disaster_type, category_code, value, unit, source='inalogpal_sadd', fetched_at)`.
4. Never writes into inventory fields; label is `need_estimate`.
5. This job is **disabled by default** until authorization (E1) is confirmed.

### 3.3 Dukcapil (households — authorized manual)

1. `dukcapil_import` is a CLI, not a scheduled crawler: operator supplies a downloaded aggregate PDF (optionally a CSV/YAML the office provides).
2. Parser maps 10-digit desa codes → `adm4_pcode`; if only kecamatan-level, stores at `adm3_pcode` with `granularity='adm3'`.
3. Validator: sum sanity vs. known kabupaten total (`[INFERENCE]` tolerance band), code format, non-negative, semester/period present.
4. Operator confirms promote → atomic swap into `published/fact_households`.
5. Audit row records file hash, source URL, parser version.

## 4. Geographic mapping

| External key | Our key | Derivation |
|---|---|---|
| InaLogPal `kode_wilayah` (10 digits) | `adm4_pcode` | `'ID' + kode` |
| Dukcapil desa code (10 digits) | `adm4_pcode` | `'ID' + code` |
| Dukcapil kecamatan code (7 digits) | `adm3_pcode` | `'ID' + code` |
| WorldPop polygon result | `adm4_pcode` | matched by polygon order / feature id in the request |
| `sdss_result.geojson` `ADM4_PCODE` | `adm4_pcode` | direct (may be null pre-join) |

Unmatched external rows are **rejected and logged**, never dropped silently.

## 5. Proposed store schema (side directory, e.g. `backend/integration_store/`)

```
fact_population (adm4_pcode, source, year, value, unit, data_source, fetched_at)
  PK (adm4_pcode, source, year)

fact_households (adm4_pcode, period, semester, value, unit, granularity,
                 source, file_hash, published_at)
  PK (adm4_pcode, period, semester, source)

fact_needs      (adm4_pcode, disaster_type, category_code, value, unit,
                 source, run_id, fetched_at)
  PK (adm4_pcode, disaster_type, category_code, source, fetched_at)

sync_run        (run_id, source, started_at_utc, finished_at_utc,
                 status, rows_read, rows_valid, rows_rejected, error, actor)

file_manifest   (file_hash, source, path, imported_at, parser_version)
```

Physical form: SQLite (single file, no server) recommended — no DBMS currently exists, and SQLite keeps the change additive and transactional. Alternative if a server appears later: Postgres migration via a straight table-for-table copy `[INFERENCE]`.

## 6. Scheduler architecture

Current state: a bare `while True: sleep(120)` thread in the FastAPI process (`main.py:742-763`), naive `datetime.now()`, no retry/history. Phase 2 must **not** extend that thread.

Proposed:

- A dedicated scheduler (APScheduler `BackgroundScheduler` or OS cron / systemd timer on the persistent host) with `timezone="Asia/Jakarta"`.
- Jobs, all configurable times:

| Job | Default cadence | Notes |
|---|---|---|
| `worldpop_refresh` | monthly, 02:00 Asia/Jakarta | cheap availability check first; full refresh only when data year changes |
| `sadd_refresh` | per-event trigger (not time-based) | disabled until authorized |
| `dukcapil_import` | manual, semester windows | operator-driven |
| `health_check` | daily | writes `sync_run` status |

- Each job: exponential backoff retry (bounded), circuit breaker after N failures, never overlapping itself (advisory lock / `sync_run` status check), duplicate-prevention by natural key + file hash.
- Execution history in `sync_run`; `GET /api/v2/sync-status` exposes last success/failure per source.

## 7. Failure handling & preserve-last-good

```mermaid
stateDiagram-v2
  [*] --> Idle
  Idle --> Fetching: job start
  Fetching --> Validating: payload received
  Fetching --> Failed: network/auth error
  Validating --> Rejected: schema/range/joins fail
  Validating --> Staged: all checks pass
  Staged --> Published: atomic swap
  Rejected --> Failed
  Published --> Idle: sync_run=success
  Failed --> Idle: sync_run=failed, previous published data kept
```

- Never delete or overwrite published data until the new batch passes validation and the swap succeeds (write new partition, then rename).
- On any failure the previously published dataset remains served; `sync-status` shows stale age.
- A `partial` run (some desa missing) is published only if the caller allows partial; otherwise retained as staging for operator review.

## 8. Security & governance

- Credentials (InaLogPal, WorldPop key if any, Dukcapil agreement tokens) in server env vars only; never in `frontend/` and never in logs.
- All new endpoints read-only and (proposed) behind at least an API key or session for non-public data; existing `DELETE /resolve` auth gap (finding A9) is noted, not retrofitted in Phase 1.
- Dukcapil: aggregate-only, no NIK/names/addresses anywhere in the store or logs.
- Attribution: WorldPop and Dukcapil source strings persisted with every record.

## 9. Explicit non-changes

- `GET /` response, `api/index.py` (Vercel stub), `sdss_result.geojson`, `worldpop_cache.json`, all models, and all existing services remain untouched.
- No model retraining is triggered by any integration job.
- `frontend/.env.local` remains the single key `VITE_API_URL`; new endpoints are reached relative to it.

## 10. Operational decision-support flow (interview-derived)

Sections 1–9 cover the *data-integration* layer (population, households, need estimates). The BNPB interview defines an additional **decision-support** layer that the current architecture does not yet cover: from affected population to requirement estimation, available-resource assessment, gap calculation, and assistance-source planning, under geographic and distribution constraints.

```mermaid
flowchart LR
  IMP[Disaster impact<br/>damage points + rapid assessment] --> AFF[Affected population<br/>per area, per event]
  AFF --> REQ[Requirements calculator<br/>standards x affected pop x horizon]
  STD[(dim_standard<br/>humanitarian standards)] --> REQ
  HOR[Horizons: 3d / 7d / 14d / 1 month] --> REQ
  REQ --> GAP{Gap = requirements<br/>- confirmed available}
  AVA[(fact_resource_availability<br/>local buffer + other institutions<br/>+ confirmed assistance)] --> GAP
  GAP --> ASST[Assistance-source planning<br/>tiered: regency -> nearby -> province -> central/BNPB -> business/BUMN/BUMD/other]
  ASST --> DIST[Distribution constraints<br/>origin, destination, procurement, mode, accessibility]
  GAP --> OUT[Gap report per commodity/unit/period]
  DIST --> OUT
```

### 10.1 Calculation sequence (conceptual; not implemented)

1. **Affected population** — from rapid assessment (`fact_rapid_assessment`) and/or estimation; distinct from raw population and from KK.
2. **Requirements** — `affected_population × standard(commodity, sector, unit, per, period)` × horizon; each requirement row traces to a `dim_standard` version.
3. **Available resources** — local buffer stock first (affected local government), then other institutions, then confirmed incoming assistance (`fact_resource_availability`). *Not all inventory is immediately usable or deliverable* → `usable_now` flag.
4. **Gap** — `Logistics Gap = Total Requirements − Confirmed Available Resources`, only where commodity, unit, and period are compatible (after explicit normalization). Incompatible rows are held, not summed.
5. **Assistance-source planning** — fill the gap using the tiered workflow (§10.2). This is decision guidance, **not** a rigid rule that overrides emergency decisions.
6. **Distribution planning** — apply geographic/operational constraints (§10.3).

### 10.2 Planning horizons (operational requirement)

| Horizon | Code | Meaning | Standards source |
|---|---|---|---|
| First 3 days | `d3` | immediate life-safety window | `dim_standard` rows with `applies_period='d3'` |
| First 7 days | `d7` | | `d7` |
| First 14 days | `d14` | | `d14` |
| First month | `m1` | | `m1` |

The requirements calculator must produce a result **for each horizon independently**, from the same affected-population and standards inputs, without changing any existing machine-learning model or its contract. Horizon support is a property of the new requirements component only (see model audit §4.1).

### 10.3 Geographic and distribution constraints

The interview's Sumba Barat Daya example illustrates the operational reality to be represented (not invented into data): local resources may be limited, goods may be unavailable in remote/island locations, assistance may need to be purchased in another city, sea transport may be required, and BNPB assistance from Jakarta may transit through another location.

Documented **as constraints to record when reliable data exists**:

| Constraint | Representation principle |
|---|---|
| Origin of assistance | declared source (facility/warehouse/city), never assumed |
| Destination | affected `adm4_pcode` (or coarser) |
| Available commodities | only what is actually stocked/confirmed |
| Procurement location | declared when purchase is required; may differ from origin |
| Transportation mode | sea/land/air, only if stated or reliably available |
| Estimated delivery time | **only when reliable data exists**; never fabricated |
| Geographic accessibility | remote/island flag from geometry; no invented routes |
| Delivery limitations | operational notes; no hard ETAs invented |

Rule: the system must not **invent** transportation routes, transit paths, or delivery-time estimates. Absence of reliable data is represented as "unknown", not as a guessed number.

### 10.4 Side-store approach retained

The side-store design (P1: additive stores in a side directory; existing `backend/output/*` and `backend/model/*` read-only) remains appropriate and now also hosts the operational tables of `PHASE1_DATABASE_AUDIT.md` §7 (`dim_standard`, `fact_rapid_assessment`, `fact_resource_availability`, `fact_requirement`, `fact_logistics_gap`, `dim_assistance_source`, `fact_assistance_plan`). The gap and requirement calculations are new read-only computations over that store; they do not touch `sdss_result.geojson`, `GET /`, or any model.
