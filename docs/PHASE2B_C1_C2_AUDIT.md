# Phase 2b — C1 + C2 Data Contract & Row-Level Provenance Audit

Status: **audit only, read-only.** No source file, dataset, model, output, store
document, or application service was modified. No external API was called. No
training or inference ran. Nothing was staged, committed, pushed, or restored.

Audit date: 2026-11-25 (Asia/Jakarta). Repository HEAD: `3b5525c5` (branch `main`).

Each claim is labelled **(verified)**, **(recommendation)**, or **(assumption)**.

---

## 1. Executive summary

1. **C1 is blocked by two lines of one spec and one validator.** `POPULATION`
   declares `numeric={"value": ("int", 1)}` *(verified:
   `backend/integration/sources.py:87`)*. The `int` validator rejects a
   non-integral float and the `minimum=1` rejects `0`. Both are real WorldPop
   outputs (`3156.06`, `0.0` — `docs/PHASE2B_WORLDPOP_AUDIT.md` §3/T9).
   Probes confirmed: `3156.06` → `'value' must be a whole number`;
   `0` → `'value' must be >= 1` *(verified, live probe of `validate_rows`)*.
2. **`0`, `null`, and missing are all currently indistinguishable in the store
   sense** — all three are rejected by `_require_int`/`_require_number`, and no
   row-level field records *why* (*verified: `backend/integration/validation.py:145-179`*).
   Nothing silently coerces 0 to missing today, so the "0 read as missing"
   defect is confined to the application path (`backend/services/logistics.py:82`),
   not the integration store.
3. **C2 has no home.** Provenance is enforced and written **once per published
   document** (`meta.provenance`), never per row *(verified:
   `backend/integration/store.py:262-292`; `sources.py:157-177`)*. Extra row keys
   survive staging and validation untouched but are **unvalidated** *(verified
   probe: `release`, `retrieved_at_utc` passed through with no check)*.
4. **The primary key already separates sources and years.** `(admin_code,
   source, year)` lets WorldPop, Dukcapil and `sadd_reference` coexist for one
   `ADM4_PCODE` and one year *(verified: `sources.py:83`; probe: two sources,
   same village/year → both valid)*. There is no row-level place for a release
   string or retrieval timestamp, and no conflict rule for two rows differing
   only by release.
5. **No store has ever been published.** `backend/integration_store/` does not
   exist *(verified: `ls` fails)*, so **there is no existing published dataset to
   migrate**. C2 is an additive contract extension, not a data rewrite.
6. **C7 is in the working tree, not in HEAD.** `git log -1` = `3b5525c5`; the
   C7 relabelling lives in uncommitted diffs to
   `backend/services/logistics.py` and three frontend files *(verified:
   `git diff --stat`)*. C1/C2 implementation must not revert those.

**Recommendation: GO WITH CONDITIONS.** The contract change is small and
additive, the store is empty, and the existing 29 Phase 2a tests pass unchanged
*(verified: `Ran 29 tests ... OK`)*. Conditions are in §11 and §12.

---

## 2. Current schema and validation findings

### 2.1 Population contract (as found)

| Property | Value | Location |
|---|---|---|
| Dataset name | `fact_population` | `sources.py:87` |
| Primary key | `(admin_code, source, year)` | `sources.py:83` |
| Geography levels | `adm4, adm3, adm2, adm1` (finest present wins) | `sources.py:84`; `validation.py:125-132` |
| Required text | `source` | `sources.py:85` |
| Numeric | `year: ("int", 1900)`, `value: ("int", 1)` | `sources.py:87` |
| Normalizers | `source → lower`, `unit → lower` | `sources.py:88` |
| Allowed `source` | `worldpop`, `dukcapil`, `sadd_reference` | `sources.py:89-91` |
| Expected unit | `people` | `sources.py:92` |
| Provenance required (document level) | `source`, `dataset_version`, `importer` | `sources.py:62-66`, `157-177` |

### 2.2 Validation pipeline

`validate_rows` (`validation.py:191-271`) applies, per row:
geography check against `DesaRegistry` → required text → numeric kind/range →
normalizers → allowed values → unit match → per-batch primary-key uniqueness.
Failures become `RowError`s; any error makes the batch non-publishable
(`ValidationResult.ok` property, `validation.py:59-61`).

