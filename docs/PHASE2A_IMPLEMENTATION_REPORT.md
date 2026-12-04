# Phase 2a — Data Integration Foundation (Implementation Report)

Status: **complete**. Phase 2a is additive: it builds an isolated integration
side-store next to the application, inspects the existing storage without
touching it, and prepares the scheduler without executing anything. No model,
no dataset, no application route and no Phase 2a code path wrote to the
application's output files. Three files under `backend/output/` did change
during the Phase 2a window — not by Phase 2a code, but by the pre-existing
live application scheduler that was already running (§13).

Verification date: 2026-11-24. Repository HEAD at start and end: `3b5525c5`
(branch `main`).

---

## 1. Existing storage architecture (as found, unchanged)

There is no database management system in this project (Phase 1 finding D1,
`docs/PHASE1_DATABASE_AUDIT.md` §1). Persistence is a set of flat files that a
running FastAPI process reads and writes:

| Surface | Files | Producer | Role |
|---|---|---|---|
| `backend/output/` | `sdss_result.geojson` (~5.7 MB), `processed_events.json`, `processed_scenes.json`, `worldpop_cache.json`, `building_cache.json`, `new_event.flag` | `main.py` background scheduler + API handlers | served to the dashboard; the de-facto "database" of the app |
| `backend/data/` | `batas_desa/IDN_Final_WGS84.parquet` (81,912 desa), shapefile set, `sdss_indonesia_final.*`, `augmented_logistics_dataset.csv` | static / hand-managed | geographic and training reference data |
| `backend/model/` | `model_sdss.h5` (193 MB), `model_logistics.h5`, `model_logistics_hgb.pkl`, `model_logistics_rf.pkl` (2.4 GB), checkpoints, notebooks | training notebooks | ML artifacts, never touched by integration |

Evidence is produced by code, not prose: `python -m integration.cli inventory`
(`backend/integration/inspect.py`) walks these trees read-only and reports size,
mtime, SHA-256 and JSON/GeoJSON shape. The `test_inventory_is_read_only` test
asserts the inventory leaves every mtime and hash identical before and after.

## 2. Storage strategy — and why it is not a migration

**Decision: additive side-store, no new database, no in-place migration.**

* The application keeps reading its existing files exactly as before. Nothing
  in `backend/main.py`, `backend/services/`, or `backend/output/` was edited by
  Phase 2a code. (A *separate*, already-running application process appends to
  `backend/output/`; see §13. That is live application state, not Phase 2a
  output.)
* The integration layer writes only its own tree, `backend/integration_store/`
  (overridable with `SDSS_INTEGRATION_STORE`). `StorePaths.at()` refuses any
  root inside `backend/output` or `backend/model` (`ProtectedPathError`), and
  that refusal is tested.
* The store layout mirrors the Phase 1 proposal
  (`docs/PHASE1_INTEGRATION_ARCHITECTURE.md` §5) table-for-table, but as
  versioned JSON documents instead of SQL rows:

```
backend/integration_store/
  registry/desa_index.json          cached read-only index of batas_desa
  staging/<dataset>/<batch_id>/     isolated landing area, never served
  published/<dataset>.json          last validated dataset (atomic replace)
  backups/<dataset>/<batch_id>.json prior published documents
  audit/sync_run.jsonl              append-only, one line per attempt
  state/provenance.json             last accepted batch per dataset
  state/locks/<dataset>.lock        duplicate-run prevention
```

Why files and not SQLite for Phase 2a: the reader of these documents today is
the integration layer itself (validation, provenance, publish) and there is no
*concurrent* writer. The requirements that actually force a database —
multi-writer transactions, cross-table joins, indexed queries over millions of
rows — appear only when the datasets are populated at desa level and joined to
the ML pipeline. That is a Phase 2b decision, and it should be taken with real
row counts in hand, not guessed. The physical format is isolated behind
`IntegrationStore`, so a later SQLite/Postgres move is a rewrite of one module
that keeps the same public methods.

## 3. Database necessity evaluation

| Requirement | Needs a DBMS? | How Phase 2a satisfies it without one |
|---|---|---|
| Version + provenance per dataset | no | `meta.format_version`, `meta.provenance`, `meta.payload_sha256` in every published document |
| Stage, validate, then publish | no | `staging/<dataset>/<batch_id>/` + `publish_batch` precondition on a clean `ValidationResult` |
| Atomic publish, never a partial file | no | same-directory temp file + `fsync` + `os.replace` |
| Preserve last good on failure | no | the published file is only replaced after validation succeeds; previous version copied to `backups/` first |
| Rollback | no | `restore(dataset, label)` re-publishes a backup and re-backs-up the displaced document |
| Audit trail | no | append-only, `fsync`-ed JSONL `audit/sync_run.jsonl` |
| Duplicate suppression | no | canonical payload hash (order- and formatting-independent) + per-dataset `RunLock` |
| Query/join at scale | **yes, eventually** | deferred to Phase 2b with measured row counts |

