# Phase 2K — B2 Runner & Recovery Audit

Offline only. Every scenario below runs against a **throwaway
`TemporaryDirectory` store**; no request leaves the process (the transport is an
in-memory fake). `backend/integration_store/` is never written.

Harness: `scratch/phase2k/b2_b5.py` (1,254 lines, SHA-256
`0b87018fc842009a249271edd5e9596a2c9b4935e1ca455dada10854b74a7697`).
Command: `python scratch/phase2k/b2_b5.py` (no arguments; each scenario gets its
own temp root). Result artifact:
`scratch/phase2k/b2_b5_results.json` (SHA-256
`631d535de3a3d4a2d0c0397dbbe50b0d4afa49eb10b26ae9f0aa5bfbbeb8f2fc`), stdout
captured to `scratch/phase2k/b2_b5_stdout.txt` (SHA-256
`f16abc77d6c82a03df1dd3b5f15d084da04bf834f91c2eb58acdd07cfe86b4cb`).

Modules exercised as-is (no edits in this phase): `worldpop/runner.py`
(`run_sync`, `_record_ledger`, `FallbackExecutor`), `worldpop/client.py`
(`WorldPopClient`), `worldpop/ledger.py` (`StatusLedger`),
`worldpop/ingest.py` (`assemble`, `assert_exact_coverage`),
`integration/store.py` (`publish_batch`).

---

## 1. Scenario matrix

| Scenario | What it proves | Result |
|---|---|---|
| A `A_normal` | 3 villages × 2 years completes | `published`, 2 batch requests, 6 rows, coverage `complete` |
| B `B_process_interruption` | kill after 2 persisted batches, resume in a second process | `child_exit 1`, resume `published`, 12 rows, 0 duplicate rows |
| C `C_rate_limit_429` | a 429 with `retry-after` stops cleanly, then resumes | stop `rate_limited`, nothing published; resume `published`, 8 rows |
| D `D_partial_batch_failure` | a geometry failure must refuse the publication | `refused`: "2 feature(s) isolated — dataset incomplete, nothing published" |
| E `E_duplicate_run` | re-running the same batch id is idempotent | second run `published`, `second_requests 0`, `document_sha256_unchanged true` |

## 2. A — normal execution

```
status            published
batch_requests    2
rows              6
coverage          {"expected":6,"present":6,"resolved":6,"status":"complete",
                   "unresolved":{}}  (ledger_total 6)
ledger            6 keys: 6 positive, 0 planned, 0 failed
```

## 3. B — process interruption and resume

Child process killed by `os._exit`-style crash after 2 batches persisted.

| Observation | Value |
|---|---|
| child exit | `1` (`Crash: simulated process death`) |
| batches persisted before crash | 2 |
| codes persisted | `ID1101022000…ID1101022003` |
| keys persisted | 8 |
| resume batch requests | 1 |
| resume requested keys (4) already persisted | **overlap 0** |
| resume rows recovered from persisted keys | 8 |
| resume status | `published` |
| total rows after resume | 12 |
| duplicate rows | **0** |

**Durable-state consistency holds.** Note the assertion target deliberately:
`resume_requested_keys` *does* include the 4 already-persisted keys — the ledger
legitimately re-plans remaining keys — but the store deduplicates them, so the
observable outcome is zero duplicate rows and 12 distinct published rows. That is
the contract that matters; "no key is re-requested" is not the contract.

## 4. C — rate limit

| Observation | Value |
|---|---|
| stop status | `rate_limited` |
| quota class | `daily`, detail `daily quota exhausted`, retry-after returned |
| published at stop | `false` |
| batches durable at stop | 1 |
| ledger at stop | 8 planned, 0 acquired (nothing claimed before the POST succeeded) |
| resume status | `published`, 1 batch request, 8 rows |
| final ledger | 8 positive |

The 429 recovery is **not** counted as an acquisition: the ledger shows
`planned` until the value lands.

## 5. D — partial batch failure

