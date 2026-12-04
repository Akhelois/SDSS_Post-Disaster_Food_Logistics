# Phase 2C — Final Reconciliation

Purpose: resolve the apparent contradiction between the Phase 2C hardening report
(which says the only code change was the provenance fix) and its changed-files
section (which also lists `backend/integration/store.py` with backup, integrity,
restore and conflict changes). Everything below was established from the working
tree, file modification times, in-code feature presence, and the reports — no
staging, commit, reset, or destructive action was performed.

Date: 2026-11-26. Scope: read-only reconciliation + protected-data verification.

---

## 1. The reconciliation, in one statement

They describe two **different tasks on the same day**, and the reports conflate
them:

- The **`store.py` hardening** (`.sha256` sidecar, integrity gate, restore-label
  containment, conflict reporting) was written **during the Sepatin integration
  work** (store.py mtime **2026-11-26 21:21**), i.e. *before* this latest
  hardening audit task. It is part of the *prior* implementation phase.
- The **provenance fix** is the **only code change introduced by this latest
  hardening task** (identity.py mtime **2026-11-26 21:25**, after store.py; the
  provenance test file mtime **21:18**, the new hardening test file **21:29**,
  the report docs **21:30–21:31**).

So the headline claim ("only code change = provenance fix") is correct **for the
latest task**, and the changed-files list is also correct — but the report does
not *say* that `store.py` is prior-task work. Read together they look
contradictory. The `(from prior work in this phase)` parenthetical buried in
`PHASE2C_INTEGRATION_HARDENING_REPORT.md` §"Files changed" is the only
disambiguator, and it is too weak. Fix applied: §2.1 of the hardening report now
states the task boundary explicitly.

The **audit** (`PHASE2C_INTEGRATION_HARDENING_AUDIT.md` §2) is already precise:
"the only code change is a backward-compatible provenance fix." It describes
store.py behaviour in §1/§3–§5 as *existing invariants under audit*, not as new
edits. That is accurate.

---

## 2. Timeline (from file mtimes, +07:00)

| Time | Artifact | Indicates |
|---|---|---|
| 2026-11-26 21:03:47 | `published/fact_population.json` | the single publication (store write) |
| 2026-11-26 21:16:08 | `worldpop/population.py` | `/population` adapter (Sepatin chunked path) finalized |
| 2026-11-26 21:21:21 | `integration/store.py` | **prior-task** store hardening (sidecar/integrity/restore/conflict) |
| 2026-11-26 21:25:19 | `worldpop/identity.py` | **this-task** provenance fix |
| 2026-11-26 21:18:03 | `tests/test_phase2c_worldpop_population.py` | adapter + provenance tests |
| 2026-11-26 21:29:51 | `tests/test_phase2c_hardening.py` | hardening suite (12 tests) |
| 2026-11-26 21:30:58 | `docs/PHASE2C_INTEGRATION_HARDENING_AUDIT.md` | audit doc |
| 2026-11-26 21:30:58 | `docs/PHASE2C_BACKUP_RESTORE_VERIFICATION.md` | verification doc |
| 2026-11-26 21:31:10 | `docs/PHASE2C_INTEGRATION_HARDENING_REPORT.md` | report doc |
| 2026-11-26 21:31:22 | `docs/PHASE2C_NEXT_STEPS.md` | next-steps doc |

Note: mtime of `identity.py` (21:25) is **after** `store.py` (21:21), which is
consistent with the provenance fix landing in the latest task and store.py
predating it.

---

## 3. Change classification

### 3.1 Changes introduced in THIS latest hardening task

| File | Change | Evidence |
|---|---|---|
| `backend/integration/worldpop/identity.py` | `Release.document_provenance(*, acquisition_endpoints=...)`: `endpoint` = the actual path when uniform, `null` when mixed; adds `acquisition_endpoints` (sorted/deduped). | grep shows `acquisition_endpoints` param + `BATCH_ENDPOINT`/`ENDPOINT` aliases; mtime 21:25 |
| `backend/tests/test_phase2c_worldpop_population.py` | two provenance regression tests (mixed→`null`, population-only→`/v3/population`) | mtime 21:18, newer than identity baseline |
| `backend/tests/test_phase2c_hardening.py` | new suite, 12 tests | mtime 21:29 |
| `docs/PHASE2C_INTEGRATION_HARDENING_AUDIT.md` | new | mtime 21:30 |
| `docs/PHASE2C_BACKUP_RESTORE_VERIFICATION.md` | new | mtime 21:30 |
| `docs/PHASE2C_INTEGRATION_HARDENING_REPORT.md` | new | mtime 21:31 |
| `docs/PHASE2C_NEXT_STEPS.md` | updated | mtime 21:31 |

### 3.2 Changes that EXISTED BEFORE this task (prior Sepatin-integration work)

