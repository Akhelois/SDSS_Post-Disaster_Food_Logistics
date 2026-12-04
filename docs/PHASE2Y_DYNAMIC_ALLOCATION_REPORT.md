# Phase 2Y — Dynamic Detail Alokasi (SADD catalog per ADM4)

Replaces the fixed 17-item Detail Alokasi panel with a per-village (ADM4) view
whose item set comes from the published SADD needs catalog, and whose third
column is the SDSS model's own prediction.

## 1. Objective and boundary

Before this phase the Detail Alokasi panel rendered a hard-coded list of 17
commodities and derived every number from those columns. The SADD integration
(Phase 2T–2X) publishes a *different* item set per village — in the live export
one village publishes four items, two of which (`lauk_pauk_kkal`,
`bahan_pokok_lainnya_kg`) are NOT model columns and one of which is a calorie
measure, not a weight.

Phase 2Y makes the panel read what the producer actually published, for the
selected village only, and adds a model-prediction layer that never borrows a
SADD number.

Out of scope, deliberately: no scraping of InaLogPal, no new SADD endpoint, no
scheduler, no change to `inalogpal_sadd` data, no change to the ResNet50-UNet
segmentation path, no change to the 17-column model artefact, and no retraining.

## 2. Source of the catalog

`fact_needs` (published document) → `integration.needs_view.index_by_region` →
`grouped[adm4]`. Item identity is data, not schema: `category_code`,
`item_label`, `subgroup_code`, `unit`, `horizon`. The slug rule is the
importer's own (`Beras (Kg)` → `beras_kg`), so a new block in the SADD page
appears with no code change (proved by `selimut_lembar` in the tests).

`CALC_ITEMS` is consulted in exactly one place: capability checking of the model
head (`services/region_prediction.capability_for`). It never defines what the
panel lists.

## 3. Per-ADM4 lookup

`services/region_allocation.build_allocation(store, adm4)`:

1. canonicalises the code (`ID` prefix, 10 digits);
2. reads published `fact_needs` and groups by ADM4;
3. returns `status: no_records` with `items: []` for a village with no rows —
   never a neighbour's rows, never zeros.

The zone builder in `backend/main.py` attaches `zone["adm4_code"]` and
`zone["allocation"]` (only when `status == "published"`); a builder failure sets
`zone["allocation_error"]` instead of serving a guessed document.

## 4. Three categories, kept apart

Each row of the response is one published item identity
`(item_code, subgroup_code, horizon)` with three independent members:

| Field | Meaning | Source |
| --- | --- | --- |
| `estimasi` | Estimasi SADD, the service's computed need | `measure_kind = calculator_estimate` |
| `data_real` | Data Real SADD, operator entry | `measure_kind = reported_need` |
| `prediction` | Prediksi Model SDSS | `services.region_prediction` |

They are never summed or substituted for each other. A category with no row for
that identity is `null`, which the panel renders as "tidak tersedia" /
"belum dilaporkan" rather than a number. There is no aggregate total anywhere in
the document: summing across units (Kg, Kkal, Paket) would be a fabricated
figure.

## 5. Prediction binding and model capability

`services/region_prediction.predict_region_items`:

* evaluates the model **once per village** (7 inputs → 17 outputs);
* emits one record per distinct `(item, subgroup, horizon)` published by that
  village, so estimasi and data_real rows for the same requirement cannot
  diverge into two different predictions;
* binds `admin_code` and `item_code` on every record — the test asserts the
  prediction for village B never carries village A's code;
* returns `prediction_unavailable` with an explicit `reason` when
  * the item is outside the artefact's output columns ("the 17-way head
    predates the SADD catalog entry"),
  * the unit disagrees with the model column's unit,
  * the artefact cannot be loaded ("model artefact not loaded"),
  * inference raised,
  * the inputs are absent (§6);
* records `model_id`, a `model_version` hash of the inputs, the timestamp, the
  scenario used, the input values, and the source-data provenance on every
  record, so a number can always be re-derived.

No record copies a SADD value into `predicted_quantity`.

## 6. Inputs and provenance

Model inputs are measured, never inferred:

* `affected_kk` — SADD `Umum` **baseline** (a whole-population entry). Subgroup
  baselines are slices of it and are never summed. Without a `Umum` row the max
  subgroup baseline is used and that rule is named in
  `provenance.affected_households.rule`.
* `total_population` — latest published `fact_population` year for the same
  ADM4; two distinct values in the same year → `ambiguous` (no population, no
  prediction).
* `damage_count` — the affected-household figure (the only measured impact
  number available); `disaster_type`, `severity_level`, `emergency_duration`,
  `vulnerability_idx` come from the declared scenario and are echoed on every
  prediction.

Missing population or households yields `inputs: null`, `inputs_reason` set, and
`prediction_unavailable` on every row — not an arithmetic fallback and not a
neighbouring village's population.

## 7. Unit and horizon conversion

The artefact's output is an event-total for its own `emergency_duration`. A SADD
row may ask for a different horizon (`need_1d/7d/14d/30d`). The only conversion
applied is linear in days, anchored on `emergency_duration`, and it is written on
the record as `conversion_rule: "linear_daily"`. `need_event` is the model's
native horizon and is never converted. No conversion is applied when the record
has no `horizon_days` or the inputs have no duration. Different horizons are
separate rows; they are never summed.