Numeric validators:
- `_require_int` (`validation.py:145-162`): rejects booleans, rejects non-integral
  floats (`value != int(value)`), rejects `< minimum`, rejects `nan`/`inf`.
- `_require_number` (`validation.py:165-179`): accepts floats, rejects booleans,
  rejects `< minimum`, rejects `nan`/`inf`.

### 2.3 Verified behaviour of the current contract

Probed against the live `POPULATION` spec, `registry=None`:

| Input | Result | Exact message |
|---|---|---|
| `value: 3156.06` | **rejected** | `'value' must be a whole number, got 3156.06` |
| `value: 0` | **rejected** | `'value' must be >= 1, got 0` |
| `value: null` | **rejected** | `missing required field 'value'` |
| missing `value` | **rejected** | `missing required field 'value'` |
| `value: "3156.06"` | **rejected** | `'value' must be an integer, got '3156.06'` |
| `value: -1` | **rejected** | `'value' must be >= 1, got -1` |
| `value: true` | **rejected** | `'value' must be an integer, got boolean` |
| `value: nan` / `inf` | **rejected** | not a whole number |
| `source: "bps"` | **rejected** | not in `['dukcapil','sadd_reference','worldpop']` |
| `year: 2031` | **accepted** | *(no upper bound; see §3.4)* |

*(all verified by direct probe, 2026-11-25)*

---

## 3. Decimal and zero-value compatibility

### 3.1 What WorldPop actually returns

The Phase 2b WorldPop audit records real responses of `3156.06` and `0.0`
(`docs/PHASE2B_WORLDPOP_AUDIT.md` §3, §6.2, T9). The current `int` contract
rejects both *(verified above)*.

### 3.2 Rounding is lossy and must not be silent

Coercing `3156.06 → 3156` changes the value. Under the present contract that
would only happen *outside* the store (the application layer), which is worse:
an unrecorded rounding that the stored provenance cannot expose. **Recommendation:
store a float and preserve the exact decimal the API returned.**

### 3.3 JSON float round-trip

`json.dumps(3156.06)` → `"3156.06"` and `json.loads` returns an equal float
*(verified)*. The published document is `json.dumps(..., indent=1, sort_keys=True)`
(`store.py:262-292`) so precision is preserved modulo IEEE-754 doubles, which is
sufficient for a 2-decimal population estimate. The 32-bit-float caveat only
matters if a future writer truncates; none does today.

### 3.4 Year bounds are absent

`year` has a lower bound of 1900 and **no upper bound**; `year: 2031` validates
*(verified)*. WorldPop v3 covers 2015–2030 and rejects out-of-range years
server-side (audit §3.4). **Recommendation:** do not add a hard upper bound to
the shared spec (it would reject future Dukcapil years), but enforce the
WorldPop 2015–2030 window in the *importer*, where the release is known.

---

## 4. Missing / null semantics

### 4.1 Current behaviour

- `null`, absent, and empty-string `value` all raise `missing required field`
  *(verified)*.
- `0` raises the min-bound error, not a missing error — but the stored row has
  no field that distinguishes "rejected because zero" from "rejected because
  absent" after the fact; both are simply `RowError`s.
- There is **no** `population_status` / `validation_status` row field. The
  distinction `measured | estimated | unavailable | zero` is not representable
  *(verified: no such field in `sources.py` or `validation.py`)*.

### 4.2 What must change

Three states must be distinguishable in the stored row *(recommendation)*:

| State | Row representation |
|---|---|
| Measured/estimated value present (incl. `0.0`) | `value` is a finite number; `population_status ∈ {measured, estimated}` |
| Genuinely unavailable | no row emitted **or** `value` absent with `population_status = "unavailable"` |
| Invalid input | rejected at validation, never stored |

**Recommendation:** do **not** store `value: null` rows. An unavailable value is
best represented by the *absence* of a `worldpop` row plus a provenance note in
the batch meta; storing `null` invites downstream `null+number` arithmetic
failures. If a future consumer needs an explicit "known absent" marker, add it
as metadata, not as a row with `null` value.

### 4.3 The application-layer defect is separate

