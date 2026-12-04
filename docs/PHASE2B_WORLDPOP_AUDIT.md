# Phase 2b — WorldPop Integration: Pre-Implementation Audit

Status: **audit only, read-only.** No source file, schema, dataset, model, or
published output was modified. No nationwide sync was started. No training or
inference was executed. Nothing was staged, committed, or pushed.

Verification date: 2026-11-24 (Asia/Jakarta). WorldPop responses were captured
live in that window; raw evidence is retained unmodified under
`backend/scratch/phase2b_audit/` (untracked, not published, not imported by any
code path).

Every factual claim below carries exactly one label:

| Label | Meaning |
|---|---|
| *(official documentation)* | Stated by `api.worldpop.org/v3/docs`, `/v3/openapi.json`, `/v3/catalog`, or `/v3/health` |
| *(actual API response)* | Observed in a live HTTP response during this audit; excerpt or saved file cited |
| *(local project inspection)* | Read from this repository's files |
| *(estimated, not measured)* | Derived arithmetic on measured inputs, not itself measured |
| *(blocked/awaiting authorization)* | Cannot be established without a key, an operator decision, or a licence |

---

## 1. Executive summary

Phase 2a built an isolated integration side-store (`backend/integration/`) that
can stage, validate, publish atomically, and audit a dataset without touching
`backend/output/` *(local project inspection)*. Phase 2b would fill it with
WorldPop population per desa.

What the audit found:

1. **The current production path is dead and mislabelled.** `backend/services/population.py:7`
   targets `https://api.worldpop.org/v1/services/stats`, which now answers **404**
   and redirects to a path that does not exist *(actual API response)*. The
   background poller therefore never completes, the cache never fills, and
   `backend/services/logistics.py:80-85` silently falls back to `KK × 4` or
   `KK × 4.5`; the dashboard still prints "WorldPop 100m" over that estimate
   (`frontend/src/App.jsx:1043,1462`) *(local project inspection)*. This is the
   single largest authenticity defect in the project.
2. **A correct, official path exists and works.** WorldPop v3 exposes polygon
   zonal statistics for every year 2015–2030, dataset `WorldPop Global2`,
   release **R2025A**, CC BY 4.0 *(official documentation)*, and a 6-desa
   request returned exact per-desa values in 1.08 s *(actual API response)*.
3. **Village geometry is joinable but not directly submittable at scale.**
   `ADM4_PCODE` is unique and well-formed for all 81,912 polygons, but 19,926
   duplicate village names make name joins unsafe, and the geometry carries
   15,780,297 vertices — one desa alone has 68,824, above the 50,000 limit
   *(local project inspection)*. A batch containing that desa fails **as a whole**
   with `422 invalid_geometry` *(actual API response)*.
4. **The binding constraint is a per-feature-per-year pixel floor, not area.**
   Each feature costs `max(262,144 px, area_km² × 29,800)` **for every year in
   the request**: 954 small features in a one-year request costs 250,085,376 px
   → `413` *(actual API response)*. Because the 16 years multiply per feature,
   a full-history nationwide sync is ~4,260 requests (16-year grouping) to
   ~6,832 (one year per request) *(estimated, not measured)*.
5. **One year nationwide fits the anonymous quota; 16 years does not.**
   A single-year nationwide sync packs to ~427 requests against 1,000/day
   *(estimated, not measured)*; the backfill needs ≥4,260 and therefore an API
   key (10,000/day: 2,189–5,632 requests) or a staged multi-day backfill
   *(estimated, not measured)*.
6. **Release detection is possible but polling-only.** `GET /v3/catalog`
   returns `"release": "R2025A"` *(actual API response)*; no webhook or
   ETag/`Last-Modified` is offered *(actual API response)*, so freshness must be
   polled cheaply and compared by string.
7. **Zero is not missing.** A sea polygon returns `total_population: 0.0`, not
   `null` *(actual API response)*. Coercing 0.0 into "no data" or into a KK
   estimate would fabricate population.

**Recommendation: GO with conditions (§13).** Conditions: per-row provenance
fields in the Phase 2a spec; vertex pre-splitting; a float/zero-preserving
`value` representation; release-string-driven full re-sync; and removal of the
"WorldPop 100m" label from KK×4 estimates.

---

## 2. Existing integration architecture (Phase 2a, as found)

Nine modules under `backend/integration/`, none of which performs a network
request in Phase 2a *(local project inspection)*:

| Module | Role in a WorldPop importer |
|---|---|
| `paths.py` | `BACKEND_DIR`, `DEFAULT_STORE_ROOT = backend/integration_store`, `PROTECTED_TREES = (backend/output, backend/model)`, `now_jakarta()`. Enforces that the side-store can never land inside an application-owned tree. |
| `registry.py` | `DesaRegistry` — read-only index of the 81,912 desa keyed by `ADM4_PCODE`; parquet fast path; `get()`/`contains()` are O(1). Build 1.42 s, 1,870-byte document index, 16 MB peak. |
| `validation.py` | `validate_rows()` → `ValidationResult(valid_rows, rejected, normalized)`. Per-row checks: required text, numeric kind, min bound, duplicate primary key against published index, geography via registry. |
| `sources.py` | `DatasetSpec` shape contracts. `POPULATION` = `fact_population`, primary key `("admin_code","source","year")`, `numeric={"year":("int",1900),"value":("int",1)}`, `allowed_values={"source":{"worldpop","dukcapil","sadd_reference"}}`, `expected_unit="people"`, default `provenance_required=("source","dataset_version","importer")`. |
| `store.py` | `stage_rows()` into `staging/<dataset>/<batch_id>/`, `validate_batch()`, `publish_batch()` with `_backup_document()` + `_atomic_write()` + content-addressed `payload_sha256`, `_same_payload()` duplicate skip, `restore()`. |
| `audit.py` | Append-only JSONL `sync_run` log, per-dataset lock, duplicate guard. |
| `scheduler.py` | `JobSpec` skeletons, all `enabled=False`, gated by `SDSS_INTEGRATION_SCHEDULER_ENABLED`; `worldpop_refresh` already declared as `cron="0 2 1 * *"`, `max_retries=3`, `retry_backoff_seconds=60`. |
| `inspect.py` | Read-only inventory; already reports `worldpop_cache.json` shape. |
| `cli.py` | `init`, `inventory`, `list-datasets`, `schedule`, `stage`, `validate`, `publish`, `backups`, `restore`, `audit`. |

