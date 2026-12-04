# Phase 2N — Next Steps

State at the end of this phase: the calculator → CSV → loader chain is
**CODE IMPLEMENTED** and **OFFLINE TESTED**; the two gated acquisition
interfaces are **CODE IMPLEMENTED** and **OFFLINE TESTED**; nothing is
**LIVE SOURCE VERIFIED** beyond Phase 2M's WorldPop work, and nothing is
**PRODUCTION ACTIVATED**.

---

## 1. Operator sequence for a real national run

```mermaid
sequenceDiagram
  participant Op as Operator
  participant Acq as Acquisition (manual)
  participant Store as integration store
  participant Sched as scheduler (opt-in)
  Op->>Acq: WorldPop run (Phase 2M CLI)
  Acq->>Store: publish_union fact_population
  Op->>Acq: authorized Dukcapil S1/S2 shipment (gate E4)
  Acq->>Store: stage → validate → publish_union fact_households
  Op->>Sched: SDSS_INTEGRATION_SCHEDULER_ENABLED=1, job enabled
  Sched->>Store: calculate_needs → fact_needs (source=sdss_calculator)
  Sched->>Store: export_features → calculated_features.csv + .meta.json
  Sched->>Store: validate_training_input (report only)
```

Each step is separately authorized. Step 2 and 3 cannot be automated.

---

## 2. Blocking dependencies (not solvable by code)

| # | Dependency | Owner | What unblocks it | Gate |
|---|---|---|---|---|
| A1 | National Dukcapil KK per desa, S1 and S2 per publication year | Dukcapil Ditjen Kependudukan dan Pencatatan Sipil | signed data-sharing request; the release must carry the 10-digit BPS desa code, `satuan = KEPALA KELUARGA`, `tahun`, `semester`, `jumlah_kepala_keluarga` | **E4** |
| A2 | SADD need estimate payload | Kemensos RI / InaLogPal | written BNPB/Kemensos authorization **and** a manual browser export (`robots.txt` and `Content-Signal` forbid automated access) | **E1** |
| A3 | Region crosswalk for codes the national shipment uses but the boundary file lacks | boundary-file maintainer | a newer `IDN_Final_WGS84` vintage or an operator-approved code mapping; **never** name matching | — |
| A4 | Training corpus | thesis supervisor + authorized run | enough `calculated` rows with a stable `label_source` before any retrain | — |

Until A1 lands, `national_status(store)["complete_national"]` stays `false`
and the missing provinces stay missing.

---

## 3. Recommended order of work

1. **Acquire A1.** Single highest-value item: without it the national
   calculation is Jawa Barat / Demak only. Validate the first shipment with
   `dukcapil.national.read_delivery` in dry mode and inspect `unmatched` and
   `skipped` before staging anything.
2. **Resolve A3 from the ledger.** Feed the `unmatched` codes back into the
   boundary-file question — with counts, so the request has evidence.
3. **Enable the derived chain in a staging deployment only.** Set
   `SDSS_INTEGRATION_SCHEDULER_ENABLED=1`, keep `job.enabled` false, run
   `run_chain(..., force_dry_run=True)` first, read the audit, then enable.
4. **Decide the model question.** The offline tests prove plumbing with
   `label_source=fallback`. Before any retrain, record which scenario
   (`disaster_type`, `severity_level`, `emergency_duration`,
   `vulnerability_idx`) the thesis will report, because the export carries a
   single `scenario_id`.
5. **Only then A2**, and only if the thesis needs an independent needs
   estimate for comparison. The SDSS calculator alone is sufficient for the
   derived pipeline.

---

## 4. Open engineering questions (not blockers)

| Question | Current behaviour | Decision needed |
|---|---|---|
| Multiple population years per village | join excludes ambiguous codes; `population_year=` selects one | whether the operator selects a year globally or per province |
| Multiple KK semesters per village | same rule with `households_period=` | same |
| Several disaster scenarios in one export | one `Scenario` per run, `scenario_id` on every row | whether exports become per-scenario directories |
| Mixed `model`/`fallback` rows in one CSV | loader refuses unless `allow_mixed_label_source` | which source the training set must be |
| Retained `fact_needs` history | union keyed by `fetched_at`, so a new scenario appends | retention/branching policy before the table grows |

---

## 5. Commands

```bash
# schedule (read-only; shows gates and dependencies)
cd backend && python -m integration.cli schedule

# the derived chain, dry run (default)
python - <<'PY'
from integration import scheduler
from integration.paths import StorePaths
scheduler.register_default_handlers()
print(scheduler.run_chain(["calculate_needs"], store=StorePaths.at()).as_dict())
PY

# a real run (operator decision; staging store first)
SDSS_INTEGRATION_SCHEDULER_ENABLED=1 python - <<'PY'
from integration import scheduler
from integration.paths import StorePaths
scheduler.JOBS_BY_NAME = {**scheduler.JOBS_BY_NAME}
job = scheduler.get_job("calculate_needs")
scheduler.JOBS_BY_NAME["calculate_needs"] = __import__("dataclasses").replace(job, enabled=True)
scheduler.register_default_handlers()
print(scheduler.run_chain(["calculate_needs", "export_features", "validate_training_input"],
                          store=StorePaths.at(), force_dry_run=False).as_dict())
PY
```

---

## 6. Definition of done for a future phase

A phase can claim **PRODUCTION ACTIVATED** only when:

- [ ] an authorized national Dukcapil shipment is published and
      `national_status(...)["complete_national"]` is honestly reported;
- [ ] `fact_needs` contains `sdss_calculator` rows for more than one province;
- [ ] the export sidecar's `label_source` matches the model actually loaded;
- [ ] `validate_training_input` passed on the production CSV;
- [ ] the scheduler ran under an operator-set switch with an audit trail;
- [ ] no unmatched code was silently dropped and no value was imputed.
