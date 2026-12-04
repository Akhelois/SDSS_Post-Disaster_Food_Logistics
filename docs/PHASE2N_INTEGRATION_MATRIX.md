# Phase 2N — Integration Matrix

What connects to what, on which key, with which unit, and in which direction.
Every row is **CODE IMPLEMENTED**; the verification column says what proves it.

---

## 1. Data flow

```mermaid
flowchart LR
  subgraph Acquired["Acquired (gated)"]
    WP["WorldPop population<br/>gate: none (operator run)"]
    DK["Dukcapil KK<br/>gate: E4"]
    SADD["SADD need estimate<br/>gate: E1"]
  end
  subgraph Store["integration store (published JSON)"]
    FP[("fact_population")]
    FH[("fact_households")]
    FN[("fact_needs")]
  end
  JO["join on ADM4_PCODE<br/>integrated.build_integrated"]
  CALC["17-item calculator<br/>services.itemized_logistics"]
  CSV["calculated_features.csv<br/>+ .meta.json"]
  LOAD["training_loader<br/>(validates, never trains)"]
  WP --> FP
  DK --> FH
  SADD --> FN
  FP --> JO
  FH --> JO
  JO --> CALC
  CALC -->|"publish_union"| FN
  CALC --> CSV
  CSV --> LOAD
```

---

## 2. Dataset contracts

| Dataset | Primary key | Unit | Sources | Row provenance enforced |
|---|---|---|---|---|
| `fact_population` | `admin_code, source, year` | `people` | `worldpop`, `dukcapil`, `sadd_reference` | `worldpop` → release, retrieved_at_utc, endpoint, response_sha256, geometry_sha256, boundary_vintage, population_status=`estimated` |
| `fact_households` | `admin_code, period, semester, source` | `kk` | `dukcapil` | none (document-level only) |
| `fact_needs` | `admin_code, disaster_type, category_code, source, fetched_at` | `calc_unit` (per-item unit in `calc_unit`) | `inalogpal_sadd`, `sdss_calculator` | `sdss_calculator` → scenario_id, calculator_version, measure_kind=`calculated`, label_source ∈ {model, fallback} |

`ADM4_PCODE` (normalised to `ID` + 10 digits) is the only join key. Village
names, 4-digit suffixes and `kode_wilayah` are context columns, never keys.

---

## 3. Column-level mapping

### 3.1 Join → calculator input

