# Phase 2K — National Planner Audit (B1)

Offline only. **No live WorldPop request, no quota probe, no national
acquisition, no staging/publication to `backend/integration_store/`, no
external download, no scheduler activation, no git command.** The four
published Sepatin rows are byte-identical before and after every run in this
phase (see `PHASE2K_PUBLICATION_PREFLIGHT.md` §1).

Scope: prove that the plan covering the full national target — 81,912 ADM4
villages × 6 years (2020–2025) = 491,472 village-year keys, release
`R2025A_100m` — is complete, deterministic, limit-clean and free of silent
exclusions.

Two proofs are combined:

* **plan object** — `plan_batches` over the real boundary
  (`scratch/phase2k/b1_national_plan.py` → `b1_summary.json`);
* **executed scope** — the *real runner* over the real boundary with a
  recording/refusing transport, which shows the plan the runner actually
  executes and the ledger it actually opens
  (`scratch/phase2k/b6_national_ledger_scope.py`).

---

## 1. Artifacts

| Artifact | Lines | SHA-256 |
|---|---|---|
| `scratch/phase2k/b1_national_plan.py` | 273 | `f7caee1084c4722c97b57c94204c7088981950ced2049b025974cf5b010eac6f` |
| `scratch/phase2k/b1_summary.json` (this run) | — | `e3013d40b38f02dbe72d723d9f31e3a0321c339b1247276ed9f4354545df5dc9` |
| `scratch/phase2k/b6_national_ledger_scope.py` | 100 | `840a250ddc000c286903d306a4cfccab331274690c9c051fd63958e61a3ab6a6` |

Commands:

```
python scratch/phase2k/b1_national_plan.py          # exit 0, 94 s (load 54 s, plan 18 s)
python scratch/phase2k/b6_national_ledger_scope.py  # exit 0, 269 s
```

`b1_summary.json` is not byte-stable across runs: it carries
`load_seconds`/`plan_seconds` timings. The previous run's hash
(`b7c12e90…02ef`) differs only in those timing fields; every measured quantity
below is reproduced identically.

## 2. Inputs inspected (real, unmodified)

| Input | Path | Key |
|---|---|---|
| Boundary | `backend/data/batas_desa/IDN_Final_WGS84.parquet` | `ADM4_PCODE` |
| Village registry | `backend/integration_store/registry/desa_index.json` | `records[].adm4`, `records[].provinsi` |
| Planner | `backend/integration/worldpop/planner.py` (`plan_batches`, `Limits`) | — |
| Boundary loader | `backend/integration/worldpop/boundary.py` (`load_features`, `boundary_vintage_of`) | — |
| Request body | `backend/integration/worldpop/client.py` (`build_request_body`) | — |
| Fallback request shape | `backend/integration/worldpop/population.py` (`examine`, `plan_budget_chunks`, `plan_requests`, `request_metrics`, `budget_reasons`) | — |

Geometry truth comes from `boundary.load_features()` only, and the province map
from the registry.

## 3. Boundary facts

| Check | Result |
|---|---|
| features | 81,912 |
| unique ADM4 codes | 81,912 |
| duplicate codes | 0 |
| format failures (`boundary.PCODE_RE`, `\AID\d{10}\Z`) | 0 |
| zero-area features | 0 |
| zero-vertex features | 0 |
| total vertices | 15,780,297 |
| max vertices in one feature | 68,824 (`ID6403120001`) |
| boundary vintage | `validOn 2020-04-01` |
| registry codes | 81,912 |
| codes in boundary but not registry | 0 |
| registry codes not in boundary | 0 |

Boundary and registry agree exactly: 81,912 ↔ 81,912, no orphans in either
direction.

## 4. Plan facts (plan object)

| Check | Result |
|---|---|
| release | `R2025A_100m` |
| years | 2020, 2021, 2022, 2023, 2024, 2025 |
| planned pairs | **491,472** |
| isolated pairs | 6 (one village × 6 years) |
| planned ∪ isolated | **491,472** (equals `81,912 × 6`) |
| villages requested | 81,912 |
| villages excluded from requests | **0** |
| `/batch` batches | 2,934 |
| fallback batches (`/population`) | 1 |
| requests per year pass | 490 (489 `/batch` + 1 fallback chunk) |
| planned batch pixels | 387,447,757,092 |
| all pixels (incl. fallback) | 387,503,456,602 |
| max batch body bytes (plan estimate) | 1,264,960 |
| max body bytes any request (plan estimate) | 1,652,456 |
| mean features per batch | 167.5 |
| determinism (re-plan → identical batch ids) | **true** |
| constraint violations | `[]` |

**Every one of the 491,472 keys is accounted for by a request.** Nothing is
dropped: the single isolated village is re-shaped into a fallback rather than
excluded.

## 5. Requests by endpoint and year

| Endpoint | Requests |
|---|---|
| `/batch` | 2,934 |
| `/population` (fallback chunks) | 2 |
| catalogue | 1 |
| **total HTTP** | **2,937** |

| Year | `/batch` | fallback chunks | total |
|---|---|---|---|
| 2020 | 489 | 1 | 490 |
| 2021 | 489 | 1 | 490 |
| 2022 | 489 | 1 | 490 |
| 2023 | 489 | 1 | 490 |
| 2024 | 489 | 1 | 490 |
| 2025 | 489 | 1 | 490 |
| **sum** | **2,934** | **6** | **2,940** |

The fallback is one batch covering all six years; it splits into two
`/population` chunks, each carrying all six years, so it contributes one
request to each year column. The HTTP ledger counts it twice, not six times
(`2 + 1 catalogue`), which is why §5's endpoint table sums to 2,937 HTTP
requests and the year table sums to 2,940 year-requests.

