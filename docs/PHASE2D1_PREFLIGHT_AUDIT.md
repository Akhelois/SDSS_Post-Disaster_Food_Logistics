# Phase 2D.1 — Preflight Audit

Read-only audit of the Phase 2D national WorldPop acquisition pipeline. No live
request, no ingestion, no staging, no publication, no index creation was
performed.

Date: 2026-11-27. Working tree: `backend/integration_store/` unchanged
(hashes in §G). No new files were written outside `docs/`.

---

## A. Implementation verification

Every claim below was read from the current source, not from a prior report.

| Module | Verified behaviour | Line evidence |
|---|---|---|
| `planner.py` | `MAX_FEATURES=1000`, `MAX_VERTICES=50_000`, `PIXELS_PER_KM2=29_800`, `CLIENT_PIXEL_BUDGET=200_000_000`, `MAX_BODY_BYTES=2_000_000` | 61–68 |
| `planner.py` | `Batch.path` defaults `"batch"`; `Plan.batches` / `Plan.fallbacks` kept separate | 122–192 |
| `planner.py` | `batch_signature` hashes `(features, years, release)` only; `fallback_signature` adds `path="population"` under its own `wpop-pop-` id space | 211–235 |
| `planner.py` | `_years_group` rejects any year outside `identity.SUPPORTED_YEARS` (2015–2030) with `PlanError` | 260–272 |
| `planner.py` | `_apply_fallbacks` converts every isolated desa into exactly one single-feature fallback over **all** plan years | 340–360 |
| `planner.py` | `CompletionIndex` layout `<store_root>.worldpop/{completed.jsonl,rows/,missing/}`; rows written and `fsync`ed before the completion line | 441–541 |
| `planner.py` | `matching()` requires the record *and* `rows/<id>.jsonl` to exist | 575–588 |
| `runner.py` | `run_sync` order: catalogue → plan → batch executor → fallback executor → assemble → coverage → blockers → `assert_publishable_release` → publish | 128–288 |
| `runner.py` | `assert_publishable_release` refuses an empty `dataset`/`licence_name`/`licence_url`/`citation_doi` | 489–508 |
| `runner.py` | `_acquisition_endpoints` derives the document endpoint list from the **actual rows**, not from the plan | 467–469 |
| `runner.py` | `_assert_unique_rows` raises `IdentityError` on a duplicate `(adm4, year)` | 603–609 |
| `runner.py` | `_unaccounted_isolated` refuses publication when an isolated desa has no row, missing entry, or failure | 455–464 |
| `population.py` | `MAX_VERTICES=50_000`, `MAX_PARTS=1_000`, `MAX_YEARS=16`, `MIN_YEAR=2015`, `MAX_YEAR=2030` | 46–51 |
| `population.py` | `plan_part_chunks` splits a MultiPolygon by whole parts; never simplifies a boundary | 252–287 |
| `population.py` | `PopulationClient.fetch` issues one POST when ≤ cap, otherwise one POST **per chunk** | 532–556 |
| `population.py` | `DesaPopulation.provenance` overrides `endpoint` to `/v3/population` and adds `derivation` | 146–159 |
| `client.py` | `Executor` subdivides a 413/422 batch into two code-ordered halves; a single-feature split becomes `Isolated` | 677–751 |
| `client.py` | `_sub_batch` recomputes child metrics from child features | 760–781 |
| `identity.py` | `SUPPORTED_YEARS = 2015..2030`; catalogue `years` validated against it | 46–49, 166–175 |
| `identity.py` | `document_provenance` sets `endpoint=None` when more than one acquisition endpoint is used | 188–231 |
| `plan_cli.py` | `plan`/`status` accept `--release`; `run` deliberately does **not** (catalogue fetch required) | 158–185 |
| `ingest.py` | `assert_exact_coverage` requires every requested `(adm4, year)` to be a row or explicit missing | 170–196 |

The implementation matches `PHASE2D_IMPLEMENTATION_REPORT.md`. Two deviations
from older prose, both harmless, recorded here so they are not mistaken for new
drift:

1. `PHASE2D_NEXT_STEPS.md` line 12 says "1 `/population` fallback (`ID6403120001`,
   2 chunked requests)". The planner counts the fallback as **one plan unit**; the
   adapter issues **two HTTP POSTs** for it. Both statements are true at different
   granularities (see §B).
