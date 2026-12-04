# Phase 2F — Request Efficiency Analysis

Offline only. Every number below was reproduced with
`planner.plan_batches(boundary.load_features(None), release="R2025A_100m", years=…, batch_years=…)`
against the frozen boundary
(`backend/data/batas_desa/IDN_Final_WGS84.parquet`, 81,912 desa, `validOn
2020-04-01`). **No HTTP request was issued.** Request cost = every `/batch`
POST + every `/population` chunk POST + the per-`run` `/v3/catalog` GET.

Reproduce any row (offline, no network):

```
cd backend
python -m integration.worldpop.plan_cli plan --years 2020 2021 2022 2023 2024 2025 --batch-years 1 --release R2025A_100m
python -m integration.worldpop.plan_cli plan --years 2020 2021 2022 2023 2024 2025 --batch-years 2 --release R2025A_100m
```

---

## 1. Verified request counts (this phase)

| Scope | `batch_years` | `/batch` | isolated desa | fallback POSTs | catalogue | **Total HTTP** |
|---|---|---|---|---|---|---|
| 2020 | 1 | 489 | 1 | 2 | 1 | **492** |
| 2020–2021 | 1 | 978 | 1 | 2 | 1 | **981** |
| 2020–2025 | 1 | 2,934 | 1 | 2 | 1 | **2,937** |
| 2020–2021 | 2 | 763 | 4 | 8 | 1 | **772** |
| 2022–2023 | 2 | 763 | 4 | 8 | 1 | **772** |
| 2024–2025 | 2 | 763 | 4 | 8 | 1 | **772** |
| 2020–2025 | 2 | 2,289 | 4 | 8 | 1 | **2,298** |
| 2020–2021–2022 | 3 | 1,048 | 18 | 36 | 1 | **1,085** |
| 2020–2025 | 3 | 2,096 | 18 | 36 | 1 | **2,133** |
| 2020–2025 | 6 | 1,985 | 81 | 162 | 1 | **2,148** |

`fallback POSTs = isolated × 2`: every fallback desa has a MultiPolygon over the
50,000-vertex cap and splits into **2** whole-part chunks (`population.plan_part_chunks`).
Sepatin is the only such desa at `batch_years=1`; 3 more appear at `batch_years=2`
(desa whose area × 2 years exceeds the pixel budget), 17 more at 3, 80 more at 6.

---

## 2. Why `batch_years > 1` saves requests — and what it costs

The plan is packed by pixel budget: `pixels_for = Σ(area_km²) × 29,800 × n_years`
(`planner.py:62-64,109-110`), capped at `CLIENT_PIXEL_BUDGET = 200,000,000`
(20 % under the server's `anon_max_request_size 250,000,000`). Grouping N years
into one request makes each desa cost N× more pixels, so fewer desa fit per
batch at the same total work — hence 2,934 (1 y) → 2,289 (2 y) → 2,096 (3 y) →
1,985 (6 y) requests, a **~32 % reduction at 6 years**.

The cost is on the *fallback* side and on *failure units*:

- More desa exceed one request's pixel budget as years grow (1 → 4 → 18 → 81
  isolated desa). Each becomes a `/population` fallback with a disjointness
  proof and 2 POSTs. At 6 years that is 81 fallback desa to validate.
- A single `/batch` covering 6 years of up to 1,000 desa is a much larger unit:
  a `413`/`422` or a transport failure loses six years of that batch's work and
  forces a split (each split rebuilds child batches, `client._sub_batch`).

Measured body/pixel headroom per batch (max across all batches):

| `batch_years` | max body bytes | % of 2 MB client cap | max pixels | % of 200M budget |
|---|---|---|---|---|
| 1 | 1,264,960 | 63.2 % | 199,999,199 | 100.0 % |
| 2 | 1,244,120 | 62.2 % | 199,998,575 | 100.0 % |
| 3 | 1,234,376 | 61.7 % | 199,996,994 | 100.0 % |
| 6 | 1,217,720 | 60.9 % | 199,998,378 | 100.0 % |

Batches are packed to the pixel budget at every grouping, so **413
`cost_limit_exceeded` is structurally unlikely** (client budget is 20 % below the
server cap; body is ~60 % of the client's own 2 MB cap and far below the server's
10 MB). The residual per-request risks are `422 invalid_geometry` (shape-driven,
not budget-driven) and transient `5xx`.

---

## 3. Single-year versus multi-year, in scheduling terms

The acquisition is bound by the **anonymous daily bucket (1,000 requests/day)**,
not by wire time (60/min ⇒ a 772-request day is ≈ 13 min of paced wire time;
~2,937 requests is under an hour of wire time but spans three buckets).

Because a run that exhausts the bucket mid-flight persists **nothing**
(`runner.run_sync` returns at `runner.py:199-202` before `_persist_new_batches`
at `runner.py:239` — gap **G1**), each scheduled day must finish its whole scope
under 1,000 requests *in one process*. The per-day budget therefore sets the
schedule, and the schedule sets how much `batch_years` grouping can be used:

| Day scope | `batch_years` | Requests/day | Headroom under 1,000 | Days (incl. publish) |
|---|---|---|---|---|
| 1 year | 1 | 492 | **508** | 6 + 1 = 7 |
| 2 years | 1 | 981 | **19** | 3 + 1 = 4 (unsafe — see §4) |
| 2 years | 2 | 772 | **228** | 3 + 1 = 4 |
| 3 years | 3 | 1,085 | **−85 (over)** | not viable |

Two facts make multi-year batching the efficient choice:

