# Phase 2D — WorldPop Runner Architecture (Mixed `/batch` + `/population`)

**Status:** implemented, uncommitted. 18 new tests; 217 total backend tests pass.

## What Phase 2D adds

Phase 2C shipped a national `/v3/batch` planner that isolates a desa it structurally cannot request. Phase 2D wires the existing `/v3/population` adapter (`integration/worldpop/population.py`, unchanged) in as a deterministic per-desa fallback inside `runner.run_sync`, and proves that the resulting mixed-path dataset publishes exactly once with honest provenance.

No third acquisition implementation was written. Fallbacks reuse `PopulationClient` (bounded retries, chunked submission under the vertex cap, disjoint-only summation) and the adapter's own row/label output.

## Pipeline

```mermaid
flowchart TD
    A[boundary.load_features<br/>81,912 desa, hashed] --> B[planner.plan_batches]
    B -->|fits a request| C[Plan.batches<br/>489 /batch requests]
    B -->|over vertex cap / alone over a limit| D[Plan.isolated<br/>1 desa]
    D --> E[planner._apply_fallbacks<br/>Plan.fallbacks<br/>wpop-pop-… ids]
    C --> F[CompletionIndex.matching<br/>resume: skip completed]
    E --> F
    F -->|pending| G[Executor.run<br/>/v3/batch]
    F -->|pending| H[FallbackExecutor.run<br/>/v3/population, sequential]
    G --> I[ingest.assemble]
    H --> J[PopulationClient.fetch<br/>examine → plan_part_chunks]
    J --> I
    I --> K[_assemble<br/>persisted + fresh + fallbacks<br/>_assert_unique_rows]
    K --> L[ingest.assert_exact_coverage<br/>_unaccounted_isolated → _blockers]
    L -->|refused| M[nothing published]
    L -->|ok| N[store.stage_rows]
    N --> O[store.validate_batch POPULATION]
    O --> P[store.publish_batch]
```

## Data model changes (`planner.py`)

| Change | Why | Blast radius |
|---|---|---|
| `Batch.path: str = "batch"` | Labels the processing path on each request | Default preserves every recorded `batch_id` |
| `Plan.fallbacks: list[Batch]` | Keeps fallbacks out of `Plan.batches` | `/batch` plan byte-identical to Phase 2C |
| `Plan.batch_ids()` | `batches + fallbacks` | Single id set for coverage/resume |
| `Plan.summary()` | Adds `"fallbacks"` | Report-only field |
| `fallback_signature` / `make_fallback_id` | Content id in a distinct prefix space (`wpop-pop-`) | New ids only; `batch_signature` untouched |
| `_build_fallback` | Single-feature `Batch`, `path="population"`, same pixel/vertex/body accounting | — |
| `_apply_fallbacks(plan, ordered, isolated)` | Called at the end of `plan_batches` | Idempotent for an empty isolation list |

`batch_signature` is deliberately **not** changed: any change would invalidate the recorded Sepatin content id in the completion index and the published `batch_id`. Uniqueness of a fallback id comes from `fallback_signature`'s `"path": "population"` payload field.

## Execution (`runner.py`)

`run_sync` now:

1. plans as before, and partitions pending work into `plan.batches` and `plan.fallbacks` against the completion index;
2. runs `Executor` for batch work (unchanged), then `FallbackExecutor` sequentially for `plan.fallbacks`;
3. assembles persisted rows + this run's batch rows + fallback rows, then asserts unique `(adm4, year)` rows;
4. asserts exact coverage over every planned `(code, year)` in `plan.batch_ids()`;
5. refuses if any isolated desa has no row, missing entry, or failure record;
6. publishes once via the existing stage → validate → publish path.

`FallbackExecutor` runs one desa at a time in plan order, so a `RateLimited` stop leaves a clean deterministic resume point; a `PopulationError`/`TransportError` is recorded as a failed fallback and blocks publication.

## Provenance

- Fallback rows carry `endpoint = https://api.worldpop.org/v3/population`, `source = "worldpop"`, and a `derivation` label (`multipart-geometry` or `disjoint-part-chunks`).
- Batch rows are unchanged (`endpoint = https://api.worldpop.org/v3/batch`, no `derivation`).
- The document's `meta.provenance`:
  - `endpoint` is `null` for a mixed dataset — it does not claim one path;
  - `acquisition_endpoints` is the sorted distinct set of the rows' endpoints;
  - `batches` / `fallbacks` / `boundary_features` / `rows` / `missing` / `years` are recorded.
- `_sync_batch_id` includes `endpoints` in its digest only when rows came from more than one path, so a mixed publish never reuses a `/batch`-only id, and a `/batch`-only run still reproduces the Phase 2C id exactly.

## Resume and idempotency

- Fallbacks are recorded in the same append-only `<store_root>.worldpop/completed.jsonl` under their `wpop-pop-` id, with rows in `rows/<id>.jsonl` and the missing ledger in `missing/<id>.jsonl`.
- `CompletionIndex.matching` iterates `plan.batches + plan.fallbacks`, so a completed fallback is skipped on rerun.
- A fallback is recorded only when `ingest_result_covers` proves every `(code, year)` is a row or a missing entry; a torn fallback is re-requested.
- The whole-dataset publish is idempotent: the second identical run re-stages the same deterministic directory and reports `skipped_duplicate` with zero new requests.

## Files touched (all uncommitted)

| File | Change |
|---|---|
| `backend/integration/worldpop/planner.py` | `Batch.path`, `Plan.fallbacks`, `batch_ids`, `fallback_signature`, `make_fallback_id`, `_build_fallback`, `_apply_fallbacks` |
| `backend/integration/worldpop/runner.py` | `FallbackOutcome`, `FallbackResult`, `FallbackExecutor`, `_fallback_failure`, `_persist_fallbacks`, `_to_ingest`, `_unaccounted_isolated`, `_acquisition_endpoints`, fallback wiring in `run_sync`/`_assemble`, endpoint-aware `_sync_batch_id`, fallback-aware `_blockers`/`_publish_once` |
| `backend/tests/test_phase2c_worldpop_population.py` | Fixture fix: the over-cap chunking test now uses genuinely disjoint parts (the old fixture overlapped, which `DisjointnessError` correctly rejected) |
| `backend/tests/test_phase2d_worldpop_fallback.py` | New: 18 tests |

Untouched: `population.py`, `client.py`, `executor.py`, `ingest.py`, `identity.py`, `boundary.py`, `store.py`, `validation.py`; `backend/integration_store/`; `backend/output/`; `backend/model/`; model weights; source datasets.

## Test evidence

| Run | Result |
|---|---|
| `python -m unittest tests.test_phase2c_worldpop_population -v` | 32/32 OK |
| `python -m unittest tests.test_phase2d_worldpop_fallback -v` | 18/18 OK |
| `python -m unittest discover -s tests` | 217 OK (baseline 199, +18) |
