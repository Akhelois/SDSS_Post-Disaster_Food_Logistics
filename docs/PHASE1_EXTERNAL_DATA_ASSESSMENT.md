# Phase 1 — External Data Source Assessment

Three candidate sources: **InaLogPal (BNPB logistics)**, **WorldPop (population)**, **Dukcapil (household/KK aggregates)**.
Every status below was established by direct request during this phase; estimates are marked `[INFERENCE]`.

Legend: `VERIFIED` = observed working request + captured response shape · `BLOCKED` = confirmed unusable without changed conditions · `REQUIRES AUTHORIZATION` = technically different from blocked: access exists but needs a written agreement/credential.


## Status summary

| Source | What it actually provides | Status | Usable in Phase 2? |
|---|---|---|---|
| InaLogPal SADD calculator | Per-desa **need estimate** (`estimasi`) for 8 commodity categories, given disaster type | `VERIFIED` for the public endpoint; `REQUIRES AUTHORIZATION` for automated ingestion | Partial — needs/demand only, server-side proxy, only with written permission |
| InaLogPal inventory / WMS | Actual warehouse **stock** per location | `BLOCKED` | No — login required, WMS page is a placeholder |
| WorldPop v3 | Per-polygon population totals at 100 m, 2025 | `VERIFIED` (unauthenticated, batch) | Yes — primary population source |
| WorldPop v1 (current code) | — | `BROKEN` (404, retired) | No — code must migrate |
| Dukcapil national API | Aggregate KK per desa | `BLOCKED` (does not exist publicly) | No |
| Dukcapil per-kabupaten PDF | Aggregate KK per desa (semester) | `REQUIRES AUTHORIZATION` | Conditional — manual/authorized import only |

Access categories used in this revision (kept distinct, as required):

- **`VERIFIED` access** — observed working request + captured response shape.
- **`REQUIRES AUTHORIZATION`** — technically reachable but needs a written agreement / credential / institutional permission.
- **`BLOCKED` access** — confirmed unusable today (does not exist publicly, placeholder, or dead host).

## 0. InaLogPal SADD Local Calculator — operational reference (interview)

The BNPB interview identified the **Local Calculator** inside InaLogPal SADD as an existing operational tool for estimating disaster-related needs. Recorded capabilities and concepts:

| Capability (interview) | Relevance to this project |
|---|---|
| Select province → regency → district → village | mirrors our `adm1`–`adm4` hierarchy; selection maps to `kode_wilayah` |
| Select disaster type | matches our event types and `fact_requirement.event_key` |
| Enter or estimate affected population | aligns with O3 (affected population) — a distinct quantity, not raw population |
| Calculate needs for different periods | aligns with the four horizons (3/7/14 days, first month) in O1 |
| Apply standards from responsible ministries/institutions | aligns with configurable `dim_standard` (O2) |

**Do not assume** the Local Calculator's internal calculation engine or its underlying data is publicly accessible. The public `get-data` endpoint (§1.1) exposes a per-category `estimasi`, but the internal standards, formulas, and datasets are not published. Treat the Calculator as a **reference for capability and standards shape**, never as an embeddable engine or a data harvest target.

---

## 1. InaLogPal (BNPB — "Open Jok Lap" / SADD)

### 1.1 What was verified

Base host: `https://bnpb-ojlp...` (public SADD calculator front end).

Working endpoint — the SADD need calculator:

```
POST /api-sadd/api/get-data/{categoryId}
Content-Type: application/json

{"jumlah_penduduk":[{"kode_wilayah":"1101022001","override_pop":765}],
 "bencana":"Banjir", ...}
```

Response carries an `estimasi` block: the **estimated requirement** for the category, computed from a baseline population and the chosen disaster. This is a *need*, i.e. demand-side planning, **not** warehouse inventory.

Other verified facts:

