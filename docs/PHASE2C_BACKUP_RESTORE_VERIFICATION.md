# Phase 2C — Backup & Restore Verification

Purpose: prove destructive rollback and backup integrity **in isolation**, then
prove the real store was never touched. The four published Sepatin records are
protected data; the rollback drill runs on a byte-for-byte clone, never on the
real store.

---

## 1. Method

1. Hash every file under `backend/integration_store/` (real store).
2. `copytree` the real store to a fresh temp directory; assert the clone hashes
   are byte-identical to the real store before any test runs.
3. Run all publish/restore scenarios against the clone via the normal
   `IntegrationStore` API.
4. Re-hash the real store; assert it is unchanged.
5. Delete the temp directory.

## 2. Results (all checks passed)

### 2.1 Clone fidelity

- Real store: 5 files, SHA-256 manifest captured.
- Clone: byte-identical to the real manifest before the drill.

### 2.2 Publish A → publish B → restore A

- A = published batch `20261126T210347-fda7df` (4 rows, value 2020 = 3231.9).
- B = same four rows with 2020 value corrected to 3300.0, staged and published
  through `stage_rows → validate_batch → publish_batch`.
- `publish_batch(B)` → `success`; `replaced_conflicts = 4`; A backed up as
  `backups/fact_population/20261126T210347-fda7df.json` with a matching
  `.sha256` sidecar.
- `restore("fact_population", "20261126T210347-fda7df")` → `restored`; the
  published file is **byte-identical** to the original A bytes.
- B is preserved as `backups/fact_population/pre_restore_<B_batch>.json`,
  byte-identical to the B that was live before the restore.

### 2.3 Corrupt / tampered backups are refused

| Case | Result |
|---|---|
| Backup file truncated to invalid JSON | `failed` — "unreadable or not valid JSON" |
| Backup valid JSON, sidecar digest changed | `failed` — "failed its integrity check" |
| Backup restored after sidecar repaired | `restored` |

### 2.4 Path-escape and missing labels are refused

| Label | Result |
|---|---|
| `../escape` | `failed` — not a plain file name |
| `..` | `failed` — not a plain file name |
| `.` | `failed` — not a plain file name |
| `a\b` | `failed` — not a plain file name |
| `sub/x` | `failed` — not a plain file name |
| `nope` (well-formed, absent) | `failed` — "backup 'nope' not found" |

### 2.5 Unrelated datasets survive a restore

A second published dataset placed in the clone (`fact_needs.json`) retained its
SHA-256 across a restore of `fact_population`.

### 2.6 Real store untouched

After all drills, every file in `backend/integration_store/` re-hashed to its
original digest. Temp directory removed.

Real `published/fact_population.json` SHA-256, before and after:

```
bfd4073ad45bc07b049ffadb251ce6afd158d34978154dbccb64441dd8e34cdb
```

## 3. Coverage of the mechanism

The drill exercises the same code as production: `_backup_document`,
`_backup_integrity`, `list_backups`, `restore`, `publish_batch`,
`_conflicting_keys`, atomic `_atomic_write`, and `RunLock`. It is run against a
clone solely so the protected real store cannot be mutated.

## 4. Limitation (unchanged, honestly stated)

The **real** store still has an empty `backups/fact_population/` because the
Sepatin publication was its first write — there is no prior state to roll back
to. `restore` on the real store correctly returns
`failed: "no backups available"`. Real-store rollback becomes exercisable as soon
as a deliberate second publication creates a real backup; the mechanism it will
use is the one verified here.

## 5. Relationship to the automated suite

The same guarantees are pinned by `tests/test_phase2c_hardening.py` on throwaway
store roots (see the hardening audit §6), so a regression fails CI without
touching any real data. This document is the one-off drill on a clone of the
actual published store.
