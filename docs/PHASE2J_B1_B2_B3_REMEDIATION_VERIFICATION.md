# Phase 2J — B1/B2/B3 Remediation and Offline Verification

Offline implementation + verification only. **No live WorldPop request, no quota
probe, no national acquisition, no staging/publication to
`backend/integration_store/`, no external download, no git command.** The four
published Sepatin rows were not rewritten.

Resolves the three Phase 2I defects audited in Phase 2J:

| ID | Defect | Status |
|---|---|---|
| B1 | `/population` year-chunking contradicted the pixel budget | verified fixed (Phase 2I change, re-tested here) |
| B2 | ledger durability was not crash-recoverable in practice | fixed in this phase |
| B3 | publication hash semantics + NoData-aware coverage gate | verified fixed (Phase 2I change, re-tested here); **live artifact predates it** (§7) |

Plus two blockers found while verifying: an assembly duplication that refused
every mixed `/batch`+`/population` publication, and a read path that stole the
ledger's writer lock.

---

## 1. Verification environment

| Item | Value |
|---|---|
| Interpreter | `C:\Users\Jase.LAPTOP-UM736EL9\AppData\Local\Programs\Python\Python310\python.exe` |
| Runner | `unittest` (pytest is **not installed** in this interpreter; `python -m pytest` → `No module named pytest`) |
| Working dir | `backend/` (tests insert `BACKEND_DIR` on `sys.path` themselves) |

Equivalent command for every result below:

```
python -m unittest discover -s tests -p "test_*.py"
```

## 2. Results

| Command | Result |
|---|---|
| `python -m unittest discover -s tests -p "test_*.py"` | **Ran 292 tests — OK** (80.9 s) |
| `python -m unittest discover -s tests -p "test_phase2i_b3_publication.py"` | 26 tests — OK |
| `python -m unittest discover -s tests -p "test_phase2c_hardening.py"` | 12 tests — OK |
| `python -m unittest discover -s tests -p "test_phase2a.py"` | 29 tests — OK |
| earlier combined run, phases 2i-b1/b2/b3 + 2c + 2d | 124 tests — OK (55.5 s) |
| `python -m unittest tests.test_phase2i_b1_population_fallback` (cwd-sensitive import, see §1) | 21 tests — OK |
| `python -m unittest -W error::ResourceWarning tests.test_phase2i_b2_ledger` | 24 tests — OK |

Baseline before this phase's fixes: 291 tests ran with **7 failures**
(`test_phase2a.ProvenanceAndVersionTest`, six in `test_phase2d_worldpop_fallback`),
every one of them either a duplicate-row refusal or a stale hash pin.

One run of the full suite (before the final edit) failed
`test_phase2a.StorageInspectionTest::test_inventory_is_read_only`: it compares
`output/` and `model/` mtime maps before and after `inventory()`, and a
concurrently backgrounded suite in the same `output/` tree moved a file mtime.
It passes in isolation (29/29) and in the clean serial run above; the check is
self-referential to a shared directory, not a state change by the code.

---

## 3. B1 — `/population` year chunking (verified, no change this phase)

File: `backend/integration/worldpop/population.py`

| Symbol | Line |
|---|---|
| `plan_part_chunks` | 332 |
| `plan_budget_chunks` | 417 |
| `request_metrics` | 482 |
| `budget_reasons` | 504 |
| `plan_requests` | 516 |
| `combine` | 632 |
| `assert_single_coverage` | 683 |
| `PopulationClient._post_planned` | 798 |
| `PopulationClient.fetch` | 857 |

Evidence (`tests/test_phase2i_b1_population_fallback.py`, class
`Phase2hBudgetReproductionTest`): Phase 2H costs reproduce exactly —
`ID6210011001` 105.7 M px/yr, `ID6404020001` 100.2 M, `ID6501040004` 149.3 M;
two-year requests are 211.4 M / 200.4 M / 298.6 M against the 200 M
`CLIENT_PIXEL_BUDGET`, and `plan_requests` never emits the pair. A six-year
fetch of each village sends **six single-year POSTs**, each re-costed against
`CLIENT_PIXEL_BUDGET`, `SERVER_PIXEL_CAP` and `MAX_BODY_BYTES` before the POST.
`test_a_fitting_village_still_packs_years_into_one_request` guards against
over-splitting: a 12 M px/yr village still packs all six years into one request.

No limit was lowered and no geometry was altered.

---

## 4. B2 — durable ledger and real crash recovery

