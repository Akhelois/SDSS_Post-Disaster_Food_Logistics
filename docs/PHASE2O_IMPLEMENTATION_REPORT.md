# Phase 2O — Semantic Integrity Corrections: Implementation Report

Status: **CODE IMPLEMENTED** and **OFFLINE TESTED** (`tests/test_phase2o_semantic_integrity.py`,
11 cases). No model, weights or training were touched. No production data was mutated.
No external source was contacted. Scheduler activation stays deferred.

The single rule this phase enforces: **a number is only allowed to mean what its
producer measured.** An administrative total is not an impact count; a damaged-building
figure is not a household count; a model output is not an observation; a missing value
is not a zero.

---

## 1. Defects corrected

| # | Defect (before) | Correction (after) | File |
|---|---|---|---|
| A1 | `affected_kk` was set equal to `total_households` (the Dukcapil total KK) — a disaster-impact figure was silently fabricated from an administrative count. | `affected_households = total_households × scenario.affected_share`, produced **only** from a declared share; if `affected_share <= 0` the row receives `incomplete:impact_unavailable` and null items. | `integration/calculator.py` `_input_ledger` |
| A2 | `damage_count` was set equal to `affected_kk` (household count masquerading as buildings). | `damage_count = affected_households × scenario.damage_per_affected_household`; if the rate is `<= 0` the row is `incomplete:damage_unavailable`. Never the household count. | `integration/calculator.py` `_input_ledger` |
| A3 | Rows carried no per-source provenance; a reader could not tell an administrative total from an impact assumption. | Three new column triples `affected_households_{value,unit,source}` and `damage_count_{value,unit,source}`; sources are `measured:dukcapil` / `scenario_assumption` / `unavailable`. Empty value means *no value*, never zero. | `integration/calculator.py` `STATUS_COLUMNS`, `build_features` |
| A4 | The default `Scenario` had no declared impact fields, so any default run invented impact. | `Scenario.affected_share` and `Scenario.damage_per_affected_household` default to `0.0` — explicitly "no impact figure supplied" — and are echoed in `scenario.as_dict()` and the sidecar. | `integration/calculator.py` `Scenario` |
| B1 | `itemized_logistics` inferred `affected_kk` from `damage_count`/4 when it was missing or zero, and inferred `total_population` from `affected_kk` — two fabricated inputs feeding every item. | Both guards raise `ValueError` with an explicit reason; a missing impact or population input is an upstream data gap, not a licence to infer. Callers with legitimate values (live map scoring in `main.py`) still pass them explicitly. | `services/itemized_logistics.py` `predict_itemized_logistics` |
| C1 | All `need_*` values were treated as one undifferentiated target class; a calculator/model/fallback output could be consumed as ground truth. | Explicit label taxonomy: `observed_label`, `calculated_target`, `model_prediction`, `fallback_calculation`; `classify_label` maps each row's `label_source`. The loader **refuses** a `model_prediction`/`fallback_calculation` row unless `allow_derived_labels=True`, and refuses an `observed_label` claim from a calculator CSV unconditionally. | `integration/training_loader.py` |
| C2 | The loader report implied a usable supervised set. | `data_ready_for_supervised_training` is hard `False`, with `training_blockers` naming *why* (targets are calculator/model outputs; no independent observation source is wired). `observed_label_rows` / `derived_label_rows` are reported separately. | `integration/training_loader.py` `load_features` / `validate_directory` |
| D1 | A SADD reported figure could read as an SDSS measurement — same `value`/`unit`, no measure kind. | Every SADD row carries `measure_kind = "calculator_estimate"`, plus the operator `baseline`/`estimasi` it was computed from, so an affected-population figure can never masquerade as observed. | `integration/inalogpal_sadd/export.py` `parse_export` |
| D2 | The CSV/sidecar exposed neither input units nor per-source labels. | The report carries `input_columns`, `input_units` (per input, e.g. `kk (administrative, measured)` vs `buildings (scenario_assumption)`) and `source_labels`. `CALCULATOR_VERSION` bumped to `phase2o/1`. | `integration/calculator.py` `INPUT_UNITS`, report |
| D3 | Join integrity was untested against duplication. | The ADM4 join is asserted to yield each village exactly once (no row multiplication). | `tests/test_phase2o_semantic_integrity.py` `ProvenanceAndJoinTest` |

