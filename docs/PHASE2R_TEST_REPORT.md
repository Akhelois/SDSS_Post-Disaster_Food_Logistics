# Phase 2R — Test Report

All results are **OFFLINE TESTED**: synthetic xBD-shaped fixtures in a temporary directory,
an in-memory `DesaRegistry`, and a stubbed `predict_tile_mask`. No model artefact is loaded,
no archive imagery is read, no network, no project data, no writes outside the temporary
directory. Python 3.10, pytest 8.3.4. Commands run from `backend/`.

The real-archive execution is reported in `PHASE2R_IMPLEMENTATION_REPORT.md` §4 and
`PHASE2R_SPATIAL_VALIDATION.md`.

---

## 0. Headline

```
$ python -m pytest tests -q
401 passed in 104.52s
```

Phase 2Q baseline was 392 passed; Phase 2R adds 9 cases, keeps the 2Q pilot suite, and
breaks none. Full suite executed from `backend/` (a bare root-level `pytest` would collect
non-test `scratch/` scripts under the wrong CWD).

```
$ python -m pytest tests/test_phase2r_georeferencing.py tests/test_phase2q_pilot.py -q
16 passed in 1.71s
```

---

## 1. `test_phase2r_georeferencing.py` — 9 cases

Fixtures: xBD-shaped tiles whose label `features.xy` (pixel WKT) and `features.lng_lat`
(geographic WKT) are paired by `uid`, with a known affine used as ground truth. One village
polygon, one out-of-polygon probe.

| Test | Promise it pins |
|---|---|
| `test_fit_recovers_authoritative_full_chip_affine` | `fit_chip_geotransform` recovers the ground-truth affine coefficients from paired vertices within `places=9`. |
| `test_pixel_conversion_at_corners_and_centre` | `pixel_to_lonlat` reproduces the true geo coordinates at all four chip corners and the centre. |
| `test_footprint_envelope_is_not_the_chip_extent` | The annotation envelope and the true chip extent differ per element — the envelope cannot substitute for the chip frame (regression guard on the 2Q bug). |
| `test_missing_chip_coordinates_quarantine` | A label with no `xy`↔`lng_lat` pairs → `fit_chip_geotransform` returns `None`; the tile is quarantined with `no_chip_geotransform`; inference is not spent on it. |
| `test_degenerate_and_collinear_annotations_rejected` | Fewer than 3 pairs, or collinear/single-point designs (rank < 3), return `None` rather than a bogus transform. |
| `test_point_coordinate_uses_full_chip_affine` | `points_to_features` emits coordinates computed from the full-chip affine, not the envelope. |
| `test_village_assignment_after_georeferencing_correction` | Corrected coordinates assign to the expected village; a probe outside all polygons is quarantined. |
| `test_independent_spatial_join_is_consistent` | `validate_spatial_join` reports `consistent: true` and 0 mismatches on a clean run. |
| `test_independent_join_flags_outside_point` | The independent join flags a point placed outside every polygon (`retained_outside_any_village` / `consistent: false`). |

Tolerances: `assertAlmostEqual(..., places=9)` for recovered coefficients and extents;
`test_footprint_envelope_is_not_the_chip_extent` compares per-element rather than via a
single aggregate so a coincidental area match cannot mask a shifted envelope.

---

## 2. `test_phase2q_pilot.py` — 7 cases (retained)

Unchanged from Phase 2Q; still green under the 2R mapping. Pins provenance on every point,
reference-vs-prediction separation, footprint support as a separate measurement,
quarantine-not-count, no-store/no-output writes, and artefact confinement.

---

## 3. Regression scope

The 2Q suite's tile-quarantine test previously asserted the reason `no_tile_extent`; the 2R
suite pins `no_chip_geotransform` for the new path. Every existing test outside these two
files is untouched and green (401 total).
