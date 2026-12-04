# Phase 2b — C3 + C4 Implementation Report

Status: **superseded by the corrective revision** — see
`docs/PHASE2B_C3_C4_CORRECTIVE_REPORT.md` for the current state. This document
records the original C3 + C4 implementation and the defects the corrective
pass fixed; where the two disagree, the corrective report governs.

Scope limited to a new package `backend/integration/worldpop/` and one test
module `backend/tests/test_phase2b_c3_c4.py`. No nationwide sync, no bulk API
request, no store creation inside the project tree, no change to frontend,
scoring, `backend/services/`, `backend/output/`, `backend/model/`, or C7.
Nothing staged, committed, or pushed.

Date: 2026-11-25; corrective revision 2026-11-26.

---

## 1. Implementation

`backend/integration/worldpop/` (8 files, 2,288 lines):

| Module | Responsibility |
|---|---|
| `identity.py` (253) | Catalogue-verified `Release` identity, canonical geometry hashing, per-row provenance construction, `boundary_vintage` formatting |
| `boundary.py` (150) | Read + validate the authoritative desa GeoParquet; one `FeatureFact` per `ADM4_PCODE`; vintage extraction |
| `planner.py` (529) | Pre-flight limits, deterministic greedy packing, `Batch`, `Plan`, per-feature `Isolation`, append-only `CompletionIndex` |
| `client.py` (819) | v3 `/batch` client: concurrency cap, quota-kind classification, 429/5xx retry, real 413/422 subdivision, year-coverage rejection, `Executor` |
| `ingest.py` (196) | Accepted response → `fact_population` rows with full provenance; explicit missing ledger; exact-coverage assertion |
| `runner.py` (431) | One `run_sync`: plan → execute → ingest → verify coverage → provenance-complete → publish once |
| `plan_cli.py` (197) | Operator entry: `plan` / `status` (offline) / `run` (`--confirm-network` required) |
| `__init__.py` (22) | Export surface + offline-by-construction statement |

---

## 2. Changed files

New only; no existing file modified.

- `backend/integration/worldpop/{__init__,identity,boundary,planner,client,ingest,runner,plan_cli}.py`
- `backend/tests/test_phase2b_c3_c4.py`

Three defects found and fixed during verification (all inside the new files):

1. **Double-formatted provenance** — `boundary_vintage_of()` pre-formatted the
   date, then `row_provenance()` formatted it again → `IdentityError` on every
   row. Fixed at the single formatting authority: `identity.boundary_vintage()`
   accepts a bare `YYYY-MM-DD` **or** an already-`validOn `-prefixed value, so
   the pipeline is single-format and the emitted string is always
   `validOn YYYY-MM-DD` (the C1/C2 contract).
2. **Double-counted rows** — `_persist_new_batches` ran before `_assemble`, so
   newly recorded rows appeared both in the index and in the fresh execution
   → duplicate-row refusal. Reordered: assemble from the prior index + fresh
   rows, then record.
3. **Silent drop of pre-flight isolations** — a desa exceeding `max_vertices`
   was excluded from every batch and the remaining dataset still published.
   Now `plan.isolated` blocks publication unconditionally.

---

## 3. API contract evidence

From the captured audit (`backend/scratch/phase2b_audit/{catalog,health,openapi}.json`):

| Fact | Value |
|---|---|
| Dataset | `WorldPop Global2`, release `R2025A`, resolution 100 m, licence `CC BY 4.0` |
| Years | 2015–2030 (16 y), `max_years_per_request` 16 |
| Anonymous limits | 1,000 requests/day, 60/min, **3 concurrent**, `max_vertices` 50,000, `max_features` 1,000, `max_body_bytes` 10,485,760, `anon_max_area_km2` 100,000 |
| Multi-year response | `total.years[]` + per-feature `years[]`, `additionalProperties: false` |
| Single-year response | scalar `total_population` + `data_year` |
| Error body | `{error, message, timestamp, details?, request_id?}` |
| Headers | `x-request-id`, `x-ratelimit-*`, `x-ratelimit-minute-*` |

Client concurrency is hard-capped at 3; `max_in_flight_seen` is exposed so a
run can prove the cap was never exceeded. Every numeric limit in `planner.Limits`
is copied from `health.json` — none is guessed.

---

## 4. Batch and retry design

**Batch identity is content-addressed** —
`wpop-<sha256(sorted[(ADM4_PCODE, geometry_sha256)], years, release)[:20]>`.
Any geometry edit or release change yields new ids, so resume safety is
intrinsic rather than a separate invalidation step.

**Packing** — order by `ADM4_PCODE`, greedily add a feature while the candidate
set stays inside `max_features`, `max_vertices`, the client pixel budget
(200 M, 20 % under the server cap), and `max_body_bytes` (2 MB, proxy
tolerance). A feature that cannot fit alone is `Isolation`d, never dropped.
Real boundary (81,911 desa, 2025): **489 batches, 1 isolation**
(`ID6403120001`, 68,824 vertices).

**Error classes**

| Status | Action |
|---|---|
| 200 partial / mismatched ids | `CoverageError` → `Failed`; run refuses to publish |
| 413 | halve the batch (deterministic, code-ordered) and retry |
| 422 | halve; at size 1 → `Isolated` for that desa |
| 429 | classified from `Retry-After` / `x-ratelimit-*`, not guessed: **minute** → sleep the exact wait and retry in place; **daily** (remaining 0, reset in the future) → stop immediately as `rate_limited`; **unknown** → bounded exponential retry (`max_transient_retries`) then stop |
| 502/503/504 | bounded backoff `backoff × attempt`, up to `max_attempts`, then `Failed` |
| other 4xx | permanent `Failed` |

