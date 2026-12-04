# Phase 2P — Evidence Schema

Status: **CODE IMPLEMENTED** and **OFFLINE TESTED**. This document is the field-level
contract for the three evidence types and for the calculator columns that consume them.

---

## 1. Vocabulary (single source: `backend/integration/evidence.py`)

| Constant | Value | Meaning |
|---|---|---|
| `EVIDENCE_IMPACT` | `affected_impact` | a per-village observation of disaster impact |
| `EVIDENCE_PREDICTED` | `predicted_damage` | CNN output |
| `EVIDENCE_VERIFIED` | `verified_damage` | established by an independent observer |
| `EVIDENCE_SCENARIO` | `scenario_assumption` | an operator's declared assumption |
| `KIND_PREDICTED` / `KIND_VERIFIED` | `predicted_damage` / `verified_damage` | legal `measure_kind` values |
| `KIND_AFFECTED` | `affected_impact` | legal `evidence_class` for impact rows |
| `PREDICTED_MEASURE` | `damage_prediction_points` | the only per-village damage measure the CNN can defend |
| `PREDICTED_UNIT` | `prediction_points` | its unit |

Class is derived from `measure_kind` + `source`; it is never read from free text.

---

## 2. Source tokens

| Token | May carry |
|---|---|
| `sdss_cnn` | `predicted_damage` only |
| `field_survey` | `verified_damage`, `affected_impact` |
| `bnpb_dibi` | `verified_damage`, `affected_impact` |
| `verified_record` | `verified_damage`, `affected_impact` |

`evidence_class()` raises `EvidenceError` for any token/class pair outside this table.

---

## 3. Row contracts

### 3.1 Impact row (→ `ImpactLedger`)

| Field | Required | Rule |
|---|---|---|
| `adm4` | yes | registered village code (uppercased) |
| `measure_kind` | yes | `affected_households` or `affected_people` |
| `evidence_class` | yes | `affected_impact` |
| `value` | yes (may be `null` = "recorded, no observation") | non-negative number |
| `unit` | no (derived) | `kk` for households, `people` for people; a mismatched unit is rejected |
| `source` | yes | one of `IMPACT_SOURCES` |
| `disaster_event_id` | yes | provenance |
| `reporting_date` | yes | provenance |
| `observation_period` | yes | provenance |
| `record_id` | yes | provenance |

### 3.2 Verified-damage row (→ `VerifiedDamageLedger`)

| Field | Required | Rule |
|---|---|---|
| `adm4` | yes | registered village code |
| `measure_kind` | yes | `verified_damage` |
| `damaged_buildings` | yes (may be `null`) | non-negative number |
| `unit` | no | defaults to / must be `buildings` |
| `source` | yes | one of `VERIFIED_SOURCES` |
| `verified_by` | yes | independent observer |
| `observed_at` | yes | inspection time |
| `damage_geometry` | yes | geometry or geometry reference |
| `event_id` | no (used for selection) | event identity |

`verified_by` and `observed_at` cannot be produced by the CNN; their presence is what
separates a verification from a prediction.

### 3.3 Predicted-damage point (→ `aggregate_predicted_points`)

| Field (in `properties`) | Required | Rule |
|---|---|---|
| `ADM4_PCODE` | yes | must be a registered village or the point is quarantined |
| `source` | yes | `sdss_cnn` |
| `scene_id` / `tile_id` | yes | identity of the model run/tile |
| `event_date`, `processed_at` | reported | carried into the per-event block |
| `geometry.coordinates` (or `lon`/`lat`) | yes | a point without coordinates is unattributed |

Provenance the pipeline attaches per event block: `event_id`, `tile_id`,
`prediction_points`, `imagery_acquired_at`, `inference_at`, `source`, `model_id`,
`model_version`, `threshold`.

---

## 4. Calculator columns (schema `phase2p/1`)

Row layout: `IDENTITY_COLUMNS` (6) + `STATUS_COLUMNS` (34) + `need_*` (17).

### 4.1 Identity (unchanged from 2O)

`admin_code, granularity, desa, kecamatan, kabupaten, provinsi`

### 4.2 Phase 2O status columns (unchanged)

`input_status, calculation_status, label_source, scenario_id, calculator_version,
model_id, population_year, households_period, households_semester, population_value,
population_unit, population_source, households_value, households_unit,
households_source, affected_households_value, affected_households_unit,
affected_households_source, damage_count_value, damage_count_unit, damage_count_source`

### 4.3 Phase 2P evidence columns (new)

| Column | Type | Emptiness rule | Provenance values |
|---|---|---|---|
| `impact_status` | enum | never empty | `available`, `scenario`, `ambiguous`, `unavailable` |
| `impact_event_id` | text | empty when not adopted | adopted record's event |
| `impact_record_id` | text | empty when not adopted | adopted record's id |
| `affected_population_value` | number/empty | empty means *no value* | — |
| `affected_population_unit` | `people` | fixed | — |
| `affected_population_source` | enum | fixed | `measured:disaster_impact`, `scenario_assumption`, `unavailable` |
| `predicted_damage_count_value` | integer/empty | empty means *no counted points* | — |
| `predicted_damage_count_unit` | `prediction_points` | fixed | — |
| `predicted_damage_count_source` | enum | fixed | `predicted:sdss_cnn`, `unavailable` |
| `predicted_damage_measure` | `damage_prediction_points` | fixed | — |
| `verified_damage_count_value` | number/empty | empty means *no verified record* | — |
| `verified_damage_count_unit` | `buildings` | fixed | — |
| `verified_damage_count_source` | enum | fixed | `verified:independent`, `unavailable` |

### 4.4 Source-label enumeration

| Label | Written when |
|---|---|
| `measured:dukcapil` | the Dukcapil administrative total (feature only) |
| `measured:disaster_impact` | an adopted impact record supplied the value |
| `scenario_assumption` | a declared share/rate supplied the value |
| `predicted:sdss_cnn` | the CNN prediction aggregate supplied the value |
| `verified:independent` | an independently verified record supplied the value |
| `unavailable` | no value; the cell is empty |

---

## 5. Report / sidecar contract (`build_features`, `export_features`)

New or changed keys in `result.report` and in the `.meta.json` sidecar:

| Key | Value |
|---|---|
| `calculator_version` | `phase2p/1` |
| `selected_event` | operator-selected event id, or `""` |
| `impact_ambiguous` | count of rows blocked by ambiguity |
| `source_labels` | the six-label map above |
| `evidence.impact_rows` | rows supplied to `ImpactLedger` |
| `evidence.verified_damage_rows` | rows supplied to `VerifiedDamageLedger` |
| `evidence.predicted_damage` | `SpatialAggregate.as_report()` or `null` when not supplied |

`evidence.predicted_damage = null` means *no prediction evidence was supplied*; an
object with `villages = 0` means *supplied but nothing was counted*. A reader must not
conflate the two.

---

## 6. Invariants (asserted in tests)

1. A prediction source never carries `verified_damage`; a verification source never
   carries `predicted_damage`.
2. A row missing any provenance field for its class is rejected at construction.
3. `affected_households` / `affected_population` are never read from the
   administrative total or the population estimate.
4. `damage_count` is never read from the household count.
5. `predicted_damage_count` is never used as a model input.
6. Two events for one village with no selection → `ambiguous`, empty value.
7. Duplicate prediction features count once; unregistered/missing ADM4 are quarantined.
8. Missing evidence leaves the cell empty; it never becomes `0`.