An isolated geometry failure inside a batch stops the run before publication.

```
status        refused
reason        2 feature(s) isolated — dataset incomplete, nothing published
published     false
unresolved    2 keys (ledger: planned 2, positive 4)
outcome       ID1101022001 → 422 invalid_geometry
```

This is the required behaviour: a national publication must never ship a
document it knows is missing villages. See
`PHASE2K_PUBLICATION_PREFLIGHT.md` §3 for the store-side coverage gate that
enforces the same rule independently.

## 6. E — duplicate execution

| Observation | Value |
|---|---|
| first status | `published` |
| second status | `published` (same batch id) |
| second requests | **0** |
| `document_sha256_unchanged` | **true** |
| rows | 6 |

`second_requests 0` shows the completion record short-circuits the work before
any transport call; `document_sha256_unchanged` shows the publication was not
rewritten.

## 7. Limits of this evidence

- All transports are fakes. Retry/backoff timing against a real HTTP server is
  unverified.
- The child-process crash is injected between persisted batches by the harness;
  a crash between the ledger write and the `POST` in a live run is not
  reproducible offline (documented as BLOCKED in `PHASE2K_NEXT_STEPS.md`).
- No consensus/quota behaviour of the real WorldPop API is exercised.

## 8. Defect found at national scale — a 429 did not stop the plan (fixed)

Sections 1–7 exercise plans of 2–4 batches, where a 429 arrives while at most
one request is in flight. A national plan is 2,934 batches, so the queue
behaviour matters. Two probes were run against the real boundary through the
real runner (`scratch/phase2k/b6_national_ledger_scope.py`,
`scratch/phase2k/probe_rate_limit_stop.py`):

| Probe | Before the fix | After the fix |
|---|---|---|
| 30-village plan, 429 on request 2 | 2 issued | 2 issued |
| 900-village plan, 429 on request 2 | 4 issued | 4 issued |
| **national plan, 429 on request 1** | **2,934 POSTs issued, 268.9 s** | unit-bounded (see below) |

Root cause: `Executor.run` submitted the *entire* plan to one
`ThreadPoolExecutor` up front and collected results in submission order. The
`RateLimited` raised by the first future therefore reached `run_sync` only
after every queued batch had already been dispatched against a dead quota. On
the national plan that is 2,934 doomed requests per run, repeated on every
resume, against an anonymous limit of 1,000/day.

Fix (one function, `client.Executor.run`): results are still collected in
submission order, but on `RateLimited` every not-yet-started future is cancelled
and the exception is re-raised. Batches that already resolved are still handed
to `on_resolved` before the stop, so their completion records and the ledger
stay durable — the same contract §4 depends on.

Regression test: `tests/test_phase2b_c3_c4.QuotaCase.
test_daily_quota_stop_cancels_queued_batches` (60 batches, `concurrency=1`,
daily 429 on the first) asserts exactly one POST. It fails against the old
`run` with `60 != 1` and passes with the fix. Full suite: 293 tests, `OK`,
103.9 s.

What the fix does **not** change: a 429 that arrives while three requests are
in flight still lets those three finish (they are already dispatched). The
stop bound is `concurrency`, not one. The national figure after the fix is
therefore not re-measured here; the unit test proves the queue is cancelled.

## 9. National ledger scope measured through the real runner

`b6_national_ledger_scope.py` plans and opens the ledger over the real boundary
in 268.9 s, then stops:

```
status          rate_limited
plan_batches    2,934
plan_fallbacks  1
ledger_total    491,472
ledger_counts   {"planned": 491,472, "positive": 0, "zero": 0, "nodata": 0,
                 "missing_response": 0, "invalid_response": 0,
                 "failed": 0, "geometry_failure": 0}
published       {}
```

The national `(ADM4, year)` scope is real, not synthesised: the runner wrote
491,472 `planned` keys before its first acquisition, and the stop published
nothing. Acquisition status counts stay synthetic (B4); the *scope* does not.
