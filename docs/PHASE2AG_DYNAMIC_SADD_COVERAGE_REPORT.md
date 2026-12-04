# Phase 2AG — Dynamic SADD Coverage Across All Administrative Levels

## Goal

Surface SADD (InaLogPal) needs data for **any** village by walking
desa → kecamatan → kabupaten → provinsi and showing the nearest ancestor level
that has valid published data — without cross-province/kabupaten leak, without
letting a coarse row enter village allocation, and without ever labelling a
non-SADD source as SADD.

## What changed

| File | Change |
| --- | --- |
| `integration/inalogpal_sadd/crosswalk.py` | `build()` now also proves coarse ancestor codes through `_build_coarse_links(...)`, returned as a `RegionResolver` on `KemendagriCrosswalk.coarse`. Binding is **name-proven, scoped to the resolved parent**, never a prefix guess. |
| `integration/inalogpal_sadd/sadd_rows.py` | `bound_rows` binds a village code to `adm4` and a coarse code to `adm1/adm2/adm3` via `resolve_region`. A coarse row keeps `adm4` empty, so its derived `granularity` is a coarser level and allocation guards never join it to a village. An unproven code keeps every level empty. |
| `integration/inalogpal_sadd/batch.py` | `identity_check` accepts a coarse file when its code resolves to a coarse link; the village-only quarantine gate is replaced by a level-aware one. `meta_regions` uses `admin_code` so a coarse file stages correctly. A multi-code file says "villages" when all codes are 10-digit, else "regions". |
| `integration/region_catalog.py` | `coverage(...)` reports **local** (villages with their own rows — the existing per-level `counts`) separately from **geographic** (villages reachable through their own or an ancestor's rows), computed in-memory over `RegionHierarchy`. Neither is zero-filled. |
| `services/needs_api.py` | `/needs/coverage` passes the boundary hierarchy so `geographic` is populated. |
| `tests/test_phase2ag_dynamic_sadd_coverage.py` | New 10-test module (see Verification). |

## Guarantees kept

- **No cross-region leak.** A kabupaten code binds only against BPS records whose
  resolved *province* name already matches; a kecamatan code only inside the
  resolved kabupaten. A same-named region in another province is refused
  (`test_a_name_match_in_the_wrong_province_is_not_bound`).
- **Coarse codes are name-proven.** Evidence is
  `kemendagri <names…> == bps <names…>` truncated to the row's own level, accepted
  by `check_identity_evidence(value, level)` at that depth.
- **Fallback never enters allocation.** `region_allocation` / the calculator read
  `adm4`-granularity rows only; `needs_view.index_by_region` drops non-adm4 rows.
  A coarse row is therefore allocation-invisible
  (`test_coarse_rows_never_enter_a_village_grouping`).
- **Fallback is displayed at its own level.** `needs_view.village_needs` returns
  `local` empty and a separate `fallback` block naming `attributed_to`, its `level`,
  `origin_name`, `period` and `provenance` — never copied down as village figures
  (`test_village_with_no_local_rows_sees_a_coarse_fallback`).
- **Missing is not zero.** Local and geographic counts stay explicit; an
  unreachable village is counted, not filled.
- **Publication history / retraction unchanged** — no store mutation was added;
  coverage is computed from the published document.

## Honest limit (unchanged from 2AF finding)

Every real SADD payload on disk carries a **10-digit village** `kode_wilayah`.
Coarse SADD **data** payloads do not exist locally; only the coarse **code lists**
(`sadd_provinsi.json`, `sadd_kabupaten_11.json`, `sadd_kecamatan_1101.json`) exist,
and only for province `11`. Coarse *rows* are exercised with synthetic fixtures;
no coarse acquisition is claimed.

## Verification

- `python -m unittest tests.test_phase2ag_dynamic_sadd_coverage` — 10 pass.
- `python -m unittest tests.test_phase2ae_sadd_coverage tests.test_phase2x_sadd_batch tests.test_phase2v_needs_downstream tests.test_phase2ag_dynamic_sadd_coverage` — 57 pass.
- Full suite `python -m unittest discover -s tests` — **561 pass**.

## Not done

- No commit / push.
- No scheduler or crawler enabled.
- The 17-output allocation model, weights, thresholds and preprocessing are
  untouched.