`backend/services/logistics.py:80-92` uses `if wp_pop is not None and wp_pop > 0`
*(verified in working tree)*. `0.0` therefore falls through to the `KK × 4`
branch and is labelled `Estimasi KK`. That is correct attribution for the
fallback but means a real WorldPop zero is never surfaced. This is a C7/C8
consumer concern, **out of scope for C1/C2 row storage**, but it must be
reconciled when stored WorldPop rows are wired into scoring (§8.4).

---

## 5. Proposed row-level provenance contract

### 5.1 Where provenance lives — decision

Provenance belongs **both** places, with different scopes *(recommendation)*:

- **Inside each row** — anything that can differ *per (village, year, source)*:
  `data_year` (already the `year` key), `release`, `retrieved_at_utc`,
  `endpoint`, `request_id`, `response_sha256`, `geometry_sha256`,
  `boundary_vintage`, `population_status`, `precision`.
- **Document-level `meta.provenance`** — anything constant for the batch:
  `license`, `citation_doi`, `importer`, `dataset_version`, `source`.

Rationale *(verified foundation)*: the batch provenance block is written once in
`_write_published()` (`store.py:262-292`) and cannot vary per row; a 16-year
sync in one document has 16 distinct `data_year`s but one `license` and one
`citation_doi`. Duplicating license/DOI into 81,912 rows would add ~60 bytes/row
for information that is provably constant.

### 5.2 Field classification

| Field | Scope | Class | Reason / source |
|---|---|---|---|
| `source` | PK **and** meta | **Required** (exists) | already enforced by `allowed_values` |
| `data_year` | PK (`year`) | **Required** (exists) | already in primary key |
| `release` | row | **Required** for WorldPop | `/v3/catalog.release`; a value cannot be attributed to a release otherwise (`docs/PHASE2B_WORLDPOP_AUDIT.md` §5.1) |
| `retrieved_at_utc` | row | **Required** for WorldPop | importer clock; absent from API (§5.1) |
| `endpoint` | row | **Required** for WorldPop | `/batch` vs `/population` vs `/point` give differently-shaped numbers (§6.2) |
| `request_id` | row | **Optional** | only present on some responses; `x-request-id` *(audit §6.2)*. Record when present, do not fabricate. |
| `response_sha256` | row | **Required** for WorldPop | proves the number was not edited after receipt (§6.2) |
| `geometry_sha256` | row | **Required** for WorldPop | proves which boundary produced the value; must hash the *simplified* ring actually sent (§9.2) |
| `boundary_vintage` | row | **Required** for WorldPop | `validOn 2020-04-01` (audit §4). Populated from the parquet metadata, not invented. |
| `license` | meta | **Required** for WorldPop | `CC BY 4.0` (audit §3.1) |
| `citation_doi` | meta | **Required** for WorldPop | `10.5258/SOTON/WP00839` (audit §3.1) |
| `validation_status` | row | **Required** | importer/validator result; distinguishes accepted vs flagged |
| `population_status` | row | **Required** | `measured | estimated` for WorldPop (see §5.3) |
| `precision` | row | **Optional** | declares float vs rounded; omit when the raw decimal is preserved |
| `importer`, `dataset_version` | meta | **Required** (exists) | current `provenance_required` |
| Dukcapil-only: `publication_period`, `semester` | row | **Requires further investigation** | belongs to `fact_households`; Dukcapil population rows need their own vintage fields — not resolvable without authorization |

### 5.3 `population_status` values