2. The already-published `staging/.../batch.json` records
   `"endpoint": "https://api.worldpop.org/v3/batch"` although all four rows came
   from `/v3/population`. That is a **stored artifact** from the Phase-2C ad-hoc
   adapter call. Current `_publish_once` would not reproduce it (§F). No repair is
   attempted in this audit.

---

## B. National request reconciliation — `R2025A_100m`, year 2025

Reproduced with the exact current boundary (`backend/data/batas_desa/IDN_Final_WGS84.parquet`,
`validOn 2020-04-01`, 81,912 desa) and no network:

```
cd backend
python -m integration.worldpop.plan_cli plan --years 2025 --release R2025A_100m
```

Measured output:

| Quantity | Value | Source |
|---|---|---|
| Boundary features | 81,912 | `boundary.load_features()` |
| `/v3/batch` plan batches | **489** | `plan.batches` |
| Features carried by `/v3/batch` | 81,911 | `sum(len(b.adm4_codes))` |
| Isolated desa | **1** — `ID6403120001` (Sepatin), 68,824 vertices | `plan.isolated` |
| `/v3/population` fallback batches | 1 | `plan.fallbacks` |
| Max batch body (est.) | 1,264,960 B | `plan.summary()` |
| Max batch pixels | 199,999,199 (< 200,000,000 client budget) | per-batch scan |
| Max batch area | 6,708 km² (< 100,000 km² anon cap) | per-batch scan |

Fallback chunking measured offline with `population.plan_part_chunks` on the exact
submitted geometry (SHA-256 `6e3d7d0e…ab9ab`, identical to the published row):

| Chunk | Parts | Vertices | Body (est.) |
|---|---|---|---|
| 1 | 22 | 48,513 | — |
| 2 | 6 | 20,311 | — |
| **Total** | 28 | 68,824 | 1,652,416 B |

`PopulationClient.fetch` issues **one POST per chunk** → 2 HTTP requests.

### Request breakdown

| Component | Plan units | HTTP requests |
|---|---|---|
| `/v3/batch` | 489 | 489 |
| `/v3/population` fallback (Sepatin) | 1 | **2** (2 chunks) |
| `GET /v3/catalog` (one per `run_sync`) | — | 1 |
| **Minimum total, release pre-resolved** | 490 | **491** |
| **Minimum total, catalogue fetched** | 490 | **492** |

### Resolution of the 490-versus-491 discrepancy

- **490** is the *plan-unit* count: 489 `/batch` batches + 1 fallback batch.
  `plan_cli plan` reports exactly this as `pending_batches: 490`.
- **491** is the *HTTP-request* floor: 489 `/batch` POSTs + 2 `/population` chunk
  POSTs. The fallback batch is one unit but two requests.
- **492** adds the single `/v3/catalog` GET that `run_sync` performs when
  `release` is not supplied — which is the only way `run` may be invoked
  (`--release` is not accepted by `run`, `plan_cli.py:173-175`).

The 490 figure in `PHASE2D_NEXT_STEPS.md:35` ("quota allows 490 requests") therefore
undercounts the live floor by 1 (no catalogue) or 2 (with catalogue). The
operative number for quota planning is **492**.

`/v3/batch` area cap and pixel cap are not binding at 1 year: no batch exceeds
either. `413` re-splits are therefore not expected, but `Executor` would split
deterministically if one occurred.

---

## C. Completion-index state

Path the code will use:

```
backend/integration_store.worldpop/completed.jsonl
backend/integration_store.worldpop/rows/<batch_id>.jsonl
backend/integration_store.worldpop/missing/<batch_id>.jsonl
```

Resolved at runtime via `StorePaths.at().root` → sibling `<root>.worldpop`.

### Measured state

| Check | Result |
|---|---|
| `backend/integration_store.worldpop/` exists | **No** — `ls` → `cannot access … No such file or directory` |
| `completed.jsonl` exists | **No** |
| `rows/` exists | **No** |
| `missing/` exists | **No** |
| `CompletionIndex.load()` | `{}` (empty dict) |
| `find backend -name completed.jsonl` | no results |
| `plan_cli status --years 2025` | `"recorded": 0, "matching": 0, "stale_count": 0` |

