"""Coverage inventory for the three separate measurement families.

Read-only metadata plus, when a published dataset exists, the coverage actually
observed in it. Nothing here derives one measurement from another: population,
households and needs stay in their own blocks.

Coverage facts are the ones proven by the retained evidence in
``backend/scratch/phase2b_audit/``, not by the publishers' marketing:

* WorldPop — global modelled estimates, but the *national* run is blocked by an
  oversized desa geometry (``ID6403120001`` Sepatin), so a national figure does
  not exist yet.
* Dukcapil KK — sub-national only: Jawa Barat (27 kab, 2020/2022/2023) and one
  Demak kabupaten workbook. No national KK publication was located.
* SADD — a calculator over an operator-supplied affected-population baseline;
  access is manual export under the publisher's robots/Content-Signal policy.
"""

from __future__ import annotations

from typing import Any, Mapping

from .sources import SOURCE_ACCESS

SADD_EVIDENCE = "backend/scratch/phase2b_audit/sadd_live/"
JABAR_CSV = "backend/scratch/phase2b_audit/wjb_kk.csv"
DEMAK_XLS = "backend/scratch/phase2b_audit/demak_kk.xls"

#: Static inventory. ``level``/``granularity`` describe what the *source* offers;
#: observed coverage is filled in from the store when a dataset is published.
SOURCES: dict[str, dict[str, Any]] = {
    "worldpop": {
        "name": "WorldPop Global2 (constrained estimates)",
        "publisher": "WorldPop / University of Southampton",
        "dataset": "fact_population",
        "measure": "people (modelled estimate)",
        "granularity": "desa (ADM4_PCODE) and coarser",
        "coverage": "global; national Indonesia run BLOCKED (oversized desa ID6403120001 Sepatin)",
        "period": "annual",
        "format": "GeoJSON via /v3/batch API",
        "download_status": "API accessible; national publication blocked by size guard",
        "code_system": "ADM4_PCODE (ID + kode wilayah)",
        "url": "https://api.worldpop.org/v3/batch",
        "license": "CC BY 4.0",
        "eligibility": "public API, no authorization",
        "access": SOURCE_ACCESS.get("worldpop", ""),
        "evidence": "docs/PHASE2B_WORLDPOP_AUDIT.md",
    },
    "dukcapil_jabar": {
        "name": "Jumlah Kepala Keluarga per Desa/Kelurahan — Jawa Barat",
        "publisher": "Open Data Jawa Barat / Dukcapil (galura.jabarprov.go.id)",
        "dataset": "fact_households",
        "measure": "households (KEPALA KELUARGA)",
        "granularity": "desa (10-digit BPS kode -> ADM4)",
        "coverage": "27 kabupaten / 627 kecamatan / 5,957 desa in Jawa Barat only",
        "period": "2020, 2022, 2023 (annual; not contiguous)",
        "format": "CSV",
        "download_status": "downloaded (17,871 rows)",
        "code_system": "BPS 10-digit desa code == ADM4_PCODE[2:]",
        "url": (
            "https://galura.jabarprov.go.id/api/bigdata/disdukcapil_2/"
            "od_15919_jumlah_kepala_keluarga_berdasarkan_desakelurahan_v3?download=csv"
        ),
        "resource_id": "5900fbb3-662f-44ce-a501-cc7393dffdd6",
        "license": "Open Data Jawa Barat terms",
        "eligibility": "open data portal; no authorization required",
        "access": "VERIFIED (sub-national)",
        "evidence": JABAR_CSV,
    },
    "dukcapil_demak": {
        "name": "Jumlah KK dan Kepemilikan KK per Desa/Kelurahan — Kab. Demak",
        "publisher": "Dukcapil Kabupaten Demak",
        "dataset": "fact_households",
        "measure": "households (KK)",
        "granularity": "desa within one kecamatan at a time",
        "coverage": "14 kecamatan / 250 desa in Kab. Demak (33.21) only",
        "period": "one reporting period; semester not stated",
        "format": "Excel (SpreadsheetML 2003)",
        "download_status": "downloaded (378,125 KK declared)",
        "code_system": "4-digit suffix, NOT BPS order -> kept unmatched",
        "url": "",
        "license": "public Dukcapil report (no explicit licence text)",
        "eligibility": "no join available; historical/reference only",
        "access": "UNMATCHED (no verified village join)",
        "evidence": DEMAK_XLS,
    },
    "inalogpal_sadd": {
        "name": "SADD kebutuhan (needs) calculator",
        "publisher": "InaLogPal / SADD (Kementerian Sosial RI)",
        "dataset": "fact_needs",
        "measure": "calculator estimate per category (not aid delivered)",
        "granularity": "desa (10-digit kode_wilayah == ADM4_PCODE[2:])",
        "coverage": "any village the operator enters; a baseline is user-supplied",
        "period": "derived per request (horizon 1/7/14/30 days or event)",
        "format": "JSON response body (manual export)",
        "download_status": "evidence saved for one desa (1101022001, Air Minum)",
        "code_system": "kode_wilayah 10-digit == ADM4_PCODE[2:]",
        "url": "https://inalogpal.bnpb.go.id/sadd/",
        "license": "restricted; robots.txt disallows AI crawlers",
        "eligibility": "manual export only; adapter disabled by default",
        "access": SOURCE_ACCESS.get("inalogpal_sadd", ""),
        "evidence": SADD_EVIDENCE,
    },
}


