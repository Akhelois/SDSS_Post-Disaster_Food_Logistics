# Phase 2D — Resume & Idempotency Audit

Question: if a national mixed acquisition is interrupted at any point, does resuming re-request only what is missing and publish the same dataset exactly once — with no duplicated rows, no zero-filled gaps, and no re-request of a completed fallback?

All claims below are backed by tests in `backend/tests/test_phase2d_worldpop_fallback.py` (18 tests, all passing).

## State machine

```mermaid
stateDiagram-v2
    [*] --> Planned
    Planned --> ExecutingBatch: pending /batch
    ExecutingBatch --> ExecutingFallback: batch done
    ExecutingBatch --> RateLimited: 429/quota
    ExecutingFallback --> Assembling: fallbacks done
    ExecutingFallback --> RateLimited: 429/quota
    Assembling --> Refused: coverage / blocker / provenance
    Assembling --> Staged: ok
    Staged --> Published: validate + publish
    Staged --> Duplicate: identical batch_id already published
    RateLimited --> [*]: resume later
    Refused --> [*]: nothing written
```

## Completion index: the resume contract

Layout under `<store_root>.worldpop/` (sibling of the store, never inside a protected tree):

```
completed.jsonl              one line per completed request (batch or fallback)
rows/<batch_id>.jsonl        the accepted rows
missing/<batch_id>.jsonl     the missing ledger (a null is missing, never 0)
```

| Invariant | How enforced | Test |
|---|---|---|
| Rows are written **before** the completion line | `CompletionIndex.record` writes rows then `fsync`s then appends the line | structural |
| A torn completion (rows missing) is not trusted | `load()` skips unparsable lines; `matching()` requires the `rows/<id>.jsonl` file to exist | structural |
| A completed fallback is never re-requested | `matching()` iterates `plan.batches + plan.fallbacks` | `ResumeTest.test_completed_fallback_skipped_on_rerun` |
| A failed fallback **is** re-requested on resume | a failed fallback records no completion line | `ResumeTest.test_failed_fallback_is_retried_on_rerun` |
| A fallback is only marked complete when fully answered | `_persist_fallbacks` guards on `ingest_result_covers` | structural + `MissingValueTest` |

## Identifying work across runs

Work is identified by **content**, not by run order:

- Batch id: `wpop-<sha256(features, years, release)[:20]>` (`batch_signature`, unchanged from Phase 2C).
- Fallback id: `wpop-pop-<sha256(path=population, feature, years, release)[:20]>` (`fallback_signature`).
- Whole-dataset publish id: `wpop-sync-<sha256(features, years, release, [endpoints])[:20]>`.

`CompletionRecord.matches(batch)` returns true only when id, release, years, and **every** geometry hash still match. A boundary release that moves a desa's geometry changes its hash → the old record no longer matches → that desa is re-requested. This is why Phase 2C records survive untouched: `batch_signature` was not modified.

## Idempotency at the publish boundary

`_publish_once` derives `batch_id` from content. A rerun with an identical dataset and identical endpoint set:

1. finds every request already complete in the index → makes **zero** network calls;
2. reassembles identical rows;
3. re-stages the same deterministic staging directory (`shutil.rmtree` then rewrite);
4. `store.publish_batch` sees an identical `batch_id` and returns `skipped_duplicate`.

| Proof | Test |
|---|---|
| Second run issues no `/batch` calls | `EndToEndTest.test_publish_is_idempotent_across_reruns` |
| Second run issues no `/population` calls | same test |
| Second run reports `skipped_duplicate` | same test |
| Second run's published `batch_id` equals the first | same test |

A mixed dataset gets a distinct id from a `/batch`-only dataset because `endpoints` is folded into the digest only when more than one endpoint is present. This prevents a real dataset from being "reused" as a `/batch`-only publish and vice versa.

## Failure is a stop, not a partial write

| Failure | Behaviour | Test |
|---|---|---|
| `/population` returns 422 (invalid geometry) | `FallbackResult.failed` records `{adm4, path, error}`; `_blockers` blocks; nothing published | `FailureTest.test_permanent_population_error_refuses_publication`, `test_failed_fallback_names_the_desa` |
| `refused_reason` names the failure | contains `"failed"` | `ResumeTest.test_failed_fallback_is_retried_on_rerun` |
| Isolated desa with no row/missing/failure anywhere | `_unaccounted_isolated` → refusal listing the codes | `FailureTest.test_unaccounted_isolated_is_reported` |
| Duplicate `(adm4, year)` assembled | `_assert_unique_rows` raises `IdentityError` → refused | `DuplicateTest.test_duplicate_row_is_refused` |

No partial dataset is ever staged: staging happens only after coverage, blockers, and uniqueness all pass.

## Missing values are never zero

A year the API does not return produces no row and one `MissingValue(adm4, year, reason)` entry. The document's `meta.missing` records it; the row set does not contain a `0`.

Proof: `MissingValueTest.test_null_population_year_is_recorded_missing` — the desa is absent from `rows`, and no fabricated `0` appears.

## What is *not* in this audit

- Concurrent (`fork`) acquisition. Fallback execution is deliberately sequential; no fork-safety claim is made.
- Live-network resume across a real 429. The rate-limit path returns `status="rate_limited"` with `retry_after_seconds` and no staged data; resume is modelled by rerun against the index, which the tests above cover.
