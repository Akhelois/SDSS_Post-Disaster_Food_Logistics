# Phase 2S — Source Eligibility: Pergub Sulawesi Tengah No. 10/2019

Status: **ADMISSIBILITY REVIEW COMPLETE**. Source contract verified against
`backend/integration/evidence.py` and `backend/integration/impact.py`.
**Outcome: NOT ADMISSIBLE as verified building-level damage. Aggregate counts are
admissible only as a clearly-labelled kabupaten/kota (ADM3) aggregate, which the
current schema has no field for. No record was created.**

Review basis: `docs/PHASE2S_SOURCE_REVIEW.md`.

---

## 1. Required provenance for each class

From `evidence.py` and `impact.py`:

| Class | Requires | Rejects when |
|---|---|---|
| `affected_impact` (ImpactLedger) | `disaster_event_id`, `reporting_date`, `observation_period`, `record_id`, plus `measure_kind` ∈ {`affected_households`,`affected_people`}, `unit`, `adm4` registered | any missing; unit ≠ measure unit |
| `verified_damage` (VerifiedDamageLedger) | `verified_by`, `observed_at`, `damage_geometry`, plus `adm4` registered, `damaged_buildings` | any missing (`VERIFIED_PROVENANCE`) |
| `predicted_damage` | `sdss_cnn` source, tile/scene id, coordinates | — |

Legal source tokens: `IMPACT_SOURCES = {bnpb_dibi, field_survey, verified_record}`,
`VERIFIED_SOURCES = {field_survey, bnpb_dibi, verified_record}`. `bnpb_dibi` is a legal
token for both.

---

## 2. Eligibility decision

| Candidate record | Class attempted | Verdict | Reason |
|---|---|---|---|
| Tabel II.9 per-village building counts (8 rows) | `verified_damage` | **REJECTED** | No `damage_geometry` (no building objects, no coordinate, no extent geometry), no per-record `observed_at` (only a compilation date 5 Nov 2018). Fails `VERIFIED_PROVENANCE` at construction. Aggregate count → building precision is also a category error (§4). |
| Tabel II.9 per-village building counts | `affected_impact` | **REJECTED** | Candidate legal measure is `affected_households` (=KK). The table's unit is *buildings* (it even counts Duyu 10), not households, so the unit check `unit != IMPACT_UNITS[measure]` fails. A per-row `record_id` and `observation_period` are also absent; inventing them is prohibited. |
| Tabel II.8 kabupaten/kota housing damage | `damage_count` aggregate | **BLOCKED (no field)** | ADM3-level totals only. `calculator.py` defines `damage_count` as `buildings (scenario_assumption)`; the verified path is ADM4 `verified_damage_count_*`. No column exists for an ADM3 aggregate. Adding one is a schema change, out of scope and forbidden here. |
| §2.2.3 satellite building estimates | `verified_damage` / `damage_count` | **REJECTED** | Source declares them *indicative, requiring government verification*. There is no legal class for "indicative estimate"; admission would misrepresent it. |

**No row is admitted.** The blocker is structural, not a matter of weaker thresholds:
the document supplies aggregate counts without the geometry, per-record observation
time, or per-village measure that the evidence contract requires.

---

## 3. Administrative matching

Registry: `backend/integration_store/registry/desa_index.json`
(81 912 records; source `backend/data/batas_desa/IDN_Final_WGS84.shp` — the `.parquet`
named in `registry.py` is absent on disk, so the shapefile fallback is authoritative).

| Tabel II.9 name | Resolved ADM4 | Desa / Kec / Kab | Confidence | Note |
|---|---|---|---|---|
| Desa Balaroa | `ID7271010008` | Balaroa / Palu Barat / Kota Palu | Exact | Collides with `ID7206020011` Balaroa (Toli-Toli) and `ID7210090012` Balaroa Pewunu; event context (Palu) disambiguates. A kelurahan, printed "Desa". |
| Desa Duyu | `ID7271011001` | Duyu / Tatanga / Kota Palu | Exact | After discarding 14 unrelated substring hits (Air Menduyung, Cibaduyut, Duyung, Duyungan, Keduyung, Muruduyung, Pulau Duyung, Taluduyunu…), the only Sulawesi Tengah "Duyu" is this kelurahan. Clean disambiguation. |
| Desa Petobo | `ID7271020005` | Petobo / Palu Selatan / Kota Palu | Exact | Unique. |
| Desa Mpanau | `ID7210120013` | Mpanau / Sigi Biromaru / Sigi | Exact | Unique. |
| Desa Kabobona | `ID7210110011` | Kabobona / Dolo / Sigi | Exact | Unique. |
| Desa Langalesa | `ID7210110007` (Langaleso) | Langaleso / Dolo / Sigi | **Context-only** | Spelling variant: registry has **no** "Langalesa". Only "Langaleso" exists. Resolved only because Tabel II.5 groups it under "Daerah Jono Oge" (Sigi). Not resolvable by name alone. |
| Desa Joo Oge | `ID7210120009` (Jono Oge) | Jono Oge / Sigi Biromaru / Sigi | **Context-only** | Two "Jono Oge" exist: Sigi (`ID7210120009`) and Donggala (`ID7205120003`). Resolved to Sigi because §2.2.3.3 places Jono-Oge in Sigi. Not resolvable by name alone. |
| Desa Sibalaya | — **UNRESOLVED** | — | **None** | Registry has no bare "Sibalaya"; only `Sibalaya Barat` (`ID7210100005`), `Sibalaya Selatan` (`ID7210100002`), `Sibalaya Utara` (`ID7210100003`). Auto-assignment forbidden. |