Conclusion: Phase 2a requirements do not justify a database. No SQLite file,
no server, no schema was created. This follows the instruction to propose with
technical evidence and stop.

## 4. Components delivered

All new, all under `backend/integration/` (2,051 lines) plus tests in `backend/tests/`.

| Module | Lines | Responsibility |
|---|---|---|
| `__init__.py` | 30 | package doc, `__all__`, `__version__ = "2a.0"`; no side effects on import |
| `paths.py` | 150 | `StorePaths` layout, `Asia/Jakarta` clock (fixed +07:00 fallback), `PROTECTED_TREES` guard, `ProtectedPathError` |
| `registry.py` | 203 | read-only `DesaRegistry` from `batas_desa` parquet/shapefile, cached under the store |
| `validation.py` | 271 | `normalize_admin_code` (`ID` + digits), level inference (`adm1..adm4`), geography checks against the registry, typed field checks, primary-key duplicate detection, `ValidationResult` |
| `sources.py` | 192 | `DatasetSpec` contracts for `fact_population`, `fact_households`, `fact_needs`; provenance contract; `SOURCE_ACCESS` (verified / requires authorization) |
| `store.py` | 382 | `IntegrationStore`: `stage_rows`, `validate_batch`, `publish_batch`, `restore`, `clear_staging`; canonical hash; atomic write |
| `audit.py` | 226 | `SyncRun` record, fsync-ed JSONL `AuditLog`, `RunLock` with TTL and stale-lock breach logging, `new_batch_id` |
| `scheduler.py` | 190 | declared schedule (4 jobs, `Asia/Jakarta` cron), disabled-by-default kill switch, dry-run-only `run_job` |
| `inspect.py` | 172 | read-only inventory of `output/`, `data/`, `model/` and model fingerprints |
| `cli.py` | 235 | operator CLI: `init`, `inventory`, `list-datasets`, `stage`, `validate`, `publish`, `backups`, `restore`, `audit`, `schedule` |

Dataset contracts (deliberately narrow, one quantity per table):

* `fact_population` — PK `(admin_code, source, year)`, `source ∈ {worldpop, dukcapil, sadd_reference}`, unit `people`. WorldPop estimates and Dukcapil counts stay separate rows; they are never merged.
* `fact_households` — PK `(admin_code, period, semester, source)`, `source = dukcapil`, unit `kk`. A KK count is not a population count and cannot carry people.
* `fact_needs` — PK `(admin_code, disaster_type, category_code, source, fetched_at)`, `source = inalogpal_sadd`. A requirement estimate, never warehouse inventory and never confirmed assistance.

## 5. Validation and staging workflow

```mermaid
stateDiagram-v2
  [*] --> Staged: stage_rows (isolated batch dir)
  Staged --> Rejected: any row error / provenance gap
  Staged --> Published: validate_batch clean + publish_batch
  Rejected --> [*]: audit=rejected, published file untouched
  Published --> [*]: audit=success, previous batch backed up
  Published --> Restored: restore(dataset, label)
```

Per-row checks applied in `validate_rows`: administrative code normalizes to
`ID` + digits at a declared level; the code exists in the desa registry (exact
for `adm4`, prefix match for coarser levels); required text fields present;
integers/numbers typed and range-checked; enumerations enforced; unit matches
the dataset contract; primary key unique inside the batch. Failures become
`RowError`s with row index and field; the batch is not publishable while any
remain.

## 6. Provenance and version tracking

Every published document carries:

```
meta.format_version     "2a.1"
meta.dataset            e.g. fact_households
meta.batch_id           sortable Jakarta timestamp + suffix
meta.source             normalized source string
meta.provenance         dataset_version, importer, source_url, file_hash, unit, note
meta.payload_sha256     canonical content hash
meta.published_at       ISO-8601 with +07:00
meta.rows               accepted row count
```

`check_provenance` requires `source`, `dataset_version` and `importer`, and
validates enumerated sources. A batch without provenance is refused with an
audit line, never silently published. Identical content re-published is
detected by canonical hash and recorded as `skipped_duplicate`.

## 7. Backup and recovery

* Before every swap, the currently published document is written to
  `backups/<dataset>/<previous_batch_id>.json` (atomic write).
