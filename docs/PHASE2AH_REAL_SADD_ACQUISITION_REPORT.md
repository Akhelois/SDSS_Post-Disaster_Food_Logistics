# Phase 2AH — Real SADD Acquisition and Geographic Coverage Expansion

## Outcome (headline)

**No new genuine SADD data payload was acquired or published in this phase.** Phase 2AH
found no on-disk export and no legitimately obtainable source that carries real SADD
needs data for any region other than the one already covered by Phase 2AG
(village `1101022001` → `adm4` `ID1103040015`, *Fajar Harapan*, Kluet Utara, Aceh
Selatan). This report documents the actual barrier rather than manufacturing
substitute data. Acceptance criterion 1 is therefore met through its second
branch: **specific evidence that further acquisition requires operator action.**

No production figures, periods, region identities, model, weights, calculator or
the 17 model outputs were changed. The published document
`integration_store/published/fact_needs.json`
(`sha256 2c5d29e5…bb4abd`) is byte-identical to the Phase 2AG end state.

## Sources and acquisition method

Three independent lines of investigation were run in parallel.

### A. Official publisher access (InaLogPal / SADD)

- Publisher page: `https://inalogpal.bnpb.go.id/sadd/`.
- Captured robots policy `backend/scratch/phase2b_audit/sadd_robots.txt` declares
  `Content-Signal: search=yes, ai-train=no, use=reference` and explicitly
  `Disallow: /` for `ClaudeBot`, `anthropic-ai`, `Claude-Web`, `GPTBot`,
  `Google-Extended`, `CCBot`, `Bytespider`, and other training crawlers.
- **This agent (`Claude Code`) is named and disallowed by that policy.** Automated
  or scripted retrieval of the publisher by this agent is therefore barred, in
  addition to the `ai-train=no` / `use=reference` content signal. No fetch was
  attempted or performed.
- Application mechanism, read from the captured bundle
  `scratch/node_2.BzQyFREd.js`:
  - Region pickers call `GET /provinsi`, `/kabupaten/{id}`, `/kecamatan/{id}`,
    `/kelurahan/{id}` — **code lists only**, no needs figures.
  - Needs figures come only from `POST /get-data/{id}` with a body of
    `{bencana, jumlah_penduduk:[{kode_wilayah, override_pop}]}`.
  - `get-data` is scoped to the **leaf regions an operator selected in their own
    browser session**. There is **no documentation, bulk-export endpoint, or coarse
    (kecamatan/kabupaten/provinsi) aggregate route** anywhere in the captured
    material. The only export affordances are the client-side *Export Excel*
    (SheetJS over the same `get-data` rows) and manual JSON save.
- Public open-data search found **no** SADD needs dataset at any administrative
  level (BNPB Satu Data `data.bnpb.go.id` returns hazard/raster layers; BPS
  SIRUSA and Badan Pangan publications are unrelated food-security indicators,
  not SADD calculator output).
- Conclusion: real SADD payloads are **village-granularity, browser-session
  scoped, operator-exported only**. Coarse-level SADD *data* is not offered by the
  tool, so "kecamatan/kabupaten/provinsi SADD data" is not an acquirable artifact;
  only the crosswalk fallback (Phase 2AG) can present an ancestor, and only when an
  ancestor row actually exists.

### B. Local inventory

Every `.json`/`.xlsx`/`.csv` file in the repository and in the operator's home
folders (`Downloads`, `Desktop`, `Documents`) was scanned for SADD-shaped content
(`need_7d`, `bencana`+`baseline`, `estimasi`+`kode_wilayah`). Sixteen files matched;
all parse-time classification (via `export.parse_export` + `KemendagriCrosswalk`)
reduces them to **one distinct data payload plus derivatives**:

| Artifact | Role | Distinct data? |
| --- | --- | --- |
| `sadd_getdata5.json` / `1edff2626968_…` | genuine payload, village `1101022001` | yes (the one already published) |
| `get-data-2.json` / `fae969b3c1ee_…` | same village, air-minum block | same village |
| `getdata5b.json` (quarantine) | conflicting duplicate of the above | no |
| `sadd_provinsi.json`, `sadd_kabupaten_11.json`, `sadd_kecamatan_1101.json`, `sadd_kel_1101012/1101022/1101032.json` | **region code lists only** | no figures |
| `sadd_kecamatan_1101xx.json`, `sadd_kelurahan_11xxxxx.json` | empty `[]` probes | no |
| `sadd_kelurahan.json` | Cloudflare "521 Web server down" HTML, not JSON | no |
| backups / summaries / staging / published copies | derived from the one payload | no |

The external home-folder scan returned **0** SADD payloads outside the repository.

### C. Integration and validation

No candidate file passed "new real payload" validation, so none was ingested. The
existing pipeline and its guards were exercised read-only to confirm that nothing
in the current state is broken and that a future real export would be handled
correctly:

