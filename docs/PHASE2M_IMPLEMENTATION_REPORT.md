# Phase 2M — Implementation Report

Offline implementation only. No HTTP request, no probe, no catalogue read, no
national acquisition, no real-store publication, no scheduler change, no git
command. Every store scenario below ran against a `tempfile` store built with
`StorePaths`.

---

## 1. Scope

| Defect | Class | Corrective |
|---|---|---|
| **F1** — staged publication replaced the whole document, so publishing 2021 after 2020 destroyed the 2020 rows and a 2020-only batch destroyed Sepatin 2021–2023 | blocker | union publication keyed by the dataset primary key, with an explicit conflict/supersession policy |
| **F2** — every per-year run re-requested the fallback (2 → 12 HTTP requests) because completion was keyed by the whole multi-year batch id | blocker | per-year coverage union over `(adm4, geometry_sha256, release)`; only uncovered years are requested |

---

## 2. F1 — `backend/integration/store.py`

### 2.1 New and changed symbols

| Line | Symbol | Change |
|---|---|---|
| 101 | `comparable_row(row)` | **new** — row minus `_ACQUISITION_METADATA` and `_ROW_ANNOTATIONS`; the definition of "same value" |
| 110 | `row_sort_key(spec, row)` | **new** — deterministic primary-key ordering for merged rows |
| 115 | `_merge_with_published(spec, current, result, *, replace=True)` | **new**, module level — the single reconciliation that decides rows to write *and* which overlapping keys changed |
| 231 | `document_hash(document)` | unchanged entry point; now computed over the merged document |
| 402 | `Store.publish_union(...)` | **new** — staged-slice publication (`union=True, force=False, allow_conflict_overwrite=False`) |
| 464 | `Store._write_document(..., rows, provenance, coverage, *, union, previous_coverage, ledger_ref)` | **new seam** replacing `_write_published`; writes merged rows, embeds the union block, returns three hashes |
| 520 | `Store.publish_batch(...)` | **retained** whole-document contract; docstring now states explicitly that a staged slice must use `publish_union` |
| 578 | `Store._publish(..., union=False, allow_conflict_overwrite=False, ...)` | **changed** — one code path for both policies |
| 657 | `_coverage_verdict(spec, unique_keys, ...)` | unchanged semantics; still refuses `failed` and, without `allow_partial`, `partial` |
| 685 | reconciliation call `rows, merge = _merge_with_published(spec, current, result, replace=not union)` | **new** |
| 686–697 | union conflict gate | **new** — refuses with `"{'union'|'replace'} conflict: N published key(s) would change value under the same release and geometry (…); the previous document is untouched"` |
| 699–711 | union no-op gate | **new** — all incoming keys already published → `skipped_duplicate`, no rewrite, no manufactured backup |
| 721 | `_backup_document(dataset, current, previous_batch or "legacy")` | **new** — pre-publish backup for both policies |
| 732 | `_write_document(...)` | hash-verified atomic write |
| 742 | `_verify_published(..., rows, union)` | **changed** — read-back verifies the *merged* rows |
| 753 / 761 | `_restore_previous(dataset, current, backup_path)` | on any defect or exception, previous bytes restored |
| 790 | `_coverage_verdict` | unchanged |
| 893 | `_verify_published` | read-back verification |
| 978 | `_restore_previous` | restore from backup |
| 998 | `_backup_document` | atomic backup write |
| 1012 | `_backup_integrity` | verifies the backup before the replace is allowed to proceed |
| 1125 | `_acquisition_identity(row)` | **new** — `(release, geometry_sha256)` of a delivered row, or `None` when the dataset carries no delivery provenance |
| 1139 | `_supersession_reasons(old_row, new_row)` | **new** — human-readable reason list (`release`, `geometry`, `no-delivery-identity`) |
| 1150 | `_is_supersession(old_row, new_row)` | **new** — different release **or** different geometry **or** no delivery identity |
| 1165 | `_same_payload(current, batch)` | unchanged; guards whole-document re-delivery |

`_overlap_report` no longer exists as a symbol; its reconciliation role is
performed by `_merge_with_published` and its accounting is the `report` dict
returned at line 202.

### 2.2 Reconciliation semantics (`_merge_with_published`)

