# Phase 2C — WorldPop Sepatin Live Smoke Report

Limited live verification of the WorldPop `/population` adapter on one desa.
This report records **actual API responses**, the **locally calculated
aggregation**, the **previously verified fixture tests**, and what remains
**missing or unverified**. It is a controlled smoke test, not ingestion.

- Date (UTC): 2026-11-26
- Desa: Sepatin, `ADM4_PCODE = ID6403120001` (ADM3 `ID6403120`, Kutai Kartanegara, Kalimantan Timur)
- Dataset: WorldPop Global2, release `R2025A` (100 m)
- API: `POST https://api.worldpop.org/v3/population`, API v3.0.0
- Years requested: 2020, 2021, 2022, 2023
- Requests made: **2** (two geometry chunks, one call each, 4 years per call)
- Result: **all 4 years returned; no missing values; no skipped parts.**

---

## 1. Mandatory preflight (all passed)

| # | Check | Result |
|---|---|---|
| 1 | Phase 2C reports read | `PHASE2C_IMPLEMENTATION_REPORT.md`, `PHASE2C_OFFICIAL_SOURCE_DISCOVERY.md`, `PHASE2C_NEXT_STEPS.md` |
| 2 | Adapter + tests inspected | `backend/integration/worldpop/population.py`, `backend/tests/test_phase2c_worldpop_population.py` |
| 3 | Endpoint/contract | `POST /v3/population`, body `{geojson, years}`; `years` (1–16 distinct, 2015–2030) → `PopulationYearsResponse` with `years[].data_year` + `total_population` |
| 4 | Release / DOI / licence / years | `R2025A`, resolution 100 m, DOI `10.5258/SOTON/WP00839`, licence **CC BY 4.0**, years 2015–2030 (all four requested years in range) |
| 5 | Geometry hash + chunk sizes | `geometry_sha256 = 6e3d7d0ec2ba7137fc9707328cdf9bbb642a0bb616ee86a960141ea06e4ab9ab`; 68,824 vertices, 28 parts → chunks **48,513** (22 parts) and **20,311** (6 parts), both under the 50,000 cap |
| 6 | Pairwise disjointness | 378 pairs, **0 overlapping** (max intersection area 0.0) |
| 7 | Exact request count | 2 (one per chunk) |
| 8 | Limits | anon 1000 req/day, 60 req/min, 3 concurrent, `max_vertices` 50000, `max_years_per_request` 16. 2 requests, all limits respected |
| 9 | Scope containment | Only Sepatin geometry, only 2020–2023. No national or unrelated request possible: the client sends the explicit chunk geometries only |

Live contract re-verified against `https://api.worldpop.org/v3/health` and
`/v3/openapi.json` on 2026-11-26 (metadata reads only, no population data).

Release identity derived at report time from a live `/v3/catalog` snapshot:

| field | value |
|---|---|
| release identity | `R2025A_100m` |
| dataset | WorldPop Global2 |
| resolution | 100 m |
| licence | CC BY 4.0 (`https://creativecommons.org/licenses/by/4.0/`) |
| citation DOI | `10.5258/SOTON/WP00839` |
| catalogue snapshot SHA-256 | `7baa867d11302efe4681ec262325381e0b48ca5c5cc9ed0c7fc04993b60a9ab6` |

---

## 2. Actual API responses

Two `200` responses. Values below are **verbatim from the response bodies**
(`total_population` is the union total for that chunk). Measurement type is
WorldPop's **modelled estimate** — never observed, never real-time.

| chunk | parts | vertices | area_km2 | response SHA-256 | request-id | rate remaining |
|---|---|---|---|---|---|---|
| 0 | 22 | 48,513 | 191.501 | `69b36cdd0b7aac752f85c7d5229a86214af049228bad637402096ba408808a6d` | `02f264e9-3a1d-4243-b10c-5d0e3270f8c9` | 998 |
| 1 | 6 | 20,311 | 120.0175 | `840573dc8861b23b3c591fe99a94e834a3c106f0169d8257ac4a8d34e8916a9a` | `82b791e8-f915-42aa-bfaa-7029dbe4f427` | 997 |

