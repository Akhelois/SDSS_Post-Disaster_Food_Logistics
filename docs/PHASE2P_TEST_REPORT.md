# Phase 2P — Test Report

All results are **OFFLINE TESTED**: a temporary `StorePaths` per case, an in-memory
`DesaRegistry`, no network, no trained artefact, no project data, no real imagery.
Python 3.10, pytest 8.3.4. Commands run from `backend/`.

---

## 0. Whole suite (headline)

```
$ python -m pytest tests/ -q
385 passed in 106.06s (0:01:46)
```

Phase 2O baseline was 365 passed; Phase 2P adds 20 cases and breaks none.

---

## 1. `test_phase2p_evidence.py` — 20 cases

```
$ python -m pytest tests/test_phase2p_evidence.py -q
20 passed in 1.67s
```

| Class | Cases | What it proves |
|---|---|---|
| `SourceTokensCannotLieTest` | 3 | A prediction source cannot claim `verified_damage`; a verification source cannot claim `predicted_damage`; a free-text class is rejected. |
| `ProvenanceGateTest` | 2 | An impact row without `observation_period` and a verified row without `verified_by` are rejected, not defaulted. |
| `AdoptedImpactTest` | 2 | An adopted impact record overrides a declared share and is labelled `measured:disaster_impact`; without a damage source the row is `incomplete:damage_unavailable`. |
| `AffectedPeopleTest` | 2 | Affected people come from an `affected_people` record, never the 1000-person population estimate; a missing people record leaves the column empty. |
| `AmbiguityTest` | 3 | Two events with no selection → `impact_status = ambiguous`, empty value, `incomplete:impact_ambiguous`; an operator `event_id` resolves one event; disagreeing records for one event are ambiguous. |
| `PredictedNotVerifiedTest` | 2 | Predicted points and verified buildings stay in separate columns with separate sources; the model consumes the verified count, not the prediction. |
| `SpatialAggregationTest` | 3 | Duplicates count once; missing/unregistered ADM4 (and a properties-less feature) are quarantined with reasons; distinct points are not inflated and the unit stays `prediction_points`. |
| `NoSubstitutionTest` | 2 | A default run leaves every evidence column empty (not `0`); a scenario share derives people from population × share but stays `scenario_assumption`. |
| `ReportProvenanceTest` | 1 | The report carries `phase2p/1`, the evidence row counts, the prediction report, and the new source labels. |

---

## 2. Phase 2O regression

```
$ python -m pytest tests/test_phase2o_semantic_integrity.py -q
11 passed in 1.68s
```

Unchanged: the Phase 2O semantics (total ≠ affected, households ≠ damage, missing ≠
zero, SADD separation, label honesty, no duplicate join) still hold after the
`_input_ledger` signature change to a five-tuple and the `CALCULATOR_VERSION` bump.

---

## 3. What was exercised vs. what was not

| Exercised | Not exercised |
|---|---|
| Impact adoption precedence, ambiguity, operator selection | Real BNPB/InaRISK/BIG impact records (none ingested) |
| Verified-damage adoption and provenance rejection | Real field surveys (none supplied) |
| Prediction-point dedupe and quarantine on synthetic points | Real satellite inference (`pipeline/inference.py` not run) |
| Calculator column layout and report schema | National-scale run over all 81,912 villages |
| Export sidecar key set (via `export_features` path in 2O/2N tests) | Scheduler activation (still deferred) |

No test reads project data, starts the application, imports the CNN weights, or touches
the network.
