# Phase 2S — Primary Document Acceptance Criteria

Status: **CRITERIA DEFINED — NO RECORD EVALUATED.** This document defines, in
advance, what a returned primary record must contain before it can be considered
for admission as `verified_damage`. It creates no record and changes no schema.

Cross-references:
- `docs/PHASE2S_PRIMARY_SOURCE_TRACE.md` (what exists and where)
- `docs/PHASE2S_PRIMARY_SOURCE_ELIGIBILITY.md` (current verdict `SECONDARY AGGREGATE ONLY`)
- `backend/integration/evidence.py` (`VERIFIED_PROVENANCE`, `VERIFIED_SOURCES`)
- `backend/integration/impact.py` (`VerifiedDamageLedger.from_rows`, `select`)

---

## 1. Purpose

The requests in `docs/PHASE2S_PRIMARY_DOCUMENT_REQUEST_BPADB_SULTENG.md` and
`docs/PHASE2S_PRIMARY_DOCUMENT_REQUEST_BAPPEDA_PALU.md` ask for specific primary
documents. This file states **before receipt** which properties would make a returned
record admissible and which would leave it ineligible. It prevents post-hoc lowering
of the bar once documents arrive.

---

## 2. Mandatory fields for `verified_damage`

A returned record qualifies for the `verified_damage` class only if **all** of the
following are present. Missing any one is a rejection, not a partial credit.

| # | Requirement | Why (schema anchor) | Rejecting condition |
|---:|---|---|---|
| C1 | **Identifiable building-level record or defensible building geometry** | `VERIFIED_PROVENANCE` includes `damage_geometry` | Only a per-kelurahan aggregate count; no building identity; no geometry |
| C2 | **Village/kelurahan identity mapped to the official registry** | `VerifiedDamageLedger.from_rows` requires `adm4` and `registry.contains(adm4)` | Free-text kelurahan name with no resolvable `ADM4_PCODE`; ambiguous duplicate names unresolved |
| C3 | **Damage classification + its definition** | `damaged_buildings` must be a number with a defined meaning | Class label with no definition of what "Rusak Berat" counts; mixed categories |
| C4 | **Assessment / observation date** | `VERIFIED_PROVENANCE` includes `observed_at` | Only a compilation date or a month; no per-record or per-village assessment date |
| C5 | **Issuing agency and assessment method** | `VERIFIED_SOURCES` ∈ {`field_survey`, `bnpb_dibi`, `verified_record`}; `verified_by` provenance | Institutional name only with no method; no legal source token match |
| C6 | **Traceable source record or official document reference** | `select()` returns `source`, `verified_by`, `observed_at`, `event_id` | Screenshot/no document number; unattributable table |

---

## 3. Requirement detail

### C1 — Building-level identity or geometry

Acceptable forms, in descending strength:

1. Per-building row with a unique record ID and coordinates or footprint polygon.
2. Per-building row with a **street address or physical identifier** that can be
   geocoded against the boundary dataset without invention.
3. Per-building row with a parcel/asset code resolvable through an official register.

**Not acceptable:** a count of damaged buildings for a kelurahan, however precise.
Aggregate → building conversion is prohibited and unsupported.

### C2 — Administrative identity

The kelurahan/desa name must resolve to exactly one `ADM4_PCODE` in
`backend/data/batas_desa/IDN_Final_WGS84.shp` (81 912 records). Ambiguity
(e.g. the `Sibalaya` split problem, or `Jono Oge` in two kabupaten) means unresolved.
Name-similarity auto-assignment is forbidden.

### C3 — Classification definition

The returned data dictionary must state, for each of Rusak Berat / Rusak Sedang /
Rusak Ringan / Hilang, what physical condition it denotes and what the counting unit
is (dwelling unit, building, household). A class label alone is insufficient.

### C4 — Observation time

A compilation/printing date is **not** an observation date. Acceptable:
- a per-record or per-village assessment date; or
- an official statement that the entire enumeration was conducted on a stated date range.

### C5 — Agency and method

The record must name the assessing body and the method (field enumeration, drone/satellite
interpretation, administrative declaration). Satellite-interpretation counts remain
*indicative* until government verification, as the Pergub source itself states.

### C6 — Traceability

Every candidate row must be traceable to a named document (number + date) that can be
re-requested or cited. A derived table with no upstream reference fails.

---

## 4. Explicit separation of record families

The returned documents may contain several distinct populations. They must be kept
separate and never merged or substituted:

| Family | Definition | Can it be `verified_damage`? |
|---|---|---|
| **Building-damage inventory** | Physical condition of identified buildings/houses | Yes, **if** C1–C6 all hold |
| **Household counts** | Number of households (KK) affected | No — different unit; fails C3 |
| **Aid applicants** | Persons/households who applied for stimulan | No — application roll, not damage observation |
| **Approved beneficiaries** | Those approved to receive assistance | No — approval decision, not damage condition |
| **Administrative allocation totals** | Figures used to compute a budget | No — derived quantity |

The 42 864 (Jan 2019), 55 102 (Kep Wali Kota 050/237), and 65 673 (Pergub 10/2019)
figures are **administrative allocation/compilation totals** until a primary source
demonstrates otherwise. They are not assumed to describe the same population or period.

---

## 5. Decision procedure upon receipt

1. Classify each returned document by family (§4).
2. For a building-damage inventory, check C1–C6 in order; stop at first failure.
3. If all pass, the record may be considered for `verified_damage` — subject to a
   separate implementation decision that is **out of scope here**.
4. If any fail, record the precise failing criterion and keep status
   `SECONDARY AGGREGATE ONLY`.
5. Never weaken a criterion to admit a document; never invent geometry, dates, or codes.

---

## 6. Non-goals

- This document does not evaluate any returned record (none received).
- It does not authorise writing to `integration_store`, ledgers, or `output/`.
- It does not change `evidence.py` / `impact.py` / `calculator.py`.
- It does not commit, push, or alter the model/scheduler.

---

## 7. Legal / procedural open questions (for administrative review)

1. Which statutory basis governs the request for non-public instruments in each
   agency (KIP vs. disaster-management data-sharing)? To be confirmed by the
   signatory's legal section.
2. Whether NIK-linked inventories can be released as anonymised building-level
   extracts under applicable personal-data rules.
3. Whether a signed data-use agreement is a precondition at either agency.
4. Whether BPBD Kota Palu is the correct custodian for the original inventory, or
   whether Bappeda Kota Palu holds it (the two-letter split assumes Bappeda first;
   may require a follow-up letter).