- `region_catalog.coverage(...)` over the published document reports
  `counts {desa:1, kecamatan:0, kabupaten:0, provinsi:0}` and
  `missing {kecamatan, kabupaten, provinsi: "no rows published at this level"}`
  — an explicit gap, **never zero-filled**.
- `needs_view.village_needs(store, code)` returns `status:"no_records"` with
  `local.items:[]` and `fallback:null` for an adjacent village (`ID1103040013`)
  and for the province (`ID11`). A village only receives an ancestor fallback when
  that ancestor has a **published coarse row**, which does not exist here; the
  fallback is never a copy-down of a coarse figure into village needs.

## Regions and administrative levels obtained

| Level | Region | Status |
| --- | --- | --- |
| desa (adm4) | `ID1103040015` — Fajar Harapan, Kluet Utara, Aceh Selatan, Aceh (kode `1101022001`) | available (from Phase 2AG) |
| kecamatan / kabupaten / provinsi | — | unavailable; no coarse SADD data exists to acquire |

## Real payloads accepted / published

- New payloads accepted this phase: **0**.
- Payloads published this phase: **0** (published set unchanged: 1 village,
  33 rows across 5 item categories, `need_7d`, `Banjir`).

## Payloads rejected or quarantined (with reason)

| File | Verdict | Reason |
| --- | --- | --- |
| `getdata5b.json` | quarantined (prior, Phase 2AE; unchanged) | conflicting duplicate of `getdata5` identity — same `kode_wilayah`/commodities with diverging values; fail-closed |
| `sadd_provinsi.json`, `sadd_kabupaten_11.json`, `sadd_kecamatan_1101.json`, `sadd_kel_*` | not a payload (excluded) | region code catalog; contains names/codes, **no needs figures**; used only as crosswalk source evidence |
| `sadd_kecamatan_1101xx.json`, `sadd_kelurahan_11xxxxx.json` | not a payload (excluded) | empty arrays `[]` from endpoint probes |
| `sadd_kelurahan.json` | not a payload (excluded) | HTML error page (HTTP 521), not JSON |
| `*.bak*`, `backups/*`, `imports/*/summary.json`, `staging/*`, `published/*`, `sadd_getdata5b` copies | duplicate / derived | byte-identical or derived from the one accepted payload |

## Regions still needing operator export or permission

To extend coverage, an operator must, **from their own authenticated browser
session on the official calculator**, export `get-data` JSON for each village of
interest (one save per village) and place the file in the repository. Coarse
(kecamatan/kabupaten/provinsi) coverage cannot be operator-exported at all — the
tool does not compute at those levels — so coarse presentation remains limited to
whatever ancestor rows ever arrive, surfaced strictly as ancestor-level data.

Specifically required from an operator:

1. One village selected in the calculator, a disaster type, and **Data Real / estimasi**
   filled to non-zero, then *Export / save JSON*.
2. Save as `get-data` response body (JSON), not the Excel re-layout (Excel drops
   `kode_wilayah`), so identity is provable.
3. Repeat per village for each region to be added.

Until such exports exist, the coverage API must and does show those regions as
`unavailable` / `no_records`, not as zero.

## Tests run

- `python -m unittest tests.test_phase2ag_dynamic_sadd_coverage
  tests.test_phase2ae_sadd_coverage tests.test_phase2x_sadd_batch` — **41 pass**.
- Read-only checks (no store mutation):
  - `export.parse_export` + `KemendagriCrosswalk.explain/resolve_region` over all
    16 candidate files → 1 distinct village payload, rest code-list/duplicate/non-JSON.
  - `region_catalog.coverage(document, registry=…)` → explicit per-level gaps, no zeros.
  - `needs_view.village_needs(store, …)` → `no_records` + `fallback:null` for an
    uncovered neighbor and for the province.
- Published store hash unchanged: `fact_needs.json` =
  `2c5d29e579dfe6f3ffdebd94ff928abaebe2ed37e815234046d9e5a075bb4abd`.
- `git status integration_store` — clean (no production data written).

## Files and production data changed

- **Added (documentation only):**
  `docs/PHASE2AH_REAL_SADD_ACQUISITION_REPORT.md`.
- **Production data:** none written. `fact_needs.json`, crosswalk, registry and the
  published/backup/quarantine trees are untouched.
- **Code / model:** none changed. Access policy, ingestion, crosswalk, coverage and
  needs-view behavior are unchanged; the 17-output allocation model, weights,
  preprocessing and calculator are untouched.

## Why no new coverage was claimed

Claiming success would require a real payload with a provable region identity,
admin level, period, unit and provenance. No such payload exists on disk and none
can be produced through a route this agent is permitted to use (the publisher
disallows ClaudeBot/anthropic-ai/Claude-Web explicitly; the tool exposes no coarse
or bulk data). Fabricating a payload, a period, a region identity, or back-filling
zeros to look complete is prohibited by the phase constraints and was not done.
The real blocker and the exact operator action that would clear it are recorded
above.
