# Phase 2C — WorldPop Sepatin Integration Report

Controlled, one-village end-to-end publication of WorldPop Global2 R2025A into
the Phase 2a integration side-store. Scope: Sepatin (`ID6403120001`),
years 2020–2023, four records. No national run, no scheduler, no other village.

- Date (UTC): 2026-11-26
- Operator authorization: one-village publication test only
- Outcome: **4 records staged, validated, published, read back and verified.**
  Rollback mechanism verified in isolation (the real store had no prior state
  to roll back to — see §9).

---

## 1. Pre-publication workspace audit

| Item | Finding |
|---|---|
| `backend/integration_store/` | **absent** before this run (`StorePaths.root.exists() == False`); outside `backend/output/` and `backend/model/` (`PROTECTED_TREES` check returns no match) |
| Store write safety | `store._atomic_write` = same-dir temp + `fsync` + `os.replace` (+ best-effort dir fsync) |
| Publication gate | `validate_batch` → `result.publishable` (row errors **and** document provenance); `publish_batch` refuses otherwise and re-checks provenance before the swap |
| Backup | previous published document copied to `backups/<dataset>/<prev_batch>.json` before swap |
| Rollback | `IntegrationStore.restore(dataset, label)` — backs up the current file, then atomically restores the chosen backup |
| Working tree | pre-existing uncommitted changes present and **preserved** (see §11); no git staging/commit/push performed |
| Protected trees | `backend/output/worldpop_cache.json` mtime still 2026-08-24; `backend/model/` untouched |

Reports read: `PHASE2C_WORLDPOP_SEPATIN_LIVE_SMOKE_REPORT.md`,
`PHASE2B_C8_ARCHITECTURE_SCHEMA.md`, `PHASE2B_C8_IMPLEMENTATION_REPORT.md`,
`PHASE2B_C8_QUALITY_COVERAGE_AUDIT.md`, `PHASE2B_C3_C4_CORRECTIVE_REPORT.md`.

Code inspected: `worldpop/population.py`, `worldpop/identity.py`,
`worldpop/ingest.py`, `worldpop/boundary.py`, `worldpop/client.py`,
`integrated.py`, `store.py`, `validation.py`, `sources.py`, `paths.py`,
`source_cli.py`, `cli.py`, `worldpop/plan_cli.py`, `tests/test_phase2c_worldpop_population.py`.

---

## 2. Raw response availability and verification

The smoke-test temporary directory `%TEMP%\worldpop_sepatin_audit_k8lbppag\`
**no longer exists** (verified). No raw response bodies were retained, so the
report values were **not** treated as raw API data. Per authorization §3, only
the exact two `/population` requests for Sepatin × 2020–2023 were repeated
through the existing adapter, plus one `/v3/catalog` metadata read.

### 2.1 Geometry verification (authoritative parquet, offline)

| check | value | result |
|---|---|---|
| Source | `backend/data/batas_desa/IDN_Final_WGS84.parquet` | EPSG:4326 |
| Geometry SHA-256 | `6e3d7d0ec2ba7137fc9707328cdf9bbb642a0bb616ee86a960141ea06e4ab9ab` | **matches smoke report** |
| Parts | 28 MultiPolygon parts | 28 |
| Vertices | 68,824 | 68,824 |
| Chunk split | 48,513 (22 parts) + 20,311 (6 parts) | **matches report** |
| Pairwise overlap | 378 pairs, max intersection area 0.0 | 0 overlapping |
| Area | 311.5185 km² | (191.501 + 120.0175 chunk sum ≈ 311.5185) |

### 2.2 Live responses (repeated, authorized)

| chunk | HTTP | body bytes | response SHA-256 (this run) | request-id |
|---|---|---|---|---|
| 0 | 200 | 5235 | `3ae85715634b2c0c8f91f9810824c76f24663b5609c1c973f326d6a0fafe551e` | `6da76ee7-a1b8-4e6c-b450-b57c75defe32` |
| 1 | 200 | 1767 | `7dea3717896c983eb8b4d1606dd5899ea2a7ae3fbbb290a1ddea5912a550580b` | `58e320da-c1ba-4677-bd21-faca92a8c546` |

Retrieved `2026-11-26T14:00:40Z` and `…:14:00:45Z`. Both report
`data_source = "WorldPop Global2 R2025A, 100 m"`; `skipped_parts = 0`.

> **Note on hashes:** the response-body SHA-256 of this repeat run **differs**
> from the smoke report's (those bodies contained `processing_time_ms` and were
> different request instances). The *values* are identical (§3), which is the
> reproducibility claim that matters for the data. A repeat call cannot be
> byte-identical because WorldPop embeds a per-request processing time.

### 2.3 Catalogue snapshot (release identity source)

`GET https://api.worldpop.org/v3/catalog` → HTTP 200, 5794 bytes,
SHA-256 `7baa867d11302efe4681ec262325381e0b48ca5c5cc9ed0c7fc04993b60a9ab6`
(**matches smoke report**), retrieved `2026-11-26T14:03:45Z`.
`Release.from_catalog` → `R2025A_100m`, DOI `10.5258/SOTON/WP00839`,
licence `CC BY 4.0`, 2015–2030, resolution 100 m.