Nothing was created: the audit only called `load()`, which returns `{}` when the
path is absent without touching the filesystem; `for_store`/`__init__` do not
mkdir. The directory is confirmed absent *after* the audit (§G).

### Consequences

- The Sepatin 2020–2023 acquisition is represented **only** in the real store
  (`published/fact_population.json`, 4 rows) and its staging copy. It has **no**
  completion record.
- Resume is safe in the narrow sense: nothing is recorded, so nothing stale can be
  wrongly skipped. The cost is that a 2020–2025 run **will re-request** Sepatin
  2020–2023 through the fallback (2 chunk POSTs covering all six years), because
  the index cannot prove those years are done.
- No duplicate `(adm4, year)` can arise from this: an empty index contributes no
  rows to `_assemble`, and `_assert_unique_rows` would refuse the run if it did.

---

## D. Release and year availability

Four distinct notions, kept separate:

| Notion | Value | Evidence |
|---|---|---|
| **Catalogue-declared years** | 2015–2030 (16) for `R2025A`, `resolution_m 100` | `backend/scratch/phase2c_worldpop_catalog.txt` (captured `GET /v3/catalog` 200) |
| **Years the API contract accepts** | 2015–2030 (`/batch` 422 says "year must be between 2015 and 2030"; `identity.SUPPORTED_YEARS`; planner rejects outside) | `PHASE2B_WORLDPOP_AUDIT.md:182`, `identity.py:46-49`, `planner.py:265-267` |
| **Years published in the real store** | **2020, 2021, 2022, 2023** — 4 rows, all `ID6403120001`, all `/v3/population` | `published/fact_population.json:71-139` |
| **Years proposed for national acquisition** | 2025 (operator default `DEFAULT_YEARS`) or 2020–2025 | `runner.py:55`, `PHASE2D_NEXT_STEPS.md:33` |

Per-country availability is **not** established for the national set:

- Only `GET /v3/countries/IDN?year=2024` and `?year=2025` were captured live.
- Sepatin 2020–2023 was proven live through `/v3/population` only.
- No captured evidence exists that every one of 81,912 desa returns a value for
  2020–2024 through `/v3/batch`.

Therefore: 2025 is supported by a live national-attempt precedent and a matching
catalogue year, but is still an *estimate for 2025 inside R2025A*, not an
observation. 2020–2024 are catalogue-declared and contract-legal, substantiated
only for one desa. A year cannot be assumed available merely because the planner
accepts it.

Years 2026–2030 are catalogue-declared projections of the same model
(`PHASE2B_WORLDPOP_AUDIT.md:127`); they are outside any proposed scope and their
acquisition would not be an observation.

---

## E. Scope comparison

See `docs/PHASE2D1_YEAR_SCOPE_COMPARISON.md` for the full table and derivation.
Headline (offline plans, `release="R2025A_100m"`, 81,912 desa, `batch_years=1`):

| Scope | `/batch` | fallback POSTs | catalogue | **HTTP minimum** | Rows (if fully populated) | Published size |
|---|---|---|---|---|---|---|
| 2025 | 489 | 2 | 1 | **492** | 81,912 | ≈ 52.8 MB |
| 2020–2023 | 1,956 | 2 | 1 | **1,959** | 327,648 | ≈ 211.2 MB |
| 2020–2025 | 2,934 | 2 | 1 | **2,937** | 491,472 | ≈ 316.8 MB |

In every scope the only isolated desa is `ID6403120001`; every other desa fits
`/v3/batch` at one year per request. The 2020–2025 plan's fallback batch carries
all six years in one unit → still 2 chunk POSTs.

Sepatin reconciliation: 2020–2023 and 2020–2025 scopes produce one row per
`(adm4, year)` covering the existing 2020–2023 years, so they are **reconcilable
without duplicates**. A **2025-only** scope is not: it replaces the document with
2025 rows only (§F, risk R1).

---

## F. Publication semantics

`_publish_once` → `IntegrationStore.publish_batch` → `_write_published`. The
published `fact_population.json` is a **single whole-dataset document swapped
atomically** (`store.py:283-314`, `_atomic_write`). The previous document is
copied to `backups/fact_population/<previous_batch>.json` with a `.sha256`
sidecar before the swap.