* `restore(dataset)` re-publishes the newest backup; `restore(dataset, label)`
  picks a specific one. The displaced document is itself backed up as
  `pre_restore_<batch>.json`, so a restore is reversible.
* A restore without any backup reports `failed` in the audit log rather than
  raising.
* Restore is verified end to end in the CLI smoke run and in
  `test_backup_and_restore`.

## 8. Scheduler preparation and activation status

**Status: DISABLED. Nothing executes. No job runs at application startup.**

`backend/integration/scheduler.py` declares the Phase 1 job set —
`worldpop_refresh` (monthly 02:00), `dukcapil_import` (manual), `inalogpal_needs_refresh`
(event-triggered, authorization-gated E1), `health_check` (daily 06:00) — all
in `Asia/Jakarta`, with retry/backoff and authorization metadata in the data
model.

* global kill switch: `SDSS_INTEGRATION_SCHEDULER_ENABLED` (unset = off);
* `job_enabled()` additionally requires `JobSpec.enabled`, which is `False`
  for every declared job;
* `run_job()` forces a dry run in Phase 2a and only appends a `dry_run` audit
  line — a test asserts that even with the kill switch set to `1`, no
  execution occurs;
* the package is not imported by `backend/main.py`; a test reads `main.py`
  and asserts the string `integration` is absent;
* no third-party scheduler dependency was added. A later phase can wire
  APScheduler or cron against `schedules()` + `run_job()` without redesign.

## 9. External integration limits

* The integration layer makes no network request. A test replaces
  `socket.socket.connect` and `socket.create_connection` with raising guards
  around a full import, a scheduler run and an inventory, and expects zero
  calls.
* Source access status is data, not assumption: WorldPop `VERIFIED`;
  Dukcapil, InaLogPal SADD and any SADD reference `REQUIRES AUTHORIZATION`.
  A spec existing does not imply the source is available.
* Credentials are not read, stored or logged anywhere in the new code.
* No model is imported, no training or inference path is reachable from any
  module in the package; `tensorflow`, `keras` and `requests` imports are
  banned by test.

## 10. Test results

Runner: `python -m unittest` from `backend/` (pytest also works).

```
cd backend && python -m unittest discover -s tests -p 'test_phase2a.py' -v
Ran 29 tests in 14.86s
OK
```

29 tests, 0 failures, covering the Phase 2a acceptance requirements:

| Area | Tests |
|---|---|
| Existing storage inspected read-only | `inventory_is_read_only`, `phase1_findings_are_observable`, `store_may_not_live_in_protected_trees` |
| Validation | valid/invalid/missing/geo/normalization/cross-level-granularity (6) |
| Provenance and version | persisted, never publishes without it, unit conflation refused (3) |
| Publication safety | duplicate skip, failed import preserves last good, no partial files, failed swap keeps previous, backup+restore, restore-without-backup (6) |
| Audit and locking | success+failure recorded, duplicate run refused by lock (2) |
| Scheduler | disabled by default, timezone-aware declarations, dry-run only, kill switch cannot execute, app does not import it (5) |
| No external access | network guard (1) |
| CLI | single JSON document per command, clean batch ids (1) |
| Preservation | baseline hashes of model/pipeline/Phase 1 docs unchanged; no application-module imports (2) |

End-to-end CLI smoke verified as well (temp store): `init` → `stage` → publish
rejected on invalid rows → clean batch published → identical batch
`skipped_duplicate` → `backups` shows prior batch → `restore` returns the
previous document and preserves the displaced one.

## 11. ML preservation

`docs/PHASE2A_BASELINE_SHA256.txt` records SHA-256 for 47 artifacts: model
weights, checkpoints, notebooks, `backend/pipeline/`, `backend/services/`,
`backend/config.py`, `backend/main.py` and the six Phase 1 documents.

```
sha256sum -c <(grep -v '^#' docs/PHASE2A_BASELINE_SHA256.txt)
47 OK, 0 mismatches
```

No training run, no inference run, no weight rewrite occurred.

## 12. Known limitations and recommended next step

Known limitations (intentional for Phase 2a):

1. **File-based store, single writer.** Fine for staged batches; not suitable
   for concurrent imports or desa-level volume. Revisit in Phase 2b.
2. **Full-document publication.** Each publish rewrites the whole dataset
   document. Acceptable at current sizes; partitioning belongs to a later
   phase.
3. **Scheduler is declaration only.** No executor, no retries in practice, no
   sync-status endpoint.
4. **Desa-level registry lookups are exact for `adm4` and prefix-scanned for
   coarser levels.** `check_geography` walks `registry.codes()` for `adm1..adm3`;
   correct but O(n) per row. Cache a prefix set if coarse-level batches grow.
