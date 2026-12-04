# Phase 2S — Primary Source Trace (PADAGIMO, SK 360/006, Wali Kota 050/237)

Status: **DOCUMENT TRACE COMPLETE**. Read-only investigation. No record admitted,
no `VerifiedDamageLedger`/`ImpactLedger` write, no schema/model/store/scheduler
change, no git action.

Companion verdict: `docs/PHASE2S_PRIMARY_SOURCE_ELIGIBILITY.md`.
The completed Pergub 10/2019 review (`docs/PHASE2S_SOURCE_REVIEW.md`,
`docs/PHASE2S_SOURCE_ELIGIBILITY.md`) is **not** repeated, revised, or superseded here.

---

## 1. Was the PADAGIMO report actually inspected?

**Yes — but the URL serves a slide deck, not the full final report.**

| Item | Value |
|---|---|
| Requested document | *Laporan Finalisasi Data dan Informasi Bencana Gempa Bumi, Tsunami dan Likuifaksi PADAGIMO di Sulawesi Tengah per 30 Januari 2019* |
| URL | `https://monitoring.skp-ham.org/wp-content/uploads/2020/04/Laporan-Finalisasi-Data-dan-Informasi-Bencana-Gempa-Bumi-Tsunami-dan-Likuifaksi-Padagimo-di-Sulawesi-30-Jan-2019.pdf` |
| HTTP | `200`, 709 656 bytes, `application/pdf`, no login/captcha needed |
| File | `scratch/phase2s/padagimo_jan2019.pdf` |
| sha256 | `ec107dd55f822ade94b0d8fb74be053086139d6e87a1673f12cdbd7603b58257` (identical on independent re-fetch) |
| PDF metadata | title `PowerPoint Presentation`, creator `Microsoft® PowerPoint® for Office 365`, created `2019-01-31T12:31:15+08:00` |
| Extent | 22 pages, all 16:9 slides |
| Sign-off | slide 22: "GUBERNUR SULAWESI TENGAH — Drs. H. LONGKI DJANGGOLA, M.Si" |

So the inspected artifact is the **finalisation *presentation*** delivered by the
Governor, dated one day after the 30 Jan 2019 reporting date. It contains summary
tables only. No annexes, no per-village tables, no underlying inventory.

---

## 2. What the deck actually says (exact slides)

### Slide 6 — `DATA KONDISI RUMAH`, "Sumber data … (30 Januari 2019)"

| Kab/Kota | Rusak Ringan | Rusak Sedang | Rusak Berat | Hilang | Total |
|---|---:|---:|---:|---:|---:|
| Palu | 17 293 | 12 717 | 9 181 | 3 673 | **42 864** |
| Sigi | 10 612 | 6 480 | 13 144 | 302 | 30 538 |
| Donggala | 7 989 | 6 099 | 7 290 | 75 | 21 453 |
| Parigi Moutong | 4 191 | 826 | 533 | 0 | 5 550 |
| **Total** | 40 085 | 26 122 | 30 148 | 4 050 | **100 405** |

Arithmetic checks: Palu row sums to 42 864; column and straddle totals both give
100 405. The `Hilang` column is a *separate* condition category, not a damage
grade in the assistance scheme.

### Slide 7 — `Pemberian STIMULAN` (defines what the numbers are used for)

- STIMULAN paid for homes graded Rusak Berat / Rusak Sedang / Rusak Ringan at
  **Rp 50 juta / Rp 25 juta / Rp 10 juta** per unit.
- Basis: Joint Meeting chaired by the Vice President, 5 Nov 2018 (Istana Wapres)
  and 11 Nov 2018 (Kantor Gubernur Sulteng).
- Cites **SK Gubernur 360/006/BPBD-G-ST/2019** as the instrument that fixes the data.
- Request to BNPB dated **11 Januari 2019**: Rp **2 539 450 000 000**. After the
  Bupati/Walikota meeting of **29 Januari 2019** the housing data changed and the
  request became Rp **2 557 550 000 000**.

Cross-check (computed): province totals × rates =
40 085×Rp 10 M + 26 122×Rp 25 M + 30 148×Rp 50 M = **Rp 2.561 T**, within 0.13 % of
the post-change request Rp 2.55755 T. This is direct evidence that the slide 6 counts
are the **quantity multiplied by the unit rate to derive the STIMULAN budget**, i.e.
the aid-allocation base, not an application or approval list.

### Slide 4 — `DATA KORBAN JIWA` (for context, not damage)

Same SK 360/006 is cited for fatality data; santunan Rp 15 juta/jiwa; after the
29 Jan 2019 meeting the count became 4 402 lives → Rp 66.03 bn.

### Slides 8–20

Huntara needs/progress, NGO huntara, health, education, worship facilities. **No
per-village housing table anywhere in the deck.**

---

## 3. Trace of each requested item

### 3.1 SK Gubernur Sulawesi Tengah No. 360/006/BPBD-G-ST/2019

| Property | Finding |
|---|---|
| Full title | Penetapan Data Korban Bencana Alam Gempa Bumi, Tsunami dan Likuifaksi Provinsi Sulawesi Tengah Tahun 2018 |
| Cited by | PADAGIMO deck slides 4 and 7 (secondary) |
| Date — claim A | **8 Januari 2019** (a Scribd reproduction of a *sister* SK, No. 360/039, lists 360/006/BPBD-G-ST/2019 "Tanggal 8 Januari 2019" in its *Mengingat* clause) |
| Date — claim B | **18 April 2019** (ANTARA, 2 Dec 2019: "Gubernur … menetapkan keputusannya nomor 360/006/BPBD-G-ST/2019 tanggal 18 April 2019") |
| Primary text obtained? | **No.** Not on `jdih.sultengprov.go.id` (query `q=360/006` returns no result set), no `peraturan.bpk.go.id` entry, no archive copy. |
| Attachments / underlying records obtained? | **No.** |

