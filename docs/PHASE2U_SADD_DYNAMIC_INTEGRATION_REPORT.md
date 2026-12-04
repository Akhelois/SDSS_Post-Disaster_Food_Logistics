# Phase 2U — Is the SADD Needs Integration Genuinely Dynamic per Region?

Status: **DYNAMIC PER REGION, VERIFIED ON TWO SYNTHETIC REGIONS AND ONE REAL
SADD PAYLOAD.** No acquisition code was added; the source remains manual-export
only. Every claim is labelled **(verified)**, **(inference)** or **(blocked)**.

Question this report answers: where does the 17-item example (2,350 kg rice /
470 L cooking oil / 188 evacuation mats) come from, is `fact_needs` fed by that
same path, and would two different regions really produce different results?

Short answer: the 17-item example is **not** `fact_needs`. It is the dashboard
model/fallback output of `services.itemized_logistics`. `fact_needs` has two
producers and both are per-village. The one real SADD body publishes **Air
Minum 107 100 Liter** for `ID1101022001`, not rice and mats.

---

## 1. Exact origin of the 17 items / 2 350 / 470 / 188

**(verified, this session — reproduced, not remembered)**

```python
>>> from services.itemized_logistics import predict_itemized_logistics
>>> r = predict_itemized_logistics(10, 188, 470, 'Banjir', 3, 25, 0.5)
>>> {k: r[k] for k in ('beras_kg', 'minyak_liter', 'matras_pcs', 'gula_kg', 'indomie_pcs')}
{'beras_kg': 2350.0, 'minyak_liter': 470.0, 'matras_pcs': 188, 'gula_kg': 470.0, 'indomie_pcs': 2350}
>>> len(r)
17
```

| Quantity | Formula (`backend/services/itemized_logistics.py:119-140`) | Inputs |
|---|---|---|
| `beras_kg` 2 350 | `affected_kk × 5.0 × (emergency_duration / 10)` | 188 × 5 × 2.5 |
| `minyak_liter` 470 | `affected_kk × 1.0 × (emergency_duration / 10)` | 188 × 1 × 2.5 |
| `matras_pcs` 188 | `affected_kk` | 188 |

The 17 dimensions are `CALC_ITEMS` (`itemized_logistics.py:16`), the *model's
own* item schema. The numbers are **pure arithmetic on the affected-household
count**: 2 350 = 188 × 12.5, 470 = 188 × 2.5. The "affected population 470" is
simply `affected_kk × 2.5` doubling as the oil figure in the example.

- Model artifact present? `H5_MODEL_PATH` artefact absent in this checkout, so
  `_load_model()` returns `None` and the **labelled fallback** branch runs
  **(verified)**. When the artifact is present the same 17 columns come from
  the network instead of the formula — either way the label is
  `label_source = fallback | model`, never an observation.
- Absent from SADD: neither `inalogpal_sadd` nor any saved SADD body contains
  `2350`, `470` or `188` as needs **(verified)**.

**Verdict:** the example is a *illustrative* dashboard estimate for one made-up
context, not a national default and not a SADD result.

---

## 2. Producer → output path for `fact_needs`

`fact_needs` has **two** producers, kept apart by the row field `source`
(`backend/integration/sources.py:203-279`, verified):

| `source` | Producer | Row identity |
|---|---|---|
| `inalogpal_sadd` | `integration/inalogpal_sadd/export.py::parse_export` → `source_cli.py::cmd_needs` | publisher's estimator (`section=estimasi`, `measure_kind=calculator_estimate`) or operator's Data Real entry (`section=bencana`, `measure_kind=reported_need`); carries `source_payload_sha256`, `horizon`, `item_label` |
| `sdss_calculator` | `integration/calculator.py` (the 17-item model/fallback run over *published village measurements*) | `section=komputasi`, `measure_kind=calculated`, `scenario_id`, `calculator_version`, `label_source ∈ {model, fallback}` |