WorldPop only publishes **modelled estimates** (audit §3.1: "constrained
estimates"), never a census count. Therefore for `source=worldpop`:

- `estimated` — the normal state.
- `measured` — **not applicable** to WorldPop; reserve for Dukcapil.
- `unavailable` — no row emitted (§4.2).

Do not invent a `measured` WorldPop row. **Recommendation:** make
`population_status` a required enumerated row field; the importer sets it,
`validation` enforces the enum.

### 5.4 Do not invent metadata

`request_id` is the clearest case: it is not guaranteed on every response
(audit §6.2). Leave it optional and record `null`/absent rather than a
placeholder. `boundary_vintage` must come from the parquet, `release`/`license`/
`citation_doi` from `/v3/catalog` captured at sync time — never typed by hand.

---

## 6. Source separation assessment

| Source | Dataset | Data type | Status |
|---|---|---|---|
| WorldPop | `fact_population` `source=worldpop` | modelled gridded estimate | VERIFIED (`sources.py:143`) |
| Dukcapil population | `fact_population` `source=dukcapil` | administrative count | REQUIRES AUTHORIZATION |
| Household-derived | `fact_households` (KK) then `KK × 4`/`× 4.5` at *scoring* time | derived, not stored as people | — |
| InaLogPal/SADD | `fact_needs` | requirement estimate | REQUIRES AUTHORIZATION |
| SADD reference | `fact_population` `source=sadd_reference` | reference population | REQUIRES AUTHORIZATION |

Findings *(verified)*:
- Sources are separated **by the `source` column in the primary key**
  (`sources.py:83`; probe: WorldPop + Dukcapil, same village & year, both valid).
- Household-derived estimates **never enter `fact_population`**: `fact_households`
  enforces `unit=kk` and refuses `people` (`sources.py:107-115`;
  `test_unit_conflation_is_refused`). The `KK × 4` figure is computed at scoring
  time (`logistics.py:80-92`) and is **not stored anywhere**.
- **Gap (recommendation):** nothing structurally prevents a future code path from
  writing a `KK × 4` value as a `source=worldpop` row. C1/C2 should add an
  invariant: `source=worldpop` rows must carry `release` + `geometry_sha256` +
  `population_status=estimated`, which a derived value cannot forge.

Conclusion: separation is **sound at the key level** and needs no change beyond
enforcing the provenance fields that make forgery of a WorldPop row impossible.

---

## 7. Storage and migration impact

### 7.1 No existing published data

`backend/integration_store/` **does not exist** *(verified)*. There is no
`published/fact_population.json` to migrate or break. C2 is therefore an
additive contract change with **zero migration cost** for population.

### 7.2 Format version

`FORMAT_VERSION = "2a.1"` (`store.py:38`) is written into every document meta.
Adding row-provenance fields changes the *document shape* but not the storage
mechanism. **Recommendation:** bump to `"2b.1"` and record the required
provenance profile in `meta.spec`. Do **not** bump for Dukcapil-only datasets.

### 7.3 Serialization precision

Published with `indent=1, sort_keys=True` (`store.py:262-292`). Floats
round-trip exactly for 2-decimal values *(verified)*. The canonical hash
`_canonical_hash` (`store.py:45-50`) serialises **unstaged** raw rows with
`sort_keys=True`; a float `3156.06` and int `3156` hash differently, so a
re-import that changes type is correctly detected as a different payload.

### 7.4 Duplicate detection interaction

`publish_batch` skips on `payload_sha256` equality (`store.py:195-260`,
`_same_payload`), and `published_index` maps PK → batch id (`store.py:176-183`).
Adding `release` to the row does **not** change the PK, so a same-year/same-source
row from a **new release** will collide on the primary key inside a batch and be
rejected as a duplicate unless the key is extended *(recommendation)*:
either (a) add `release` to the PK, or (b) keep the PK and treat release as a
row attribute overwritten on full re-sync. The WorldPop audit (§7.2) recommends
*full re-sync on release change*, which makes (b) sufficient and avoids a 16×
row explosion. **Recommendation: (b)** — keep PK, overwrite on full re-sync,
record `release` per row so the value's provenance is still exact.

### 7.5 Backup / restore

`_backup_document` / `restore` copy whole documents (`store.py:294-364`). They
are shape-agnostic and need no change; row provenance is carried in the document
verbatim. **Verified**: `test_backup_and_restore` exercises the mechanism.

### 7.6 Size

Per the WorldPop audit §10, full provenance is ~659 B/row → ~54 MB/year,
~864 MB/16 years *(estimated)*. Not a constraint; a bounded backup retention
is the only operational note.

---

## 8. Compatibility risks

| # | Risk | Verified / assumed | Impact | Mitigation |
|---|---|---|---|---|
| X1 | Changing `value` to `number` breaks consumers expecting int | verified: no population rows published; `fact_households` keeps `int` | low | scope the change to `POPULATION` only |
| X2 | Row-provenance fields added as **required** would reject legacy fixtures/tests that omit them | verified: no population fixture exists in `tests/` | low | add provenance tests with complete fixtures; keep household/needs specs untouched |
| X3 | Release/year collision on full re-sync | verified PK has no `release` | medium | overwrite-on-re-sync (§7.4 option b) |
| X4 | C7 attribution regression | verified C7 is uncommitted (`git diff`) | high if reverted | C1/C2 touch only `integration/`; never edit `services/logistics.py` or frontend |
| X5 | `0.0` still dropped by the application scorer | verified `logistics.py:82` uses `> 0` | medium | explicit C8 follow-up; out of C1/C2 storage scope, flag in §12 |
| X6 | Float drift across platforms | verified JSON round-trips double | negligible | keep raw decimal; do not pre-round |
| X7 | `request_id` claimed when absent | — | data-integrity | mark optional; never fabricate |
| X8 | Scheduler / store path assumptions | verified `integration_store/` absent; env `SDSS_INTEGRATION_STORE` | low | no change needed |

**No risk to `backend/output/`, no risk to models, no risk to the C7 diff** if
the implementation is confined to `backend/integration/sources.py`,
`backend/integration/validation.py`, and new tests.

---

## 9. Existing test coverage

Baseline: `python -m unittest discover -s tests -p 'test_phase2a.py'` →
`Ran 29 tests ... OK` *(verified, 2026-11-25)*.

Population-relevant coverage **today: none.** *(verified: `rg fact_population
tests/*.py` → no hits)*. All 29 tests exercise `fact_households` or infrastructure.

| Existing test | Covers | Gap for C1/C2 |
|---|---|---|
| `ValidationTest.test_invalid_values_are_rejected` | negative `int` rejected | population decimals/zero not tested |
| `ValidationTest.test_missing_required_field_is_detected` | missing `period` | missing/`null` `value` not tested |
| `ProvenanceAndVersionTest.test_provenance_is_persisted` | document-level provenance | row-level provenance not tested |
| `ProvenanceAndVersionTest.test_missing_provenance_never_publishes` | document provenance gate | row-level gate not tested |
| `PublicationSafetyTest.*` | dup/backup/restore | shape-agnostic; will pass unchanged |
| `NoExternalAccessTest` | no network | protects C1/C2 from accidental API calls |

`test_missing_required_field_is_detected` and `test_invalid_values_are_rejected`
use `fact_households`, so **they will not break** when `POPULATION` changes
*(verified by reading the fixtures)*.

---

## 10. Proposed additional test matrix (C1 + C2)

New file `backend/tests/test_phase2b_c1_c2.py`, reusing `StoreCase` fixtures with
a synthetic `fact_population` fixture set. Each row below becomes one test.

| # | Test | Expected |
|---|---|---|
| 1 | Decimal WorldPop value `3156.06` | accepted, stored value `== 3156.06` |
| 2 | Genuine zero `0.0` | accepted, stored value `== 0.0`, `population_status="estimated"` |
| 3 | Missing `value` | rejected, field `value`, message "missing required" |
| 4 | `null` value | rejected, field `value` |
| 5 | Negative `-1` | rejected, min bound |
| 6 | Non-numeric `"abc"` | rejected, not a number |
| 7 | Two sources (worldpop + dukcapil) same village/year | both accepted, distinct PK |
| 8 | Two WorldPop years (2024, 2025) same village | both accepted |
| 9 | Full provenance present | accepted, all fields persisted on the row |
| 10 | Missing optional metadata (`request_id` absent) | accepted, `request_id` not fabricated |
| 11 | Invalid source (`bps`) | rejected, enum error |
| 12 | Duplicate PK inside batch | rejected, `primary_key` duplicate |
| 13 | Serialization round-trip: stage → publish → read | value bit-identical to input |
| 14 | Stage→publish preserves row provenance | published row has `release`, `geometry_sha256`, etc. |
| 15 | Missing **required** row provenance (no `release`) for WorldPop | rejected (row-level gate) |
| 16 | `source=worldpop` without `population_status=estimated` | rejected (forgery guard, §6) |

Optional: a property test that `float` values `0.01..99999.99` round-trip
exactly through stage→publish→read.

---

## 11. Recommended implementation sequence

1. **Spec change (C1).** `sources.py:87` → `numeric={"year": ("int",1900),
   "value": ("number", 0.0)}`. Add `precision` handling only if rounding is
   chosen (recommended: no rounding). *(1 line)*
2. **Row-provenance contract (C2).** Extend `DatasetSpec` with a
   `row_provenance_required: tuple[str,...]` and `row_provenance_enums` (mirroring
   `provenance_required`), default `()` so household/needs are unaffected. Set
   `POPULATION.row_provenance_required = ("release","retrieved_at_utc","endpoint",
   "response_sha256","geometry_sha256","boundary_vintage","population_status")`
   and `row_provenance_enums={"population_status": {"measured","estimated"},
   "validation_status": {"valid","flagged"}}`.
3. **Validation (C2).** In `validate_rows` (`validation.py:191-271`) add a
   per-row loop after numeric checks that enforces `row_provenance_required`
   and `row_provenance_enums`, raising `FieldError` with the field name. Also add
   `population_status` as a required text field in the population spec if kept
   in `required_text`.
4. **Document meta (C2).** Add optional `meta.spec.row_provenance_required`
   in `_write_published` (`store.py:262-292`) so the document self-describes its
   provenance profile. Bump `FORMAT_VERSION` to `2b.1`.
5. **Tests.** Add `test_phase2b_c1_c2.py` covering §10 rows 1–16; re-run the
   existing 29 to prove no regression.
6. **Importer (later phase, not this task).** `worldpop/ingest.py` fills the row
   fields from the response and `/v3/catalog`. That work is outside C1/C2.

Each step is independently revertible; steps 1–4 do not touch application code.

---

## 12. Go / No-Go

### **GO WITH CONDITIONS.**

The contract gap is small, the change is additive, the store is empty (no
migration), and the existing suite is green. Conditions:

| # | Condition | Blocks |
|---|---|---|
| K1 | `POPULATION.value` becomes `("number", 0.0)`; `0.0` accepted, never coerced to int | C1 |
| K2 | Row-level provenance for `release, retrieved_at_utc, endpoint, response_sha256, geometry_sha256, boundary_vintage, population_status`; enforced in `validate_rows` | C2 |
| K3 | `request_id` optional, never fabricated; `license`/`citation_doi` at meta level | C2 |
| K4 | `population_status` enum excludes `measured` for WorldPop; derived values cannot forge a WorldPop row | C2, §6 |
| K5 | Scope limited to `POPULATION`; `fact_households`/`fact_needs` untouched | X1, X2 |
| K6 | No file under `backend/output/`, `backend/model/`, frontend, or `services/` is edited; C7 diff preserved | X4 |
| K7 | Full re-sync on release change overwrites by PK; no `release` in PK | X3 |
| K8 | `FORMAT_VERSION` → `2b.1`; new tests + existing 29 green | §9, §10 |

### Unresolved questions (blockers to close before or during implementation)

1. **Dukcapil population vintage fields** — cannot be specified until Dukcapil
   data is authorized; keep the row contract WorldPop-only for now and mark
   Dukcapil `Requires further investigation`.
2. **C8 (`0.0` in the scorer)** — `logistics.py:82` will still treat a stored
   WorldPop zero as "unavailable". Storing `0.0` correctly in the side-store does
   not fix scoring; that is a separate C8 change and must be tracked.
3. **`validation_status` value set** — `valid|flagged` is proposed; whether the
   validator can meaningfully "flag" vs "reject" needs a product decision.

---

## 13. Git status and safety confirmation

- **Before:** 8 modified tracked files (`.gitignore`, three `backend/output/*`,
  `backend/services/logistics.py`, three frontend files), 5 untracked entries
  (`backend/integration/`, `backend/scratch/c7_hash/`,
  `backend/scratch/phase2b_audit/`, `backend/tests/`, `docs/`). *(verified)*
- **After:** identical tracked/untracked set; the only addition is this document,
  `docs/PHASE2B_C1_C2_AUDIT.md`. No `backend/output/`, model, store, or service
  touched. *(verified by `git status --porcelain` before/after)*
- No external API called; no network request made; no service started/stopped;
  no Git stage/commit/push/restore/clean performed. *(verified — audit used only
  local file reads and in-process `validate_rows` probes with `registry=None`,
  which read nothing and wrote nothing)*
