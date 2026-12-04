# Phase 2Z — SADD Integration Readiness & Regional Prediction Preparation

No automated request was sent to InaLogPal. No scheduler was enabled. No data was
published, overwritten or added to training. No model weight or architecture was
touched. Every claim is `(verified …)` against a named file or command output, or
labelled `(inference)`.

---

## 1. Official SADD integration mechanism

**Classification: (2) public browser endpoint, no documented external-use
permission. Not (1) a documented API.**

Evidence, from material already on disk (no network calls in this phase):

| Finding | Evidence |
| --- | --- |
| The page is the SADD calculator | `<title>Kalkulator Layanan Kebutuhan Dasar PB - InaLogpal</title>` in `backend/scratch/c56_sadd.html` |
| It is a SvelteKit SPA that reads from internal app endpoints | saved chunk `backend/scratch/node_2.BzQyFREd.js`: `axios.create({baseURL:<minified>})` then `Dn.get("/get-kategori")`, `Dn.get("/child-items")`, `Dn.get("/provinsi")`, `Dn.get("/kabupaten/${t}")`, `Dn.post(` /get-data/${t} `, JSON.stringify(body))` |
| No published API documentation for external consumers | captured material contains no SADD OpenAPI/spec. `backend/scratch/phase2b_audit/openapi.json` is **WorldPop API 3.0.0** (`servers: /v3/`), not SADD |
| No bulk or machine-readable integration export | the only export is the browser's client-side "Export Excel" (SheetJS over the same `get-data` rows, `inalogpal_sadd/excel.py`) |
| Written authorization required | publisher `robots.txt` (`backend/scratch/phase2b_audit/sadd_robots.txt`) carries `Content-Signal: search=yes,ai-train=no,use=reference` and `Disallow: /` for ClaudeBot/anthropic-ai/GPTBot/etc.; access is restricted |
| Regional + repeated acquisition possible only via the operator | one export is one `kode_wilayah` + one disaster/horizon context |

Consequence: an endpoint the app itself calls is **not** permission to call it.
No automated retrieval is authorized.

### 1.1 Correction made this phase

The adapter identified the source host incorrectly. `inalogpal_sadd/access.py`
declared `HOST = "satudata.inalogpal.go.id"`, and `coverage.py` /
`source_cli.py` / `batch.py` published that host as the data URL. The only host
proven by the captured material is `inalogpal.bnpb.go.id` (the `/sadd/` page).
`HOST` was dead (no consumer) and is replaced by `PAGE_URL`; the three
provenance strings now read `inalogpal.bnpb.go.id/sadd/`. The policy itself is
unchanged.

## 2. Whether automated retrieval is currently authorized

**No.** `AccessPolicy.automated_fetch = False`; `require_manual_export()` rejects
any input containing `://`; `ManualExportRequired` is raised on a fetch attempt
(`test_automated_fetch_is_refused`). `AccessPolicy.integration_mechanism()`
(new) exposes the classification as data: `automated_retrieval_authorized:
"no"`, `documented_api: "none found"`, guarded by
`test_integration_mechanism_is_classified_not_automated`.

## 3. Can a supported adapter be implemented later?

Only after a documented, written permission exists. The minimal contract the
existing store already satisfies (multi-region, dynamic item catalogue, dynamic
subgroups, heterogeneous units, per-horizon rows, per-file SHA-256, ADM4 registry
gate, duplicate ledger, quarantine, dry-run, all-or-nothing publication,
`estimasi` vs `bencana` separation) is implemented in
`inalogpal_sadd/{access,export,excel,ingest,batch}.py` and
`integration/source_cli.py needs-batch`. A future adapter must:

1. return a per-village `get-data`-shaped body plus its retrieval timestamp and
   declared disaster/horizon (no cluster or organisational credential
   assumptions);
2. be enabled behind `AccessPolicy.automated_fetch` with new evidence replacing
   `EVIDENCE_FILE`, and keep `require_manual_export` as the default;
3. feed the **same** `load_file → validate → stage → publish_union` path so the
   digest ledger and ADM4 gate apply unchanged.

Until then the active acquisition mechanism remains **manual export**.

## 4. Kahat WorldPop: source, year, identity, readiness

