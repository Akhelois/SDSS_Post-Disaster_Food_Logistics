# Phase 1 — Implementation Roadmap (Phase 2+)

Phase 1 ends with six documents and no code changes. This roadmap sequences the work that *follows* approval. Nothing here is started.

## 0. Exit criteria for Phase 1

- Six docs under `docs/` (this file included).
- No modification to models, schema, features, weights, prediction logic, or app behavior.
- Every external source carries a status: `VERIFIED` / `BLOCKED` / `REQUIRES AUTHORIZATION`.
- Prerequisites (authorizations, decisions) enumerated with owners.

## 1. Dependency graph

```mermaid
flowchart LR
  A[Phase 2a Store + validator + sync_run] --> B[WorldPop v3 job]
  A --> C[New read-only endpoints]
  B --> C
  C --> F[Frontend panels]
  AUTH1[E1 InaLogPal authorization] --> D[SADD proxy job]
  AUTH2[E4 Dukcapil agreement] --> E[dukcapil_import CLI]
  D --> C
  E --> C
  KEY[E3 WorldPop key decision] --> B
  B --> F
  D --> F
  E --> F
```

## 2. Phases

### Phase 2a — Foundations (no external access needed)

| Step | Work | Acceptance |
|---|---|---|
| 2a.1 | Create additive store (SQLite file) + schema from architecture §5 | tables exist, empty, transactional; no existing file touched |
| 2a.2 | Validator/normalizer module (code format, range, join to `batas_desa`, reject logging) | unit-level checks reject bad rows, keep good ones |
| 2a.3 | `sync_run` + `file_manifest` write on every attempt | every run auditable; failure keeps last good |
| 2a.4 | Scheduler skeleton (`Asia/Jakarta`, configurable times, retry, lock, no overlap) — jobs registered but disabled | dry-run job writes `sync_run=dry` |

### Phase 2b — WorldPop (fully unblocked)

| Step | Work | Acceptance |
|---|---|---|
| 2b.1 | `worldpop_job`: batch `POST /v3/population` over desa polygons | >99% of 81,912 desa resolved `[INFERENCE]`; failures logged |
| 2b.2 | Rate-limit guard (≤1,000/day unkeyed or key-based), resume/checkpoint | no 429 storms; resumable |
| 2b.3 | Atomic publish into `fact_population` | dashboard-independent; `GET /api/v2/population/{pcode}` serves it |
| 2b.4 | Monthly availability check only | no full refresh unless year changes |

### Phase 2c — Serving endpoints + frontend

| Step | Work | Acceptance |
|---|---|---|
| 2c.1 | `GET /api/v2/population`, `/households`, `/needs`, `/sync-status` (read-only) | `GET /` unchanged and still byte-compatible |
| 2c.2 | Frontend panels consuming v2 endpoints only | existing dashboard behavior identical; new panels clearly labelled (people vs KK vs need) |
| 2c.3 | Provenance/attribution shown per metric | unit + source + freshness visible |

### Phase 2d — InaLogPal (gated on E1 authorization)

| Step | Work | Acceptance |
|---|---|---|
| 2d.1 | Server-side read-only proxy for SADD (CORS 521 workaround), rate-limited, delayed | values labelled `need_estimate`, disaster-scoped |
| 2d.2 | Category 2–9 fetch mapped to `fact_needs` | no inventory field written; no auth bypass |
| 2d.3 | Disable instantly if authorization withdrawn or terms change | kill-switch job flag |

> Inventory/WMS stays `BLOCKED` until BNPB publishes it (E2); do not build against the placeholder page.

### Phase 2e — Dukcapil (gated on E4 agreement)

| Step | Work | Acceptance |
|---|---|---|
| 2e.1 | `dukcapil_import` CLI + PDF parser for verified layout (10-digit desa code + KK) | parse validated against source PDF; file hash recorded |
| 2e.2 | Kecamatan-level fallback (`granularity='adm3'`) | no silent down-imputation |
| 2e.3 | Operator promote step with sum sanity check | published only after confirm |

