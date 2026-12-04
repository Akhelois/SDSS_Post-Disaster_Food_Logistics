"""Saved SADD responses -> ``fact_needs`` rows.

Two accepted inputs, both produced by the official calculator at
``https://inalogpal.bnpb.go.id/sadd/`` and saved locally by an operator:

1. **JSON** — the body of the ``get-data`` response the browser receives. This
   is the richest form: it carries ``kode_wilayah`` (the BPS village code), the
   item name/unit, ``show_parent`` and every demographic ``child`` row.
2. **Excel** — the file produced by the page's *Export Excel* button. That
   button is client-side SheetJS over the same ``get-data`` rows (see
   ``backend/scratch/node_2.BzQyFREd.js``), so the workbook is a lossy re-layout
   of the JSON. It carries **no** ``kode_wilayah``: the region is only the sheet
   name. It is therefore a *display* artifact; import JSON for records that must
   carry a village code.

Observed JSON structure (real capture, ``scratch/sadd_getdata5.json``)::

    {"bencana": [ <block>, ... ], "estimasi": [ <block>, ... ]}

    <block> = {
        "kode_wilayah": "1101022001",   # 10-digit BPS ADM4
        "nama": "Beras (Kg)",           # item name (unit often in parentheses)
        "satuan": "Kg",                 # item unit
        "unit": "daily",                # service cadence for the whole payload
        "show_parent": true,
        "child": [                       # one row per demographic group
            {"nama": "Umum", "baseline": 765, "estimasi": 765,
             "need_1d": 192, "need_7d": 1344, "need_14d": 2688,
             "need_30d": 5760, "need_event": null},
            {"nama": "Ibu Hamil", "baseline": 8, ...},
            ...
        ],
    }

**Dynamic schema.** The item list is *not* fixed. Items are whatever blocks the
service returns, keyed by a slug of ``nama``; the demographic groups are
whatever ``child`` rows it returns, keyed by a slug of ``child.nama``; horizons
are whatever ``need_*`` keys appear. Nothing names "Beras" or "17 items" here.

**Two sections, never merged.**

* ``estimasi``  -> ``measure_kind='calculator_estimate'``: the service's
  computed need (``baseline x formula x days``).
* ``bencana``   -> ``measure_kind='reported_need'``: the *Data Real* inputs an
  operator typed in. Its ``need_*`` fields are structurally present but zero in
  the real capture; the meaningful numbers are ``baseline`` (affected
  population) and ``estimasi`` (the entered figure). Emitting them under a
  separate ``measure_kind`` keeps a manual entry from masquerading as a
  computed estimate, and keeps both from ever being read as warehouse stock.

**Identity.** ``category_code`` is the item; ``item_label`` keeps the exact
source name and ``item_unit``/``calc_unit`` its unit; ``subgroup_code`` /
``subgroup_label`` keep the demographic row; ``baseline`` is the affected
population the operator supplied (never an observed count). ``adm4`` is
``ID`` + ``kode_wilayah`` only when that is a 10-digit code; otherwise it stays
absent so the validator — not this parser — decides.

**Absence is data.** A ``need_*`` field the service left ``null`` is skipped,
not zero-filled. Only values actually returned are emitted.

The published formula note claims ``first day 5 L/person/day`` but the observed
``need_1d`` for 765 people is ``15300 = 765 x 20``; the first-day rule is not
applied. Rows keep the raw numbers so a reader can see the discrepancy; the
adapter never "corrects" the publisher.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from . import access

HORIZONS: tuple[str, ...] = ("need_1d", "need_7d", "need_14d", "need_30d", "need_event")
HORIZON_DAYS: dict[str, int | None] = {
    "need_1d": 1,
    "need_7d": 7,
    "need_14d": 14,
    "need_30d": 30,
    "need_event": None,  # event duration is service-defined, not a fixed day count
}

SOURCE = "inalogpal_sadd"
UNIT = "calc_unit"

#: ``section`` of a SDK-calculated row: the model's own output, distinct from
#: both publisher sections (``estimasi``/``bencana``).
COMPUTED_SECTION = "komputasi"

#: ``section`` -> ``measure_kind``. The two response sections have different
SECTION_MEASURE_KIND: dict[str, str] = {
    "estimasi": "calculator_estimate",  # service-computed need
    "bencana": "reported_need",  # operator Data Real entry
}

#: The four ``need_*`` horizons the page's Export Excel renders; used only to
#: describe the workbook layout, never to gate JSON ingestion.
EXCEL_HORIZONS: tuple[str, ...] = ("need_1d", "need_7d", "need_14d", "need_30d")


class ExportError(ValueError):
    """The saved payload cannot be interpreted without guessing."""


class ExcelMappingError(ExportError):
    """The Excel workbook cannot be tied to a village code without guessing."""


@dataclass(frozen=True)
class Category:
    """One SADD item as the service names it."""

    category_code: str
    label: str
    unit: str | None


def slug(label: Any, *, field_name: str) -> str:
    """Stable ASCII slug for a source label (``"Beras (Kg)"`` -> ``beras_kg``)."""
    text = "" if label is None else str(label).strip().lower()
    # Keep alphanumerics; every other run becomes a single underscore.
    out: list[str] = []
    gap = False
    for ch in text:
        if ch.isalnum():
            out.append(ch)
            gap = False
        elif not gap:
            out.append("_")
            gap = True
    cleaned = "".join(out).strip("_")
    if not cleaned:
        raise ExportError(f"{field_name} {label!r} has no usable characters")
    return cleaned


def category_code(label: Any) -> str:
    """Backwards-compatible alias: item label -> item code."""
    return slug(label, field_name="category label")


@dataclass
class NeedsExport:
    rows: list[dict] = field(default_factory=list)
    horizon: str = ""
    skipped: list[dict] = field(default_factory=list)
    categories: list[Category] = field(default_factory=list)
    subgroups: list[dict] = field(default_factory=list)
    sections: dict[str, int] = field(default_factory=dict)
    payload_sha256: str = ""
    source_format: str = "json"
    #: Publisher cadence for the whole payload (``daily`` / ``event``); empty
    #: when the payload did not state one. Retained so a reader can tell a
    #: daily calculation from an event calculation, which the horizon alone
    #: cannot: both can carry ``need_1d``.
    payload_unit: str = ""

    def as_meta(self) -> dict:
        return {
            "horizon": self.horizon,
            "horizon_days": HORIZON_DAYS.get(self.horizon),
            "payload_sha256": self.payload_sha256,
            "source_format": self.source_format,
            "payload_unit": self.payload_unit,
            "category_count": len(self.categories),
            "categories": [
                {"category_code": c.category_code, "label": c.label, "unit": c.unit}
                for c in self.categories
            ],
            "subgroup_count": len(self.subgroups),
            "subgroups": self.subgroups,
            "sections": self.sections,
            "rows_skipped": self.skipped,
        }


def _horizon_from_unit(unit: Any) -> str:
    """Validate the payload's cadence field (``"daily"`` or ``"event"``).

    The horizon (1/7/14/30/event days) is a required operator input
    (``--horizon``); this helper only rejects a cadence it does not understand.
    An ``event`` payload renders a single merged column in Export Excel, so the
    7/14/30-day values in it are not day counts (see ``excel.py``).
    """
    text = "" if unit is None else str(unit).strip().lower()
    if text and text not in ("daily", "event"):
        raise ExportError(f"unexpected SADD unit {unit!r}; expected 'daily' or 'event'")
    return text



def parse_export(
    payload: Mapping[str, Any],
    *,
    horizon: str,
    fetched_at: str,
    disaster_type: str = "unspecified",
    include_reported: bool = True,
) -> NeedsExport:
    """Turn one saved ``get-data`` body into ``fact_needs`` rows for ``horizon``.

    ``disaster_type`` defaults to ``'unspecified'``: an unauthored payload has an
    empty ``bencana`` list because the service was driven without an event.
    Callers must pass the real disaster when the operator selected one.
    ``include_reported`` controls whether the ``bencana`` (Data Real) section is
    emitted; when true, both sections are emitted under distinct
    ``measure_kind`` values.
    """
    if horizon not in HORIZONS:
        raise ExportError(f"unknown horizon {horizon!r}; expected one of {HORIZONS}")
    if not str(fetched_at).strip():
        raise ExportError(
            "fetched_at is required; a needs row without a retrieval time is unprovable"
        )

    estimasi = payload.get("estimasi")
    if not isinstance(estimasi, list):
        raise ExportError("payload has no 'estimasi' list; not a SADD estimator response")

    sections: list[tuple[str, list]] = [("estimasi", estimasi)]
    if include_reported:
        bencana = payload.get("bencana")
        if isinstance(bencana, list) and bencana:
            sections.append(("bencana", bencana))

    result = NeedsExport(horizon=horizon)
    seen_items: dict[str, Category] = {}
    seen_subgroups: dict[str, str] = {}
    seen_keys: dict[tuple[str, ...], str] = {}

    for section, blocks in sections:
        measure_kind = SECTION_MEASURE_KIND[section]
        emitted = 0
        for index, block in enumerate(blocks):
            if not isinstance(block, Mapping):
                raise ExportError(f"{section}[{index}] is not an object")
            unit = _horizon_from_unit(block.get("unit"))
            if unit and not result.payload_unit:
                result.payload_unit = unit
            kode = str(block.get("kode_wilayah") or "").strip()
            label = str(block.get("nama") or "").strip()
            if not kode or not label:
                raise ExportError(f"{section}[{index}] lacks kode_wilayah or nama")
            code = slug(label, field_name="item name")
            unit = block.get("satuan")
            unit_text = None if unit is None else str(unit).strip()
            category = Category(code, label, unit_text or None)
            prior = seen_items.get(code)
            if prior is not None and prior.label != label:
                # Same slug, different label: refuse rather than alias two items.
                raise ExportError(
                    f"item label {label!r} collides with {prior.label!r} at slug {code!r}"
                )
            seen_items.setdefault(code, category)

            children = block.get("child") or []
            if not isinstance(children, list):
                raise ExportError(f"{section}[{index}].child is not a list")
            if not children:
                result.skipped.append(
                    {
                        "section": section,
                        "row": index,
                        "kode_wilayah": kode,
                        "item_code": code,
                        "reason": "no child rows",
                    }
                )
                continue

            parent_is_single = str(block.get("show_parent")).strip().lower() in (
                "false",
                "0",
            ) and len(children) == 1
            for child_index, child in enumerate(children):
                if not isinstance(child, Mapping):
                    raise ExportError(f"{section}[{index}].child contains a non-object")
                child_label = child.get("nama")
                subgroup = slug(
                    child_label if child_label is not None else f"row{child_index}",
                    field_name="child name",
                )
                if child_label is not None:
                    seen_subgroups.setdefault(subgroup, str(child_label).strip())

                value = child.get(horizon)
                if value is None:
                    # The service did not compute this horizon; absence is data.
                    result.skipped.append(
                        {
                            "section": section,
                            "row": index,
                            "child": child_index,
                            "kode_wilayah": kode,
                            "item_code": code,
                            "subgroup_code": subgroup,
                            "reason": f"{horizon} is null",
                        }
                    )
                    continue

                key: tuple[str, ...] = (
                    kode,
                    code,
                    subgroup,
                    measure_kind,
                    str(child.get("baseline")),
                    str(child.get("estimasi")),
                )
                if key in seen_keys:
                    raise ExportError(
                        "duplicate "
                        f"(kode_wilayah, item, subgroup, kind) {key[:4]} "
                        f"at {section}[{index}].child[{child_index}]"
                    )
                seen_keys[key] = section

                # ``adm4`` is deliberately left empty here: the parser cannot
                # prove which BPS village a Kemendagri ``kode_wilayah`` names,
                # and ``"ID" + kode`` is a *guess* that binds an unrelated
                # village on a code collision. ``sadd_rows.bound_rows`` stamps
                # the crosswalk-proven ``adm4`` (or leaves it empty so the row
                # fails the identity gate). The raw ``kode_wilayah`` is kept.
                result.rows.append(
                    {
                        "kode_wilayah": kode,
                        "source": SOURCE,
                        "disaster_type": str(disaster_type).strip() or "unspecified",
                        "category_code": code,
                        "item_label": label,
                        "split_mode": split_mode(parent_is_single),
                        "subgroup_code": subgroup,
                        "subgroup_label": (
                            None if child_label is None else str(child_label).strip()
                        ),
                        "value": float(value),
                        "unit": UNIT,
                        "calc_unit": "" if unit_text is None else unit_text.lower(),
                        "item_unit": unit_text or "",
                        "fetched_at": str(fetched_at),
                        "measure_kind": measure_kind,
                        "horizon": horizon,
                        "horizon_days": HORIZON_DAYS[horizon],
                        # Retain the operator baseline that produced the estimate
                        # so an affected-population figure can never masquerade
                        # as an observed count.
                        "baseline": child.get("baseline"),
                        "estimasi": child.get("estimasi"),
                        "section": section,
                        # SHA-256 of the exact saved file, stamped by
                        # ``load_file`` from the bytes it actually read.
                        "source_payload_sha256": "",
                        "access_mode": "manual_export",
                        # Publisher facts about this row's own block, kept
                        # verbatim so an absent value stays absent rather than
                        # being replaced by a local convention.
                        "show_parent": block.get("show_parent"),
                        "payload_unit": result.payload_unit,
                    }
                )
                emitted += 1
        result.sections[section] = emitted

    result.categories = sorted(seen_items.values(), key=lambda c: c.category_code)
    result.subgroups = [
        {"subgroup_code": code, "label": label}
        for code, label in sorted(seen_subgroups.items())
    ]
    return result


def split_mode(parent_is_single: bool) -> str:
    """How the item is (not) split across demographics, as the service showed it."""
    return "aggregate" if parent_is_single else "per_demographic"


def load_file(
    path: object,
    *,
    kode_wilayah: str | None = None,
    kode_wilayah_by_sheet: Mapping[str, str] | None = None,
    sheet: str | None = None,
    cadence: str | None = None,
    horizon: str,
    fetched_at: str,
    disaster_type: str = "unspecified",
    include_reported: bool = True,
) -> NeedsExport:
    """Read a locally saved SADD response (JSON or Excel) and parse it. Never fetches.

    A ``.json`` body already names its village, so ``kode_wilayah`` and
    ``sheet`` are ignored. A ``.xlsx``/``.xls`` workbook carries no village code
    at all: the operator must say which one the sheet is for, either as
    ``kode_wilayah`` or as a ``kode_wilayah_by_sheet`` map.
    """
    access.require_manual_export(path)
    raw = Path(path).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    suffix = Path(path).suffix.lower()
    parse_args = {
        "horizon": horizon,
        "fetched_at": fetched_at,
        "disaster_type": disaster_type,
        "include_reported": include_reported,
    }

    if suffix in (".xlsx", ".xlsm", ".xls"):
        # Imported here so the Excel path is optional and cannot affect JSON use.
        from .excel import workbook_to_payload

        if not kode_wilayah and not kode_wilayah_by_sheet:
            raise ExcelMappingError(
                "the Excel export carries no kode_wilayah; pass --kode-wilayah "
                "for the sheet's village code (or import the JSON export instead)"
            )
        payload = workbook_to_payload(
            path,
            kode_wilayah=kode_wilayah,
            kode_wilayah_by_sheet=kode_wilayah_by_sheet,
            sheet=sheet,
            cadence=cadence,
            include_reported=include_reported,
        )
        result = parse_export(payload, **parse_args)
        result.source_format = "excel"
    else:
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, Mapping):
            raise ExportError("saved SADD payload must be a JSON object")
        result = parse_export(payload, **parse_args)

    result.payload_sha256 = digest
    # Every row proves which saved file it came from; ``parse_export`` cannot
    # know the digest because it is handed a decoded object, not bytes.
    for row in result.rows:
        row["source_payload_sha256"] = digest
    return result


def stage_original(raw: bytes, destination: Path, *, sha256: str | None = None) -> str:
    """Preserve the exact exported bytes so any transformed row is traceable.

    Writes ``destination`` verbatim and returns the SHA-256 actually written.
    Refuses to overwrite a different file at the same path.
    """
    digest = sha256 or hashlib.sha256(raw).hexdigest()
    destination = Path(destination)
    if destination.exists():
        existing = hashlib.sha256(destination.read_bytes()).hexdigest()
        if existing != digest:
            raise ExportError(
                f"{destination} already holds a different export ({existing[:12]}); "
                "refusing to overwrite original provenance"
            )
        return digest
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(raw)
    return hashlib.sha256(destination.read_bytes()).hexdigest()
