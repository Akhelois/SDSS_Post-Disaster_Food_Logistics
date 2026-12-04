"""Multi-file import of operator-saved SADD exports, with per-file provenance.

One invocation may hand the store several independent exports — one village, one
horizon, one acquisition each. This module decides, per file, whether that file
may contribute rows at all, and only then stages the accepted rows into a
single batch and publishes one union.

Per-file outcomes (:class:`FileCandidate.status`):

``accepted``     parsed, registry-known, row-valid; its rows enter the batch
``duplicate``    the exact bytes were already imported (ledger hit) or the same
                 file was passed twice; skipped, never silently forgotten
``quarantined``  identity is not provable — an empty/ambiguous/unknown
                 ``kode_wilayah``, or an Excel workbook with no operator-given
                 village code. A village name is *never* used to guess a code.
``rejected``     the file cannot be interpreted (parse error, unusable bytes)
``conflict``     a row collides with a published key under the same release and
                 geometry but with a different value

Evidence kept for every file that reaches the identity gate, regardless of its
verdict, so a refused export can be re-examined later:

* ``originals/<batch>/<file>`` or ``quarantine/<batch>/<file>`` — the exact bytes
* ``audit/sadd_imports.jsonl`` — ``sha256``, original filename, ``imported_at``,
  ``origin``, horizon, villages, rows, verdict, ``batch_id``
* ``imports/<batch>/summary.json`` — the whole batch report

Publication is all-or-nothing by default: one refused file means nothing is
published and the caller gets a non-zero exit. ``allow_partial`` publishes the
accepted files but the summary still reports the batch as ``partial``.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .. import audit as audit_mod
from .. import validation as validation_mod
from ..paths import iso_now
from ..sources import NEEDS as NEEDS_SPEC
from ..store import IntegrationStore
from . import access, export as export_mod
from .crosswalk import (
    PROVEN_PROVINCE,
    VERIFIED,
    KemendagriCrosswalk,
    normalize_name,
)
from .sadd_rows import bound_rows

DATASET = "fact_needs"
SOURCE = export_mod.SOURCE

ACCEPTED = "accepted"
DUPLICATE = "duplicate"
QUARANTINED = "quarantined"
REJECTED = "rejected"
CONFLICT = "conflict"

#: Identity verdicts that quarantine a whole file.
UNKNOWN_VILLAGE = "unknown_village"
AMBIGUOUS_IDENTITY = "ambiguous_identity"
UNMAPPED_EXCEL = "unmapped_excel"
MULTI_VILLAGE_FILE = "multi_village_file"
#: The Kemendagri code is proven by the crosswalk, but the registry does not
#: hold the BPS village it points at: data problem, not a lost code.
UNREGISTERED_VILLAGE = "unregistered_village"

#: ``identity_status`` of a row that carries the crosswalk proof.
IDENTITY_VERIFIED = "verified"
IDENTITY_LEGACY = "legacy_unverified"

#: Where an export came from. Only ``genuine`` counts as observed coverage.
ORIGIN_GENUINE = "genuine"
ORIGIN_SYNTHETIC = "synthetic"
ORIGIN_VALIDATION = "validation"


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# ledger
# ---------------------------------------------------------------------------
def read_ledger(store: IntegrationStore) -> list[dict[str, Any]]:
    """Every per-file import record, oldest first. Missing ledger means empty."""
    path = store.paths.sadd_ledger
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def _append_ledger(store: IntegrationStore, record: Mapping[str, Any]) -> None:
    path = store.paths.sadd_ledger
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")


def imported_digests(store: IntegrationStore) -> dict[str, dict[str, Any]]:
    """digest -> the ledger record that first imported it."""
    first: dict[str, dict[str, Any]] = {}
    for record in read_ledger(store):
        digest = str(record.get("sha256", ""))
        if digest and digest not in first:
            first[digest] = record
    return first


# ---------------------------------------------------------------------------
# per-file verdict
# ---------------------------------------------------------------------------
@dataclass
class FileCandidate:
    """One input file and everything the batch decided about it."""

    path: str
    original_name: str
    digest: str = ""
    source_format: str = ""
    status: str = ""
    reason: str = ""
    kode_wilayah: str = ""
    sheet: str = ""
    horizon: str = ""
    villages: list[str] = field(default_factory=list)
    #: Kemendagri kode -> BPS adm4 for this file, proven by the crosswalk.
    identity: dict[str, str] = field(default_factory=dict)
    identity_status: str = IDENTITY_LEGACY
    rows_parsed: int = 0
    rows_accepted: int = 0
    rows_unmatched: int = 0
    row_errors: list[str] = field(default_factory=list)
    payload_unit: str = ""
    archived: str = ""
    #: Admin level each declared ``kode_wilayah`` names (2/4/7/10 digits ->
    #: ``provinsi``/``kabupaten``/``kecamatan``/``desa``). Recorded so a reader
    #: can tell a village file from a coarser one; never used to bind rows.
    levels: list[str] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list, repr=False)

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("rows", None)
        return data


def predict_villages(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    """The distinct 10-digit village codes a parsed file names, in order."""
    seen: list[str] = []
    for row in rows:
        code = str(row.get("kode_wilayah") or "").strip()
        if code and code not in seen:
            seen.append(code)
    return seen


#: ``kode_wilayah`` digit count -> admin level it names, longest first.
_LEVEL_BY_DIGITS: tuple[tuple[int, str], ...] = (
    (10, "desa"),
    (7, "kecamatan"),
    (4, "kabupaten"),
    (2, "provinsi"),
)


def _declared_levels(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    """The admin levels the file's codes actually name, most specific first."""
    seen: list[str] = []
    for code in predict_villages(rows):
        for digits, level in _LEVEL_BY_DIGITS:
            if len(code) == digits and level not in seen:
                seen.append(level)
                break
    return seen


