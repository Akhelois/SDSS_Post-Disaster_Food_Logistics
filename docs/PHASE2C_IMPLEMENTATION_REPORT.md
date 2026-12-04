# Phase 2C — Implementation Report

What was built, why, and how it was verified. Fixture tests are distinguished
explicitly from real-source verification. No live WorldPop request was made.

---

## 1. The gap this phase closed

`planner.plan_batches` isolates any desa whose geometry exceeds
`limits.max_vertices = 50,000`. Exactly **one** desa in the national boundary
file exceeds it: `ID6403120001` (Sepatin, Kutai Kartanegara, Kaltim) — 68,824
vertices across 28 disjoint parts. Under `/batch` it can never be requested.

The health endpoint confirms `max_vertices = 50000` is a **global** request
limit, not a `/batch`-only one, so a single `/population` call on the full
68,824-vertex geometry would also be refused. The workable path is chunking.

---

## 2. New module: `backend/integration/worldpop/population.py`

A `/population` adapter for a desa the `/batch` path isolates.

| element | decision |
|---|---|
| request endpoint | `POST https://api.worldpop.org/v3/population` |
| body | `{geojson, years}`, deterministic, compact JSON |
| over-vertex handling | `plan_part_chunks` splits a MultiPolygon into `< 50000`-vertex chunks, **part-by-part in original order**, never simplified |
| combining chunks | sum of union totals, **only when parts are proven disjoint**; otherwise `DisjointnessError` |
| authoritative number | per-response `total_population` (the union total), never a manual per-part sum |
| missing handling | a year the API returns as `None` stays `None` (row omitted); an absent year from a non-covering chunk is skipped, not zeroed |
| provenance | ordinary `fact_population` `worldpop` row plus `endpoint=/population` and `derivation` (`multipart-geometry` or `disjoint-part-chunks`) so the processing path stays identifiable |
| offline by construction | no socket is opened unless the caller passes an `HttpTransport` |

Key invariants enforced in code:

- `validate_years`: 1–16 distinct years, all within 2015–2030.
- `plan_part_chunks`: a part larger than the cap is a hard error — the boundary
  is never simplified (simplification changes area and therefore the count).
- `interpret`: rejects a missing `data_source`, non-numeric `area_km2`,
  unexpected/duplicate/missing years (`CoverageError`), and preserves `None`
  totals.
- `combine`: refuses to sum multiple chunks unless `parts_disjoint=True`;
  a year present-but-`None` in any covering chunk makes the total `None`.

Registration: `worldpop/__init__.py` now exports `population`; version `2c.0`.

---

## 3. Verification

### 3.1 Adapter + publication fixture tests — `backend/tests/test_phase2c_worldpop_population.py`

25 tests, all passing. Coverage:

- chunk planning: splits over-cap preserving every part; single over-cap part
  refused (no simplification); non-MultiPolygon rejected.
- interpretation: single year, multi-year, missing year → `CoverageError`,
  unexpected year, duplicate year, missing `data_source`, `None` total
  preserved, out-of-range year, too many years.
- combine: disjoint chunks sum exactly; overlapping parts refused; `None`
  poisons a year; single-request path uses `DERIVATION_SINGLE`; over-cap
  geometry issues multiple chunked requests and sums.
- publication gate (temp store only): valid rows publish with the expected
  provenance fields; missing provenance field → rejected; unknown admin code →
  rejected; duplicate year → rejected; wrong unit → rejected; empty batch →
  rejected (`run.status == "rejected"`); determinism (same inputs → identical
  rows and response digest).
- real geometry (read-only, skips if parquet absent): Sepatin parts are
  pairwise disjoint; chunk plan fits the cap; all 28 parts preserved.

These are **fixture tests**. They prove the adapter contract and the
publication gate. They do **not** prove a live WorldPop result.

### 3.2 Full backend suite

`cd backend && python -m unittest discover -s tests -p "test_*.py"`

```
Ran 180 tests in 21.910s
OK
```

Phase 2A, C1–C2, C3–C4, C5–C6, C8 and the new 2C suite all pass. (pytest is not
installed in this environment; the suite runs under `unittest`, which is how the
existing tests are written.)

### 3.3 Constraints observed

- `backend/integration_store/` does **not** exist (unchanged, uninitialized).
- No temp store left behind; tests use `tempfile.TemporaryDirectory` with
  cleanup.
- No change to `backend/output/`, `backend/model/`, C1–C6 semantics, or C8
  behavior.
- No live network call to WorldPop; only contract reads of `/health` and
  `/openapi.json` (public metadata, no population data).
- Pre-existing uncommitted changes preserved; nothing staged or committed.

---

## 4. What this phase does *not* claim

- No real population number has been ingested for Sepatin or any other desa.
- The chunked sum is exact *for Sepatin* because its parts were verified
  disjoint; it is not a general "sum overlapping parts" permission.
- The provincial/Kubar sources are documented as blocked/not-suitable, not
  implemented.
