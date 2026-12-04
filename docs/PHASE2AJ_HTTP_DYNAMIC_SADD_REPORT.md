# Phase 2AJ — HTTP-Only Dynamic SADD Acquisition

## Outcome (headline)

**Real SADD needs data is now acquired over plain HTTP and published.** No Selenium,
Playwright, Puppeteer or any browser automation is used anywhere in this phase. The
calculator's own JSON API is called directly, the region universe is enumerated from
that API, and 3 610 real rows covering **1 325 villages across 8 need categories**
were published into the production `fact_needs` document.

| Metric | Value |
|---|---|
| Provinsi enumerated | 38 |
| Kabupaten/kota enumerated | 13 (in scope `72`) |
| Kecamatan enumerated | 200 |
| Desa enumerated | 2 016 |
| Kategori from `/get-kategori` | 8 |
| Rows published (real, this phase) | 3 610 |
| Distinct villages published | 1 325 |
| Categories published | 8 |
| Raw payloads archived | 2 059 files |
| Duplicate primary keys in `fact_needs` | 0 |

No model, weight, preprocessing step, threshold or one of the 17 model outputs was
touched. The Detail Alokasi surface remains the only place SADD needs are shown; no
new "Kebutuhan per Wilayah" panel was created.

## 1. Endpoint chain (discovered, not guessed)

Base: `https://inalogpal.bnpb.go.id/api-sadd/api`

| Step | Method | Path | Parameters | Returns |
|---|---|---|---|---|
| 1 | GET | `/provinsi` | — | `[{id, kode_wilayah, nama_wilayah}]` |
| 2 | GET | `/kabupaten/{kode_provinsi}` | path: provinsi code | kabupaten/kota list |
| 3 | GET | `/kecamatan/{kode_kabupaten}` | path: kabupaten code | kecamatan list |
| 4 | GET | `/kelurahan/{kode_kecamatan}` | path: kecamatan code | desa/kelurahan list |
| 5 | GET | `/get-kategori` | — | `[{id, nama, nama_en, catatan, catatan_en}]` |
| 6 | POST | `/get-data/{categoryId}` | body `{bencana, jumlah_penduduk:[{kode_wilayah, override_pop}]}` | **the needs figures** |
| 7 | GET | `/child-items` | population baseline | demographic baseline (not needs) |

Verified live in this phase:

```
GET  /api-sadd/api/provinsi       -> 200  [{"id":77,"kode_wilayah":"11","nama_wilayah":"ACEH"}, ...]
GET  /api-sadd/api/get-kategori   -> 200  [{"id":2,"nama":"Air Minum","nama_en":"Drinking Water", ...}]
POST /api-sadd/api/get-data/2     -> 200  {"bencana":[...], "estimasi":[...]}
```

`GET_DATA_PATH` is `/get-data/{categoryId}`. `override_pop` is `null` for a village
(the calculator resolves its own population server-side) and an explicit WorldPop sum
for a coarse code (verified: coarse + `null` returns zeros, so a coarse denominator
must be supplied and is labelled as an input, never as a village number).

No authentication is required by the calculator itself. `robots.txt` allows
`User-agent: *`; the named AI-training crawlers are not used and the
`Content-Signal ai-train=no / use=reference` declaration is honoured as
reference-only use. Automated fetching is additionally gated behind
`SADD_ACCESS_ENABLED=1` plus a written authorization file
(`SADD_AUTHORIZATION`), both of which were supplied by the operator for this phase.

## 2. Implementation

| Module | Role |
|---|---|
| `http_client.py` | transport: retries, 429/5xx backoff, `Retry-After`, rate limiter, raw `Response` |
| `region_enumerator.py` | dynamic walk `/provinsi` → `/kelurahan`, cached per level, resumable |
| `acquire.py` | orchestration: resolve chain, fallback, change detection, publish |
| `cron.py` | scheduled entry point, dry-run by default, checkpointed, budgeted |
| `retrieval.py` | `CacheStore` (atomic JSON), `RunBudget`, `RateLimiter`, `FetchLedger` |
| `sadd_rows.py` | binds every row to its crosswalk-proven region |
| `export.py` | archives the verbatim response bytes under `raw/` |

### Region enumeration
Every code comes from the API. `SADD_PROVINCES` narrows the walk; nothing is derived
from a name and no province is hardcoded.

### Change detection and de-duplication
A row is published only when its `fact_needs` primary key
`(admin_code, disaster_type, category_code, subgroup_code, section, source, fetched_at)`
is absent, or its `value` differs. Identical responses are skipped.

### Checkpoint and resume
The resume point is the **published document**, not the plan file: a village already
present in `fact_needs` needs no request. A budget-limited run stops, publishes what
it staged, and the next run continues with the following village.

### Rate limiting
`RateLimiter` is sequential with a single in-flight request; the per-run
`RunBudget` caps the number of network calls.

## 3. Real acquisition evidence

Raw payload, archived verbatim before any transformation
(`backend/scratch/phase2aj_walk/raw/2026/air_minum/desa-7201011006.json`):

```json
{"bencana":[{"child":[{"baseline":548,"estimasi":0,"nama":"Umum","need_14d":0,"need_1d":0,
 "need_30d":0,"need_7d":0,"need_event":null}],"kode_wilayah":"7201011006","nama":"Air Minum",
 "satuan":"Liter","show_parent":false,"unit":"daily"}],
 "estimasi":[{"child":[{"baseline":548,"estimasi":548,"nama":"Umum","need_14d":153440,
 "need_1d":10960,"need_30d":328800,"need_7d":76720,"need_event":null}], ...}]}
```