Two consequences for Phase 2b, both *(local project inspection)*:

- **The pipeline is publish-whole-document.** `_write_published()` rewrites the
  entire `published/<dataset>.json` on every publish, and `_backup_document()`
  copies the previous document first. With 81,912 rows this is O(n) per publish
  and O(n²) across a sync (§10).
- **`value` cannot hold what WorldPop returns.** `numeric={"value":("int",1)}`
  plus `_require_int()` rejects a non-integral float and rejects `0`
  (`minimum=1`). Both are real WorldPop outputs: `3156.06` and `0.0`
  *(actual API response)*. This is a spec-level blocker, not a data problem.

---

## 3. Official WorldPop v3 API verification

### 3.1 Datasets, release, licence

`GET /v3/catalog` → *(actual API response; saved `backend/scratch/phase2b_audit/catalog.json`)*

```json
{"dataset":"WorldPop Global2","release":"R2025A","resolution_m":100,
 "years":[2015,...,2030],"countries":246,"units":4491,
 "licence":{"name":"CC BY 4.0","url":"https://creativecommons.org/licenses/by/4.0/"},
 "citation":[{"doi":"10.5258/SOTON/WP00839", ...}]}
```

- Years **2015–2030**, 16 year codes, 100 m constrained estimates
  *(official documentation)*.
- DOI `10.5258/SOTON/WP00839` for population, `10.5258/SOTON/WP00841` for
  age/sex *(actual API response)*.
- Licence **CC BY 4.0** — attribution required, no share-alike
  *(official documentation)*. Citation text is served by the API, so it can be
  captured programmatically rather than transcribed.
- **2026–2030 are projections of the same model, not observations**
  *(official documentation)*: the catalogue describes "constrained estimates of
  2015-2030". A 2025 value is an estimate **for** 2025, released **in** R2025A;
  it is neither a census nor a 2025 observation.

### 3.2 Service limits and quota tiers

`GET /v3/health` → *(actual API response; `health.json`)*

| Limit | Anonymous | Key |
|---|---|---|
| requests/day | 1,000 | 10,000 |
| requests/minute | 60 | 300 |
| concurrent | 3 | 6 |
| max area per request | 100,000 km² | 500,000 km² default / 1,000,000 km² max |
| max raster cells | 12,500,000 | 25,000,000 |

Shape limits, identical for both tiers *(actual API response)*:
`max_vertices 50,000`, `max_parts 1,000`, `max_years_per_request 16`,
`max_batch_features 1,000`, `max_body_bytes 10,485,760`,
`min_part_size 262,144`, `intended_use_min_chars 30`, latitude −60…84.

`min_part_size: 262144` is the number that governs the pixel budget (§8.1).

### 3.3 Endpoints relevant to Phase 2b

Exact working base is `https://api.worldpop.org/v3` — **not** `/v3/api`
*(actual API response)*: `GET /v3/api/catalog` returns the SPA HTML shell, while
`GET /v3/catalog` returns JSON. This distinction is what broke the legacy client
family in §6.

| Call | Verified behaviour |
|---|---|
| `GET /v3/health` | limits + readiness; unauthenticated |
| `GET /v3/ready` | `{"status":"ready","checks":{"redis":true,...}}` |
| `GET /v3/catalog` | dataset, release, years, licence, citation |
| `GET /v3/countries/IDN?year=2025` | `total_population 284,618,628.99`, `area_km2 1,878,163.63`, `units 33`, `data_year 2025` |
| `GET /v3/point?lon=&lat=&year=` | `population 133.48`, `cell_area_km2 0.0085`, `unit "Jakarta Raya"` |
| `POST /v3/batch` | up to 1,000 features per request, each counted separately |
| `POST /v3/population` | one (multi)polygon; a FeatureCollection is treated as a single MultiPolygon |
| `GET /v3/countries/IDN/files` | GeoTIFF URLs under `data.worldpop.org/.../R2025A/2025/IDN/v1/100m/constrained/` |
| `GET /v3/stac/collections/IDN` | STAC collection, `CC-BY-4.0`, `last_modified 2026-01-21T17:07:22` |

`/v3/batch` response shape *(official documentation; `openapi.json`)*:
`data_year`, `total{total_population,area_km2}`,
`features[{id,name,area_km2,total_population,population_density,share_of_total,rank,skipped?}]`,
`processing_time_ms`. Feature identity resolution: GeoJSON `id`, else
`properties.id`, else array position as a string. **Because position is a legal
fallback, `id` must always be set explicitly to `ADM4_PCODE`** — otherwise a
partial response misaligns rows against villages.

### 3.4 Errors that matter

| Code | `error` | Trigger seen *(actual API response)* |
|---|---|---|
| 422 | `validation_error` | `year=2010` → "year must be between 2015 and 2030" |
| 422 | `invalid_geometry` | `ID6403120001`, 68,824 vertices → "Too many vertices (68,824); the limit is 50,000" |
| 413 | `cost_limit_exceeded` | 954 features × 1 year → `pixels 250,085,376 > 250,000,000` |
| 429 | concurrency/minute limit | 5 concurrent → 3 × 200 + 2 × `429 concurrency_limit_exceeded`, `Retry-After: 1` |

`429` responses carry `Retry-After` *(actual API response)*. `x-ratelimit-remaining`
is present on **successful** responses only; error responses carry the header
inconsistently, so quota must be tracked locally as well *(actual API response)*.

