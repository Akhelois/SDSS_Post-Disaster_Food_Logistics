# Phase 2S — Primary Source Eligibility (PADAGIMO / SK 360/006 / Wali Kota 050/237)

Status: **ELIGIBILITY ASSESSMENT COMPLETE — SECONDARY AGGREGATE ONLY.**
No record admitted. No ledger write, schema change, model/store/scheduler change,
or git action. Trace evidence: `docs/PHASE2S_PRIMARY_SOURCE_TRACE.md`.

**Final status chosen: `SECONDARY AGGREGATE ONLY`.**

Rationale, in the required vocabulary: the only qualifying artifact actually
obtained is the Governor's finalisation *presentation* (a derivative summary). Every
primary instrument it cites (SK Gubernur 360/006, Wali Kota 050/237, BPBD Palu
inventory) is **identified but not located in any public, non-authorised channel**.
That is not "SOURCE FOUND — ACCESS RESTRICTED" because the primary documents were not
even confirmed to exist as retrievable files (no portal entry, no archive copy); only
their secondary citations were found. It is not "NO QUALIFYING SOURCE" because a real,
verifiable aggregate source *was* inspected and its provenance chain is documented.

---

## 1. What the inspected artifacts are

| Artifact | Class | Building-level? |
|---|---|---|
| PADAGIMO deck (22 slides) | Official **finalisation presentation**, Governor-signed | **No** — aggregate only |
| ANTARA reports (2 & 9 Dec 2019) | Secondary news, cite the Wali Kota letter | No |
| Scribd SK 360/039 (sister SK) | Secondary reproduction; lists SK 360/006 in *Mengingat* | No |

None is the original damage record. None contains per-building identity.

---

## 2. Required distinction (four categories)

| Category | Present? | Evidence |
|---|---|---|
| Official aggregate damage records | **Yes** — PADAGIMO slide 6 (`DATA KONDISI RUMAH`, 30 Jan 2019) | 42 864 Palu total, aggregate |
| Satellite-derived indicative estimates | **No** in this chain (that was the Pergub §2.2.3 material, already reviewed) | — |
| CNN predicted damage points | **No** — model output, unrelated to this chain | — |
| Independently verified individual building damage | **No** | no building objects, no geometry, no named per-building verifier |

The 42 864/9 181/12 717/17 293/3 673 figures are **official aggregate damage
records**, not CNN output and not satellite estimates.

---

## 3. What the 42 864 figure actually represents

The question: assessed buildings / aid applicants / approved beneficiaries /
administrative revision / other.

**Answer: an official administrative compilation of *damaged houses by condition*,
serving as the STIMULAN aid-allocation base — not an application list and not an
approval list.**

Evidence used, in order of strength:

1. **Slide 7 arithmetic.** Slide 6 counts × statutory per-unit STIMULAN rates
   (RB Rp 50 M / RS Rp 25 M / RR Rp 10 M) give Rp 2.561 T, matching the deck's own
   changed request of Rp 2.55755 T to within 0.13 %. The counts are precisely the
   quantity that produces the aid budget.
2. **Slide 7 wording.** "Data … rumah rusak … mengalami perubahan **data untuk rumah
   rusak**" — the data is housing-condition data, and the aid is computed from it.
3. **Category label.** Column is `KONDISI RUMAH MASYARAKAT` (condition of community
   houses), i.e. dwelling state, not applicant identity. It enumerates houses, not KK
   and not persons.
4. **Downstream designation.** ANTARA reports that later-city Keputusan Wali Kota
   050/237 fixes a *different* total (55 102) as the basis for stimulan; the Jan 2019
   figure (42 864) is an **earlier snapshot**, not the approved-beneficiary count.

It is therefore best classified as: **a revised administrative compilation of damaged
houses, used as an aid-allocation base.** It is *not* helpfully described as "aid
applicants" (no application semantics) and *not* "approved beneficiaries" (approval
came later and at a different number).

---

## 4. Is it admissible as evidence under the existing contract?

Same contract as the Pergub review (`backend/integration/evidence.py`,
`impact.py`, `calculator.py`):