Per incoming key, exactly one classification:

| Condition | Class | Union (`publish_union`) | Replace (`publish_batch`) |
|---|---|---|---|
| key absent from the document | `added` | written | written |
| `comparable_row` equal | `identical` | incoming row written (fresh acquisition metadata), counted identical | same |
| value differs, `_is_supersession` true (new release / redrawn boundary / no delivery identity) | `superseded` | incoming wins, previous document backed up, old+new rows recorded | counted as `replaced` |
| value differs, same release **and** same geometry | `conflict` | **refused** unless `allow_conflict_overwrite`; previous bytes untouched | **refused** unless `force` |
| published key not re-delivered | `dropped` | retained (outside the union ratio) | `replaced` — the swap drops it |

The returned report contains `mode`, `policy`, `previous_rows`,
`incoming_rows`, `merged_rows`, `retained_rows`, and counts plus
`*_keys` / `*_detail` for `added`, `identical`, `superseded`, `replaced`,
`conflict`. `superseded_detail` and `replaced_detail` carry the exact old and
new rows, so an auditor reconciles without guessing. `merged` is sorted by
primary key, so the function is a pure function of its inputs.

Value comparison strips `_ACQUISITION_METADATA` (`request_id`,
`retrieved_at_utc`, …) and `_ROW_ANNOTATIONS`, so re-acquiring `3231.9` is
`identical` while `3231.9 → 3250.0` is not.

### 2.3 Conflict versus supersession (policy, encoded once)

A **conflict** is the same key, the same `release` **and** the same
`geometry_sha256`, with a different value: two irreconcilable deliveries of one
fact. It is refused and the previous document is byte-identical afterwards;
only `allow_conflict_overwrite` (union) or `force` (replace) allows it, and then
it is reported as `conflicting_keys`.

A **supersession** is a different value under a different release, or a
redrawn boundary, or a row set that cannot name its delivery at all
(`fact_households`, primary key `adm4 + period`, no `release`/`geometry`). The
incoming row is authoritative; the previous document is backed up and the event
is listed in `superseded_keys`.

### 2.4 Atomicity, retained end to end

Refusal happens before any write. On acceptance: backup → atomic
same-directory temp+`os.replace` write → read-back verification of the merged
rows → restore on defect or exception. A refused or failed publication leaves
the previous file bytes untouched; the union test asserts this with a
byte-for-byte comparison.

---

## 3. F2 — `backend/integration/worldpop/planner.py`

| Line | Symbol | Change |
|---|---|---|
| 240 | `batch_signature(features, years, release)` | unchanged — the batch path keeps the whole year set in its id |
| 252 | `fallback_signature(code, geometry_sha256, years, release)` | **changed** — keyed on the **earliest** requested year, not the whole year set, so one all-year run still issues exactly one fallback batch while the id is stable across `2020–2025` and `2021` alone |
| 457 | `CompletionRecord` | `batch_id, release, years, geometry(adm4→sha), completed_at_utc, rows, path="batch"`; `matches(batch)` unchanged for the batch path; `as_dict()` serialises |
| 492 | `CompletionIndex` | append-only JSONL index under `<store_root>.worldpop/` (`completed.jsonl`, `rows/<id>.jsonl`, `missing/<id>.jsonl`), refused inside `PROTECTED_TREES` |
| 535 | `CompletionIndex.load()` | tolerant read; a torn line is skipped, never trusted |
| 561 | `CompletionIndex.record(batch, *, rows, completed_at_utc, missing=())` | rows **and** missing ledger written before the completion line, so a crash leaves the batch incomplete, never complete-with-missing-rows |
| 606 | `rows_for(batch_id)` | persisted accepted rows |
| 609 | `missing_for(batch_id)` | persisted missing ledger |
| 628 | `matching(plan)` | **changed** — batch path still matches by `batch_id`; a `/population` fallback is matched by per-year union; the reported record is the latest covering record |
| 651 | `fallback_coverage(batch) -> (covered_years, missing_years)` | **new** — a year counts only when a same-identity record lists it **and** persists it as a row or a missing entry |
| 678 | `_fallback_history(batch)` | **new** — records sharing one desa's `(geometry, release)` with existing rows, oldest name first |
| 693 | `_fallback_years_cover(history, batch)` | **new** — union of the history answers every requested year |
| 707 | `_rows_exist(batch_id)` | presence probe for the rows file |
| 710 | `row_owner(plan)` | **new** — one deterministic owner per `(adm4, year)` scoped to `plan.years`; a record whose `years` lists the key outranks one that merely holds the row, then the smallest `batch_id` |
| 748 | `assembled_rows(plan)` | assembly from owners |
| 758 | `assembled_missing(plan)` | missing entries deduplicated per key |