Summary (8 distinct names): **5 exact** (Balaroa, Duyu, Petobo, Mpanau, Kabobona),
**2 context-only** (Langalesa→Langaleso, Joo Oge→Jono Oge/Sigi), **1 unresolved**
(Sibalaya, 3-way). Even the 7 resolved names are not sufficient, because the provenance
precondition fails for every row regardless of code.

### 3.1 Additional name ambiguity (narrative, not in II.9)

`Lolu` (narrative §2.2.3.4) has three candidates: `ID7210120011` Lolu (Sigi),
`ID7271030004` Lolu Utara, `ID7271030005` Lolu Selatan (both Kota Palu). Excluded from
consideration because it appears only in narrative, never as an aggregate count table row.

### 3.2 Do the codes associate to the Palu event?

Yes for identification, no for evidence. All resolve to villages inside Kota Palu and
Sigi, the ADM2/ADM1 units the document names for the 28-09-2018 event. That is an
event-association check only; it does not satisfy `IMPACT_PROVENANCE` (no per-row record
id, reporting date, or observation period).

---

## 4. Why aggregate counts cannot become building-level evidence

1. Unit mismatch: the counts are *buildings affected*, Phase 2Q's measurement is a
   count of 16-px `prediction_points`. `docs/PHASE2Q_REAL_DATA_PILOT.md` §2.3 already
   records that points "are not comparable with any building count".
2. No objects: there is no per-building geometry to attach a CNN prediction to, so
   neither recall nor precision against this source is definable. No such claim is made.
3. Aggregate → polygon/point conversion is prohibited by the task and unsupported by
   the data.
4. Two measurement families exist for the same locations (administrative II.9 vs
   satellite LAPAN/OSM in §2.2.3, e.g. Petobo 1 637 vs 2 283 exposed). They are not
   interchangeable and must not be summed or merged.

---

## 5. Coverage gap

- The document records only 8 liquefaction-affected locations; Phase 2Q attributes
  points across **37** villages.
- Non-liquefaction tsunami/quake village damage is present only as ADM3 totals
  (Tabel II.8); there is no village-level record.
- No `Sibalaya*` village carries Phase 2Q prediction points, so even a resolved
  Sibalaya row would have no counterpart.

The source is a **partial, liquefaction-focused** layer, unable to cover the full Palu
pilot.

---

## 6. What remains unavailable for building-level verification

- Per-building damage status and building geometry for any village.
- An independent observer's identity per record (`verified_by` at record granularity;
  the document names only institutions).
- A per-record inspection timestamp (`observed_at`); only column-level compilation
  dates exist (Nov 2018 / 5 Nov 2018 / 26 Oct 2018).
- A source-native `record_id` and `observation_period`.
- Any data for the ~30 Phase 2Q villages outside the liquefaction list.
- Non-liquefaction village-level damage.

---

## 7. Final ruling

| Question (task deliverable) | Answer |
|---|---|
| Exact source and table refs | Tabel II.8 PDF p.23 (BNPB Nov 2018); Tabel II.9 PDF p.24 (BNPB + Kanwil 5 Nov 2018); Tabel II.5 PDF p.20 (BNPB 26 Oct 2018); §2.2.3 p.17–20 (LAPAN/OSM) |
| Data fields actually available | location name, aggregate count, unit, institution, compilation date. No code, coordinate, geometry, per-record date, or record id |
| Provenance / independence | Independent of the CNN in origin (BNPB/Kanwil); not independent building-level verification |
| Admin matching | 5 exact, 2 context-only (Langalesa→Langaleso, Joo Oge→Jono Oge/Sigi), 1 unresolved (Sibalaya, 3-way) |
| Aggregate evidence admissible? | **No** as `verified_damage` or `affected_impact`. ADM3 aggregate has no schema field; adding one is out of scope |
| Building-level verification | Not available from this source |

**Stop point.** The blocker is the absence of geometry, per-record observation time,
and a valid measure, combined with the schema having no ADM3 aggregate column. Evidence
rules were not weakened to admit the source; nothing was written to the integration
store, model, scheduler, or Git.
