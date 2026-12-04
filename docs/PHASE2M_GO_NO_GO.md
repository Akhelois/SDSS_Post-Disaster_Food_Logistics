# Phase 2M — Go / No-Go

Offline corrective review only. No HTTP request, no probe, no catalogue read, no
national acquisition, no real-store publication, no scheduler change, no
external download, no git command.

---

## 1. Verdict

> ### F1 AND F2 ARE CLOSED OFFLINE — READY FOR A CONTROLLED SMOKE TEST
> ### NOT YET APPROVED FOR NATIONAL ACQUISITION

Both Phase 2L blockers have a code correction, a regression suite that fails on
the old behaviour and passes on the new, and a byte-identical real store.

| # | Defect | Class | Correction | Evidence |
|---|---|---|---|---|
| **F1** | Staged publication replaced the whole document; publishing 2021 after 2020 destroyed 2020, and a 2020-only batch destroyed the Sepatin 2021–2023 rows | **CLOSED** | `store.publish_union` + `_merge_with_published`; production sync switched to it (`runner._publish_once:928`) | publication report §2: 14/14 tests; 2020+2021 both retained; four Sepatin rows byte-for-byte intact |
| **F2** | Per-year execution re-ran the fallback (2 → 12 HTTP requests) | **CLOSED** | per-year coverage union in `CompletionIndex.fallback_coverage` / `_fallback_years_cover`; `_persist_fallbacks` records only answered years | fallback report §2: 12/12 tests; 6 per-year runs after one all-year run request **0** |

What is *not* claimed: nothing here was exercised against a live WorldPop
endpoint, a national catalogue, or the real store. A controlled smoke test
remains the next gate, and a go decision for national acquisition still needs
its result.

---

## 2. Conflict versus supersession — the operating policy

This is the rule a reviewer must accept, because it decides when an
acquisition is refused.

- **Conflict** — same primary key (`adm4 + year + source`), same `release`
  **and** same `geometry_sha256`, different value. Two irreconcilable
  deliveries of one fact. **Refused**; the previous document is left
  byte-identical; both rows appear in `union.conflict_detail`; only an explicit
  operator flag (`allow_conflict_overwrite`, or `force` in replace mode) gets
  past it, and then it is reported in `conflicting_keys`.
- **Supersession** — same key, different value, but the delivery identity
  changed: a new `release`, a redrawn boundary (new `geometry_sha256`), or a
  row set that cannot name its delivery at all (`fact_households`, keyed
  `adm4 + period`, no `release`/`geometry`). **Published**; the previous
  document is backed up; the event is listed in `superseded_keys` with the
  exact old and new rows.
- **Identical** — value-bearing fields equal after stripping
  `_ACQUISITION_METADATA`. Not rewritten, not counted as new coverage; a
  whole-batch re-delivery returns `skipped_duplicate`.

Rationale: a redrawn boundary or a new catalogue release is *expected* to
produce different numbers, and refusing it would wedge the schedule. A
different number for the *same* release and the *same* boundary means one of the
two deliveries is wrong, and the store must not pick silently.

**Asymmetry to accept:** `fact_households` has no delivery provenance, so any
value change there is a supersession, not a conflict. This is deliberate — the
dataset cannot distinguish "new Dukcapil vintage" from "wrong number" — and it
is the one place where the conflict gate does not bite.

---

## 3. Test totals

Full suite: `cd backend && python -m unittest discover -s tests` →
`Ran 319 tests in 95.062s — OK`.

| File | Tests | Result |
|---|---|---|
| `test_phase2a.py` | 29 | ok |
| `test_phase2b_c1_c2.py` | 54 | ok |
| `test_phase2b_c3_c4.py` | 41 | ok |
| `test_phase2b_c5_c6.py` | 12 | ok |
| `test_phase2b_c8.py` | 20 | ok |
| `test_phase2c_hardening.py` | 12 | ok |
| `test_phase2c_worldpop_population.py` | 32 | ok |
| `test_phase2d_worldpop_fallback.py` | 22 | ok |
| `test_phase2i_b1_population_fallback.py` | 21 | ok |
| `test_phase2i_b2_ledger.py` | 24 | ok |
| `test_phase2i_b3_publication.py` | 26 | ok |
| `test_phase2m_fallback.py` | 12 | ok |
| `test_phase2m_publication.py` | 14 | ok |
| **Total** | **319** | **OK, 0 failures, 0 errors** |

Per-file totals sum exactly to the suite's 319.

---

## 4. Real store unchanged

SHA-256 before and after all Phase 2M work — identical in every case:

| File | SHA-256 |
|---|---|
| `backend/integration_store/published/fact_population.json` | `bfd4073ad45bc07b049ffadb251ce6afd158d34978154dbccb64441dd8e34cdb` |
| `backend/integration_store/staging/fact_population/20261126T210347-fda7df/rows.jsonl` | `cf3c6472159abcf5b6a1554919b46a97a7a7eeb14d8cb85d6bca20e52b864c5a` |
| `backend/integration_store/registry/desa_index.json` | `4557efc7035e290e067248d2189c1ae0892d3d6522c2cbe0efd4794e44a0e6cb` |
| `backend/integration_store/audit/sync_run.jsonl` | `c8fe92ab856b00694dc869391e38586b90c4c88eb57bc061f115d82ff35bcca9` |

`backend/integration_store/backups/` is still empty; `backend/integration_store/worldpop/`
still does not exist. No migration, no repair, no write of any kind.

The four Sepatin records (2020–2023) survive on a **simulated** store: the test
copies the real published document into a `tempfile` store and publishes an
unrelated village through `publish_union`; all four rows remain byte-for-byte
equal (`SepatinPreservationTest`).

---

## 5. Open items before national acquisition

| # | Item | Why it matters | Status |
|---|---|---|---|
| 1 | Controlled smoke test of one per-year sync against the live endpoint | offline tests cannot prove transport behaviour, rate limiting on the real shape, or the adapter's year handling | **not run** — requires approval and network |
| 2 | `publish_union` has no dedicated CLI subcommand | the union path is entered only through the WorldPop sync (`runner._publish_once`); `backend/integration/cli.py` still exposes `publish_batch` (replace) for explicit operator loads | **accepted** — no current workflow needs a standalone union command; adding one is a separate change |
| 3 | `fact_households` conflict gate | no delivery provenance → every value change is a supersession | **accepted, documented** in §2 |
| 4 | Scheduler activation | not started, not required for the smoke test | **out of scope** |

---

## 6. Decision

- **Controlled smoke test:** **GO**.
- **National per-year acquisition:** **NO-GO until item 1 passes.**

No further phase was started.
