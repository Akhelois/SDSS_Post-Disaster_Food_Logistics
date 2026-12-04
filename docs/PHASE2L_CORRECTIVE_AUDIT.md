# Phase 2L — Offline Corrective Audit

Scope: national acquisition 2020–2025, per-year staged execution, tiered
publication, legacy-hash compatibility, the four published Sepatin records.

**Offline only.** No HTTP request was issued (no probe, catalog, smoke test, API
test). No national acquisition was run. The real store
(`backend/integration_store/`) was **read, never written**. No scheduler change,
no cron, no external download, no git command. No `--dry-run` that touches the
network was executed. All publication tests ran against `tempfile` stores.

Real store digests, before and after this audit (identical):

| File | SHA-256 |
|---|---|
| `published/fact_population.json` | `bfd4073ad45bc07b049ffadb251ce6afd158d34978154dbccb64441dd8e34cdb` |
| `staging/fact_population/20261126T210347-fda7df/rows.jsonl` | `cf3c6472159abcf5b6a1554919b46a97a7a7eeb14d8cb85d6bca20e52b864c5a` |
| `registry/desa_index.json` | `4557efc7035e290e067248d2189c1ae0892d3d6522c2cbe0efd4794e44a0e6cb` |
| `audit/sync_run.jsonl` | `c8fe92ab856b00694dc869391e38586b90c4c88eb57bc061f115d82ff35bcca9` |
| `backups/` | empty (0 files) |

---

## 0. Verdict summary

| Audit | Question | Verdict |
|---|---|---|
| A | Fallback batch year coverage / request count | **PASS** (single all-year run) / **FAIL** (per-year schedule) |
| A | Ledger records every (ADM4, year) | **PASS** |
| A | B5 schedule matches runner behaviour | **FAIL** |
| B | Publication preserves prior years (union) | **FAIL** |
| B | Backup / restore / atomic refusal | **PASS** |
| C | Legacy document readable, not treated as corrupt | **PASS** |
| C | Legacy document meets 3-hash contract | **FAIL** (known limitation) |
| C | Republish preserves Sepatin without duplication | **BLOCKED** by B (replace, not union) |
| D | planned / unresolved cannot pass as acquired-complete | **PASS** |
| D | No silent failure→nodata conversion | **PASS** |
| E | 2,934 / 2 / 1 = 2,937 single-run envelope | **PASS** |
| E | Envelope consistent with per-year schedule | **FAIL** |

Two defects block a controlled smoke test of the *planned per-year* path; one
defect blocks *any* staged multi-year publication from preserving history.
Overall verdict: **NOT READY** (see `PHASE2L_GO_NO_GO.md`).

---

## Audit A — Fallback and schedule

### A.1 Files and functions inspected

- `backend/integration/worldpop/planner.py`: `_build_fallback` (237–250),
  `fallback_signature` (223–232), `_apply_fallbacks` (340–360),
  `Plan.fallbacks`, `_chunk_years` (363–367).
- `backend/integration/worldpop/population.py`: `plan_part_chunks` (332),
  `plan_budget_chunks` (417), `plan_requests` (516), `PopulationClient.fetch`
  (857).
- `backend/integration/worldpop/runner.py`: `run_sync` (136–338),
  `FallbackExecutor.run` (473–540), `_record_ledger` (343–391).
- `backend/integration/worldpop/planner.py::{CompletionIndex.matching, load}`
  (484–588).
- `backend/integration/scheduler.py`: `JOBS` (66).

### A.2 How many years does one fallback batch carry?

`_build_fallback(fact, years, release)` builds **one** `Batch` over the whole
`years` tuple:

```python
suite = fallback_signature(fact.adm4, fact.geometry_sha256, years, release)
Batch(..., years=tuple(sorted(years)), path="population")
```

`_apply_fallbacks` calls it as `_build_fallback(by_code[iso.adm4], plan.years, ...)`
— i.e. `plan.years`, the **complete** requested set. For a national run
`years=(2020..2025)` that is **one** fallback batch carrying all six years.

Measured on the real Sepatin geometry (68,824 vertices, area 311.5 km²):

| Requested years | `/batch` batches | fallback batches | fallback HTTP requests |
|---|---|---|---|
| `(2020,)` | 0 | 1 | 2 |
| `(2020,2021,2022,2023)` | 0 | 1 | 2 |
| `(2020..2025)` | 0 | 1 | 2 |

