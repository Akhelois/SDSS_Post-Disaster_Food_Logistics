# Phase 2N — National SDSS End-to-End Data Integration

Implementation report. Every claim carries one of four labels:

| Label | Meaning |
|---|---|
| **CODE IMPLEMENTED** | the module exists in the repository and is importable |
| **OFFLINE TESTED** | proven by a test that ran in this phase against a temporary store; no network, no real store, no trained model |
| **LIVE SOURCE VERIFIED** | an external source was actually reached and its response checked |
| **PRODUCTION ACTIVATED** | the path is enabled in a running deployment and has written real data |

Nothing in this phase is **LIVE SOURCE VERIFIED** or **PRODUCTION ACTIVATED**
for national Dukcapil or live SADD. The scheduler stays disabled.

---

## 1. Scope

Connect the parts that already existed into one runnable national pipeline:

```
WorldPop population ─┐
Dukcapil households ─┼─► integration join (ADM4 code) ─► 17-item calculator ─┬─► fact_needs (per village, per item)
SADD needs ──────────┘                                                       └─► calculated_features.csv ─► training loader
```

Constraints honoured:

- reused Phase 2B–2M code: `store.py`, `sources.py`, `integrated.py`,
  `export_csv.py`, `validation.py`, `registry.py`, `audit.py`, `paths.py`,
  `dukcapil/*`, `inalogpal_sadd/*`, `scheduler.py`;
- one calculation engine (`services.itemized_logistics`), one DB, one CSV
  format, one join key (`ADM4_PCODE`);
- no fabricated national row, household count, population value, polygon or
  coordinate; unresolved crosswalks remain unresolved;
- model artefacts untouched; no training run.

---

## 2. Modules added or extended

| File | Status | Role |
|---|---|---|
| `backend/integration/calculator.py` | **CODE IMPLEMENTED**, 422 lines | joins published measurements, derives inputs, calls the existing 17-item calculator in batches, emits one feature row per ADM4 code with explicit nulls and provenance; `build_features`, `export_features`, `describe`, `Scenario`, `CalculationResult` |
| `backend/integration/jobs.py` | **CODE IMPLEMENTED**, 250 lines | scheduler handlers: `calculate_needs`, `export_features`, `validate_training_input`, `health_check`; deterministic derived key via `_derived_fetched_at` |
| `backend/integration/training_loader.py` | **CODE IMPLEMENTED**, 343 lines | validated CSV → arrays; rejects missing columns, unknown item columns, leakage columns, wrong units, partial item vectors, mixed label sources; never trains (`"trained": False`) |
| `backend/integration/dukcapil/national.py` | **CODE IMPLEMENTED**, 282 lines | national KK shipment reader (`Delivery`, `read_delivery`, `plan`, `national_status`) behind gate **E4** |
| `backend/integration/inalogpal_sadd/ingest.py` | **CODE IMPLEMENTED**, 185 lines | incremental, idempotent SADD payload intake (`plan`, `stage_payload`, `status`) behind gate **E1** |
| `backend/integration/scheduler.py` | **CODE IMPLEMENTED**, 437 lines | `JobSpec.depends_on/requires_authorization/authorization_gate`, handler registry, `run_job` with retries, `run_chain` with topological ordering + change detection, `default_handlers` |
| `backend/integration/sources.py` | **CODE IMPLEMENTED** | `NEEDS.row_provenance["sdss_calculator"]` — a calculated need must name `scenario_id`, `calculator_version`, `measure_kind=calculated`, `label_source ∈ {model, fallback}` |

### 2.1 Coverage contract (`calculator.build_features`)

| Rule | Enforcement |
|---|---|
| eligibility is data-driven | a code is calculated when the join resolved both a KK count and a people count for its exact code; there is no record cap and no fixed region list |
| `17` is an item dimension | `item_columns()` returns 17 `need_*` columns; a run over 41 villages produces 41 rows × 17 items |
| missing measurement → null | `_input_ledger` returns `None` and `input_status = "incomplete:<reason>"`; every item column is `None`; nothing is imputed, nothing becomes `0` |
| unit is checked, not assumed | households must carry `kk`, population `people`; otherwise `households_unit_not_kk` / `population_unit_not_people` |
| scenario is declared | `Scenario(scenario_id, disaster_type, severity_level, emergency_duration, vulnerability_idx)` is validated (`severity 1..5`, `duration > 0`, `vulnerability 0..1`) and written on every row |
| model failure is loud | a `None` or negative prediction raises `CalculationError` instead of writing a number |

### 2.2 Reproducibility contract

- `feature_table_sha256` = SHA-256 over the canonical row set (sorted rows,
  sorted keys, no clock) — **OFFLINE TESTED** identical across runs.
