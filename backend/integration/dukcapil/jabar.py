"""Jawa Barat KK CSV -> ``fact_households`` rows.

The file is published by Open Data Jawa Barat (resource ``5900fbb3-…``) with one
row per (desa, year). It covers 27 kabupaten of one province for 2020, 2022 and
2023; it is not national and the years are not contiguous.

``bps_kode_desa_kelurahan`` is a 10-digit BPS code, so the join to
``ADM4_PCODE`` is a direct ``ID`` + digits. A code the boundary file does not
know is kept in the unmatched ledger with its original fields; it is never
matched by village name.
"""

from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping

from . import columns

REQUIRED_COLUMNS = (
    "bps_kode_desa_kelurahan",
    "bps_nama_desa_kelurahan",
    "bps_nama_kecamatan",
    "bps_nama_kabupaten_kota",
    "jumlah_kepala_keluarga",
    "satuan",
    "tahun",
)


class CsvError(ValueError):
    """The CSV cannot be interpreted without guessing."""


@dataclass
class HouseholdExport:
    rows: list[dict] = field(default_factory=list)
    unmatched: list[dict] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    file_sha256: str = ""
    years: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)

    def as_meta(self) -> dict:
        return {
            "file_sha256": self.file_sha256,
            "years": self.years,
            "sources": self.sources,
            "rows_matched": len(self.rows),
            "rows_unmatched": len(self.unmatched),
            "rows_skipped": len(self.skipped),
            "publisher": columns.JABAR_PUBLISHER,
            "dataset_url": columns.JABAR_URL,
            "resource_id": columns.JABAR_RESOURCE_ID,
            "license": columns.JABAR_LICENSE,
            "coverage": "27 kabupaten / 627 kecamatan in Jawa Barat only",
        }


def _int_value(text: str) -> int:
    cleaned = str(text).strip().replace(".", "").replace(",", ".")
    try:
        return int(round(float(cleaned)))
    except (TypeError, ValueError) as exc:
        raise CsvError(f"jumlah_kepala_keluarga {text!r} is not a number") from exc


def load_csv(path: object, *, known_adm4: Iterable[str] | None = None) -> HouseholdExport:
    """Parse the Jabar CSV. ``known_adm4`` decides matched vs unmatched."""
    source_path = Path(path)
    raw = source_path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    known = None if known_adm4 is None else {str(c).upper() for c in known_adm4}

    result = HouseholdExport(file_sha256=digest)
    years: set[str] = set()
    sources: set[str] = set()

    with source_path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        missing = [c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise CsvError(f"CSV is missing columns {missing}")
        result.sources = list(reader.fieldnames or [])

        for index, rec in enumerate(reader, start=2):
            satuan = (rec.get("satuan") or "").strip().upper()
            if satuan not in ("KEPALA KELUARGA", "KK"):
                result.skipped.append(
                    {"line": index, "reason": f"unexpected satuan {rec.get('satuan')!r}"}
                )
                continue
            code = "".join(ch for ch in (rec.get("bps_kode_desa_kelurahan") or "") if ch.isdigit())
            year = (rec.get("tahun") or "").strip()
            if not year:
                result.skipped.append({"line": index, "reason": "missing tahun"})
                continue
            adm4 = columns.adm4_of_10digit(code)
            if not adm4:
                result.skipped.append(
                    {"line": index, "reason": f"bps_kode_desa_kelurahan {code!r} is not 10 digits"}
                )
                continue
            years.add(year)
            value = _int_value(rec.get("jumlah_kepala_keluarga", ""))
            base = {
                "source": columns.SOURCE,
                "period": year,
                "semester": columns.JABAR_PERIOD_SEMESTER,
                "value": value,
                "unit": columns.UNIT,
                "source_code": code,
                "desa_name": (rec.get("bps_nama_desa_kelurahan") or "").strip(),
                "kecamatan": (rec.get("bps_nama_kecamatan") or "").strip(),
                "kabupaten": (rec.get("bps_nama_kabupaten_kota") or "").strip(),
            }
            if known is not None and adm4 not in known:
                result.unmatched.append({**base, "join_status": columns.STATUS_UNMATCHED})
                continue
            result.rows.append({**base, "adm4": adm4, "join_status": columns.STATUS_MATCHED})

    result.years = sorted(years)
    return result