`PopulationClient.fetch` → `plan_budget_chunks` splits the MultiPolygon into
**2 disjoint chunks**, and `plan_requests` packs all six years into **one**
request per chunk. So the fallback is **2 HTTP requests** carrying all six
years. This matches `b1_summary.json` (`fallbacks[0].n_requests == 2`) and B5.

### A.3 Fallback requests under per-year execution

`FallbackExecutor.run` iterates `plan.fallbacks` and calls `client.fetch(...,
batch.years)`. `run_sync` skips only batches matched in the completion index;
`CompletionIndex.matching` keys on `batch_id`, and `fallback_signature` includes
`years`. The six per-year fallback ids are **distinct**:

```
2020 wpop-pop-08f2ea423e76102faa13
2021 wpop-pop-df752725870a5cefc976
2022 wpop-pop-379356d207c377f4ea88
2023 wpop-pop-491053bfc3e1f6c1c0ed
2024 wpop-pop-08a1554d41e00f5e55f4
2025 wpop-pop-22af5df7c8eee2af1bae
```

A `years=(2021,)` run therefore does **not** match the `years=(2020,)` completion
record and **re-requests** the fallback. Per-year execution re-runs the fallback
**once per year**:

| Execution model | `/batch` | fallback HTTP | catalog | total |
|---|---|---|---|---|
| Single all-year run | 2,934 | 2 | 1 | **2,937** |
| 6 per-year runs, fallback re-run each year | 2,934 | **12** | 1 (reused) | **2,947** |
| 6 per-year runs, catalog fetched per run | 2,934 | 12 | 6 | **2,952** |

Each per-year fallback is still 2 chunk requests (all six years would fit, but
each run only requests its own year → 2 requests × 6 years).

### A.4 Ledger per (ADM4, year)

`_record_ledger` plans `national_keys(requested_codes, plan.years)` and writes
statuses from the assembled result. For a per-year run `plan.years` is that one
year, so the ledger covers exactly that year's 81,912 keys and the ledger spans
the right product. `ledger.plan(...)` at `run_sync:185` also uses
`national_keys(requested_codes, plan.years)`.

**PASS** — each per-year run records every `(ADM4, year)` combination it
planned, and `coverage_report` re-derives `total = desa × years` from the same
pair, so no year is silently omitted. (Verified by direct call:
`coverage_report(["ID6403120001"], [2020])` → `total 1`, `counts` sum 1.)

### A.5 B5 schedule vs runner

`PHASE2K_QUOTA_SCHEDULING_PLAN.md` §4 and scenario `J_quota_schedule` derive a
7-day schedule where the fallback's **2** requests ride on day 7 only, then
assert `sum(fallback_requests) == 2`. That schedule presumes the fallback runs
**once** for the whole dataset.

If the operator uses per-year runs (`years=(Y,)` per day, §5.2 of the same
plan), the runner re-requests the fallback every year → **12** fallback requests,
not 2. The schedule and the per-year runner behaviour disagree.

**FAIL** — the staged schedule's fallback accounting (2) is only true for a
single all-year run; it contradicts the per-year execution model the same
document recommends (§5.2).

---

## Audit B — Publication union and data preservation

### B.1 Files and functions inspected

- `backend/integration/store.py`: `publish_batch` (257–433), `_write_published`
  (558–604), `_verify_published` (606–659), `_coverage_verdict` (435–535),
  `_conflicting_keys` (537–556), `_backup_document` (681–693),
  `_backup_integrity` (695–717), `_restore_previous` (661–679), `restore`
  (726–792), `read_published` (246–250), `published_index` (238–244).
- `backend/integration/worldpop/runner.py`: `_publish_once` (828–902),
  `_assemble` (749–803), `_sync_batch_id` (111–133).
- `backend/integration/sources.py`: `primary_key_of` (269–271).

### B.2 The publication write path

`_write_published` builds the document from **only** the current validated rows:

```python
document = {"meta": {...}, "rows": result.valid_rows}   # store.py:568–588
```

There is **no read of the current published document's rows and no merge**. The
only use of `current` is `_conflicting_keys` (counting) and backup. Publication
is therefore a **whole-document replacement**, keyed by
`(admin_code, source, year)`, not a union.

### B.3 Offline simulation (temp store, seeded with a real-copy legacy doc)