**Completion index** — `<store_root>.worldpop/` (sibling of the integration
store, outside every protected tree):
`completed.jsonl` (identity + geometry pointer per batch) and
`rows/<batch_id>.jsonl` / `missing/<batch_id>.jsonl`. Rows are written before
the completion line, so a crash leaves the batch incomplete — re-fetched, never
complete-but-empty. A batch is recorded only when **its own** responses account
for every `(code, year)`; overlapping years never cause a sibling to be skipped.

**Publish** — once, from the fully assembled dataset, only if: coverage is
exact, no isolation, no failed batch, no missing row unexplained, and every row
carries complete provenance. Otherwise the run returns `refused` with a reason
and writes nothing to the published tree.

---

## 5. Test results

`cd backend && python -m unittest tests.test_phase2b_c3_c4`
→ **Ran 40 tests, OK.** (original pass: 20; corrective pass added the
year-coverage, quota, multi-year, child-metric, provenance and CLI groups)

| Group | Cases |
|---|---|
| Success | one publish + full per-row provenance; genuine zero and decimal preserved (`0.0`, `3156.06`); missing village → no row + ledger entry; rerun issues **zero** further requests |
| Split / isolate | 413 splits and completes; children re-ask only the child's codes/years (`sizes == [3, 3, 6]`); child batch metrics are child-sized; 422 splits then isolates at size 1; oversized geometry isolated and blocks publish; `_halves` deterministic under reordering; 6-feature 413 chain records each desa exactly once |
| Coverage (C4) | unexpected id refused; duplicate id refused; omitted feature refused — none publish |
| Year coverage (A) | complete set publishes; omitted year refused as `year_coverage` (never turned into a null value); extra year refused; one of two requested years omitted → refused |
| Provenance (B) | per-row `release` / `response_sha256` / `geometry_sha256` / `retrieved_at_utc`; document `release_identity_source == "catalogue_snapshot"`; matching response release accepted; contradicting response release refused |
| Quota (D) | minute bucket retried in place (`sleeps == [3.0]`); daily exhaustion stops (`quota == "daily"`, one call); missing headers → bounded retry (`quota == "unknown"`, 3 calls) then stop; resume after rate limit publishes from a fresh run |
| Multi-year (E) | `batch_years=1` over 3 years → 3 batches, `3 × desa` unique rows, no duplicate `(desa, year)`; oversized desa recorded **once** across year chunks with `years == [2023, 2024, 2025]` |
| CLI (F) | `run` without `--confirm-network` → stderr message + exit 2, no traceback; `run` parser has no `--release`; `plan` is offline (no store/index created) |
| Transient | 502 retried then succeeds (one backoff); 502 exhausted → refused after 3 calls (backoffs `[0.5, 1.0]`); 429 honours `Retry-After: 7` exactly; permanent 400 recorded, not published |
| Release guard (F) | incomplete licence/citation block raises before any write; complete release publishes |
| Resume / invalidation | interruption then resume requests only the unfinished batch; changed geometry re-fetches; release change (`R2025A` → `R2026B`) re-fetches; isolated feature blocks publish |

Zero network: every case uses a `ScriptedTransport` and `sleeper=` list capture;
fixtures are a synthetic GeoParquet and a throwaway store root under `%TEMP%`.

---

## 6. Confirmations

- `backend/integration_store/` — **absent** from the project tree (verified).
- `backend/output/`, `backend/model/`, `frontend/`, `backend/services/` — no
  file written by this work; the index refuses any path inside `PROTECTED_TREES`.
- No database, Dukcapil ingestion/auth, model weights, training, or inference.
- No service started/stopped/restarted; no git staging, commit, or push.
- Rounding: values stored verbatim; `None` never became `0.0`; a skipped feature
  is written to the missing ledger, never zero or household-derived.
- Join key is exclusively `ADM4_PCODE`; WorldPop remains separate from Dukcapil
  and SADD.

---

## 7. Remaining risks

1. **Isolated desa** — `ID6403120001` (Sepatin, Kutai Kartanegara; 68,824
   vertices in 28 disjoint parts) exceeds the documented vertex limit. It is
   isolated and blocks publication. The corrective report (§C) replaces the
   "sum of parts is a derived number" note: the parts are provably disjoint, so
   their count is exact, and the `/population` `polygons[]` breakdown offers a
   server-computed split. The decision stays with the operator; nothing is
   implemented.
2. **Body-size estimate** is a geometric pre-flight (`24 B/vertex`), not the
   serialised length; a 413 at dispatch is still handled by halving, so the
   estimate is a cost optimisation, not a correctness gate.
3. **Pixel estimate** uses `29,800 px/km²` (server constant) and WGS84 geodesic
   area; a server-side cost model change would surface as 413 → halving.
4. **Daily quota** (1,000/day) is not counted by the client; 429 stops the run
   with `rate_limited` and the index resumes it next invocation.
5. **`plan_cli --release`** — offline `plan`/`status` take `--release` or read
   it from the last published document. `run` takes neither: it always fetches
   the catalogue so the published provenance block is complete, and it refuses
   to publish a release with empty licence/citation fields.