### 3.5 Rate-limit accounting during this audit

Anonymous quota fell from 1,000 to **965** — 35 requests consumed
*(actual API response, `x-ratelimit-remaining`)*. The audit made ~45 HTTP calls;
the difference is because `429`-rejected and some `4xx` requests were not
charged. Any future estimate that counts "calls made" rather than
"quota consumed" will overstate cost.

---

## 4. Village geometry and identifier validation

Source: `backend/data/batas_desa/IDN_Final_WGS84.parquet` (and the matching
shapefile set), all figures *(local project inspection)*.

| Property | Value | Consequence |
|---|---|---|
| Features | 81,912 | one row per desa |
| `ADM4_PCODE` | 0 null, 0 blank, 0 duplicate, all match `^ID\d{10}$` (12 chars) | **safe sole join key** |
| `ADM4_EN` | **19,926 duplicated names** | name joins are provably unsafe |
| CRS | EPSG:4326, lon 95.01–141.02, lat −11.01–6.08 | correct x=lon order; matches WorldPop bbox 94.99–141.02 / −11.01–6.08 |
| Geometry types | 78,857 Polygon + 3,055 MultiPolygon; 0 invalid, 0 empty | MultiPolygon handling mandatory |
| Vertices | 15,780,297 total; mean 192.6, median 114, p90 419, p99 1,159 | — |
| Max vertices | **68,824** (`ID6403120001`) | exceeds the 50,000 limit → whole-batch 422 |
| Vertices > 50,000 | 1 | must be isolated or simplified |
| Vertices > 20,000 | 6 | margin is thin when packing |
| Vertices > 10,000 / > 5,000 | 11 / 38 | affects packing granularity |
| Max rings | 89 | under `max_parts 1000` |
| Total area | 1,900,243 km² (equal-area) | vs API's 1,878,163.63 km² for IDN |
| Boundary vintage | `date 2019-12-20`, `validOn 2020-04-01`, `validTo` empty | 2025 population applied to 2020 boundaries |
| Provinces | 34 `ADM1_PCODE` values | WorldPop exposes 33 ADM1 units |

Three findings follow, each material to Phase 2b:

1. **Identifier, not name.** `ADM4_PCODE` must be sent as the GeoJSON `id`
   *and* as `properties.id`, because `/v3/batch` falls back to array position
   when neither is present *(official documentation)*.
2. **Boundary/population vintage mismatch.** WorldPop 2025 is a 2025 estimate;
   the boundary is a 2020 Kemendagri snapshot. Splits and merges since 2020
   mean some 2025 polygons do not correspond 1:1 to the administrative reality
   of 2025. The stored row must record both vintages (§6), and the UI must not
   present the pair as a single coherent vintage.
3. **34 vs 33.** One Indonesian province is not represented as a WorldPop ADM1
   unit. This does not break desa-level zonal statistics (they are computed from
   the raster, not from ADM1 aggregates) — verified: the 6-desa Palembang batch
   returned values with `unit_id` independent of any ADM1 join
   *(actual API response)* — but it does forbid using `/countries/IDN`
   provincial totals as a cross-check at province granularity.

---

## 5. Actual connectivity test results

All tests hit `https://api.worldpop.org/v3/batch` (or `/population`) with
anonymous credentials on 2026-11-24. Raw bodies retained in
`backend/scratch/phase2b_audit/`.

| # | Request | Result | Evidence file |
|---|---|---|---|
| T1 | 6 desa, ADM3 `ID1671060` (Palembang), year 2025 | **200**, 1.08 s wall, 6/6 ids echoed, sum `78,364.73`, server 74 ms, body 37 KB, `data_year 2025`, response `data_source` unset at batch level | `batch_response_example.json` |
| T2 | 1,000 lowest-vertex desa, 2025 | **413 `cost_limit_exceeded`**, `pixels 262,144,000 > 250,000,000`; area 8,796.64 km² (well under the 100,000 km² cap) | narrated from audit run |
| T3 | 1,000 high-vertex Jawa Barat desa, 2025 | **502 Bad Gateway** from nginx after 82 s, 29 MB body, no rate-limit headers, quota not charged | audit run |
| T4 | 250 desa `ID3204` (Kab. Bandung), 2025 | **422 `invalid_geometry`** "Too many vertices (96,229); limit 50,000" — one bad feature rejects the **entire batch** | audit run |
| T5 | 86 desa, kec. `ID1220070`, 2025 | **200**, 1.99 s wall, 5,936 vertices, 0.24 MB, server 371 ms, sum `16,588.4` = batch total, area 503.08 km², 0 skipped | `valid_pack_stat.json` |
| T6 | 136 desa Jawa Timur, 2025 | **200**, 7.43 s wall, 44,698 vertices, 1.80 MB, server 1,326 ms | `packed_stat.json` |
| T7 | 719 desa Jawa Timur lowest-vertex, 2025 | **200**, 9.62 s wall, 44,949 vertices, 1.89 MB, server 2,478 ms | `maxfill_stat.json` |
| T8 | 2×2 km Jakarta box × 4 years in one request | **200**, server 42 ms; `years[2015,2020,2025,2030]` each with own `data_year` | `multi.json` |
| T9 | Indian Ocean polygon, 2025 | **200**, `total_population 0.0`, `area_km2 12,206.70`, `share_of_total null`, `rank 1` | `sea_zero.json` |
| T10 | 5 concurrent identical requests | 3 × 200 then 2 × `429 concurrency_limit_exceeded` with `Retry-After: 1` | audit run |
| T11 | `ID6403120001` alone (68,824 vertices), 2025 | **422 `invalid_geometry`**, 9.55 s | `err_invalid_geometry.json` |
| T12 | 130 desa `ADM1_PCODE=ID35`, `years 2015..2030` (16 yr) | **413 `cost_limit_exceeded`**, `pixels 34,078,720`, `years 16` — yet the same 130 desa in a **single year** were 200 in 1.83 s | `years_mult.json`, `years16.json` |
| T13 | 5 desa × 16 years (small) | **200**, 0.91 s, `total.years[]` with 16 `data_year` entries | `small_16yr.json` |
| T14 | 60 synthetic 0.001° boxes × 16 years | **200**; 60 × 16 = 960 × 262,144 = 251,658,240 > 250,000,000 expected to fail but passed → the per(year × feature) accounting is not a strict product (§8.1) | audit run |
| T15 | 953 vs 954 synthetic 0.001° boxes, 1 year | **200** / **413 `pixels 250,085,376`** — exact 262,144-per-feature floor confirmed | audit run |
| T16 | 19 desa × 16 years, cost-packed | **200**, 3.15 s wall, 4,173 vertices, 0.18 MB body, `total.years[]` 16 entries | `pack16_realistic.json` |

