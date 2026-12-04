# Phase 2I — Next Steps (awaiting authorisation)

Phase 2I is complete at the implementation and offline-verification layer only.
Everything below requires an explicit operator decision. **Nothing in this file
has been executed.**

---

## 1. What is now possible

| Capability | Where |
|---|---|
| Cost a `/population` request against `CLIENT_PIXEL_BUDGET` / `MAX_BODY_BYTES` before sending | `population.PopulationClient._post_planned` → `request_metrics` → `budget_reasons` |
| Split an over-budget multi-year request deterministically | `population.plan_requests` |
| Fail one unschedulable year explicitly, never as a server 413 | `population.RequestBudgetError` |
| Record every `(ADM4_PCODE, year)` status durably and resumably | `ledger.StatusLedger`, `runner._record_ledger` |
| Report national coverage without overstating it | `ledger.coverage_report` (`complete` vs `acquired_complete`) |
| Prove a publication from the file alone | `store._canonical_hash` / `payload_sha256` |
| Abort a publish if the backup cannot be verified | `store._backup_integrity` |
| Refuse partial coverage instead of labelling it complete | `store.publish_batch(expected_keys=…)` |

## 2. Authorisations required before a national run

Each of these is a separate decision; none is implied by the other.

1. **Live API budget.** A national pass over 81,912 villages × 6 years consumes
   real WorldPop `/batch` and `/population` quota. The daily bucket, the
   concurrency, and the wall-clock window must be approved first.
2. **Real store target.** `SDSS_INTEGRATION_STORE` (or `--store`) must be pointed
   at the intended root. The ledger lives at `<store_root>.worldpop/ledger/`;
   the published file at `<store_root>/published/fact_population.json`.
3. **Publication scope.** Whether this pass publishes or only stages
   (`--dry-run`).
4. **Scheduler.** Whether any cron/daemon wrapper is created (`plan_cli run` is a
   single synchronous pass; no scheduler exists in this phase).

## 3. Recommended sequence when authorised

### 3.1 Offline dry-run shape check (no network)

```bash
# from backend/
python -m integration.worldpop.plan_cli plan --years 2020 2021 2022 2023 2024 2025
python -m integration.worldpop.plan_cli status
```

Expected: the plan reports batches + the four isolated fallbacks; `status`
reports completion/ledger counts without any request. Both are read-only against
the store metadata.

### 3.2 Small live slice before the national pass

Acquire **one** known-tight village end-to-end (all six years) into a
**temporary** store root, then verify:

- `published` status, 6 rows, `payload_sha256` recomputable from the file;
- ledger `acquired_complete == true` for that village's 6 keys;
- a backup `<batch_id>.json` + `.sha256` exists for any replaced document.

Only after that slice is clean should the national pass be considered.

### 3.3 National pass

```bash
# requires authorisation (2) and (3); --confirm-network is mandatory for a live pass
python -m integration.worldpop.plan_cli run --years 2020 2021 2022 2023 2024 2025 \
    --confirm-network
```

```bash
python -m integration.worldpop.plan_cli status
```

Acceptance for the national run:

- `coverage_report(...)["total"] == 491472`;
- `counts` sums to `total` exactly (the report raises `LedgerError` otherwise);
- `acquired_complete == true`, i.e. every key is `positive | zero | nodata`
  and **no** key is `failed` / `geometry_failure` / `missing_response` /
  `invalid_response` / `planned` / `unrecorded`;
- `nodata` is reported as its own count and no `nodata` key appears as a `0` row;
- the published document's `payload_sha256` recomputes from its `rows`.

## 4. Known limits to decide on before running

| Limit | Effect | Decision needed |
|---|---|---|
| One part whose single-year cost exceeds `CLIENT_PIXEL_BUDGET` (200 M) | `RequestBudgetError` raised before send; the key ends `failed` | Accept as recorded failure, or authorise a new geometry policy (out of Phase 2I scope). |
| `MAX_BODY_BYTES = 2,000,000` (proxy patience, not the documented 10 MB) | Very vertex-heavy parts split further | Confirm the proxy limit is the right operational value. |
| Resume window | A run stopped mid-village leaves `planned` keys; a rerun re-acquires only non-terminal keys | Confirm the resume cadence and who restarts it. |
| Ledger growth | One JSON line per transition; a 491,472-key pass adds ~0.5 M lines | Confirm disk budget; a fold-only snapshot can be added later without changing semantics. |
| Backup growth | One `<batch_id>.json` + sidecar per replaced publication | Confirm retention policy for `backups/`. |

## 5. Explicitly out of scope (unchanged)

- No new population provider, no change to CNN/DNN weights, training,
  inference, or logistics scoring.
- No settlement dataset acquisition.
- No modification of the four published Sepatin rows.
- No scheduler or cron activation as part of this phase.

## 6. Where to start reading

| Question | File |
|---|---|
| How is a request costed and split? | `docs/PHASE2I_B1_POPULATION_FALLBACK_REMEDIATION.md` |
| How is per-key status persisted and resumed? | `docs/PHASE2I_B2_PERSISTENT_STATUS_LEDGER.md` |
| How is a publication proven safe? | `docs/PHASE2I_B3_PUBLICATION_INTEGRITY.md` |
| What changed, and what passed? | `docs/PHASE2I_IMPLEMENTATION_REPORT.md` |
