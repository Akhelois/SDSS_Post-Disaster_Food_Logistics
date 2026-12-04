# Phase 2L — Go / No-Go

Offline audit only. No HTTP request, no national acquisition, no real-store
publication, no scheduler change, no external download, no git command.

---

## 1. Verdict

> ### NOT READY

Two defects block a *controlled smoke test of the national per-year schedule*,
and one of them also blocks national acquisition. Both are in the intended
execution path, not in edge tooling:

| # | Defect | Class | Evidence |
|---|---|---|---|
| **F1** | Staged publication **replaces** the whole document instead of unioning by `ADM4_PCODE + year`. Publishing 2021 after 2020 destroys the 2020 rows; a 2020-only batch destroys the four Sepatin 2021–2023 rows. | **BLOCKER (national)** | `store._write_published` sets `rows = result.valid_rows`; simulation §2 (4 → 3 → 3 → 1 rows). |
| **F2** | Per-year execution **re-runs the fallback** (2 → 12 fallback HTTP requests) and the B5 schedule is built on the single-run assumption (2 total). | **BLOCKER (schedule/smoke)** | `run_sync` fallback path; distinct per-year `fallback_signature` → distinct batch ids; `CompletionIndex.matching` by batch id. Accounted in simulation §9 and audit §A. |

Neither can be cleared offline by assertion; both need a code correction (below)
before any live pass.

---

## 2. Status per audit area

| Audit | Area | Finding |
|---|---|---|
| A | Fallback batch scope | **PASS** — one fallback batch carries all requested years; 2 HTTP requests for all 6 years in a single run. |
| A | Per-year fallback repeat | **FAIL** — each year re-requests fallback → 12 fallback requests. |
| A | Ledger ADM4×year | **PASS** — `national_keys(required_codes, plan.years)` records each combination; append-only across runs. |
| A | B5 schedule vs runner | **FAIL** — schedule assumes 2 fallback total, contradicts per-year re-execution. |
| B | Publication union | **FAIL** — replacement, not union (F1). |
| B | Prior-year preservation | **FAIL** — prior years dropped on next publish. |
| B | Partial-publication preservation | **FAIL** — document shrinks to the subset. |
| B | Atomic refusal | **PASS** — bad row → rejected, bytes identical. |
| B | Backup / restore | **PASS** — backups written; restore recovers a prior document (single-step). |
| B | Conflict handling | **PARTIAL** — `conflicting_keys` counted, but replacement overwrites rather than reconciles. |
| C | Read legacy document | **PASS** — parses, not corrupt. |
| C | New-hash emission | **PASS** — fresh publish emits payload/staged/document + coverage. |
| C | Legacy `payload_sha256` recompute | **FAIL (known limitation)** — legacy value is the staged digest; recompute-from-file mismatches; republish fixes. |
| C | Legacy idempotency | **PASS** — `_same_payload` falls back to `payload_sha256` → `skipped_duplicate`. |
| C | Legacy republish needs `adm4` | **PASS with condition** — must re-add `adm4` from `admin_code`; raw republish is rejected. |
| D | `planned`/unresolved cannot pass | **PASS** — `_coverage_verdict` returns `failed`/`partial`; never acquired-complete. |
| D | No silent `failed → nodata` | **PASS** — `nodata` only from a genuine `None`/NoData value. |
| E | Request totals | **PASS (single run)** — 2,934 + 2 + 1 = 2,937. |
| E | Request totals (per-year) | **FAIL** — 2,947–2,952, not 2,937. |
| E | Quota assumptions | **BLOCKED** — unprobed by constraint; tier is a plan input. |

---

## 3. Required corrections (before any live pass)

Ordered; none implemented in this phase (audit only).

1. **F1 — add a merge/union publish path.** `publish_batch` (or a new
   `publish_year_union`) must load the current document, key existing rows by
   `f"{ADM4_PCODE}|{year}"`, overlay the validated new rows, and write the
   union — with an explicit conflict log for keys whose values differ. Recompute
   all three hashes over the **merged** row set. Keep atomic refusal and the
   pre-publish backup.
   - Acceptance: publish 2020 → publish 2021 → document rows == union of both;
     the four Sepatin 2020–2023 rows survive.
2. **F2 — one of:**
   - (a) run a **single all-year pass** so the fallback fires once (2 requests),
     matching B5's 2,937 total; or
   - (b) make the fallback **idempotent across years** — a shared fallback batch
     id whose covered `(key, year)` set the `CompletionIndex` recognises, so a
     later year does not re-request it; and fix B5's request count to 2,947–2,952.
   - Acceptance: national run issues exactly the number of fallback requests the
     schedule asserts.
3. **C — legacy republish step** must re-add `adm4` from `admin_code` before
   validation (a one-shot migration of the existing document under
   authorization), then republish to establish the three-hash contract.
   - Acceptance: `verify_published` returns `ok=True` on the migrated document;
     the 4 Sepatin rows are preserved.
4. **E — pin the release** so catalog is fetched once (1 request), not per run.

---

## 4. What is already safe

- Atomic refusal on validation failure.
- Pre-publish backup + restore.
- Ledger records every `ADM4 × year` combination; `planned`/unresolved keys
  cannot publish.
- Single-run request accounting (2,934 + 2 + 1).
- Real store byte-identical throughout this audit.

---

## 5. Decision

| Target | Verdict |
|---|---|
| READY FOR CONTROLLED SMOKE TEST | **NO** — F2 alone breaks the per-year smoke schedule. |
| READY FOR NATIONAL ACQUISITION | **NO** — F1 would lose published years; also blocked by unprobed quota. |

Re-audit after corrections **1 and 2** (plus 3 for the legacy document). Only an
offline re-audit can move this to *READY FOR CONTROLLED SMOKE TEST*; national
acquisition additionally requires a live 429-boundary confirmation.

No code was modified in Phase 2L.
