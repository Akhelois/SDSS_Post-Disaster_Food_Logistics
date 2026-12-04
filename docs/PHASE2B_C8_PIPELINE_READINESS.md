# Phase 2b — C8 Pipeline Readiness

Status: **honest at real coverage.** Four readiness questions are answered
separately and independently. None of them is a national-readiness claim.

Date: 2026-11-26 (Asia/Jakarta).

Evidence base: real-record verification against a temporary store built from the
real source files (`docs/PHASE2B_C8_IMPLEMENTATION_REPORT.md` §4) plus the C8 test
suite. The repository `backend/integration_store/` is uninitialized.

---

## Summary

| # | Question | Verdict |
|---|---|---|
| A | Operational SDSS scoring | **BLOCKED** |
| B | Food-needs calculation | **PARTIAL** |
| C | Historical analytical dataset | **PARTIAL** |
| D | Supervised ML training | **BLOCKED** |

---

## A. Operational SDSS scoring — **BLOCKED**

SDSS scoring needs a village-level exposure/demand denominator it can trust at
national (or at least operational-area) scale. C8 cannot supply one:

- **Population is unpublished.** `fact_population` has 0 rows; the only available
  WorldPop material is a name→value cache with no `ADM4_PCODE`. No population
  column exists in the admin view.
- **Households cover Jawa Barat only** (5,957 of the 81,912 registry codes),
  and only after an operator selects a period. Three periods per village means
  no default answer exists.
- **Cross-family joins at real coverage = 0** (population×households and
  households×needs both empty).

A scoring run would therefore operate on one province with no population input.
That is not operational national scoring. **BLOCKED** on population source
material and wider KK coverage.

What *is* ready: the join machinery, the exclusion accounting and the
deterministic export — so the moment population rows carrying `ADM4_PCODE` and
wider KK arrive, scoring has a correct substrate.

---

## B. Food-needs calculation — **PARTIAL**

- The SADD needs path is **semantically correct and preserved**: values are
  `measure_kind="calculator_estimate"`, baseline unit and baseline are carried,
  a null horizon is never zeroed, and the documented 5 L vs 20 L first-day
  drinking-water discrepancy is documented rather than corrected.
- The needs view is standalone-correct: one row per disaster × category ×
  horizon, with the village scalar context attached when available
  (`context_status`).
- **But** there is no per-village denominator in the store (no population, KK only
  in Jawa Barat), and only **one** needs record is published. A food-needs figure
  cannot be turned into a per-capita or per-village requirement from C8 data
  alone.

**PARTIAL**: the calculator estimates pass through correctly and are exported
correctly; scaling them to a village population is not supported by the current
store.

---

## C. Historical analytical dataset — **PARTIAL**

- **What exists**: a reproducible admin-code view of household counts for Jawa
  Barat at 2020 / 2022 / 2023, one needs observation, and a deterministic export
  contract with hashes (verified byte-identical on re-run).
- **What limits it**:
  - Years are **non-contiguous** (2021 missing); the view requires an explicit
    period and never interpolates.
  - Coverage is **one province**; Demak is unpublished/unmatched; Sepatin is
    blocked.
  - There are **no cross-family joined rows** at real coverage, so the
    "integrated" view is, today, a households-only view.

**PARTIAL**: a valid, reproducible sub-national household time series; not an
integrated multi-source national history.

---

## D. Supervised ML training — **BLOCKED**

A supervised model needs, at minimum:

| requirement | state |
|---|---|
| a target variable | **absent** — no label/target column exists in any published family |
| historical observations | **partial** — three non-contiguous KK years, one province |
| temporal alignment of features to target | **absent** — no target to align to |
| sufficient cross-family coverage | **absent** — 0 joined rows at real coverage |
| leakage controls | **not designed** — cannot design against a target that does not exist |

No ML-readiness claim is made. **BLOCKED** on target definition and coverage.

---

## Scheduler recommendation

**No activation.** The scheduler stays disabled; C8 recommends dry-run only,
indefinitely, until the following preconditions are met and explicitly approved
by the operator.

Recommended trigger conditions (for a future decision, not implemented here):

1. `fact_population` publishes rows carrying a verified `ADM4_PCODE`.
2. A KK source beyond Jawa Barat is available and matched, or a decision is made
   to scope the pipeline to Jawa Barat deliberately.
3. A custodian-verified Demak crosswalk exists (or Demak is formally descoped).
4. At least one SADD export covers villages that also have household/population
   values, so a cross-family join is non-empty.
5. An operator has recorded which reference period(s) are the pipeline's
   standard (C8 will never default it).

If activated in future, the scheduler must:

- run only the read-only `quality` / `integrated` dry-run path first;
- never publish or overwrite a dataset without an explicit approval;
- never sum across periods, never KK→population, never zero a null horizon.

---

## What C8 deliberately does not claim

- No national readiness.
- No ML readiness.
- No operational scoring readiness.
- No substitution of a modelled or national figure for a missing source.