File: `backend/integration/worldpop/ledger.py`

### 4.1 Defects found

**D1 — the read path took the writer lock.** `_terminate_torn_tail()` (called by
every `__iter__`, hence by `fold()`, `coverage_report()`, `completed_keys()`)
called `_acquire_lock()`. Consequences:

* a plain `fold()` while another process held the lock raised
  `LedgerLockedError` — reads became writes for locking purposes;
* on a crashed writer it would *reclaim* a stale lock, deleting the crash
  evidence a resume needs;
* `_terminate_torn_tail` → `_acquire_lock` → (on an ownerless lock) nothing, but
  the re-entrant call from inside an existing lock holder was a deadlock path.

**D2 — `_append` could never reclaim a dead writer's lock.** `_append` called
`_acquire_lock()` without `force`, so a lock naming a *reused* live pid — or any
lock whose owner had died but whose pid was recycled — wedged every resume
permanently after `LOCK_STALE_SECONDS`.

### 4.2 Changes

| Symbol | Line | Before | After |
|---|---|---|---|
| `_terminate_torn_tail` | 385 | acquired the writer lock, re-checked under it | **no lock**: `_lacks_newline` check, then a single `O_APPEND` `b"\n"` + `fsync`. A read never contends, never waits, never deletes a lock. |
| `_append` | 484 | `self._acquire_lock()` | `self._acquire_lock(force=True)`; the torn-tail separator is now prepended to the payload **under the lock** (`payload = b"\n" + payload`) instead of as a separate write |

`_acquire_lock` (305), `_reclaim_stale_lock` (338), `_release_lock` (376),
`pid_alive` (47), `LOCK_STALE_SECONDS = 300.0` (44) are unchanged: a live owner
always wins; a dead owner (or an ownerless lock older than the TTL) is removed
and acquisition retried once; `force` additionally escapes a *reused* pid only
after the TTL.

### 4.3 Crash-recovery evidence — a real process, actually killed

`tests/test_phase2i_b2_ledger.py`, class `CrashRecoveryTest` (line 242). The
helper `_spawn_lock_holder` starts a **separate interpreter** that acquires the
lock and prints `locked\n` before wedging; the test then SIGKILLs it
(`Popen.kill()` + `wait()`).

| Test | What it proves |
|---|---|
| `test_live_writer_blocks_a_second_writer` | while the foreign process lives, `set()` raises `LedgerLockedError` — exclusion is real, not advisory |
| `test_killed_writer_is_reclaimed_and_resume_adds_no_duplicates` | the killed writer leaves `.lock` on disk; a **second process** (`_run_writer`, separate interpreter) reclaims it, writes, returns 0, and leaves no lock; a **third process** re-recording the same key is a no-op — `history == ["positive"]`, log length **1**, zero duplicates or corrupt lines |
| `test_torn_tail_is_repaired_so_the_next_append_is_intact` | a partial final line is separated, so the *next* record parses (3 lines, `lines[2]["year"] == 2021`) |
| `test_reading_never_steals_a_live_writers_lock` | with the foreign holder alive, `fold()` and `coverage_report()` succeed **and the lock file survives** — D1 is closed |

No claim here rests on a fresh object in the same process.

---

## 5. Publication assembly — duplicate rows refused every mixed run

### 5.1 Defect

`backend/integration/worldpop/ingest.py::assemble` had been left corrupted by an
overlapping edit: a duplicated docstring and a duplicated
`origins`/`root_batch_id` completion block inside the response loop.

Separately, `runner.py::_assemble` merged **every** `FallbackResult.outcome`
back into the row list, including outcomes the per-desa hook had already written
to the completion index — and that same index is the source of
`merged.rows`. Every mixed `/batch` + `/population` run therefore produced each
fallback row twice and was refused:

```
provenance: duplicate assembled row for ('ID1101022001', 2025) — nothing published
```

That single sentence accounts for 6 of the 7 baseline failures.

### 5.2 Changes

| File | Symbol | Line | Before | After |
|---|---|---|---|---|
| `worldpop/ingest.py` | `assemble` | 125 | duplicated docstring + duplicated `completed_batch_ids`/`origins` block | one docstring, one loop: `root_batch_id` → `skip_roots` check → geometry check → `rows_for_response` → append once |
| `worldpop/runner.py` | `_assemble` | 749 | `merged.rows.extend(fallbacks.rows)` for all outcomes | only outcomes whose `batch_id` is not already in `recorded` (`= set(index.matching(plan))`); a skipped/persisted fallback is never re-assembled |
| `worldpop/runner.py` | `_persist_responses` | 693 | `rows_for_response` raised `IdentityError` out of the per-batch hook, pre-empting the runner's own refusal path | wrapped in `try/except identity.IdentityError: return` — the batch stays incomplete and `_assemble` reports the contradiction once |