def identity_check(
    store: IntegrationStore,
    *,
    path: Path,
    rows: Sequence[Mapping[str, Any]],
    kode_wilayah: str = "",
    crosswalk: KemendagriCrosswalk | None = None,
) -> tuple[str, str, dict[str, str]]:
    """Decide whether a file's identity is provable, and how.

    Returns ``(status, reason, identity)`` where ``status`` is ``""`` when the
    file passes and ``identity`` is the ``{kode_wilayah: admin_code}`` map that
    proves it (empty when refused). A village code maps to its ``adm4``; a
    coarser code maps to the matching ``adm1``/``adm2``/``adm3``.

    A SADD ``kode_wilayah`` is a **Kemendagri** code; the registry holds **BPS**
    codes. The two agree only on the province segment, so a code that happens to
    be present in the registry as ``"ID" + kode_wilayah`` may name a different
    place below it. A file passes only when every code resolves to a ``VERIFIED``
    crosswalk link (village or coarse); anything else is quarantined with the
    crosswalk's own reason.
    """
    suffix = Path(path).suffix.lower()
    if suffix in (".xlsx", ".xlsm", ".xls") and not kode_wilayah:
        return UNMAPPED_EXCEL, (
            "the Excel export carries no kode_wilayah; pass --kode-wilayah "
            "(one village per workbook run)"
        ), {}
    codes = predict_villages(rows)
    if not codes:
        supplied = str(kode_wilayah).strip()
        if not supplied:
            return AMBIGUOUS_IDENTITY, "no region code in the file and none supplied", {}
        return AMBIGUOUS_IDENTITY, (
            "no region code in the file; an operator-supplied code alone cannot "
            "prove which region these figures describe"
        ), {}
    if len(codes) > 1:
        noun = "villages" if all(len(code) == 10 for code in codes) else "regions"
        return MULTI_VILLAGE_FILE, (
            f"file names {len(codes)} {noun} ({', '.join(codes[:5])}); "
            "split it so each file has one identity"
        ), {}

    table = crosswalk if crosswalk is not None else KemendagriCrosswalk.load(store.paths)
    identity: dict[str, str] = {}
    for code in codes:
        link, reason = table.explain(code)
        if link is not None:
            if not store.registry.contains(link.adm4):
                return UNREGISTERED_VILLAGE, (
                    f"village code {code} is proven to be {link.desa} "
                    f"({link.kecamatan}, {link.kabupaten}) = {link.adm4}, but the "
                    "boundary registry does not hold that BPS village"
                ), {}
            identity[code] = link.adm4
            continue
        region = table.resolve_region(code)
        if region is None:
            return AMBIGUOUS_IDENTITY, reason, {}
        identity[code] = region.admin_code
    return "", "", identity

