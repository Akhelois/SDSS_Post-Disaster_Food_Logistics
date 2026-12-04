# Phase 2P — Real Impact and Building-Damage Evidence: Implementation Report

Status: **CODE IMPLEMENTED** and **OFFLINE TESTED**. No production activation.
No external source contacted, no national data downloaded, no scheduler activated,
no production data mutated. `pipeline/model.py` and `pipeline/inference.py` were not
modified; no weights, thresholds or inference behaviour changed. Nothing committed.

Scope of this phase: every published ADM4 row must carry **traceable provenance for
each quantity it publishes** and an **explicit measurement class**. The earlier
pipeline could only publish a quantity derived from a declared scenario share. Phase
2P adds the plumbing for real disaster-impact records and for satellite/verified
building-damage evidence, while keeping every quantity in its own column.

The whole phase rests on one rule, extended from Phase 2O:

> A number is only allowed to mean what its producer measured, and only when the
> row can prove who produced it.

---

## 1. What was added

| # | Component | File | State |
|---|---|---|---|
| A | Evidence class vocabulary, provenance contracts, spatial prediction-point aggregation | `backend/integration/evidence.py` | CODE IMPLEMENTED / OFFLINE TESTED |
| B | `ImpactLedger` (adopted per-village impact) and `VerifiedDamageLedger` (independently verified building damage) | `backend/integration/impact.py` | CODE IMPLEMENTED / OFFLINE TESTED |
| C | Calculator wiring: scenario share **or** adopted impact; verified damage **or** scenario rate as the model input; predicted point counts recorded as outputs | `backend/integration/calculator.py` | CODE IMPLEMENTED / OFFLINE TESTED |
| D | 20-case evidence test suite | `backend/tests/test_phase2p_evidence.py` | OFFLINE TESTED |

### 1.1 Evidence classes (`evidence.py`)

```python
EVIDENCE_IMPACT    = "affected_impact"      # adopted per-village impact record
EVIDENCE_PREDICTED = "predicted_damage"     # CNN output
EVIDENCE_VERIFIED  = "verified_damage"      # independent observer
EVIDENCE_SCENARIO  = "scenario_assumption"  # declared share, not a measurement
```

A row's class is **derived from its `measure_kind` and its `source` token**, never
from a free-text label. A source token is not allowed to claim a class by spelling it:

- `PREDICTED_SOURCES = {"sdss_cnn"}`
- `VERIFIED_SOURCES = {"field_survey", "bnpb_dibi", "verified_record"}`
- `IMPACT_SOURCES   = {"bnpb_dibi", "field_survey", "verified_record"}`

`evidence_class(row)` raises `EvidenceError` for any unsupported combination — a
`field_survey` row declaring `predicted_damage`, a `sdss_cnn` row declaring
`verified_damage`, or an unclassified `measure_kind` with a free-text class.

Provenance contracts are enforced field by field (`provenance_problems`):

| Class | Required fields |
|---|---|
| Predicted damage | `event_id, imagery_id, imagery_acquired_at, tile_id, model_id, model_version, inference_at, threshold` |
| Verified damage | `verified_by, observed_at, damage_geometry` |
| Impact | `disaster_event_id, reporting_date, observation_period, record_id` |

A missing provenance field is a rejection, never a default.

### 1.2 Spatial aggregation of prediction points (`evidence.py`)

`aggregate_predicted_points(features, registry)` counts **prediction points per
registered ADM4 village**:

- the identity of a point is `(ADM4_PCODE, source, scene_id, tile_id, lon, lat)` —
  a repeated sJoin row or re-emitted scene collapses to **one count**;
- a point with no coordinates, no `ADM4_PCODE`, or an unregistered `ADM4_PCODE` is
  **quarantined** (`unattributed` / `unregistered`), never assigned to a parent village;
- the measurement stays `PREDICTED_MEASURE = "damage_prediction_points"`, unit
  `prediction_points` — **not** damaged buildings, **not** damaged pixels.

`SpatialAggregate.as_report()` reports every drop reason, so a reader can tell
"no points counted" from "points rejected".

### 1.3 Impact and verified-damage ledgers (`impact.py`)

`ImpactLedger.from_rows(rows, registry)` rejects a row at construction time when it
does not classify as `affected_impact`, does not carry the four impact provenance
fields, carries a measure outside `{affected_households, affected_people}`, carries a
unit that does not match the measure, or names an unregistered village.

`ImpactLedger.select(adm4, measure, event_id=None)` returns exactly one of:

| status | meaning |
|---|---|
| `available` | one adopted value, with `source`, `record_id`, `event_id`, `reporting_date`, `observation_period` |
| `unavailable` | no record, or a record with no observed value |
| `ambiguous` | two events serve the village and no event was selected, **or** records for one event disagree |

Ambiguity is a **status, not a resolution**: nothing is adopted and no "latest wins".

`VerifiedDamageLedger` applies the same discipline to independently verified damaged
buildings (`damaged_buildings`, unit `buildings`); a prediction can never enter it.

