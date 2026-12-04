# Phase 2L — Publication Simulation Report

Offline simulation of staged publication against **temporary stores only**. The
real store was read (one byte copy of the legacy published document into a temp
directory) and never written. Every publish/backup/restore below happened under
`%TEMP%\p2l-*`. No HTTP request was made.

Harness: `backend/integration/{store,registry,sources,paths}.py` driven directly
(not the runner's network path) plus `worldpop/{ledger,planner,population,
boundary,identity}` for request accounting. Temp registry: Sepatin
`ID6403120001` (the isolated fallback desa) plus two synthetic neighbours.

---

## 1. Setup

- Temp store seeded with a **byte-identical copy** of the real
  `published/fact_population.json` (4 Sepatin rows, years 2020–2023).
- Temp registry: `ID6403120001` (Sepatin), `ID6403120002`, `ID6403120003`.
- All rows staged with `adm4` per the current row contract; `source=worldpop`,
  `provenance={}`.

Seed verification (read-only):

| Field | Value |
|---|---|
| legacy `meta.payload_sha256` | `24940ddbdcf704eb…` |
| recomputed `_canonical_hash(rows)` | `8958ce41ec4f784d…` |
| equal? | **no** |
| matches `staging/.../batch.json` digest? | **yes** (`24940ddb…`) |
| `document_sha256` present? | **no** |
| `staged_payload_sha256` present? | **no** |
| `coverage` present? | **no** |

---

## 2. Scenario — successive staged publications (union test)

Each publish used `store.publish_batch(dataset, batch, spec, provenance)`, the
same function the runner's `_publish_once` calls. Counts are document rows after
each publish.

| Step | Batch (desa) | Result | Document rows | Document years | Sepatin rows |
|---|---|---|---|---|---|
| seed | — | (legacy) | 4 | 2020–2023 | 4 |
| 1 | 3 desa, year 2020 | `success` | 3 | **2020** | 1 |
| 2 | 3 desa, year 2021 | `success` | 3 | **2021** | 1 |
| 3 | 1 desa, year 2022 | `success` | 1 | **2022** | 1 |

**Before:** 4 rows spanning 2020–2023.
**After step 1:** 3 rows (2020 only) — the 2021–2023 Sepatin rows are gone.
**After step 2:** 3 rows (2021 only) — the 2020 rows just written are gone.
**After step 3:** 1 row (2022 only).

Every publish is a whole-document **replacement**. `rows` counts dropped to the
incoming batch size each time; no year survived a later publish. This reproduces
the Audit B defect with hard numbers.

### 2.1 Conflict accounting

`run.details["conflicting_keys"]` on the 2022 (non-overlapping) publish = `0`.
Because the document is replaced wholesale, an overlapping key would be counted
but **not** reconciled — it is overwritten by the new document.

---

## 3. Scenario — partial publication

A "partial" run (subset of the 81,912 desa for one year) publishes only the
validated subset: the document then contains **only** those rows. Existing
published rows outside the batch are **not** retained. This is the same
replacement behaviour, and it means partial per-desa runs would shrink the
document to the subset — again a preservation failure, not a merge.

---

## 4. Scenario — three-hash contract on a fresh publish

A fresh temp store (no legacy doc) publishing 1 row for 2022 produced:

| Field | Value |
|---|---|
| `payload_sha256` | `2b61a6e15491…` |
| `staged_payload_sha256` | `2b0da4bd787b…` |
| `document_sha256` | `544a23436637…` |
| `coverage` | `{expected: None, nodata: 0, present: 1, resolved: 1, status: "complete", unresolved: {}}` |

The current contract emits all three hashes plus a coverage block. Confirmed.

---

## 5. Scenario — atomic refusal on validation failure

A batch with an invalid `unit` was published. Measured:

| Check | Result |
|---|---|
| status | `rejected` (`4 row error(s)`) |
| published file bytes before vs after | **identical** |
| backup written | none |

Publication refused atomically; the live document was untouched.

---

## 6. Scenario — backup and restore (replacement recovery)

After the publish sequence, `backups/fact_population/` held:

```
20261126T210347-fda7df.json   (legacy document, backed up before step 1)
20261127T183150-27a764.json   (previous document before step 3)
20261127T183150-58b953.json   (…)
```

`store.restore(...)` returned `restored`, `restored_from:
20261127T183150-58b953.json`, and the document returned to **3 rows, year 2020**
with a `pre_restore_*` safety copy. Restore works for replacement, but only
recovers a **single prior document** — not a union across years.

---

## 7. Scenario — legacy republish

| Test | Result |
|---|---|
| fresh store reads legacy (4 rows) | **PASS** |
| re-staging legacy rows byte-for-byte → `skipped_duplicate` | **PASS** (staged digest matches legacy `payload_sha256`) |
| republish legacy rows **without** re-adding `adm4` | `rejected`, 4 row errors |
| re-add `adm4` from `admin_code`, then `validate_batch` | **0 errors**, 4 valid rows |

`_verify_published` on the legacy document as-is reports `payload_sha256 mismatch`
and `document_sha256 missing/mismatch` — the known Phase 2K limitation, not
corruption. Republishing after re-adding `adm4` produces a conformant document
(three hashes + coverage).

---

## 8. Scenario — completeness gate

| Ledger state | `complete` | `acquired_complete` | `_coverage_verdict` |
|---|---|---|---|
| one `planned` key | `true` | `false` | `failed` (unresolved: `{planned: 1}`) |
| `positive/zero/nodata` | `true` | `true` | `complete` |

A `planned` (or any unresolved) key cannot pass as acquired-complete. Verified
directly against `_coverage_verdict`.

---

## 9. Fallback request accounting (real Sepatin geometry)

Loaded only the Sepatin feature from
`data/batas_desa/IDN_Final_WGS84.parquet` (68,824 vertices, 311.5 km²) and built
plans:

| Years requested | fallback batches | fallback HTTP requests |
|---|---|---|
| `(2020,)` | 1 | 2 |
| `(2020,2021,2022,2023)` | 1 | 2 |
| `(2020..2025)` | 1 | 2 |

Fallback ids for the six per-year plans are **all distinct**, so per-year runs
re-request the fallback six times:

| Model | `/batch` | fallback HTTP | catalog | total |
|---|---|---|---|---|
| single all-year run | 2,934 | 2 | 1 | **2,937** |
| 6 per-year runs (fallback re-run) | 2,934 | 12 | 1 | **2,947** |
| 6 per-year runs (catalog per run) | 2,934 | 12 | 6 | **2,952** |

---

## 10. Proof the real store did not change

| File | SHA-256 at end of simulation |
|---|---|
| `published/fact_population.json` | `bfd4073ad45bc07b…` |
| `staging/fact_population/20261126T210347-fda7df/rows.jsonl` | `cf3c6472159abcf5…` |
| `registry/desa_index.json` | `4557efc7035e290e…` |
| `audit/sync_run.jsonl` | `c8fe92ab856b0069…` |
| `backups/` file count | `0` |

All writes landed under `%TEMP%\p2l-*`. The real published document still has
4 rows / 2020–2023 and its original hash.

---

## 11. Summary of measured numbers

| Quantity | Value |
|---|---|
| Legacy doc rows (seed = real copy) | 4 (2020–2023) |
| Rows after 2020 publish | 3 (2020 only) |
| Rows after 2021 publish | 3 (2021 only) — 2020 lost |
| Rows after 2022 publish | 1 (2022 only) |
| Fresh-publish hashes emitted | 3 (payload, staged, document) + coverage |
| Atomic-refusal byte change | 0 |
| Backups produced in sequence | 3 |
| Restore | `restored` (3 rows, 2020) |
| Legacy republish errors (no adm4) | 4 |
| Legacy republish errors (adm4 re-added) | 0 |
| Fallback HTTP (single run) | 2 |
| Fallback HTTP (6 per-year runs) | 12 |
| Total HTTP (single run) | 2,937 |
| Total HTTP (6 per-year runs) | 2,947–2,952 |

**Conclusion:** the publication store is atomic and restorable but **replaces**
the document on every publish, so multi-year staged publication loses prior
years and the four Sepatin records. Per-year execution also re-requests the
fallback (2 → 12). See `PHASE2L_GO_NO_GO.md` for the verdict and required
corrections.
