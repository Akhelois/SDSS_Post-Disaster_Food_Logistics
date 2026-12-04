# Phase 2O — Test Report

All results are **OFFLINE TESTED**: a temporary `StorePaths` per case, an in-memory
`DesaRegistry`, no network, no trained artefact, no project data. Python 3.10, pytest 8.3.4.

Commands run from `backend/`.

---

## 0. Whole suite (headline)

```
$ python -m pytest tests -q
365 passed in 107.24s (0:01:47)
```

## 1. `test_phase2o_semantic_integrity.py` — 11 cases

```
$ python -m pytest tests/test_phase2o_semantic_integrity.py -q
11 passed
```

| Class | Cases | What it proves |
|---|---|---|
| `AffectedNotTotalTest` | 2 | A Dukcapil total KK never becomes `affected_households`; a declared share scales it and stays labelled `scenario_assumption`. |
| `DamageNotFromHouseholdsTest` | 2 | With no declared damage rate the row is `incomplete:damage_unavailable`; a declared rate gives buildings, not a household count. |
| `SaddSeparationTest` | 1 | SADD rows keep their own `source` + `measure_kind = calculator_estimate` and cannot read as an SDSS measurement. |
| `LabelHonestyTest` | 2 | A calculated target is rejected as `observed_label`; a fallback is classified `fallback_calculation`, and the report stays `data_ready_for_supervised_training = False`. |
| `MissingIsNotZeroTest` | 2 | A missing population stays null (not `0`); the batch predictor refuses to substitute inputs. |
| `ProvenanceAndJoinTest` | 2 | CSV + sidecar keep per-column provenance and units; the ADM4 join does not duplicate a village. |

---

## 2. `test_phase2n_pipeline.py` — 22 cases

```
$ python -m pytest tests/test_phase2n_pipeline.py -q
22 passed
```

Two contract tests were updated for Phase 2O semantics (never re-pinned to a broken
behaviour):

- `ExportAndLoaderTest::test_loader_consumes_export_and_never_trains` — the loader now
  *refuses* calculator output as observations unless `allow_derived_labels=True`; the test
  asserts both the refusal and the opted-in structure check, plus
  `data_ready_for_supervised_training = False`.
- `SchedulerCase` (setup) — declares the impact scenario through
  `SDSS_SCENARIO_AFFECTED_SHARE` / `SDSS_SCENARIO_DAMAGE_PER_HOUSEHOLD`, which is what the
  handler now reads. Without a declared impact the scheduled calculator (correctly)
  publishes nothing; the fixture declares it so the chain has rows to verify.

---

## 3. Baseline manifest

One baseline manifest entry was updated in `docs/PHASE2A_BASELINE_SHA256.txt` for
`backend/services/itemized_logistics.py`: Phase 2O removed two fabricated-input fallbacks
from that file. No model, weight, notebook or remaining fallback coefficient changed —
the comment in the manifest records the reason.

`tests/test_phase2a.py::PreservationTest::test_model_and_pipeline_sources_untouched` passes
against the updated entry.

---

## 4. What the tests do NOT cover

- No live source: no WorldPop acquisition, no Dukcapil shipment, no SADD payload from the
  real service.
- No trained artefact is loaded; every item value comes from the documented arithmetic
  fallback, so `label_source = fallback` throughout.
- No supervised-label set exists; `observed_label_rows` is `0` by construction.
- The scheduler is exercised in-process with its switch it set by the test only; no cron,
  no daemon, no activation.