## 6. Requests by province (34 provinces)

| Province | Villages | `/batch` |
|---|---|---|
| Aceh | 6,576 | 96 |
| Bali | 716 | 48 |
| Banten | 1,552 | 54 |
| Bengkulu | 1,518 | 24 |
| Daerah Istimewa Yogyakarta | 438 | 24 |
| Dki Jakarta | 270 | 12 |
| Gorontalo | 736 | 36 |
| Jambi | 1,565 | 48 |
| Jawa Barat | 5,973 | 228 |
| Jawa Tengah | 8,569 | 246 |
| Jawa Timur | 8,575 | 300 |
| Kalimantan Barat | 2,132 | 132 |
| Kalimantan Selatan | 2,008 | 42 |
| Kalimantan Tengah | 1,574 | 144 |
| Kalimantan Timur | 1,032 | 132 (+1 fallback) |
| Kalimantan Utara | 482 | 72 |
| Kepulauan Bangka Belitung | 391 | 18 |
| Kepulauan Riau | 418 | 24 |
| Lampung | 2,676 | 36 |
| Maluku | 1,243 | 54 |
| Maluku Utara | 1,230 | 48 |
| Nusa Tenggara Barat | 1,144 | 54 |
| Nusa Tenggara Timur | 3,323 | 144 |
| Papua | 3,837 | 300 |
| Papua Barat | 1,595 | 90 |
| Riau | 1,876 | 84 |
| Sulawesi Barat | 650 | 12 |
| Sulawesi Selatan | 3,058 | 72 |
| Sulawesi Tengah | 2,025 | 60 |
| Sulawesi Tenggara | 2,340 | 42 |
| Sulawesi Utara | 1,839 | 48 |
| Sumatera Barat | 1,165 | 42 |
| Sumatera Selatan | 3,264 | 84 |
| Sumatera Utara | 6,122 | 84 |
| **total** | **81,912** | **2,934** |

Batch counts are per year pass; the national run executes this set six times.

## 7. Isolated villages and fallback schedule

| Village | Province | Reason | Derivation |
|---|---|---|---|
| `ID6403120001` | Kalimantan Timur | `68824 vertices exceeds the 50000 limit` | `disjoint-part-chunks` |

Only one village of 81,912 is isolated, and for a single reason: it exceeds the
`/batch` per-request vertex cap (`MAX_VERTICES = 50_000`) on its own.

| Chunk | Vertices | Pixels | Body bytes | Years | Overlap |
|---|---|---|---|---|---|
| 0 | 48,513 | 107,255,293 | 1,970,538 | 2020–2025 | — |
| 1 | 20,311 | 65,457,134 | 825,037 | 2020–2025 | 0 (disjoint) |

Fallback preflight, independently recomputed with `population`:

| Check | Result |
|---|---|
| `overlap_area == 0` (parts disjoint) | true |
| `is_valid` | true |
| every chunk carries all six years exactly once | true |
| chunk pixels under `CLIENT_PIXEL_BUDGET` (200 M) | true (107 M, 65 M) |
| chunk body under `MAX_BODY_BYTES` (2 MB) | true (1.97 MB, 0.83 MB) |
| full feature vertex count vs `/batch` cap | **exceeds** — by design (this is *why* it is a fallback) |

`fallback_constraint_violations` records one entry, reason `["vertices"]`, for
the whole feature. That is expected: the *declared whole-feature* count is what
removes it from `/batch`. The real chunked request shape is what is enforced,
and it passes every budget.

Expected village-year coverage: `81,912 × 6 = 491,472` requested pairs;
`491,466` via `/batch` + `6` via the fallback = `491,472`.

## 8. Executed scope — the real runner, real boundary

`b6_national_ledger_scope.py` runs `runner.run_sync` on the real boundary with a
transport answering the catalogue and returning a daily-quota 429 to every
POST:

```
status          rate_limited
plan_batches    2,934
plan_fallbacks  1
ledger_total    491,472
ledger_counts   {"planned": 491,472, "positive": 0, "zero": 0, "nodata": 0,
                 "missing_response": 0, "invalid_response": 0,
                 "failed": 0, "geometry_failure": 0}
published       {}
```

The runner's own plan and the runner's own durable ledger scope are 491,472
keys. This is not the B1 harness's model of the plan; it is the production code
path.

## 9. Defect found and fixed in this audit

1. **B1 harness hang** — the verification step rebuilt each batch's feature list
   with a quadratic scan (`[f for f in facts if f.adm4 in batch.adm4_codes]`).
   Replaced with an O(n) `fact_by_code` map built once. `plan_seconds` fell from
   >hours to 18.1 s. Harness-only; no backend module changed.
2. **Production defect (backend)** — the executor did not stop a run on a 429;
   it drained the whole queue. Found by the national probe, not by the small
   plans. Fixed in `client.Executor.run`; see
   `PHASE2K_RUNNER_RECOVERY_AUDIT.md` §8. Reportable consequence for planning:
   the pre-fix national probe issued **2,934 POSTs** in 269 s against a
   transport that refused every one.

## 10. What this does not prove

- Format validity is asserted against `boundary.PCODE_RE` (authoritative). The
  harness's own `\AID\d{10}\Z` agrees with every observed code but is not
  independent evidence.
- No request was sent, so planner *predictions* of pixel cost and body size are
  not corroborated by a live response. They are conservative (a 20 % client
  margin below the server cap).
- The absolute per-request timings are host-dependent: a full national pass at
  the anonymous rate is quota-bound, not CPU-bound, but the CPU cost of
  serialising 2,934 bodies is measured in
  `PHASE2K_QUOTA_SCHEDULING_PLAN.md` §5.1.