## 8. Absence and ambiguity

* Published `0` stays `0` (a real zero, e.g. the empty `bencana` section).
* A `null` horizon is skipped by the importer; the store is unchanged and the
  panel shows no row for it — never a zero.
* Two rows with the same identity and the same value collapse to one record with
  a row count; two with different values collapse to `status: "ambiguous"` with
  `published_values` listed and `value: null`. No scalar is invented.
* `prediction` unit disagreement with the SADD unit degrades that prediction to
  `prediction_unavailable` with the mismatch in `reason`.

## 9. API surface

`services/allocation_api.py`, mounted at `/api` by `backend/main.py`:

* `GET /api/allocation` → `allocation_summary`: per-village item counts and item
  codes, plus model capability.
* `GET /api/allocation/{admin_code}` → `build_allocation`: the full document
  (`identity`, `document`, `model`, `inputs`, `inputs_reason`, `provenance`,
  `categories`, `items`, counters).
* Zone payload (`/api/zones` and siblings) carries `adm4_code` and the same
  `allocation` document, so the panel needs no second request in the normal
  path; the panel falls back to `/api/allocation/{code}` when the inline
  document is missing.

Both routes catch exceptions and return `{"status": "error", "reason": ...}`
with an empty item list.

## 10. Frontend

`frontend/src/components/DetailAlokasi.jsx` (with
`frontend/src/styles/DetailAlokasi.css`):

* reads `zone.adm4_code`, prefers `zone.allocation`, else fetches
  `/api/allocation/{code}`;
* groups rows per item, showing item name and unit once per block;
* three visually distinct columns with a legend
  (`Estimasi SADD` / `Data Real SADD` / `Prediksi Model SDSS`), the prediction
  column carrying its conversion badge and, when unavailable, the reason text;
* a fourth column "Estimasi − Real" is computed only when both sides are
  numeric; otherwise "tidak dapat dihitung";
* the footer states SADD batch, model id/width, the inputs actually used, and
  the `inputs_reason` when predictions cannot be produced.

## 11. Verification

* `backend/tests/test_phase2y_dynamic_allocation.py` — 17 tests, all green:
  dynamic catalog, non-model commodity, catalog ≠ `CALC_ITEMS`, zero kept as
  zero, `bencana` → `data_real`, `null` skipped, conflicting duplicates →
  ambiguous, distinct horizons separate, prediction bound to village+item,
  conversion rule, unsupported commodity, unloadable artefact, missing
  population, no cross-village leakage, unknown village `no_records`, summary
  counts.
* Regression set (`test_phase2t/u/v/w/x`) — 73 passed.
* Live smoke on the real published store:
  `GET /api/allocation/ID1101022001` → `200 published`, 16 rows, 0 predictions
  available, all 16 `prediction_unavailable` with
  `population not published for this village` (the store has `fact_population`
  only for `ID6403120001`); `GET /api/allocation` → `published`, 1 village;
  `GET /api/allocation/ID6403120001` → `no_records` (that code has population but
  no SADD rows). This is the expected honest state: no population for the SADD
  village means no prediction, and no SADD rows means no catalog.
* `npm run build` → exit 0.
* `model_capability()` reports `loaded: true`, 17 output columns, artefact
  `model/model_logistics.h5`.

## Completion criteria

| Criterion | Status | Evidence |
| --- | --- | --- |
| Catalog is dynamic per village | Met | `test_catalog_follows_published_items`, `test_non_model_commodity_appears_without_code_change`, `test_catalog_is_published_needs_not_calc_items` |
| Lookup keyed by ADM4 | Met | `build_allocation` groups by canonical ADM4; `test_no_cross_village_leakage`, `test_unknown_village_is_no_records` |
| Three categories distinguishable | Met | separate `estimasi`/`data_real`/`prediction` members, tag legend in the panel, `test_real_data_section_is_its_own_category` |
| No false predictions | Met | `prediction_unavailable` + reason for unsupported item, unit mismatch, absent artefact, absent inputs; no SADD value is ever copied (`test_prediction_bound_to_village_and_item`, `test_unsupported_commodity_is_prediction_unavailable`, `test_unloadable_artefact_is_prediction_unavailable`, `test_missing_population_blocks_prediction`) |

## Known limitations / next steps

1. **No retraining.** SADD sections are `calculator_estimate` and
   `reported_need`; neither is an observed post-disaster actual, so there is no
   legitimate supervised label. The 17-column artefact is used unchanged, and
   every commodity outside it is reported unavailable instead of imputed.
2. **Population coverage is the binding constraint.** Predictions are only
   possible for SADD villages that also have a published `fact_population` row;
   currently the two live datasets cover disjoint villages. Aligning them
   (`worldpop` acquisition for `ID1101022001`, SADD export for
   `ID6403120001`) is the single highest-value data step.
3. **Catalogue width beats model width.** Adding a commodity to SADD does not
   extend the model; it appears immediately in Estimasi/Data Real and stays
   `prediction_unavailable` until a model with that output column exists.
