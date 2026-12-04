# Phase 2S — Source Review: Pergub Sulawesi Tengah No. 10/2019

Status: **SOURCE INSPECTED**. This is a source-eligibility review of an external
document against the existing Phase 2P/2Q evidence contract. No record was created,
no dictionary changed, no model or store touched.

---

## 1. Source identity

| Item | Value |
|---|---|
| Document | Peraturan Gubernur Sulawesi Tengah Nomor 10 Tahun 2019 |
| Title | Rencana Rehabilitasi dan Rekonstruksi Pascabencana |
| Download URL | `https://peraturan.bpk.go.id/Download/99583/PERGUB%20NOMOR%2010%20TAHUN%202019.pdf` |
| Retrieved | 2026-11-29 |
| HTTP response | `200`, 9 150 799 bytes, single PDF |
| Document type | Government regulation with attached master-plan annex (BAB I–X) |
| Event described | 28 September 2018 earthquake, tsunami and liquefaction, Provinsi Sulawesi Tengah (BAB I §1.1, PDF p.4) |
| Affected units | Kota Palu, Kabupaten Sigi, Kabupaten Donggala, Kabupaten Parigi Moutong (§1.4, PDF p.6) |

The document is the provincial government's post-disaster master plan. It reproduces
second-hand counts compiled by BNPB and the provincial Regional Office (Kanwil), not
a primary field census.

---

## 2. Tables examined

Page numbers below are the PDF page markers as extracted; the printed footer differs
(the page carrying Tabel II.9 is printed "21"). Tables are identified by number to
avoid page ambiguity.

### 2.1 Tabel II.8 — Kerusakan Rumah (Unit), PDF p.23

Source line as printed: *"Sumber: Data BNPB, November 2018"*.

| Kabupaten/Kota | Rusak berat | Rusak sedang | Rusak ringan | Jumlah |
|---|---:|---:|---:|---:|
| Palu | 13 069 | 4 969 | 47 635 | 65 673 |
| Sigi | 5 085 | 5 536 | 6 751 | 17 372 |
| Donggala | 11 106 | 5 283 | 8 964 | 25 353 |
| Parigi Moutong | 1 869 | 1 763 | 3 113 | 6 745 |
| Total | 31 086 | 17 551 | 66 463 | 115 103 |

Granularity: **kabupaten/kota (ADM3) only**. No village, no coordinate, no geometry.
These are housing-unit damage classes, not building objects.

### 2.2 Tabel II.9 — Kerusakan Bangunan Terdampak Likuifaksi Masif, PDF p.24

Source line as printed: *"Sumber: Data BNPB dan Kanwil Sulteng, 5 November 2018"*.

| No | Lokasi (as printed) | Jumlah |
|---:|---|---:|
| 1 | Desa Balaroa | 1 347 |
| 2 | Desa Duyu | 10 |
| 3 | Desa Petobo | 1 637 |
| 4 | Desa Mpanau | 105 |
| 5 | Desa Kabobona | 137 |
| 6 | Desa Langalesa | 187 |
| 7 | Desa Joo Oge | 172 |
| 8 | Desa Sibalaya | 125 |
| | Jumlah | 3 720 |

Granularity: **named location (village/kelurahan), single aggregate count**. No
coordinate, no geometry, no per-building record, no observer name, no per-village
inspection date. The only date is the compilation reference of the table (5 November
2018). Row sum equals the printed total (1 347+10+1 637+105+137+187+172+125 = 3 720).
The unit is *buildings*, not households (it counts "Duyu 10", too small to be a
residential household count for a populated kelurahan).

### 2.3 Tabel II.5 — Daftar Kelurahan/Desa dan Jumlah Bangunan Terdampak Likuifaksi, PDF p.20

Source line as printed: *"Sumber: Data BNPB, 26 Oktober 2018"*. Cross-reference only;
its counts are grouped by liquefaction *area* (Balaroa ±40 Ha, Petobo–Mpanau
±181.5 Ha, Jono Oge ±209.9 Ha, Sibalaya ±52.7 Ha) and use different spellings for the
same rows (`Langaleso`/`Jone Oge` here vs `Langalesa`/`Joo Oge` in II.9), though the
per-location numbers are identical (see §4).

### 2.4 Narrative liquefaction sections (§2.2.3.1–2.2.3.4, PDF p.18–20)

These give satellite-interpretation figures (LAPAN and OpenStreetMap), e.g. Balaroa
51.34 Ha / 1 364 damaged + 263 "possibly damaged" = 1 627 exposed; Petobo 175.64 Ha /
2 059 + 224 = 2 283; Sidera–Jono Oge 202.1 Ha / 412 + 277 = 689; Lolu 264.99 Ha / 211. The
document itself states, in §2.2.3 (PDF p.17):

> "...data indikatif yang perlu dilakukan verifikasi dengan data yang dilaporkan oleh
> Pemerintah Daerah dan BNPB sebagai lembaga terkait..."

The source explicitly labels its own satellite-derived building counts **indicative**
and pending government verification. They cannot serve as verified damage.

---

## 3. Fields actually available