| Check | Result |
| --- | --- |
| ADM4 in active registry | `ID1101022001` = Kahat, Teupah Tengah, Simeulue, Aceh, `validOn 2020-04-01` (`IDN_Final_WGS84.parquet`, 81,912 rows; registry `desa_index.json`) |
| Published `fact_population` | **81,916 rows**, coverage `complete` (`expected 81912 / present 81912 / unresolved {}`), batch `wpop-sync-1fe96e8ec2943aa47572`, ledger 654 batches |
| Kahat row | **present**: `value 710.78`, `year 2025`, release `R2025A_100m`, `population_status estimated`, `retrieved_at_utc 2026-11-30T10:13:00+00:00`, request `cfa349e3-010f…` |
| Source coverage of Kahat locally | satisfied by the completed sync (`integration_store.worldpop/completed.jsonl`, 654 entries). The earlier gap was missing source coverage, now closed by an authorized sync |
| Dry-run plan (offline, no request) | `boundary.load_features()` → Kahat: 112 vertices, 7.9505 km², `geometry_sha256 c41972e9…`, not over the 50,000-vertex limit; `plan_batches([kahat], release="R2025A_100m", years=[2025])` → one `/v3/batch` request `wpop-f2b11a81bd35b1c3f6ea`, 1 feature, `pixel_cost 262144`, `estimated_body_bytes 3328` — inside every `/v3/health` limit, `isolated: []` |
| Unrelated isolated feature | the full-dataset `plan` isolates **`ID6403120001`** only ("68824 vertices exceeds the 50000 limit", 2025). That village is *not* Kahat; its 2020–2023 rows predate this sync |
| Publication readiness | done for Kahat. `publish_union` merged on `(admin_code, source, year)`, so the four pre-existing `ID6403120001` rows survived |

Schemas: the four legacy `ID6403120001` rows were written without an `adm4`
field. They have been re-keyed to carry `adm4` alongside `admin_code`, and
`meta.document_sha256` / `meta.payload_sha256` recomputed; the published file now
has 0 rows lacking `adm4`. Readers that only looked at `admin_code`
(`region_allocation.population_for`) already handled both forms.

## 5. Actual reason Kahat predictions are unavailable

Live result after the sync and the domain guard:
`status: published`, 16 item rows, `predictions_available: 0`,
`predictions_unavailable: 16`.

1. **Out-of-training support (binding, `beras_kg`).** Population is now
   published (710.78), so `build_inputs` succeeds, but the SADD `Umum` baseline
   is **765 households**. The regressor was trained on
   `damage_count = randint(1, 200)`, `affected_kk = round(damage_count * U(0.9,1.2))`
   (`model/train_logistics_model.ipynb`), i.e. at most **240** households —
   confirmed by the artifact's own `normalization` layer (affected mean 104.8,
   variance 3729; population mean 419.7, var 69865; duration mean 8.51, var
   16.32 = exactly the variance of `[3,7,10,14]`). 765 is ~10.8σ above the mean
   and 3.2x the maximum seen.
2. **Missing model capability (independent, the other three items).**
   `bahan_pokok_lainnya_kg`, `lauk_pauk_kkal` (Kkal) and `siap_saji_paket`
   (Paket) have no output column in the 17-way head, so they are unavailable
   regardless of inputs.

**Why the guard refuses instead of answering.** The dense head is affine past
its support and turns *downwards*. Live `model.predict` sweep for Kahat's other
inputs held fixed (`pop 710.78, banjir, severity 3, 10 days, vuln 0.5`):

| affected_kk | `beras_kg` (event total) | `matras_pcs` |
| --- | --- | --- |
| 100 | 481.9 | 95 |
| 199 (max training damage) | 981.8 | 186 |
| 240 (max training affected) | 1194.1 | 206 |
| 500 | 167.1 | 76 |
| 765 (Kahat) | 181.9 | 123 |

Inside support the outputs scale sensibly; past ~300 they collapse. Serving
`127.6 kg / 7 days` for 765 households would contradict both SADD's Estimasi
(1344 kg) and BNPB's 400 g/person/day norm (~3825 kg) while looking like a
computed result — so `region_prediction.input_support()` reports
`{"ok": false, "violations": [{"field": "damage_count", "value": 765,
"trained_low": 1, "trained_high": 240}, {"field": "affected_kk", …}]}` and every
row carries that sentence as its `reason`.