| Joined record field | Calculator input | Rule |
|---|---|---|
| `households_value` | `affected_kk` | must be numeric, `> 0`, `households_unit == kk` |
| `population_value` | `total_population` | must be numeric, `> 0`, `population_unit == people` |
| `Scenario.disaster_type` | encoded disaster type | declared, not observed |
| `Scenario.severity_level` | `severity_level` | 1..5 |
| `Scenario.emergency_duration` | `emergency_duration` | `> 0` |
| `Scenario.vulnerability_idx` | `vulnerability_idx` | 0..1 |
| — | `damage_count` | takes the household count (the derived model's documented input) |

### 3.2 Calculator output → CSV

| Source symbol | CSV column | Unit source |
|---|---|---|
| `IDENTITY_COLUMNS` | `admin_code, granularity, desa, kecamatan, kabupaten, provinsi` | — |
| `STATUS_COLUMNS` | `input_status, calculation_status, label_source, scenario_id, calculator_version, model_id, population_year, households_period, households_semester, population_value, population_source, households_value, households_source` | — |
| `services.itemized_logistics.TARGET_COLUMNS` | `need_beras_kg … need_kipas_angin_pcs` (17) | `CALC_ITEM_UNITS` → sidecar `item_units` |

`input_status` values produced by `_input_ledger`:

`complete` | `incomplete:households_missing` | `incomplete:households_not_positive` |
`incomplete:households_unit_not_kk` | `incomplete:population_missing` |
`incomplete:population_not_positive` | `incomplete:population_unit_not_people`
and any `+`-joined combination.

### 3.3 Calculator output → `fact_needs`

| `fact_needs` field | Source | Note |
|---|---|---|
| `admin_code`, `adm4` | row identity | same value, two columns for the spec's key and the legacy view |
| `source` | literal `sdss_calculator` | distinguishes it from `inalogpal_sadd` |
| `category_code` | item name (`beras_kg`, …) | one row per item |
| `value` | `need_<item>` | the number |
| `unit` | literal `calc_unit` | signals "derived, not measured" |
| `calc_unit` | item unit (`kg`, `pcs`, …) | the real unit |
| `fetched_at` | `calc:<version>:<pop batch>:<hh batch>` | deterministic key, not wall clock |
| `disaster_type`, `horizon_days`, `severity_level`, `vulnerability_idx` | `Scenario` | assumption travels with the number |
| `measure_kind` | literal `calculated` | enforced by the spec for this source |
| `label_source` | `model` or `fallback` | enforced enum |
| `scenario_id`, `calculator_version`, `model_id` | calculator metadata | traceability |
| `population_year`, `households_period`, `input_status` | joined record | which measurements produced it |

### 3.4 CSV → training loader

| Loader column | Use | Rejection rule |
|---|---|---|
| `households_value`, `population_value` | `NUMERIC_FEATURES` (the design matrix `X`) | absent / non-numeric / non-finite → error or drop |
| `need_*` (17) | `label_columns` (targets `y`) | all-absent or partial vector → error or drop; unknown `need_*` → error |
| `LEAKAGE_COLUMNS` (`need_value`, `baseline`, `estimasi`, `measure_kind`, …) | must never be a feature | present in the CSV → error |
| sidecar `item_units` | unit provenance | absent or mismatched → error |
| `label_source` | mixed-batch guard | two distinct values → error unless allowed |

---

## 4. Job matrix

| Job | Dataset | Handler registered | Gate | Depends on | Produces | Status |
|---|---|---|---|---|---|---|
| `worldpop_refresh` | `fact_population` | no | — | — | `fact_population` | **CODE IMPLEMENTED**, acquisition is operator-run |
| `dukcapil_import` | `fact_households` | no | **E4** | — | `fact_households` | **CODE IMPLEMENTED**, blocked |
| `inalogpal_needs_refresh` | `fact_needs` | no | **E1** | — | `fact_needs` | **CODE IMPLEMENTED**, blocked |
| `health_check` | — | yes | — | — | — | **CODE IMPLEMENTED / OFFLINE TESTED** |
| `calculate_needs` | `fact_needs` | yes | — | `worldpop_refresh`, `dukcapil_import` | `fact_needs` | **CODE IMPLEMENTED / OFFLINE TESTED** |
| `export_features` | `fact_needs` | yes | — | `calculate_needs` | CSV + sidecar | **CODE IMPLEMENTED / OFFLINE TESTED** |
| `validate_training_input` | `fact_needs` | yes | — | `export_features` | loader report | **CODE IMPLEMENTED / OFFLINE TESTED** |

Every job is `enabled=False`. Global switch
`SDSS_INTEGRATION_SCHEDULER_ENABLED` is unset.

Note on `calculate_needs` dependencies: the two upstream jobs have no handler,
so a chain containing them records `no_handler_registered` and stays a dry run.
Running `calculate_needs` alone consumes whatever is *already* published —
which is the intended operator workflow: acquire (manual), then derive.

---

## 5. Authorization matrix

| Gate | Source | Publisher | What unlocks it | Interface ready | Live |
|---|---|---|---|---|---|
| **E1** | SADD / InaLogPal need estimate | Kemensos RI (satudata.inalogpal.go.id) | written BNPB/Kemensos authorization; publisher `robots.txt` disallows automated access, so a manual browser export is required | `inalogpal_sadd.ingest.plan/stage_payload/status` | no |
| **E4** | National Dukcapil KK per desa, S1/S2 | Dukcapil Ditjen Kependudukan dan Pencatatan Sipil | signed data-sharing request; no complete public per-desa national release exists | `dukcapil.national.read_delivery/plan/national_status` | no |
| **E4/E6** | Dukcapil aggregate (scheduling view) | as above | as above | declared on `dukcapil_import` | no |
| — | WorldPop population | WorldPop (University of Southampton) | CC BY 4.0, attribution required | `integration.worldpop` (Phase 2C/2D/2M) | Phase 2M verified |

---

## 6. Layer boundaries (what may write what)

| Layer | Reads | Writes |
|---|---|---|
| `sources.py` | — | schema only |
| `validation.py` | rows | verdicts |
| `store.py` | staging + published | staging, published, backups, locks (atomic) |
| `integrated.py` | published only | nothing |
| `calculator.py` | published only | nothing (returns rows/CSV) |
| `jobs.py` | published | staging + published through `store` |
| `training_loader.py` | one CSV + sidecar | nothing (`trained: False`) |
| `scheduler.py` | job specs + audit | audit lines, a CSV via `jobs` |

No module writes a published document except through
`IntegrationStore.publish_batch` / `publish_union`.
