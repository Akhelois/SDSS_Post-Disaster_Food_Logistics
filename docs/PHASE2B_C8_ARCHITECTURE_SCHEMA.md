# Phase 2b — C8 Integrated Analytical View: Architecture & Schema

Status: **implemented.** Scope: a derived, reproducible analytical view over the
three published measurement families in the Phase 2a integration store, plus a
data-quality report and deterministic CSV exports with metadata sidecars. No
database, no scheduler activation, no model, output-tree, frontend or C7 change;
nothing staged, committed or pushed.

Date: 2026-11-26 (Asia/Jakarta).

Companions: `docs/PHASE2B_C8_QUALITY_COVERAGE_AUDIT.md`,
`docs/PHASE2B_C8_IMPLEMENTATION_REPORT.md`,
`docs/PHASE2B_C8_PIPELINE_READINESS.md`.

---

## 1. Position in the existing architecture

C8 adds **no new storage**. It reads the three published documents that C1–C6
already produce and never writes to the store:

```
               published store document (JSON + provenance)
  fact_population  ─┐
  fact_households  ─┼─►  integrated.build_integrated()  ─►  IntegratedResult
  fact_needs       ─┘        │                               .records       (admin view)
                             │                               .needs_records (needs view)
                             │                               .report        (counts/exclusions)
                             └─►  integrated.quality_report()  ─► datasets + join feasibility
                             └─►  integrated.export_integrated() ─► CSV + .meta.json sidecar
```

The store is the system of record. The integrated view is a **pure function of
the published payloads** — no state, no cache, no mutation. Re-running on
unchanged inputs is byte-identical by construction (see §6).

---

## 2. View grain

Two views, deliberately disjoint in grain:

| View | Grain | Written by |
|---|---|---|
| **admin view** | one row per `ADM4_PCODE` that has a population or household value | `export_integrated(destination=…)` |
| **needs view** | one row per needs measurement (disaster × category × horizon) | `export_integrated(needs_destination=…)` |

Why two views: the SADD needs grain is *one estimate per disaster type, food
category and horizon*, not one number per village. Folding it into a single
village scalar would sum litres, kilograms and packages together. Needs rows
therefore carry the village scalar context **as context columns** and are never
aggregated into it (`context_status` records what context was available).

A village present only in needs (no population, no households) appears in the
**needs view only**, with `context_status="needs_only"`, and is **absent** from
the admin view. It is not dropped; it is simply not a scalar row.

---

## 3. Join semantics

Rule: **`ADM4_PCODE` is the only join key.**