Registry: Sepatin `ID6403120001` + two neighbours. Seeded the temp store with a
**byte copy** of the real `published/fact_population.json` (4 Sepatin rows,
2020–2023). Measured, in order:

| Publish | Rows in batch | Document rows after | Years after | Sepatin rows after |
|---|---|---|---|---|
| seed (legacy) | — | 4 | 2020–2023 | 4 |
| 2020 (3 desa) | 3 | 3 | 2020 | 1 |
| 2021 (3 desa) | 3 | 3 | **2021** | 1 |
| 2022 (1 desa) | 1 | 1 | 2022 | 1 |

**The 2020 rows do not survive the 2021 publish, and the four Sepatin rows are
destroyed by the first staged publish.** The 2022 publish left exactly **one**
row. This is replacement, not union.

### B.4 Search for any union/merge path

`grep` across `backend/integration` for `merge|union|existing_rows|current['rows']`
finds only: `ExecutionResult.merge` (in-memory split responses), `Isolation.with_years`,
and prose in `sources.py:137` ("keyed by source, never merged"). **No code path
unions a new batch with the published document.**

### B.5 Conflict handling

`_conflicting_keys` counts incoming keys already published and records them in
`run.details["conflicting_keys"]`; the replaced document is archived in
`backups/`. There is **no per-key reconciliation** (old value vs new value) and
no union — a conflicting key is simply overwritten by the new document. In the
2022 simulation `replaced_conflicts == 0` because that batch had no overlapping
key; an overlapping key would be counted but still not merged.

### B.6 Backup, restore, atomic refusal (PASS)

- **Backup before replace**: each replacement writes
  `backups/fact_population/<previous_batch>.json` + `.sha256` sidecar
  (`_backup_document`, `_backup_integrity`). Simulated publish sequence produced
  3 backup files.
- **Atomic refusal**: a batch with an invalid `unit` returned `rejected`, and the
  published file bytes were **identical before and after** (measured). Coverage /
  provenance / read-back defects route through `_restore_previous` before
  returning `failed`.
- **Restore**: `store.restore(...)` returned `restored` from the most recent
  backup and the document returned to 3 rows / year 2020 — restore works and the
  replaced document is backed up first (`pre_restore_*`).

**FAIL (union preservation)** — publication does not preserve prior years. The
backup/restore machinery is sound but only recovers the *previous* document, not
a union of all years.

---

## Audit C — Legacy hash compatibility

### C.1 Legacy document facts (real file, read-only)

`published/fact_population.json` `meta` keys: `batch_id, dataset,
format_version, payload_sha256, provenance, provenance_errors, published_at,
rows, source, spec, staged_at, warnings`.

| Field | Present | Value vs current contract |
|---|---|---|
| `document_sha256` | **absent** | contract requires it |
| `staged_payload_sha256` | **absent** | contract requires it |
| `coverage` | **absent** | contract requires it |
| `payload_sha256` | present | `24940ddb…` = **staged batch digest** (matches `staging/.../batch.json`), **not** the canonical recomputed rows (`8958ce41…`) |

`_verify_published` on this document as-is yields defects:
`payload_sha256 does not match the published rows` and
`document_sha256 does not match the canonical document`. This is the Phase 2K
§4.1 **LIMITATION**, re-confirmed — not corruption.

### C.2 Reading old documents

`read_published` parses the legacy file without error (4 rows). `_same_payload`
falls back to `staged_payload_sha256 or payload_sha256`; since the legacy
`payload_sha256` **is** the staged digest, re-staging the same 4 rows yields the
same `batch.file_hash` (`24940ddb…`) → `skipped_duplicate`. Idempotency works on
the legacy document. **PASS** (readable, not treated as corrupt).

### C.3 Republish under the current contract

- Raw legacy rows republished without re-adding `adm4` → **`rejected`, 4 row
  errors** (validation strips `adm4`; the row contract requires it). The Phase 2K
  §7.5 fix (re-add `adm4` from `admin_code`) applies: with `adm4` re-added,
  `validate_batch` returns **0 errors** and 4 valid rows.
- A fresh store that then publishes those rows writes the three hashes
  (`payload_sha256`, `staged_payload_sha256`, `document_sha256`) and a
  `coverage` block. **PASS** for producing the new contract on republish.

### C.4 Duplication / loss of the four Sepatin rows

