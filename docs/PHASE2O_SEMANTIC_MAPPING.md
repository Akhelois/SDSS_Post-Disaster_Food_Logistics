# Phase 2O — Semantic Mapping

Every quantity in the integration pipeline belongs to exactly one class. The class
decides whether a value may be *displayed as a fact*, *used as a feature*, *used as a
label*, or *trained on*. This table is the authoritative mapping; code constants live in
`integration/calculator.py` (`SOURCE_*`, `INPUT_UNITS`) and
`integration/training_loader.py` (`LABEL_KINDS`).

---

## 1. Value classes

| Class | Meaning | Is it a fact? | Feature? | Label? | Trainable label? |
|---|---|---|---|---|---|
| `measured:dukcapil` | Count from an official Dukcapil publication | **Yes** | Yes | No | No |
| `estimate:worldpop` | Modeled population from WorldPop (people) | Estimate | Yes | No | No |
| `scenario_assumption` | Disaster-impact figure declared by an operator (`affected_households`, `damage_count`) | No — declared | Yes | No | No |
| `unavailable` | Value absent (empty cell, never zero) | No | No | No | No |
| `model_prediction` | Item value produced by the trained model | No | No | Yes | **No** |
| `fallback_calculation` | Item value produced by documented arithmetic (no artefact / model error) | No | No | Yes | **No** |
| `calculator_estimate` | SADD reported need figure (external service) | No — external calc | No | No (external) | No |
| `observed_label` | Independent ground-truth observation (aid actually needed/delivered) | **Yes** | No | Yes | **Yes** |
| `calculated_target` | Target class of a calculated CSV row not matching the above | No | No | Yes | **No** |

Only `observed_label` may back a supervised fit. **No current producer emits it**, so the
loader reports `data_ready_for_supervised_training = False`.

---

## 2. Calculator feature-table columns

| Column | Class | Unit | Source of the number |
|---|---|---|---|
| `admin_code`, `granularity`, `desa`, `kecamatan`, `kabupaten`, `provinsi` | identity | — | registry join |
| `input_status` | metadata | — | `complete` / `incomplete:<reason>` |
| `calculation_status` | metadata | — | `calculated` when items are present |
| `label_source` | metadata | — | `model` / `fallback` → loader label class |
| `scenario_id` | metadata | — | declared scenario |
| `calculator_version` | metadata | — | `phase2o/1` |
| `model_id` | metadata | — | artefact id |
| `population_year` | metadata | — | WorldPop year |
| `households_period`, `households_semester` | metadata | — | Dukcapil period |
| `population_value` | `estimate:worldpop` | people | WorldPop |
| `population_unit` | metadata | — | `people` |
| `population_source` | metadata | — | `worldpop` |
| `households_value` | `measured:dukcapil` | kk | Dukcapil |
| `households_unit` | metadata | — | `kk` |
| `households_source` | metadata | — | `dukcapil` |
| `affected_households_value` | `scenario_assumption` | kk | `total_households × scenario.affected_share` |
| `affected_households_unit` | metadata | — | `kk` |
| `affected_households_source` | metadata | — | `scenario_assumption` or `unavailable` |
| `damage_count_value` | `scenario_assumption` | buildings | `affected_households × scenario.damage_per_affected_household` |
| `damage_count_unit` | metadata | — | `buildings` |
| `damage_count_source` | metadata | — | `scenario_assumption` or `unavailable` |
| `need_<item>` (17 columns) | `model_prediction` or `fallback_calculation` | per item (`CALC_ITEM_UNITS`) | itemized model or documented arithmetic |

Numeric model features (`NUMERIC_FEATURES` in `training_loader`):
`total_households`, `affected_households`, `damage_count`, `disaster_type_encoded`,
`severity_level`, `emergency_duration`, `vulnerability_idx`. The three impact figures are
*features* here, never labels.

---

## 3. SADD `fact_needs` rows

| Field | Class / meaning |
|---|---|
| `value` + `unit = calc_unit` | SADD `calculator_estimate` — external service output, **not** an SDSS measurement |
| `measure_kind = "calculator_estimate"` | Explicit tag proving the above |
| `baseline` | Operator-typed affected population the estimate was computed from — **not** an observed count |
| `estimasi` | SADD's own pre-horizon estimate — kept for comparison, not used as input |
| `horizon`, `horizon_days` | Which need window; `need_event` has no fixed day count (`None`) |
| `source = "inalogpal_sadd"`, `source_payload_sha256` | Provenance / idempotency key |
| `fetched_at` | Retrieval time — required; no row is provable without it |
| `category_code`, `category_label`, `child_label` | Category identity |
| `disaster_type` | `"unspecified"` when the payload carried an empty `bencana` list |

A `null` horizon in the payload is **skipped** (recorded in `rows_skipped`), never
interpolated to zero.

---

## 4. Dukcapil ingest columns

| Field | Class | Unit |
|---|---|---|
| `value` | `measured:dukcapil` | kk |
| `unit` | metadata | `kk` |
| `status` = `matched` / `unmatched` / `ambiguous` | metadata | join outcome; ambiguous rows are never published as facts |
| `adm4` (`ID` + 10-digit code) | identity | — |

Dukcapil supplies **only** the administrative household total. It is never an impact
estimate and never a damaged-building count.

---

## 5. Class boundary rules (enforced, not advisory)

1. `affected_households` **never** equals `total_households` unless `affected_share == 1.0`
   was explicitly declared — and even then it is labelled `scenario_assumption`.
2. `damage_count` **never** equals `affected_households`; it is `affected × rate`.
3. `need_*` values are **never** `observed_label`; they are model/fallback/calculated.
4. A missing input produces `incomplete:<reason>` and null items — **never** `0`.
5. SADD estimates are **never** merged into SDSS `need_*` as if they were the same
   measurement; they live in `fact_needs` with a distinct `source` and `measure_kind`.