| Item | Observation |
|---|---|
| `GET /api-sadd/api/get-data/{id}` | `405 Method Not Allowed` — endpoint is POST-only |
| `get-bencana` | returns `["Kekeringan","Banjir","Banjir Bandang","Tanah Longsor","Gempabumi","Likuifaksi","Letusan Gunung Api","Tsunami"]` |
| Category ids 2–9 | Air Minum, Sanitasi/Jamban, Tenda/Shelter, Pangan, … Kesehatan Jiwa (each a `get-data` call) |
| Baseline population used by SADD | SIAK/Dukcapil **2024** figures, e.g. `1101022001 → 765`, `1101022002 → 1567` |
| Key format | 10-digit `kode_wilayah` — matches `ADM4_PCODE[2:]` |
| Inventory / WMS | Requires login; `bnpb-ojlp/web_admin` exposes a username/password form, `/login` answers `200`; the WMS page itself renders **"Halaman ini akan Segera Hadir"** (coming soon) |

Blocking conditions for automated ingestion (all `VERIFIED`):

- Cloudflare in front of the host: cross-origin preflight `OPTIONS` from a foreign `Origin` → **HTTP 521**; browser cross-origin calls from our frontend would fail.
- `robots.txt` disallows AI-bot user agents.
- Site availability is intermittent (observed `521` / `400` in repeated probes).
- No published ToS/API terms found authorizing programmatic use.

### 1.2 Interpretation rule (must be encoded, not lost)

- `estimasi` = **demand / requirement estimate**.
- Warehouse stock = **inventory** (unavailable).
- These are distinct measurements and must never be written into the same column or compared as if interchangeable.
- SADD baseline population is **not** a population source for us — it is an input the calculator already baked in. Do not harvest it as our population value.

### 1.3 What Phase 2 may do

1. Only after **written authorization** from BNPB/InaLogPal: stand up a **server-side read-only proxy** (the CORS 521 makes direct browser calls impossible; the proxy also centralises auth and can add a fixed delay/backoff).
2. Treat every SADD value as a `need_estimate` metric with provenance `inalogpal_sadd`, disaster-type-scoped, and stamp it with `fetched_at`.
3. Do **not** scrape, do **not** bypass the login wall, do **not** assume an undocumented REST API for inventory.
4. Until authorized: mark the InaLogPal slot `REQUIRES AUTHORIZATION` in the UI/data model; ship WorldPop + Dukcapil first.

---

## 2. WorldPop

### 2.1 Current code status — broken

`backend/services/population.py` calls `https://api.worldpop.org/v1/services/stats`. Verified: the v1 service is retired; the request resolves to `302 → 404`. The async fire-and-forget fetch therefore always fails, and the dashboard falls back to KK×4 style estimates (`services/logistics.py`). This is a pre-existing defect, documented, **not modified** in Phase 1.

### 2.2 v3 works unauthenticated

Verified request set:

| Call | Result |
|---|---|
| `GET /v3/countries/IDN/units?year=2025` | 33 ADM1 units, national total **284,618,628.99** |
| `POST /v3/population` (GeoJSON Polygon / MultiPolygon / FeatureCollection) | per-polygon totals; batch of 2 polygons → `54,811.6` and `15,056.61` |
| Response metadata | `data_source: "WorldPop Global2 R2025A, 100 m"`, `data_year: 2025`, `task_id` |
| `POST /v3/raster` | exists (raster extraction) |
| Rate limit | **1,000 calls/day** without an API key; OAuth2 key via `auth/login` |

`units` are **ADM1 only** — per-desa (ADM4) values must come from **polygon queries**, i.e. we send each desa polygon and read the returned total. That is one call per polygon unless batched; batching a `FeatureCollection` returns per-feature totals (verified with 2 features).

### 2.3 Phase 2 approach

- Replace the legacy call with `POST /v3/population`, sending `batas_desa` polygons in batches (e.g. 25–50 desa per request `[INFERENCE]` to stay well under 1,000/day and under request-size limits).
- Cache to a **new** store keyed by `(adm4_pcode, year, source='worldpop')`. Leave `worldpop_cache.json` (name-keyed, non-unique) untouched — see DB audit finding D1.
- Monthly availability check via `GET /v3/countries/IDN/units?year=<current>` (cheap) instead of re-pulling all polygons.
- Population from WorldPop is a **spatial model estimate** of residents; keep it in `fact_population`, never merged with KK.

---

