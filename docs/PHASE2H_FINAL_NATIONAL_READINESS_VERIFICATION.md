# Phase 2H — Final National Acquisition Readiness Verification

Documentation and offline verification only. **No live request, no quota probe,
no national acquisition, no staging, no publication, no write to
`backend/integration_store/`, no production code change, no git command.**
The four published Sepatin rows are untouched.

Scope: verify the three claims a national run depends on — (1) the
`/population` fallback can carry the four planner-isolated villages, (2) a
per-village-year persistent status exists for all 491,472 keys, (3) publication
is safe — plus the minimum requirements a settlement dataset must satisfy.

---

## 1. Verdict

| # | Requirement | Verdict |
|---|---|---|
| 1a | Sepatin (`ID6403120001`) vertex-limit fallback works offline | **PASS** |
| 1b | Pixel-budget fallback works for `ID6210011001`, `ID6404020001`, `ID6501040004` | **BLOCKED** |
| 2 | Persistent per-key status for all 81,912 × 6 = 491,472 keys | **BLOCKED** |
| 3 | Publication safety (backup integrity, read-back, missing-key audit) | **BLOCKED** |
| 4 | Settlement-data minimum requirements documented | **PASS (documented)**; dataset **NOT VERIFIED** |

**NOT READY - BLOCKERS REMAIN.**

Three independent blockers, each sufficient on its own:

- **B1 — no pixel-budget re-check or year chunking in the `/population` fallback.**
- **B2 — no persistent 491,472-key status ledger; absence is not an outcome.**
- **B3 — publication can succeed with an unverifiable payload hash, an
  unverified backup, and nodata keys.**

Relieving the vertex limit (1a) does **not** relieve the pixel limit (1b): they
are different planner criteria (`planner._fits`: `max_vertices` vs
`pixels_for(...) > pixel_budget`) with different failure modes.

---

## 2. Requirement 1 — `/population` fallback for the four isolated villages

### 2.1 Cost model and constants

| Constant | Value | Location |
|---|---|---|
| `MAX_VERTICES` (isolation trigger) | 50,000 | `backend/integration/worldpop/planner.py:66` |
| `CLIENT_PIXEL_BUDGET` | 200,000,000 | `planner.py:64` |
| `SERVER_PIXEL_CAP` | 250,000,000 | `planner.py:63` |
| `MAX_BODY_BYTES` | 2,000,000 | `planner.py:67` |
| `PIXELS_PER_KM2` / `MIN_PART_SIZE` | 29,800.0 / 262,144 | `planner.py:62,61` |
| `pixels_for(features, years)` | `Σ pixel_cost × len(years)` | `planner.py:109-110` |

Recomputed this phase from `boundary.load_features()` (81,912 facts,
66 s wall) plus `planner.pixels_for` / `planner.estimated_body_bytes`:

| Code | Vertices | Area km² | Years | Pixels | Client ≤200M | Server ≤250M | Body bytes |
|---|---|---|---|---|---|---|---|
| `ID6403120001` Sepatin | 68,824 | 311.52 | 1 | 9.3 M | yes | yes | 1,652,416 |
| | | | 2 | 18.6 M | yes | yes | 1,652,424 |
| | | | 6 | **55.7 M** | yes | yes | 1,652,456 |
| `ID6210011001` | 353 | 3,547.48 | 1 | 105.7 M | yes | yes | 9,112 |
| | | | 2 | **211.4 M** | **no** | yes | 9,120 |
| | | | 6 | **634.3 M** | **no** | **no** | 9,152 |
| `ID6404020001` | 367 | 3,363.80 | 1 | 100.2 M | yes | yes | 9,448 |
| | | | 2 | **200.5 M** | **no** (by 0.5 M) | yes | 9,456 |
| | | | 6 | **601.4 M** | **no** | **no** | 9,488 |
| `ID6501040004` | 1,403 | 5,010.56 | 1 | 149.3 M | yes | yes | 34,312 |
| | | | 2 | **298.6 M** | **no** | **no** | 34,320 |
| | | | 6 | **895.9 M** | **no** | **no** | 34,352 |

The three non-Sepatin villages are isolated for **area**, not vertices: at
`batch_years=2` the planner isolates them (they exceed 200 M pixels as a
singleton), which is why they are in `plan.fallbacks` at all
(`planner._apply_fallbacks:340-360`).

### 2.2 Fallback path actually taken

- `planner._apply_fallbacks` builds **one fallback batch per isolated desa,
  carrying `plan.years` — all six years** (`planner.py:352-359`,
  `_build_fallback:237`).
- `runner.run_sync` hands the whole plan to `FallbackExecutor.run`
  (`runner.py:219`); it calls `client.fetch(feature, batch.years)` once per desa
  (`runner.py:391`).
