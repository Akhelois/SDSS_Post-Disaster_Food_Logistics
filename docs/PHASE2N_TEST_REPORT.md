# Phase 2N — Test Report

All results are **OFFLINE TESTED**: a temporary `StorePaths` per case, an
in-memory `DesaRegistry`, no network, no trained artefact, no project data.
Python 3.10, pytest 8.3.4.

Command: `cd backend && python -m pytest tests -q`

---

## 1. Whole suite

```
354 passed in 95.35s
```

| File | Cases | Focus |
|---|---|---|
| `test_phase2a.py` | 29 | store, lock, audit, CLI baseline |
| `test_phase2b_c1_c2.py` | 54 | numeric contract, WorldPop row provenance, publication behaviour |
| `test_phase2b_c3_c4.py` | 41 | unit, geo level, period rules |
| `test_phase2b_c5_c6.py` | 12 | staging/publish isolation |
| `test_phase2b_c8.py` | 20 | audit and inventory |
| `test_phase2c_hardening.py` | 12 | adapter hardening |
| `test_phase2c_worldpop_population.py` | 32 | over-vertex desa, Sepatin geometry (read-only) |
| `test_phase2d_worldpop_fallback.py` | 22 | census fallback, per-year coverage |
| `test_phase2i_b1_population_fallback.py` | 21 | fallback remediation |
| `test_phase2i_b2_ledger.py` | 24 | persistent status ledger |
| `test_phase2i_b3_publication.py` | 26 | publication integrity, read-back, restore |
| `test_phase2m_fallback.py` | 12 | fallback idempotency |
| `test_phase2m_publication.py` | 14 | union publication regression |
| `test_phase2n_pipeline.py` | **22** | new — calculator, CSV, loader, chain |
| `test_phase2n_acquisition.py` | **13** | new — gated acquisition interfaces |

Phase 2c, 2d, 2i and 2m all pass unchanged. The only pre-existing test edited
is one assertion in `test_phase2b_c1_c2.py` (see §4).

---

## 2. `test_phase2n_pipeline.py` — 22 cases

Fixture: 41 synthetic villages (Sepatin `ID6403120001` + 10 per province across
Aceh, Jawa Timur, Kalimantan Timur, Papua), realistic WorldPop document and
row provenance, Dukcapil KK rows. The calculator runs its documented fallback
(no artefact loaded in the test process), which makes every number repeatable.

### 2.1 Dynamic coverage

| Case | Proves |
|---|---|
| `test_forty_one_villages_calculate_in_one_run` | 41 selected, 41 calculated, 0 incomplete, `item_count == 17`, all items non-null and `>= 0` |
| `test_item_dimension_is_seventeen_not_a_record_cap` | 17 item columns, `> 17` records — no 17-record cap |
| `test_region_filter_narrows_without_fabricating` | `region_prefixes=["ID35"]` returns exactly the 10 Jawa Timur villages; nothing else is invented |
| `test_every_row_carries_provenance` | every row names `calculator_version`, `scenario_id=default`, `model_id`, and `label_source ∈ {model, fallback}` |

### 2.2 Missing input

| Case | Proves |
|---|---|
| `test_village_without_households_is_not_calculated` | `calculation_status=not_calculated`, `input_status` contains `households_missing`, all 17 items `None`, population preserved, `calculated == 40` |
| `test_village_without_population_is_not_calculated` | same with `population_missing` |
| `test_zero_households_is_rejected_as_not_positive` | a valid village still calculates (guards the positivity rule from regressing the normal path) |

### 2.3 Export and loader

| Case | Proves |
|---|---|
| `test_export_is_byte_reproducible` | identical CSV bytes, identical `csv_sha256` and `feature_table_sha256` across two runs; hash matches SHA-256 of the file |
| `test_sidecar_declares_units_and_schema` | `need_beras_kg→kg`, `need_matras_pcs→pcs`, `item_count == 17`, counts match |
| `test_loader_consumes_export_and_never_trains` | 40 usable rows, features `[households_value, population_value]`, the incomplete row dropped with reason `not_calculated`, `trained == False`, matrix is 40×2 |
| `test_loader_rejects_missing_units` | deleting the sidecar makes the CSV an illegal training input |

### 2.4 Scheduler chain

