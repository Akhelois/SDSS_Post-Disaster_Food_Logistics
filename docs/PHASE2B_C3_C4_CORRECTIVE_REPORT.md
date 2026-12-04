# Phase 2b — C3 + C4 Corrective Report

Status: **corrective revision implemented and verified offline.** Supersedes
`docs/PHASE2B_C3_C4_IMPLEMENTATION_REPORT.md` where the two disagree.

Scope: `backend/integration/worldpop/` and `backend/tests/test_phase2b_c3_c4.py`
only. No WorldPop network call, no live sync, no nationwide ingestion, no
`integration_store/`, no `.worldpop` index created in the project tree, no
database. No change to `frontend/`, scoring, `backend/services/`,
`backend/output/`, `backend/model/`, or C7. No git staging, commit, or push.

Date: 2026-11-26.

---

## 0. Findings fixed

| ID | Defect | Evidence it was real | Fix |
|---|---|---|---|
| D0 | `WorldPopClient.__init__` read `self.concurrency = max(1, int(concurrency))` but never declared the `concurrency` parameter | every `TransientCase` test raised `NameError` on construction | added `concurrency: int = 3` to the signature |
| D0b | `Executor._recurse` had `sub = _sub_batch(...)` / `self._recurse(...)` **after a `return`**, so 413/422 never subdivided and the whole batch was lost | `Split` returned, recursion dead → `refused`, `execution.responses == 0` on every split test | restored the loop: `for half in _halves(outcome.codes): self._recurse(_sub_batch(...))` |
| F1 | `run` accepted `--release`, which can only build a `Release` with empty licence/DOI, yet still published | a live sync could write an unusable provenance block | `--release` removed from the `run` parser; guard refuses publication on empty `dataset` / `licence_name` / `licence_url` / `citation_doi` |
| F2 | `run` without `--confirm-network` fell through to an offline plan instead of refusing; `run_sync` exceptions escaped as tracebacks | operator error surfaced as a stack trace | stderr message + exit 2; `RunError` caught and reported |
| A | Year coverage was only checked at the feature level; `total.years[]` was not cross-checked | an aggregate-level omissible year could pass | `_assert_total_years` cross-checks `total.years[]`; per-feature equality retained; three distinct failure modes preserved |
| B | A response release contradicting the catalogue raised `IdentityError` out of `run_sync` (traceback) | provenance mismatch crashed the run | caught in `run_sync` → `status="refused"`, reason `provenance: …`, nothing published |
| G | Child batch metrics / child request content were unverified | split children could inherit parent cost without proof | tests assert child codes/years and child-sized `pixel_cost` / `vertex_count` / `estimated_body_bytes`; `origins` maps children → root |

---

## 1. Requirement A — year coverage

Three failure modes, kept distinct (never collapsed into a null value):

| Mode | Detected by | Outcome |
|---|---|---|
| missing feature | `_accept` id-set equality | `CoverageError` → `Failed` → refused |
| missing value for a returned feature+year | `_number(...) is None` | `MissingValue` ledger entry, run refuses if incomplete |
| missing **or** extra year | `_extract_values` per-feature set equality + `_assert_total_years` on `total.years[]` | `YearCoverageError` → `Failed(batch, 200, "year_coverage: …")` → refused |

Publication is blocked on all three (coverage assertion, isolation check,
`_blockers`, provenance guard run before `_publish_once`). Tests:
`YearCoverageCase.{test_complete_year_set_publishes, test_omitted_year_is_refused_not_turned_into_missing_value, test_extra_year_is_refused, test_one_of_two_requested_years_omitted_is_refused}`.

---

## 2. Requirement B — provenance

Confirmed from the captured v3 schema (`backend/scratch/phase2b_audit/openapi.json`):

```
BatchResponse / BatchYearsResponse: additionalProperties: false;
required/properties = data_year | years, total, features, processing_time_ms
```

**No release, version, or dataset field.** Provenance is therefore:

- per row: `release`, `retrieved_at_utc`, `endpoint`, `response_sha256`,
  `geometry_sha256`, `boundary_vintage`, `population_status`, optional `request_id`;
- per document: `release_identity_source: "catalogue_snapshot"`,
  `catalogue_retrieved_at_utc`, `catalogue_sha256` (SHA-256 of the catalogue
  payload that supplied the release).

A response *may* carry an extra `release` key (tolerated by the reader): when it
does it must equal the catalogue identity, else the row's provenance is
unprovable → refused. Nothing implies or claims response-level confirmation.
Tests: `ProvenanceCase`.

---

## 3. Requirement C — oversized desa `ID6403120001` (investigation only)

Measured from the authoritative boundary
`backend/data/batas_desa/IDN_Final_WGS84.parquet`:

| Property | Value |
|---|---|
| Name / parents | Sepatin, Angganan (ID6403120), Kutai Kartanegara (ID6403), Kalimantan Timur |
| `validOn` | 2020-04-01 |
| Geometry type | MultiPolygon, **28 parts** |
| Vertices | **68,824** (limit 50,000 → isolated) |
| Largest single part | 16,245 vertices (fits alone) |
| Geodesic area | 311.52 km² |
| Validity | `is_valid` true; **no two parts overlap** (0 pairs with positive-area intersection, 0 even touching); no part nested inside another |

**Two implementation options, both server-computed (no client-side
interpolation, no derived numbers):**