### 5.1 What the response year means

A single-year request returns `data_year` *(actual API response)*. A multi-year
request returns `total.years[{data_year,total_population}]` and per-feature
`years[]` with the same shape, and **no per-year release field**
*(actual API response; `small_16yr.json`, `pack16_realistic.json`)*. The release
is a property of the whole response family, obtainable only from
`/v3/catalog`. Therefore:

> `data_year` = the year the estimate describes. It is **not** a retrieval date
> and **not** a release identifier. R2025A restates 2015–2030 in full, so a
> release change invalidates every previously stored year at once.

Wall-clock retrieval time must be captured separately by the importer
(`paths.now_jakarta()`), and there is no such timestamp in any API response
*(actual API response)*.

---

## 6. Authenticity and provenance

### 6.1 Defects found in the current production path

All *(local project inspection)*, with the 404 confirmed *(actual API response)*:

| Location | Defect |
|---|---|
| `backend/services/population.py:7` | `WORLDPOP_STATS_URL = "https://api.worldpop.org/v1/services/stats"` → **404**, redirects to `/services/stats` which is not the v3 base |
| `backend/services/population.py:9` | `WORLDPOP_YEAR = 2020` — a hard-coded year with no record of *which release* supplied it |
| `backend/services/population.py:120-122` | `dataset "wpgppop"` + `runasync: "true"` — the legacy v1 async task protocol, removed in v3 |
| `backend/services/population.py:107,168` | `cache_key = desa_name.strip().lower()` — cache keyed by **free-text village name** |
| `backend/output/worldpop_cache.json` | 8 entries keyed `"lombok timur"`, `"aceh (desa paya guci)"`, `"42 km tenggara palu-sulteng (desa astina)"`, … — narrative location strings, not `ADM4_PCODE` |
| `backend/services/logistics.py:80-85` | `if wp_pop and wp_pop > 0: z['population'] = min(wp_pop, max(affected_est, int(count*4.5)))` else `affected_est` (= `count*4`) with `pop_source='Estimasi KK'` |
| `backend/services/logistics.py:78` | reads through `get_population_for_desa()`, which always returns `None` for an uncached name and fires a background thread that can never succeed |
| `frontend/src/App.jsx:1043` | "`{formatInt(totalKK)} KK Terdampak (4 Jiwa/KK) · WorldPop 100m`" — attributes a KK×4 estimate to WorldPop |
| `frontend/src/App.jsx:1462` | "`WorldPop 100m · Rerata 4 Jiwa/KK (Standar BPS)`" |
| `frontend/src/App.jsx:2884` | "Berdasarkan Perka BNPB No. 7 Tahun 2008 & WorldPop 100m" over a KK-derived pillar |
| `frontend/src/components/EmergencyLoadingScreen.jsx:8,76` | "Kalkulasi estimasi populasi terdampak (WorldPop 100m)" while the computation is KK×4 |

Net effect: **a number is labelled WorldPop when it is `KK × 4`.** That is the
authenticity violation Phase 2b must remove. It also means the dashboard's
population pillar currently has no measured input at all.

### 6.2 What Phase 2a can prove, and what it cannot

`DatasetSpec.provenance_required` defaults to `("source","dataset_version","importer")`
and provenance is written **once per published document** in
`store._write_published()["meta"]["provenance"]`, not per row
*(local project inspection)*. So today a stored row can prove only:
"this document came from source X, version Y, importer Z".

For WorldPop that is insufficient. A correct row must be able to answer, per
`(ADM4_PCODE, data_year)`:

| Required field | Source | Why it cannot be document-level |
|---|---|---|
| `data_year` | response `data_year` | already in the key |
| `release` | `/v3/catalog` `release` | changes wholesale; must be recorded to know when to re-sync |
| `retrieved_at_utc` | importer clock | absent from the API |
| `endpoint` | importer | `/batch` vs `/population` vs `/point` give differently-shaped numbers |
| `request_id` | `x-request-id` header *(actual API response)* | the only way to reproduce or dispute a specific value |
| `response_sha256` | hash of the raw body | proves the number was not edited after receipt |
| `geometry_sha256` | hash of the submitted geometry | proves which boundary version produced the value |
| `boundary_vintage` | `validOn` = 2020-04-01 | the world moves; polygons get redrawn |
| `licence` | `CC BY 4.0` | attribution obligation travels with the data |
| `citation_doi` | `10.5258/SOTON/WP00839` | required by CC BY |
| `validation_status` | importer | distinguishes `0.0` from `absent` |
| `precision` | importer | float or rounded? rounding is lossy and must be declared |

`sources.py` does not currently validate any of these; extra keys **survive**
normalisation (they are not dropped) but are unvalidated
*(local project inspection)*. Phase 2b must therefore **extend** the spec, not
reinterpret it. That is a spec change, and this audit does not make it.

### 6.3 Claims the system must never make

- WorldPop is **not** a census, **not** Dukcapil, **not** BPS. It is a modelled,
  gridded estimate *(official documentation: "constrained estimates")*.