Because publication **replaces** (Audit B), five separate per-year publishes over
a store seeded with the 4 Sepatin rows leave only the last year's rows. The four
records are **lost from the live document** (recoverable only from `backups/`).
This is not a *hash* defect; it is the union defect in Audit B surfacing against
the legacy data.

**BLOCKED** — Sepatin preservation depends on the Audit B fix, not on hash
handling.

---

## Audit D — Completeness gate

### D.1 Status vocabulary (8 recorded + `unrecorded`)

`ledger.STATUSES` = `planned, positive, zero, nodata, missing_response,
invalid_response, failed, geometry_failure`; `coverage_report` adds derived
`unrecorded`. `ACQUIRED_STATUSES = {positive, zero, nodata}`;
`TERMINAL_STATUSES` = all but `planned`. `store.UNRESOLVED_STATUSES = (unrecorded,
planned, failed, missing_response, invalid_response, geometry_failure)`.

### D.2 `complete` vs `acquired_complete`

- `coverage_report()["complete"] = recorded == total` — counts `planned` and
  failure classes as *recorded*. **Measured**: one `planned` key →
  `complete: true`, `acquired_complete: false`.
- `acquired_complete = acquired == total` — requires every key in
  `{positive, zero, nodata}`. Measured `geometry_failure` key →
  `acquired_complete: false`.

So `complete` alone is **not** sufficient to claim acquired completeness; only
`acquired_complete` is. This distinction is intentional and correct.

### D.3 Can `planned` or unresolved pass the publication gate?

`_coverage_verdict` builds `unresolved` from `UNRESOLVED_STATUSES` and returns
`partial` (or `failed`) whenever any is non-zero — never `complete`. Measured:
`ledger_report` with `planned: 1` → verdict `failed` (and with a consistent
expected count, `partial`). A publication cannot be labelled `complete` while a
`planned`/`failed`/`geometry_failure`/`missing_response`/`invalid_response` key
remains. **PASS.**

### D.4 Failure → nodata

`status_for(None)` → `nodata`; a real `0` → `zero`; a failure class is assigned
by `_record_ledger` from the failure's own class. `_record_ledger` never rewrites
a failure into `nodata`; the Phase 2K repair path is an explicit operator
reclassification. **PASS** — no silent conversion found.

---

## Audit E — Quota and execution plan

### E.1 Envelope consistency (single all-year run)

`2,934` `/batch` + `2` fallback `/population` + `1` catalog = **`2,937`** —
consistent with `b1_summary.json` and `PHASE2K_QUOTA_SCHEDULING_PLAN.md` §1.
`requests_by_year` counts 490 per year (489 batch + 1 fallback *batch*), summed
2,940, whereas the HTTP ledger is 2,934 + 2; the harness reconciles these
explicitly. **PASS** for the single-run envelope.

### E.2 Consistency with the per-year schedule

Per-year execution issues **12** fallback requests (Audit A.3), not 2. Any
schedule that budgets 2 fallback requests total is therefore wrong for the
per-year model. The 2,937 envelope is **only** valid for one all-year pass.

**FAIL** — per-year schedule contradicts the actual fallback mechanism.

### E.3 Unverified assumptions

| Assumption | Status |
|---|---|
| Anonymous tier = 1,000/day | **UNVERIFIED** (never probed; plan input only) |
| Per-minute caps (60 anon / 300 keyed) | **UNVERIFIED** |
| Concurrency 3 / 6 | **UNVERIFIED** |
| Retries up to 5 cost quota | **UNVERIFIED** |
| 429 boundary location | **UNVERIFIED** |

---

## Cross-cutting findings

1. **Publication is replacement, not union** (`store._write_published`,
   `store.py:587`). This is the dominant defect and directly threatens the four
   Sepatin records and any multi-year staged publication.
2. **Per-year fallback re-execution** (distinct fallback ids per year) inflates
   fallback requests 2 → 12 and contradicts the B5 schedule.
3. **Legacy document** lacks `document_sha256` / `staged_payload_sha256` /
   `coverage` and its `payload_sha256` is the staged digest — known limitation;
   republish under the current contract is possible after re-adding `adm4`.
4. **Completeness gate** correctly refuses `planned`/unresolved as
   acquired-complete and never converts failures to `nodata`.
5. **Backup/restore/atomic refusal** are sound and were re-verified.

Recommended corrections are itemised in `PHASE2L_GO_NO_GO.md` §3. No code was
changed in this phase.
