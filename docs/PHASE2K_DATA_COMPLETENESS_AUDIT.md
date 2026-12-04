# Phase 2K — B4 Data Completeness Audit (status semantics → 491,472)

Offline only. Scenario `I_ledger_491472` in `scratch/phase2k/b2_b5.py` builds a
**synthetic full national ledger** (491,472 keys) in a temp store, injects one
key per failure class, and asserts that every status reconciles to the exact key
product. No real ledger exists for the real store (its
`integration_store.worldpop/ledger/events.jsonl` is absent), so nothing was
written to it.

Module under audit: `backend/integration/worldpop/ledger.py` —
`StatusLedger.for_store`, `.plan()`, `.set()`, `.set_many()`, `.fold()`,
`.coverage_report()`, `.summary()`, `national_keys()`, `STATUSES`,
`ACQUIRED_STATUSES`, `TERMINAL_STATUSES`; and `integration/store.py`
`UNRESOLVED_STATUSES`.

---

## 1. Status vocabulary

`ledger.STATUSES` (8):

| Status | Class |
|---|---|
| `planned` | pending — touched by the planner, no value yet |
| `positive` | acquired |
| `zero` | acquired (an exact 0 is acquired; `None` is never `zero`) |
| `nodata` | acquired (present-but-NoData) |
| `missing_response` | unresolved |
| `invalid_response` | unresolved |
| `failed` | unresolved |
| `geometry_failure` | unresolved |

`coverage_report()` additionally reports `unrecorded` (never touched) so that
`counts` always sums to the key product.

`store.UNRESOLVED_STATUSES = (unrecorded, planned, failed, missing_response,
invalid_response, geometry_failure)` — the set that makes a publication gate
refuse a COMPLETE claim.

## 2. Reconciliation table (measured)

Key product: `81,912 × 6 = 491,472`. Population injected: one key each for
`missing_response`, `invalid_response`, `failed`, `geometry_failure`, plus one
`zero` and one `nodata`.

| Status | Keys |
|---|---|
| `positive` | 491,466 |
| `zero` | 1 |
| `nodata` | 1 |
| `missing_response` | 1 |
| `invalid_response` | 1 |
| `failed` | 1 |
| `geometry_failure` | 1 |
| `planned` | 0 |
| `unrecorded` | 0 |
| **sum** | **491,472** |

| Derived quantity | Value |
|---|---|
| `total` | 491,472 |
| `recorded` | 491,472 |
| `acquired` | 491,468 (= 491,472 − 4 failure keys) |
| `coverage_fraction` | 1.0 |
| `acquisition_fraction` | 0.9999918611843605 |
| `complete` | **true** (every key touched) |
| `acquired_complete` | **false** (4 keys in failure classes) |

`complete` and `acquired_complete` are distinct on purpose: a key in
`geometry_failure` is *recorded* but not *acquired*, and only
`acquired_complete` may justify a "the dataset is whole" statement.

Read `complete` as "every key is recorded", not "every key is acquired": a
`planned`-only key would still count as recorded if it were not in
`UNRESOLVED_STATUSES`, so the gate distinguishes them and `acquired_complete` is
the stronger claim a publication must carry.

## 3. Durable across a fresh reader

A second `StatusLedger.for_store(root)` (no shared memory) replays the log from
disk and reproduces the same table: 491,472 recorded, sum 491,472,
`summary()["recorded"] == 491,472`.

| Ledger measurement | Value |
|---|---|
| file bytes | 95,837,636 |
| log lines | 982,950 |
| `planned` after full resolution | 0 |

Line count ≈ 2 × keys because planning and resolution each append an event.


## 3.1 Real runner wrote the real 491,472-key scope

The synthetic proof above is no longer the only evidence. `run_sync` was driven
through the **real** planner and **real** ledger against a temp store
(`scratch/phase2k/b6_national_ledger_scope.py`, 268.9 s), stopping at request 1
with a 429 after the in-flight-only fix:

| Measurement | Value |
|---|---|
| `status` | `rate_limited` |
| `plan_batches` | 2,934 |
| `plan_fallbacks` | 1 |
| `ledger_total` | **491,472** |
| statuses after stop | all `planned` |
| `published` | `{}` |

So the planner → ledger path is proven at the exact national key product, with
the ledger holding 491,472 real `planned` keys and nothing published. What
remains synthetic is only the *acquisition* distribution (how many keys end
`positive`/`zero`/`nodata`/failure).

Write-side costs for that run (measured): `set_many` of the 491,472 planned
lines took 2.16 s, `fold` 2.53 s (~194 k lines/s), file 47.2 MB.

## 4. Unresolved-key reconciliation to the publication gate

```json
{"failed": 1, "missing_response": 1, "invalid_response": 1, "geometry_failure": 1}
```

Exactly the injected set — no other status leaks into the unresolved bucket, and
`unrecorded`/`planned` are both 0 so they contribute nothing.

After an operator reclassifies those four keys as `nodata`:

| Post-repair quantity | Value |
|---|---|
| `counts` | positive 491,466 / zero 1 / nodata 5 |
| sum | 491,472 |
| `complete` | true |
| `acquired_complete` | **true** |
| `acquisition_fraction` | 1.0 |

This is the repair path a national run must use to close residual failures
without fabricating values.

## 5. Defects corrected in the harness while proving this

1. Asserted `statuses_seen == set(STATUSES)` including `planned`; the correct
   invariant is `set(STATUSES) - {"planned"}` after every key is resolved (no
   key stays pending in a finished ledger).
2. Asserted `acquired == 491,472 - len(injected) - 1`; the correct value is
   `491,472 - len(injected)` = 491,468 — the `zero` and `nodata` keys *are*
   acquired. Measured and corrected.
3. Read `UNRESOLVED_STATUSES` from `ledger`; it is defined in
   `integration.store`. Corrected to import from where it lives.

## 6. What remains unproven

- A finished real national ledger (all 491,472 keys resolved) does not exist
  yet; the runner proof in §3.1 stops at `planned` because of the deliberate 429.
- Real-world residual-failure rates (how many of 491,472 keys will actually end
  as `geometry_failure`/`invalid_response`) are unknown until a live run.
