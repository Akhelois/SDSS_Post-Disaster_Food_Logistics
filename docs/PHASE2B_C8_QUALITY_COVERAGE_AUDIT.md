# Phase 2b — C8 Quality & Coverage Audit

Status: **audited against real source files.** This document records what the
integration store actually contains, which codes can be joined, what was excluded
and why, and where coverage stops. Every claim is tagged:

- **implemented** — code and tests exist and pass;
- **fixture-tested** — proven only with synthetic data in `test_phase2b_c8.py`;
- **real-record-verified** — proven against a temporary store built from the real
  source files under `backend/scratch/phase2b_audit/`;
- **blocked** — cannot proceed without new material or an operator decision;
- **not attempted** — out of scope for C8.

Date: 2026-11-26 (Asia/Jakarta).

---

## 1. Published state per family

| dataset | published | rows | adm4 rows | unit(s) | periods | sources |
|---|---|---|---|---|---|---|
| `fact_population` (WorldPop) | **no** | 0 | 0 | — | — | — |
| `fact_households` (Dukcapil KK) | **yes** | 17,871 | 17,871 | `kk` | 2020, 2022, 2023 | `dukcapil` |
| `fact_needs` (InaLogPal SADD) | **yes** | 1 | 1 | `calc_unit` | (horizon-based, not annual) | `inalogpal_sadd` |

Evidence: **real-record-verified** — `source_cli quality` against a temporary
store built by staging the real `wjb_kk.csv` and `sadd_post_test.json`.

> The repository's own `backend/integration_store/` remains **uninitialized**
> (0 published records). All real-data numbers in this document come from a
> temporary store constructed from the real source files; they are not a
> statement about the repository store's state.

---

## 2. Per-family detail

### 2.1 Population — WorldPop (C1–C4)

| property | value |
|---|---|
| published | **no** |
| reason | the only available material is `backend/output/worldpop_cache.json`, which is a **name → value** cache. It has no `ADM4_PCODE` field. |
| consequence | no population row can be published without new source material carrying a verified `ADM4_PCODE`. |
| status | **blocked** (not a C8 defect; a C1–C4 source-material limit) |

C8 handles this honestly: `quality_report` reports
`{"published": false, "rows": 0}` and the admin view leaves every
`population_*` column blank. No national or modelled figure is substituted.

### 2.2 Households — Dukcapil KK (C6)

| property | value |
|---|---|
| published | **yes**, 17,871 rows, unit `kk` |
| coverage | Jawa Barat only: 27 kabupaten / 627 kecamatan / 5,957 desa |
| periods | 2020, 2022, 2023 — **non-contiguous** (2021 missing) |
| matched | 17,871 / 17,871 rows matched against the registry (0 unmatched) |
| status | **real-record-verified**, sub-national |

Key coverage limits:

1. **Jabar only.** No other province has a publishable KK source.
2. **2021 is missing.** The three years are kept as three separate periods;
   nothing is interpolated and the years are never summed.
3. **Three periods per village ⇒ ambiguity.** Without an explicit
   `--households-period`, **all 5,957 codes are excluded** with
   `exclusions.fact_households.multiple_periods = 5957`. Selecting one period
   yields 5,957 admin rows with no exclusions. *(real-record-verified both ways)*
4. **Demak cannot be published.** `demak_kk.xls` parses to 249 rows / 378,125 KK
   declared, but its 4-digit village codes are not BPS-ordered, so **no
   `ADM4_PCODE` join is verified**; every row is unmatched and publication is
   refused. Status: **blocked** on an authoritative custodian crosswalk; not
   attempted to guess one here.
5. **Sepatin `ID6403120001` remains blocked** from the C1–C4 work (oversized
   multipart desa). C8 does not bypass it.

### 2.3 Needs — InaLogPal SADD (C5)

| property | value |
|---|---|
| published | **yes**, 1 row |
| the one published record | desa `1101022001` (Kahat, Teupah Tengah, Simeulue, Aceh), category `air_minum`, `disaster_type="Banjir"`, `horizon="need_7d"`, `horizon_days=7` |
| unit | `calc_unit`, baseline unit `liter`, baseline 765, `total_estimate=765` |
| provenance | `measure_kind="calculator_estimate"`, `fetched_at="2026-11-20T10:00:00+07:00"` |
| access | manual export only; automated fetch disabled |
| status | **real-record-verified** for one village; not a coverage source |

Needs coverage is *per operator entry*: the calculator returns an estimate for the
village and baseline the operator supplies. It is not a national dataset. One
published record therefore proves the pipeline, not a coverage area.

Two facts kept as-is, never "fixed":

- The estimate is a **calculator estimate**, not aid delivered
  (`measure_kind="calculator_estimate"`).
- The documented **5 L vs 20 L first-day drinking-water** discrepancy is preserved
  in the source material and is not corrected by C8.

---

## 3. Join feasibility

From `quality_report(...).join` on the real temporary store:

| scenario | admin rows | needs rows | join_status counts | exclusions |
|---|---|---|---|---|
| no period selected | **0** | 1 | `{}` | `fact_households.multiple_periods: 5957` |
| `--households-period 2023` | **5,957** | 1 | `{"households": 5957}` | none |

Interpretation:

- **Population × households cross joins = 0**, because population is unpublished.
- **Households × needs at the same code = 0**, because the single needs record is
  in Aceh (Simeulue) and all published households are in Jawa Barat.
- Every admin row is therefore `join_status="households"`,
  `temporal_status="single_source"`.
- The single needs row is `context_status="needs_only"` — visible, correctly
  labelled, and not attributed any village scalar it does not have.

These are coverage facts, not join bugs. The join *mechanism* is
fixture-tested end-to-end (`test_full_join_on_adm4`,
`test_needs_carry_population_and_hh_context`, `test_missing_population_keeps_households_only`,
`test_missing_households_keeps_population_only`).

---

## 4. Registry

81,912 known `ADM4_PCODE` codes. Used for **labels only** (`desa`, `kecamatan`,
`kabupaten`, `provinsi`). Codes absent from the registry are still emitted with
blank identity columns — the registry never decides whether a code is kept, and
matching is never name-based. *(implemented; `test_unknown_code_is_kept_but_without_identity`)*

---

## 5. What would change these numbers

| change needed | unblocks |
|---|---|
| WorldPop rows carrying a verified `ADM4_PCODE` | population column, population×households joins |
| Dukcapil crosswalk for Demak (custodian-verified) | Demak publication |
| resolution of Sepatin oversized multipart | `ID6403120001` population |
| SADD records for Jabar villages | households×needs joins |
| a KK source outside Jawa Barat | national claim (still not claimed by C8) |

None of these is implemented or approximated in C8. No figure is inferred to fill
the gaps.

---

## 6. Summary

- Coverage is **sub-national and partial**: one province for households, one
  village for needs, nothing for population.
- The integrated view is **complete for the data that exists** and **honest about
  the data that does not**: exclusions are counted, missing values are blank,
  ambiguity excludes rather than aggregates.
- No national-readiness claim is made anywhere.