Two different dates circulate for the same SK number. One plausible reading is that
the SK was issued in January and **revised/fixed in April**, but the primary text is
needed to confirm; it is not assumed here.

The April figure reported for that SK: Palu rumah **RB 11 603, RS 15 917, RR 21 078
= 55 102 unit** — *not* the 42 864 of slide 6.

### 3.2 Original attachments / underlying damage records of 360/006

Not located. No public copy of the *lampiran* (the per-region list that the SK
"menetapkan") exists in any portal checked. Access requires a formal request to
BPBD Provinsi Sulawesi Tengah / Biro Hukum Setdaprov.

### 3.3 Surat Wali Kota Palu No. 050/237/Bappeda/2019

| Property | Finding |
|---|---|
| Title (as cited) | data kondisi bangunan akibat gempa bumi tsunami dan likuefaksi di Kota Palu (tahap III tahun 2019) |
| How known | ANTARA (2 Dec 2019; also 9 Dec 2019) and Pemkot Palu social-media posts; **not** in the PADAGIMO deck (zero occurrences of `050`, `237`, `Bappeda` in its text) |
| Figures reported | 55 102 unit: RB 11 603 / RS 15 917 / RR 21 078 |
| Stated basis date | after the April 2019 transition→recovery phase |
| Primary text obtained? | **No.** A *Keputusan Wali Kota* (not a mere letter) per the news wording; not on `jdih.palukota.go.id` search. |

Note the naming: `050/237/Bappeda/2019` vs the equally-cited surat
`360/2630/Bappeda/2019` (2 Dec 2019, the stimulan-recipient submission, plus a
15 965-unit residual: RB 1 910 / RS 4 512 / RR 9 503). These are two different
Palu documents.

### 3.4 Original BPBD Kota Palu building-condition inventory

Not obtained, and **not published**. By the source's own description the Palu data
was matched/reconciled against residents' **NIK** ("disesuaikan dengan Nomor Induk
Kependudukan"), which implies a record-level (household/building) file exists
somewhere. That file is not in the public domain and would need an authorised
request to Bappeda/BPBD Kota Palu.

### 3.5 SK Wali Kota Palu No. 360/775/BPBD/2020

| Property | Finding |
|---|---|
| Any trace? | **None.** No hit on web search, JDIH Palu, JDIH Sulteng, BPK, or ANTARA. |
| Relationship to the 2018 assessment | **Cannot be established.** Per the task rule, it is dropped from consideration. |

---

## 4. Snapshot sequence for Palu (record, do not reconcile)

| Snapshot | Instrument / source | Palu houses | Date |
|---|---|---:|---|
| A | Pergub 10/2019 Tabel II.8 (BNPB) | 65 673 (incl. grades, no `Hilang`) | Nov 2018 |
| B | PADAGIMO slide 6 | 42 864 (RR 17 293 / RS 12 717 / RB 9 181 / Hilang 3 673) | data as of 30 Jan 2019 |
| C | SK Gubernur 360/006 (April-dated report) | 55 102 (RB 11 603 / RS 15 917 / RR 21 078) | after April 2019 |
| D | Surat Wali Kota 360/2630/Bappeda/2019 residual | +15 965 (RB 1 910 / RS 4 512 / RR 9 503) | 2 Dec 2019 |

These are **four different administrative snapshots** with different definitions
(A has no `Hilang`; B includes `Hilang`; C/D are the stimulan-designation basis). They
must not be merged, averaged, or used to replace one another. Snapshot B is not a
"revision of" A — different reporting cut, different categories.

---

## 5. Are the Palu figures building-level or aggregate?

**Aggregate only, at kabupaten/kota level.** Every figure in the inspected deck and
in every intermediate report located is a count with no per-building identity:
no coordinates, no geometry, no parcel/building ID, no per-kelurahan breakdown in
the public artifacts. Building-level detail can only exist in the unretrieved
BPBD Kota Palu inventory (§3.4).

---

## 6. Does access require formal authorisation?

| Artifact | Status |
|---|---|
| PADAGIMO deck | Public, no auth. |
| SK 360/006 + lampiran | Not published; formal request (BPBD Prov. Sulteng / Biro Hukum) required. |
| Keputusan Wali Kota 050/237/Bappeda/2019 | Not published; formal request (Bappeda Kota Palu) required. |
| BPBD Kota Palu building inventory | Not published; formal request required, likely with data-protection conditions (NIK-linked). |
| SK Wali Kota 360/775/BPBD/2020 | No public existence found. |

No scraping, login bypass, or unauthorised access was used.

---

## 7. Exact next document needed

To move from secondary aggregate to primary record, obtain **either**:

1. **Keputusan Gubernur Sulawesi Tengah No. 360/006/BPBD-G-ST/2019 beserta
   lampiran** (the per-kabupaten/kota data list) — from BPBD Provinsi Sulawesi
   Tengah or `jdih.sultengprov.go.id`; and
2. **Keputusan Wali Kota Palu No. 050/237/Bappeda/2019 beserta lampiran** (building
   condition data, Tahap III 2019) — from Bappeda Kota Palu.

Only if either *lampiran* turns out to be recorded per building (with location or
geometry) does a building-level evidence path open. If both are again only
per-kabupaten aggregates, the source remains aggregate-only.
