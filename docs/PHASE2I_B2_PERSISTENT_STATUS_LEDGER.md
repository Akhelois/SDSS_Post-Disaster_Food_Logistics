# Phase 2I — B2: Persistent Per-Village-Year Status Ledger

Implementation + isolated verification only. **No live request, no national
acquisition, no write to `backend/integration_store/`, no git command.** Every
test writes into a temporary root.

Resolves Phase 2H blocker **B2**: *"no persistent 491,472-key status ledger;
absence is not an outcome"*.

---

## 1. Requirement

For the national space `81,912` ADM4 villages × `6` years (2020–2025) =
**491,472** keys, every key must carry exactly one current status, be resumable
after a crash, never be silently absent, never convert NoData to zero, and be
auditable through its transition history.

## 2. Design

New module: `backend/integration/worldpop/ledger.py`.

### 2.1 Storage — append-only event log + folded view

```
<store_root>.worldpop/ledger/
  events.jsonl   one JSON line per transition: {"adm4","year","status","at"}
  .lock          exclusive writer lock (O_CREAT|O_EXCL), removed on release
```

- Every transition is one `O_APPEND` line followed by `fsync`, then a
  best-effort directory `fsync`. A crash leaves at most a **torn tail line**;
  `__iter__` skips any line that is not a valid record, so the valid prefix is
  always readable.
- `fold()` replays the log (last write wins) into `(adm4, year) -> Entry`
  (`status`, `first_written`, `last_written`, `transitions`). Deterministic and
  idempotent: replaying the same log yields the same state, at any process
  restart.
- Single writer: `_acquire_lock()` opens `.lock` with `O_CREAT|O_EXCL` and raises
  `LedgerLockedError` while it exists; `_release_lock()` unlinks it. Two national
  processes therefore cannot interleave a batch.

### 2.2 Status vocabulary (`STATUSES`, line 49)

`planned`, `positive`, `zero`, `nodata`, `missing_response`, `invalid_response`,
`failed`, `geometry_failure`.

- `TERMINAL_STATUSES` (line 61) — every status that proves the key was *handled*
  (`planned` is the only non-terminal value).
- `ACQUIRED_STATUSES` (line 67) — `positive | zero | nodata`: the key was actually
  **acquired**; the four failure classes are not.
- `status_for(value)` (line 69) — `0` → `zero`, `None` → `nodata`, otherwise
  `positive`. A missing value therefore **can never** become `zero`;
  `NoDataNeverZeroTest` asserts it.

### 2.3 API (`StatusLedger`)

| Method | Behaviour |
|---|---|
| `for_store(store_root)` | Resolves `<root>.worldpop/ledger/events.jsonl`; refuses any path inside `paths.PROTECTED_TREES` (`LedgerError`). |
| `national_keys(codes, years)` | Deterministic `(adm4, year)` product, codes and years sorted. |
| `plan(keys)` | Writes `planned` for keys with **no** status yet; never downgrades a recorded status. |
| `set` / `set_many` | One atomic transition per key; an unknown status is refused. |
| `record_values(adm4, values)` | Maps a `{year: value}` block through `status_for`. |
| `pending_keys` / `completed_keys` | Resume surface: not-terminal vs terminal. |
| `status_of` / `history` / `get` | Current status; every status the key ever held, in order; the folded `Entry`. |
| `coverage_report(codes, years)` | `total`, per-status `counts` summing exactly to `total`, `unrecorded`, `recorded`, `acquired`, `coverage_fraction`, `acquisition_fraction`, `complete`, `acquired_complete`. |
| `summary()` | Counts over recorded keys only. |

### 2.4 Coverage arithmetic

`coverage_report` iterates the **full key product** and raises `LedgerError` if
`sum(counts) != total`, so the national report can never silently drop keys. Two
completion flags keep "touched" and "acquired" distinct:

