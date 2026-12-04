# Phase 2C — Official Source Discovery

Scope: find and verify official/licensed **population** and **household (KK)**
sources that carry a geographic identifier joinable to the authoritative desa
key `ADM4_PCODE`. This document records *what was found and verified*, with the
exact evidence, and what is blocked. It does not recommend values; it states
source facts.

Source facts are separated from recommendations. Every claim below was checked
against a live endpoint, a downloaded file, or the repository's own data on
2026-11-26.

---

## 1. The join key, and why it constrains every source

The authoritative desa registry is
`backend/data/batas_desa/IDN_Final_WGS84.parquet`:

| fact | value |
|---|---|
| rows (desa) | 81,912 |
| unique `ADM4_PCODE` | 81,912 (0 duplicates) |
| provinces / kabupaten / kecamatan | 34 / 522 / 7,069 |
| boundary `validOn` | `2020-04-01` (single value) |
| code numbering | **BPS** ordering |

The registry uses **BPS** province/regency numbering. This is not a defect —
it is one of two Indonesian administrative numbering schemes in current use.
The other is **Kemendagri**.

Evidence of the split (both verified live):

- Registry row `ADM1_PCODE = ID11` is **Aceh**, and `ID11.01 = Simeulue`
  under BPS numbering.
- `https://wilayah.id/api/regencies/11.json` returns `keys=['data','meta']`
  and its first regency is `{'code':'11.01','name':'Kabupaten Aceh Selatan'}`
  — that is **Kemendagri** numbering.

So a source published with Kemendagri codes (`11.01` = Aceh Selatan) cannot be
joined to `ADM4_PCODE` (`11.01` = Simeulue) without an **authoritative
BPS↔Kemendagri crosswalk**. Name-only joins are prohibited by project policy
and are not a substitute.

---

## 2. Population sources investigated

| source | publisher | geographic codes | joinable to `ADM4_PCODE`? | status |
|---|---|---|---|---|
| **WorldPop** `/batch` | WorldPop / Univ. of Southampton | submits our own `ADM4_PCODE` geometry | yes (we supply the geometry) | **VERIFIED** |
| **WorldPop** `/population` | WorldPop / Univ. of Southampton | submits our own geometry | yes (we supply the geometry) | **VERIFIED** |
| Aceh opendata desa population | Pemerintah Aceh | **Kemendagri** (`kode`/`wilayah_id`) | **no** — no BPS crosswalk | **BLOCKED** |
| Jawa Tengah opendata desa population | Pemerintah Jateng | **Kemendagri** | **no** | **BLOCKED** |
| Kalimantan Timur opendata desa population | Pemerintah Kaltim | **Kemendagri** | **no** | **BLOCKED** |
| Kubar "Penduduk Desa" workbook | Pemkab Kutai Barat | **no code column** | **no** — name-only | **NOT SUITABLE** |

### 2.1 WorldPop (verified)

- Live contract read from `https://api.worldpop.org/v3/health` and
  `https://api.worldpop.org/v3/openapi.json` (API v3.0.0).
- Release: **R2025A v1.0**, DOI `10.5258/SOTON/WP00839`, licence **CC BY 4.0**.
- Reference years: 2015–2030 (`limits.first_year`, `limits.last_year`).
- Access: anonymous, no key, **1000 requests/day**, 60 req/min, 3 concurrent.
- Formats accepted by `/population`: Polygon, MultiPolygon, Feature, or
  FeatureCollection at EPSG:4326.
- Semantics: `total_population` is the population of the polygon **union**;
  per-part `polygons[]` overlap-count where parts overlap, so a per-part sum is
  exact only for disjoint parts.
- Measurement type: **modelled estimate**. Never real-time, never a count.

This is the only population source that joins cleanly to `ADM4_PCODE`, because
the join is geometric — we submit our own registry geometry and receive a
number per `ADM4_PCODE`, so no external coding scheme is involved.

### 2.2 Provincial opendata (blocked)

Aceh, Jawa Tengah and Kalimantan Timur publish desa-level population/KK, but
their records carry **Kemendagri** codes. Example evidence: Aceh record
`1101012001` = Keude Bakongan arrives in a `kode`/`wilayah_id` field, not a
BPS desa code. `wilayah.id` village records likewise expose only the
Kemendagri `code` plus `wilayah_id` — there is no BPS desa code there, so it is
not a crosswalk authority either.

Blocked until an authoritative BPS↔Kemendagri desa crosswalk is obtained and
verified. Fabricating or reconstructing one is prohibited.

### 2.3 Kubar workbook (not suitable)

`backend/scratch/phase2c_src/kubar_penduduk_desa.xlsx`, Sheet1 `A1:F14`:

`No | Kampung-Village | LUAS WILAYAH Area Km2 | JUMLAH PENDUDUK Population Jiwa |
KEPADATAN PENDUDUK Density | Catatan`

12 villages, one kecamatan, **no geographic code column**. Name-only — cannot
be joined by code and is not usable for this pipeline.

---

## 3. Household (KK) sources investigated

| source | scope | BPS↔Kemendagri mapping | status |
|---|---|---|---|
| Dukcapil KK — Jawa Barat (existing C6) | 27 kab, 2020/2022/2023 | **implicit**, per-row (`bps_kode` + `kemendagri_kode` both present) | usable within Jabar only |
| Dukcapil KK — Demak (existing C6) | 1 kab workbook | needs custodian-verified crosswalk | **withheld** |
| National KK publication | — | — | **not located** |

The Jabar KK set is the only desa KK source with both `bps_kode` and
`kemendagri_kode` on the same row, giving an implicit crosswalk *within Jabar*.
Constraint retained from C6: keep 2020/2022/2023 separate, 2021 stays missing
(no valid source found), Demak withheld. No national KK publication was found.

KK is a household count. It must never be converted to population or combined
with WorldPop.

---

## 4. Access status carried forward

Matches `backend/integration/sources.py:SOURCE_ACCESS`:

| source | access |
|---|---|
| `worldpop` | VERIFIED |
| `dukcapil` | REQUIRES AUTHORIZATION |
| `inalogpal_sadd` | REQUIRES AUTHORIZATION |
| `sadd_reference` | REQUIRES AUTHORIZATION |

---

## 5. Summary

- Population joinable to `ADM4_PCODE`: **WorldPop only** (geometric join).
- Provincial desa population/KK: **blocked** (Kemendagri codes, no BPS crosswalk).
- Kubar workbook: **not suitable** (no code).
- National KK: **not found**; Jabar is the only desa-level KK with an implicit
  crosswalk, and only within Jabar.