`skip_roots` stays `recorded | {execution.origins.get(b, b) for b in recorded}`,
so a subdivided root is excluded by its *root* id and `_assert_unique_rows`
(806) still catches genuine contradictions. It was not weakened.

Verification: `tests/test_phase2d_worldpop_fallback.py` — 22/22 OK, including
`EndToEndTest::test_mixed_dataset_publishes_with_row_provenance`,
`test_document_records_both_endpoints_without_claiming_either`,
`test_publish_is_idempotent_across_reruns`, and all four `LedgerWiringTest`
cases that previously refused.

---

## 6. B3 — three independent publication hashes

File: `backend/integration/store.py`

| Symbol | Line | Contract |
|---|---|---|
| `_canonical_hash(rows)` | 50 | `payload_sha256`: sorted `json.dumps(row, sort_keys=True)` joined by `\n`, SHA-256 — order-independent, recomputable from `rows` alone |
| `canonical_document_bytes(doc)` | 62 | document minus `meta.document_sha256`, `json.dumps(..., indent=1, sort_keys=True)` |
| `document_hash(doc)` | 85 | `document_sha256`: SHA-256 of the above |
| `publish_batch` | 257 | `expected_keys`, `nodata_keys`, `ledger_report`, `ledger_ref`, `allow_partial` (all additive) |
| `_coverage_verdict` | 429 | `complete` / `partial` / `failed` |
| `_write_published` | 552 | writes `payload_sha256`, `staged_payload_sha256` (`batch.file_hash`) and `document_sha256`; returns `(bytes, hashes)` so the audit record names the artifact actually on disk |
| `_verify_published` | 592 | reads the file back and recomputes **all three** |

`tests/test_phase2i_b3_publication.py` (26 tests) proves each hash is
recomputable from the published file alone, mutually distinct, and that a false
COMPLETE is refused when the ledger reports `unrecorded`/`planned`/`failed`
keys, when a key is both a row and NoData, when the resolved count exceeds the
planned scope, and when the row count contradicts the ledger span.
`test_row_that_is_also_nodata_is_refused` pins "NoData is never zero";
`test_allow_partial_publishes_with_partial_status` pins that an explicit
`allow_partial` records `partial` and keeps the unresolved counts verbatim
instead of promoting them.

`runner._publish_once` (828) supplies all of it from the live ledger:
`expected_keys=int(report["total"])`, `nodata_keys` from `assembled.missing`,
`ledger_ref = {path, sha256, report}` — the ledger file is hashed, so the
document names the exact ledger bytes it was gated on.

### 6.1 An auditor reading only the run record could not verify the artifact

`publish_batch` recorded `details["payload_sha256"] = batch.file_hash` — the
**staged** digest — while the published document's `meta.payload_sha256` is the
canonical hash of the *validated* rows. Validation renames `adm4` →
`admin_code` and adds `granularity`, so the two always differ. The audit record
therefore named a byte string that is not the published rows, and
`document_sha256` was not recorded at all.

| Symbol | Line | Before | After |
|---|---|---|---|
| `_write_published` | 552 | returned `bytes` | returns `(bytes, hashes)`; `file_sha256` is read back from the file on disk |
| `publish_batch` success details | 415 | `payload_sha256 = batch.file_hash` (staged) | `payload_sha256`, `staged_payload_sha256`, `document_sha256`, `published_file_sha256` — each the value published, never the staged digest |

The audit record's own `file_hash` column still carries the staged digest, so
nothing is lost: the run now holds both identities explicitly.
`HashRecomputabilityTest::test_audit_trail_names_the_published_artifact` pins it
— it asserts the four details equal the values recomputed from the published
file, and that `details["payload_sha256"] != batch.file_hash`.

`_verify_published` (592) is unchanged and remains the gate: all three hashes are
recomputed from the read-back file, and a mismatch aborts the swap and restores
the previous document (`ReadBackTest`).

### 6.2 One stale pin updated

`backend/tests/test_phase2a.py::ProvenanceAndVersionTest::test_provenance_is_persisted`
asserted `meta["document_sha256"] == _canonical_hash(published["rows"])`, i.e.
the pre-B3 identity of payload and document hashes. Re-pinned to the documented
contract:

