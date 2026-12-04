"""National Dukcapil household (KK) ingestion interface.

The two adapters in :mod:`integration.dukcapil.jabar` and
:mod:`integration.dukcapil.demak` read *one* province / *one* kabupaten. A
national run needs the Dukcapil-Dukcapil aggregate publications (Semester 1 and
Semester 2 per publication year, one row per desa/kelurahan with a 10-digit
BPS-style code), and **that dataset is behind an authorization gate**: there is
no public, complete, per-desa national publication that this project may
harvest automatically.

This module therefore implements the ingestion *contract* and nothing else:

* :func:`plan` / :func:`ingest` accept operator-supplied files, one per
  (publication year, semester) delivery, and write ``fact_households`` batches;
* :func:`national_status` reports the exact external dependency that is still
  missing, and which deliveries have actually been published;
* no network call, no scraping, no synthesis. If a delivery is absent it stays
  absent, and the affected provinces stay absent in the join.

``national_csv`` shipments are parsed by the same
rules as the Jawa Barat CSV (10-digit BPS code, ``KK`` unit, integer value,
missing cell = missing value) because that is the only observed national-shaped
publication layout. A shipment whose columns do not match raises
:class:`NationalIntakeError` instead of guessing.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence
from urllib.parse import urlparse

from . import columns

NATIONAL_AUTHORIZATION_GATE = "E4"
NATIONAL_PUBLISHER = "Dukcapil (Direktorat Jenderal Kependudukan dan Pencatatan Sipil)"
NATIONAL_DEPENDENCY = (
    "Dukcapil aggregate publication: one row per desa/kelurahan with the "
    "10-digit BPS code, the KK count and the official publication semester "
    "(S1/S2) for each year — access requires a signed data-sharing request "
    "(gate E4); no complete public per-desa national file exists"
)

#: Columns a national shipment must carry. Same vocabulary as the Jawa Barat
#: publication, plus the semester label the national release adds.
REQUIRED_COLUMNS: tuple[str, ...] = (
    "bps_kode_desa_kelurahan",
    "jumlah_kepala_keluarga",
    "satuan",
    "tahun",
    "semester",
)

SEMESTERS: tuple[str, ...] = ("S1", "S2")

SOURCE = columns.SOURCE
UNIT = columns.UNIT


class NationalIntakeError(ValueError):
    """A national shipment cannot be read without guessing."""


@dataclass(frozen=True)
class Delivery:
    """One authorized file: one publication year x one semester."""

    year: str
    semester: str
    path: Path
    publisher: str = NATIONAL_PUBLISHER
    note: str = ""

    def __post_init__(self) -> None:
        if str(self.year).strip() == "" or not str(self.year).strip().isdigit():
            raise NationalIntakeError(f"delivery year {self.year!r} must be a 4-digit year")
        if str(self.semester).strip().upper() not in SEMESTERS:
            raise NationalIntakeError(
                f"delivery semester {self.semester!r} must be one of {SEMESTERS}"
            )

    @property
    def key(self) -> tuple[str, str]:
        return str(self.year).strip(), str(self.semester).strip().upper()

    @property
    def label(self) -> str:
        year, semester = self.key
        return f"{year}-{semester}"

    def as_dict(self) -> dict[str, Any]:
        return {
            "year": self.key[0],
            "semester": self.key[1],
            "path": str(self.path),
            "publisher": self.publisher,
            "note": self.note,
        }


@dataclass
class IntakeExport:
    """Rows and the ledger of what could not be used."""

    rows: list[dict] = field(default_factory=list)
    unmatched: list[dict] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    file_sha256: str = ""
    delivery: dict[str, Any] = field(default_factory=dict)

    @property
    def semester(self) -> str:
        return str(self.delivery.get("semester", ""))

    def as_meta(self) -> dict[str, Any]:
        return {
            "file_sha256": self.file_sha256,
            "delivery": self.delivery,
            "rows_matched": len(self.rows),
            "rows_unmatched": len(self.unmatched),
            "rows_skipped": len(self.skipped),
            "publisher": NATIONAL_PUBLISHER,
            "authorization_gate": NATIONAL_AUTHORIZATION_GATE,
            "unit": UNIT,
            "coverage": "national, one publication semester",
        }


def _int_value(text: Any) -> int:
    cleaned = str(text).strip().replace(".", "").replace(",", ".")
    try:
        return int(round(float(cleaned)))
    except (TypeError, ValueError) as exc:
        raise NationalIntakeError(f"KK value {text!r} is not a number") from exc


def _delimiter(sample: str) -> str:
    for candidate in (",", ";", "\t"):
        if sample.count(candidate) > 0:
            return candidate
    raise NationalIntakeError("cannot detect a delimiter; not a delimited text file")


def read_delivery(
    delivery: Delivery,
    *,
    known_adm4: Iterable[str] | None = None,
) -> IntakeExport:
    """Parse one authorized delivery into ``fact_households`` rows.

    ``known_adm4`` (the desa registry codes) decides matched vs unmatched: a
    code the boundary file does not know is kept in the ledger with its original
    fields and is never matched by village name.
    """
    import csv
    import io

    path = delivery.path
    if urlparse(str(path)).scheme in ("http", "https", "ftp"):
        raise NationalIntakeError(
            "a delivery must be a locally saved, authorized file; this adapter "
            "never fetches (gate E4)"
        )
    raw = Path(path).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    text = raw.decode("utf-8-sig", errors="replace")
    if not text.strip():
        raise NationalIntakeError(f"{path} is empty")

    delimiter = _delimiter(text.splitlines()[0])
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    fieldnames = reader.fieldnames or []
    for required in REQUIRED_COLUMNS:
        candidates = [name for name in fieldnames if name.strip().lower() == required]
        if not candidates:
            raise NationalIntakeError(
                f"{delivery.label}: missing column {required!r}; "
                f"expected a national Dukcapil per-desa release, saw {fieldnames}"
            )

    def pick(record: Mapping[str, Any], name: str) -> str:
        for key in record:
            if key.strip().lower() == name:
                return "" if record[key] is None else str(record[key]).strip()
        return ""

    known = None if known_adm4 is None else {str(code).upper() for code in known_adm4}
    result = IntakeExport(file_sha256=digest, delivery=delivery.as_dict())

    for line_no, record in enumerate(reader, start=2):
        satuan = pick(record, "satuan").upper()
        if satuan not in ("KEPALA KELUARGA", "KK"):
            result.skipped.append({"line": line_no, "reason": f"unexpected satuan {satuan!r}"})
            continue
        year = pick(record, "tahun")
        semester = pick(record, "semester").upper()
        if (year, semester) != delivery.key:
            result.skipped.append(
                {
                    "line": line_no,
                    "reason": f"row period {year}-{semester} does not match delivery {delivery.label}",
                }
            )
            continue
        code_digits = "".join(ch for ch in pick(record, "bps_kode_desa_kelurahan") if ch.isdigit())
        adm4 = columns.adm4_of_10digit(code_digits)
        if not adm4:
            result.skipped.append(
                {"line": line_no, "reason": f"code {code_digits!r} is not a 10-digit village code"}
            )
            continue
        raw_value = pick(record, "jumlah_kepala_keluarga")
        if not raw_value:
            # A blank KK cell is a missing value, never zero.
            result.skipped.append({"line": line_no, "reason": "blank jumlah_kepala_keluarga"})
            continue
        base = {
            "source": SOURCE,
            "period": delivery.key[0],
            "semester": delivery.key[1],
            "value": _int_value(raw_value),
            "unit": UNIT,
            "source_code": code_digits,
            "source_file_sha256": digest,
        }
        if known is not None and adm4 not in known:
            result.unmatched.append({**base, "adm4": adm4, "join_status": columns.STATUS_UNMATCHED})
            continue
        result.rows.append({**base, "adm4": adm4, "join_status": columns.STATUS_MATCHED})

    # A parsed delivery that produced no row is still returned when the ledger
    # explains every skip: an operator needs to see *why* it was unusable. Only
    # a shipment with no data line at all is an error.
    if not result.rows and not result.unmatched and not result.skipped:
        raise NationalIntakeError(f"{delivery.label}: no usable KK row in {path}")
    return result


def national_status(store: Any) -> dict[str, Any]:
    """What the store actually holds versus what a national run needs."""
    document = store.read_published("fact_households")
    rows = (document or {}).get("rows", [])
    adm4 = [r for r in rows if str(r.get("granularity", "")).strip() == "adm4"]
    periods = sorted({f"{r.get('period', '')}-{r.get('semester', '')}" for r in rows if r.get("period")})
    sources = sorted({str(r.get("source", "")) for r in rows if r.get("source")})
    provinces = sorted({str(r.get("admin_code", ""))[:4] for r in adm4 if str(r.get("admin_code", "")).startswith("ID")})
    return {
        "published": bool(document),
        "adm4_rows": len(adm4),
        "deliveries": periods,
        "sources": sources,
        "province_prefixes": provinces,
        "required_semesters": list(SEMESTERS),
        "authorization_gate": NATIONAL_AUTHORIZATION_GATE,
        "publisher": NATIONAL_PUBLISHER,
        "external_dependency": NATIONAL_DEPENDENCY,
        "complete_national": False,
        "reason": (
            "no authorized national Dukcapil per-desa release has been supplied; "
            "existing coverage is provincial (Jawa Barat / Demak) only"
        ),
    }


def plan(deliveries: Sequence[Delivery]) -> dict[str, Any]:
    """Describe a multi-delivery national run before any batch is staged."""
    seen: dict[tuple[str, str], int] = {}
    for delivery in deliveries:
        seen[delivery.key] = seen.get(delivery.key, 0) + 1
    duplicates = sorted(f"{year}-{semester}" for (year, semester), count in seen.items() if count > 1)
    missing_files = sorted(d.label for d in deliveries if not Path(d.path).exists())
    return {
        "authorization_gate": NATIONAL_AUTHORIZATION_GATE,
        "deliveries": [d.as_dict() for d in deliveries],
        "semester_policy": list(SEMESTERS),
        "duplicate_deliveries": duplicates,
        "missing_files": missing_files,
        "ready": bool(deliveries) and not duplicates and not missing_files,
        "external_dependency": NATIONAL_DEPENDENCY,
    }
