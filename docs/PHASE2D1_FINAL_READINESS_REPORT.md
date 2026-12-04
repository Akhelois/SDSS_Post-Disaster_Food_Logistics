# Phase 2D.1 - Final Readiness Report

Verdict: **READY FOR 2020-2025 NATIONAL ACQUISITION, NOT READY FOR A 2025-ONLY
PUBLISH** unless the Sepatin 2020-2023 history is explicitly retired.

Date: 2026-11-27. Audit only: no live WorldPop request, no ingestion, no staging,
no publication, no completion-index creation, no store write. Companion documents:
`PHASE2D1_PREFLIGHT_AUDIT.md` (evidence), `PHASE2D1_YEAR_SCOPE_COMPARISON.md`
(offline plans).

---

## 1. Resolved inconsistencies

### 1.1 The 490 vs 491 request estimate

The two numbers count different units and both are correct.

| Figure | Unit | Composition |
|---|---|---|
| **489** | plan work units | 488 `/v3/batch` batches + 1 fallback unit (Sepatin) |
| **491** | HTTP requests | 489 batch POSTs + 2 fallback chunk POSTs |
| **492** | HTTP requests incl. catalogue | + 1 `GET /v3/catalog` |

- The fallback unit is **one** `Batch` but `plan_part_chunks` splits
  `ID6403120001`'s 68,824 vertices into 2 disjoint parts → **2** `/v3/population`
  POSTs.
- `run_sync` will issue neither of those again if the index proved them done; the
  index is empty, so both are real requests.
- The catalogue request is real only when the release is not known in advance
  (`plan_cli run` without `--release`); with `--release R2025A_100m` the code
  skips the fetch and the count is 491.

**Resolution: 489 + 1 fallback = 490 plan units; 489 + 2 chunk POSTs = 491 HTTP
requests; 492 including the catalogue.** No contradiction exists in the code or
the reports - the prior text conflated plan units with HTTP requests.

### 1.2 Completion-index state

`backend/integration_store.worldpop/` **does not exist**. There is no
`completed.jsonl`, no `rows/`, no `missing/`. Reported in audit §C.

Consequences:
- Sepatin 2020-2023 is **not** represented in any index; it exists only as 4 rows
  in `published/fact_population.json` and in its staging copy.
- Resume is safe but non-saving: a 2020-2025 run re-requests Sepatin 2020-2023 via
  the fallback. No duplicate `(ADM4_PCODE, year)` can result (§C).

### 1.3 Release and year availability

| Notion | Result |
|---|---|
| Catalogue declares (R2025A, 100 m) | 2015-2030 |
| API contract accepts | 2015-2030 (`identity.SUPPORTED_YEARS`, `/batch` 422 bound) |
| Published in the real store | 2020, 2021, 2022, 2023 (Sepatin only) |
| Proposed nationally | 2025, optionally 2020-2025 |

Per-desa per-year availability for the national set is **unproven** beyond
Sepatin via `/population`. See §4 risk U1.

### 1.4 Sepatin in the proposed publication

- A **2020-2025** national publish produces one row per `(adm4, year)` for all six
  years, superseding the 4 existing rows with correct values and provenance. No
  duplicates (`_assert_unique_rows`). Recommended.
- A **2025-only** publish replaces the document with 2025 rows only; the 4 Sepatin
  2020-2023 rows leave the live dataset (recoverable from `backups/`, which the
  publish creates). See R1.

### 1.5 Integrity

All production hashes identical before and after the audit (§G of the audit doc).
No file outside `docs/` was created or modified. `backups/` is still empty.

---

## 2. Readiness gates

| Gate | Status |
|---|---|
| Implementation matches Phase 2D reports | PASS (§A) |
| Request accounting reconciled | PASS (§1.1) |
| Completion index absent, resume safe | PASS (§1.2) |
| Year scope justified offline | PASS (§1.3, comparison doc) |
| Sepatin accounted for | PASS for 2020-2025; FAIL for 2025-only unless retired (§1.4) |
| Store hashes unchanged | PASS (§1.5) |
| No live request / write | PASS |

---

## 3. Recommended acquisition command (not executed)

```
cd backend
python -m integration.worldpop.plan_cli run --years 2020 2021 2022 2023 2024 2025 \
  --release R2025A_100m --batch-years 1
```

Cost: 2,937 HTTP requests (2,934 `/batch` + 2 fallback POSTs + 1 catalogue),
≈ 491,472 rows, ≈ 317 MB published. Anonymous quota (1,000/day) needs 3 resumed
days; an API key (10,000/day) fits in one but still needs several hours at the
observed 60 req/min concurrency ceiling.

If the deliverable is genuinely 2025-only and the Sepatin history may be retired:
`--years 2025` → 492 requests, ≈ 82 k rows, ≈ 53 MB, one anonymous day.

---

## 4. Unresolved risks

- **U1 - per-desa year coverage unproven for 2020-2024.** No captured national
  evidence that all 81,912 desa return a value for those years through `/batch`.
  Mitigation: `assert_exact_coverage` + the `missing/` ledger report gaps; a first
  national run will reveal them. Not a blocker, an unknown.
- **R1 - 2025-only publish drops Sepatin 2020-2023** from the live document. Avoid
  by choosing 2020-2025, or accept + restore from `backups/`.
- **R2 - uneven per-year coverage** in a 6-year document with no per-year
  completeness flag. Honest, not data loss.
- **R3 - the current stored `meta.provenance.endpoint`** says `/v3/batch` while all
  4 rows say `/v3/population`. Cosmetic; corrected by the next publish.
- **U2 - Section 4 of prior arithmetic (490)** must not be quoted as an HTTP count;
  use 491/492 (§1.1).

No code defect was found that blocks acquisition. R1 is an operator scope
decision, not a publication-code bug; no code was changed.