### Phase 2f — Hardening

| Step | Work | Acceptance |
|---|---|---|
| 2f.1 | Auth on new endpoints (and decision on existing gap A9) | non-public data not anonymously writable/readable |
| 2f.2 | Runbook: failure recovery, last-good restore, kill-switch | documented + rehearsed |
| 2f.3 | Dependency manifest consolidation (single pinned file) | reproducible install |

## 3. Risks

| # | Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| R1 | InaLogPal authorization not granted / delayed | Med | High (blocks 2d) | Ship 2a–2c independent of it |
| R2 | WorldPop rate limit exceeded | Med | Med | Batch + checkpoint + key (E3) |
| R3 | Dukcapil PDFs unstable per-kabupaten (`403`/DNS) | High | Med | Manual import; store per-kabupaten as reachable; no crawling |
| R4 | Someone "fixes" `itemized_logistics_dl_model.h5` filename → outputs change silently | Med | High | Explicit sign-off gate; document in model audit |
| R5 | Any integration path triggers `run_pipeline` → `incremental_train` overwrites `model_sdss.h5` | Low | High | Never call pipeline from integration; jobs read-only on models |
| R6 | New store write collides with existing 5.6 MB GeoJSON read-modify-write | Low | Med | Separate store; no writes to `sdss_result.geojson` |
| R7 | Measurement confusion (people ↔ KK ↔ need ↔ stock) | Med | High | Schema enforces distinct tables/units; UI labels |
| R8 | Secrets leaked to frontend/logs | Low | High | Env-only, redaction, review gate |

## 4. Authorization prerequisites (must clear before gated phases)

| Gate | Item | Blocks |
|---|---|---|
| E1 | InaLogPal SADD written authorization + terms | Phase 2d |
| E2 | InaLogPal inventory/WMS availability | inventory (no phase yet) |
| E3 | WorldPop API key decision | high-volume 2b |
| E4 | Dukcapil data-sharing / PDF permission for target kabupaten | Phase 2e |
| E5 | Licensing/attribution text for WorldPop + Dukcapil | publication |

## 4.1 Authorization & verification prerequisites added by the interview

| Gate | Item | Blocks |
|---|---|---|
| E6 | Confirm Dukcapil dataset vintage; obtain current (2024 and/or 2025) dataset | Dukcapil currency (2e) |
| E7 | Official regulation/document per humanitarian standard (incl. rice 400→300 g/person/day) | configurable standards (2g) |
| E8 | BNPB confirmation of assistance-source tiers and operational guidance | assistance-source workflow (2i) |
| E9 | Confirmation of horizon-specific standards (3/7/14 days, first month) | requirements calculator (2h) |
| E10 | Confirmation of what availability/inventory data BNPB/local government can share (InaLogPal inventory is `BLOCKED`) | availability + gap (2i) |

## 4.2 Operational components (interview-derived, downstream of data integration)

These phases realize the decision-support layer documented in `PHASE1_INTEGRATION_ARCHITECTURE.md` §10. They are **separate operational components** and must not alter any model (see `PHASE1_MODEL_AUDIT.md` §4.3).

```mermaid
flowchart LR
  A2[2a store] --> S[2g dim_standard loader]
  E7 --> S
  RA[2g rapid-assessment ingest] --> RQ[2h requirements calculator<br/>per horizon]
  S --> RQ
  E9 --> RQ
  RQ --> G[2i resource availability + gap]
  E10 --> G
  G --> AS[2i assistance-source planning]
  E8 --> AS
  AS --> DP[2j distribution constraints]
```

### Phase 2g — Standards + rapid assessment (foundation)

| Step | Work | Acceptance |
|---|---|---|
| 2g.1 | `dim_standard` loader (configurable, no hardcoded values), all rows `unverified`/`pending_official_check` by default | standards are data, not code; each row carries source + regulation ref + version |
| 2g.2 | Rice 400→300 g/person/day entered only as `pending_official_check` until E7 confirmed | no unverified value drives a published requirement |
| 2g.3 | `fact_rapid_assessment` ingest across village → district → regency → province; only interview-supported fields, `NULL` where absent | no invented data fields; missing values stay `NULL` with `data_source` |