- `PopulationClient.fetch` (`population.py:532`) splits **only on geometry
  vertices**: one `_post` if `vertex_count <= MAX_VERTICES`, otherwise
  `examine(...).chunks` parts. **There is no year chunking and no pixel/body
  re-check** — `pixels_for` is never called there.
- `_post` (`population.py:494-531`) posts and maps 413/422 to `PopulationError`
  (a per-desa failure), not to a re-plan.

### 2.3 1a — Sepatin: **PASS**

Vertex-dominated, area-modest. 68,824 vertices is over the cap, so
`examine`/`chunk_multi_polygon` yields ~28 disjoint parts; each part is ≤ 750k
vertices and ~670 body bytes; the full six-year request is 55.7 M pixels
(client and server safe) and 1.65 MB body (under `MAX_BODY_BYTES = 2,000,000`).
Pairwise part intersection area is 0.0 m² and part areas sum to the whole
(6.13e6 m²), so `combine(..., parts_disjoint=True)` is sound. The four
published rows (`2020–2023`, values 3231.9 / 3249.8 / 3261.73 / 3279.87,
`derivation: disjoint-part-chunks`) confirm the route works end to end.

### 2.4 1b — three pixel-budget villages: **BLOCKED**

Vertex count is small (353–1,403), so `fetch` takes the single-request branch
and sends **all six years in one body**. Consequences:

- `ID6210011001`: 634.3 M pixels → exceeds the 250 M server cap. Server answers
  413; `_post` raises `PopulationError` → `FallbackExecutor` records
  `result.failed` (`runner.py:400-402`) → `_unaccounted_isolated` /
  `assert_exact_coverage` refuse publication. Village is *accounted as failed*
  but **never acquired**.
- `ID6404020001`: 601.4 M → same.
- `ID6501040004`: 895.9 M → same; already over the server cap at 2 years.

Each is recoverable **only** by splitting years: 1-year requests are safe for
all three (105.7 / 100.2 / 149.3 M). That split does not exist. The plan can
never be published for these three villages as built.

**B1 remediation (required before any national run):** year chunking plus a
client-side re-check in `PopulationClient.fetch` — bound each `_post` by
`pixels_for([fact], years_subset) <= CLIENT_PIXEL_BUDGET` and
`estimated_body_bytes(...) <= MAX_BODY_BYTES`, splitting the year sequence
until it fits, raising `PopulationError` if a single year cannot fit. The
failure must be a *planning* decision (fewer years per request), not a silent
per-desa `failed`.

---

## 3. Requirement 2 — persistent per-village-year status: **BLOCKED**

Expected key space: 81,912 villages × 6 years (2020–2025) = **491,472**.

What is actually persisted:

| Status | Persisted where | Per key? |
|---|---|---|
| `positive` | `published/fact_population.json` row (`value` > 0) | yes, on publication only |
| `zero` | same, `value = 0.0` (`client._number` min 0.0) | yes, on publication only |
| `nodata` | external `worldpop/missing/<batch_id>.jsonl` via `CompletionIndex`; only a **count** in `meta.provenance.missing` | count, not a key list |
| `missing_response` | in-memory `IngestResult.missing` (`ingest.py:28`) | no |
| `invalid_response` | in-memory `RunOutcome` | no |
| `failed` / `geometry_failure` | in-memory `FallbackResult.failed`, `RunOutcome.failed` | no |
| planned-not-acquired | implicit absence | no |

Findings:

- `ingest.assert_exact_coverage` (`ingest.py:170-196`) is a **run-local**
  guarantee only: it proves nothing vanished *within one assembled run*, using
  in-memory ledgers. It leaves no durable record.
- `worldpop/missing/` is not part of the published document, and
  `meta.provenance.missing` is a scalar. A national matrix cannot be rebuilt
  from published data alone.
- No ledger file covering 491,472 keys exists anywhere in
  `backend/integration_store/` (checked: `published/`, `registry/`, `audit/`,
  `staging/`, `backups/` empty; `worldpop/` directory absent).
- Rate-limit durability: `runner.py:199` (batch path) and `:222` (fallback path)
  `return` **before** `_persist_new_batches` (`~:240`) / `_persist_fallbacks`
  (`~:241`). A `RateLimited` stop discards the interrupted run's completed
  batches from the completion index — resume-safe, but zero durable partial
  progress, so a multi-day run cannot be audited mid-flight.

Today only **4 of 491,472** keys are filled (Sepatin 2020–2023). The other
491,468 are `unacquired`, and that is exactly the state the store cannot
express per key.

**B2 remediation:** a durable append-only status ledger keyed by
`(adm4, year)` covering the full planned key space, written as each key
resolves (row, nodata, failure), linked from the published `meta` by path and
row count, and consulted before publication. "The planner contains 81,912
villages" is not coverage evidence.