def _relabel(
    store: IntegrationStore,
    rows: Sequence[Mapping[str, Any]],
    crosswalk: KemendagriCrosswalk,
) -> list[dict]:
    """Bind every row to the BPS village the crosswalk proved, and name it.

    The parser stamps ``adm4 = "ID" + kode_wilayah`` (:func:`export.parse_export`),
    which for a Kemendagri code names an unrelated BPS village. That guess is
    discarded here in favour of the shared binding, so this importer, the ingest
    layer and the CLI can never label the same row differently.
    """
    return bound_rows(store, rows, crosswalk)


def contamination_reason(rows: Sequence[Mapping[str, Any]]) -> str:
    """Detect a file whose item blocks describe more than one population.

    Every item of one village is estimated from the **same** affected
    population, so each block's ``baseline`` vector — the demographic profile
    the estimator was driven with — must be identical across the file. Two
    distinct vectors mean the export merged another village's block (a
    cross-village leak) and the whole file is unprovable. A file with zero or
    one vector is consistent by construction.
    """
    directly: dict[tuple, dict] = {}
    for row in rows:
        subgroup = str(row.get("subgroup_code") or "").strip()
        if not subgroup:
            continue
        key = (str(row.get("section") or ""), str(row.get("category_code") or ""), subgroup)
        baseline = row.get("baseline")
        if key in directly and directly[key] != _num(baseline):
            return _contaminated(key, directly[key], _num(baseline))
        directly.setdefault(key, _num(baseline))

    profiles: dict[str, dict[str, Any]] = {}
    for row in rows:
        item = (str(row.get("section") or ""), str(row.get("category_code") or ""))
        subgroup = str(row.get("subgroup_code") or "").strip()
        if not subgroup:
            continue
        profiles.setdefault(str(item), {})[subgroup] = _num(row.get("baseline"))
    distinct = {tuple(sorted(p.items())) for p in profiles.values()}
    if len(distinct) > 1:
        first = sorted(profiles)[0]
        other = next(key for key in sorted(profiles) if profiles[key] != profiles[first])
        return (
            f"item blocks disagree on the affected-population baseline "
            f"({profiles[first]} for {first} vs {profiles[other]} for {other}); "
            "the file mixes more than one village — quarantine and re-export "
            "each village separately"
        )
    return ""


def _contaminated(key: tuple[str, ...], first: Any, second: Any) -> str:
    return (
        f"the same item subgroup carries two different baselines ({first} vs "
        f"{second}) at {key[0]}/{key[1]}/{key[2]}; the file merges rows from "
        "more than one village — quarantine it"
    )