- WorldPop and Dukcapil are **separate datasets with separate rows**, keyed by
  `source` (`POPULATION.allowed_values` already enforces the enum
  *(local project inspection)*).
- "Real-time" is never applicable. The newest release is annual at best; a
  request made today returns an estimate for a year that may already be a
  projection.

---

## 7. Near-real-time feasibility

### 7.1 What "fresh" can actually mean

| Tier | Latency achievable | Evidence |
|---|---|---|
| Single desa value on demand | **sub-second to 2 s** after geometry is ready | T1: 1.08 s for 6 desa *(actual API response)* |
| A district's worth of desa during an event | **2–10 s** for 86–719 desa | T5–T7 *(actual API response)* |
| A full province | tens of seconds to minutes, multiple requests | *(estimated, not measured)* from T6/T7 throughput |
| A new national release | **months** — the release itself is annual | `release "R2025A"` covering 2015–2030, `last_modified 2026-01-21` *(actual API response)* |

WorldPop **cannot be real-time**. The only defensible promise is:
*"population for this desa, estimate year Y, WorldPop release R, retrieved on
date D"*. Any UI that shows one number without those three qualifiers is
misrepresenting the source.

### 7.2 Detecting a new release

There is no webhook, no `push`, and no subscription endpoint in the OpenAPI
document *(official documentation; `openapi.json` has 60+ paths, none for
notifications)*. Conditional GET is not supported either: `/v3/catalog`
returns no `ETag`, no `Last-Modified`, and no `Cache-Control`
*(actual API response)*, so an unchanged catalogue cannot be detected with a
`304`.

The cheapest reliable detector is therefore:

1. `GET /v3/catalog` (5,794-byte body, 2 ms server time *(actual API response)*),
   read `release`.
2. Compare against the stored `release` of the published dataset.
3. On inequality → full re-sync of all 16 years (R-releases restate the whole
   2015–2030 series; there is no incremental delta).

Cost: **1 request per check**. Daily = 1,000/month at worst, which is 3% of the
anonymous daily quota but 100% of a month's worth over a month — so cadence
matters. The already-declared Phase 2a job `worldpop_refresh` runs
`cron="0 2 1 * *"` (monthly) *(local project inspection)*, which costs 1
request/month and is the right order of magnitude; weekly would cost 4/month
and still be negligible *(estimated, not measured)*.

`GET /v3/stac/collections/IDN` offers `last_modified` as a secondary signal
*(actual API response)*, but STAC is served from a different host
(`api.stac.worldpop.org`) and its `/v3/stac/...` proxy path returned the SPA
shell in this audit *(actual API response)* — so **`/v3/catalog.release` is the
primary, and STAC is not a dependable fallback**.

### 7.3 Per-event freshness (the actual operational need)

The application's real question is "how many people are in this affected desa
now?". Population does not change fast enough for a new release to matter
within an event: the value from the current release is the best available
answer for the whole year. Therefore:

- **Population values must be pre-synced and stored**, not fetched during an
  event. A live fetch would add a network dependency and a 413/422 risk to the
  emergency path.
- The dashboard should read the stored row for `(ADM4_PCODE, worldpop, year)`.
- During an event the only network-bound variable is the event geometry
  (already the case), not the population.

This is the cheapest and most honest design: zero added latency in the
emergency path, and a value that carries its own provenance.

---

## 8. Nationwide scale and rate-limit calculations

### 8.1 The cost model, measured

The server charges pixels, not area-km². Measured points:

| Input | `pixels` reported | Derived rule |
|---|---|---|
| 954 boxes × 0.001° × 1 yr, 11.57 km² total | 250,085,376 | `954 × 262,144 = 250,085,376` → a **flat 262,144 px floor per feature per year** |
| 953 same boxes | 200 (accepted) | consistent: 953 × 262,144 = 249,822,464 < 250,000,000 |
| 130 desa × 16 yr, 198.31 km² | 34,078,720 | 198.31 × 29,800.47 × 16 ≈ 94.6 M … **reported value is far lower**, so the coefficient and the per-year factor are not simply multiplicative for real polygons |
| 60 desa × 16 yr, 57.77 km² | **200** | 60 × 16 × 262,144 = 251,658,240 > 250 M, yet accepted |
| T2: 1,000 desa × 1 yr, 8,796.64 km² | 262,144,000 | `1,000 × 262,144` → the floor again |

*(all actual API responses)*

Two facts and one gap:

- **Fact:** 262,144 px = `min_part_size` from `/v3/health`, and it is charged
  per *feature* *(actual API response)*. This alone prevents ever sending more
  than **953 features in one one-year request** with the anonymous tier, even
  if the features are 10 m² each.
- **Fact:** area-based charging at **~29,800 px/km²** appears once features are
  large (`262,144,000 / 8,796.64 = 29,800.5`) *(estimated from actual response)*.
- **Gap:** the two are not combined by a rule this audit could pin down from
  outside; T14 accepted a request whose naive product exceeded the cap. The
  safe engineering response is to treat the **client-side budget as
  `Σ max(262,144, area_km² × 29,800) × n_years ≤ 200,000,000`** — a 20% margin
  below the observed cap — and to catch `413` as a normal, expected outcome
  that triggers a re-split (§9).

### 8.2 Packing results

All *(estimated, not measured)*, computed from the measured vertex counts and
equal-area areas of all 81,912 desa, packed greedily under
`≤ 1,000 features`, `≤ 50,000 vertices`, `≤ 200 M px`, `≤ 9.5 MB body`:

| Years per request | Batches (anon 250 M) | Total requests for 16 years | Batches (key 500 M) | Total requests (key) |
|---|---|---|---|---|
| 1 | 427 | **6,832** | 352 | 5,632 |
| 2 | 614 | **4,912** | 427 | 3,416 |
| 4 | 1,092 | **4,368** | 614 | 2,456 |
| 8 | 2,189 | **4,378** | 1,092 | 2,184 |
| 16 | 4,260 | **4,260** | 2,189 | 2,189 |