## 3. Dukcapil (Kemendagri — household aggregates)

### 3.1 No national public aggregate API

| Probe | Result |
|---|---|
| `data.dukcapil...` (aggregate data host) | DNS resolution fails |
| `dukcapil.kemendagri.go.id` | Live, but a general public portal; no desa-level aggregate endpoint |
| National KK API | Not found — `BLOCKED` |

### 3.2 Per-kabupaten publications exist (verified via search snippets)

Kabupaten/city Dukcapil offices publish **"Data Agregat Kependudukan" per semester** as PDFs, frequently disaggregated to 10-digit desa code with a KK count:

- Gunungkidul — "DATA AGREGAT KEPENDUDUKAN … SEMESTER I/II 2025".
- Bantul — "Jumlah Kepala Keluarga Per Kapanewon".
- Purwakarta — semester aggregate PDF.
- Ponorogo — PDF contains **10-digit desa codes + KK counts** (text extracted earlier in this phase; structure evidenced).

Live/reachability caveats (`VERIFIED`):

| Source | Status |
|---|---|
| `dukcapil.ponorogo.go.id` | **403** `cgi-sys/suspendedpage.cgi` (hosting account suspended) |
| `disdukcapil.semarangkota.go.id` | DNS unresolvable |

So even the manual path is unstable per-kabupaten; each office is independent.

### 3.3 Phase 2 approach

- Path = **semi-annual authorized import** (Semester I ≈ mid-year, Semester II ≈ year-end), one PDF per kabupaten.
- Parse to `fact_households(adm4_pcode, period, semester, value, unit='kk', published_at)`.
- Requires an agreement / explicit permission per publisher; **no automated crawling**.
- **Never** collect NIK, names, or addresses — aggregate counts only, at desa granularity or coarser.
- Where a kabupaten PDF gives only kecamatan (ADM3) or kabupaten (ADM2) totals, store at that finer-available level with `adm3_pcode`/`adm2_pcode` and a `granularity` marker; never impute down to desa silently.

### 3.4 Interview findings on Dukcapil currency (VERIFY before use)

Recorded from the BNPB interview; these are **stakeholder statements needing confirmation against the official dataset**, not established facts about the files we will receive:

| Finding | Statement from interview | Verification status |
|---|---|---|
| Population source | The BNPB Local Calculator uses **Dukcapil** population data. | consistent with observed SADD baseline (`SIAK/Dukcapil`, §1.1); confirm with BNPB |
| Last integrated dataset | The last integrated Dukcapil dataset referenced was **2024**. | requires confirmation of the actual dataset vintage |
| Release cadence | Dukcapil data is released **twice per year**, based on semester reporting. | consistent with per-kabupaten semester PDFs (§3.2); confirm release calendar |
| 2025 status | Participants indicated the **2025** data *should have been updated but had not yet been integrated*. | reported gap; treat as `pending` until the current dataset is obtained |

Consequence: any Dukcapil-derived figure must carry its **dataset vintage** (e.g. `2024-S2`) explicitly, and the absence of 2025 integration must be visible as staleness, never silently treated as current.

### 3.5 WorldPop and Dukcapil must remain separate sources

They are **different measurements** and are **never** auto-substituted for one another:

| Source | Nature | Unit | Typical granularity |
|---|---|---|---|
| WorldPop | raster-based population **estimate** (100 m) | people (model estimate) | ADM4 polygon (via polygon query) |
| Dukcapil | administrative/tabular population **or** household data, depending on the authorized dataset obtained | people **or** KK (per the dataset) | ADM4 (or ADM3/ADM2) per the published table |

Rules that must be enforced in the store and UI:

- Do **not** automatically replace WorldPop with Dukcapil (or vice versa). Selection of the population source is an explicit, per-analysis choice.
- Do **not** treat a **KK count as equivalent to a population count**. KK is households; population is people. Any KK→people conversion is an explicit, labelled, versioned metric — never an implicit scaling.
- If a Dukcapil dataset provides population *and* another provides KK, store them as distinct rows/quantities with their own `unit` and `source`.

**Mapping to the same administrative boundaries:** both sources are mapped to the project's canonical key via `kode_wilayah`:

