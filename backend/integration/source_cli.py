"""Operator commands for the C5/C6 source adapters.

Offline only: every command reads a file the operator already obtained and
stages rows into the integration store. Nothing here fetches, schedules, or
touches the application::

    python -m integration.source_cli needs \\
        --payload sadd.json --horizon need_7d --fetched-at 2026-11-20T10:00:00+07:00 \\
        --disaster-type Banjir --version SADD-EXPORT-2026-11-20

    python -m integration.source_cli households --jabar-csv wjb_kk.csv \\
        --version DUKCAPIL-JABAR-2023

    python -m integration.source_cli households --demak-xls demak_kk.xls \\
        --period 2024 --version DUKCAPIL-DEMAK-2024

    python -m integration.source_cli coverage
    python -m integration.source_cli export --dataset fact_households --out fh.csv

    python -m integration.source_cli needs-batch \\
        --payload sadd_1101022001.json sadd_1101023001.json \\
        --horizon need_7d --fetched-at 2026-11-20T10:00:00+07:00 --publish

``needs-batch`` accepts several saved exports at once, decides per file
(accepted / duplicate / quarantined / rejected), keeps a byte-exact copy and a
SHA-256 provenance line for each, and publishes one union only when every file
passes unless ``--allow-partial`` says otherwise.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from . import coverage as coverage_mod
from . import export_csv
from . import integrated
from .dukcapil import demak as demak_mod
from .dukcapil import jabar as jabar_mod
from .inalogpal_sadd import export as sadd_mod
from .paths import StorePaths
from .sources import HOUSEHOLDS as HOUSEHOLDS_SPEC
from .sources import IMPACT as IMPACT_SPEC
from .sources import IMPACT_KABUPATEN as IMPACT_KABUPATEN_SPEC
from .sources import NEEDS as NEEDS_SPEC
from .store import IntegrationStore
from .inalogpal_sadd import crosswalk as sadd_crosswalk
from .inalogpal_sadd import batch as sadd_batch
from .inalogpal_sadd.sadd_rows import bound_rows


def _emit(payload: Any) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))


def _make_store(args: argparse.Namespace) -> IntegrationStore:
    return IntegrationStore(StorePaths.at(args.store))


def _resolve_adm4(
    store: IntegrationStore, codes: Sequence[str]
) -> tuple[dict[str, str], dict[str, str], dict[str, "sadd_crosswalk.Link"]]:
    """Translate Kemendagri ``kode_wilayah`` codes through the proven crosswalk.

    Returns ``(identity, refused, links)``: ``identity`` maps a code to the BPS
    ``adm4`` it is proven to be, ``links`` holds the proof itself, and
    ``refused`` maps every other code to the reason. A code is never bound by
    ``"ID" + code``: that string is a *different* village in the BPS registry
    (see :mod:`.inalogpal_sadd.crosswalk`).
    """
    table = sadd_crosswalk.KemendagriCrosswalk.load(store.paths)
    identity: dict[str, str] = {}
    refused: dict[str, str] = {}
    links: dict[str, sadd_crosswalk.Link] = {}
    for code in codes:
        link, reason = table.explain(code)
        if link is None:
            refused[str(code).strip()] = reason
        else:
            identity[str(code).strip()] = link.adm4
            links[str(code).strip()] = link
    return identity, refused, links

def cmd_needs(args: argparse.Namespace) -> int:
    store = _make_store(args)
    try:
        export = sadd_mod.load_file(
            args.payload,
            horizon=args.horizon,
            fetched_at=args.fetched_at,
            disaster_type=args.disaster_type,
            kode_wilayah=args.kode_wilayah or None,
            sheet=args.sheet or None,
            cadence=args.cadence or None,
            include_reported=not args.estimasi_only,
        )
    except (sadd_mod.ExportError, sadd_mod.access.ManualExportRequired, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    # ``load_file`` dispatches on the file's own suffix: a ``.json`` body names
    # its village and ignores --kode-wilayah/--sheet, while an ``.xlsx`` export
    # needs --kode-wilayah (one village) or --sheet alongside it.
    # One binding for every row: crosswalk-proven ``adm4``, the registry
    # hierarchy of that village, and the proof itself in ``identity_evidence``.
    bound = bound_rows(store, export.rows)
    rows = [r for r in bound if r["adm4"]]
    unmatched = [r for r in bound if not r["adm4"]]
    table = sadd_crosswalk.KemendagriCrosswalk.load(store.paths)
    refused = {r["kode_wilayah"]: table.explain(r["kode_wilayah"])[1] for r in unmatched}
    if args.require_registry and unmatched:
        missing = sorted({r["kode_wilayah"] for r in unmatched})
        reasons = {code: refused.get(code, "unproven") for code in missing}
        print(
            f"error: {len(unmatched)} row(s) name village code(s) the Kemendagri "
            "crosswalk cannot prove: "
            + "; ".join(f"{code}: {reason}" for code, reason in list(reasons.items())[:5])
            + (" ..." if len(missing) > 5 else ""),
            file=sys.stderr,
        )
        return 2
    contamination = sadd_batch.contamination_reason(rows)
    if contamination:
        print(f"error: {contamination}", file=sys.stderr)
        return 2
    meta = export.as_meta()
    meta["rows_unmatched"] = len(unmatched)
    meta["unmatched_kode"] = sorted({r["kode_wilayah"] for r in unmatched})
    meta["access_mode"] = "manual_export"
    # Which villages this export actually describes, by the registry's own
    # names, so the published document's metadata carries the same identity as
    # its rows and the CSV/dashboard read back.
    meta["regions"] = sorted({row["adm4"] for row in rows})
    meta["region_identity"] = {
        row["adm4"]: {
            field: row[field]
            for field in ("desa", "kecamatan", "kabupaten", "provinsi")
        }
        for row in rows
    }

    batch = store.stage_rows(
        "fact_needs",
        rows,
        source="inalogpal_sadd",
        provenance={
            "dataset_version": args.version,
            "importer": "integration.source_cli",
            "source_url": "manual export from inalogpal.bnpb.go.id/sadd/",
            "unit": sadd_mod.UNIT,
            # Document-level provenance now agrees with the per-row contract:
            # the full percent-encoded hash of the preserved export, not a
            # label that only claimed the payload was the estimate section.
            "payload_sha256": export.payload_sha256,
            "horizon": args.horizon,
            "fetched_at": args.fetched_at,
            "access_mode": "manual_export",
            "authorization_gate": "E1",
            "note": json.dumps(meta, ensure_ascii=False),
        },
    )
    run = None
    if args.publish:
        result = store.validate_batch(batch, NEEDS_SPEC)
        run = store.publish_union(
            batch,
            NEEDS_SPEC,
            result,
            actor="source_cli",
            allow_conflict_overwrite=args.allow_overwrite,
        )
        if run.status not in ("success", "skipped_duplicate"):
            print(f"error: publication {run.status}: {run.error}", file=sys.stderr)
            _emit({"batch_id": batch.batch_id, "rows": len(rows), "unmatched": len(unmatched), "meta": meta})
            return 1
    _emit({
        "batch_id": batch.batch_id,
        "rows": len(rows),
        "unmatched": len(unmatched),
        "meta": meta,
        "publish": run.status if run is not None else None,
    })
    return 0


def cmd_households(args: argparse.Namespace) -> int:
    """Stage (and optionally publish) Dukcapil KK rows.

    Every branch refuses to guess: a Jabar CSV must map by its 10-digit BPS
    code, a national CSV must be one (year, semester) delivery with the same
    code, and Demak is never published because its 4-digit village suffixes are
    not BPS-ordered. Only the Jabar branch has a publish gate today.
    """
    store = _make_store(args)
    branches = sum(
        1 for value in (args.jabar_csv, args.demak_xls, args.national_csv) if value
    )
    if branches != 1:
        print(
            "error: pass exactly one of --jabar-csv, --demak-xls or --national-csv",
            file=sys.stderr,
        )
        return 2

    unmatched: list[dict] = []
    if args.jabar_csv:
        known = set(store.registry.codes())
        try:
            export = jabar_mod.load_csv(args.jabar_csv, known_adm4=known)
        except (jabar_mod.CsvError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        rows = export.rows
        meta = export.as_meta()
        origin = "jabar_csv"
        unmatched = export.unmatched
    elif args.national_csv:
        from .dukcapil import national as national_mod

        try:
            delivery = national_mod.Delivery(
                year=args.period,
                semester=args.semester,
                path=Path(args.national_csv),
                note=args.note,
            )
            export = national_mod.read_delivery(
                delivery, known_adm4=set(store.registry.codes())
            )
        except (national_mod.NationalIntakeError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        rows = export.rows
        meta = export.as_meta()
        origin = "national_csv"
        unmatched = export.unmatched
    else:
        try:
            export = demak_mod.load_workbook(args.demak_xls, period=args.period)
        except (demak_mod.WorkbookError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        rows = export.rows  # never joined: no adm4 present
        meta = export.as_meta()
        origin = "demak_xls"
        meta["rows_unmatched"] = len(export.unmatched)
        # No verified ADM4 mapping exists for the 4-digit Demak suffixes, so
        # every row fails the adm4 requirement in validation. Say so here
        # instead of letting the operator discover it at publish time.
        meta["publishable"] = False
        meta["note"] = (
            "Demak cannot be published: the workbook's 4-digit village codes are "
            "not BPS-ordered, so no ADM4_PCODE join is verified. Auditor artifacts only."
        )

    batch = store.stage_rows(
        "fact_households",
        rows,
        source="dukcapil",
        provenance={
            "dataset_version": args.version,
            "importer": "integration.source_cli",
            "source_url": meta.get("dataset_url", ""),
            "file_hash": meta.get("file_sha256", ""),
            "unit": "kk",
            "publisher": meta.get("publisher", ""),
            "note": json.dumps(meta, ensure_ascii=False),
            "origin": origin,
        },
    )
    run = None
    result = store.validate_batch(batch, HOUSEHOLDS_SPEC)
    if args.publish:
        run = store.publish_union(
            batch,
            HOUSEHOLDS_SPEC,
            result,
            actor="source_cli",
            allow_conflict_overwrite=args.allow_overwrite,
        )
        if run.status not in ("success", "skipped_duplicate"):
            print(f"error: publication {run.status}: {run.error}", file=sys.stderr)
    elif unmatched:
        # Not published, but the operator still needs the count: an unmatched
        # village was left out of the batch entirely.
        meta["rows_unmatched"] = len(unmatched)
    _emit(
        {
            "batch_id": batch.batch_id,
            "rows": len(rows),
            "origin": origin,
            "validation": result.summary(),
            "publish": run.status if run is not None else None,
            "meta": meta,
        }
    )
    if run is not None and run.status not in ("success", "skipped_duplicate"):
        return 1
    return 0


IMPACT_UNITS = {"affected_households": "kk", "affected_people": "people"}


def impact_rows(
    records: Sequence[dict], *, source: str, geo_level: str = "adm4"
) -> list[dict]:
    """Shape operator-supplied impact observations into impact rows.

    The input is the reporting agency's own record, one object per observation,
    carrying the administrative code at ``geo_level``. Nothing is derived: a
    field the record does not carry stays missing and the row is then rejected
    by validation rather than filled in.
    """
    rows: list[dict] = []
    for record in records:
        measure = str(record.get("measure") or "").strip().lower()
        row = {
            geo_level: record.get(geo_level) or record.get("admin_code"),
            "source": str(record.get("source") or source).strip().lower(),
            "measure_kind": measure,
            "evidence_class": "affected_impact",
            "unit": IMPACT_UNITS.get(measure, ""),
            "value": record.get("value"),
            "disaster_event_id": record.get("disaster_event_id"),
            "reporting_date": record.get("reporting_date"),
            "observation_period": record.get("observation_period"),
            "record_id": record.get("record_id"),
            "source_record_sha256": record.get("source_record_sha256"),
            "source_record_url": record.get("source_record_url", ""),
            "publisher": record.get("publisher", ""),
            "note": record.get("note", ""),
        }
        rows.append(row)
    return rows


def cmd_impact(args: argparse.Namespace) -> int:
    """Stage (and optionally publish) adopted impact records.

    ``--level adm4`` (default) writes per-village ``fact_impact`` rows;
    ``--level adm2`` writes ``fact_impact_kabupaten`` rows, which stay a
    kabupaten aggregate and never reach village consumers.

    Exit codes: 0 staged/published, 1 refused (invalid row or failed
    publication), 2 usage/IO error.
    """
    adm2 = getattr(args, "level", "adm4") == "adm2"
    spec = IMPACT_KABUPATEN_SPEC if adm2 else IMPACT_SPEC

    store = _make_store(args)
    try:
        payload = json.loads(Path(args.payload).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"error: cannot read impact payload: {exc}", file=sys.stderr)
        return 2
    records = payload.get("records") if isinstance(payload, dict) else payload
    if not isinstance(records, list) or not records:
        print("error: impact payload must be a non-empty JSON list of records", file=sys.stderr)
        return 2

    rows = impact_rows(records, source=args.source, geo_level=spec.geo_levels[0])
    batch = store.stage_rows(
        spec.name,
        rows,
        source=args.source,
        provenance={
            "dataset_version": args.version,
            "importer": "integration.source_cli",
            "publisher": args.publisher,
            "source_url": args.source_url,
            "unit": "kk|people",
            "note": json.dumps({"records": len(records)}, ensure_ascii=False),
        },
    )
    result = store.validate_batch(batch, spec)

    # The store spec and the evidence ledger must agree; if the ledger refuses a
    # row the store accepted, the two vocabularies have drifted and nothing is
    # published. Only the village dataset has a ledger; the kabupaten aggregate
    # is a different record class and must never be read as a desa figure.
    ledger_error = ""
    if spec.geo_levels == ("adm4",) and result.valid_rows:
        from .impact import ImpactLedger
        try:
            ImpactLedger.from_rows(result.valid_rows, store.registry)
        except Exception as exc:  # noqa: BLE001 - reported, never swallowed
            ledger_error = str(exc)

    # Publication is authorized only by ``publishable``: no row errors *and* no
    # document-level provenance gap. A staged batch with a rejected row or a
    # missing publisher stays unpublished, so a partial impact document can
    # never claim to be the complete record.
    run = None
    if args.publish and not ledger_error and result.publishable:
        run = store.publish_union(
            batch,
            spec,
            result,
            actor="source_cli",
            allow_conflict_overwrite=args.allow_overwrite,
        )
        if run.status not in ("success", "skipped_duplicate"):
            print(f"error: publication {run.status}: {run.error}", file=sys.stderr)
    elif ledger_error:
        print(f"error: impact ledger refused the batch: {ledger_error}", file=sys.stderr)

    _emit(
        {
            "batch_id": batch.batch_id,
            "records": len(records),
            "validation": result.summary(),
            "ledger_error": ledger_error,
            "publish": run.status if run is not None else None,
        }
    )
    if ledger_error:
        return 1
    if not result.publishable:
        return 1
    if run is not None and run.status not in ("success", "skipped_duplicate"):
        return 1
    return 0


def cmd_needs_batch(args: argparse.Namespace) -> int:
    """Import several saved SADD exports as one verified batch.

    Exit codes: 0 every file accepted (published or clean dry run), 1 any file
    refused/failed or a refused publication, 2 usage/IO error.
    """
    store = _make_store(args)
    try:
        summary = sadd_batch.run_batch(
            store,
            args.payload,
            horizon=args.horizon,
            fetched_at=args.fetched_at,
            disaster_type=args.disaster_type,
            kode_wilayah=args.kode_wilayah or "",
            sheet=args.sheet or "",
            cadence=args.cadence or "",
            include_reported=not args.estimasi_only,
            origin=args.origin,
            publish=args.publish,
            dry_run=args.dry_run,
            allow_overwrite=args.allow_overwrite,
            allow_partial=args.allow_partial,
            require_registry=not args.no_registry,
            allow_reimport=bool(getattr(args, "allow_reimport", False)),
        )
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    _emit(summary)
    return 0 if summary["verdict"] in ("published", "dry_run", "staged") else 1


def cmd_coverage(args: argparse.Namespace) -> int:
    _emit(coverage_mod.inventory(_make_store(args)))
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    store = _make_store(args)
    destination = Path(args.out)
    try:
        if args.join_with:
            stamp = export_csv.export_join(
                store, destination, left=args.dataset, right=args.join_with
            )
        else:
            stamp = export_csv.export_dataset(store, args.dataset, destination)
    except export_csv.ExportError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    _emit(stamp)
    return 0

def _period_args(args: argparse.Namespace) -> dict[str, str | None]:
    return {
        "population_year": args.population_year or None,
        "households_period": args.households_period or None,
    }


def cmd_integrated(args: argparse.Namespace) -> int:
    """Describe the ADM4 join; write the admin view only when --out is given."""
    store = _make_store(args)
    payload = dict(integrated.build_integrated(store, **_period_args(args)).report)
    payload["records_written"] = 0
    if args.out:
        stamp = integrated.export_integrated(store, Path(args.out), **_period_args(args))["admin"]
        payload["export"] = stamp
        payload["records_written"] = stamp["rows"]
    _emit(payload)
    return 0


def cmd_quality(args: argparse.Namespace) -> int:
    _emit(integrated.quality_report(_make_store(args), **_period_args(args)))
    return 0


def cmd_export_integrated(args: argparse.Namespace) -> int:
    stamps = integrated.export_integrated(
        _make_store(args),
        Path(args.out),
        needs_destination=args.needs_out or None,
        **_period_args(args),
    )
    _emit(stamps)
    return 0



def _add_period_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--population-year",
        default="",
        help="WorldPop reference year when a village has several (else excluded)",
    )
    parser.add_argument(
        "--households-period",
        default="",
        help="Dukcapil reference period when a village has several (else excluded)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m integration.source_cli", description=__doc__)
    parser.add_argument("--store", default=None, help="integration store root")
    sub = parser.add_subparsers(dest="command", required=True)

    p_needs = sub.add_parser("needs", help="stage SADD calculator rows (manual export)")
    p_needs.add_argument(
        "--payload",
        required=True,
        help="operator-saved SADD export: a .json get-data body or an .xlsx Export Excel file",
    )
    p_needs.add_argument("--horizon", required=True, choices=sadd_mod.HORIZONS)
    p_needs.add_argument("--fetched-at", required=True)
    p_needs.add_argument("--disaster-type", default="unspecified")
    p_needs.add_argument(
        "--kode-wilayah",
        default="",
        help="10-digit BPS village code; required for .xlsx, whose sheet name is a label, not a code",
    )
    p_needs.add_argument("--sheet", default="", help="worksheet to read from an .xlsx export")
    p_needs.add_argument(
        "--cadence",
        default="",
        choices=["", "daily", "event"],
        help="SADD run cadence; only needed when the workbook cannot reveal it",
    )
    p_needs.add_argument(
        "--estimasi-only",
        action="store_true",
        help="skip the Data Real (bencana) table and import the estimate table only",
    )
    p_needs.add_argument(
        "--require-registry",
        action="store_true",
        help="refuse the whole import if any row's village code is unknown to the registry",
    )
    p_needs.add_argument(
        "--publish",
        action="store_true",
        help="validate and publish the staged batch as a union immediately (default: stage only)",
    )
    p_needs.add_argument(
        "--allow-overwrite",
        action="store_true",
        help="with --publish, overwrite a same-key row whose value changed under the same release",
    )
    p_needs.add_argument("--version", default="")

    p_batch = sub.add_parser(
        "needs-batch",
        help="import several saved SADD exports with per-file provenance",
    )
    p_batch.add_argument(
        "--payload",
        required=True,
        nargs="+",
        help="two or more saved exports (a .json get-data body or one operator-mapped .xlsx)",
    )
    p_batch.add_argument("--horizon", required=True, choices=sadd_mod.HORIZONS)
    p_batch.add_argument("--fetched-at", required=True)
    p_batch.add_argument("--disaster-type", default="unspecified")
    p_batch.add_argument(
        "--kode-wilayah",
        default="",
        help="10-digit code for a single .xlsx export; JSON files name their own village",
    )
    p_batch.add_argument("--sheet", default="", help="worksheet to read from an .xlsx export")
    p_batch.add_argument(
        "--cadence", default="", choices=["", "daily", "event"], help="SADD run cadence"
    )
    p_batch.add_argument(
        "--estimasi-only",
        action="store_true",
        help="skip the Data Real (bencana) table and import the estimate table only",
    )
    p_batch.add_argument(
        "--origin",
        default=sadd_batch.ORIGIN_GENUINE,
        choices=[
            sadd_batch.ORIGIN_GENUINE,
            sadd_batch.ORIGIN_SYNTHETIC,
            sadd_batch.ORIGIN_VALIDATION,
        ],
        help="provenance of these files; only 'genuine' counts as observed coverage",
    )
    p_batch.add_argument(
        "--publish",
        action="store_true",
        help="validate and publish the accepted files as one union (default: stage only)",
    )
    p_batch.add_argument(
        "--dry-run",
        action="store_true",
        help="report per-file verdicts and digests without writing anything",
    )
    p_batch.add_argument(
        "--allow-overwrite",
        action="store_true",
        help="with --publish, allow a same-key row whose value changed to replace the published one",
    )
    p_batch.add_argument(
        "--allow-partial",
        action="store_true",
        help="publish the accepted files even when another file is refused (batch marked partial)",
    )
    p_batch.add_argument(
        "--no-registry",
        action="store_true",
        help="do not refuse a file whose rows name a village the registry does not hold",
    )
    p_batch.add_argument(
        "--allow-reimport",
        action="store_true",
        help=(
            "re-derive rows from bytes the ledger already accepted (e.g. after "
            "an adm4 correction); adds a fresh ledger line, never rewrites history"
        ),
    )

    p_hh = sub.add_parser("households", help="stage Dukcapil KK rows")
    p_hh.add_argument("--jabar-csv", default="")
    p_hh.add_argument("--demak-xls", default="")
    p_hh.add_argument(
        "--national-csv",
        default="",
        help="authorized national per-desa CSV for one (year, semester) delivery",
    )
    p_hh.add_argument(
        "--period", default="", help="publication year; required for --demak-xls / --national-csv"
    )
    p_hh.add_argument(
        "--semester", default="", help="S1 or S2; required for --national-csv"
    )
    p_hh.add_argument("--note", default="", help="delivery note recorded with a national intake")
    p_hh.add_argument("--version", default="")
    p_hh.add_argument(
        "--publish",
        action="store_true",
        help="validate and publish the staged batch as a union immediately (default: stage only)",
    )
    p_hh.add_argument(
        "--allow-overwrite",
        action="store_true",
        help="with --publish, avoid refusing a same-key row whose value changed",
    )

    p_imp = sub.add_parser("impact", help="stage adopted per-village impact records")
    p_imp.add_argument(
        "--payload",
        required=True,
        help="JSON list (or {'records': [...]}) of per-village impact observations",
    )
    p_imp.add_argument(
        "--source",
        required=True,
        choices=["bnpb_dibi", "field_survey", "verified_record"],
        help="reporting source token; must be the evidence vocabulary's, not free text",
    )
    p_imp.add_argument(
        "--level",
        default="adm4",
        choices=["adm4", "adm2"],
        help=(
            "geographic level of the records: adm4 -> fact_impact (per desa), "
            "adm2 -> fact_impact_kabupaten (kabupaten aggregate, never split)"
        ),
    )
    p_imp.add_argument("--publisher", default="", help="publishing agency recorded in provenance")
    p_imp.add_argument("--source-url", default="", help="HTTPS URL of the published record set")
    p_imp.add_argument("--version", default="")
    p_imp.add_argument(
        "--publish",
        action="store_true",
        help="validate and publish the staged batch as a union immediately (default: stage only)",
    )
    p_imp.add_argument(
        "--allow-overwrite",
        action="store_true",
        help="with --publish, avoid refusing a same-key row whose value changed",
    )

    sub.add_parser("coverage", help="show source coverage inventory")

    p_exp = sub.add_parser("export", help="write a published dataset to CSV")
    p_exp.add_argument("--dataset", required=True)
    p_exp.add_argument("--out", required=True)
    p_exp.add_argument("--join-with", default="", help="inner-join with another dataset on admin_code")

    p_q = sub.add_parser("quality", help="data-quality + join feasibility report")
    _add_period_flags(p_q)

    p_int = sub.add_parser("integrated", help="describe the ADM4 join (write with --out)")
    p_int.add_argument("--out", default="", help="write the admin-code view CSV here")
    _add_period_flags(p_int)

    p_intx = sub.add_parser("export-integrated", help="write derived integrated CSV views")
    p_intx.add_argument("--out", required=True, help="admin-code view CSV path")
    p_intx.add_argument("--needs-out", default="", help="optional needs view CSV path")
    _add_period_flags(p_intx)

    return parser


COMMANDS = {
    "needs": cmd_needs,
    "needs-batch": cmd_needs_batch,
    "impact": cmd_impact,
    "households": cmd_households,
    "coverage": cmd_coverage,
    "export": cmd_export,
    "quality": cmd_quality,
    "integrated": cmd_integrated,
    "export-integrated": cmd_export_integrated,
}


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return COMMANDS[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
