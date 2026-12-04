# Phase 2M — Publication (F1) Regression Report

Offline only: every scenario ran on a `tempfile` store built with
`StorePaths.at(root / "store")`. `integration_store/` was read once, by copy,
for the Sepatin-preservation case and never written. No network, no probe, no
git command.

Test file: `backend/tests/test_phase2m_publication.py` — 14 tests, classes
`UnionAccumulationTest`, `ConflictPolicyTest`, `AtomicityTest`,
`LegacyDocumentTest`, `SepatinPreservationTest`.

---

## 1. Before (Phase 2L simulation, whole-document replacement)

Recorded in `docs/PHASE2L_PUBLICATION_SIMULATION_REPORT.md` §2/§10:

| Step | Batch | Result | Document rows | Document years | Sepatin rows |
|---|---|---|---|---|---|
| seed | — (legacy real copy) | — | 4 | 2020–2023 | 4 |
| 1 | 3 desa, year 2020 | `success` | 3 | **2020** | 1 |
| 2 | 3 desa, year 2021 | `success` | 3 | **2021** | 1 |

A 2020 publish destroyed 2021–2023; the 2021 publish then destroyed 2020.
A publish of a validated subset left the document containing **only** that
subset.

---

## 2. After — scenario results

All 14 tests `ok`. Observed `run.status` and the fields asserted:

| # | Scenario | Test | Observed | Published state |
|---|---|---|---|---|
| 1 | publish 2020, then 2021 | `test_publishing_a_later_year_retains_the_earlier_one` | `success`, `success`; `union.added=1`, `union.merged_rows=2` | keys `{2020, 2021}` for Sepatin |
| 2 | two villages, one year | `test_two_villages_of_one_year_are_both_kept` | `success` | keys `{…0002/2024, …0003/2024}` |
| 3 | re-publish a published subset | `test_a_subset_republication_is_a_no_op` | `skipped_duplicate`, `union.identical=1` | file SHA-256 unchanged (`rehash()` equal before/after) |
| 4 | identical value, new `request_id`/`retrieved_at_utc` | `test_identical_redelivery_under_new_acquisition_metadata_is_not_conflict` | `skipped_duplicate`, `union.conflicts=0` | unchanged |
| 5 | union hashes + union block | `test_union_writes_recomputable_hashes_and_union_block` | `success` | three hashes recomputable from the file; `meta.union` present |
| 6 | same key, same release, same geometry, different value | `test_changed_value_same_release_and_geometry_is_refused` | `rejected` | **file byte-identical**, both rows in `union.conflict_detail` |
| 7 | new release, different value | `test_new_release_supersedes_and_backs_up_the_previous_document` | `success`; `union.superseded=1`; `backup` non-empty | new value published; backup bytes equal the previous document |
| 8 | redrawn boundary (new `geometry_sha256`) | `test_redrawn_boundary_supersedes` | `success`; `union.superseded=1`; `reasons == ["geometry_sha256"]` | new value published |
| 9 | `publish_batch` after a two-year union | `test_replace_mode_still_swaps_and_records_dropped_keys` | `success`; `mode="replace"`; `replaced_conflicts=1`; `superseded_keys=["ID6403120001/worldpop/2021"]` | document = `{2020}` only — the documented swap |
| 10 | `force=True` alone versus `allow_conflict_overwrite=True` | `test_additional_overwrite_flag_is_the_only_way_past_a_conflict` | `rejected`, then `success` | value `9999.0` only under the explicit overwrite flag |
| 11 | coverage shortfall without `allow_partial` | `test_coverage_gate_rejects_a_shortfall_without_allow_partial` | `rejected`, error contains `partial` | published file absent — a refused first publication writes nothing |
| 12 | legacy document with no `batch_id` | `test_union_into_a_document_without_a_batch_id` | `success`; `previous_batch=None` | 5 keys — the four legacy keys retained |
| 13 | legacy backup naming | `test_legacy_backup_is_named_legacy` | `success` | `backup == "legacy.json"` |
| 14 | four real Sepatin rows (2020–2023) then a union adding another village | `test_a_later_union_keeps_all_four_rows_byte_for_byte` | `success` | all four Sepatin rows present and byte-for-byte equal; new `…0002/2024` row added |

---

## 3. Sepatin preservation, in detail

The test copies `backend/integration_store/published/fact_population.json`
verbatim into the temp store, asserts the copy carries exactly four
`admin_code == ID6403120001` rows, then publishes one unrelated row
(`ID6403120002`, 2024, 87.5) through `publish_union` and compares each surviving
Sepatin row to its pre-publish bytes.

Result: `success`, four rows survive unchanged, the union report names `added=1`
and `retained_rows=4`. This is the case Phase 2L lost.

---

## 4. Policy encoded in the tests

| Event | Same `(adm4, year, source)` | Conditions | Outcome |
|---|---|---|---|
| identical | yes | value-bearing fields equal | `skipped_duplicate` (union) / unchanged |
| supersession | yes | release differs **or** geometry differs **or** no delivery identity | published, previous document backed up, listed in `superseded_keys` |
| conflict | yes | release equal **and** geometry equal, value differs | **refused**, previous bytes intact |
| added | no | — | published |
| dropped | — | published key not re-delivered | retained by union; `replaced` by `publish_batch` |

---

## 5. Test totals

| File | Tests | Result |
|---|---|---|
| `test_phase2m_publication.py` | 14 | `Ran 14 tests in 0.646s — OK` |
| `test_phase2m_fallback.py` | 12 | `Ran 12 tests in 0.630s — OK` |
| full suite (`discover -s tests`) | 319 | `Ran 319 tests in 95.062s — OK` |

Pre-F1 the store had no test exercising a second publication against a surviving
document; the whole-suite count before this phase was 319 minus the 26 new
tests, i.e. 293, and that suite passed while the defect was live — which is
exactly why the blocker survived to Phase 2L.
