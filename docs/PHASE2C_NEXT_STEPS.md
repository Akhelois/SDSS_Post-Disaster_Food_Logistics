# Phase 2C — Next Steps

Status after Phase 2C live smoke + integration + hardening + final reconciliation
+ national acquisition planning. Nothing below starts automatically; each item
needs a human decision or authorization.

Current state: the store **holds 4 published Sepatin records** (batch
`20261126T210347-fda7df`, file SHA
`bfd4073ad45bc07b049ffadb251ce6afd158d34978154dbccb64441dd8e34cdb`). Hardening
(provenance, backup integrity, restore safety, conflict reporting) is complete
and green (199 tests). National plan measured offline: **1,357 `/batch`
requests** for 2020–2023 grouped, **1,956** for single-year, with **35 desa**
needing the `/population` fallback.

See `docs/PHASE2C_FINAL_RECONCILIATION.md` and
`docs/PHASE2C_WORLDPOP_NATIONAL_ACQUISITION_PLAN.md`.

---

## 1. Operator authorization gates

### 1.1 Further live WorldPop calls — REQUIRES AUTHORIZATION

Any additional live acquisition (more villages, national, another release)
spends anonymous quota and is **not authorized**. Prohibited this phase: national
ingestion, other villages.

### 1.2 SADD / Dukcapil — REQUIRES AUTHORIZATION

`inalogpal_sadd`, `sadd_reference`, `dukcapil` remain `REQUIRES AUTHORIZATION`.
Manual export only, per publisher policy.

---

## 2. Blocker: 35 isolated desa (must be resolved before national run)

The national plan (2020–2023) isolates **35 desa** that cannot be packed into any
`/batch` request (1 over-vertex `ID6403120001`; 34 "feature alone exceeds a
request constraint"). `runner.run_sync` **refuses to publish** if any feature is
isolated.

**Required (separately authorized, a code change):** wire the existing
`population.PopulationClient` (over-vertex, disjoint-chunk, disaggregation-proof)
into `runner.run_sync` so isolated desa are acquired via `/v3/population` under
the same provenance/publish gate. Sepatin proves the path works; the other 34
chunk counts are unknown until each geometry is read.

Until this is done, a national `/batch` run produces a *refused* (incomplete)
dataset, not a published one — by design.

---

## 3. Staged acquisition proposal (needs authorization at each gate)

| Stage | Scope | Requests (est.) | Gate |
|---|---|---|---|
| **P0 Pilot** | 1 province, 1 year (e.g. `ID34` Yogyakarta, 438 desa, 2020) | ~3 | authorize P0 |
| **S1 First province** | one mid-size province, 2020–2023 | ~10–40 | verify coverage vs registry |
| **S2 Province sweep** | all 34 provinces, **single year** (2020) | ~489 + fallbacks ≈ 500–520 | check quota (≥1 day) |
| **S3 Year extension** | add 2021, 2022, 2023 | reuse index; +~500/yr | multi-day |
| **S4 Consolidate** | assemble index → one validated publication | 0 (offline) | read-back verify |

Every stage: `plan → execute → assert exact coverage → publish once`, backing up
the prior document first. Duplicate detection is inherent (content-addressed
`batch_id` + matching completion index skips completed batches); identical
payload short-circuits as `skipped_duplicate`. Atomic publication via `store`
(backup + fsync + `os.replace`). The 4 Sepatin rows must survive every stage —
verify byte-identical values after each publication.

Incremental design constraints (hard):
- **No village-name join keys** — `ADM4_PCODE` only.
- **No fabricated KK** — WorldPop never fills household records.
- **No realtime reinterpretation** — modeled annual `estimated` stays `estimated`.
- **No summing years / multiplying households** to manufacture a population value.

---

## 4. Follow-on engineering (each needs authorization)

- **`/population` fallback in runner** (§2) — prerequisite for any national publish.
- **Chunk-count audit for the 34 isolated desa** — read each geometry offline to
  firm the request estimate.
- **API key** — 1,400–1,470 requests for 2020–2023 exceeds the 1,000/day anonymous
  quota; a key (10,000/day) turns it into one day, or stage over 2 days anonymous.
- **Document-level provenance on next publication.** The current document still
  records `endpoint = /v3/batch` (pre-fix, historical). Do **not** rewrite it; the
  next deliberate publication emits the correct value.
- **Real-store rollback drill.** Exercisable once a second deliberate publication
  creates a genuine backup; mechanism already verified on a clone.

---

## 5. Out of scope (unchanged)

- Scheduler / cron activation.
- Automated SADD crawling/fetching.
- National WorldPop ingestion **without §1.1 authorization**.
- Introducing a database.
- Model training / inference / weight changes.
- Frontend scoring changes.
- Changes to `backend/output/` or `backend/model/`.
- git staging / commit / push.

---

## 6. Verification checklist before the next phase

- [x] Full suite green (199 tests) after hardening.
- [x] Published store byte-identical (`bfd4073a…`) after reconciliation.
- [x] Backup/rollback verified on an isolated clone.
- [x] National plan measured offline (1,357 / 1,956 requests; 35 isolated).
- [ ] `/population` fallback wired into the runner (§2) — needs authorization.
- [ ] Operator authorizes any additional live acquisition (§1.1).
- [ ] No provincial source added until the BPS↔Kemendagri crosswalk is supplied.