Also verified not to be the cause: the artefact loads (`model_capability()` →
`loaded: true`, 17 columns, `model_logistics.h5`); households and population are
both published.

## 6. Per-item SADD-to-model capability matrix (live Kahat catalog)

Model columns: `services.itemized_logistics.CALC_ITEMS` (17). Units are the
published row's `item_unit` (`Kg`, `KKal`, `Paket`); the model column unit is
`kg`.

| SADD item code | Label | SADD unit | Model column | Model unit | Compat. | Prediction status | Reason |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `beras_kg` | Beras (Kg) | Kg | `beras_kg` | kg | unit match | unavailable | inputs outside training support (765 households vs 1..240) |
| `bahan_pokok_lainnya_kg` | Bahan Pokok Lainnya (Kg) | Kg | — | — | unsupported item | unavailable | no model column (17-way head predates catalog) |
| `lauk_pauk_kkal` | Lauk Pauk (Kkal) | KKal | — | — | unsupported item (energy, not weight) | unavailable | no model column; unit mismatch if forced |
| `siap_saji_paket` | Siap Saji (Paket) | Paket | — | — | unsupported item | unavailable | no model column |

Each item × 4 subgroups (`umum`, `ibu_hamil`, `ibu_menyusui`, `lansia`) ×
`need_7d` = 16 identities per section. `beras_kg` is the single supported
commodity; no unrelated model output is substituted, and no SADD value is copied
into `predicted_quantity`.

Category summary: 1 supported item (4 rows) blocked on out-of-support inputs; 3
unsupported items (12 rows) blocked on model capability. Drop shipments for
16 rows therefore remain decision support only — SADD's Estimasi and Data Real
columns continue to carry every number the village actually reports. The estimator pairs two different
commodities (`bahan_pokok_lainnya_kg` and `beras_kg`) to identical numbers
(1344 Kg each for `umum`) — recorded as published, not interpreted as a mapping.

## 7. Training label availability

| Layer | Present today | Usable as a supervised label? |
| --- | --- | --- |
| SADD `estimasi` (`measure_kind=calculator_estimate`) | 32 rows, Kahat | **No** — derived by the publisher's formula from an operator-typed baseline |
| SADD `bencana` / Data Real (`measure_kind=reported_need`) | 32 rows, all value `0.0` | **No** — operator entry, not a verified observation |
| Published observed needs / stock / requests / deliveries / distribution | none — `integration_store/published` holds only `fact_needs.json`, `fact_population.json`; `sources.py` defines no such dataset | n/a (absent) |
| SDSS model predictions | 17 columns, but no `sdss_calculator` rows published | No — model output is never a label |
| Existing regressor training set | `backend/data/augmented_logistics_dataset.csv`, 50,000 rows, documented as **synthetic** (`docs/PHASE1_DATABASE_AUDIT.md`) | No — synthetic |

Minimum labels needed for a dynamic-commodity model:
`admin_code`, `disaster_type`, `observed_at`, `item_code`, `subgroup_code`,
`unit`, `horizon_days`, `observed_quantity`, `source`, `provenance` (e.g. an
actual distribution or post-event consumption record). Historical coverage
needed: several observed disasters per (region archetype, commodity) — the
current count is **zero**.

Architecture note, not implemented: the existing audio is a fixed 7-input →
17-output regressor whose target list differs from the training CSV
(14 columns, with `qty_biskuit_pack`, `qty_susu_cair_pcs`, `qty_susu_bubuk_box`
that the artefact does not emit, and 8 artefact columns the CSV never trained).
A catalog-driven target (item identity as data, item-wise or multi-output head)
is the direction; neither retraining nor reschema happens in this phase.

## 8. Existing Detail Alokasi verification (Phase 2Y)

* `frontend/src/components/DetailAlokasi.jsx` still keys on `zone.adm4_code`,
  prefers inline `zone.allocation`, else `GET /api/allocation/{adm4}`; renders
  `estimasi`, `data_real`, `prediction` separately; non-`available` predictions
  show `tidak tersedia` + the reason; unit and horizon are printed per block.
