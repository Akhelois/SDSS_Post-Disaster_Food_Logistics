# Phase 2D.1 — Year Scope Comparison

Offline plans only. Boundary: `backend/data/batas_desa/IDN_Final_WGS84.parquet`
(`validOn 2020-04-01`, 81,912 desa). Release `R2025A_100m`. `batch_years=1`
(the `run_sync` default). No HTTP request was issued.

Reproduce any row with:

```
cd backend
python -m integration.worldpop.plan_cli plan --years 2025 --release R2025A_100m
python -m integration.worldpop.plan_cli plan --years 2020 2021 2022 2023 --release R2025A_100m
python -m integration.worldpop.plan_cli plan --years 2020 2021 2022 2023 2024 2025 --release R2025A_100m
```

---

## 1. Scenario summary

| Scope | Plan batches | Isolated | Fallback units | Fallback POSTs | `/v3/catalog` | **HTTP minimum** | Rows (fully populated) | Published doc |
|---|---|---|---|---|---|---|---|---|
| **2025 only** | 489 | 1 | 1 | 2 | 1 | **492** | 81,912 | ≈ 52.8 MB |
| **2020–2025 (6 y)** | 2,934 | 1 | 1 | 2 | 1 | **2,937** | 491,472 | ≈ 316.8 MB |
| **2020–2023 (4 y)** | 1,956 | 1 | 1 | 2 | 1 | **1,959** | 327,648 | ≈ 211.2 MB |

The single isolated desa is `ID6403120001` (Sepatin, 68,824 vertices) in every
scenario. All other desa fit `/v3/batch` at one year per request, so
`batches ≈ desa − 1` and scales linearly with the year count (489 → 978 → 1,467 →
1,956 → 2,445 → 2,934).

Fallback POSTs do **not** scale with years: the one fallback batch carries every
planned year, and its 2 chunk POSTs come from geometry (28 parts > `MAX_PARTS`
per chunk body), not from the year count. 6 years → still 2 POSTs.

---

## 2. Daily quota

Catalogue: anonymous `1000/day`, API key `10000/day` (captured `/v3/health`).

| Scope | HTTP min | Anonymous (1000/day) | With key (10,000/day) |
|---|---|---|---|
| 2025 | 492 | fits in 1 day | 1 day |
| 2020–2023 | 1,959 | needs ≥ 2 days | 1 day |
| 2020–2025 | 2,937 | needs ≥ 3 days | 1 day |

2025-only fits an anonymous key in one day with ~508 to spare. Any multi-year
scope requires either a key or a multi-day resume — and resume is currently
impossible to verify because the completion index does not exist (§C of the audit;
it will be created by the first live run and is incremental thereafter).

---

## 3. Storage

Measured per-row cost of the current published document: **632 B/row**
(2,528 B of rows ÷ 4 rows, `indent=1`, `sort_keys=True`). Row count and size scale
linearly:

| Scope | Rows | `staging/.../rows.jsonl` (566.5 B/row measured) | `published/fact_population.json` |
|---|---|---|---|
| 2025 | 81,912 | ≈ 46.4 MB | ≈ 52.8 MB |
| 2020–2023 | 327,648 | ≈ 185.6 MB | ≈ 211.2 MB |
| 2020–2025 | 491,472 | ≈ 278.4 MB | ≈ 316.8 MB |

Peak disk during a publish is roughly `staging + published + backup`
(≈ 3× the published size) because the previous document is copied to
`backups/` before the atomic swap. For 2020–2025 plan on **~1 GB free** of
headroom, plus the completion index (`rows/<id>.jsonl`, roughly one staging copy
retained, ≈ 278 MB).

`published` and `staging` are size-linear in `rows`; nothing about the
partitioning inflates them.

---

## 4. Binding limits per request

Measured across all 489 one-year `/batch` batches of the 2025 scope:

| Limit | Server/doc | Measured max | Headroom |
|---|---|---|---|
| Features/request | 1,000 | 168 | ample |
| Vertices/request | 50,000 | ≤ 49,999 by construction | exact |
| Pixels/request | 250,000,000 (anon) | 199,999,199 | 20 % (client budget 200 M) |
| Area/request | 100,000 km² (anon) | 6,708 km² | 15× |
| Body bytes | 2,000,000 (proxy) | 1,264,960 | 37 % |

The binding constraint is **pixels**, not area or counts. The planner's
`CLIENT_PIXEL_BUDGET` (200 M) is what determines 489 rather than fewer batches.
No batch is near the anonymous 100,000 km² cap, so a 413 from area is unlikely;
a 422 from vertex/first-part complexity is possible only for the one already-isolated
desa, which is routed to `/v3/population`.

---

## 5. Sepatin reconciliation per scenario

Existing published Sepatin rows: `ID6403120001`, years 2020, 2021, 2022, 2023
(`published/fact_population.json`). Primary key `(admin_code, source, year)`.

| Scope | Collides with existing Sepatin keys? | Reconciliation |
|---|---|---|
| **2025 only** | No — Sepatin has no 2025 row | **Not reconciled.** The whole-document swap replaces the file with 2025-only rows; the four 2020–2023 rows exit the live document (recoverable only from `backups/`). **Not recommended** unless the 2020–2023 rows are intentionally retired. |
| **2020–2023** | Yes, all 4 keys | Recovered through the same fallback (2 POSTs, all 4 years in one batch). Sepatin rows are rewritten with fresh `retrieved_at`/`response_sha256`; values are expected to be stable. Old staging + backup retained. |
| **2020–2025** | Yes, 4 of 6 years; 2024/2025 are new | **Recommended.** One row per `(adm4, year)` for all six years; the four existing keys are overwritten (not duplicated), 2024–2025 added. Sepatin is preserved inside the national document, no separate artifact needed. |

No scenario can produce duplicate `(ADM4_PCODE, year)` records: the planner emits
each desa once per year (a desa is either in a `/batch` or in the fallback, never
both), the fallback emits one row per year, and `_assert_unique_rows` refuses the
publish otherwise.

---

## 6. Recommendation

- If the deliverable is **a national document with the existing Sepatin history
  intact**: use **2020–2025**. Cost 2,937 requests, ≈ 491 k rows, ≈ 317 MB
  published. Requires an API key or 3-day resume.
- If **only 2025 is needed** and the Sepatin history is acknowledged as retired
  data recoverable from `backups/`: use **2025 only**. Cost 492 requests, fits one
  anonymous day, ≈ 82 k rows, ≈ 53 MB.
- **Do not** select 2020–2023 alone: it costs 1,959 requests (2 days) and publishes
  a document that still has no 2025 value.
