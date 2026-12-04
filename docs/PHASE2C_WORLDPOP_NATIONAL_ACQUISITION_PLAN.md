# Phase 2C — WorldPop National Acquisition Plan

Target: WorldPop Global2 R2025A, 100 m annual population, for **81,912 desa**
joined on `ADM4_PCODE`, years **2020–2023** (initial), against the existing
`backend/integration/worldpop/` implementation.

Everything below is derived **offline from the current code and the boundary
file** unless marked *estimated* or *unknown*. No live API request was made while
producing this plan. Plan numbers are the **measured output** of
`python -m integration.worldpop.plan_cli plan` on the real `IDN_Final_WGS84.parquet`.

> **Measured vs estimated.** "Measured" = produced by running the planner now or
> quoted from a captured audit response. "Estimated" = arithmetic on measured
> values. "Unknown" = cannot be established without a live request.

---

## 1. What the existing implementation already does

Two acquisition paths exist; only one is wired into the national runner.

### 1.1 `/v3/batch` (the national path — wired into `runner.run_sync`)

- `planner.plan_batches` greedily packs desa into deterministic requests.
- Constraints (`planner.Limits`, copied from `/v3/health`):
  `max_features=1,000`, `max_vertices=50,000`, `pixel_budget=200,000,000`
  (20 % margin under the 250 M anonymous cap), `max_body_bytes=2,000,000`
  (proxy patience, not the 10 MB documented cap), `max_years=16`.
- Pixel floor: `Σ max(262,144, area_km² × 29,800) × n_years`.
- `batch_id = wpop-<sha256(features, years, release)[:20]>` — content-addressed,
  so resume is exact.
- `client.Executor` runs batches with `ThreadPoolExecutor(max_workers=3)`
  (default `concurrency=3` = the anonymous concurrency ceiling), splits `413`/`422`
  batches deterministically in half, isolates a single-feature `422`.
- `runner.run_sync` assembles every `(code, year)`, asserts **exact coverage**,
  refuses if *any* feature is isolated or any batch failed, then publishes once.

### 1.2 `/v3/population` (over-vertex adapter — **not wired into the runner**)

- `population.PopulationClient.fetch` submits a single polygon; if its vertices
  exceed 50,000 it splits into **disjoint** MultiPolygon chunks
  (`plan_part_chunks`) and sums them (`combine`, exact only for disjoint parts).
- `runner.run_sync` / `plan_cli` do **not** call `PopulationClient`. The Sepatin
  rows were produced by an ad-hoc adapter call, not by `run_sync`. **A national
  run that hits over-vertex desa cannot publish until the runner learns the
  `/population` fallback** (see §6, risk R1).

---

## 2. Measured national plan (2020–2023)

Command run offline (no network):

```
python -m integration.worldpop.plan_cli plan --years 2020 2021 2022 2023 --batch-years 4
python -m integration.worldpop.plan_cli plan --years 2020
```

### 2.1 Grouped (4 years per request, `batch_years=4`)

| Metric | Value |
|---|---|
| Batches (requests) | **1,357** |
| Features packed | 81,877 |
| Isolated | **35** (1 over-vertex + 34 "feature alone exceeds a request constraint") |
| Σ pixels (client budget units) | 248,475,235,290 across batches |
| Max body bytes (est.) | 1,227,352 |

### 2.2 Single year (`--years 2020`, 1 year per request)

| Metric | Value |
|---|---|
| Batches (requests) | **489** |
| Features packed | 81,911 |
| Isolated | **1** (`ID6403120001`, 68,824 vertices) |
| Σ pixels | 64,574,626,182 |

**Derived single-year total for 2020–2023** (four separate single-year plans):
4 × 489 = **1,956 requests**, isolating Sepatin in each year.

Grouping four years saves 1,956 → 1,357 (**−31 %**), but multiplies the isolated
count (35 vs 1) because a request packed for four years has a tighter per-feature
budget, so 34 more large desa no longer fit even alone.

### 2.3 The 35 isolated desa (measured)

| Reason | Count | Codes / provinces |
|---|---|---|
| `68,824 vertices exceeds 50,000` | 1 | `ID6403120001` (Sepatin, ID64 — already published) |
| `feature alone exceeds a request constraint` | 34 | ID62 ×7, ID94 ×7, ID64 ×6, ID65 ×6, ID61 ×4, ID16 ×3, ID91 ×1 |

These 35 are exactly the desa that need the **`/v3/population` chunked fallback**
(§1.2). Sepatin's fallback is measured (2 chunks: 48,513 + 20,311 vertices). The
other 34 chunk counts are currently **unknown** (require reading each geometry;
not run this session).

---

## 3. Request-count estimate for 2020–2023

| Component | Requests | Basis |
|---|---|---|
| `/batch` grouped plan | **1,357** | measured |
| `/population` fallback, Sepatin | 4 × 2 = 8 | measured chunking (2 chunks × 4 years), or 2 requests if 4 years batched per chunk |
| `/population` fallback, other 34 desa | **unknown**, estimated ~34–102 (1–3 chunks × 1 request each if years batched) | *estimated* |
| `413` re-splits during live run | **unknown**, ≥0 | *estimated* small; the plan already respects the budget with a 20 % margin |
| `/catalog` | 1 per run | code |

**Plan-minimum (no re-splits):** ~1,357 + ~8 + ~34–102 ≈ **1,400–1,470 requests**.

