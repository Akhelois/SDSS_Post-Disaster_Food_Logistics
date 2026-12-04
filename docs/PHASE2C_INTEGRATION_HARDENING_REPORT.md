# Phase 2C — Integration Hardening & Data Safety Report

Phase 2C closed the hardening gaps around the four published Sepatin records
without touching them. Structure: (A) baseline, (B) endpoint provenance fix,
(C) backup/rollback verification in isolation, (D) integrity tests, (E) full
regression.

---

## A. Baseline — the protected records

| Field | Value |
|---|---|
| File | `backend/integration_store/published/fact_population.json` |
| SHA-256 | `bfd4073ad45bc07b049ffadb251ce6afd158d34978154dbccb64441dd8e34cdb` |
| Batch | `20261126T210347-fda7df` |
| Dataset | `fact_population` |
| Rows | 4 |
| Village / code | Sepatin / `ID6403120001` |
| Years | 2020–2023 (3231.9 / 3249.8 / 3261.73 / 3279.87) |

This hash is the invariant for the whole phase: it is identical before and after
all work described below.

## B. Endpoint provenance fix

`Release.document_provenance()` hardcoded `endpoint = /v3/batch`, misattributing
the Sepatin acquisition (which used the over-vertex `/v3/population` adapter).
Fixed so `endpoint` names the actual path when uniform and is `null` for mixed
acquisitions, with `acquisition_endpoints` always listing the set used. Batch-only
callers see no change; population-only callers now get `/v3/population`;
mixed → `null`. Two regression tests pin this.

The already-published document is **not** rewritten: it is a historical record
and protected data. Its per-row `endpoint` is already correct; the document-level
field will be correct on any future deliberate publication.

Files: `backend/integration/worldpop/identity.py`; tests in
`backend/tests/test_phase2c_worldpop_population.py`.

## C. Backup & rollback — verified in isolation

A byte-for-byte clone of the real store (`SDSS_INTEGRATION_STORE`-free temp root)
was used for destructive drills. Proved:

1. Publish A → publish B → restore A yields A **byte-identical**; B preserved as
   `pre_restore_<batch>.json`.
2. Corrupt or digest-tampered backups are refused; repaired backups restore.
3. Path-escape labels (`../escape`, `..`, `.`, `a\b`, `sub/x`) are refused;
   missing labels report "not found".
4. An unrelated dataset's published file is untouched by a restore.
5. The real store re-hashed to its original digest after every drill.

Full evidence: `docs/PHASE2C_BACKUP_RESTORE_VERIFICATION.md`.

## D. Integrity tests added

`backend/tests/test_phase2c_hardening.py` (12 tests, throwaway store roots):

- Backup `.sha256` sidecar written and matching; `list_backups` hides sidecars.
- Digest mismatch / corrupt backup refused; intact backup restores with
  preserved bytes.
- Restore label safety (escape + missing) and cross-dataset isolation.
- Conflict reporting: replaced keys + `previous_batch` recorded on a batch swap;
  identical payload `skipped_duplicate` without rewrite; non-overlapping keys
  report 0 conflicts.

Conflict handling is **report-only**, not reject: blanket rejection broke
legitimate batch swaps and contradicted the one-document-per-dataset model. The
"never silently overwrite" requirement is met by always backing up and always
recording the replaced keys.

## E. Full regression

```
cd backend
python -m unittest discover -s tests -p "test_*.py"
Ran 199 tests — OK
```

| Suite | Tests |
|---|---|
| `test_phase2a` | 29 |
| `test_phase2b_c1_c2` | 54 |
| `test_phase2b_c3_c4` | 40 |
| `test_phase2b_c5_c6` | 12 |
| `test_phase2b_c8` | 20 |
| `test_phase2c_worldpop_population` | 32 |
| `test_phase2c_hardening` (new) | 12 |
| **Total** | **199** |

Fixture vs real data: all 199 are fixture/unit tests. The real-data facts
remain those of the integration/smoke reports (live `/population` + `/catalog`
calls, real published store) — this phase added no API calls.

## Files changed

**Task boundary.** This hardening task introduced exactly **one** production
code change: the endpoint provenance fix in `identity.py` (§B). The `store.py`
backup-integrity / restore-safety / conflict-reporting work below was written
**earlier the same day**, during the Sepatin integration task (store.py mtime
21:21, before this task's `identity.py` edit at 21:25). It is included here
because this task *verified* it, not because this task *wrote* it. See
`docs/PHASE2C_FINAL_RECONCILIATION.md` §3 for the full classification.

- `backend/integration/worldpop/identity.py` — **introduced by this task:**
  endpoint provenance fix + docstring.
- `backend/integration/store.py` — **pre-existing (prior task):** `.sha256`
  sidecar, integrity gate, restore label containment, conflict reporting.
- `backend/tests/test_phase2c_worldpop_population.py` — two provenance tests
  (this task).
- `backend/tests/test_phase2c_hardening.py` — new hardening suite (12 tests,
  this task).
- `docs/PHASE2C_INTEGRATION_HARDENING_AUDIT.md`,
  `docs/PHASE2C_BACKUP_RESTORE_VERIFICATION.md`,
  `docs/PHASE2C_INTEGRATION_HARDENING_REPORT.md` (this file),
  `docs/PHASE2C_FINAL_RECONCILIATION.md` (this task),
  `docs/PHASE2C_NEXT_STEPS.md` (updated).

## Protected / unchanged

`backend/output/`, `backend/model/`, model weights, frontend, scoring, C1–C6/C8
behaviour; the published store contents and schema version `2b.1`. No new API
requests, no national ingestion, no extra villages/years, no scheduler, no
service start/stop, no git staging/commit/push, no store reset. Pre-existing
uncommitted changes preserved.
