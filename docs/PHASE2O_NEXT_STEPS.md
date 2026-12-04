# Phase 2O — Next Steps

State at the end of this phase: semantic corrections are **CODE IMPLEMENTED** and
**OFFLINE TESTED**. Nothing is **PRODUCTION ACTIVATED**; no model was retrained; no
external source was contacted; the scheduler stays disabled.

Three functional gaps remain. Each is a data/wiring gap, not a code defect.

---

## 1. Wire a real disaster-impact source for `affected_households`

**Gap.** `affected_households` is currently derived from a *declared*
`Scenario.affected_share`. That is honest (it is labelled `scenario_assumption`) but it is
not an observation.

**Work required.**

1. Identify an authoritative per-village disaster-impact source (e.g. BNPB DIBI / InaRISK
   affected-population or damaged-house per `adm4`). Record its licence, endpoint and
   payload hash.
2. Add an adapter under `integration/` that stages `fact_impact` (or reuses an existing
   spec) with `source`, `measure_kind = "measured_damage"` and `adm4`.
3. Teach `_input_ledger` to prefer a measured impact row over `affected_share`; keep the
   `scenario_assumption` path as the documented fallback.
4. Add a per-row `affected_households_source` value `measured:<source>` when real data is
   used.

**Acceptance:** a village with a measured impact row produces `affected_households_source`
starting `measured:` and `damage_count_source` from a real damage field, never the
scenario-assumption path.

**Interim behaviour.** Until a real source is wired, an activated scheduler reads the
declared assumption from two environment keys:

```bash
export SDSS_SCENARIO_AFFECTED_SHARE=0.30          # fraction of administrative KK affected
export SDSS_SCENARIO_DAMAGE_PER_HOUSEHOLD=0.10    # damaged buildings per affected household
```

If either is unset the run declares `0.0`, the calculator marks every row
`incomplete:impact_unavailable` / `incomplete:damage_unavailable`, and `fact_needs` stays
empty. That is the intended behaviour: no impact figure, no published number.

---

## 2. Collect observed labels before any supervised training

**Gap.** Every `need_*` value is currently `model_prediction`, `fallback_calculation` or
`calculated_target`. The loader correctly reports
`data_ready_for_supervised_training = False`.

**Work required.**

1. Define an `observed_label` source: post-event aid distribution records / warehouse
   issue logs per village and item, keyed to `adm4` + disaster + category + window.
2. Add a producer that writes those rows with `label_source = "observed:<source>"` so
   `classify_label` maps them to `observed_label`.
3. Only then can a train/validation split use `need_*` as targets; until then any training
   run would be fitting the calculator to itself.

**Acceptance:** the loader reports `observed_label_rows > 0` and
`data_ready_for_supervised_training = True` on a set that contains genuine observations.

---

## 3. Scheduler activation (deferred)

The scheduler remains opt-in and disabled. Activation requires:

- [ ] Phase 2N operator sequence completed for the target region (real WorldPop + real
      Dukcapil KK published).
- [ ] A real impact source wired (§1).
- [ ] `SDSS_INTEGRATION_SCHEDULER_ENABLED=1` set deliberately by an operator, jobs
      individually enabled.
- [ ] A supervised-label plan in place if the `validate_training_input` step is to mean
      anything.

---

## 4. Items explicitly out of scope for 2O

- No change to model architecture, weights, or feature order.
- No national download / external API call.
- No mutation of production data or `backend/output/`.
- No scheduler or cron activation.