| Case | Proves |
|---|---|
| `test_handlers_are_registered_only_for_derived_jobs` | exactly `{health_check, calculate_needs, export_features, validate_training_input}` |
| `test_job_lock_is_keyed_on_job_identity` | the calculator publishes 697 `fact_needs` rows (41×17) through its own lock inside the job lock — no deadlock |
| `test_rerun_is_idempotent` | same `fetched_at_key`, second publication `skipped_duplicate`, row count unchanged |
| `test_chain_runs_in_dependency_order` | requested as `[validate, calculate, export]`, executed `calculate → export → validate`; CSV exists |
| `test_failed_upstream_stops_downstream` | failing `calculate_needs` → `failed`; `export_features` → `skipped`; `ok == False` |
| `test_retries_are_recorded_per_attempt` | attempts `[failed, failed, success]` and the handler's recovered details are kept |
| `test_successful_chain_is_audited` | an audit line with `source == scheduler:calculate_needs` exists after a real run |
| `test_dry_run_records_blockers` | with the switch off: `dry_run` + `scheduler_disabled` + `job_disabled` |

### 2.5 Identity and Sepatin

| Case | Proves |
|---|---|
| `test_unregistered_code_is_rejected_by_validation` | `ID9999012001` is refused with `admin_code: … not in the desa registry` — never matched by name |
| `test_sepatin_calculates_from_its_own_measurements` | Sepatin joins on its own code, `desa == "Sepatin"`, population 1000.0, KK 200, `calculated` |
| `test_fact_needs_rows_are_keyed_per_item` | 17 rows, 17 distinct `(admin_code, category_code, source, fetched_at)`, `measure_kind=calculated`, `unit=calc_unit` |

---

## 3. `test_phase2n_acquisition.py` — 13 cases

### 3.1 National Dukcapil (gate E4)

| Case | Proves |
|---|---|
| `test_codes_are_matched_by_boundary_code_only` | 10-digit `bps_kode_desa_kelurahan` → `ID…`, values kept as KK, `authorization_gate == E4` |
| `test_unmatched_code_is_ledgered_not_dropped_silently` | `ID9999012001` lands in `unmatched` with its value intact |
| `test_blank_kk_is_skipped_never_zero` | blank cell → skip reason `blank jumlah_kepala_keluarga`; no `0` row |
| `test_row_from_another_semester_is_not_relabelled` | a 2023-S1 row in a 2024-S2 delivery is skipped, not relabelled |
| `test_url_delivery_is_refused` | `https:` path raises before any filesystem access |
| `test_plan_reports_duplicates_and_missing_files` | duplicate semester detected, missing file listed, `ready == False` |
| `test_status_never_claims_complete_national_coverage` | `complete_national == False`, gate E4, reason names the missing dependency |

### 3.2 SADD (gate E1)

| Case | Proves |
|---|---|
| `test_automated_fetch_is_refused_by_policy` | a URL raises `ManualExportRequired`; `POLICY.automated_fetch == False` |
| `test_plan_recognises_re_delivery_by_sha256` | first plan `ready`; after ingest the same payload is `duplicate`, `new == []` |
| `test_stage_payload_builds_fact_needs_rows_without_publishing` | 1 row staged, gate E1 in provenance, nothing published |
| `test_null_horizon_is_data_not_zero` | `need_7d: null` → no row, skip reason `need_7d is null` |
| `test_scheduler_declares_gated_jobs_without_handlers` | the three acquired jobs have no handler; two carry a gate |
| `test_status_reports_gate_and_never_claims_automation` | gate E1, `requires_authorization`, `automated_fetch == False` |

---

## 4. Defects found and fixed by these tests

| # | Defect | Test that caught it | Fix |
|---|---|---|---|
| 1 | `run_job` locked `job.dataset`, so `calculate_needs` deadlocked against its own `fact_needs` publication lock (same process, `O_EXCL`) | `test_job_lock_is_keyed_on_job_identity` | lock key `job:<name>` |
| 2 | `test_phase2b_c1_c2` pinned "no `fact_needs` row provenance", which Phase 2N legitimately changes | full-suite run | assertion narrowed to per-source truth |
| 3 | `read_delivery` raised on an all-skipped shipment, discarding the operator ledger | `test_blank_kk_is_skipped_never_zero`, `test_row_from_another_semester_is_not_relabelled` | returns the ledger; raises only when no data line exists |
| 4 | URL guard `"://" in str(path)` missed `https:\…` on Windows | `test_url_delivery_is_refused` | `urlparse(...).scheme` check |

---

## 5. Limits of this evidence

- The calculator path ran with `label_source == "fallback"`. That proves the
  join → derive → publish → export → load plumbing, **not** model numerics. A
  model-quality claim needs an authorized run against the real artefact and is
  out of scope here.
- 41 villages are synthetic. Sepatin's *code* is real; its measurements in these
  tests are fixtures. The read-only Sepatin geometry test in
  `test_phase2c_worldpop_population.py` is real-file and unchanged.
- No national Dukcapil or SADD payload was read. Their tests use hand-written
  fixtures shaped like the documented layouts.
- Nothing here exercises the real integration store, the API, or the frontend.
