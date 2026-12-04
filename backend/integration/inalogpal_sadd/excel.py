"""Read the SADD *Export Excel* workbook back into the ``get-data`` shape.

The page builds this workbook client-side with SheetJS (``zk`` in
``scratch/node_2.BzQyFREd.js``, around offset 618900), so its layout is
deterministic but **not** a verbatim copy of the JSON. Reconstructed from that
generator, per worksheet:

Row 0: ``[region label]``; when a disaster was selected, ``"Bencana <name>"``
at column 9.
Row 1: group header. The *Estimasi* table starts at column 0 with
``Kategori, Items, Baseline (penduduk), Estimasi (penduduk), Estimasi Kebutuhan``;
the *Data Real* table starts at column 9 with
``Kategori, Items, Penduduk Terdampak, Estimasi Kebutuhan``.
Row 2: horizon header — ``"", "", "", "", 1 Hari, 7 Hari, 14 Hari, 1 Bulan``
(columns 4-7 left, 12-15 right).
Rows 3+: one line per demographic ``child``; the item name is written only on
the child's first line and the cell is merged down.

Cell values come from the page's ``ot = toLocaleString("de-DE")``: populations
are bare numbers, needs are ``"<n> <satuan>"`` strings.

Known losses, all preserved as ``null`` or refused rather than invented:

* **No ``kode_wilayah``.** The region is only the sheet name (a human label).
  The operator must supply the code; a code is never inferred from a name.
* **No ``show_parent``.** The merge hints at grouping but does not prove the
  item is a parent row, so ``show_parent`` stays ``None`` and
  ``split_mode`` reports ``"unspecified"``.
* **No ``need_event`` column.** The workbook only renders 1/7/14/30 days unless
  the payload was an ``event`` export, in which case the page still prints the
  day headers but writes the event value into character column 4 and merges
  columns 4-7 (``{r,c:4}-{r,c:7}``). A workbook whose day columns beyond the
  first are empty is therefore *ambiguous*; callers must state ``cadence``.
* **Number format is ``de-DE``** (``1.344``, ``1.234,5``). Parsing accepts that
  and the ``1,344`` variant by treating a lone 3-digit group as thousands.

This module never fetches and never guesses a village code.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .export import ExcelMappingError, ExportError, HORIZON_DAYS  # noqa: F401

_PREFIXED_NUMBER = re.compile(r"^\s*(-?[\d.,]+)\s*(.*?)\s*$")

#: The four day columns the page renders, in header order.
_HORIZON_LABELS: dict[str, str] = {
    "1 hari": "need_1d",
    "7 hari": "need_7d",
    "14 hari": "need_14d",
    "1 bulan": "need_30d",
    "30 hari": "need_30d",
}

#: Group-header labels that name a population column.
_PEOPLE_LABELS: dict[str, str] = {
    "baseline (penduduk)": "baseline",
    "estimasi (penduduk)": "estimasi",
    "penduduk terdampak": "estimasi",
}

_CADENCES = ("daily", "event")


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _key(value: Any) -> str:
    return _text(value).lower()


def parse_localized_number(text: Any) -> float | None:
    """Parse ``"1.344"``/``"1,344.0"``/``"1.234,5"``/``"765"`` -> float.

    Returns ``None`` for an empty cell. Raises :class:`ExportError` for text it
    cannot disambiguate (e.g. ``"1,5"`` could be 1.5 or 1500) unless the
    thousands/decimal convention is unambiguous.
    """
    if text is None:
        return None
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        return float(text)
    raw = str(text).strip()
    if not raw:
        return None
    cleaned = raw.replace("\u00a0", " ").replace(" ", "")
    match = _PREFIXED_NUMBER.match(cleaned)
    if not match:
        raise ExportError(f"cannot parse number from {text!r}")
    body, _rest = match.groups()
    has_dot = "." in body
    has_comma = "," in body
    if has_dot and has_comma:
        # Last separator seen is the decimal mark.
        if body.rfind(".") > body.rfind(","):
            normalized = body.replace(",", "")
        else:
            normalized = body.replace(".", "").replace(",", ".")
    elif has_dot:
        normalized = _strip_group_or_decimal(body, ".")
    elif has_comma:
        normalized = _strip_group_or_decimal(body, ",")
    else:
        normalized = body
    try:
        return float(normalized)
    except ValueError as exc:
        raise ExportError(f"cannot parse number from {text!r}") from exc


def _strip_group_or_decimal(body: str, sep: str) -> str:
    """Resolve one repeated separator as thousands-grouping or a decimal mark.

    The page formats with ``toLocaleString("de-DE")``, so ``"5.510.295"`` is a
    grouped integer (two or more separators, rightmost group exactly 3 digits)
    and ``"1.344"``/``"1,344.0"`` stay single-group. A lone separator before a
    3-digit tail (>0 leading digit) is thousands; otherwise it is the decimal
    mark (e.g. ``"1,5"`` -> 1.5, ``"12,50"`` -> 12.5).
    """
    groups = body.split(sep)
    head, tail = groups[0], groups[-1]
    head_digits = head.replace("-", "").isdigit()
    if len(groups) > 2:
        # Repeated separator can only be a thousands grouping: every group
        # after the head must be exactly three digits.
        if head_digits and all(len(g) == 3 and g.isdigit() for g in groups[1:]):
            return body.replace(sep, "")
        raise ExportError(f"ambiguous grouping in number {body!r}")
    looks_grouped = (
        len(tail) == 3
        and head_digits
        and not head.replace("-", "").startswith("0")
    )
    if looks_grouped:
        return body.replace(sep, "")
    return body.replace(sep, ".")


def split_value_and_unit(text: Any) -> tuple[float | None, str | None]:
    """Split ``"1.344 Kg"`` into ``(1344.0, "Kg")``; empty -> ``(None, None)``."""
    if text is None:
        return None, None
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        return float(text), None
    raw = str(text).strip()
    if not raw:
        return None, None
    match = _PREFIXED_NUMBER.match(raw)
    if not match:
        raise ExportError(f"cannot split value/unit from {text!r}")
    number_text, unit_text = match.groups()
    value = parse_localized_number(number_text)
    return value, (unit_text or None)


def shared_adm_prefix(codes: list[str]) -> str | None:
    """Longest ADM1-3 prefix common to every SADD village code, else ``None``.

    SADD exports one worksheet per selected region, and the sheet name is a human
    label, not a code. When every code the operator selected shares a province/
    kabupaten/kecamatan prefix, that prefix is the worksheet's identity; when
    they do not, no single prefix describes the sheet and this returns ``None``
    rather than inventing one.
    """
    digits = [c.strip() for c in codes if c and c.strip().isdigit()]
    if not digits:
        return None
    for length in (7, 6, 4):
        prefixes = {c[:length] for c in digits if len(c) >= length}
        if len(prefixes) == 1:
            return prefixes.pop()
    return None


def _group_spans(header_row: list[Any]) -> list[int]:
    """Column index of every ``Kategori`` group header on this row."""
    return [i for i, cell in enumerate(header_row) if _key(cell) == "kategori"]


def _table_slots(
    group_row: list[Any], horizon_row: list[Any], start: int, stop: int
) -> dict[str, int]:
    """Map ``items``/``baseline``/``estimasi``/``need_*`` -> column for one table.

    The generator builds ``l[0] = s === 0 ? a.nama : ""`` under the
    ``Kategori`` header and ``l[1] = o.nama`` under ``Items``: the item name is
    the block's first column and the child name its second, while the
    population and day columns follow. A header cell merged over both header
    rows shows its value only in the anchor cell under ``read_only`` loading,
    so neither row alone carries every label: read each column's upper label
    and its own day label separately rather than assuming the lower row covers
    the same width.
    """
    slots: dict[str, int] = {}
    slots["items"] = start
    for column in range(start + 1, min(stop, len(group_row))):
        label = _key(group_row[column])
        if label in _PEOPLE_LABELS:
            slots[_PEOPLE_LABELS[label]] = column
    for column in range(start, min(stop, len(horizon_row))):
        horizon = _HORIZON_LABELS.get(_key(horizon_row[column]))
        if horizon:
            slots[horizon] = column
    return slots


def _sheet_blocks(
    rows: list[list[Any]],
    *,
    kode_wilayah: str | None,
    cadence: str,
) -> tuple[list[dict], list[dict]]:
    """Return ``(estimasi_blocks, bencana_blocks)`` for one worksheet."""
    header_index = None
    for index, row in enumerate(rows[:6]):
        if row and _group_spans(row):
            header_index = index
            break
    if header_index is None:
        raise ExcelMappingError(
            "no 'Kategori' header row found; not a SADD Export Excel worksheet"
        )
    group_row = rows[header_index]
    horizon_row = rows[header_index + 1] if header_index + 1 < len(rows) else []
    starts = _group_spans(group_row)
    tables: list[dict[str, int]] = []
    for position, start in enumerate(starts):
        stop = starts[position + 1] if position + 1 < len(starts) else len(group_row)
        tables.append(_table_slots(group_row, horizon_row, start, stop))

    def build(slots: dict[str, int]) -> list[dict]:
        item_col = slots["items"]
        blocks: dict[str, dict] = {}
        order: list[str] = []
        current: dict | None = None
        for raw in rows[header_index + 2 :]:
            if not raw:
                continue
            if item_col >= len(raw):
                continue
            item_cell = raw[item_col]
            child_col = item_col + 1
            child_cell = raw[child_col] if child_col < len(raw) else None
            # The generator writes ``l[0] = s === 0 ? a.nama : ""``: the item
            # name occupies only its group's first row, so a blank item cell
            # continues the current item and the child label never advances it.
            label = _text(item_cell)
            if label:
                key = label.lower()
                if key in blocks:  # merged item repeated on a later page
                    current = blocks[key]
                else:
                    current = {
                        "kode_wilayah": kode_wilayah,
                        "nama": label,
                        "satuan": None,
                        "unit": cadence,
                        "show_parent": None,
                        "child": [],
                    }
                    blocks[key] = current
                    order.append(key)
            if current is None:
                continue
            child_label = _text(child_cell)
            if not child_label:
                continue
            child: dict[str, Any] = {"nama": child_label}
            for name in ("baseline", "estimasi"):
                column = slots.get(name)
                child[name] = (
                    parse_localized_number(raw[column])
                    if column is not None and column < len(raw)
                    else None
                )
            for horizon in ("need_1d", "need_7d", "need_14d", "need_30d"):
                column = slots.get(horizon)
                value, unit = split_value_and_unit(
                    raw[column] if column is not None and column < len(raw) else ""
                )
                child[horizon] = value
                if unit and current["satuan"] is None:
                    current["satuan"] = unit
            current["child"].append(child)
        return [blocks[key] for key in order]

    split = [build(slots) for slots in tables]
    estimasi = split[0]
    bencana = split[1] if len(split) > 1 else []
    return estimasi, bencana


def _detect_cadence(blocks: list[dict], *, name: str) -> str:
    """Infer daily vs event, or refuse when the workbook cannot say."""
    has_wide = any(
        child.get(horizon) is not None
        for block in blocks
        for child in block["child"]
        for horizon in ("need_7d", "need_14d", "need_30d")
    )
    has_first = any(
        child.get("need_1d") is not None for block in blocks for child in block["child"]
    )
    if has_wide:
        return "daily"
    if has_first:
        raise ExcelMappingError(
            f"{name}: only the first day column carries values, which is either a "
            "daily export with empty 7/14/30-day cells or an event export (the "
            "page merges columns 4-7 and writes the event value there). Pass "
            "cadence='daily' or cadence='event' to say which."
        )
    raise ExcelMappingError(f"{name}: no need values found in the worksheet")



def workbook_to_payload(
    path: object,
    *,
    kode_wilayah: str | None = None,
    kode_wilayah_by_sheet: Mapping[str, str] | None = None,
    sheet: str | None = None,
    include_reported: bool = True,
    cadence: str | None = None,
) -> dict[str, Any]:
    """Convert a SADD Export Excel file into a ``get-data``-shaped payload.

    The workbook carries **no** village code: a worksheet is one selected region
    and its name is a human label. Two ways to say which code a sheet is:

    * ``kode_wilayah`` — every sheet in the file is that one village.
    * ``kode_wilayah_by_sheet`` — a ``{sheet name: code}`` map; this is the only
      honest form for the page's actual export, which writes one sheet per
      selected region.

    A code is attached to the blocks it belongs to and never validated here; the
    parser's ``adm4`` field and the desa registry decide whether it is real.
    ``cadence`` says whether the export was a daily or an ``event`` run; when
    omitted it is inferred from the day columns and an ambiguous workbook is
    refused (see :func:`_detect_cadence`).
    """
    if cadence is not None and cadence not in _CADENCES:
        raise ExcelMappingError(f"cadence {cadence!r} not in {_CADENCES}")
    if not kode_wilayah and not kode_wilayah_by_sheet:
        raise ExcelMappingError(
            "the Excel export carries no kode_wilayah; pass kode_wilayah (one "
            "village) or kode_wilayah_by_sheet (one code per worksheet)"
        )
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise ExcelMappingError(
            "reading the SADD Excel export needs openpyxl; install it or import JSON"
        ) from exc

    by_sheet = dict(kode_wilayah_by_sheet or {})
    book = load_workbook(filename=str(path), read_only=True, data_only=True)
    try:
        # The 'Rumus' sheet holds the formula notes as text, never data.
        data_sheets = [n for n in book.sheetnames if n.strip().lower() != "rumus"]
        if sheet is not None:
            if sheet not in data_sheets:
                raise ExcelMappingError(
                    f"sheet {sheet!r} is not one of the data sheets {data_sheets}"
                )
            data_sheets = [sheet]
        if not data_sheets:
            raise ExcelMappingError(f"workbook {book.sheetnames} has no data sheet")
        # The page writes one sheet per selected region, so a workbook with
        # several data sheets names several villages and no single code can be
        # right for all of them. Say which sheet, or map every sheet.
        if kode_wilayah and not by_sheet and len(data_sheets) > 1:
            raise ExcelMappingError(
                f"workbook has several data sheets {data_sheets}; pass sheet= to "
                "read one village or kode_wilayah_by_sheet for all of them"
            )
        if by_sheet:
            missing = [n for n in data_sheets if n not in by_sheet]
            if missing:
                raise ExcelMappingError(
                    f"no village code given for sheet(s) {missing}; a sheet name "
                    "is a region label, not a code"
                )

        estimasi: list[dict] = []
        bencana: list[dict] = []
        for name in data_sheets:
            code = kode_wilayah or by_sheet.get(name)
            rows = [list(r) for r in book[name].iter_rows(values_only=True)]
            left, right = _sheet_blocks(rows, kode_wilayah=code, cadence="")
            estimasi.extend(left)
            if include_reported:
                # The right-hand table exists only when a disaster was selected.
                bencana.extend(b for b in right if b.get("child"))
        if not estimasi:
            raise ExcelMappingError("no item rows could be read from the workbook")
        resolved = cadence or _detect_cadence(estimasi, name=", ".join(data_sheets))
        for block in estimasi + bencana:
            block["unit"] = resolved
        # Event workbooks put the event value in the first day column (see the
        # page's merge of columns 4-7); relabel it so the parser reads it.
        if resolved == "event":
            for block in estimasi + bencana:
                for child in block["child"]:
                    child["need_event"] = child.pop("need_1d", None)
        return {"bencana": bencana, "estimasi": estimasi, "cadence": resolved}
    finally:
        book.close()




def inspect_workbook(path: object) -> dict[str, Any]:
    """Structural summary of an export workbook (for audit/reporting only)."""
    from openpyxl import load_workbook

    book = load_workbook(filename=str(path), read_only=True, data_only=True)
    try:
        summary: dict[str, Any] = {"sheets": []}
        for name in book.sheetnames:
            rows = [list(r) for r in book[name].iter_rows(values_only=True)]
            summary["sheets"].append(
                {
                    "name": name,
                    "rows": len(rows),
                    "cols": max((len(r) for r in rows), default=0),
                    "head": [list(r[:16]) for r in rows[:4]],
                }
            )
        return summary
    finally:
        book.close()
