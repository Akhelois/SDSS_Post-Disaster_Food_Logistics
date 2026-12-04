# Phase 2G — National Village and Settlement Coverage Audit

Documentation and offline verification only. **No live WorldPop request, no
quota probe, no national acquisition, no staging or publication, no write to
`backend/integration_store/`, no external dataset download.** Every count below
is the measured output of running the existing planner and a read-only boundary
audit over the frozen dataset `backend/data/batas_desa/IDN_Final_WGS84.parquet`.
Production code was not modified.

Scope corrected this phase: the target is **not Sepatin alone**. The acquisition
and validation scope is **all 81,912 Indonesian villages**, years **2020–2025**.

---

## 1. National village coverage validation

Boundary audit over the frozen dataset (`IDN_Final_WGS84.parquet`, GeoParquet,
1 row group, 81,912 rows):

| Check | Result |
|---|---|
| Rows in dataset | **81,912** |
| Unique, well-formed `ADM4_PCODE` (`^ID\d{10}$`) | **81,912** |
| Empty / malformed `ADM4_PCODE` | 0 |
| Duplicate `ADM4_PCODE` | 0 |
| Missing geometry | 0 |
| Empty geometry | 0 |
| Invalid geometry (`shapely.is_valid` false) | 0 |
| Non-polygon geometry | 0 |
| Geometry types | Polygon 78,857 · MultiPolygon 3,055 |
| Single boundary vintage (`validOn`) | `2020-04-01` for all 81,912 |
| CRS | EPSG:4326 (GeoParquet `geo` metadata + `.prj` WGS_1984) |
| Total village area | ≈ 1,891,077 km² |
| Villages whose area > 3,356 km² (two-year pixel budget) | 3 |
| Highest vertex count | `ID6403120001` (68,824); next `ID6403120004` (30,617) |

**Accounted in the acquisition plan.** Running `plan_batches` over all six years
(2020–2025) at both `batch_years=1` and `batch_years=2`:

| `batch_years` | `/batch` requests | `/population` fallbacks | isolated | distinct villages in plan | village-year capacity |
|---|---|---|---|---|---|
| 1 | 2,934 | 1 | 1 | **81,912** | 491,472 |
| 2 | 2,289 | 4 | 4 | **81,912** | 491,472 |

No village is silently excluded. Every one of the 81,912 `ADM4_PCODE` appears in
exactly one `/batch` or `/population` batch, so the plan can cover all
`81,912 × 6 = 491,472` village-year records.

---

## 2. Geometry validity and exception summary

No geometry *validation* exceptions exist (all polygons valid, non-empty, single
CRS, single vintage). The only per-village special handling is **acquisition
isolation**, driven by the vertex/pixel request limits, not by geometry defects:

| Village | Reason (from planner) | Handling |
|---|---|---|
| `ID6403120001` Sepatin | 68,824 vertices > 50,000 limit | `/population` fallback, disjoint-part chunks, summed |
| `ID6210011001` | Alone exceeds two-year request constraint (>3,356 km²) | `/population` fallback at `batch_years=2` |
| `ID6404020001` | Alone exceeds two-year request constraint | `/population` fallback at `batch_years=2` |
| `ID6501040004` | Alone exceeds two-year request constraint | `/population` fallback at `batch_years=2` |

At `batch_years=1` only Sepatin is isolated; the other three fit a one-year
batch. **These four (or one) are the complete set of special-handling villages —
identified individually, not "Sepatin only".** The runner already routes every
isolated desa through its `/population` fallback and refuses to publish if any
isolated feature has no row, missing entry, or recorded failure
(`runner.py` `_unaccounted_isolated` gate).

---

## 3. Settlement dataset availability and provenance

A repository-wide search for any settlement / built-up / urban / land-cover
raster or vector was performed (`*.tif`, `*.gpkg`, `*ghs*`, `*settle*`,
`*built*`, `*urban*`, `*worldcover*`, `*landuse*`, plus markdown mentions):

**No suitable settlement dataset exists in the repository.**

- The only rasterized data present are pre-disaster satellite PNG thumbnails
  under `backend/data/citra/input/` (ESRI World Imagery fallback tiles used by
  the frontend map, `main.py:58-60`). These are display tiles, not an
  authoritative, dated, licensed built-up footprint; they carry no per-village
  settlement classification and were not produced for settlement-overlap
  analysis.
- No GHSL / GHS-BUILT, no ESA WorldCover, no OSM building footprint, no
  settlement layer of any kind is present.
- No settlement dataset is referenced by `integration/coverage.py`,
  `integration/sources.py`, or the WorldPop modules.

**Consequence:** settlement presence **cannot yet be independently verified** in
this offline phase. Per the phase restriction, no external source is invented or
downloaded. Settlement overlap results are therefore **not produced** (see §4).

---

## 4. Settlement overlap results

**Not available — no settlement dataset exists (see §3).**

No overlap area per village, no "villages with settlement coverage", and no
"villages without detected settlement coverage" are reported. Reporting any such
figure would require either an in-repo settlement layer (absent) or a new
external download (forbidden this phase).

The design below is what the overlap audit **would** compute once an authorized
settlement layer is added; it is recorded here so the gap is explicit, not
silently skipped:

- For each `ADM4_PCODE`, intersect the village polygon with built-up pixels and
  record `settlement_area_km²` and `settlement_fraction_of_village`.
