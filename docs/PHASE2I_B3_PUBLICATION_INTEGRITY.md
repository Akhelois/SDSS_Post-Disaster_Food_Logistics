# Phase 2I — B3: Publication Integrity

Implementation + isolated verification only. **No staging or publication to
`backend/integration_store/`, no git command.** The real store is opened
read-only once, only to prove its four Sepatin rows are byte-identical
before/after the suite. Every mutating test uses a temporary store root.

Resolves Phase 2H blocker **B3**: *"publication can succeed with an unverifiable
payload hash, an unverified backup, and nodata keys"*.

---

## 1. Requirement

A published dataset must be independently verifiable after the fact:

1. A payload hash that **anyone** can recompute from the published file.
2. The replaced document must be backed up **and its backup verified** before the
   atomic replace; a bad backup must abort the swap.
3. Read-back must prove schema, hashes, row count, primary-key uniqueness and
   provenance; a defect must restore the previous document.
4. The coverage gate must never label partial coverage complete, and must never
   convert NoData/missing into zero.

## 2. Remediation — `backend/integration/store.py`

| Symbol | Line | Role |
|---|---|---|
| `_canonical_hash(rows)` | 50 | SHA-256 over normalized rows sorted by their canonical JSON encoding — **order-independent**, recomputable from the document alone. |
| `Batch.file_hash` | 104 | Returns `meta["payload_sha256"]` (was a bytes hash of the staged file). |
| `stage_rows` | 129 | Writes `payload_sha256 = _canonical_hash(rows)` into the batch meta. |
| `publish_batch` | 226 | Orchestrates dedupe, backup, atomic replace, read-back, restore, coverage gate. |
| `_conflicting_keys` | 386 | Enumerates re-published primary keys (never silent). |
| `_write_published` | 407 | Emits `payload_sha256` (recomputed over `result.valid_rows`, line 430), `staged_payload_sha256 = batch.file_hash` (line 431) and `document_sha256` (line 442). |
| `_verify_published` | 447 | Read-back: schema, both hashes vs a fresh `_canonical_hash(valid_rows)`, row count, key uniqueness, provenance. |
| `_restore_previous` | 497 | Atomic restore of the backed-up document on any defect. |
| `_backup_document` | 517 | Writes `<backups>/<dataset>/<batch_id>.json` plus a `.sha256` sidecar. |
| `_backup_integrity(path)` | 531 | Recomputes the sidecar hash; returns `None` when intact, else the reason. |
| `_same_payload` | 644 | Idempotent duplicate detection over `staged_payload_sha256`, falling back to `payload_sha256`. |

### 2.1 Two hashes, two jobs

- `payload_sha256` — canonical hash over **validated/normalized rows**, so a
  reader recomputes it from `document["rows"]` with no store access.
- `staged_payload_sha256` — hash of the **staged batch bytes**, kept separately so
  "is this the same incoming batch?" stays answerable after `payload_sha256`
  changed semantics.
- `document_sha256` — equals the canonical row hash of the exact document body.

`HashRecomputabilityTest` asserts `meta["payload_sha256"] ==
_canonical_hash(document["rows"])` and that the hash is order-independent and
value-sensitive.

### 2.2 Backup-before-swap

`publish_batch` under `RunLock`:

1. Read the current document; if identical and not `force` → `skipped_duplicate`.
2. `_backup_document(...)` → then `_backup_integrity(backup_path)`. A failure
   returns `failed` **before** any replace: the previous file is untouched.
3. `_write_published(...)` (atomic temp+rename).
4. `_verify_published(...)`; any defect → `_restore_previous(...)` → `failed`.
5. Any exception → restore → `failed`.

Backup names are keyed by the **replaced** batch id, so successive publications
never overwrite one another's backups.

### 2.3 Coverage gate

`expected_keys` is the gate. With it, the batch must carry exactly that many
**unique** primary keys; a shortfall returns `rejected` with
`details.coverage.status == "partial"` and leaves the published document intact.
Only an exact batch is labelled `"status": "complete"`. NoData rows are never
materialised as zero — the population path emits missing values to
`meta.missing`, and `status_for` maps them to `nodata` in the ledger.

## 3. Verification

`backend/tests/test_phase2i_b3_publication.py` — **17 tests, all pass**.

| Class | Proves |
|---|---|
| `HashRecomputabilityTest` | `payload_sha256` recomputes from the file; it is order-independent and value-sensitive; `staged_payload_sha256 == batch.file_hash`. |
| `BackupIntegrityTest` | replacing a document backs it up with a verified sidecar; a corrupt backup aborts the swap; the sidecar detects tampering. |
| `ReadBackTest` | a tampered write is detected and the previous document restored; a clean publish passes every read-back check. |
| `CoverageGateTest` | exact coverage is labelled `complete`; partial coverage is refused with `status == "partial"` and leaves the previous document intact; duplicate primary keys are refused; zero coverage never reports complete. |
| `DuplicatePublishTest` | an identical republish is `skipped_duplicate`, not duplicated; a forced republish records the replaced batch and its conflicting-key count. |
| `ReplacedDocumentRetentionTest` | the replaced batch survives as `<batch_id>.json` whose `.sha256` sidecar matches its bytes, and whose rows equal the pre-replace publication. |

Contract updates forced by B3 (legacy pin on `payload_sha256 == batch.file_hash`
was invalid): `backend/tests/test_phase2a.py:24` imports `_canonical_hash`;
assertions at 154–160 require `staged_payload_sha256`, a **recomputed**
`payload_sha256`, and `document_sha256` to agree.

Observed separately: `python -m unittest test_phase2i_b3_publication` →
`Ran 17 tests … OK`; `python -m unittest test_phase2a` → `Ran 29 tests … OK`.

### Preserved Sepatin publication (read-only)

`backend/integration_store/published/fact_population.json` before and after the
suite: 4 rows, all `admin_code = ID6403120001`, years 2020–2023,
`derivation = disjoint-part-chunks`, endpoint
`https://api.worldpop.org/v3/population`, `payload_sha256 =
24940ddb…e35e9`. `test_phase2d_worldpop_fallback.ProtectedStoreTest` hashes the
whole store tree before/after and asserts it is unchanged.

## 4. Residual note

`payload_sha256` semantics changed from "bytes of the staged file" to "canonical
hash of normalized rows"; the old meaning is retained as
`staged_payload_sha256`. A document published before Phase 2I has no
`staged_payload_sha256`, and `_verify_published` reports that absence as a
defect. No such document is ever re-verified by this code path: verification
runs only inside `publish_batch`, against the batch just written. A pre-Phase 2I
document is therefore never retro-labelled; if it is republished at all it is
rewritten with the full Phase 2I metadata.