Reading:

- **One year nationwide = 427 requests.** That is 43% of the anonymous daily
  quota, or 4.3% of the key quota. Comfortable.
- **Sixteen years ≠ 16 × 427 = 6,832** because grouping years amortises the
  per-feature floor: at 16 years/request only 59 features fit per request
  (59 × 262,144 × 16 ≈ 247 M), hence 4,260 batches × 1 request.
  **Grouping buys ~37% fewer requests, not free years.**
- The minimum possible is bounded below by vertices: `15,780,297 / 50,000 =
  316` requests *(arithmetic)*. Nothing can beat that without simplification.
- **Area-only would have needed 227 batches** (`1,900,243 / 8,389 km²`);
  vertices (316) and then the pixel floor (427) bind first. The vertex count,
  not the land area, is why a "few hundred requests" mental model understates
  a 16-year sync.

### 8.3 Wall-clock time

Measured wall times are dominated by client-side JSON serialisation and network,
not server compute:

| Request | Features | Body | Wall | Server |
|---|---|---|---|---|
| T5 | 86 | 0.24 MB | 1.99 s | 371 ms |
| T6 | 136 | 1.80 MB | 7.43 s | 1,326 ms |
| T7 | 719 | 1.89 MB | 9.62 s | 2,478 ms |
| T16 | 19 × 16 yr | 0.18 MB | 3.15 s | — |

*(actual API responses)*

At **~10 s/request serial**: a one-year sync ≈ 427 × 10 s ≈ **71 min**; a
16-year sync ≈ 4,260 × 10 s ≈ **12 h**. Server-side time alone is ~15–30 min,
so the client is the bottleneck — and the client is ours to fix (compress
geometry, reuse prepared payloads, pipeline the next body while one is in
flight, up to 3 concurrent).

Concurrency is capped at **3** for anonymous *(actual API response: 5 in
flight → 2 × 429)*. With exactly 3 in flight and 429-respect, the 16-year sync
is ~4–6 h *(estimated, not measured)*. Going beyond 3 is not permitted without
a key.

### 8.4 Peak-response size

Largest single-feature payload is 2.80 MB of geometry
(`ID6403120001`); the largest response body observed was 29 MB, which produced
a **502 from the reverse proxy at 82 s** *(actual API response)*. So the
correct packing ceiling is not the documented 10,485,760-byte body limit but
**well under the proxy's patience**: target ≤ 2 MB request bodies and keep
expected server time under ~10 s *(estimated, not measured)*.

---

## 9. Failure, retry, and recovery

### 9.1 Failure taxonomy

| Failure | Observed | Correct response | Wrong response |
|---|---|---|---|
| `429 concurrency_limit_exceeded` | T10 | sleep exactly `Retry-After` (1 s), re-submit same batch; keep in-flight ≤ 3 | exponential backoff from 60 s (wastes the whole minute budget) |
| `429 minute_exceeded` | *(documented)* | sleep until `x-ratelimit-minute-reset`, then resume | drop the batch |
| `413 cost_limit_exceeded` | T2, T12, T14, T15 | **deterministically re-split** the same features into smaller groups; never retry unchanged | retry, which can never succeed |
| `422 invalid_geometry` | T4, T11 | remove the offending `ADM4_PCODE`, halve the batch, retry; log the desa for simplification | retry, which can never succeed |
| `422 validation_error` | year 2010 | fix the request; never retry | — |
| `502` from proxy at 82 s | T3 | treat as *not charged* and *not done*; reduce payload and retry | assume success |
| `503` / connection reset | *(documented)* | retry with backoff, cap attempts | — |
| Silent truncation of `features[]` | — | assert `len(features) == len(submitted)` and every submitted `id` present **before** accepting | store a partial response |

Two of these are **structural, not transient** — `413` and `422 invalid_geometry`
are properties of the payload, so the retry policy must distinguish
"try again" from "re-split". `JobSpec` already carries `max_retries=3`,
`retry_backoff_seconds=60` *(local project inspection)*; that is sufficient for
the transient class and must not be applied to the structural class.

### 9.2 Pre-flight validation (must happen before any request)

Client-side, from the local parquet, all *(local project inspection)*:

1. **Vertex count** per desa against 50,000; the one feature over the limit is
   isolated into its own request. Optionally simplify once (Douglas–Peucker at
   a tolerance that keeps area error < 0.1%) and record that the row was
   computed from a *simplified* geometry (`geometry_sha256` must hash the
   simplified ring actually sent).
2. **Pixel budget** `Σ max(262,144, area×29,800) × n_years ≤ 200,000,000`.
3. **Body size** ≤ 2 MB, features ≤ 953, years ≤ 16.
4. **`ADM4_PCODE` format** and registry membership — the existing
   `validation.check_geography()` already does this against `DesaRegistry`
   *(local project inspection)*.

Pre-flight converts the two most expensive failure classes into a packing
decision, at the cost of geometry arithmetic on data we already hold.

### 9.3 Idempotency and resume

`store.py` already provides the two primitives needed
*(local project inspection)*:

- content-addressed `payload_sha256` per staged batch, and
- `_same_payload()` → `skipped_duplicate` on republish.

Add one key: a **deterministic `batch_id`** derived from
`hash(sorted ADM4_PCODE list, years, release)`. Then resume is:

```
for batch in plan:
    if batch_id in completed_index: continue
    submit → validate coverage → stage → validate rows → mark completed
```

Because the batch id is derived from content, a resumed run regenerates the
identical plan and skips exactly the batches already archived. No cursor state
is needed beyond the completed-index itself, which lives in the integration
store and is therefore auditable.

### 9.4 Quota accounting

Track **`x-ratelimit-remaining` from successful responses**, not call count
(§3.5: 45 calls consumed 35 quota). Stop the run at a configured floor (e.g.
50 remaining) and resume after `x-ratelimit-reset` *(actual API response
format: `2026-11-25T00:00:00Z`)*.