| Class attempted | Verdict | Reason |
|---|---|---|
| `verified_damage` | **REJECTED** | No `damage_geometry`, no per-record `observed_at`, no `verified_by` at record granularity; aggregate ADM3 count. Fails `VERIFIED_PROVENANCE`. |
| `affected_impact` | **REJECTED** | Unit is **houses**, not `affected_households` (KK) nor `affected_people`; no `record_id` / `observation_period`. Fails the unit check. |
| `damage_count` (calculator input) | **BLOCKED (no field)** | `damage_count` is `buildings (scenario_assumption)`; the verified path is ADM4 `verified_damage_count_*`. No column for an ADM3 aggregate. |
| `predicted_damage` | **N/A** | Not CNN output. |

**No row admitted.** Same structural blocker as the Pergub source: aggregate counts
without geometry / per-record observation / a legal measure.

---

## 5. Snapshot divergence (must not be reconciled)

Palu house totals across the chain: **65 673** (Pergub Tabel II.8, Nov 2018, no
`Hilang`) → **42 864** (PADAGIMO, 30 Jan 2019, incl. `Hilang`) → **55 102**
(SK 360/006 as reported Apr 2019) → **+15 965 residual** (Wali Kota 360/2630, 2 Dec
2019). These are different reporting cuts with different category sets. They are
**not** revisions of one another in any documented way; merging them would be
fabrication. The primary SK texts are required to explain the differences, and are
not available.

Documented contradiction inside the chain: the same SK number
(360/006/BPBD-G-ST/2019) is dated **8 Jan 2019** in one secondary source and
**18 April 2019** in another. Not resolved; not assumed.

---

## 6. Access status

| Artifact | Publicly reachable? | Access path |
|---|---|---|
| PADAGIMO deck | Yes | public URL (inspected) |
| SK Gubernur 360/006 + lampiran | **No** | formal request: BPBD Prov. Sulteng / Biro Hukum Setdaprov |
| Keputusan Wali Kota 050/237/Bappeda/2019 | **No** | formal request: Bappeda Kota Palu |
| BPBD Kota Palu building inventory | **No** (NIK-linked, likely protected) | formal request: Bappeda/BPBD Kota Palu |
| SK Wali Kota 360/775/BPBD/2020 | **No trace at all** | dropped per task rule |

**Does access require formal authorisation? Yes** for all primary records. No
scraping, login bypass, or unauthorised access was used.

---

## 7. Exact next document needed to change the verdict

1. **Keputusan Gubernur Sulawesi Tengah No. 360/006/BPBD-G-ST/2019 beserta lampiran.**
2. **Keputusan Wali Kota Palu No. 050/237/Bappeda/2019 beserta lampiran** (Tahap III 2019).

Only if a *lampiran* is per building (address / kelurahan / geometry) does a
building-level path open. If both remain per-kabupaten/kota aggregates, the status
stays `SECONDARY AGGREGATE ONLY`. SK Wali Kota 360/775/BPBD/2020 is not to be pursued
unless its relationship to the 2018 assessment is first documented from a primary
source; none was found.

---

## 8. Final ruling

| Question | Answer |
|---|---|
| PADAGIMO report inspected? | Yes — 22-slide PowerPoint finalisation deck (Governor-signed, 31 Jan 2019); not a full written report |
| Original SK / attachments located? | **No** — identified and cited, not obtained |
| Exact identifiers & dates | SK Gubernur 360/006/BPBD-G-ST/2019 (8 Jan 2019 *or* 18 Apr 2019 — conflicting); Wali Kota 050/237/Bappeda/2019 (Tahap III 2019); Wali Kota 360/2630/Bappeda/2019 (2 Dec 2019); 360/775/BPBD/2020 (no trace) |
| Building-level or aggregate? | Aggregate (kabupaten/kota) only in every located artifact |
| Formal authorisation required? | Yes, for all primary records |
| What 42 864 is | Revised administrative compilation of damaged houses, used as STIMULAN aid-allocation base — not applicants, not approved beneficiaries |
| Eligible as verified building damage? | **No** |
| **Final status** | **SECONDARY AGGREGATE ONLY** |