---

## 2. The corrected input contract

```mermaid
flowchart TD
  DH["Dukcapil total KK<br/>measured:dukcapil"] --> TH["total_households<br/>feature only"]
  SC["Scenario.affected_share<br/>declared assumption"] --> AH["affected_households<br/>scenario_assumption"]
  TH --> AH
  AH --> DC["damage_count<br/>scenario_assumption"]
  DR["Scenario.damage_per_affected_household"] --> DC
  WP["WorldPop population<br/>estimate, people"] --> TP["total_population"]
  AH --> CALC["itemized model / fallback"]
  DC --> CALC
  TP --> CALC
  CALC --> NEED["need_* values<br/>model_prediction or fallback_calculation"]
  AH -. "share <= 0" .-> INC["incomplete:impact_unavailable<br/>null items"]
  DR -. "rate <= 0" .-> INC2["incomplete:damage_unavailable<br/>null items"]
```

`build_features` emits, per row:

- `input_status` = `complete` or `incomplete:<reason>` (`households_missing`,
  `population_missing`, `impact_unavailable`, `damage_unavailable`, …).
- `calculation_status` = `calculated` or absent/null.
- `affected_households_source` / `damage_count_source` = `scenario_assumption`
  (when present) or `unavailable` (when the value is empty).
- `label_source` = `model` or `fallback`, which the loader maps to
  `model_prediction` / `fallback_calculation` — never `observed_label`.

---

## 3. Backward compatibility

- **Ordering.** `STATUS_COLUMNS` grew by six columns; `training_loader.expected_schema()`
  imports `FEATURE_COLUMNS` from the calculator, so the schema moves in lockstep and no
  hard-coded column list drifts.
- **Phase 2N contracts preserved.** `input_status`, `calculation_status`, null-not-zero,
  the sidecar `feature_table_sha256`, item units and the ADM4 join are unchanged. A
  scenario that declares `affected_share` and `damage_per_affected_household` reproduces
  the Phase 2N row count; the default scenario now (correctly) reports those rows as
  `incomplete`.
- **Loader callers.** Existing structural callers pass `allow_derived_labels=True`
  (`validate_directory` already did); a supervised-training caller must not.

### 3a. Caller-side plumbing (scheduler handlers)

The scheduler must use the *same* declared-scenario rule, not an implicit default.

- `calculator.scenario_from_env()` builds the scenario from `SDSS_SCENARIO_AFFECTED_SHARE`
  and `SDSS_SCENARIO_DAMAGE_PER_HOUSEHOLD`. Absent keys mean `0.0` — "no impact figure
  supplied" — so an activated scheduler publishes nothing rather than inventing an
  affected count.
- `jobs.calculate_needs` and `jobs.export_features` now build with that scenario. Before
  this fix they used the bare default (`affected_share = 0.0`), which — after the Phase 2O
  guard — made every row `incomplete` and left `fact_needs` unpublished.
- `Scenario.as_dict()` now records every field (`disaster_type`, `severity_level`,
  `emergency_duration`, `vulnerability_idx` included), so `needs_rows` and the sidecar
  carry the complete declared assumption rather than a partial one.

---

## 4. Non-goals honoured

- No change to the model graph, weights, feature order or inference code.
- No training run, no artefact written.
- No edits under `backend/output/`, `frontend/src/`, or `backend/services/` other than
  the one semantic guard in `services/itemized_logistics.py`.
- No fabrication path introduced: every correction either *distinguishes* labels or
  *raises/blocks* when a value is unavailable.