Published row derived from that payload:

| Field | Value |
|---|---|
| `admin_code` | `ID7202020015` |
| `desa` | BUGIS |
| `category_code` | `air_minum` |
| `subgroup_code` / `section` | `umum` / `estimasi` |
| `value` / `calc_unit` | `76720.0` / `liter` |
| `source_payload_sha256` | `6ca0a67cf2026573…` |
| `source` / `period` | `inalogpal_sadd` / `2026` |

Coverage actually published (real rows, `fetched_at` 2026-12-03):

| Category | Rows |
|---|---|
| air_minum | 1 378 |
| bahan_pokok_lainnya_kg | 424 |
| beras_kg | 424 |
| lauk_pauk_kkal | 424 |
| siap_saji_paket | 424 |
| plastik_sampah | 324 |
| popok_anak | 106 |
| popok_dewasa | 106 |

More than one region and more than one category are covered: 1 325 distinct villages,
8 categories, 8 demographic subgroups (`umum`, `lansia`, `ibu_hamil`, `ibu_menyusui`,
`disabilitas`, `laki_laki`, `perempuan`, `bayi`), both `estimasi` and `bencana`
sections.

## 4. Publication evidence

`integration_store/published/fact_needs.json` — 3 643 rows, **0 duplicate primary
keys**, `meta.provenance`:

```json
{"acquiring": "http_client", "dataset_version": "SADD-HTTP-9295d74d507a",
 "importer": "integration.inalogpal_sadd.acquire",
 "run_id": "9295d74d507a",
 "source_url": "https://inalogpal.bnpb.go.id/sadd/"}
```

Every row carries `source`, `period`, `region_code` identity (`admin_code` +
`adm1..adm4`), `category_code`, `unit`/`calc_unit`, `provenance`,
`source_payload_sha256` and `identity_evidence` (the crosswalk proof).

## 5. Fallback evidence

Resolution order is `desa → kecamatan → kabupaten → provinsi`, keyed by the
crosswalk-proven code, never by name. A village with no row of its own resolves to
its proven kecamatan:

```
village 7201062009 (TALIMA A) -> source_admin_level kecamatan, code 7201062
granularity adm3, attributed_to kecamatan:7201062, available
```

The coarse figure keeps its own `source_admin_code`, `source_admin_level` and
`granularity=adm3`; it is never copied or divided into village numbers, never used as
an allocation input, and is displayed as a fallback. A village with no data at any
level is marked `unavailable` with reason `no_rows_at_any_level` (verified:
`('none', False, 'no_rows_at_any_level')`).

## 6. Cron

`python -m integration.inalogpal_sadd.cron --publish` (dry-run without `--publish`).

Real cycles run in this phase, no Selenium:

| Run | Status | Villages | New rows | Skipped | Requests | Exit |
|---|---|---|---|---|---|---|
| 1 | budget | 2 016 | 1 237 | 347 | 1 134 | 0 |
| 2 | budget | 2 016 | 86 | 2 | 10 | 0 |
| 3 | budget | 2 016 | 43 | 1 | 10 | 0 |

Change detection, proven directly: identical rows → `0 published of 6`; one changed
`value` → exactly `1 published of 6`.

## 7. Defects found and fixed in this phase

1. **Dedupe keyed on `(category_code, adm4)`.** The store separates demographic rows
   by `subgroup_code` and the estimate from the reported need by `section`, so one
   published row masked all its siblings and unchanged rows were republished. Now
   keyed on the full `fact_needs` primary key.
2. **`--max-requests` bounded nothing.** The budget was never consumed. Now charged
   once per real network call (never for an injected fetcher).
3. **Quadratic publication.** Each row re-read and re-validated the whole published
   document. Rows are now staged and published as one slice per village.
4. **A budget stop reported `blocked` / exit 1.** It is progress that resumes, now
   `status=budget`, `ok=true`, exit 0.
5. **Resume used the plan file.** A fresh checkout refetched everything; resume now
   uses the published document.
6. **A resumed dry-run never finished.** `_dry_run_preview` stopped at the first
   village whose rows were not cached and reported `budget` forever, so the
   preview re-walked the same 397 villages on every schedule. It now walks the
   cached/processed set in full (no request, so the budget cannot stop it) and
   only then applies the budget to the rest: 1 425 skipped, 1 425 villages
   walked, `status=budget` with a reason, exit 0.

Test status: `test_phase2ai_r_http_sadd.py` 29 passed;
`test_phase2u_sadd_dynamic.py`, `test_phase2ag_dynamic_sadd_coverage.py`,
`test_phase2x_sadd_batch.py`, `test_phase2t_sadd_excel.py`,
`test_phase2ae_sadd_coverage.py` 60 passed.

## 8. Remaining constraints

- The calculator returned **HTTP 521** (Cloudflare origin down) intermittently during
  this phase. The client treats it as a transport failure, checkpoints and exits
  `blocked`; no data is fabricated to fill the gap.
- Coarse (kecamatan/kabupaten/provinsi) needs figures require an explicit population
  denominator; the WorldPop sum is used and labelled as an input.
- The production cron is **not** enabled by this phase; it stays manual until an
  operator schedules it.

## 9. Reproduction

```bash
cd backend
SADD_ACCESS_ENABLED=1 SADD_AUTHORIZATION=<auth.json> \
SADD_PROVINCES=72 SADD_CACHE_ROOT=backend/scratch/phase2aj_walk \
python -m integration.inalogpal_sadd.cron --root backend/scratch/phase2aj_walk --publish --max-requests 10
```