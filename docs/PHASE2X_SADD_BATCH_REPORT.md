# Phase 2X — SADD Multi-File Import Pipeline Report

Scope: turn the single-file SADD import into a controlled multi-file pipeline
with per-file provenance, a registry-validated village identity gate, quarantine
of anything that cannot be proven, and publication that either succeeds as a
whole or publishes nothing. No network access, no scheduler, no invented
exports.

## 1. Pipeline

```mermaid
flowchart LR
  F["operator-saved exports\n*.json / one *.xlsx"] --> H["sha256 per file"]
  H --> D{"digest in\naudit/sadd_imports.jsonl?"}
  D -->|yes| DUP["duplicate\nskipped"]
  D -->|no| I{"identity gate\nregistry.contains(ID+code)"}
  I -->|unknown/ambiguous/xlsx-unmapped| Q["quarantined\nbytes -> quarantine/"]
  I -->|ok| P["load_file -> hierarchy\nvalidate_rows"]
  P -->|row errors| R["rejected\nbytes -> quarantine/"]
  P -->|clean| A["accepted\nbytes -> originals/"]
  A --> S["one staged batch"]
  Q --> G{"any file refused?"}
  R --> G
  G -->|yes, strict| STOP["publish nothing\nexit 1"]
  G -->|--allow-partial| PU["publish_union(accepted)\nverdict=partial_*"]
  G -->|no| PU
  S --> PU
```

Implementation: `backend/integration/inalogpal_sadd/batch.py`
(`run_batch`, `FileCandidate`, `identity_check`, `read_ledger`); CLI
`python -m integration.source_cli needs-batch`.

## 2. Per-file verdicts

| Verdict | When | Published? | Evidence kept |
| --- | --- | --- | --- |
| `accepted` | parse ok, one registry-known 10-digit code, every row valid | yes | `originals/<batch>/`, ledger line |
| `duplicate` | digest already in ledger, or same bytes twice in one call | no (no change) | ledger line `duplicate` |
| `quarantined` | code empty/not 10 digits/unknown to registry; file names >1 village; `.xlsx` without `--kode-wilayah` | no | `quarantine/<batch>/`, ledger line with reason |
| `rejected` | bytes unreadable or payload unparseable, or any row fails validation | no | `quarantine/<batch>/`, ledger line with reason |

Village names are never used to infer a code. An Excel sheet name is a label,
never a code.

## 3. Provenance ledger

`integration_store/audit/sadd_imports.jsonl`, one line per file:

| Field | Meaning |
| --- | --- |
| `sha256` | SHA-256 of the exact export bytes |
| `filename` | original filename as the operator named it |
| `imported_at` | `+07:00` timestamp of the import |
| `origin` | `genuine` / `synthetic` / `validation` (+ `_quarantined`/`_rejected` for refused files) |
| `verdict`, `reason` | per-file outcome |
| `horizon`, `fetched_at`, `disaster_type` | acquisition context |
| `kode_wilayah`, `villages`, `rows`, `rows_parsed` | identity and volume |
| `archived` | path of the byte-exact copy |
| `batch_id` | links to `imports/<batch>/summary.json` |

`originals/<batch>/<sha12>_<name>` holds the refused *and* accepted bytes, so a
quarantined export can be re-examined without asking the operator for it again.

## 4. Publication safety

| Guard | Behaviour |
| --- | --- |
| Registry identity | whole file quarantined when the code is unknown; `--no-registry` is the only opt-out |
| Duplicate digest | skipped, the published document is untouched |
| Conflict (same key, new value) | `publish_union` refuses; `--allow-overwrite` opts in and is audited |
| Partial batch | **default publishes nothing** and exits 1; `--allow-partial` publishes accepted files and still reports `partial_published` |
| Dry run | writes no archive, ledger line, staging dir or summary |
| Zero accepted rows | publishes nothing, exits 1 |

## 5. Genuine vs synthetic coverage

`coverage.sadd_coverage(store)` (also exposed as `inventory()["sadd_coverage"]`)
counts a published row as **genuine** only when its `source_payload_sha256`
appears in the ledger with `origin == "genuine"` and verdict `accepted`.
Rows with a synthetic/validation digest, or no ledger line at all, are
**unaccounted**.

Current real store (`backend/integration_store`):

| Measure | Value |
| --- | --- |
| Genuine source files | 1 (`scratch/sadd_getdata5.json`, sha `1edff262…`) |
| Genuine villages | 1 — `ID1101022001` Desa Kahat, Kec. Teupah Tengah, Kab. Simeulue, Aceh |
| Genuine rows | 64 (two horizons, four items, both sections) |
| Unaccounted villages | 0 (backfilled by re-importing the same genuine bytes through `needs-batch`) |
| Boundary registry villages | 81,912 |
| National coverage | **false** |

> **Limitation.** Only one genuine regional export exists. Coverage is one
> village out of 81,912 registered. Nothing in this phase widens it; widening it
> requires an operator to export more village responses from the SADD calculator.

## 6. Downstream verification

| Consumer | Result |
| --- | --- |
| `needs_view.village_needs` | per-village item catalog, no cross-village rows |
| `needs_view.export_needs_csv` + `.meta.json` | 32 rows, sidecar row count matches |
| `services.needs_api.needs_index` | `status=published`, 1 region |
| `services.needs_api.needs_for_village("ID1101022001")` | `published`, 32 items |
| `services.needs_api.needs_export` | 32 rows written |
| `frontend/NeedsPanel.jsx` | unchanged; consumes the same `/api/needs` shape |

## 7. Tests

`backend/tests/test_phase2x_sadd_batch.py` — 18 tests:

* two-village multi-file publish, per-row file digests, byte-exact originals;
* duplicate across calls and within one call;
* unknown-village quarantine blocking the batch; `--allow-partial` publishing
  only the accepted file; multi-village file; unparseable file;
* unmapped Excel quarantined without touching the workbook;
* conflict refused, `--allow-overwrite` replacing the value;
* dry run writing nothing;
* downstream `needs_view` / CSV / sidecar, genuine vs synthetic coverage;
* CLI exit codes (0 published, 1 refused);
* genuine single-file run of `scratch/sadd_getdata5.json` asserting one
  genuine file and one genuine village, `national == False`.

Full backend suite: 474 passed.

## 8. Access blockers

* InaLogPal robots.txt disallows AI crawlers and responses carry a
  `Content-Signal` header — no automated fetch is implemented or attempted.
* No operator export exists for any village other than `1101022001`.
* Excel carries no village code; each workbook needs an operator-supplied
  `--kode-wilayah`, so Excel cannot be used for a bulk national import.

## 9. Next pipeline task

Collect genuine SADD JSON exports for additional villages at a fixed horizon and
feed them through `needs-batch --publish`, so coverage grows one proven village
at a time. No further code change is required for that step; the pipeline is
already multi-file.