- `complete` — every key has a status (`unrecorded == 0`).
- `acquired_complete` — every key is `positive | zero | nodata`
  (`acquired == total`). A key that ended in `failed` / `geometry_failure` /
  `missing_response` / `invalid_response` makes `complete` true but
  `acquired_complete` false — coverage is never overstated as acquisition.

## 3. Runner wiring

`backend/integration/worldpop/runner.py`:

| Symbol | Line | Role |
|---|---|---|
| `_record_ledger(store_root, plan, requested_codes, assembled, outcome)` | 302 | Folds the run into the ledger, then reports it. |
| Call site | 249 | Runs after assembly, before the publication decision. |
| `_failure_status(exc)` | 501 | `GeometryError → geometry_failure`, `InvalidResponseError → invalid_response`, `CoverageError → missing_response`, else `failed`. |
| `RunOutcome.ledger` | 86 / 104 | The `coverage_report(...)` for this run, serialized in `as_dict()`. |

Precedence inside `_record_ledger`:

1. Rows: `status_for(row["value"])` → `positive` / `zero`.
2. `assembled.missing` → `nodata` (only where no row exists).
3. `assembled.failed` → the record's terminal status, applied to every affected
   desa code × failed year (`_failure_status` maps the exception class).
4. Any requested key still unknown → `planned`.
5. Terminal statuses are never overwritten by `planned`.

## 4. Verification

`backend/tests/test_phase2i_b2_ledger.py` — **20 tests, all pass**.

| Class | Proves |
|---|---|
| `KeySpaceTest` | `NATIONAL_ADM4_COUNT × N_YEARS == 491,472`; the key product is deterministic and complete; an empty ledger is `unrecorded`, not `complete`. |
| `DurabilityTest` | A transition survives a new instance; a torn tail line is ignored and the valid prefix kept; a second writer is refused; replay is idempotent. |
| `ResumeTest` | `pending_keys` shrinks incrementally; `plan` never overwrites a recorded status. |
| `AuditTest` | `history` lists every transition in write order (`planned → failed → positive`); each line is one valid JSON record with exactly `adm4, at, status, year`; every status in `STATUSES` round-trips; an unknown status is refused. |
| `NoDataNeverZeroTest` | `None → nodata`, `0 → zero`, otherwise `positive`; `zero`, `nodata` and `unrecorded` are counted separately and `complete` stays false. |
| `ProtectionTest` | A ledger path under any `PROTECTED_TREES` entry is refused. |
| `NationalScaleTest` | The full 491,472-key product folds and sums exactly (`unrecorded == 491,472`, `complete` false). |

`backend/tests/test_phase2d_worldpop_fallback.LedgerWiringTest` — **4 tests,
all pass** (end-to-end through `runner.run_sync` into an isolated store root):

| Test | Proves |
|---|---|
| `test_published_run_records_positive_and_nodata` | every code-year is `positive`, `unrecorded == 0`, `complete` true. |
| `test_null_value_is_nodata_never_zero` | a null fallback year is `nodata`; no status is `zero`. |
| `test_failed_fallback_records_failed_status` | a 422 fallback records `failed` for the desa's year, `acquired == 2`, `acquired_complete` false. |
| `test_status_survives_a_fresh_process_view` | a fresh `StatusLedger` folds the persisted log back to the same statuses. |

Observed: `python -m unittest test_phase2i_b2_ledger test_phase2d_worldpop_fallback`
→ `Ran 42 tests … OK` (20 + 22).

## 5. National coverage report shape

```json
{
  "total": 491472, "desa": 81912, "years": [2020, 2021, 2022, 2023, 2024, 2025],
  "counts": {"planned": 0, "positive": 0, "zero": 0, "nodata": 0,
             "missing_response": 0, "invalid_response": 0, "failed": 0,
             "geometry_failure": 0, "unrecorded": 491472},
  "recorded": 0, "acquired": 0,
  "coverage_fraction": 0.0, "acquisition_fraction": 0.0,
  "complete": false, "acquired_complete": false
}
```

`counts` always sums to `total`; a report that cannot be made to sum raises
`LedgerError` rather than being emitted.