---

## 4. Requirement 3 — publication safety: **BLOCKED**

`IntegrationStore.publish_batch` (`backend/integration/store.py:222`) and
helpers. Four concrete gaps:

1. **Payload hash is not reproducible from the published document.** Publishing
   path computes `meta.payload_sha256 = _canonical_hash(rows)` pre-validation
   over `adm4`-keyed rows (`store.py:157`), while `_write_published` writes
   normalized rows keyed `admin_code`/`granularity`/`duplicate_of_batch`
   (`store.py:337-355`). Verified this phase:
   ```
   meta.payload_sha256          = 24940ddbdcf704eb39c70f2045a88f70e89c9e237f882ab829f94032881e35e9
   _canonical_hash(meta.rows)   = 8958ce41ec4f784d085ab55902c815ea06c7e509a16417c89e3f2a9c45a01b04
   match: False
   ```
   A published artifact therefore cannot prove its own integrity offline.
   (File sha256 `bfd4073ad45bc07b049ffadb251ce6afd158d34978154dbccb64441dd8e34cdb`
   is stable, but it hashes a document whose internal claim is wrong.)
2. **Backup written, never verified.** `_backup_document` (`store.py:366`) runs
   before the atomic replace, but `_backup_integrity` (`store.py:380`) is called
   only on `restore`, never at publish time. A truncated backup would surface
   only after a failed national swap. `backend/integration_store/backups/` is
   currently empty.
3. **No read-back validation.** After `_write_published`, the document is not
   re-read and re-hashed; `publish_batch` trusts the write.
4. **Missing keys do not block.** `ingest.assert_exact_coverage` treats `nodata`
   as accounted (`ingest.py:184-191`), so publication is permitted while
   keys have no value and no auditable key list (`meta.provenance.missing` is a
   count).

The isolation/failure gates themselves are correct: a village with neither
row nor explicit failure refuses publication (`_unaccounted_isolated`,
`runner.py:256-258`), and `_assert_unique_rows` on `(adm4, year)` plus
per-batch duplicate-primary-key rejection both hold.

**B3 remediation:** call `_backup_integrity` before the replace and fail closed;
read back and re-hash the written document; recompute `payload_sha256` over the
*normalized* published rows so the claim is checkable; refuse publication when
the missing-key ledger is absent or any nodata key is outside it.

---

## 5. Requirement 4 — settlement dataset minimum requirements

Documented only; no download. A settlement layer used to derive per-village
built-up area must satisfy, at minimum:

| Requirement | Minimum bar | Why |
|---|---|---|
| Verifiable source/publisher | Named institutional publisher with a citable landing page and DOI or equivalent | Reproducibility for the thesis defence |
| Spatial resolution | ≤ 100 m, ideally 10 m; finer than the 100 m WorldPop grid | Must resolve built-up footprint, not village-scale aggregates |
| Reference year | Snapshot ≥ 2020 and stated explicitly | Must not silently mismatch population years |
| Boundary dates | Acquisition date recorded | Same discipline as WorldPop catalogue snapshots |
| Licence | Permits academic use and derivative publication of aggregated per-village areas | Overlap areas will be published |
| Indonesia coverage | Complete national coverage, incl. the four isolated desa | No village may be unrepresentable |
| Built-up classification | Declared binary or density class definition; method stated | "Settlement" must be defined, not inferred |
| Geometric form | Raster or vector usable with EPSG:4326 ADM4 polygons; deterministic overlap computation | Reproducible `area_km2` per `ADM4_PCODE` |
| Separation of concepts | Settlement footprint ≠ administrative boundary ≠ population | Already asserted in Phase 2G §F |

Candidate families exist (GHSL built-up, Microsoft/Google building footprints,
BPS/BIG land cover) but **none is in-repo and none was verified this phase**.
Verdict: requirements **PASS (documented)**, dataset **NOT VERIFIED**.

---

## 6. Offline verification evidence

All suites run against temp-dir fixtures; the real store was not touched.

| Command | Result |
|---|---|
| `cd backend/tests && PYTHONPATH=..:. python -m unittest test_phase2a test_phase2c_hardening test_phase2b_c8 test_phase2c_worldpop_population` | **93 tests OK** (17.5 s) |
| `cd backend && PYTHONPATH=.. python -m unittest tests.test_phase2d_worldpop_fallback tests.test_phase2c_worldpop_population` | **50 tests OK** |

Both suites predate this phase and exercise the planner, the `/population`
adapter, exact-coverage enforcement, and publish/restore paths. They do **not**
cover B1/B2/B3 — which is why those gaps survived.

---

## 7. Stop point

Audit and documentation complete. No acquisition, no staging, no publication.
Await explicit authorization after B1–B3 remediation.