Output path **(verified end-to-end)**:

```
operator-saved SADD export (.json get-data body | .xlsx Export Excel)
  → export.load_file()            # dispatch on file suffix; zero network I/O
  → export.parse_export()         # → NeedsExport rows (kode_wilayah, item, satuan, value)
  → source_cli._with_hierarchy()  # copy adm0–adm4 + desa/kecamatan/… from boundary registry
  → IntegrationStore.stage_rows() → validate_batch(NEEDS) → publish_union()
  → <store>/published/fact_needs.json
```

`itemized_logistics.py` is **not** on this path **(verified)**: `main.py` calls
`predict_itemized_logistics_batch` for the dashboard; nothing in
`integration/` imports it. `backend/output/sdss_result.geojson` (the CNN spatial
result) also carries no 2 350/470/188 **(verified)**.

---

## 3. Is the integration genuinely dynamic?

**Yes, at the parser, store and read-back level (verified).** Two regions do not
share a result. See §5 for the tests.

| Dynamism test | Result |
|---|---|
| Is the item dimension fixed? | No — items, subgroups and units come from each payload (`export.parse_export`), so the 17-item list is not imposed. |
| Do two villages produce different rows? | Yes — distinct `admin_code`, `value`, `item_unit`, `item_label`, `desa` (§5). |
| Does one village overwrite another? | No — `publish_union` accumulates by primary key (`admin_code, disaster_type, category_code, subgroup_code, section, source, fetched_at`). |
| Can a real payload be published? | Yes — §6, Air Minum 107 100 Liter for `ID1101022001`, full hierarchy. |

What stays **not** dynamic: the *acquisition*. The integration cannot fetch a
second region itself; each region is a separate operator export (§7).

---

## 4. Defects found and the minimal fixes applied

| # | Defect | Evidence | Fix |
|---|---|---|---|
| D1 | **`adm3` (and every parent code but the validated one) was dropped** on publish. `validation.validate_rows` popped all `spec.geo_levels` except `admin_code`, so a village row lost its `adm3` chain. | Probe read-back showed `adm3=None` while `_with_hierarchy` had set `ID1101022`. | `validation.py`: keep each declared level that is present *and* normalizes to that level, instead of popping it. Rows now carry `adm0–adm4`. |
| D2 | **`cmd_needs` returned `None` on success** (fell off the end after `_emit`), so a shell caller could not distinguish success from an error exit. | New test: `assertEqual(code, 0)` failed with `None`. | `source_cli.py`: `return 0`; return `1` when a `--publish` run is rejected. |
| D3 | **`cmd_needs` could only stage, never publish**, so the "two regions produce distinct published rows" claim had no CLI path. | — | Added `--publish` and `--allow-overwrite`; publish path validates with `NEEDS` then `publish_union`. |
| D4 | **`publish_union` docstring promised `allow_conflict_overwrite` but the parameter did not exist**, so a same-key value change was always refused. | Docstring vs signature. | Added the keyword and threaded it to `_publish(..., allow_conflict_overwrite=...)`. |
| D5 | **No way to persist a registry** for an isolated store (tests hit a machine-wide `.parquet`). | Test import resolved a different registry than the fixture. | `DesaRegistry.save(store)` mirrors the document `load()` reads. |
| D6 | **Unknown village codes were silently dropped** and the import "succeeded". | — | `--require-registry` refuses the whole import and names the offending codes. |

No production data was touched; all fixtures are temp-store only.

---

## 5. Tests proving two regions do not reuse identical results

`backend/tests/test_phase2u_sadd_dynamic.py` — **5 passed (verified)**.

