# Phase 2b — C1 + C2 Corrective Validation Report

Status: **corrective implementation applied and verified.** Scope limited to
`backend/integration/sources.py`, `backend/integration/validation.py`,
`backend/integration/store.py`, `backend/integration/cli.py`, and
`backend/tests/test_phase2b_c1_c2.py`. No WorldPop ingestion, no network/API
request, no importer, no scheduler, no training/inference, no store creation, no
national synchronization. Nothing staged, committed, or pushed.

Date: 2026-11-25. Supersedes the earlier report at this path.

---

## 1. Files changed

| File | Change |
|---|---|
| `backend/integration/validation.py` | New provenance value validators; source-consistency enforcement; `provenance_errors` + `publishable` on `ValidationResult` |
| `backend/integration/sources.py` | `RowProvenance.validators`; `normalize_source()`; WorldPop profile wires the six format checks |
| `backend/integration/store.py` | `validate_batch` passes `expected_source`, routes provenance gaps to `provenance_errors`; publish/audit/document carry the split |
| `backend/integration/cli.py` | `validate` exit code keyed on `result.publishable` |
| `backend/tests/test_phase2b_c1_c2.py` | Corrected fixtures (`https` endpoint + validator self-description) and 20 new corrective tests |

---

## 2. New validation and rules

### 2.1 WorldPop provenance formats (seven required fields kept)

The row contract is unchanged in *which* fields are required. Format is now
enforced on present values (`validation.PROVENANCE_CHECKS`):

| Field | Rule |
|---|---|
| `retrieved_at_utc` | ISO 8601 parseable **and** offset `+00:00`/`Z` (an aware non-UTC offset is rejected) |
| `response_sha256` | exactly 64 hexadecimal characters (`[0-9a-fA-F]{64}`) |
| `geometry_sha256` | exactly 64 hexadecimal characters |
| `endpoint` | absolute `https://` URL with a host |
| `release` | `<PREFIX>_<ID>` — non-empty alphanumeric prefix, underscore, non-empty alphanumeric id, no whitespace |
| `boundary_vintage` | `validOn YYYY-MM-DD` (calendar date parsed) |
| `population_status` | still only `estimated` (unchanged enum) |

`request_id` stays optional and is never fabricated. No provenance value is
auto-filled or invented.

### 2.2 Source consistency (before publication)

`validate_rows(..., expected_source=...)` compares `normalize_source(batch.meta.source)`
with `normalize_source(row.source)` for **every** row. Mismatches are appended as
`RowError(field="source")`, so `result.ok` is false and the batch is rejected.
`store.validate_batch` always passes the batch's declared source, so:

- a WorldPop row inside a Dukcapil batch → row error;
- a Dukcapil row inside a WorldPop batch → row error **before** any provenance
  check, closing the path where a row lacking WorldPop fields could slip through
  under the (absent) Dukcapil profile.

### 2.3 CLI / publish semantics

`ValidationResult` now distinguishes two lists:

- `errors` — row-level (Phase 2a contract); drives `ok` (unchanged).
- `provenance_errors` — document-level requirement gaps, set by
  `store.validate_batch` via `check_provenance` (previously appended to
  `warnings`).

`publishable = not errors and not provenance_errors` is the **authoritative
publication gate**: `store.publish_batch` keys its refusal on
`result.publishable` (not `result.ok`), keeping distinct rejection messages
for row errors (`N row error(s)…`) and provenance errors (`provenance: …`).
A `check_provenance` recheck of the staged document metadata is retained as
defense in depth but does not replace the `publishable` gate.
`validate_batch` documents `ok` as the row-level contract and `publishable`
as row-level plus document-level provenance. `cli.cmd_validate` returns exit
`0` only when `result.publishable`. The document and audit record carry both
`warnings` and `provenance_errors`.

Other datasets' validation rules (households/needs) are untouched.

---

## 3. Test cases and results

`python -m unittest discover -s tests -p 'test_phase2b_c1_c2.py'` →
**Ran 54 tests … OK** (34 existing + 20 new; all green).

The CLI cases invoke `cli.cmd_validate` for real (staged batch + temp store,
stdout captured) rather than re-deriving its exit expression.

Corrective cases (task §4):

