# Phase 2K — Next Steps

Phase 2K's offline verdict is **READY WITH EXPLICIT LIMITATIONS**. Everything
below is blocked on either authorization (live quota) or a piece of data that
does not exist yet. Nothing here was executed.

---

## 1. Conditions gating a national run

| # | Condition | Why it blocks | What clears it |
|---|---|---|---|
| C1 | Live quota unprobed | B5's 1,000/day anonymous assumption is a plan input, not a measured fact; first 429 boundary unknown | One authorized probe of the request quota, or the first live year pass with conservative pacing and abort-on-429 (B2-C shows this is safe) |
| C2 | Legacy published document | `meta.payload_sha256` is the staged digest; `document_sha256`, `staged_payload_sha256`, `coverage` absent | The next authorized publication of `fact_population` — `_verify_published` enforces the three-hash contract, so it self-corrects; cannot be repaired read-only |
| C3 | No settlement dataset | Population figures have no independent validation set | Obtain a settlement/reference dataset for a sample of villages; out of scope here |

Not a condition but a fact to carry forward: the real national ledger existed
only as a temp-store run (`b6_national_ledger_scope.py`: 491,472 `planned`, 429
stop, nothing published). No resolved national ledger exists yet, so the
acquisition *distribution* remains synthetic; the 491,472-key scope itself is
real (`PHASE2K_DATA_COMPLETENESS_AUDIT.md` §3.1).

## 2. Ordered execution plan (once authorized)

| Step | Action | Fits budget? | Abort condition |
|---|---|---|---|
| 1 | Probe quota cheaply (1 catalogue + 1 small `/batch`), record the 429 boundary | 2 requests | any non-200/429 → stop |
| 2 | Live smoke on the real Sepatin store: re-run the 4 rows + 1 new village | ~1 request | document sha must change exactly as predicted |
| 3 | Year pass 2020 (489 `/batch` + 2 fallback chunks) under anonymous pacing | 491 requests | any 429 → stop, resume next day (B2-C) |
| 4 | Repeat steps 3 per year 2021–2025 | 491/day | same |
| 5 | Finalise: verify `acquired_complete` from the real ledger; reclassify residual failures as `nodata` only with evidence | 0 requests | `acquired_complete false` → do not claim completeness |

Worst case with all retries exhausted: 17,606 requests / 18 anonymous days
(B5 §5). Realistic: 2,937 requests / 3 days.

## 3. Explicitly out of scope for this phase (unchanged)

- CNN/DNN, frontend, scoring, logistics-formula changes.
- Scheduler/cron activation (`worldpop_refresh` has no handler and all jobs are
  disabled; B5 §6).
- Any write, reset or rollback against `backend/integration_store`.
- Git staging/commit/push.

## 4. Known risks carried into the live run

| Risk | Mitigation already proven |
|---|---|
| 429 mid-pass loses work | Durable per-batch ledger + resume; after the `client.py` fix only in-flight requests are cancelled. Quota served before the stop is already spent — plan one year per day |
| Request serialization is host-dependent (≈180.8 s for 2,934 bodies serial) | Per-year runs (`years=(Y,)`) bound each run; measure on the target host before scheduling |
| A full 200-path national run was never executed | The 429-stop run at national scale and small synthetic publishes are the only end-to-end proofs; the first live year pass is the acceptance test |
| Crash between ledger write and POST | Only reproducible live; ledger is crash-safe, resume re-plans unrecorded keys and the store deduplicates |
| Partial geometry failure blocks publication | Intentional: B2-D refuses rather than shipping an incomplete document |
| Store swap leaves a half-written document | `_verify_published` read-back + `_restore_previous` on any defect; B3-G/H prove the paths |
| A restored or re-published document loses history | Every replacement writes a backup + `.sha256` sidecar; restore adds `pre_restore_*`; B3-H proves retention |

## 5. How to reproduce Phase 2K

```
python scratch/phase2k/b1_national_plan.py          # B1, ~24 s plan + ~59 s load
python scratch/phase2k/b2_b5.py                     # B2–B5, all scenarios, ~66 s
python scratch/phase2k/b6_national_ledger_scope.py  # real planner+ledger, ~269 s
python scratch/phase2k/probe_rate_limit_stop.py     # 429 stop regression probe
cd backend && python -m unittest discover -s tests -q   # 293 OK
sha256sum backend/integration_store/published/fact_population.json
# must print bfd4073ad45bc07b049ffadb251ce6afd158d34978154dbccb64441dd8e34cdb
```

Any deviation from that hash means the real store was written and the offline
guarantee is void.