1. **Batch ids are stable across scopes.** Verified this phase: the 489 ids of a
   single-year-2020 plan are a strict subset (489/489) of the 2,934 ids of the
   2020–2025 `batch_years=1` plan; and the 763 ids of each 2-year pair at
   `batch_years=2` are a strict subset (763/763) of the 2,289 ids of the 6-year
   `batch_years=2` plan. A scoped dry run therefore pre-populates the completion
   index for the publish run.
2. **The publish run then costs almost nothing.** After six single-year days the
   publish run (`6 y`, `batch_years=1`) re-requests only the 6-year fallback (2
   POSTs) + 1 catalogue GET = **3 requests**. After three 2-year days at
   `batch_years=2` the publish run (`6 y`, `batch_years=2`) re-requests the 4
   six-year fallbacks (8 POSTs) + 1 catalogue GET = **9 requests**.

The fallback id is **not** scope-stable (`wpop-pop-08f2ea42…` for 2020 vs
`wpop-pop-42dc14f3…` for 2020–2025), so Sepatin is always re-acquired by the
publish run regardless of schedule. That is 2 POSTs (1-year day) or 8 POSTs
(2-year day, 4 fallbacks) — already counted above.

---

## 4. Quota: verified facts vs assumptions

| Claim | Status | Source |
|---|---|---|
| Anonymous daily limit 1,000 | **Verified (captured)** | `x-ratelimit-limit: 1000` on `h_point.txt` / `h_multi.txt`; `health.json` `anon_daily_requests: 1000` |
| Anonymous 60/min | **Verified (declared + headers)** | `x-ratelimit-minute-limit: 60`; `health.json` |
| Anonymous 3 concurrent | **Verified (declared + observed 429 on 4th)** | `health.json` `anon_concurrent_requests: 3`; Phase 2B §T10 |
| One shared bucket across endpoints | **Verified (header accounting)** | `remaining` 995 (`GET /point`) → 992 (`POST /batch`) same reset |
| `GET /v3/catalog` consumes the bucket | **Planning assumption (conservative)** | No capture isolates a catalogue GET; a GET demonstrably decrements, so count it as 1 |
| `/v3/health` free | **UNCONFIRMED** | ~35 of ~45 audit calls charged; the exempt subset was never identified |
| Key tier 10,000/day, 300/min, 6 concurrent | **Declared, UNCONFIRMED in practice** | `health.json`; **no key is configured anywhere** (§7 of the audit doc) |
| Effective quota on the future run day | **UNCONFIRMED** | Last capture 2026-11-24; cannot probe without a live request (prohibited) |
| Reset boundary | UTC midnight (`T00:00:00Z`) = **07:00 Asia/Jakarta** | `x-ratelimit-reset` |

**Do not plan against 10,000/day.** No key exists. **Do not probe.** The plan
budgets 1,000/day with headroom and re-verifies on the live run day by reading
`x-ratelimit-limit` on the first response (a real, already-planned request), not
by a quota probe.

The Phase 2E "six-day" figure assumed 492/day at `batch_years=1`. That is
**correct but not minimal**: three 2-year days at `batch_years=2` carry 772/day
with 228 headroom and total 2,325 requests over 4 days — **~21 % fewer requests
and 3 fewer days** (see `PHASE2F_NATIONAL_ACQUISITION_RECOMMENDATION.md`).

The Phase 2E "three-day" figure (981/day, `batch_years=1` two-year days) is
**rejected for a second reason** beyond its 19-request headroom: a single
unbudgeted `422` split at national scale overruns the bucket and, by G1,
discards the entire day. `batch_years=2` also triples the fallback count (1 → 4),
so it is not free.

---

## 5. Can the same endpoint cover 2020–2025 without another integration?

**Yes.** `identity.SUPPORTED_YEARS = 2015…2030` (`identity.py:45-47`) and
`/v3/health` `max_years_per_request: 16`. Years 2020–2025 are all inside the
supported window and are served by the same `POST /v3/batch` and
`POST /v3/population` calls already implemented. The catalogue
(`docs/…scratch/phase2c_worldpop_catalog.txt`) lists every year 2015–2030
including 2020–2025. No `/v3/point`, download, STAC, or raster endpoint is needed.

The only constraint on multi-year requests is the **pixel budget** (§2), which is
a local planner safety limit (`CLIENT_PIXEL_BUDGET = 200_000_000`) *below* the
server's `anon_max_request_size = 250_000_000`, and far below the area cap
`anon_max_area_km2 = 100_000` (each desa ≤ ~3,356 km² at 2 years, ~1,119 km² at 6
— both negligible against 100,000 km²). Multi-year requests do **not** risk the
server's area limit; they only push more desa into the `/population` fallback.

---

## 6. Request-count bottom line

| Strategy | Requests | Days | Requests/day | Headroom/day |
|---|---|---|---|---|
| `batch_years=1`, 1 year/day (Phase 2E Schedule A) | **2,955** | 7 | 492 | 508 |
| `batch_years=1`, 2 years/day (Phase 2E Schedule B) | **2,946** | 4 | 981 | 19 (unsafe) |
| **`batch_years=2`, 2 years/day (recommended)** | **2,325** | **4** | **772** | **228** |
| `batch_years=2`, single 6-year run | 2,298 | ≥ 3 (bucket) but G1 blocks resume | — | — |
| `batch_years=3`, 3 years/day | 3×1,085 | — | 1,085 | over cap |

The full 2,937-request `batch_years=1` six-year plan cannot be requested in one
anonymous day (2,937 > 1,000) and, by G1, cannot be resumed across days without a
code change. Efficiency therefore comes from **2-year batching at 772/day**, not
from the year count alone.