### 3.1 Why per-year union, not a coarser key

Dropping `years` from the batch id would let one partial answer falsely mark
all years complete. Issuing one batch per year would raise a single run from
2 requests to 12. The chosen key — `(adm4, geometry_sha256, release)` with the
`years` set unioned from records that can prove each year — keeps a single
all-year run at 2 requests while making later per-year runs request 0.

---

## 4. F2 — `backend/integration/worldpop/runner.py`

| Line | Symbol | Change |
|---|---|---|
| 136 | `run_sync(...)` | `on_resolved=_persist_tail` installed on the executor; `_persist_fallbacks(index, fallback_result, valid_on=vintage)` still called after assembly |
| 247 | `_persist_tail(result)` | **new** — persists only `result.outcomes[persisted:]`, so a later `RateLimited` stop cannot discard acquired work |
| 434 | `class FallbackExecutor` | unchanged public shape |
| 474 | `FallbackExecutor.run(plan, *, index, release, valid_on, skip=None, on_resolved=None)` | **changed** — computes `covered_years, missing_years = index.fallback_coverage(batch)`; requests only `outstanding`; a fully covered desa goes to `result.skipped` with no HTTP request; `on_resolved(result)` fires after every desa, success or failure, inside the try/finally loop |
| 558 | `FallbackExecutor._accept(batch, desa, release, valid_on, outstanding)` | records only the requested/answered years |
| 582 | `_failure_status(exc)` | **new** — `CoverageError → missing_response`; other `PopulationError` → `failed` |
| 611 | `_persist_fallbacks(index, result, *, valid_on)` | **new**, module level — records `_years_scoped(outcome.batch, answered)` where `answered` is the union of persisted rows' years and missing entries' years; `if not answered: continue` |
| 637 | `_years_scoped(batch, years)` | **new** — same fallback identity narrowed to the answered years |

A `PartialFailureError` is not persisted: the executor records a failure with
`status="failed"`, `failed_years` naming the exact years and `resolved_years`
naming what was observed, and the document is not credited for any of it. A
desa publishes whole or not at all.

---

## 5. Files touched

| File | Nature |
|---|---|
| `backend/integration/store.py` | F1 — union path, merge, backup/restore, policy helpers |
| `backend/integration/worldpop/planner.py` | F2 — completion index, per-year coverage, row ownership, fallback id |
| `backend/integration/worldpop/runner.py` | F1 switch to `publish_union` in `_publish_once` (line 928); F2 per-year requests, per-desa persistence, failure status |
| `backend/tests/test_phase2m_publication.py` | **new** — 14 tests |
| `backend/tests/test_phase2m_fallback.py` | **new** — 12 tests |
| `backend/tests/test_phase2a.py`, `test_phase2i_b3_publication.py` | patched to the renamed `_write_document` seam |
| `backend/tests/test_phase2c_hardening.py`, `test_phase2d_worldpop_fallback.py` | reconciled to the new conflict-capable policy |

No real store file, no scheduler, no model/training, scoring, frontend or other
pipeline was modified.

## 6. Call sites in production

| Site | Publication path |
|---|---|
| `worldpop/runner.py:868` `_publish_once` → `store.publish_union(...)` at line 928 | **union** — a sync is one slice of the years, so the document must accumulate |
| `integration/cli.py:122` `cmd_validate` → `store.publish_batch(...)` | replace — an operator-initiated whole-document load of a staged file |

`publish_batch` therefore still has a production caller (the explicit operator
load), and every scheduled acquisition goes through `publish_union`. There is no
*separate* `publish-union` CLI subcommand; the union path is entered through the
existing WorldPop sync, which is the only staged producer.