```python
self.assertEqual(meta["document_sha256"], document_hash(published))
self.assertNotEqual(meta["document_sha256"], meta["payload_sha256"])
```

Import added: `from integration.store import IntegrationStore, _canonical_hash, document_hash`.
`test_phase2a.py` now 29/29 OK.

---

## 7. Real-store integrity evidence (`backend/integration_store/`)

Read-only inspection; nothing was written. The store digests are identical
before and after the full 292-test run
(`test_phase2d_worldpop_fallback.ProtectedStoreTest::test_real_store_hash_unchanged`
asserts the same property inside the suite).

| Artifact | SHA-256 |
|---|---|
| `published/fact_population.json` | `bfd4073ad45bc07b049ffadb251ce6afd158d34978154dbccb64441dd8e34cdb` |
| `staging/fact_population/20261126T210347-fda7df/rows.jsonl` | `cf3c6472159abcf5b6a1554919b46a97a7a7eeb14d8cb85d6bca20e52b864c5a` |
| `registry/desa_index.json` | `4557efc7035e290e067248d2189c1ae0892d3d6522c2cbe0efd4794e44a0e6cb` |

Document facts: `batch_id = 20261126T210347-fda7df`,
`published_at = 2026-11-26T21:03:47+07:00`, `format_version = 2b.1`,
**4 rows**, primary keys `(ID6403120001, worldpop, 2020..2023)` — one village
× four years — `release = R2025A_100m`,
`boundary_vintage = "validOn 2020-04-01"`, `provenance_errors = []`,
`warnings = []`, `backups/` is empty.

### 7.1 The published document predates the B3 contract

| Field | Live document | Phase 2J contract |
|---|---|---|
| `meta.payload_sha256` | `24940ddb…35e9` | canonical hash of `rows` |
| `meta.staged_payload_sha256` | **absent** | `batch.file_hash` |
| `meta.document_sha256` | **absent** | canonical document hash |

`24940ddb…35e9` is exactly the canonical hash of the *staged* rows
(`staging/.../rows.jsonl`), not of the published rows: validation renames
`adm4` → `admin_code` and adds `granularity`, so recomputing
`_canonical_hash(published["rows"])` gives `8958ce41…1b04` ≠ the recorded value.
This is the Phase 2H B3 finding reproduced on the live artifact: **one hash was
being used for two different byte strings**.

It is *not* active corruption. `_same_payload` (line 788) falls back to
`meta.payload_sha256` when `staged_payload_sha256` is absent, and that value
equals `batch.file_hash` for this batch, so an identical republish is still
recorded as `skipped_duplicate` rather than silently duplicated — pinned by
`test_identical_republish_is_skipped_not_duplicated`.

The document was **not** rewritten: publication to the real integration store is
outside this phase's authorization. The next authorized publication of
`fact_population` writes `payload_sha256` (published rows),
`staged_payload_sha256` (staged bytes) and `document_sha256` as three distinct,
independently recomputable values, and `_verify_published` refuses the swap if
any of them fails read-back.

---

## 8. Remaining blockers before national acquisition

1. **No national run has been executed.** All evidence above is offline or
   subprocess-local; the 491,472-key target (`NATIONAL_ADM4_COUNT × N_YEARS`)
   is proven only arithmetically (`KeySpaceTest::test_national_key_space_is_491_472`,
   `NationalScaleTest::test_national_subset_coverage_sums_exactly`).
2. **The live published document still carries the pre-B3 hash scheme** (§7.1).
   Correct on the next authorized publication; not repairable read-only.
3. **Quota headroom is unverified.** `CLIENT_PIXEL_BUDGET` is enforced
   client-side against measured costs, but the actual per-window request quota
   has never been probed (out of scope by constraint).
4. **Crash recovery inside a real run is unexercised.** The ledger is proven
   crash-safe; a WorldPop sync interrupted between ledger write and `POST` is
   not, because that requires a live run.
5. **Session runtime limitation:** `pytest` is absent from the interpreter, so
   the suite runs under `unittest`. Test selection semantics differ slightly
   (no `-x`, no fixture plugins); no test in this repo depends on pytest.

## 9. Authorization required

Nothing was staged, committed, or published. Awaiting authorization to proceed
with anything that leaves the offline boundary — in particular the first
national acquisition and the first real-store publication carrying the B3
three-hash contract.