### Phase 2h — Requirements calculator (per horizon)

| Step | Work | Acceptance |
|---|---|---|
| 2h.1 | `fact_requirement` computed from affected population × `dim_standard` × horizon (`d3`/`d7`/`d14`/`m1`) | each horizon computed independently; traceable to standard version + affected-pop input |
| 2h.2 | Affected-population input from rapid assessment and/or estimation, kept distinct from raw population and KK | no silent KK→people or population→affected conversion |
| 2h.3 | Confirm no model change | existing ML contracts/weights/inference untouched; calculator is new code only |

### Phase 2i — Resource availability, gap, and assistance sources (gated on E8/E10)

| Step | Work | Acceptance |
|---|---|---|
| 2i.1 | `fact_resource_availability` ingest (local buffer first, other institutions, confirmed assistance) with `usable_now` flag | inventory ≠ confirmed assistance; not all stock counted as deliverable |
| 2i.2 | `fact_logistics_gap` = requirements − confirmed available, only where commodity/unit/period compatible | incompatible rows held, never summed; gap rows traceable to `req_id` |
| 2i.3 | `dim_assistance_source` tiered workflow (regency → nearby → province → central/BNPB → business/BUMN/BUMD/other) | guidance, not rigid override; `status='confirmed'` is the only counted state |
| 2i.4 | Inventory integration stays disabled while InaLogPal WMS is `BLOCKED` | no build against placeholder page |

### Phase 2j — Distribution constraints

| Step | Work | Acceptance |
|---|---|---|
| 2j.1 | Record origin, destination, procurement location, transport mode, accessibility; delivery time only if reliable | no invented routes/transit/times; unknown stays unknown |

## 4.3 Dependency notes (interview-driven)

| Dependency | Why it matters | Gate |
|---|---|---|
| Humanitarian standards | Requirement values are dynamic and institution-owned; hardcoding would misstate needs | E7, E9 |
| Dukcapil | Local Calculator uses Dukcapil population; 2024 integrated, 2025 reportedly pending; KK ≠ population | E4, E6 |
| WorldPop | Raster population estimate; primary `VERIFIED` source; keep separate from Dukcapil | E3 (key) |
| Logistics availability | Calls for a local-capacity assessment; current inventory is `BLOCKED`/unavailable | E10 |
| Distribution planning | Geographic/island constraints (Sumba Barat Daya example); needs declared origin/mode/procurement data | — |

## 5. Priority order

1. **Phase 2a** foundations — unblocked, no external dependency, enables everything.
2. **Phase 2b + 2c** WorldPop + serving — fully `VERIFIED` today, highest value with no gate.
3. **Phase 2f.1** auth hardening on new surface — before broader exposure.
4. **Phase 2e** Dukcapil — after E4/E6; manual, low automation risk.
5. **Phase 2d** InaLogPal — last, because it needs E1 and is demand-side only.
6. **Phase 2g** standards + rapid assessment — unblocked structurally; values stay `pending_official_check` until E7/E9. Unlocks the operational layer.
7. **Phase 2h** requirements calculator (per horizon) — after 2g; proves the `standards × affected-pop × horizon` chain without any model change.
8. **Phase 2i** availability + gap + assistance sources — after 2h and gated on E8/E10 (inventory is `BLOCKED`).
9. **Phase 2j** distribution constraints — after 2i; record-only until reliable origin/mode data exists.

## 6. What Phase 1 deliberately did not do

- No table, file, endpoint, job, or model change.
- No requests made against InaLogPal beyond read-only public GET/POST probes for assessment (no scraping, no auth bypass).
- No Dukcapil records collected (no NIK/names/addresses).
- No model execution, so `model_sdss.h5` remains the checkpoint as found.