5. **Sources remain authorization-gated.** Only WorldPop is verified; the
   other three cannot be fetched until written access exists.
6. **No API surface.** Nothing in `backend/main.py` exposes the side-store yet,
   by design.

Recommended next phase (2b), in dependency order: obtain written authorization
for at least one additional source; load a real WorldPop extract through the
validated staging path to measure true row counts at `adm4`; decide the
physical store (keep JSON or move to a single-file SQLite) *with those counts*;
then expose a read-only sync-status endpoint. Do not begin until authorized.

## 13. Runtime output files — incident reconciliation

This section was added during the post-implementation incident investigation
to correct an earlier overstatement that every existing output file was
unmodified. It corrects the record; it does not describe any change to Phase 2a
code, and the Phase 2a baseline hash manifest
(`docs/PHASE2A_BASELINE_SHA256.txt`) was **not** altered.

**What actually happened.**

1. The live application (`uvicorn main:app`, `backend/`) was already running
   before the first Phase 2a file was created. The process started at
   12:41:15 and its FastAPI background scheduler runs
   `check_nasa_wildfires` / `scan_disaster_area_nasa` and the BMKG / PetaBencana
   checks on its own interval.
2. The first Phase 2a file (`backend/integration/__init__.py`) was created at
   14:07:37 — after that process was up.
3. Three files under `backend/output/` changed during the Phase 2a window,
   timestamps 15:21:41–15:24:35, all produced by that application scheduler:
   `new_event.flag`, `processed_events.json` (the set of already-handled event
   ids) and `sdss_result.geojson` (feature geometry/properties). No Phase 2a
   module imports the application, starts it, or writes to `backend/output/`;
   a test asserts `main.py` does not reference `integration`, and the
   integration package maintains no write path into `backend/output/`.

**Geojson change is additive.** Comparing the worktree against `HEAD`, every
original feature in `sdss_result.geojson` is still present (0 removed); the
running scheduler **appended** 241 new features (e.g. the `bmkg_*` /
`nasa_*_scan` pairs written at 15:24). Original features were preserved.

**Pre-existing NASA FIRMS coordinate-deduplication defect (out of scope).**
While reconciling, an existing bug surfaced in
`backend/scheduler/runner.py::write_event_to_geojson`: the dedup test compares
raw coordinates with a 0.05° threshold, but `check_nasa_wildfires`
(`backend/services/nasa_earthdata.py`) derives `event_id` from coordinates
rounded to 2 decimals — so distinct one-decimal points collapse to the same
`nasa_firms_<lat>_<lon>_<date>` id. The result is repeated NASA FIRMS features
near identical locations (≈313 duplicated `scene_id` groups; one coordinate
rounded to 2 dp appears 715 times). This predates Phase 2a, lives in the
application scheduler, and is **outside Phase 2a scope; it remains
unresolved.** It is recorded here as a finding only.

**Why the baseline manifest does not cover these files.** `backend/output/` is
live application state, not a Phase 2a artifact. The 47 protected hashes in
`docs/PHASE2A_BASELINE_SHA256.txt` deliberately cover model weights,
checkpoints, notebooks, `backend/pipeline/`, `backend/services/`,
`backend/config.py`, `backend/main.py` and the six Phase 1 documents — things
that must be byte-stable. Output files are expected to change while the app
runs and must **not** be treated as immutable Phase 2a artifacts. Adding them
to the manifest would make it fail on every scheduler tick, so they are
excluded by design.

**.gitignore ownership.** The working tree's `.gitignore` contains additions
beyond the single Phase 2a rule `backend/integration_store/`. Their authorship
could not be established from Git history or process evidence, so they were
**preserved, not removed**; see the reconciliation report for the line-level
breakdown and the decision still pending with the user.

---

## Appendix — files added in Phase 2a

```
backend/integration/__init__.py      backend/tests/fixtures.py
backend/integration/paths.py         backend/tests/test_phase2a.py
backend/integration/registry.py      docs/PHASE2A_BASELINE_SHA256.txt
backend/integration/validation.py    docs/PHASE2A_IMPLEMENTATION_REPORT.md
backend/integration/sources.py
backend/integration/store.py
backend/integration/audit.py
backend/integration/scheduler.py
backend/integration/inspect.py
backend/integration/cli.py
```

Modified: `.gitignore` (Phase 2a appended the rule `backend/integration_store/`;
the file also carries additional rules of unestablished ownership — see §13).

Deleted: none. No Phase 2a code changed any application, data or model file.
Runtime state under `backend/output/` changed by the pre-existing live
application scheduler (§13) and is not a Phase 2a artifact.