def _num(value: Any) -> Any:
    """Compare ``765`` and ``765.0`` as equal without coercing strings to 0."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return value


def _archive(source: Path, destination_dir: Path, digest: str) -> str:
    """Preserve the exact bytes under ``destination_dir``; return the path used."""
    destination_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(source).name or f"{digest[:12]}.export"
    destination = destination_dir / f"{digest[:12]}_{safe_name}"
    if destination.exists():
        return str(destination)
    shutil.copyfile(source, destination)
    written = file_sha256(destination)
    if written != digest:
        destination.unlink(missing_ok=True)
        raise ValueError(
            f"archived copy of {source} does not match sha256 {digest[:12]}"
        )
    return str(destination)


def run_batch(
    store: IntegrationStore,
    payloads: Sequence[str | Path],
    *,
    horizon: str,
    fetched_at: str,
    disaster_type: str = "unspecified",
    kode_wilayah: str = "",
    sheet: str = "",
    cadence: str = "",
    include_reported: bool = True,
    origin: str = ORIGIN_GENUINE,
    publish: bool = False,
    dry_run: bool = False,
    allow_overwrite: bool = False,
    allow_partial: bool = False,
    require_registry: bool = True,
    allow_reimport: bool = False,
) -> dict[str, Any]:
    """Read, classify and (optionally) publish a set of saved SADD exports.

    ``allow_reimport`` bypasses the ledger's first-seen-byte duplicate rule so an
    operator can re-derive rows whose stored identity was later corrected (e.g.
    a wrong ``adm4`` from a superseded import path). It never rewrites ledger
    history: the re-imported bytes get a fresh batch id and their own ledger
    line, leaving the original accepted record as audit evidence.
    """
    if origin not in (ORIGIN_GENUINE, ORIGIN_SYNTHETIC, ORIGIN_VALIDATION):
        raise ValueError(f"unknown origin {origin!r}")
    if horizon not in export_mod.HORIZONS:
        raise ValueError(f"unknown horizon {horizon!r}")
    if len(payloads) > 1 and kode_wilayah and any(
        Path(p).suffix.lower() in (".xlsx", ".xlsm", ".xls") for p in payloads
    ):
        raise ValueError(
            "--kode-wilayah maps one village to one workbook; pass one .xlsx at a time"
        )

    batch_id = audit_mod.new_batch_id("sadd-")
    imported_at = iso_now()
    seen = imported_digests(store)
    # The only legal translation from a Kemendagri ``kode_wilayah`` to a BPS
    # ``adm4``. Absent cache -> empty crosswalk -> every file quarantines.
    crosswalk = KemendagriCrosswalk.load(store.paths)
    in_batch: dict[str, str] = {}
    candidates: list[FileCandidate] = []

    for raw in payloads:
        path = Path(raw)
        candidate = FileCandidate(
            path=str(path),
            original_name=path.name,
            kode_wilayah=str(kode_wilayah).strip(),
            sheet=sheet,
            horizon=horizon,
        )
        candidates.append(candidate)
        try:
            access.require_manual_export(path)
            candidate.digest = file_sha256(path)
        except access.ManualExportRequired as exc:
            candidate.status, candidate.reason = REJECTED, str(exc)
            continue
        except OSError as exc:
            candidate.status, candidate.reason = REJECTED, f"cannot read file: {exc}"
            continue

        if candidate.digest in in_batch:
            candidate.status = DUPLICATE
            candidate.reason = (
                f"same bytes as {in_batch[candidate.digest]} in this batch"
            )
            continue
        in_batch[candidate.digest] = candidate.original_name
        previous = seen.get(candidate.digest)
        if previous is not None and not allow_reimport:
            candidate.status = DUPLICATE
            candidate.reason = (
                f"already imported as batch {previous.get('batch_id', '?')} "
                f"at {previous.get('imported_at', '?')}"
            )
            continue

        # The workbook names its region only in the sheet label; without an
        # operator-given code there is nothing to prove identity with, so a
        # workbook that cannot even be parsed still quarantines on identity.
        if (
            path.suffix.lower() in (".xlsx", ".xlsm", ".xls")
            and not candidate.kode_wilayah
        ):
            candidate.status = QUARANTINED
            candidate.reason = (
                "the Excel export carries no kode_wilayah; pass --kode-wilayah "
                "(one village per workbook run)"
            )
            continue

        try:
            parsed = export_mod.load_file(
                path,
                horizon=horizon,
                fetched_at=fetched_at,
                disaster_type=disaster_type,
                kode_wilayah=candidate.kode_wilayah or None,
                sheet=sheet or None,
                cadence=cadence or None,
                include_reported=include_reported,
            )
        except (export_mod.ExportError, OSError, ValueError) as exc:
            candidate.status, candidate.reason = REJECTED, str(exc)
            continue

        candidate.source_format = parsed.source_format
        candidate.payload_unit = parsed.payload_unit
        candidate.rows_parsed = len(parsed.rows)
        candidate.levels = _declared_levels(parsed.rows)
        status, reason, identity = identity_check(
            store,
            path=path,
            rows=parsed.rows,
            kode_wilayah=candidate.kode_wilayah,
            crosswalk=crosswalk,
        )
        if status:
            candidate.status, candidate.reason = QUARANTINED, reason
            candidate.villages = predict_villages(parsed.rows)
            continue

        candidate.identity = identity
        candidate.villages = sorted(identity)
        # A file that names a province/kabupaten/kecamatan code is a real
        # coarser observation: the crosswalk has already proven it against the
        # ancestor it names, so it becomes a coarse row bound to that level. It
        # is never promoted to a village and never back-filled into one.
        named = {str(r.get("kode_wilayah") or "").strip() for r in parsed.rows}
        if any(code and code not in identity for code in named):
            coarser = sorted(code for code in named if code and code not in identity)
            candidate.status = QUARANTINED
            candidate.reason = (
                f"file names unprovable code(s) {coarser[:5]}; no crosswalk link "
                "binds them to a code at that level"
            )
            candidate.villages = sorted(identity)
            continue
        rows = _relabel(store, parsed.rows, crosswalk)
        kept = [
            r
            for r in rows
            if str(r.get("adm4") or r.get("adm3") or r.get("adm2") or r.get("adm1"))
        ]
        candidate.rows_unmatched = len(rows) - len(kept)
        if require_registry and candidate.rows_unmatched:
            candidate.status = QUARANTINED
            candidate.reason = (
                f"{candidate.rows_unmatched} row(s) name a region the crosswalk "
                "does not prove"
            )
            continue
        candidate.identity_status = IDENTITY_VERIFIED
        contamination = contamination_reason(kept)
        if contamination:
            candidate.status, candidate.reason = QUARANTINED, contamination
            continue

        result = validation_mod.validate_rows(
            DATASET,
            kept,
            spec=NEEDS_SPEC,
            registry=store.registry,
            published_index={},
            expected_source=SOURCE,
        )
        if result.errors:
            candidate.status = REJECTED
            candidate.reason = f"{len(result.errors)} row error(s)"
            candidate.row_errors = [
                f"row {e.row_index}: {e.field}: {e.message}" for e in result.errors[:20]
            ]
            continue

        candidate.status = ACCEPTED
        candidate.rows = result.valid_rows
        candidate.rows_accepted = len(result.valid_rows)

    accepted = [c for c in candidates if c.status == ACCEPTED]
    refused = [c for c in candidates if c.status in (REJECTED, QUARANTINED)]
    duplicates = [c for c in candidates if c.status == DUPLICATE]

    summary: dict[str, Any] = {
        "batch_id": batch_id,
        "dataset": DATASET,
        "source": SOURCE,
        "origin": origin,
        "horizon": horizon,
        "fetched_at": fetched_at,
        "disaster_type": disaster_type,
        "cadence": cadence,
        "imported_at": imported_at,
        "dry_run": dry_run,
        "publish_requested": publish,
        "counts": {
            "files": len(candidates),
            "accepted": len(accepted),
            "duplicate": len(duplicates),
            "quarantined": sum(1 for c in candidates if c.status == QUARANTINED),
            "rejected": sum(1 for c in candidates if c.status == REJECTED),
            "rows_accepted": sum(c.rows_accepted for c in accepted),
        },
        "files": [c.as_dict() for c in candidates],
        "villages": sorted({code for c in accepted for code in c.villages}),
        "verdict": "",
        "published": None,
        "summary_path": "",
    }

    if dry_run:
        # A dry run reports the verdicts and digests it computed and writes
        # nothing: no archive copy, no ledger line, no summary, no staging.
        if refused and not allow_partial:
            summary["verdict"] = "refused"
            summary["reason"] = (
                f"{len(refused)} of {len(candidates)} file(s) refused; "
                "run with --allow-partial to import only the accepted files"
            )
        elif not accepted:
            summary["verdict"] = "failed" if refused else "skipped"
            summary["reason"] = (
                "no file was accepted" if refused else "every file was already imported"
            )
        else:
            summary["verdict"] = "dry_run"
        return summary

    if refused and not allow_partial:
        # Strict default: identity or parse failure in one file blocks the
        # whole batch. Nothing is staged, nothing is published.
        summary["verdict"] = "refused"
        summary["reason"] = (
            f"{len(refused)} of {len(candidates)} file(s) refused; "
            "run with --allow-partial to import only the accepted files"
        )
        _record_files(store, batch_id, candidates, imported_at, origin, horizon,
                      fetched_at, disaster_type, quarantine=True)
        _write_summary(store, summary)
        return summary

    if not accepted:
        summary["verdict"] = "failed" if refused else "skipped"
        summary["reason"] = (
            "no file was accepted" if refused else "every file was already imported"
        )
        _record_files(store, batch_id, candidates, imported_at, origin, horizon,
                      fetched_at, disaster_type, quarantine=True)
        _write_summary(store, summary)
        return summary

    _record_files(store, batch_id, candidates, imported_at, origin, horizon,
                  fetched_at, disaster_type, quarantine=False)

    rows: list[dict] = [row for c in accepted for row in c.rows]
    meta_regions = sorted({row["admin_code"] for row in rows})
    batch = store.stage_rows(
        DATASET,
        rows,
        source=SOURCE,
        batch_id=batch_id,
        provenance={
            "dataset_version": f"SADD-BATCH-{imported_at}",
            "importer": "integration.inalogpal_sadd.batch",
            "source_url": "manual export from inalogpal.bnpb.go.id/sadd/",
            "unit": export_mod.UNIT,
            "payload_sha256": _batch_digest(accepted),
            "fetched_at": fetched_at,
            "access_mode": "manual_export",
            "authorization_gate": "E1",
            "origin": origin,
            "files": [
                {
                    "sha256": c.digest,
                    "filename": c.original_name,
                    "rows": c.rows_accepted,
                    "villages": c.villages,
                    "levels": c.levels,
                }
                for c in accepted
            ],
            "regions": meta_regions,
            "levels": sorted({lv for c in accepted for lv in c.levels}),
            "note": json.dumps(
                {
                    "batch_id": batch_id,
                    "files": len(accepted),
                    "origin": origin,
                    "reimport": bool(allow_reimport),
                },
                ensure_ascii=False,
            ),
        },
    )

    if not publish:
        summary["verdict"] = "staged" if not refused else "partial_staged"
        summary["staged"] = {
            "batch_id": batch.batch_id,
            "rows": len(rows),
            "regions": meta_regions,
        }
        _write_summary(store, summary)
        return summary

    result = store.validate_batch(batch, NEEDS_SPEC)
    run = store.publish_union(
        batch,
        NEEDS_SPEC,
        result,
        actor="sadd_batch",
        allow_partial=allow_partial,
        allow_conflict_overwrite=allow_overwrite,
    )
    summary["published"] = {
        "status": run.status,
        "error": run.error,
        "rows_read": result.rows_read,
        "rows_valid": result.rows_valid,
        "rows_rejected": result.rows_rejected,
        "errors": [e.as_dict() for e in result.errors[:20]],
        "provenance_errors": result.provenance_errors,
        "regions": meta_regions,
    }
    if run.status in ("success", "skipped_duplicate"):
        summary["verdict"] = "partial_published" if refused else "published"
    elif run.status == "rejected" and "conflict" in (run.error or ""):
        summary["verdict"] = "conflict"
    else:
        summary["verdict"] = "failed"
    _write_summary(store, summary)
    return summary


def _batch_digest(accepted: Sequence[FileCandidate]) -> str:
    """One digest covering exactly the accepted files, order-independent."""
    digests = sorted(c.digest for c in accepted)
    return hashlib.sha256("\n".join(digests).encode("utf-8")).hexdigest()


def _record_files(
    store: IntegrationStore,
    batch_id: str,
    candidates: Sequence[FileCandidate],
    imported_at: str,
    origin: str,
    horizon: str,
    fetched_at: str,
    disaster_type: str,
    *,
    quarantine: bool,
) -> None:
    """Archive bytes and append one ledger line per file that carries a digest."""
    for candidate in candidates:
        if not candidate.digest:
            continue
        if quarantine and candidate.status in (REJECTED, QUARANTINED):
            target = store.paths.quarantine_dir(batch_id)
        else:
            target = store.paths.original_dir(batch_id)
        archived = _archive(Path(candidate.path), target, candidate.digest)
        candidate.archived = archived
        _append_ledger(
            store,
            {
                "batch_id": batch_id,
                "sha256": candidate.digest,
                "filename": candidate.original_name,
                "imported_at": imported_at,
                "origin": origin if candidate.status == ACCEPTED else origin + "_" + candidate.status,
                "verdict": candidate.status,
                "reason": candidate.reason,
                "horizon": horizon,
                "fetched_at": fetched_at,
                "disaster_type": disaster_type,
                "format": candidate.source_format,
                "kode_wilayah": candidate.kode_wilayah,
                "villages": candidate.villages,
                "levels": candidate.levels,
                "rows": candidate.rows_accepted,
                "rows_parsed": candidate.rows_parsed,
                "archived": archived,
            },
        )


def _write_summary(store: IntegrationStore, summary: Mapping[str, Any]) -> None:
    directory = store.paths.import_dir(summary["batch_id"])
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "summary.json"
    path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )
    summary["summary_path"] = str(path)  # type: ignore[index]