---

## 3. Exact source records (per-chunk, then aggregated)

Per-chunk `total_population` returned by WorldPop:

| year | chunk 0 | chunk 1 | desa total (`disjoint-part-chunks`) |
|---|---:|---:|---:|
| 2020 | 1702.70 | 1529.20 | **3231.90** |
| 2021 | 1712.16 | 1537.64 | **3249.80** |
| 2022 | 1718.54 | 1543.19 | **3261.73** |
| 2023 | 1727.50 | 1552.37 | **3279.87** |

All four years present; no `null`; `derivation = disjoint-part-chunks`
(justified by the 0-overlap geometry proof in §2.1); combined response SHA-256
(this run) `97c11685738cd91fa8fdb7f17090297818c6db07c56d56df9e233d4ba6659c5d`.
Values match the approved smoke report **exactly**.

---

## 4. Store initialization

- Root: `backend/integration_store/` (default `StorePaths.at()`), created by
  `StorePaths.ensure()`. Absent before the run; guarded wipe of only this fresh
  test directory was performed **once** to fix a timestamp gap (§6.1) before
  any meaningful data existed.
- Layout created: `registry/`, `staging/`, `published/`, `backups/`, `audit/`,
  `state/`, `state/locks/`.
- Registry: `DesaRegistry.load(paths)` from `IDN_Final_WGS84.parquet` (labels only).
- No DBMS introduced; no new storage architecture.

---

## 5. Staging and validation

- Rows built by `DesaPopulation.rows(release, valid_on="2020-04-01")` →
  `fact_population` rows keyed `(admin_code, source, year)`.
- Staged via `store.stage_rows(...)`, batch id **`20261126T210347-fda7df`**.
- `validate_batch` result: **publishable = True**, 0 row errors,
  0 provenance errors, 0 duplicates.
- Row-level WorldPop provenance contract enforced: `release`, `retrieved_at_utc`,
  `endpoint`, `response_sha256`, `geometry_sha256`, `boundary_vintage`,
  `population_status == "estimated"` all required and validated; unit pinned to
  `people`.

---

## 6. Publication

`store.publish_batch(...)` → **`status = success`, `rows_valid = 4`**.
`_write_published` wrote `published/fact_population.json` atomically.

Published file SHA-256: `bfd4073ad45bc07b049ffadb251ce6afd158d34978154dbccb64441dd8e34cdb`.
Document `meta.payload_sha256`: `24940ddbdcf704eb39c70f2045a88f70e89c9e237f882ab829f94032881e35e9`
= canonical hash of the **staged** rows (pre-normalization), verified equal to
`_canonical_hash(staging rows.jsonl)`.

### 6.1 Fix applied during the run

The first publish pass built the `Release` without a catalogue retrieval
timestamp, so `provenance.catalogue_retrieved_at_utc` was `None`. Because the
store had been created by this test seconds earlier and held only that one
batch, it was wiped (verified path = the fresh test `integration_store`) and
republished in a single clean pass with `retrieved_at` captured. The final store
carries the timestamp.

---

## 7. Read-back verification (independent, from disk)

| # | Check | Result |
|---|---|---|
| 1 | Exactly four records for the test | **4** |
| 2 | All use `ID6403120001` | **yes** |
| 3 | Each year matches its approved source response | 3231.9 / 3249.8 / 3261.73 / 3279.87 ✓ |
| 4 | No duplicate primary keys | uniqueness asserted on `(admin_code, year, source)` ✓ |
| 5 | Provenance complete per row | ✓ (see §8) |
| 6 | SHA-256 values match (64 hex) | response + geometry per row ✓ |
| 7 | Decimal precision preserved | raw JSON contains `3231.9`, `3249.8`, `3261.73`, `3279.87` verbatim ✓ |
| 8 | Missing values stay missing | none missing; `None`-preserving `combine` used, no zero-fill ✓ |
| 9 | Unrelated records unchanged | store had no prior published data; `fact_households`/`fact_needs` untouched ✓ |
| 10 | Store integrity | atomic write; canonical staged-hash matches meta; file hash stable ✓ |

Published rows (verbatim values):