| Required case | Test | Result |
|---|---|---|
| Invalid timestamp | `test_invalid_timestamp_is_rejected` | pass |
| Timestamp without timezone | `test_timestamp_without_timezone_is_rejected` | pass |
| Non-UTC offset | `test_timestamp_in_non_utc_offset_is_rejected` | pass |
| SHA-256 too short | `test_sha256_too_short_is_rejected`, `test_geometry_sha256_too_short_is_rejected` | pass |
| SHA-256 non-hex | `test_sha256_with_non_hex_characters_is_rejected` | pass |
| Invalid/non-HTTPS endpoint | `test_endpoint_must_be_https`, `test_https_endpoint_without_host_is_rejected` | pass |
| Release / vintage format | `test_release_identity_format_is_enforced`, `test_boundary_vintage_format_is_enforced` | pass |
| Missing optional `request_id` accepted | `test_request_id_absent_is_accepted_and_not_fabricated` | pass |
| WorldPop batch with Dukcapil row rejected | `test_worldpop_batch_with_dukcapil_row_is_rejected` | pass |
| Dukcapil batch with WorldPop row rejected | `test_dukcapil_batch_with_worldpop_row_is_rejected` | pass |
| Dukcapil row cannot bypass WorldPop profile | `test_dukcapil_row_cannot_bypass_worldpop_profile_in_worldpop_batch` | pass |
| Valid WorldPop rows accepted | `test_valid_worldpop_rows_are_accepted`, `test_valid_timestamp_with_offset_is_accepted` | pass |
| Decimal/zero preserved | `test_decimal_is_accepted_without_rounding`, `test_zero_is_preserved_not_coerced`, `test_precision_survives_stage_publish_read` | pass |
| Dukcapil / SADD not forced to WorldPop provenance | `test_dukcapil_is_not_forced_to_worldpop_provenance`, `test_sadd_reference_is_not_forced_to_worldpop_provenance` | pass |
| Publish/restore preserve provenance | `test_round_trip_preserves_value_and_row_provenance`, `test_backup_and_restore_survive_row_provenance` | pass |
| CLI success only when publishable (real `cmd_validate`) | `test_valid_batch_exits_zero`, `test_invalid_batch_exits_one`, `test_missing_document_provenance_is_an_error_not_a_warning`, `test_summary_exposes_provenance_errors` | pass |
| `publishable` gate blocks while document metadata passes | `test_provenance_errors_block_publication_when_document_metadata_passes` | pass |

Phase 2a baseline: `python -m unittest discover -s tests -p 'test_phase2a.py'`
→ **Ran 29 tests … OK**. No baseline test modified.

---

## 4. Source consistency evidence

`test_worldpop_batch_with_dukcapil_row_is_rejected` stages
`[worldpop_row(), dukcapil_row()]` under `source="worldpop"`: the result contains
a `source` error, `publish_batch` returns `status="rejected"`, and
`read_published` is `None`. `test_dukcapil_batch_with_worldpop_row_is_rejected`
proves the reverse. `test_dukcapil_row_cannot_bypass_worldpop_profile_in_worldpop_batch`
proves a bare Dukcapil row in a WorldPop batch is rejected on `source` alone
(before its own empty profile could accept it).

## 5. Decimal and zero evidence

Stored unchanged: `3156.06` round-trips exactly; `0.0` survives
stage → publish → read as a `float` (`assertIsInstance(..., float)`); the
precision test asserts `repr` equality for `0.01 / 0.1 / 3156.06 / 99999.99`.
`population_status="estimated"` is preserved with the zero row.

## 6. Protected trees unchanged

- `backend/services/logistics.py` — only the pre-existing C7 diff (`+15/-…`,
  same as the prior report); no new edit.
- `backend/output/*` — same three pre-existing modifications; untouched.
- `backend/model/` — untouched.
- Frontend (`App.jsx`, `DeckMap.jsx`, `EmergencyLoadingScreen.jsx`) — untouched.
- `backend/integration_store/` — still absent (no store created).
- C7 — not touched.

## 7. Git status before and after

**Before** (`git status --porcelain`):

```
 M .gitignore
 M backend/output/new_event.flag
 M backend/output/processed_events.json
 M backend/output/sdss_result.geojson
 M backend/services/logistics.py
 M frontend/src/App.jsx
 M frontend/src/components/DeckMap.jsx
 M frontend/src/components/EmergencyLoadingScreen.jsx
?? backend/integration/
?? backend/scratch/c7_hash/
?? backend/scratch/phase2b_audit/
?? backend/tests/
?? docs/
```

**After:** identical set (temporary capture files were removed after diffing;
the working-tree porcelain matches the "Before" snapshot). `backend/integration/`,
`backend/tests/`, `docs/` are already-untracked directories, so edits inside them
do not change the top-level status.

## 8. No staging / commit / push

No `git add`, `git commit`, `git push`, `git stash`, `reset`, `restore`, or
`clean` was run. All work remains unstaged in the working tree.

---

## 9. Known limitations (unchanged, out of scope)

1. **C8** — `backend/services/logistics.py` still reads WorldPop `0.0` as
   "unavailable" (`wp_pop > 0`). Storage is correct; scoring is not. Not fixed.
2. **WorldPop ingestion** — no importer fills the row provenance fields.
3. **Dukcapil population vintages** — no row profile; pending authorization.
4. **Year bounds** — WorldPop 2015–2030 window belongs to the importer.

C3/C4 not started; awaiting review of this corrective update.