def _published_summary(document: Mapping[str, Any] | None) -> dict[str, Any]:
    if not document:
        return {"published": False}
    rows = document.get("rows", [])
    meta = document.get("meta", {})
    months = sorted({str(r.get("period", "")) for r in rows if r.get("period")})
    sources = sorted({str(r.get("source", "")) for r in rows if r.get("source")})
    unmatched = sum(1 for r in rows if r.get("join_status") == "unmatched")
    return {
        "published": True,
        "batch_id": meta.get("batch_id", ""),
        "rows": len(rows),
        "periods": months,
        "sources": sources,
        "values_unmatched": unmatched,
        "unit": meta.get("provenance", {}).get("unit", ""),
    }


def inventory(store: Any) -> dict[str, Any]:
    """Static source inventory joined with the store's published coverage."""
    families: dict[str, Any] = {}
    by_dataset: dict[str, list[str]] = {}
    for key, spec in SOURCES.items():
        by_dataset.setdefault(spec["dataset"], []).append(key)

    for dataset, keys in sorted(by_dataset.items()):
        published = _published_summary(store.read_published(dataset))
        families[dataset] = {
            "sources": {key: SOURCES[key] for key in keys},
            "published": published,
        }
    report: dict[str, Any] = {"families": families}
    # Observed SADD coverage is reported only when the store holds needs rows;
    # an empty store is reported as zero, never as a national figure.
    report["sadd_coverage"] = sadd_coverage(store)
    return report


def sadd_coverage(store: Any) -> dict[str, Any]:
    """Observed SADD coverage, split into genuine and unaccounted rows.

    A published row counts as **genuine** only when its
    ``source_payload_sha256`` appears in the per-file import ledger with
    ``origin == "genuine"`` and verdict ``accepted``. A row whose digest is in
    the ledger as ``synthetic``/``validation`` — or not in the ledger at all
    (a legacy ``needs`` import that wrote no ledger line) — is **unaccounted**
    and never presented as observed coverage.

    Nothing here infers a national figure: the report lists what the store
    actually holds, plus the registry's own row count so the gap is visible.
    """
    from .inalogpal_sadd import batch as sadd_batch

    document = store.read_published("fact_needs") or {}
    rows = [
        row for row in document.get("rows", []) if row.get("source") == "inalogpal_sadd"
    ]
    ledger = sadd_batch.read_ledger(store)
    genuine_files = {
        str(record["sha256"]): record
        for record in ledger
        if record.get("origin") == sadd_batch.ORIGIN_GENUINE
        and record.get("verdict") == sadd_batch.ACCEPTED
    }

    genuine_villages: set[str] = set()
    unaccounted_villages: set[str] = set()
    for row in rows:
        digest = str(row.get("source_payload_sha256") or "")
        admin_code = str(row.get("admin_code") or row.get("adm4") or "")
        if digest in genuine_files:
            genuine_villages.add(admin_code)
        else:
            unaccounted_villages.add(admin_code)

    def _blocks(selection: set[str]) -> dict[str, Any]:
        subset = [
            r
            for r in rows
            if str(r.get("admin_code") or r.get("adm4") or "") in selection
        ]
        return {
            "villages": sorted(selection),
            "village_count": len(selection),
            "rows": len(subset),
            "items": sorted(
                {str(r.get("item_label") or "") for r in subset if r.get("item_label")}
            ),
            "units": sorted(
                {str(r.get("item_unit") or "") for r in subset if r.get("item_unit")}
            ),
            "granularities": sorted(
                {str(r.get("granularity") or "adm4") for r in subset}
            ),
            "provinces": sorted(
                {str(r.get("provinsi") or "") for r in subset if r.get("provinsi")}
            ),
            "fetched_at_latest": max(
                (str(r.get("fetched_at") or "") for r in subset), default=""
            ),
        }

    return {
        "genuine": _blocks(genuine_villages),
        "unaccounted": _blocks(unaccounted_villages),
        "genuine_source_files": [
            {
                "sha256": digest,
                "filename": record.get("filename", ""),
                "imported_at": record.get("imported_at", ""),
                "batch_id": record.get("batch_id", ""),
                "villages": record.get("villages", []),
                "rows": record.get("rows", 0),
            }
            for digest, record in genuine_files.items()
        ],
        "ledger_entries": len(ledger),
        "registry_villages": len(store.registry) if store.registry is not None else 0,
        "national": False,
        "note": (
            "genuine coverage lists only files imported from operator exports of "
            "the publisher; it is not a national figure"
        ),
    }