```
ID6403120001 2020 3231.9    unit=people status=estimated release=R2025A_100m deriv=disjoint-part-chunks
ID6403120001 2021 3249.8    unit=people status=estimated release=R2025A_100m deriv=disjoint-part-chunks
ID6403120001 2022 3261.73   unit=people status=estimated release=R2025A_100m deriv=disjoint-part-chunks
ID6403120001 2023 3279.87   unit=people status=estimated release=R2025A_100m deriv=disjoint-part-chunks
```

---

## 8. Provenance and hashes

Per-row fields: `release`, `retrieved_at_utc` (`+00:00`), `endpoint`
(`https://api.worldpop.org/v3/population`), `response_sha256`
(`97c11685…6559c5d`), `geometry_sha256` (`6e3d7d0e…4ab9ab`),
`boundary_vintage` (`validOn 2020-04-01`), `population_status` (`estimated`),
`derivation` (`disjoint-part-chunks`), `request_id` (chunk-0 id).

Document provenance:

```
release                   R2025A_100m
dataset_version           WorldPop Global2 R2025A_100m
citation_doi              10.5258/SOTON/WP00839
license / url             CC BY 4.0 / cc by 4.0 URL
resolution_m              100
catalogue_sha256          7baa867d…b60a9ab6
catalogue_retrieved_at    2026-11-26T14:03:45+00:00
release_identity_source   catalogue_snapshot
```

Note: document `endpoint` is `https://api.worldpop.org/v3/batch` because
`Release.document_provenance()` records the dataset-level endpoint; per-row
`endpoint` correctly records the `/population` endpoint actually used.

---

## 9. Backup and rollback

- **Real store:** this was its first publication, so `backups/fact_population/`
  is empty. `store.restore("fact_population")` → `status=failed`,
  `error="no backups available"`, published data intact (4 rows). **Rollback of
  the real store was therefore not exercised** — there was no prior state to
  return to. This is a genuine limitation, not a success claim.
- **Mechanism proof (isolated temp store):** publish A (3231.9) → publish B
  (9999.0, creating `backups/...ip*.json` of A) → `restore(...)` →
  `status=restored`, value back to **3231.9**, pre-restore B backed up as
  `pre_restore_*.json`. Backup + atomic restore + pre-restore safeguard all
  behave as documented.

---

## 10. Tests

| Suite | Scope | Result |
|---|---|---|
| `tests.test_phase2c_worldpop_population` | adapter contract (fixtures) + real-geometry disjointness | pass (25) |
| `tests.test_phase2b_c8` | C8 integrated view / determinism (fixtures) | pass (20) |
| Full `python -m unittest discover -s tests` | whole backend | **Ran 180, OK** |

Distinction:

- **Fixture tests:** all 180 are fixture/unit tests; they prove contracts, not live data.
- **Actual API verification:** §2.2–2.3 (two `/population` + one `/catalog`).
- **Actual store publication:** §6 (real `integration_store`).
- **Read-back verification:** §7 (independent disk read).
- **Rollback verification:** mechanism only, isolated store (§9); real store untested.

Assertion observed after the full suite: the real store still holds the 4
records (file SHA unchanged), so no test touched it.

---

## 11. Files changed

- **Created (runtime data, gitignored):** `backend/integration_store/**`
  (registry, staging batch `20261126T210347-fda7df`, `published/fact_population.json`,
  `audit/sync_run.jsonl`).
- **Created (this report):** `docs/PHASE2C_WORLDPOP_SEPATIN_INTEGRATION_REPORT.md`.
- **Code:** none changed.
- **Pre-existing uncommitted changes:** preserved (`.gitignore`, `backend/output/*`,
  `backend/services/logistics.py`, `frontend/*`, `backend/scratch/*`, …). No git
  staging/commit/push performed.

---

## 12. Scope confirmation

- Only Sepatin `ID6403120001`, only 2020–2023. No other village, year or release.
- Exactly 2 authorized `/population` requests + 1 metadata `/catalog` read
  (+1 retried chunk-0 after a local temp-path error before any store write; same
  single geometry/year scope). No national ingestion, no `/batch` for others.
- Scheduler/cron not activated; services not started/stopped.
- `backend/output/`, `backend/model/`, weights, frontend, scoring, C1–C6/C8
  code — untouched. Training/inference not run.
- No merge with KK, Dukcapil, SADD or other measures; `ADM4_PCODE`/`admin_code`
  is the only join key. No zero-fill, no silent overwrite.

## 13. Remaining risks and blockers

- Raw smoke-test bodies were not retained; verification used a **fresh authorized
  repeat**. Byte-level bodies differ (embedded processing time); values and
  geometry/catalogue hashes match.
- Document-level `endpoint` records `/v3/batch`, not `/v3/population` (per-row
  endpoint is correct). Minor provenance inconsistency in the release
  metadata helper; no code change made (would require separate approval).
- Real-store rollback not exercised (no prior state). Mechanism proven separately.
- Future ingestion of other villages / years remains unauthorized.