Both responses report `data_source = "WorldPop Global2 R2025A, 100 m"`.

### Per-chunk `total_population` as returned (people)

| year | chunk 0 | chunk 1 |
|---|---|---|
| 2020 | 1702.70 | 1529.20 |
| 2021 | 1712.16 | 1537.64 |
| 2022 | 1718.54 | 1543.19 |
| 2023 | 1727.50 | 1552.37 |

No year was returned as `null`; no part was `skipped` (`skipped_parts = 0` in
both chunks).

---

## 3. Locally calculated aggregation

Chunks are **proven disjoint** (§1.5–1.6), so the desa total is the sum of the
two chunk union totals. Computed by `population.combine(..., derivation="disjoint-part-chunks", parts_disjoint=True)`.

| year | chunk 0 + chunk 1 | desa total (people) |
|---|---|---|
| 2020 | 1702.70 + 1529.20 | **3231.90** |
| 2021 | 1712.16 + 1537.64 | **3249.80** |
| 2022 | 1718.54 + 1543.19 | **3261.73** |
| 2023 | 1727.50 + 1552.37 | **3279.87** |

- `derivation = disjoint-part-chunks`
- Combined response SHA-256 (digest over the two response digests):
  `9fe451d543b83e839c549a06e3f627553d65524ee0ea252cf6f9196717145555`
- `combine` accepted the sum only because `parts_disjoint=True`, which was
  justified by the geometry preflight (0 overlaps over 378 pairs).
- Missing values: none. `None` was preserved as missing throughout; no value was
  converted to zero.

These figures are **estimates** produced by the WorldPop model. They are not
observed, counted, or real-time population. They are **not published or
integrated** anywhere by this exercise.

---

## 4. Previously verified fixture tests (for contrast)

The 25 tests in `backend/tests/test_phase2c_worldpop_population.py` prove the
adapter **contract**: chunk planning, interpretation, disjoint-sum refusal,
`None` preservation, and the publication gate. They do **not** prove any live
result. Re-run in this exercise:

```
cd backend && python -m unittest tests.test_phase2c_worldpop_population -v
Ran 25 tests in 4.395s
OK
```

Full backend suite:

```
cd backend && python -m unittest discover -s tests -p "test_*.py"
Ran 180 tests in 22.031s
OK
```

---

## 5. Missing or unverified

- **Nothing missing** for the four requested years: all returned, all non-null.
- **Unverified by this smoke test:** every other desa; every other release;
  whether a `/batch` national run works; the side-store publication path on a
  real value. None was attempted.
- A single full-geometry `/population` call (>50,000 vertices) was **not**
  attempted — the global vertex cap makes it invalid by contract.

---

## 6. Scope and safety confirmation

- `backend/integration_store/` — **absent / uninitialized** (unchanged).
- `backend/output/worldpop_cache.json` — **unchanged** (mtime 2026-08-24).
- `backend/model/` — untouched; no training, no inference.
- Frontend, scoring, scheduler, cron — untouched.
- No production or canonical data written; no ingestion, no publication.
- No services started/stopped; no git staging/commit/push. Working tree clean
  for tracked files at the start of the run.
- Geometry was **not** simplified or modified; scope was not expanded.

---

## 7. Audit artifacts

Raw response bodies and metadata were captured in an isolated temp audit
directory during the run:

```
%TEMP%\worldpop_sepatin_audit_k8lbppag\
  meta.json                  (request timestamps, endpoints, headers, SHA-256s)
  response_69b36cdd0b7a.json (chunk 0 raw body)
  response_840573dc8861.json (chunk 1 raw body)
  aggregate.json             (combined values + per-chunk detail)
```

Recorded per request: timestamp, endpoint, dataset release, reference years,
chunk identity + SHA-256, geometry SHA-256, raw response SHA-256, HTTP status,
returned values, missing values, API errors (none), aggregation method,
provenance. This directory is a transient audit artifact and is not retained
in the repository.

---

## 8. Outcome

The chunked `/population` path works end to end on real WorldPop geometry for
Sepatin at 2020–2023: two accepted requests, four complete years, disjoint-sum
aggregation exact and permitted. No production state was modified. Stopping
here pending further operator approval.
