# Phase 2K — B3 Publication Preflight

Offline only. The real store is **read**, never written. Every publication
scenario runs in a throwaway `TemporaryDirectory`, seeded with the real Sepatin
rows copied verbatim from `backend/integration_store/published/fact_population.json`.

Harness: `scratch/phase2k/b2_b5.py`; scenarios `F_real_store_read_only`,
`G_publish_backup_hashes`, `H_failed_publish_and_restore`; results in
`scratch/phase2k/b2_b5_results.json`.

Writer under audit: `backend/integration/store.py` —
`publish_batch`, `_write_published`, `_verify_published`, `_backup_document`,
`_backup_integrity`, `_restore_previous`, `_coverage_verdict`,
`_conflicting_keys`, `_same_payload`, plus module functions `document_hash`,
`canonical_document_bytes`, `_canonical_hash`.

---

## 1. Real store — read-only baseline (scenario F, `passed`)

| Artifact | SHA-256 (before = after) |
|---|---|
| `published/fact_population.json` | `bfd4073ad45bc07b049ffadb251ce6afd158d34978154dbccb64441dd8e34cdb` |
| `staging/fact_population/20261126T210347-fda7df/rows.jsonl` | `cf3c6472159abcf5b6a1554919b46a97a7a7eeb14d8cb85d6bca20e52b864c5a` |
| `registry/desa_index.json` | `4557efc7035e290e067248d2189c1ae0892d3d6522c2cbe0efd4794e44a0e6cb` |

Document facts (`batch_id = 20261126T210347-fda7df`, `format_version 2b.1`,
4 rows, years 2020–2023, single code `ID6403120001`,
`values = 3231.9, 3249.8, 3261.73, 3279.87`, 4,354 bytes):

| Check | Result |
|---|---|
| `file_sha256 == document_hash(document)` | **true** |
| `writes_performed` | **false** |
| registry records | 81,912 |
| backups | `[]` (none — the document has never been replaced) |
| audit records | 2 |
| audit statuses | `success` (worldpop publish), `failed` (`restore` → `no backups available`) |
| worldpop ledger file exists | **false** (`integration_store.worldpop/ledger/events.jsonl` absent) |

### 1.1 The live document carries the pre-2J hash scheme (finding, not new defect)

| Field | Live value | Current contract |
|---|---|---|
| `meta.payload_sha256` | `24940ddb…35e9` | canonical hash of **published rows** |
| `meta.staged_payload_sha256` | **absent** | `batch.file_hash` |
| `meta.document_sha256` | **absent** | canonical document hash |
| `meta.coverage` | **absent** | coverage block |

Measured relations (asserted in scenario F, so the audit states them exactly):

- `meta.payload_sha256` **≠** `_canonical_hash(published rows)`
  (`8958ce41…1b04`).
- `meta.payload_sha256` **==** `_canonical_hash(staged rows)`
  (`staging/fact_population/20261126T210347-fda7df/rows.jsonl`).
- The 4 staged rows and the 4 published rows differ only by the validation
  rename: staged has `adm4`, published has `admin_code` + `granularity`.

This is the Phase 2H B3 finding already recorded in
`docs/PHASE2J_B1_B2_B3_REMEDIATION_VERIFICATION.md` §7.1, re-measured here. It is
not active corruption: `_same_payload` falls back to `meta.payload_sha256` when
`staged_payload_sha256` is missing, so an identical republish is still caught as
`skipped_duplicate`. It is not repairable read-only and was **not** rewritten.

Audit note: the real store's only `restore` record is a **failed** attempt
(`no backups available`) from 2026-11-26T21:04:04+07:00 — consistent with
`backups/` being empty, i.e. `publish_batch` only backs up an *already-published*
document, so a first publication leaves no backup behind (proved in §4).

## 2. G — three hashes, verified backup, audit naming the artifact (passed)

Generation 1 publishes the four real Sepatin rows; generation 2 emulates a
national publication that **extends** them (union of published + new rows, 8
rows total, 2 villages × 4 years). `publish_batch` replaces the whole document,
so G stages the union and normalises `adm4` back from `admin_code` (validation
drops `adm4`).