| Test | What it proves |
|---|---|
| `test_two_regions_do_not_share_a_result` | Village A (base 100, Beras, Kg) and village B (base 250, Selimut, Lembar) publish **side by side** (union, not replace): `700 ≠ 1750`, units `Kg ≠ Lembar`, labels differ, `desa` differ (`Fajar Harapan` / `Paya Dapur`). |
| `test_reimporting_same_village_updates_in_place` | Same village + same item + changed value is **refused as a conflict** by default; with `--allow-overwrite` it replaces the one row (no duplicate key). |
| `test_full_hierarchy_is_retained` | Published row carries `adm0=ID, adm1=ID11, adm2=ID1101, adm3=ID1101022, adm4=ID1101022001`, `admin_code==adm4`, `granularity=adm4`. |
| `test_require_registry_refuses_unknown_village` | Code `9999999999` → exit 2, nothing published. |
| `test_unknown_village_dropped_when_gate_off` | Without the gate the unknown row is dropped and reported (`unmatched=1`), never attributed to a real village. |

Whole backend suite: **418 passed** (`python -m pytest tests -q`, verified this
session).

Caveat that is *not* a code defect: **the two-region test uses synthetic
payloads shaped like a `get-data` body**. It proves no shared-default defect in
the code; it does not prove two genuine SADD exports exist (§7).

---

## 6. Actual vs fixture data status

| Item | Status |
|---|---|
| Real SADD payload in repo | **One** — `backend/scratch/phase2b_audit/sadd_live/get-data-2.json`: village `1101022001`, item *Air Minum*, empty `bencana` list. **(verified)** |
| Real payload published this session | **Yes**, into a throwaway `tempfile.mkdtemp()` store: `Air Minum / Liter / 107 100 / need_7d / section=estimasi / source=inalogpal_sadd`, hierarchy `ID ▸ ID11 ▸ ID1101 ▸ ID1101022 ▸ ID1101022001`, `desa=Kahat`, `kecamatan=Teupah Tengah`. **(verified)** |
| Second genuine regional export | **None (blocked).** Only one village/category/horizon was ever captured. |
| Genuine `.xlsx` SADD export | **None (blocked).** The Excel reader is a reconstruction, proven only against synthetic workbooks. |
| Synthetic fixtures used by tests | Explicitly synthetic; never presented as SADD records. |
| Production store | **Untouched.** |
| Scheduler / network acquisition | **Off**; `AccessPolicy.automated_fetch=False`; robots + Content-Signal forbid automated use. |

Reproduce the real-payload publish:

```
python -m integration.source_cli --store <tmp> needs \
  --payload scratch/phase2b_audit/sadd_live/get-data-2.json \
  --horizon need_7d --fetched-at 2026-11-30T00:00:00Z \
  --disaster-type Banjir --publish --require-registry
```

---

## 7. Blockers

1. **One real SADD body only** — one village, one category, one horizon, empty
   `bencana`. Claiming *real* multi-region integration needs **≥2 genuine,
   distinguishable regional exports** with recorded provenance. **(blocked by
   source access, not code.)**
2. **No genuine Excel export** — `.xlsx` path proven synthetically only.
3. **No written authorization** from InaLogPal/BNPB → automated acquisition and
   the `inalogpal_needs_refresh` job stay disabled; no substitute endpoint.
4. **Model artifact absent** — the dashboard 17-item path runs its labelled
   fallback; that is a separate subsystem and unchanged in this phase.

---

## 8. Verdict

| Part | Verdict |
|---|---|
| Origin of the 17 items | **Answered (verified):** `itemized_logistics` fallback formula on `affected_kk=188`; unrelated to SADD and not a default. |
| `fact_needs` producer → output path | **Documented end-to-end (verified).** |
| Genuinely dynamic per region | **Yes at parser/store/read-back (verified on 2 synthetic + 1 real payload); acquisition remains operator-driven.** |
| Defects & fixes | **Six found, all fixed; 418-test suite green (verified).** |
| Actual vs fixture | **1 real payload, published in temp store; everything else labelled synthetic.** |
| Real multi-region integration claim | **Still blocked** — needs ≥2 genuine regional exports (§7.1). |