| Requirement | Status |
|---|---|
| One row per `(ADM4_PCODE, year)` where a value exists | **Enforced** — `_assert_unique_rows`, and `primary_key = (admin_code, source, year)` |
| Missing values stay missing | **Enforced** — `DesaPopulation.rows` skips `None`; `MissingValue` ledger; `meta.missing` count; no zero written |
| Correct mixed-endpoint provenance | **Enforced for new publishes** — `_acquisition_endpoints` reads each row's `endpoint`; `document_provenance` sets `endpoint=None` and lists `acquisition_endpoints` when mixed |
| Sepatin 2020–2023 preserved | **Conditional** — see R1 |
| No silent incomplete year coverage | **Partially enforced** — `assert_exact_coverage` covers every planned `(adm4, year)`; `plan.years` is recorded in `meta.provenance.years`. Nothing prevents a *narrower* intended range from replacing a wider prior one |
| Prior document preserved until a validated replacement | **Enforced** — staging → validation → backup → atomic swap; failure leaves the old file in place |

### Risks that could make the existing Sepatin data disappear

**R1 — 2025-only publish drops the 2020–2023 Sepatin rows (highest).**
`_write_published` replaces the whole document. A national 2025 run stages
81,912 rows for 2025 and swaps in a document containing **only 2025**. The four
Sepatin 2020–2023 rows vanish from the live dataset. They are recoverable from
`backups/fact_population/20261126T210347-fda7df.json`, which the publish writes,
but only if an operator notices and restores. The store currently has **no
backups at all** (`backups/` is empty), so this publish would create the first.

**R2 — mixed year coverage inside one document.** A 2020–2025 run records
`meta.provenance.years = [2020..2025]`. If a desa returns no value for some year,
only that `(adm4, year)` is missing; the document does not claim the year is
absent globally. This is honest but means downstream consumers see uneven
coverage per year with no per-year completeness flag. Not a data-loss risk.

**R3 — stale document-level `endpoint` in the current artifact.** The published
`meta.provenance.endpoint` says `/v3/batch` while all rows say `/v3/population`.
A new mixed publish corrects this; until then the stored document misattributes
its acquisition path at document level (rows are correct). Cosmetic today,
misleading if quoted.

**R4 — `skipped_duplicate` on an identical rerun.** If the same endpoint set and
same rows are produced twice, the second publish is skipped as duplicate, so the
document is not rewritten. This is intended and preserves data.

No code change is proposed: R1 is an *operator scope decision* (choose 2020–2025,
or accept the drop and restore), not a defect in the publication code. R3 is a
stored-artifact fact, corrected automatically by the next publish.

---

## G. Integrity verification

Baseline captured before any audit computation, re-checked after all probes:

```
cd backend
sha256sum integration_store/published/fact_population.json \
          integration_store/registry/desa_index.json \
          integration_store/audit/sync_run.jsonl \
          integration_store/staging/fact_population/*/*
```

| File | SHA-256 | Before | After |
|---|---|---|---|
| `integration_store/published/fact_population.json` | `bfd4073ad45bc07b049ffadb251ce6afd158d34978154dbccb64441dd8e34cdb` | ✔ | ✔ |
| `integration_store/registry/desa_index.json` | `4557efc7035e290e067248d2189c1ae0892d3d6522c2cbe0efd4794e44a0e6cb` | ✔ | ✔ |
| `integration_store/audit/sync_run.jsonl` | `c8fe92ab856b00694dc869391e38586b90c4c88eb57bc061f115d82ff35bcca9` | ✔ | ✔ |
| `integration_store/staging/fact_population/20261126T210347-fda7df/batch.json` | `560a10ab090cf86aa2cba53902ce957657521a607c4ce8c18f41a9d5799acd00` | ✔ | ✔ |
| `integration_store/staging/fact_population/20261126T210347-fda7df/rows.jsonl` | `cf3c6472159abcf5b6a1554919b46a97a7a7eeb14d8cb85d6bca20e52b864c5a` | ✔ | ✔ |

Completion-index files: **none exist**, so there is no hash to compare; the
directory `backend/integration_store.worldpop/` is absent both before and after.

`backups/` remains empty — no publication occurred.

Conclusion: production store untouched; no live request made (all probes ran on
local Parquet and in-process planning only).
