# Phase 2Q — Test Report

All results are **OFFLINE TESTED**: synthetic xBD-shaped fixtures in a temporary
directory, an in-memory `DesaRegistry`, and a stubbed `predict_tile_mask`. No model
artefact is loaded, no imagery from the archive is read, no network, no project data,
no writes outside the temporary directory. Python 3.10, pytest 8.3.4. Commands run
from `backend/`.

The real-archive execution of the same driver is reported separately in
`PHASE2Q_REAL_DATA_PILOT.md`.

---

## 0. Whole suite (headline)

```
$ python -m pytest tests/ -q
392 passed in 109.73s (0:01:49)
```

Phase 2P baseline was 385 passed; Phase 2Q adds 7 cases and breaks none.

---

## 1. `test_phase2q_pilot.py` — 7 cases

```
$ python -m pytest tests/test_phase2q_pilot.py -q
7 passed in 1.22s
```

Fixtures: two xBD-shaped tiles (`images/`, `labels/`) whose label files carry a
`lng_lat` WKT footprint and a metadata block (`capture_date`, `catalog_id`,
`sensor`, `gsd`); one ADM4 village polygon around tile A; tile B deliberately placed
outside every village polygon. Region-of-interest inference is stubbed by returning a
mask with named 16-px cells set to 1.0.

| Test | Promise it pins |
|---|---|
| `test_point_carries_provenance_and_stays_predicted_damage` | Every emitted point carries `event_id`, `tile_id`, `imagery_id`, `imagery_acquired_at`, `inference_at`, `model_id`, `model_version`, `threshold`, `ADM4_PCODE`; the evidence class is `predicted_damage` with measure `damage_prediction_points`; the serialised evidence block never contains the string `verified_damage`. |
| `test_reference_annotation_is_a_separate_measurement` | The xBD label is reported as `measure_kind: verified_damage` in its own `reference` block; its footprint totals do not appear inside `prediction_evidence`; `compare_reference` matches a probe placed on a damaged-footprint centroid and reports distance `0.0`. |
| `test_footprint_support_reported_separately` | A point inside a damaged footprint counts in `points_inside_footprint` / `points_inside_damaged_footprint` and nowhere in the evidence block — the comparison is not a damage count. |
| `test_unattributable_point_is_quarantined_not_counted` | A point outside every village polygon is quarantined with `quarantine_reason = outside_any_village_polygon`, is absent from `points`, and does not inflate `unique_features`. |
| `test_tile_without_extent_is_quarantined_with_reason` | A tile whose label carries no parseable footprint is recorded `status: quarantined`, `reason: no_tile_extent`, and **no inference is spent on it** (the stub is never called). |
| `test_run_writes_nothing_to_store_or_output` | Running `run_pilot` leaves `backend/output/` byte-identical (file list before == after); nothing is written to the integration store. |
| `test_write_artifacts_confined_to_out_dir` | `write_artifacts` creates exactly `points.geojson`, `quarantined_points.geojson`, `pilot_report.json` under `out_dir`; the GeoJSON is a CRS84 `FeatureCollection`; the report excludes the raw `points`/`quarantined_points` arrays and records its own path. |

---

## 2. Regression scope

The pilot driver imports `integration.evidence.aggregate_predicted_points` unchanged;
the per-row provenance evidence added to `integration/evidence.py` is additive. The
full-suite run above (392 passed) is the regression proof for both.

---

## 3. What these tests do **not** prove

- That the CNN's mask is correct on real imagery — that is a modelling question, not
  a plumbing one, and is reported in `PHASE2Q_REAL_DATA_PILOT.md` only as counts.
- That any predicted point corresponds to a real damaged building. No test in this
  repository may assert that; the reference block is a separate measurement.
- Anything about village assignment on the real boundary layer — synthetic fixtures
  share one WGS84 polygon; the real association run is reported separately.
