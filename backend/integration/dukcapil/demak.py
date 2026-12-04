"""Demak Dukcapil KK workbook (SpreadsheetML 2003) -> household records.

Shape observed in ``demak_kk.xls``:

* title block, then per kecamatan a ``Kabupaten/Kota:`` / ``Kecamatan:`` pair
  and a fresh 3-row column header (``No | Desa/Kelurahan | Jumlah KK | Jumlah
  Kepemilikan Kartu Keluarga``),
* 14 kecamatan with 250 desa, grand totals ``Jumlah KK = 378125``
  (320028 pria / 58097 wanita) and ownership ``375994``, then ``12 / 12``.

Why nothing joins: the per-desa ``Kode`` is only the trailing 4 digits and is
**not** BPS-ordered — Mranggen's section lists Banyumeneng first as ``2001``
where BPS has ``3321010001``. Assuming ``kecamatan + kode`` would produce
plausible-but-wrong joins, so every row keeps its original fields and is
recorded as unmatched. No village-name matching is performed.

The workbook carries no period label, so ``period``/``semester`` are the
operator-supplied values; a missing ``period`` is an error rather than a guess.
A blank KK cell is a *missing* value (kept in the ledger), never zero.
"""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import columns

_NS = {"ss": "urn:schemas-microsoft-com:office:spreadsheet"}


class WorkbookError(ValueError):
    """The workbook does not match the documented report shape."""


@dataclass
class DemakExport:
    rows: list[dict] = field(default_factory=list)
    unmatched: list[dict] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    file_sha256: str = ""
    kabupaten: str = ""
    total_kk: int | None = None
    declared_total: int | None = None

    def as_meta(self) -> dict:
        return {
            "file_sha256": self.file_sha256,
            "kabupaten": self.kabupaten,
            "rows_parsed": len(self.rows),
            "rows_unmatched": len(self.unmatched),
            "rows_skipped": len(self.skipped),
            "sum_jumlah_kk": self.total_kk,
            "declared_total_kk": self.declared_total,
            "publisher": columns.DEMAK_PUBLISHER,
            "coverage": "one kabupaten (33.21 DEMAK), one period, 14 kecamatan",
            "join": "codes are 4-digit suffixes in non-BPS order; kept unmatched",
        }

def _row_cells(row: ET.Element) -> list[tuple[int, str]]:
    """``(column_index, text)`` pairs, honouring ``ss:Index`` and ``ss:MergeAcross``.

    The report also merges some cells horizontally, so a value is addressed by
    its real column rather than by list position.
    """
    cells: list[tuple[int, str]] = []
    column = 0
    for cell in row.findall("ss:Cell", _NS):
        index = cell.get(f"{{{_NS['ss']}}}Index")
        if index:
            column = int(index) - 1
        data = cell.find("ss:Data", _NS)
        cells.append((column, "" if data is None or data.text is None else data.text.strip()))
        merge = cell.get(f"{{{_NS['ss']}}}MergeAcross")
        column += 1 + (int(merge) if merge else 0)
    return cells


def _to_int(text: str) -> int | None:
    cleaned = text.strip().replace(".", "").replace(",", ".")
    if cleaned == "":
        return None
    try:
        return int(round(float(cleaned)))
    except ValueError:
        return None



def load_workbook(path: object, *, period: str, semester: str = columns.DEMAK_SEMESTER) -> DemakExport:
    """Parse the Demak report. ``period`` is required; nothing is invented."""
    if not str(period).strip():
        raise WorkbookError("period is required: the workbook carries no reporting date")
    source_path = Path(path)
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    stem = ET.parse(source_path).getroot()
    sheets = stem.findall(".//ss:Worksheet", _NS)
    if not sheets:
        raise WorkbookError("no worksheet found; not a SpreadsheetML workbook")
    table = sheets[0].find("ss:Table", _NS)
    if table is None:
        raise WorkbookError("worksheet has no table")

    def _column(cells: list[tuple[int, str]], index: int) -> str:
        for column, text in cells:
            if column == index:
                return text
        return ""

    result = DemakExport(file_sha256=digest)
    kecamatan = ""
    in_section = False
    total = 0
    saw_rows = 0

    for row in table.findall("ss:Row", _NS):
        cells = _row_cells(row)
        label = _column(cells, 0)
        if label.startswith("Kabupaten/Kota"):
            result.kabupaten = label.split(":", 1)[-1].strip()
            in_section = False
            continue
        if label.startswith("Kecamatan"):
            kecamatan = label.split(":", 1)[-1].strip()
            in_section = False
            continue
        if label == "No":
            in_section = True
            continue
        if label == "Kode":
            continue
        if label == "Jumlah Total":
            result.declared_total = _to_int(_column(cells, 7))
            continue
        if label == "Jumlah":
            continue
        if not in_section or not label.isdigit():
            continue
        kode = _column(cells, 1)
        nama = _column(cells, 2)
        if not kode or not nama:
            result.skipped.append({"kecamatan": kecamatan, "no": label, "reason": "row lacks kode/nama"})
            continue
        jumlah_kk = _to_int(_column(cells, 7))
        saw_rows += 1
        record: dict[str, Any] = {
            "source": columns.SOURCE,
            "period": str(period).strip(),
            "semester": str(semester).strip() or columns.DEMAK_SEMESTER,
            "unit": columns.UNIT,
            "source_code": kode,
            "kode_prefix": kecamatan.split(" ")[0],
            "desa_name": nama,
            "kecamatan": kecamatan,
            "kabupaten": result.kabupaten,
            "row_no": label,
        }
        if jumlah_kk is None:
            result.skipped.append(
                {
                    "kecamatan": kecamatan,
                    "desa_name": nama,
                    "reason": "Jumlah KK cell is blank (missing, not zero)",
                }
            )
            continue
        total += jumlah_kk
        record["value"] = jumlah_kk
        result.rows.append(record)
        # Never joined: the 4-digit suffix is not a BPS village code here.
        result.unmatched.append({**record, "join_status": columns.STATUS_UNMATCHED})

    if saw_rows == 0:
        raise WorkbookError("no desa rows recognised; the report layout has changed")
    result.total_kk = total
    return result
