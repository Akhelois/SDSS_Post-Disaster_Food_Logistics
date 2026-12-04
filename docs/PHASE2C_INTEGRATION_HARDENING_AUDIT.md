# Phase 2C — Integration Hardening Audit

Scope: the code paths that protect published data, audited against the four
published Sepatin records. No behaviour described here changed the published
store; the only code change is a backward-compatible provenance fix (§2).

Baseline for every claim below: `published/fact_population.json` SHA-256
`bfd4073ad45bc07b049ffadb251ce6afd158d34978154dbccb64441dd8e34cdb`, batch
`20261126T210347-fda7df`, 4 rows, `ID6403120001`, 2020–2023.

---

## 1. Publication path (unchanged in intent)

```
stage_rows → validate_batch (rows + document provenance)
           → publish_batch:
                RunLock(dataset)
                read current published document
                if identical payload and not force → skipped_duplicate
                _conflicting_keys(spec, current, result)      ← reporting only
                if current: _backup_document(...)             ← always, before swap
                _write_published(...)  (atomic: same-dir temp + fsync + os.replace)
                audit record: success + details
```

Invariants that hold:

- A reader sees the old document or the new one — never a partial file.
- The previously published document is copied to `backups/<dataset>/<batch>.json`
  **before** the swap; a failure during `_write_published` leaves the previous
  file in place (existing `test_publication_failure_keeps_previous_document`).
- Every attempt, success or refusal, appends one `SyncRun` line to the audit log.

## 2. Endpoint provenance fix (the one code change)

**Defect.** `Release.document_provenance()` hardcoded
`endpoint = https://api.worldpop.org/v3/batch`. The Sepatin rows were acquired
through the over-vertex `/v3/population` adapter, so the document metadata
misattributed the acquisition even though every row's `endpoint` was correct.
This was flagged as a remaining risk in the integration report (§13).

**Fix.** `endpoint` now names the path actually used when all rows share one
path, and is `null` when paths are mixed; `acquisition_endpoints` always lists
the set used (sorted, de-duplicated).

| Acquisition | `endpoint` | `acquisition_endpoints` |
|---|---|---|
| `/v3/batch` only | `/v3/batch` | `["/v3/batch"]` |
| `/v3/population` only | `/v3/population` | `["/v3/population"]` |
| mixed | `null` | both, sorted |

Backward compatibility: batch-only callers emit the same `endpoint` value they
always did; `acquisition_endpoints` is additive. Two regression tests cover the
mixed (→ `null`) and population-only (→ `/v3/population`) cases.

**State of the published document.** The real `fact_population.json` was
published *before* this fix, so its document `endpoint` still reads `/v3/batch`.
It is **not** rewritten — rewriting it would change protected published data and
the 2026-11-26 publication is a historical record. The correct attribution is
achieved by the per-row `endpoint` (already `/v3/population`) and, on the next
deliberate publication, by the document-level field.

## 3. Conflict handling — report, never silent

Re-publishing a primary key that already exists is the store's designed
batch-swap (a new release, or corrected values for the same key). It is not
silent:

- the prior document is always backed up first (see §1);
- the `success` audit record carries `previous_batch`, `replaced_conflicts`
  (count) and `conflicting_keys` (the actual `admin_code/source/year` keys).

A blanket *rejection* of live primary keys was tried and reverted: it broke
legitimate batch swaps (C1/C2, C3/C4 resume) and contradicted the store's
one-document-per-dataset model. The requirement "never silently overwrite" is
met by always backing up and always recording the replaced keys, not by
refusing the swap. A genuinely identical payload short-circuits as
`skipped_duplicate` and does not rewrite the file.

## 4. Backup integrity

`_backup_document` writes the document, then a `.sha256` sidecar recording the
byte digest of what was written. `_backup_integrity(path)` refuses a restore
unless the bytes on disk parse as JSON **and** match the sidecar when present:

- digest mismatch → `backup '<name>' failed its integrity check (expected …, got …)`;
- unreadable / non-JSON → `backup '<name>' is unreadable or not valid JSON: …`;
- legacy backup with no sidecar → accepted on JSON parse alone (no false
  rejection of pre-sidecar files);
- corrupt backup → **never** restored.

`list_backups` returns `*.json` only, so sidecars never appear as restorable
backups.

## 5. Restore safety

`restore(dataset, label=None, actor=…)`:

1. No backups → `failed`, `"no backups available"`.
2. `label=None` → newest backup. Otherwise the label must be a plain file stem:
   `/`, `\`, `.`, `..` are rejected (`"backup label '…' is not a plain file name"`),
   so a label can never escape `backups/<dataset>/`.
3. Existence is checked before integrity (`"backup '…' not found"`).
4. Integrity is checked before any write (§4).
5. The current document is backed up as `pre_restore_<previous_batch>.json`, then
   the restore is an atomic `os.replace`.
6. The `restored` run records `restored_from` and `previous_batch`.

Restore touches only its own dataset's published file; other datasets are
untouched (covered in isolation by the verification document).

## 6. Test coverage

`tests/test_phase2c_hardening.py` (12 tests) pins §4–§5:

- `BackupIntegrityTest` — sidecar written and matching; `list_backups` hides
  sidecars; digest mismatch refused; corrupt backup refused; intact backup
  restores with preserved bytes.
- `RestoreLabelSafetyTest` — five path-escape labels rejected; missing label
  reported; unrelated dataset untouched.
- `ConflictReportingTest` — replaced keys + previous batch recorded; identical
  payload `skipped_duplicate` without rewrite; non-overlapping keys report 0
  conflicts; conflict keys are real primary keys.

All tests use a throwaway store root from in-memory fixtures; none read or write
`backend/integration_store/`.

## 7. What was deliberately not changed

- Published store contents, schema version (`2b.1`), atomic write mechanics.
- `backend/output/`, `backend/model/`, weights, frontend, scoring, C1–C6/C8
  behaviour.
- No new API calls, no national ingestion, no scheduler, no service start/stop,
  no git operations.
