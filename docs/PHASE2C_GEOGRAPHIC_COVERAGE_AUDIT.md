# Phase 2C — Geographic Coverage Audit

This report states coverage **per source**, never collapsed into a single
percentage. A 99% figure that mixes a modelled national estimate with one
provincial KK set would be misleading, so each measurement family is reported
on its own terms.

Verified 2026-11-26. Figures are computed from the registry parquet and the
live WorldPop contract; observed record coverage is stated where a dataset
exists.

---

## 1. Registry baseline (the denominator)

`backend/data/batas_desa/IDN_Final_WGS84.parquet`, `validOn 2020-04-01`:

| level | count |
|---|---|
| provinces (adm1) | 34 |
| kabupaten (adm2) | 522 |
| kecamatan (adm3) | 7,069 |
| desa (adm4) | 81,912 |
| duplicate `ADM4_PCODE` | 0 |
| null `ADM4_PCODE` | 0 |

All `ADM4_PCODE` follow `ID + 10 digits`. Level is unambiguous from digit count.

---

## 2. WorldPop — population (modelled estimate)

| dimension | value |
|---|---|
| eligible desa | 81,912 |
| naturally requestable via `/batch` | 81,911 |
| **isolated by `/batch`** (over 50,000 vertices) | **1** — `ID6403120001` (Sepatin) |
| reaching target via new `/population` adapter | 81,912 (Sepatin via disjoint-part chunking) |
| reference years available | 2015–2030 (16) |
| records fetched so far this phase | **0** (no live call; operator gate) |

Coverage statement: WorldPop *can* reach all 81,912 desa geometrically. **No
records have been fetched** in Phase 2C because a live request is an operator
authorization decision. Eligible ≠ observed. The 0 observed is honest, not a
measurement of the source.

Sepatin detail (real geometry, verified):

| property | value |
|---|---|
| geometry | MultiPolygon, **28 parts** |
| vertices | **68,824** (over the 50,000 global cap) |
| largest single part | 16,245 vertices |
| pairwise part overlap | **0.0** (disjoint) |
| chunk plan | **2 chunks**, 48,513 + 20,311 vertices |
| sum of parts across chunks | 28 (all preserved) |

Because the parts are disjoint, summing per-chunk union totals is exact.

---

## 3. Dukcapil KK — households

Scope is sub-national only; no national KK publication was located.

| set | kabupaten | years | 2021 | eligibility |
|---|---|---|---|---|
| Jawa Barat | 27 | 2020 / 2022 / 2023 | **missing** | usable within Jabar (implicit BPS↔Kemendagri per row) |
| Demak | 1 | — | — | **withheld** (needs custodian-verified crosswalk) |

- Years are kept separate; no cross-year summation.
- 2021 stays missing (no valid source found).
- KK is a household count; never converted to population.

---

## 4. SADD `fact_needs` — disaster needs

Not a population source. It is a calculator over an operator-supplied
**affected-population baseline**; access is manual export under the publisher's
robots/Content-Signal policy. No automated fetching; status
REQUIRES AUTHORIZATION.

---

## 5. Excluded sources (with reasons)

| source | reason excluded |
|---|---|
| Aceh / Jateng / Kaltim desa population | Kemendagri codes; no authoritative BPS crosswalk |
| Kubar "Penduduk Desa" xlsx | no geographic code column (name-only) |
| `wilayah.id` village records | Kemendagri `code` only; not a crosswalk authority |
| Reconstructed admin codes | prohibited (never rebuild a code without authority) |

---

## 6. Per-family summary (not one number)

| family | source | reachable scope | observed records |
|---|---|---|---|
| population (modelled) | WorldPop | all 81,912 desa | 0 (awaiting authorization) |
| households (KK) | Dukcapil | Jabar 27 kab, 3 years | existing C6 only |
| needs | SADD | operator baseline | existing C5 only |

No single coverage percentage is reported, by design.