```
WorldPop polygon query  → adm4_pcode      (feature id / polygon order in the request)
Dukcapil desa code      → adm4_pcode      ('ID' + 10-digit code)
Dukcapil kecamatan code → adm3_pcode      ('ID' + 7-digit code), granularity='adm3'
```

Unmatched rows are rejected and logged, never silently dropped or imputed down to a finer level. Both sources ultimately join to `dim_desa` (`PHASE1_DATABASE_AUDIT.md` §4) by `adm4_pcode`, but remain separate rows in `fact_population` vs `fact_households` (or a Dukcapil-population table distinct from WorldPop).

---

## 4. Cross-source consistency contract

| Quantity | Source | Unit | Granularity | Update cadence |
|---|---|---|---|---|
| Residents (model estimate) | WorldPop v3 | people | ADM4 polygon | on demand / monthly check |
| Households (registered) | Dukcapil aggregate | KK | ADM4 (or ADM3/ADM2) | semi-annual |
| Need estimate (planning) | InaLogPal SADD | per category | ADM4 | per disaster event |
| Inventory (stock) | InaLogPal WMS | per item | facility | `BLOCKED` |

Rules:

1. All four are **distinct measurements** joined only by geographic key.
2. No derived metric may silently convert KK↔people or need↔stock; any conversion must be an explicitly labelled, versioned metric.
3. Every record carries `source`, `fetched_at`/`published_at`, and units.

## 5. Access action items (prerequisites for Phase 2)

| # | Action | Owner | Blocks |
|---|---|---|---|
| E1 | Request written authorization + endpoint/terms for InaLogPal SADD (read-only, need-estimate only) | project lead → BNPB | InaLogPal integration |
| E2 | Confirm InaLogPal inventory/WMS availability date (currently "coming soon") | BNPB | Inventory integration |
| E3 | Decide WorldPop API key (raises rate limit above 1,000/day) | project lead | High-volume population refresh |
| E4 | Identify target kabupaten(s) and request Dukcapil aggregate PDFs / data-sharing | project lead → Disdukcapil | Household import |
| E5 | Confirm licensing/attribution text for WorldPop and Dukcapil in the UI | project lead | Publication/redistribution |
| E6 | Confirm the actual integrated Dukcapil **dataset vintage** and whether 2025 (and which semester) is available; obtain the current semester dataset | project lead → Disdukcapil/BNPB | Dukcapil currency (§3.4) |
| E7 | Obtain the **official regulation/document** for each humanitarian standard (per sector), including the reported rice 400→300 g/person/day adjustment | project lead → responsible ministries | `dim_standard` values (O2) |
| E8 | Written confirmation of BNPB's assistance-source tiers and any operational guidance (tier order is guidance, not a hard rule) | project lead → BNPB | assistance-source workflow (O7) |

### 5.1 Access classification by category (required separation)

| Category | Sources | Meaning for Phase 2 |
|---|---|---|
| **`VERIFIED` access** | WorldPop v3 (`/v3/population`, `/v3/countries/...`); InaLogPal SADD public `get-data` probe (read-only, assessment only) | usable now (WorldPop); SADD read-only probe only, no ingest |
| **`REQUIRES AUTHORIZATION`** | InaLogPal SADD automated ingestion (E1); Dukcapil per-kabupaten aggregate PDFs (E4/E6); standards documents (E7) | must not be ingested until permission/agreement |
| **`BLOCKED` access** | InaLogPal inventory/WMS (placeholder); Dukcapil national aggregate API (does not exist); WorldPop v1 (retired) | do not build against these |

### 5.2 Findings still requiring official verification

| Finding | Recorded as | Needs |
|---|---|---|
| Rice requirement 400 g → 300 g/person/day | interview statement (`pending_official_check` in `dim_standard`) | official ministry regulation |
| Local Calculator horizon definitions (3/7/14 days, first month) | interview operational requirement | confirm exact per-period standards |
| Dukcapil 2025 not yet integrated | interview statement | current dataset + vintage |
| Assistance-source tier order | interview operational guidance | BNPB confirmation |