- Classify `has_detected_settlement` (intersection non-empty) vs
  `no_detected_settlement`.
- Keep the settlement footprint as a **separate** attribute; never replace the
  administrative polygon, and never treat settlement area as a population
  proxy (§5).

---

## 5. WorldPop population coverage validation requirements

The acquisition/validation logic must classify **every** `(ADM4_PCODE, year)`
into exactly one explicit status. The existing code already implements the
correct separation; the matrix (§7) must report it per village-year.

| Status | Meaning | Existing code evidence |
|---|---|---|
| `positive` | Valid positive estimate | `ingest.rows_for_response` row, `value > 0` |
| `zero` | Valid zero estimate (kept as `0.0`, never dropped) | `client._number` returns `0.0`; ingest keeps genuine `0.0` (`ingest.py:6`) |
| `nodata` | Returned year with `null`/non-finite value | `client._number` → `None`; ingest records `MissingValue(..., "null value in response")` |
| `missing_response` | Feature skipped by API | ingest `MissingValue(..., "feature skipped by API")` |
| `invalid_response` | Coverage/year mismatch, unparseable body | `client._accept` raises `CoverageError`/`YearCoverageError`; run refused |
| `failed` / `geometry_failure` | Batch failure or isolated geometry with no fallback row | `execution.failed` / `execution.isolated` ledger |
| `unaccounted` | Requested but no recorded outcome | `ingest.assert_exact_coverage` raises (hard refuse) |

### NoData versus zero handling

- `client._number`: `None`, `bool`, non-numeric, and non-finite (`NaN`/`inf`)
  all map to `None` → **`nodata`**, never `0`.
- Genuine numeric `0` maps to `0.0` → **`zero`**, preserved exactly.
- `ingest.rows_for_response` writes a row only for a non-`None` value; a `None`
  becomes a `MissingValue` (a value miss), never a zero-filled row.
- **Never convert NoData into zero. Never assume every village must have a
  positive estimate.** A valid zero and a NoData are distinct statuses and a
  village missing entirely is `missing_response`/`failed`, not zero.

---

## 6. National coverage matrix design

Keyed by `(ADM4_PCODE, year)`; expected maximum **81,912 × 6 = 491,472** records.
Each record carries exactly one status from §5. The matrix must be able to
report all of:

| Metric | Definition |
|---|---|
| Villages included in plan | distinct `ADM4_PCODE` in `/batch` + `/population` batches |
| Villages successfully acquired | villages with all 6 years `positive` or `zero` |
| Villages with positive estimates | any year `positive` (per-year counts also reported) |
| Villages with valid zero estimates | any year `zero` |
| Villages with NoData | any year `nodata` |
| Villages with failed / missing acquisition | any year `failed`/`missing_response`/`invalid_response` |
| Villages with settlement overlap | from §4, **currently unavailable** |
| Villages without detected settlement overlap | from §4, **currently unavailable** |
| Duplicate village-year keys | must be **0** (one row per key; runner refuses duplicates) |

**National acquisition is NOT complete unless every one of the 491,472
village-year keys has an explicit status and there are zero duplicate keys.**
`ingest.assert_exact_coverage` enforces the no-silent-drop half; the publisher
must additionally report the status split so a full NoData picture is visible
rather than inferred.

Current published state (unchanged this phase): `fact_population` holds **4
rows**, all `ID6403120001` Sepatin (years 2020–2023, positive: 3231.9 / 3249.8 /
3261.73 / 3279.87). Years 2024–2025 for Sepatin and all other 81,911 villages
are **not acquired** — the matrix is 4 / 491,472 filled. This is expected: no
national acquisition has been authorized.

---

## 7. Do not confuse settlement coverage with administrative coverage

- A village polygon contains forests, plantations, rivers, mountains, and other
  non-residential land; settlement is a strict subset at best.
- Population estimates are associated with the **administrative** boundary, not
  the settlement footprint.
- A village with no detectable built-up pixels is **not** automatically
  uninhabited (sparse/diffuse settlement below pixel detection, small area).
- A WorldPop estimate of `0` is **not** proof that no settlement exists.
- A settlement footprint does **not** represent the full village administrative
  area.
- Population, settlement footprint, and administrative boundary are kept as
  **three separate spatial concepts**; never substitute one for another.

---

## 8. Remaining limitations and blockers

1. **Settlement verification blocked** — no in-repo settlement layer; a new
   authorized dataset is required before §4 can be populated. This phase
   explicitly does not download one.
2. **National acquisition unexecuted** — 0 of 81,912 villages acquired beyond the
   4 Sepatin rows; 491,468 village-year keys remain `unaquired` (not NoData, not
   zero).
3. **Isolation coverage** — 1 (at `batch_years=1`) to 4 (at `batch_years=2`)
   villages require the `/population` fallback; a national run must retain the
   `_unaccounted_isolated` refusal gate so none is dropped.
4. **Year scope** — Sepatin is published for 2020–2023 only; 2024–2025 are not
   yet acquired and must be treated as `missing acquisition`, never zero.
5. **Zero vs NoData** — must be preserved end-to-end; the matrix must surface
   the split, not collapse it.
6. **Settlement ≠ population ≠ boundary** — three separate concepts; any future
   settlement layer must enrich, never replace, the boundary or the estimate.

**Stop point:** audit and documentation complete. No acquisition, staging,
publication, or code change was performed. Await explicit authorization.
