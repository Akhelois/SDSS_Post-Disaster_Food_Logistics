# Phase 2P — Next Steps

Status labels used below: **CODE IMPLEMENTED**, **OFFLINE TESTED**, **REAL SOURCE
VERIFIED** (contacted a real, authoritative source and reconciled the payload),
**PRODUCTION ACTIVATED** (running against production data on a schedule).

As of this document: everything in Phase 2P is **CODE IMPLEMENTED** and **OFFLINE
TESTED**. Nothing is **REAL SOURCE VERIFIED** and nothing is **PRODUCTION ACTIVATED**.

---

## 1. What is now blocked, and on what

| Capability | Blocking condition | Label today |
|---|---|---|
| Publishing real affected households/people | no adopted impact record dataset exists in the repository | OFFLINE TESTED only |
| Publishing verified damaged buildings | no field/BNPB verification dataset is ingested | OFFLINE TESTED only |
| Publishing predicted damage as building counts | no validated building-footprint intersection or building-level calibration | **not attempted** |
| Scheduler-driven publication | impact share and damage source are unset in the production environment | deferred (unchanged from 2O) |
| Real-scale prediction aggregation | no national inference run has been executed in this workspace | OFFLINE TESTED only |

---

## 2. Ordered next steps

1. **Acquire one authoritative impact dataset per disaster event.** Required per row:
   `adm4`, `measure_kind` (`affected_households`/`affected_people`), `value`, `unit`,
   `source` ∈ `{bnpb_dibi, field_survey, verified_record}`, and the four provenance
   fields (`disaster_event_id, reporting_date, observation_period, record_id`). Feed it
   through `ImpactLedger.from_rows`; expect rejections until provenance is complete.
   → Moves rows from `impact_status = unavailable` to `available`.

2. **Acquire one independently verified building-damage dataset.** Required per row:
   `adm4`, `damaged_buildings`, `source` ∈ `VERIFIED_SOURCES`, `verified_by`,
   `observed_at`, `damage_geometry`. Feed through `VerifiedDamageLedger.from_rows`.
   → Populates `verified_damage_*` and supplies the model's `damage_count`.

3. **Run inference on real imagery, then aggregate.** Use the existing
   `pipeline/inference.py` unchanged; pass its feature output to
   `aggregate_predicted_points`. Record the `SpatialAggregate.as_report()` in the
   published sidecar so the quarantine/duplicate counts are auditable.
   → Populates `predicted_damage_count_*` in unit `prediction_points`.

4. **Add a building-level counter only after validation.** Requires a building-footprint
   layer and a measured building-level recall/precision. Until then, do **not** rename
   `prediction_points` to `buildings`, and do not derive `damage_count` from it.

5. **Operator workflow for ambiguity.** `ImpactLedger.select` returns `ambiguous` when
   several events serve a village. A selectable `event_id` must be threaded from the
   run configuration (`build_features(..., event_id=...)`) so an operator resolves it
   explicitly. → `impact_ambiguous` rows become `available`.

6. **Scheduler activation (separate go/no-go).** Only after 1–3 produce real rows and
   the publication preflight passes. Unchanged from Phase 2O: a default environment
   publishes nothing rather than inventing an affected count.

---

## 3. Invariants a future phase must not break

1. Six quantities, six columns, six provenance labels — no merging.
2. A prediction is never written into a verified or measured column.
3. Ambiguity is a status; never "latest wins".
4. Missing evidence stays empty; never `0`.
5. `CALCULATOR_VERSION` is bumped on any layout or derivation change.

## 4. Verification commands for the next phase

```bash
cd backend
python -m pytest tests/test_phase2p_evidence.py -q
python -m pytest tests/ -q
```