| Field | Tabel II.8 | Tabel II.9 | §2.2.3 narrative |
|---|---|---|---|
| Location name | kabupaten/kota (full) | village name (full) | village/area name |
| Administrative code (ADM4) | no (ADM3 identity only) | **no** | no |
| Building/damage count | yes (by class) | yes (total only) | yes (damaged + possible) |
| Unit | houses | buildings | buildings (satellite) |
| Coordinate / geometry | no | no | extent hectares only |
| Observer (`verified_by`) | "BNPB" (institution) | "BNPB dan Kanwil Sulteng" (institution) | "LAPAN", "OSM" (institution) |
| Per-record observation date | no (month "November 2018") | no (compilation date 5 Nov 2018) | no |
| Record / document id | table number only | table number only | section number only |
| Event id | none (implied 28-09-2018) | none (implied 28-09-2018) | none (implied) |
| Damage-class breakdown | yes (berat/sedang/ringan) | **no** | partial (damaged/possible) |

Nothing in the document supplies building-level geometry, an individual inspection
record, or a per-village observation timestamp.

---

## 4. Internal consistency check

Cross-checking Tabel II.9 against Tabel II.5 and the §2.2.3 narrative:

| Location | Tabel II.9 | Tabel II.5 | §2.2.3 narrative |
|---|---:|---:|---:|
| Balaroa | 1 347 | 1 347 | 1 627 exposed (1 364 + 263) |
| Duyu | 10 | 10 | — |
| Petobo | 1 637 | 1 637 | 2 283 exposed (2 059 + 224) |
| Mpanau | 105 | 105 | — |
| Kabobona | 137 | 137 | — |
| Langalesa / Langaleso | 187 | 187 | — |
| Joo Oge / Jone Oge | 172 | 172 | 689 (Sidera–Jono Oge, 412 + 277) |
| Sibalaya | 125 | 125 | — |

**Document-internal contradiction (record, do not reconcile).** PDF p.23 calls the
liquefaction list "7 (tujuh) desa", yet Tabel II.9 enumerates 8 rows. That same page
quotes a provincial provisional housing figure of **68 451** units (Surat Gubernur
No. 910/691/BPBD), while Tabel II.8's BNPB total is **115 103**. The figure 106 127 is
*not* present in this document and must not be attributed to it.

Tabel II.9 and Tabel II.5 agree on the **compiled BNPB/administrative** figures. The
narrative satellite figures are larger because they include "possibly damaged" and a
broader exposure footprint. The document therefore carries **two distinct measurement
families** for the same locations, which must never be merged:

- administrative aggregate (II.9 / II.5): a count of affected buildings, source BNPB.
- satellite indicative estimate (§2.2.3): an interpreted exposure count, source LAPAN/OSM.

The names differ between tables for the same counts (`Langalesa`/`Langaleso`,
`Joo Oge`/`Jone Oge`), evidence that the table is a transcription of an external
compilation rather than a canonical administrative dataset.

---

## 5. Independence assessment

- **Against the CNN / xBD**: the counts originate from BNPB and the provincial Kanwil,
  an administrative authority separate from the xBD annotation that trained the model.
  The provenance is therefore independent of `sdss_cnn`. This is the document's main
  asset.
- **Against building-level verification**: it is **not** independent building-level
  evidence. It is an aggregate count with no building objects, no per-building
  observation, and no named individual verifier. The satellite component is declared
  indicative by the source itself.
- **Chain of custody**: BNPB → Kanwil Sulawesi Tengah → provincial master plan. The
  document is a secondary reproduction; the primary BNPB/BPBD records are not attached.

---

## 6. Coverage

| Question | Finding |
|---|---|
| Covers full Palu pilot? | No. Tabel II.9 covers only 8 liquefaction-affected locations. Tabel II.8 covers four kabupaten/kota as ADM3 totals. |
| Covers non-liquefaction tsunami/quake damage at village level? | No village-level record exists in the document. |
| Matches Phase 2Q villages? | Partial. Phase 2Q attributes points to 37 villages including Balaroa, Duyu, Petobo, Mpanau, Kabobona, Langaleso, Jono Oge. The document does **not** address the other ~30 Phase 2Q villages, and Phase 2Q's `Sibalaya*` villages carry no prediction points. |

The source is a **partial, liquefaction-focused** aggregate record, not a full-coverage
ground-truth layer.

---

## 7. Four evidence categories, kept separate

| Category | Present in source? | Represents |
|---|---|---|
| Official aggregate damage records | **Yes** — Tabel II.8 (ADM3, BNPB Nov 2018), Tabel II.9 (ADM4-level liquefaction building counts, BNPB + Kanwil 5 Nov 2018) | Government-compiled totals |
| Satellite-derived indicative building estimates | **Yes** — §2.2.3, LAPAN/OSM (Tables II.5 narrative) | Declared indicative; require government verification |
| CNN predicted damage points | No (project artifact; Phase 2Q: 10 913 cells over 37 villages) | Model output |
| Independently verified individual building damage | **No** | Requires per-building geometry + named verifier + observation time; absent |

The review treats these four as non-interchangeable and never merges them.