| Observation | Value |
|---|---|
| gen1 | `success`, 4 rows, file `aed58f45…6de24` |
| gen2 | `success`, 8 rows, coverage `complete` (expected 8, present 8) |
| seeded Sepatin rows survived | 4/4, values unchanged |
| `previous_batch` | `gen1-synthetic` |
| `replaced_conflicts` | 4, keys `ID6403120001/worldpop/2020..2023` |
| backup file | `gen1-synthetic.json` |
| backup sidecar sha matches file | **true** |
| `_backup_integrity(backup)` | `None` (intact) |
| backup restores batch | `gen1-synthetic` |
| audit records / statuses | 2 / `success`, `success` |
| audit gen2 record names published file sha | **true** |

Three independently recomputable hashes, all matching `run.details`:

| Hash | Value |
|---|---|
| `payload_sha256` (canonical published rows) | `7008236c0397433bfe0003c04863aadfca2338315c707449bd9ed3d4524ceb9a` |
| `document_sha256` (canonical document minus that one field) | `1f1acb88e03132ec9203d5df808f1f576c1878b3131cab0253f1ecb9071c05af` |
| `staged_payload_sha256` (`batch.file_hash`) | `494725394b6fb933af84a5a7c4ded18cba0d12975e7153d7b468bc645382bbcb` |
| `published_file_sha256` (bytes on disk) | `009a8bf8cc7567435cc4d75c71f83ad75c3e64181dc28674f30159d640907808` |

## 3. H — refused publish leaves bytes identical; restore retains history (passed)

Baseline document sha after the first publication: `3abd9e36…c0599`.

| Refusal | Result |
|---|---|
| duplicate primary key | `rejected` — `1 row error(s); nothing published` |
| ledger contradicts a COMPLETE claim | `rejected` — `coverage gate: published 1 row(s) + 0 NoData key(s) + 1 unresolved = 2, but the ledger spans 4 key(s) — the document contradicts its own ledger` |

| Post-refusal check | Result |
|---|---|
| document sha unchanged | **true** |
| document bytes unchanged | **true** |

Refusal order is the designed one: primary-key uniqueness is checked *before* the
coverage gate, so the duplicate case never reaches `expected_keys`.

Restore (label `gen1-synthetic`):

| Observation | Value |
|---|---|
| status | `restored` |
| restored from | `gen1-synthetic.json` |
| previous batch replaced | `gen2-synthetic` |
| document sha after restore | `3abd9e36…c0599` (== pre-gen2 bytes) |
| backups before | `[gen1-synthetic.json]` |
| backups after | `[gen1-synthetic.json, pre_restore_gen2-synthetic.json]` |

**History is retained, not overwritten**: the document displaced by the restore
is itself backed up as `pre_restore_gen2-synthetic.json`.

Corrupt-backup guard: a backup truncated to `{"meta": ` is refused with
`backup 'gen1-synthetic.json' is unreadable or not valid JSON: …`, and the live
document stays at `gen1-synthetic`.

Final audit trail: `success, success, rejected, rejected, restored, failed`.

## 4. Behaviours confirmed on the store (facts used by the docs)

1. `publish_batch` backs up the *previous* document only; the first publication
   of a dataset creates no backup (why the real store has
   `backups/ == []` and a failed `restore` audit record).
2. `_write_published` writes `result.valid_rows` as the **entire** document —
   a national publication must therefore stage the union, not only the new rows.
3. `_backup_document` writes a `.sha256` sidecar; `_backup_integrity` rejects
   unparseable JSON and sidecar mismatches; `restore` refuses both.
4. Three hashes + file hash are all recomputable from the published file alone
   and are re-verified by `_verify_published` before the swap.

## 5. Real store — no writes performed

No `RunLock` existed for the store during F (read path), no backup was created,
no audit line was appended, no staging directory was touched, and no ledger file
was created. Hashes before the full run and after it are identical (§1).