1. **Multi-request `/population` with `polygons[]`.**
   `POST /v3/population` accepts a GeoJSON MultiPolygon and returns
   `polygons[]` — one `{index, total_population, area_km2, skipped}` per part,
   "each part alone". Because the 28 parts are provably disjoint (verified
   above), the sum of per-part counts equals the count of the whole feature
   exactly; there is no double-count. Parts can be grouped into ≤50,000-vertex
   requests (e.g. 4+24). `/population` is a **single-polygon** endpoint, so this
   needs a second ingest path (`/population` vs `/batch`) and a new row source —
   not a batch split.
2. **Official raster zonal statistics.** WorldPop's own recommendation is zonal
   statistics of the gridded population raster; this needs the raster product
   and its licence separately and produces an independently derived number, not
   an API count. Heavier operationally and outside the current API-only design.

**Recommendation (no decision taken here):** option 1 is feasible and exact for
this feature — the parts are disjoint, the largest part is well under the
vertex limit, and the `/population` per-part breakdown is a server-side count.
It requires a deliberate, reviewed second fetch path and a provenance note that
the row came from summed per-part `/population` counts (not `/batch`). Because
the boundary geometry decision belongs to the operator and the fetch path is new
code, this is left **unimplemented and unresolved**; the desa stays isolated and
**publication stays blocked** until the operator chooses.

---

## 4. Requirement D — throttling and quota tests

In-memory only. `QuotaCase`:

- **minute** (`x-ratelimit-minute-remaining: 0`, `Retry-After: 3`): retried in
  place, `sleeps == [3.0]`, then published.
- **daily** (`x-ratelimit-remaining: 0`): `status == "rate_limited"`,
  `execution.quota == "daily"`, exactly one request, nothing published.
- **unknown** (no headers): bounded retry `max_transient_retries=3` → 3 calls,
  `quota == "unknown"`, `rate_limited`.
- **resume**: a rate-limited run leaves the completion index unchanged; a
  healthy rerun requests and publishes everything (1 call).

`rate_limited` payload now carries `retry_after_seconds`, `quota`, `detail`.

---

## 5. Requirement E — multi-year dedup

`MultiYearCase` with `batch_years=1` over `[2023, 2024, 2025]`:

- 3 batches (one per year group); `3 × desa` rows; the `(admin_code, year)` set is
  exactly as large as the row list (no duplicates).
- An oversized desa is isolated **once** (`Isolation` deduplicated by `adm4`),
  carrying `years == [2023, 2024, 2025]`, not three separate records, and no
  batch is issued for it.

---

## 6. Requirement F — CLI

`backend/integration/worldpop/plan_cli.py`:

| Behaviour | Result |
|---|---|
| `run` without `--confirm-network` | stderr guidance, exit **2**, no traceback |
| `run` parser | **no** `--release`; `--confirm-network` present |
| `run_sync` raising `RunError` | stderr `run refused: …`, exit 2 |
| publish with empty licence/citation | `assert_publishable_release` raises `RunError` before any write |
| `plan` / `status` | unchanged; offline |

Offline proof on the real boundary:
`plan_cli.main(["--store", tmp, "--boundary", …, "plan", "--release", "R2025A_100m"])`
→ exit 0, and **neither `tmp/store` nor `tmp/store.worldpop` exists** afterwards.

---

## 7. Requirement G — child batches

`_sub_batch` rebuilds a child with its **own** codes: signature from the child's
`(code, geometry_sha)` pairs, `pixel_cost`/`vertex_count`/`estimated_body_bytes`
recomputed from the child's features, new `batch_id`. `Executor.origins` maps
each child response's id → the **root plan batch id**, so `ExecutionResult`
counts one root answered no matter how many children it took.

Tests: `SubdivisionCase.test_413_children_carry_their_own_codes_and_years`
(requests by size `[3, 3, 6]`, years `[2025]`, `root_batches_answered ==
plan["batches"]`) and `test_child_batch_metrics_are_child_sized`.

---

## 8. Requirement H — verification

### Suites

| Suite | Command (from `backend/`) | Result |
|---|---|---|
| C3 + C4 | `python -m unittest tests.test_phase2b_c3_c4` | **Ran 40, OK** |
| Phase 2A regression | `cd tests && python -m unittest test_phase2a` | **Ran 29, OK** |
| C1 + C2 | `cd tests && python -m unittest test_phase2b_c1_c2` | **Ran 54, OK** |

(`test_phase2a` / `test_phase2b_c1_c2` import a sibling module `fixtures`, so they
must be run from `backend/tests/`.)

### Offline plan recalculation (no network, no store)

Real boundary, release `R2025A_100m`, 2025, `batch_years=1`:

```
features 81912   (load 64 s)
batches 489
isolated 1        ID6403120001 — 68824 vertices exceeds the 50000 limit
features planned 81911
batch codes 81911, unique 81911
iso unique 1
total_pixels 64,574,626,182   max_body_bytes 1,264,960
```

Matches the expectation: **81,912** unique `ADM4_PCODE`, **81,911**
batch-eligible, **1** unresolved oversized desa, no duplicated isolation
record. Publication blocked (the isolated desa is in `plan.isolated`).

---

## 9. Confirmations

- `backend/integration_store/` and any `.worldpop/` index: **absent** from the
  project tree (plan ran against a `%TEMP%` store path and created nothing).
- No network request issued; every test uses `ScriptedTransport`.
- No database, model, service, frontend, scoring, or C7 change.
- No git staging/commit/push.

---

## 10. Open item (operator decision)

`ID6403120001` (Sepatin) stays isolated; publication stays blocked. The
unresolved decision is whether to add the `multi-part /population` fetch path
(§3, option 1). Until then the dataset cannot be published complete.