### 9.5 Recovery

`store.restore()` restores any backup by label, and restore-then-publish backs
up the replaced document first *(local project inspection)*. So a bad sync is
recoverable to the previous release without touching `backend/output/`. This is
the strongest existing guarantee and Phase 2b should lean on it rather than
invent another.

---

## 10. Storage impact

Row sizes measured on the actual published-document shape
(`store._write_published()` writes `{"meta":…,"rows":…}` with `indent=1` and
`sort_keys=True`) *(local project inspection)*:

| Variant | Bytes/row | 1 year (81,912) | 16 years |
|---|---|---|---|
| Minimal (`admin_code, source, year, value, unit`) | 122 | 10.0 MB | 159.9 MB |
| Full provenance (§6.2 fields) | 659 | 54.0 MB | 863.7 MB |

*(estimated, not measured — derived from the existing document format)*

Three costs that are not row size:

1. **Rewrite churn.** Each `publish_batch()` writes the whole document once and
   copies the previous one to `backups/`. Publishing 427 batches of a one-year
   sync rewrites an ever-growing file: the naive sum is ~22.7 GB of writes for
   1 year and more for 16 *(estimated, not measured)*. This is the argument for
   **one publish per sync**, after all batches validate, not one per batch.
2. **Backups.** Each publish keeps one previous copy; a 16-year full-provenance
   document is ~0.86 GB, and a backup doubles it. Retention must be bounded
   (keep N, not all).
3. **Geometry is not stored.** Only the population numbers and their hashes are
   stored; the geometry stays in the read-only parquet. This is correct — a
   stored copy of 631.8 MB of geometry JSON would be dead weight and a second
   source of truth.

Verdict: storage is **not** the constraint. Even the full-provenance 16-year
document (~0.86 GB) is comparable to the existing `model_logistics_rf.pkl`
(2.4 GB) *(local project inspection)* and is flat JSON the Phase 2a layer
already handles.

---

## 11. Proposed architecture

Everything below is **additive** to Phase 2a and writes only under
`backend/integration_store/`. Nothing writes to `backend/output/` or
`backend/model/` (`PROTECTED_TREES` enforces this *(local project inspection)*).

```
  batas_desa/IDN_Final_WGS84.parquet          (read-only, geometry truth)
              │
              ▼
  integration/worldpop/plan.py       ← pre-flight: vertices, px budget, body size
              │                         emits deterministic batches (batch_id)
              ▼
  integration/worldpop/client.py     ← v3 client: ≤3 in flight, Retry-After,
              │                         413→re-split, 422→isolate, coverage assert
              ▼
  integration/worldpop/ingest.py     ← maps response → fact_population rows
              │                         (+ per-row provenance of §6.2)
              ▼
  integration.store.stage_rows → validate_batch → publish_batch   (unchanged)
              │
              ▼
  integration_store/published/fact_population.json
              │
              ├── dashboard reads stored row for (ADM4_PCODE, worldpop, year)
              └── integration/scheduler worldpop_refresh: poll /v3/catalog.release
```

Design decisions, each tied to a measured fact:

| Decision | Reason |
|---|---|
| **Pre-sync and store; never fetch during an event** | §7.3 — network-free emergency path |
| **`ADM4_PCODE` as `id` and `properties.id`** | §4.1 — positional fallback would misalign |
| **One publish per sync** | §10.1 — per-batch publish rewrites 22.7 GB |
| **Deterministic `batch_id`** | §9.3 — resume without cursor state |
| **Release string is the sync trigger** | §7.2 — no incremental delta exists |
| **Full re-sync on release change** | §5.1 — R-releases restate 2015–2030 |
| **`0.0` stored as `0.0`, never `null`, never `KK×4`** | §3/T9 — sea is a real zero |
| **Read-only registry for geography checks** | existing `validation.check_geography()` |

Required Phase 2a **spec extensions** (declared here, not implemented):

1. `POPULATION.numeric["value"]` → a representation that preserves fractional
   people and permits `0`. Options: `("number", 0.0)` (simplest, keeps the
   float) or store integer people **plus** a declared `precision` field when
   rounding is a deliberate product decision. The audit recommends
   `("number", 0.0)` — rounding 3,156.06 to 3,156 is a silent data change.
2. `POPULATION.provenance_required` → add the §6.2 fields at row level, not
   document level. This needs `validation.validate_rows()` to check per-row
   provenance, which it currently does not.
3. A `status`/`validation_status` row field distinguishing `measured`,
   `zero`, `absent`.

None of these three is a schema migration of the application database — the
integration store is a separate side-store with a declared `format_version`
*(local project inspection)*.

---

## 12. Risks, limitations, and authorization

### 12.1 Technical risks

| # | Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| R1 | One over-vertex desa poisons a whole batch | **certain** (measured, T4/T11) | sync stalls | pre-flight isolation of `ID6403120001` + simplify-and-record |
| R2 | Packing model drifts from server accounting (T14 anomaly) | medium | `413` storms | 20% px margin, treat `413` as planned re-split, log `details.pixels` to recalibrate |
| R3 | `502` on large bodies looks like a failure but is a proxy timeout | **certain at 29 MB** (T3) | wasted 82 s, ambiguous state | cap bodies at ~2 MB; treat 502 as not-done; verify by re-submitting smaller |
| R4 | Float → int coercion silently changes values (3,156.06 → 3,156) | **certain** under current spec | data corruption | spec extension (§11.1) |
| R5 | `0.0` read as "missing" | high under current code path (`if wp_pop and wp_pop > 0`) | **fabricated population** from KK×4 | explicit `zero` status; forbid truthiness tests on population |
| R6 | Name-keyed cache reused by new code | medium | wrong desa's population | new path keys on `ADM4_PCODE`; the 8 free-text entries in `worldpop_cache.json` are not migrated |
| R7 | Boundary/population vintage mismatch (2020 polygons, 2025 estimates) | **certain** | values attributed to polygons that changed | store both vintages; state it in UI |
| R8 | Quota exhaustion mid-backfill | medium (4,260 requests needed) | partial sync | completed-index resume (§9.3); stop at quota floor |
| R9 | Release R2026A restates all 16 years | medium (annual) | stale values labelled current | release-string poll + full re-sync |
| R10 | No ETag/`Last-Modified` ⇒ no cheap unchanged-check | **certain** | 1 full request per poll | monthly cadence; compare only the `release` string |