| File | Feature (present in code now) |
|---|---|
| `backend/integration/store.py` | `_backup_document` writes `.sha256` sidecar; `_backup_integrity` refuses mismatched/corrupt backups; `restore` rejects path-escape labels (`/`, `\`, `.`, `..`) and backs up current as `pre_restore_<batch>`; `_conflicting_keys` + `replaced_conflicts`/`conflicting_keys` in the audit record; `skipped_duplicate` short-circuit; atomic `_atomic_write`. |
| `backend/integration/worldpop/population.py` | `/v3/population` over-vertex adapter, disjoint-part chunking (`plan_part_chunks`), `combine` (disjoint-only sum, missing→None). |
| `backend/integration/worldpop/{client,planner,ingest,runner,boundary}.py` | batch client, deterministic packing, completion index, executor, runner. |

### 3.3 Changes missing from the reports

- **None material.** The edits named in the ceremony ("run `git status --porcelain`") were not staged or committed — the entire `backend/integration/` tree is **untracked** (0 files under it in `HEAD`; `git ls-tree` returns nothing). So there is no commit-level diff to compare; the reconciliation above relies on mtimes + in-code feature presence. This itself is worth noting: the reports' "Files changed" is a hand-written list, not a `git diff`.

---

## 4. Verdict on report accuracy

| Report | Accuracy | Fix |
|---|---|---|
| `PHASE2C_INTEGRATION_HARDENING_AUDIT.md` §2 | **Accurate** — "only code change is the provenance fix"; store.py described as existing behaviour. | none |
| `PHASE2C_INTEGRATION_HARDENING_REPORT.md` header/footer | **Partly accurate** — headline is true for this task, but the changed-files list lacks a task-boundary statement; `store.py` reads as a new edit. | §2.1 added to say store.py is prior work |
| `PHASE2C_NEXT_STEPS.md` | **Accurate in outcome**, imprecise in spring — lists hardening as "complete" without stating which parts pre-date this task. | none (status is correct) |

No discrepancy that invalidates the work; it is a reporting-clarity defect, not a
data or behaviour defect.

---

## 5. Protected production data — read-only verification

Verified now, from disk, with no writes:

| Check | Expected | Observed | Result |
|---|---|---|---|
| File | `backend/integration_store/published/fact_population.json` | present | ✅ |
| SHA-256 | `bfd4073ad45bc07b049ffadb251ce6afd158d34978154dbccb64441dd8e34cdb` | `bfd4073a…8e34cdb` | ✅ exact match |
| Batch | `20261126T210347-fda7df` | `20261126T210347-fda7df` | ✅ |
| Records | exactly 4 | 4 | ✅ |
| Village | `ID6403120001` | all 4 rows `ID6403120001` | ✅ |
| Years | 2020–2023 | 2020, 2021, 2022, 2023 | ✅ |
| Values | — | 3231.9 / 3249.8 / 3261.73 / 3279.87 | recorded |
| Row provenance | required `{release, retrieved_at_utc, endpoint, response_sha256, geometry_sha256, boundary_vintage, population_status}` | all present | ✅ |
| Doc provenance | `source, dataset_version, license, citation_doi, …` | present; **document `endpoint` still reads `/v3/batch`** (pre-fix historical record, per-row `endpoint` = `/v3/population`) | known, documented |
| Backup dir | `backups/fact_population/` | **empty** (first publication; nothing to back up) | recorded |
| Audit log | `audit/sync_run.jsonl` | 2 lines: 1 `success` (this batch, 4 rows) + 1 `failed` restore probe `"no backups available"` | ✅ |

Store integrity after this reconciliation: `published/fact_population.json`
re-hashed at the end of this session — **still `bfd4073a…8e34cdb`**. No store
write occurred. `integration_store.worldpop/` (completion index) does **not**
exist — the Sepatin rows were never staged into the C3 completion index, only
into `staging/fact_population/20261126T210347-fda7df/`.

No discrepancy. STOP condition not triggered.

---

## 6. Current data coverage

- **Population (`fact_population`):** 1 desa (`ID6403120001`, Sepatin, Kalimantan
  Timur `ID64`), 4 rows, years 2020–2023, `source=worldpop`, unit `people`,
  `population_status=estimated`, derivation `disjoint-part-chunks` (2 chunks:
  48,513 + 20,311 vertices). Document `endpoint` stale (=`/v3/batch`).
- **Registry:** `registry/desa_index.json` holds the full national desa index —
  **81,912 records**, 34 provinces, source `IDN_Final_WGS84.parquet`
  (229,919,410 bytes).
- **Not present:** KK / household (`dukcapil`), SADD (`inalogpal_sadd`) — both
  `REQUIRES AUTHORIZATION`, manual-export only. No crosswalk from BPS↔Kemendagri
  for the blocked provinces.