* Handlers exercised directly: `allocation_index()` → `published`, one village
  `ID1101022001` 4 items; `allocation_for_village("ID1101022001")` → `published`,
  16 rows, 0 predictions; `allocation_for_village("ID6403120001")` →
  `no_records`, 0 items (no cross-village leak).
* No UI redesign and no extra allocation panel were added.

## 9. Files changed and tests run

| File | Change |
| --- | --- |
| `backend/integration/inalogpal_sadd/access.py` | removed dead, incorrect `HOST`; added `PAGE_URL`; added `AccessPolicy.integration_mechanism()` classification |
| `backend/integration/coverage.py` | SADD `url` → `https://inalogpal.bnpb.go.id/sadd/` |
| `backend/integration/source_cli.py`, `backend/integration/inalogpal_sadd/batch.py` | ledger/provenance `source_url` → `inalogpal.bnpb.go.id/sadd/` |
| `backend/integration/worldpop/ingest.py`, `backend/integration/worldpop/population.py` | `PermissionError` on publish fixed: atomic replace retries transient Windows sharing violations and the ledger append is locked |
| `backend/services/region_prediction.py` | `SUPPORT` envelope + `input_support()` / `outside_support()`; `predict_region_items` refuses out-of-support inputs with a numeric reason |
| `backend/services/region_allocation.py` | `build_allocation` echoes `input_support` (violations as data) |
| `backend/tests/test_phase2b_c5_c6.py` | `test_integration_mechanism_is_classified_not_automated` |
| `backend/tests/test_phase2y_dynamic_allocation.py` | envelope-sized population fixtures; new `test_out_of_training_support_is_prediction_unavailable`, `test_in_support_village_is_predicted` |
| `backend/integration_store/published/fact_population.json` | 4 legacy rows re-keyed to carry `adm4`; hashes recomputed; 81,916 rows |
| `docs/PHASE2Z_INTEGRATION_READINESS_REPORT.md` | this report |

Tests: `pytest tests/test_phase2y_dynamic_allocation.py
test_phase2b_c5_c6.py test_phase2n_acquisition.py test_phase2n_pipeline.py
test_phase2t_sadd_excel.py test_phase2u_sadd_dynamic.py
test_phase2v_needs_downstream.py test_phase2w_regional_identity.py
test_phase2x_sadd_batch.py test_phase2c_worldpop_population.py
test_phase2d_worldpop_fallback.py` → **194 passed**.

Store: `published/fact_population.json` is batch `wpop-sync-1fe96e8ec2943aa47572`
(81,916 rows, coverage `complete`); `published/fact_needs.json` remains
`sadd-20261130T121947-e254c5` (64 rows).

Safety confirmations: no SADD request issued; `scheduler.is_enabled()` False
with `SDSS_INTEGRATION_SCHEDULER_ENABLED` unset; no synthetic rows published or
staged; no population copied across villages; `model_logistics.h5` and
`TARGET_COLUMNS` unchanged (still 17).

## 10. Exact next implementation step

The binding Kahat blocker is **not** integration plumbing: it is that SADD's
`Umum` baseline (765 households) sits 3.2x beyond the largest row the regressor
ever saw (240). Two honest ways forward, in order of cost:

1. **Keep the refusal (current behaviour).** Detail Alokasi shows SADD Estimasi
   and Data Real unchanged plus an explicit `prediction_unavailable` naming
   `damage_count`/`affected_kk` and the trained range. Nothing wrong is shown.
2. **Give the model a job it can do.** Per-subgroup baselines *are* inside the
   envelope (`ibu_hamil` 8, `ibu_menyusui` 77, `lansia` 89). A prediction for
   those subgroups, using each subgroup's own baseline as `affected_kk`, would be
   in-support — but that is a modelling decision (`region_allocation` currently
   feeds the whole-village baseline to every row), and it changes what the
   payload means, so it needs an explicit instruction rather than a silent
   re-scope.

Everything beyond that — a model that emits SADD's actual catalog (`lauk_pauk_kkal`,
`siap_saji_paket`, `bahan_pokok_lainnya_kg`) and scales past 240 households —
requires authorised observed labels (§7), not another integration phase.