This **exceeds the 1,000/day anonymous quota** — 2020–2023 cannot complete in a
single anonymous day. Options: (a) 2-day staged run with the resumable index,
or (b) request an API key (10,000/day).

---

## 4. Runtime estimate

| Assumption | Value |
|---|---|
| Anonymous request ceiling | **60 / min**, **3 concurrent** (measured, `/v3/health`) |
| Effective throughput | ≈ 1 req/s (60/min) in the best case |
| Requests | ~1,400–1,470 |

- **Ideal (no 429, no queue):** 1,400 / 60 ≈ **23 minutes** of pure request time.
- **Conservative (multi-year high-vertex bodies take 1–2 s server-side, occasional `429` + `Retry-After`, per-request fsync):** **1–4 hours** *estimated*. This is a band, not a measurement; per-request latency for large multi-year bodies was not measured this session.
- **Per-day wall clock, anonymous:** because the run exceeds the daily quota, the true calendar time is **≥ 2 calendar days** regardless of the 23-min ideal, since the run must stop on quota exhaustion and resume.

---

## 5. Storage estimate

Measured row size: **published** ≈ 612 B/row (indent-1), **staging** ≈ 566 B/row.

| Artifact | Rows 2020–2023 | Size (est.) |
|---|---|---|
| `published/fact_population.json` | 81,877 × 4 ≈ 327,508 | **≈ 200 MB** |
| completion index `rows/*.jsonl` | 327,508 | ≈ 185 MB |
| staging batch (transient) | 327,508 | ≈ 185 MB |
| `missing` ledger | small | < 1 MB |
| **Peak on disk** | | **≈ 570 MB** (transient peak; published alone ≈ 200 MB) |

Note: the current runtime uses `json.dumps(..., indent=1)` for the published file.
A 327k-row indented JSON is fine but ~35 % larger than compact; unchanged code is
assumed for this plan.

Per province the largest slice is Jawa Timur (8,575 desa) → ≈ 34,300 rows →
**≈ 21 MB published**. Every province stage is independently publishable in size
terms; the constraint is the *single-document* store (§6 R4).

---

## 6. Risks and mitigations

| # | Risk | Evidence | Mitigation |
|---|---|---|---|
| **R1** | National run cannot publish: `runner` isolates 35 desa and `if plan.isolated: refused`. | `runner.run_sync` end (§"A feature that cannot be requested at all … blocks publication"). | Wire `PopulationClient` into the runner for isolated desa **before** any national run (a code change, separately authorized). Sepatin proves the mechanism. |
| **R2** | Anonymous daily quota (1,000) < ~1,400 requests. | §3 | Staged multi-day run with the resumable index, or request a key. |
| **R3** | `413`/`422` → deterministic halving; a single bad feature rejects a whole batch. | audit T4/T2 | Executor already halves; isolation is explicit, not silent. |
| **R4** | One-document-per-dataset: each province publish **replaces** the whole file. | `store.publish_batch` batch-swap model | Acquire→publish incrementally means re-publishing the *accumulated* dataset each time (backup + conflict report), or run a single final assembly then one publish. Prefer: accumulate in completion index, publish once. |
| **R5** | Duplicate/overwrite of the 4 Sepatin rows. | store records `replaced_conflicts` | Sepatin's keys would be replaced by an identical valued row; verify values unchanged post-merge; keep `pre_restore`/backup. |
| **R6** | Body > proxy patience (2 MB) → `502`. | audit T3 (29 MB → 502) | Planner caps `max_body_bytes=2,000,000`; measured max body 1.23 MB < cap. |
| **R7** | Modeled estimate misread as observation. | `population_status=estimated` | Row/ document provenance already pins `estimated`; never convert to realtime, never sum years, never multiply household counts. |
| **R8** | Licence/citation drift. | `CC BY 4.0`, DOI `10.5258/SOTON/WP00839` | `assert_publishable_release` refuses empty licence/citation; keep catalogue snapshot hash. |
| **R9** | Join by name. | — | Forbidden. Only `ADM4_PCODE`. |

---

## 7. Validation and publication strategy

1. **Per-batch acceptance** already validates: `data_year` coverage vs requested
   years (no extra/omitted year), per-feature `id=ADM4_PCODE` alignment, missing →
   ledger not zero, response/geometry SHA-256, request id.
2. **Coverage assertion:** `ingest.assert_exact_coverage` requires every
   `(code, year)` in the plan to be a row or an explicit missing entry.
3. **Publication gate:** `validate_batch` (row + document provenance) →
   `publish_batch` (atomic, backup-first, conflict-reported). Nothing partial is
   ever served.
4. **Post-publish read-back:** re-hash the published file, re-verify row counts
   per province, re-verify Sepatin's four values are byte-identical to today's.

---

## 8. Provenance & licensing requirements (enforced)

- Row: `release, retrieved_at_utc, endpoint, response_sha256, geometry_sha256,
  boundary_vintage, population_status=estimated, request_id`.
- Document: `dataset_version, license=CC BY 4.0, license_url, citation_doi,
  catalogue_sha256, acquisition_endpoints, release_identity_source`.
- `Intended use` string (API `intended_use_min_chars=30`) must accompany live
  requests — confirm the client sends one (current `_headers` only sets
  `Accept`/`User-Agent`; **unknown** whether the API requires it for `/batch`).