- CSV sidecar (`<csv>.meta.json`) records `csv_sha256`, `feature_table_sha256`,
  `calculator_version`, `model_id`, `label_source`, `scenario`, per-item units,
  join counts and the upstream batch ids.
- `fact_needs` rows for the calculator source are keyed by
  `fetched_at = calc:<CALCULATOR_VERSION>:<population batch>:<households batch>`
  — derived, never wall clock. Re-running on unchanged inputs yields the same
  keys, so `publish_union` returns `skipped_duplicate` and the union does not
  grow (**OFFLINE TESTED**). The real clock appears only in the audit line and
  the sidecar's `exported_at`.

### 2.3 Scheduler contract

| Concern | Implementation |
|---|---|
| default state | `enabled=False` on every `JobSpec`; `is_enabled()` reads `SDSS_INTEGRATION_SCHEDULER_ENABLED` and is false unless set to `1/true/yes`; `main.py` imports neither module |
| dependency order | `run_chain` topologically sorts and detects cycles |
| change detection | `skip_unchanged` compares the consumed datasets' published batch ids recorded in the previous audit line |
| failure isolation | a failed upstream marks dependents `skipped` with `upstream_failed` |
| retries | `max_retries` attempts with `retry_backoff_seconds * 2**(attempt-1)`; every attempt recorded |
| lock | `RunLock(store, f"job:{job.name}")` — keyed on job identity, so the handler's own `fact_needs` publication lock cannot deadlock with it (**OFFLINE TESTED**) |
| gated jobs | `worldpop_refresh`, `dukcapil_import`, `inalogpal_needs_refresh` register **no** handler and carry `requires_authorization` + gate id |

### 2.4 Fixes made in this phase

1. **Nested lock deadlock** — `run_job` keyed its `RunLock` on `job.dataset`
   (`fact_needs`), which the calculator handler also locks when publishing. The
   same process could never re-acquire it. Now keyed on `job:{job.name}`.
2. **`fact_needs` provenance contract test** — `test_phase2b_c1_c2` asserted
   `row_provenance` was empty. It now asserts the narrower truth: an
   `inalogpal_sadd` row is unenforced, an `sdss_calculator` row must declare
   scenario/version/measure-kind/label-source.
3. **National reader refused all-skipped shipments** — a delivery where every
   row was skipped for a stated reason (blank KK, wrong semester) raised
   `NationalIntakeError`, discarding the ledger the operator needs. It now
   returns the ledger and raises only when the shipment has no data line at all.
4. **National reader URL guard** — `"://" in str(path)` missed scheme-shaped
   Windows paths (`https:\…`). Replaced with `urlparse(...).scheme`.

---

## 3. Tests

| File | Cases | Result |
|---|---|---|
| `backend/tests/test_phase2n_pipeline.py` | 22 | **OFFLINE TESTED** — all pass |
| `backend/tests/test_phase2n_acquisition.py` | 13 | **OFFLINE TESTED** — all pass |
| full suite `python -m pytest tests -q` | see `PHASE2N_TEST_REPORT.md` | **OFFLINE TESTED** |

Every test runs against a `tempfile` `StorePaths` with an in-memory
`DesaRegistry`; `jobs._view` is patched so no handler reads the project desa
index, and no test imports a model artefact.

---

## 4. What remains blocked

| Source | Gate | Blocker | Status |
|---|---|---|---|
| National Dukcapil KK (S1/S2 per publication year, per desa) | **E4** — signed data-sharing request to Dukcapil Ditjen Dukcapil dan Pencatatan Sipil | no per-desa national release exists publicly; the interface reads an operator-saved shipment only | **CODE IMPLEMENTED / OFFLINE TESTED**, not live |
| SADD need estimate | **E1** — written authorization from BNPB / Kemensos; publisher `robots.txt` disallows automated access | payload must be exported manually from a browser session and saved | **CODE IMPLEMENTED / OFFLINE TESTED**, not live |
| WorldPop refresh | none for the adapter; acquisition is operator-run | not exercised in this phase | **CODE IMPLEMENTED** (Phase 2C/2D/2M), not re-run |

Consequence: a national run today would calculate only villages whose KK count
and population are already published (Jawa Barat / Demak coverage plus whatever
WorldPop population exists). Absent provinces stay absent — `national_status`
reports `complete_national: false` and names the missing dependency.

---

## 5. Explicitly not done

- no live API call, no probe, no network in any test;
- no change to `backend/model/` or any trained artefact; no training run;
- no scheduler enablement; no cron installation;
- no fabricated national rows, households, population, villages or polygons;
- no replacement of a production CSV;
- no `git` command.
