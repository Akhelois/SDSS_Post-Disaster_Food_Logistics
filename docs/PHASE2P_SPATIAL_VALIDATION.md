# Phase 2P — Spatial Validation of Prediction-Point Aggregation

Status: **CODE IMPLEMENTED** and **OFFLINE TESTED**. No national data was downloaded
and no satellite inference was run. The material below is derived from the code in
`backend/integration/evidence.py::aggregate_predicted_points` and from the synthetic
cases in `backend/tests/test_phase2p_evidence.py`.

---

## 1. The question this validates

> Given a set of CNN prediction features, how many of them may honestly be attributed
> to a village, and in what unit?

The answer the code enforces: **a count of unique prediction points per registered
ADM4 village**, in unit `prediction_points`. It is not a pixel count, not a polygon
count and not a building count.

---

## 2. Algorithm

```mermaid
flowchart TD
  IN["feature list"] --> P{"has properties object?"}
  P -- no --> R1["reason: not_an_object"]
  P -- yes --> K["feature_key()<br/>ADM4 + source + scene + tile + lon/lat"]
  K -- "no coords" --> R2["unattributed: no_geometry"]
  K -- "no ADM4" --> R3["unattributed: no_adm4"]
  K -- "ADM4 not registered" --> R4["unregistered (quarantined)"]
  K -- "key already seen" --> R5["duplicate_features += 1 (not counted)"]
  K -- "new, registered" --> V["villages[ADM4].events[scene] += 1"]
```

`feature_key(feature)` returns `(ADM4_PCODE, source, scene_id, tile_id, lon, lat)`
with coordinates rounded to 6 decimals. Order does not matter: the same multiset of
features yields the same aggregate.

---

## 3. Rules and their rationale

| Rule | Why it exists | Failure it prevents |
|---|---|---|
| Identity includes coordinates and scene | two distinct detected points in one scene must stay two; a repeated sJoin row must stay one | over-count when a join duplicates rows; under-count when a scene is re-emitted |
| ADM4 must be registered | attribution to a village is a claim about that village | a stray code attaching a count to a stranger village |
| No nearest-village fallback | name/nearest matching is not a validated spatial join | a point silently migrating to a parent polygon |
| Pixels are never counted | the pipeline emits scene points, not a building inventory | "10,000 damaged pixels" published as "10,000 damaged buildings" |
| Unit is fixed to `prediction_points` | the number is a count of outputs, not of physical damage | a model output read as a field observation |

---

## 4. Synthetic validation cases (all passing)

| Case | Input | Expected | Test |
|---|---|---|---|
| Duplicate collapse | same feature twice | 1 point, `duplicate_features = 1` | `SpatialAggregationTest.test_duplicate_features_count_once` |
| Quarantine | empty ADM4, unregistered ADM4, `{properties:{}}` | `unattributed = 2`, `unregistered = 1`, `villages = {}`, 3 reasons | `test_missing_and_unregistered_adm4_are_quarantined` |
| No inflation | 4 distinct points in one village | `villages[V].prediction_points = 4`, unit `prediction_points` | `test_villages_are_not_inflated_by_pixels` |
| Row wiring | 2 distinct points + 1 verified record | `predicted_damage_count_value = 2`, `verified_damage_count_value = 120` in separate columns | `PredictedNotVerifiedTest` |

---

## 5. What this does *not* validate

- **Geometric correctness of the join.** The aggregator trusts the `ADM4_PCODE`
  already on the feature; it does not re-run a spatial predicate. A feature produced by
  a wrong join would be attributed to the wrong village and this layer cannot detect it.
  *This is an accepted boundary: the join is upstream (`build_integrated`), and the
  aggregator's job is duplicate/quarantine discipline, not re-projection.*
- **Model precision/recall.** No ground truth is present. A prediction point is a
  model output regardless of whether it is correct.
- **Building-level counting.** Not implemented; see
  `PHASE2P_IMPLEMENTATION_REPORT.md` §3.
- **Real imagery.** No real inference run was executed in this phase.

---

## 6. Effect on the published table

The predicted columns can only ever say:

```
predicted_damage_count_value = <number of unique prediction points in this village>
predicted_damage_count_unit  = prediction_points
predicted_damage_measure     = damage_prediction_points
predicted_damage_count_source= predicted:sdss_cnn
```

If no prediction evidence is supplied, the cells stay `""` and the report's
`evidence.predicted_damage` is `null`. There is no path by which a point count is
written into `damage_count_value` or `verified_damage_count_value`.