### 1.4 Calculator wiring (`calculator.py`)

`_input_ledger` now returns a five-tuple `(inputs, status, notes, resolution,
damage_count)`, where `resolution` is an `ImpactResolution`:

```python
ImpactResolution(status, households, people, source,
                 event_id, record_id, damage_source, notes)
```

Precedence, per village:

1. **Impact** — an adopted `ImpactLedger` record wins over a declared share. If the
   ledger reports `ambiguous`, the row is `incomplete:impact_ambiguous` even when a
   share is declared. A declared `scenario.affected_share` is used only when no record
   exists at all.
2. **Damage input for the model** — `VerifiedDamageLedger` value if adopted; otherwise
   `affected_households × scenario.damage_per_affected_household`. A CNN prediction is
   never an input.
3. **Predicted damage** — an output column only, recorded after calculation.

`CALCULATOR_VERSION` is bumped `phase2o/1` → `phase2p/1` because the row layout changed.

New columns (all appended after the Phase 2O triples, so existing indices are stable):

| Column | Meaning | Values |
|---|---|---|
| `impact_status` | impact adoption outcome | `available`, `scenario`, `ambiguous`, `unavailable` |
| `impact_event_id` / `impact_record_id` | provenance of the adopted record | text or empty |
| `affected_population_value/_unit/_source` | people actually affected | value + `people` + `measured:disaster_impact` / `scenario_assumption` / `unavailable` |
| `predicted_damage_count_value/_unit/_source` | CNN prediction points | count + `prediction_points` + `predicted:sdss_cnn` |
| `predicted_damage_measure` | declared measure | `damage_prediction_points` |
| `verified_damage_count_value/_unit/_source` | verified damaged buildings | count + `buildings` + `verified:independent` |

`affected_households_source` and `damage_count_source` are no longer hard-coded
`scenario_assumption`: they now carry the actual provenance of the value.

`build_features(..., impact=, verified_damage=, predicted_damage=, event_id=)` accepts
the evidence. `predicted_damage` may be raw features or a pre-aggregated
`SpatialAggregate`. `export_features` forwards the same arguments and writes the extra
report keys.

---

## 2. The evidenced input contract

```mermaid
flowchart TD
  IMP["ImpactLedger.select()<br/>adopted per-village record"] --> AH["affected_households<br/>measured:disaster_impact"]
  IMP --> AP["affected_population<br/>measured:disaster_impact"]
  SH["Scenario.affected_share<br/>declared"] -. "no record" .-> AH
  SH -. "no record" .-> AP
  VDM["VerifiedDamageLedger.select()<br/>independent record"] --> DC["damage_count<br/>verified:independent"]
  RATE["Scenario.damage_per_affected_household"] -. "no record" .-> DC
  AH --> MODEL["itemized model / fallback"]
  DC --> MODEL
  POP["WorldPop population<br/>estimate"] --> MODEL
  MODEL --> NEED["need_*"]
  PTS["CNN prediction points<br/>aggregate_predicted_points"] --> PDC["predicted_damage_count<br/>predicted:sdss_cnn"]
  PDC -. "never an input" .-> MODEL
  IMP -. "ambiguous" .-> INC["incomplete:impact_ambiguous<br/>null items"]
```

The six quantities stay in six columns, with six provenance labels, end to end:

| Quantity | Column | Unit | Never substituted by |
|---|---|---|---|
| Dukcapil total households | `households_value` | kk | — |
| Dukcapil total population (WorldPop estimate) | `population_value` | people | — |
| Affected households | `affected_households_value` | kk | total households |
| Affected people | `affected_population_value` | people | population estimate |
| Damaged buildings | `damage_count_value` / `verified_damage_count_value` | buildings | household count |
| Predicted damage points | `predicted_damage_count_value` | prediction_points | damaged buildings |

---

## 3. Documented limitation

**No validated building-level counting exists yet.** The CNN pipeline produces
segmentation over 256×256×8 tiles and the published artefact is a per-scene point set;
converting that to "N damaged buildings" requires a validated building-footprint
intersection and a calibrated building-level recall, neither of which is available in
the repository. Phase 2P therefore preserves the **point/geometry measurement**
(`damage_prediction_points`) and refuses to print it as a building count. A future
phase may add building-level counting only after that validation exists.

`documented, deliberate`: the predicted column and the verified column can both be
empty; that is the honest state, not a defect.

---

## 4. Reproduction

```bash
cd backend
python -m pytest tests/test_phase2p_evidence.py -q   # 20 passed
python -m pytest tests/ -q                           # full suite
```

See `PHASE2P_TEST_REPORT.md` for exact counts and `PHASE2P_EVIDENCE_SCHEMA.md` for the
row/field contract, `PHASE2P_SPATIAL_VALIDATION.md` for aggregation behaviour and
`PHASE2P_NEXT_STEPS.md` for what is still blocked.