- Source rows must carry `granularity == "adm4"` and a code of the form
  `ID` + 10 digits. Anything else (adm1–adm3 totals, or non-conforming codes
  such as Demak's 4-digit suffixes) is counted as `non_adm4_rows` and dropped.
  A province total is **never** attributed to a desa.
- Codes are matched by exact string equality. No name matching, no fuzzy match,
  no code reconstruction, no 4-digit-suffix completion.
- A code the registry does not know is still emitted (identity columns blank) so
  it stays visible; the registry is used for **labels only**, never for matching.
- Unmatched stays unmatched — nothing is inferred across sources.

### 3.1 Ambiguity excludes, never aggregates

If a village has **two or more** rows from the same scalar source, the code is
*ambiguous*:

- with no period selected → the code is excluded from the admin view and counted
  under `exclusions[dataset]["multiple_periods"]`;
- with `--population-year` / `--households-period` selected → only that period's
  row is kept; if the selected period is absent for the code, the code is again
  excluded (it is not silently replaced by another period).

Averaging or summing across periods is not implemented and not reachable.

### 3.2 `join_status` and `temporal_status`

`join_status` (admin view) is a `+`-join of contributing families, in the fixed
order population, households, needs:

`population`, `households`, `needs`, `population+households`,
`population+needs`, `households+needs`, `population+households+needs`, or
`excluded`.

`temporal_status` compares the two scalar reference periods and is only
meaningful when both exist:

| value | meaning |
|---|---|
| `single_source` | at least one of population / households is absent |
| `compatible` | population year equals household period |
| `differing_periods` | both present, different |
| `unreported` | both present, one of them has no period string |

`differing_periods` is a **flag**, not an error: a 2020 population against a 2023
KK count is reported as such and never silently reconciled.

---

## 4. Column contract

Column order is part of the reproducibility contract — the same inputs always
produce the same header, so byte comparison of two exports is meaningful.

### 4.1 `ADMIN_COLUMNS` (20)

```
admin_code, granularity,
desa, kecamatan, kabupaten, provinsi,
population_value, population_unit, population_source, population_year,
population_status, population_release,
households_value, households_unit, households_source, households_period,
households_semester,
needs_rows, join_status, temporal_status
```

Identity columns come from the registry (blank when the code is unknown).
Scalar columns come from their own source only and stay blank when the source is
missing — blank means *missing*, never zero.

`needs_rows` is the **count** of needs measurements available for the code.

### 4.2 `NEEDS_COLUMNS` (22)

```
admin_code, granularity,
desa, kecamatan, kabupaten, provinsi,
need_category, need_value, need_unit, need_calc_unit,
disaster_type, horizon, horizon_days, fetched_at,
measure_kind, baseline, need_source,
population_value, population_year,
households_value, households_period,
context_status
```

Needs rows are sorted by `(disaster_type, category_code, horizon)` so their order
is deterministic.

`context_status` is `population`, `households`, `population+households`, or
`needs_only`.

### 4.3 Missing-value encoding

Blank string. No `0`, no `NA`, no sentinel value is written for a missing
measurement. `households_semester="NA"` in the export is the **source's own**
value (Jabar publishes a single annual figure with no semester split), not an
invented fill.

---

## 5. Exclusion reasons (report vocabulary)

`build_integrated(...).report["exclusions"]` lists only non-zero counters:

| key | meaning |
|---|---|
| `fact_population.multiple_periods` | codes with ≥2 population years and no year selected |
| `fact_population.coarse_only_dropped` | population rows above adm4 granularity |
| `fact_households.multiple_periods` | codes with ≥2 household periods and no period selected |
| `fact_needs.multi_row_codes` | codes with >1 needs measurement (expected; not an error) |

`report["sources"][dataset]` records `published`, `batch_id`,
`payload_sha256`, `adm4_rows`, `non_adm4_rows` — so an export can always name
which exact published batch it was derived from.

---

## 6. Determinism contract

1. Row order: admin view sorted by `admin_code`; needs view sorted by
   `(disaster_type, category_code, horizon)` within a code, codes in ascending
   order.
2. Column order: the fixed tuples in §4.
3. Serialization: reused `integration.export_csv._write_csv` — sorted-column CSV
   core plus the ordered extras, `lineterminator="\n"`, `ensure_ascii=False`,
   UTF-8, written with `newline=""`.
4. Identity: `csv_sha256 = sha256(file bytes)` recorded in the sidecar. Two runs
   on the same published payloads reproduce the same hash (verified: see the
   implementation report's smoke section).

`exported_at` and `selected_periods` are in the sidecar, **not** in the CSV, so
wall-clock varies only in metadata and never in the data file.

---

## 7. Sidecar schema (`.meta.json`)

Written next to each CSV as `<csvname>.meta.json`.

**Admin sidecar**

| key | content |
|---|---|
| `view` | `"integrated_admin"` |
| `csv` | file name |
| `rows` | admin row count |
| `columns` | `ADMIN_COLUMNS` verbatim |
| `sources` | per dataset: `batch_id`, `payload_sha256`, `published` |
| `join_status` | counts per join_status value |
| `exclusions` | non-zero exclusion counters |
| `csv_sha256` | SHA-256 of the CSV bytes |
| `exported_at` | ISO timestamp (metadata only) |
| `selected_periods` | `{population_year, households_period}` as chosen |

**Needs sidecar** carries `view="integrated_needs"`, `csv`, `rows`, `columns`
(`NEEDS_COLUMNS`), `sources`, `csv_sha256`, `exported_at`,
`selected_periods`. It has no `join_status`/`exclusions` because at this grain
every row is a measurement, not a join outcome.

---

## 8. Quality report schema

`quality_report(store, …)` returns:

```
{
  "datasets": {
    "<dataset>": {
      "published": bool,
      "batch_id": str, "rows": int, "adm4_rows": int,
      "units": [str], "periods": [str], "horizons": [str],
      "sources": [str], "needs_null_horizons": int
    }, ...
  },
  "join": { … build_integrated().report … },
  "registry": {"codes": int}
}
```

An unpublished dataset is reported as exactly `{"published": false, "rows": 0}`.
No national, provincial or global figure is substituted for a missing source; the
report states the source is absent and stops there.

---

## 9. Operator controls

`python -m integration.source_cli` (store root via the global `--store` flag):

| command | purpose |
|---|---|
| `quality [--population-year Y] [--households-period P]` | print the quality report + join feasibility |
| `integrated [--out FILE] [flags]` | describe the join; write the admin CSV only when `--out` is given |
| `export-integrated --out FILE [--needs-out FILE] [flags]` | write the admin view and optionally the needs view with sidecars |

Period flags default to empty, i.e. **no default period is assumed**. Selecting a
period is an explicit operator decision recorded in `selected_periods`.

---

## 10. Boundaries

- Read-only over published documents; the store is never written by C8.
- No KK→population conversion, no WorldPop back-fill for missing KK, no summing
  across Dukcapil years, no zeroing of a null SADD horizon, and no "correction"
  of the documented 5 L vs 20 L first-day drinking-water note.
- Registry is used for labels only.
- Scheduler remains disabled (dry-run only); C8 adds no trigger.