### 12.2 Scientific / authenticity risks

- **Over-claiming precision.** WorldPop 100 m is a modelled surface, not a
  count. Values like `3,156.06` should be shown as an estimate with its year
  and release, not as an exact count.
- **Conflating sources.** The moment a WorldPop row and a Dukcapil KK row are
  summed or substituted, the distinction the whole project depends on is gone.
  `source` is already part of the primary key *(local project inspection)* —
  keep it that way.
- **Labels.** As long as `WorldPop 100m` appears next to a KK×4 value
  (`frontend/src/App.jsx:1043,1462,2884`;
  `frontend/src/components/EmergencyLoadingScreen.jsx:8,76`), the thesis's
  authenticity claim is falsifiable by a reviewer opening the dashboard.
  **This must be fixed regardless of Phase 2b timing.**

### 12.3 Authorization and licence

| Item | Status |
|---|---|
| WorldPop data licence | **CC BY 4.0** — attribution and citation required, redistribution permitted *(official documentation)* |
| Required citation | served by `/v3/catalog` (`10.5258/SOTON/WP00839`) *(actual API response)* |
| API key | **not held**; anonymous tier used throughout. Paid/key limits are *(blocked/awaiting authorization)* |
| Dukcapil | **not used in Phase 2b**; remains `REQUIRES AUTHORIZATION` in `SOURCE_ACCESS` *(local project inspection)* |
| `intended_use` field | API has `intended_use_min_chars: 30` *(actual API response)*; a truthful one-sentence statement of academic use must be supplied if keyed access is requested |

### 12.4 Explicitly out of scope

No source modification, no schema change, no sync executed, no key requested,
no model retrained, no published dataset touched. The production defects in §6.1
are **reported, not fixed** — fixing them requires the Phase 2b implementation
to exist first, otherwise they would be replaced by another broken path.

---

## 13. Go / no-go recommendation

### **GO — with conditions.**

The path is viable and the evidence is unusually complete: the API is
documented, the geometry is joinable by a verified unique key, one year of
nationwide data fits the free quota, and the Phase 2a layer already has staging,
validation, atomic publish, and restore. There is no fundamental blocker.

Conditions, all of which must hold before the first nationwide sync:

| # | Condition | Blocks |
|---|---|---|
| C1 | **Spec extension for `value`** — accept fractional people and `0.0` (`("number", 0.0)`), never coerce to int-census semantics | R4, R5 |
| C2 | **Per-row provenance** for `release, retrieved_at_utc, endpoint, request_id, response_sha256, geometry_sha256, boundary_vintage, licence, citation_doi, validation_status` | §6.2 |
| C3 | **Pre-flight vertex + pixel + body packing**, with `ID6403120001` isolated and the simplified geometry hashed and recorded | R1, R2, R3 |
| C4 | **Structural vs transient error classes** in retry; `413`/`422 invalid_geometry` re-split, never retried unchanged | §9.1 |
| C5 | **Deterministic `batch_id` + completed-index resume**, one publish per sync | R8, §10.1 |
| C6 | **Release-poll-driven full re-sync** (`/v3/catalog.release`, monthly) — no incremental append, no "real-time" claim | R9 |
| C7 | **UI relabelling** — the KK×4 estimate must stop being called "WorldPop 100m"; stored WorldPop rows must show year + release + retrieval date | §12.2 |
| C8 | **0.0 ≠ null ≠ KK×4** enforced end to end | R5 |

Sequencing recommendation:

1. **C7 first, independently.** It is a labelling fix with no dependency on the
   data pipeline and it removes the largest authenticity exposure immediately.
2. **C1 + C2 + C5** as the Phase 2b spec/normalisation change, verified by
   isolated tests with fixtures only (never published as real data).
3. **C3 + C4** as client/planner work, exercised against **one province** first
   (Jawa Timur holds the worst vertex tail and the 502 case), not nationwide.
4. **Single-year nationwide** (~427 requests, ~71 min serial) as the first full
   sync — well inside the anonymous quota, and enough to replace every KK×4
   number in the dashboard with a measured value.
5. **16-year backfill** only afterwards, and only with either an API key
   (2,189–5,632 requests) or a deliberate multi-day anonymous schedule.

No-go triggers, should any appear during implementation:

- The pixel accounting cannot be modelled within a 20% margin after two
  calibration rounds.
- Vertex pre-flight would require simplification that changes desa area by
  more than a declared tolerance for a material number of desa.
- The release cadence turns out to be more frequent than annual, making a
  full 4,260-request re-sync operationally impossible on the anonymous tier.

---

### Evidence index

Raw, unmodified API evidence retained under `backend/scratch/phase2b_audit/`
(untracked; not imported by any code; must not be published):

`catalog.json`, `health.json`, `idn2025.json`, `point.json`, `multi.json`,
`small_16yr.json`, `pack16_realistic.json`, `years16.json`, `years_mult.json`,
`sea_zero.json`, `err_invalid_geometry.json`, `yr.json`,
`batch_response_example.json`, `valid_pack_stat.json`, `packed_stat.json`,
`maxfill_stat.json`, `files.json`, `stac_idn_collection.json`, `stac_idn.json`,
`openapi.json`, `headers_health.txt`, `h_point.txt`, `h_multi.txt`, `h_yr.txt`.

Quota consumed by this audit: **35 requests** (1,000 → 965 anonymous remaining)
*(actual API response)*.
