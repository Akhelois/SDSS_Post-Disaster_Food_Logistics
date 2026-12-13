"""Dynamic, region-separated view of published ``fact_needs`` records.

This is the single adapter every downstream consumer (API, CSV, disk export)
goes through. It deliberately contains **no commodity list**: each item's
identity, label, unit, subgroup, section and provenance are read from the
published row the producer wrote, so a publisher that adds or removes a
commodity changes this view without a code change here.

Invariants this view enforces:

* **Regions never merge.** Rows are grouped by ``admin_code`` and a response
  for one village can only contain that village's rows.
* **Nothing is invented or zeroed.** A value the publisher did not emit stays
  ``None`` (JSON ``null`` / CSV empty) and the record is marked
  ``unavailable``; a row missing identity text is ``incomplete``. Neither is
  converted to ``0``, and neither is replaced by another village's figure.
* **Provenance stays visible.** ``source`` distinguishes the SADD publisher's
  estimator (``inalogpal_sadd``) from the SDSS model/fallback calculator
  (``sdss_calculator``); ``measure_kind`` and ``label_source`` keep an
  estimate distinct from a reported need.
* **Needs are not stock.** This module reads only ``fact_needs``; it never
  joins, sums or substitutes a stock/request/delivery dataset.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .export_csv import _write_csv
from .paths import iso_now

NEEDS = "fact_needs"

ADM4 = "adm4"
ADM4_DIGITS = 10

#: Admin level a published ``admin_code`` names, keyed by bare digit count,
#: finest first. The level is a property of the code, not a guess from a row.
LEVEL_BY_DIGITS: tuple[tuple[int, str], ...] = (
    (10, "desa"),
    (7, "kecamatan"),
    (4, "kabupaten"),
    (2, "provinsi"),
)
LEVELS: tuple[str, ...] = tuple(level for _, level in LEVEL_BY_DIGITS)


def _level_of(admin_code: str) -> str:
    """Admin level a canonical ``ID``-prefixed code names, or ``""``."""
    code = _text(admin_code).upper()
    if not code.startswith("ID"):
        return ""
    digits = len(code) - 2
    for count, level in LEVEL_BY_DIGITS:
        if digits == count:
            return level
    return ""

#: Measure kinds a published row may carry; kept as an ordered tuple so the
#: API can label a group without assuming which ones exist.
MEASURE_KINDS: tuple[str, ...] = ("reported_need", "calculator_estimate", "calculated")

#: Status values. ``available`` is the only one with a numeric value.
AVAILABLE = "available"
INCOMPLETE = "incomplete"
UNAVAILABLE = "unavailable"

#: Item identity is data, not schema. These are the row fields that make two
#: item records different; none of them names a commodity.
IDENTITY_FIELDS: tuple[str, ...] = (
    "category_code",
    "item_label",
    "subgroup_code",
    "subgroup_label",
    "section",
    "horizon",
    "unit",
    "calc_unit",
    "item_unit",
)

PROVENANCE_FIELDS: tuple[str, ...] = (
    "source",
    "measure_kind",
    "label_source",
    "scenario_id",
    "calculator_version",
    "source_payload_sha256",
    "access_mode",
)

CSV_COLUMNS: tuple[str, ...] = (
    "admin_code",
    "granularity",
    "adm0",
    "adm1",
    "adm2",
    "adm3",
    "adm4",
    "desa",
    "kecamatan",
    "kabupaten",
    "provinsi",
    "disaster_type",
    "category_code",
    "item_label",
    "subgroup_code",
    "subgroup_label",
    "section",
    "source",
    "measure_kind",
    "label_source",
    "scenario_id",
    "calculator_version",
    "source_payload_sha256",
    "access_mode",
    "value",
    "unit",
    "calc_unit",
    "item_unit",
    "horizon",
    "horizon_days",
    "baseline",
    "fetched_at",
    "status",
)


class NeedsViewError(ValueError):
    """The published needs document cannot be presented without lying."""


# ---------------------------------------------------------------------------
# normalization
# ---------------------------------------------------------------------------
def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _value(value: Any) -> float | None:
    """A published quantity, or ``None``. Never coerces an absent value to 0."""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None

def _canonical_code(admin_code: Any) -> str:
    """The published form: ``ID`` followed by the code's own digits.

    Producers publish the ID-prefixed P-code while InaLogPal speaks the bare
    ``kode_wilayah``; both resolve to the same region here. A bare code of any
    declared length is prefixed but never truncated to a coarser level, so a
    province code stays a province code instead of being read as a village.
    """
    code = _text(admin_code).upper()
    if code.startswith("ID"):
        return code
    if code.isdigit() and len(code) in {count for count, _ in LEVEL_BY_DIGITS}:
        return "ID" + code
    return code


def _hierarchy(row: Mapping[str, Any], code: str) -> dict[str, str]:
    """Level codes from the row, falling back to the code's own prefix chain."""
    levels = {}
    for depth, name in ((2, "adm0"), (4, "adm1"), (6, "adm2"), (8, "adm3"), (10, "adm4")):
        declared = _text(row.get(name)).upper()
        levels[name] = declared or (code[: 2 + depth] if len(code) >= 2 + depth else "")
    return levels

def _geo(registry: Any, code: str) -> dict[str, str]:
    blank = {"desa": "", "kecamatan": "", "kabupaten": "", "provinsi": ""}
    if registry is None:
        return blank
    try:
        record = registry.get(code)
    except Exception:  # an unreadable cache must not fabricate identity
        return blank
    if record is None:
        return blank
    return {
        "desa": _text(record.desa),
        "kecamatan": _text(record.kecamatan),
        "kabupaten": _text(record.kabupaten),
        "provinsi": _text(record.provinsi),
    }


def item_record(
    row: Mapping[str, Any],
    *,
    admin_code: str,
    registry: Any = None,
) -> dict[str, Any]:
    """One published needs row as a presentation record, identity preserved."""
    value = _value(row.get("value"))
    identity_missing = [
        field for field in ("category_code", "section", "source") if not _text(row.get(field))
    ]
    if identity_missing:
        status = INCOMPLETE
    elif value is None:
        status = UNAVAILABLE
    else:
        status = AVAILABLE

    record: dict[str, Any] = {
        "admin_code": admin_code,
        "level": _level_of(admin_code),
        "granularity": _text(row.get("granularity")) or _level_of(admin_code) or ADM4,
        **_hierarchy(row, admin_code),
        **_geo(registry, admin_code),
        "disaster_type": _text(row.get("disaster_type")),
        "category_code": _text(row.get("category_code")),
        "item_label": _text(row.get("item_label")),
        "subgroup_code": _text(row.get("subgroup_code")),
        "subgroup_label": _text(row.get("subgroup_label")),
        "section": _text(row.get("section")),
        "source": _text(row.get("source")),
        "measure_kind": _text(row.get("measure_kind")),
        "label_source": _text(row.get("label_source")),
        "scenario_id": _text(row.get("scenario_id")),
        "calculator_version": _text(row.get("calculator_version")),
        "source_payload_sha256": _text(row.get("source_payload_sha256")),
        "access_mode": _text(row.get("access_mode")),
        "value": value,
        "unit": _text(row.get("unit")),
        "calc_unit": _text(row.get("calc_unit")),
        "item_unit": _text(row.get("item_unit")),
        "horizon": _text(row.get("horizon")),
        "horizon_days": row.get("horizon_days"),
        "baseline": row.get("baseline"),
        "fetched_at": _text(row.get("fetched_at")),
        "status": status,
    }
    return record


def _sort_key(record: Mapping[str, Any]) -> tuple:
    return (
        record["admin_code"],
        record["source"],
        record["section"],
        record["disaster_type"],
        record["category_code"],
        record["subgroup_code"],
        record["horizon"],
        record["fetched_at"],
    )


def index_by_region(
    document: Mapping[str, Any] | None,
    *,
    registry: Any = None,
) -> dict[str, list[dict]]:
    """Group a published document's adm4 rows by ``admin_code``.

    Coarser rows (adm1–adm3) are counted, never attributed to a village.
    """
    if not document:
        return {}
    grouped: dict[str, list[dict]] = {}
    for row in document.get("rows", []):
        code = _canonical_code(row.get("admin_code"))
        if _text(row.get("granularity")) != ADM4:
            continue
        if not code.startswith("ID") or len(code) != 2 + ADM4_DIGITS:
            continue
        grouped.setdefault(code, []).append(
            item_record(row, admin_code=code, registry=registry)
        )
    for records in grouped.values():
        records.sort(key=_sort_key)
    return grouped


def index_by_level(
    document: Mapping[str, Any] | None,
    *,
    registry: Any = None,
) -> dict[str, dict[str, list[dict]]]:
    """Group a published document's rows by (admin level, code).

    A row is filed under the level its ``admin_code`` names, so a province row
    lands under ``provinsi`` and a village row under ``desa`` and the two never
    share a bucket. A row with an unknown level is dropped, never guessed in.
    """
    grouped: dict[str, dict[str, list[dict]]] = {level: {} for level in LEVELS}
    if not document:
        return grouped
    for row in document.get("rows", []):
        code = _canonical_code(row.get("admin_code"))
        level = _level_of(code)
        if not level:
            continue
        grouped[level].setdefault(code, []).append(
            item_record(row, admin_code=code, registry=registry)
        )
    for bucket in grouped.values():
        for records in bucket.values():
            records.sort(key=_sort_key)
    return grouped



def _level_index(
    store: Any,
    document: Mapping[str, Any] | None,
    *,
    registry: Any = None,
) -> dict[str, dict[str, list[dict]]]:
    """The level index for ``document``, built once per published document."""
    by_level = getattr(store, "_nv_level_index", None)
    if by_level is None or getattr(store, "_nv_level_doc", None) is not document:
        by_level = index_by_level(document, registry=registry or _registry(store))
        try:
            store._nv_level_index = by_level
            store._nv_level_doc = document
        except Exception:
            pass
    return by_level


def _load(store: Any) -> Mapping[str, Any] | None:
    return store.read_published(NEEDS)


def _registry(store: Any) -> Any:
    return getattr(store, "registry", None)


def _hierarchy_index(store: Any) -> Any:
    """The administrative hierarchy for labelling a fallback, or ``None``.

    A missing or unreadable hierarchy only removes the *label* of a fallback;
    it never turns one code into another, so returning ``None`` is safe. It is
    loaded once per store: the hierarchy file is immutable for a process.
    """
    cached = getattr(store, "_nv_hierarchy", None)
    if cached is not None:
        return cached
    try:
        from .region_hierarchy import RegionHierarchy

        paths = getattr(store, "paths", None)
        cache_path = paths.registry / "region_hierarchy.json" if paths is not None else None
        hierarchy = RegionHierarchy.load(cache_path=cache_path)
    except Exception:
        return None
    try:
        store._nv_hierarchy = hierarchy
    except Exception:
        pass
    return hierarchy


# ---------------------------------------------------------------------------
# projections
# ---------------------------------------------------------------------------
def _document_status(document: Mapping[str, Any] | None) -> dict[str, Any]:
    if not document:
        return {
            "published": False,
            "batch_id": "",
            "payload_sha256": "",
            "published_at": "",
            "reason": "fact_needs has no published document",
        }
    meta = document.get("meta", {})
    return {
        "published": True,
        "batch_id": _text(meta.get("batch_id")),
        "payload_sha256": _text(meta.get("payload_sha256")),
        "published_at": _text(meta.get("published_at")),
    }


def _source_summary(records: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    summary: dict[str, dict[str, int]] = {}
    for record in records:
        bucket = summary.setdefault(record["source"], {})
        bucket[record["status"]] = bucket.get(record["status"], 0) + 1
    return dict(sorted(summary.items()))

def _provenance_summary(records: Sequence[Mapping[str, Any]]) -> dict[str, list[str]]:
    """Distinct provenance values present, so an estimate is never shown as fact."""
    summary: dict[str, set[str]] = {}
    for record in records:
        for field in PROVENANCE_FIELDS:
            value = record.get(field, "")
            if value:
                summary.setdefault(field, set()).add(str(value))
    return {field: sorted(values) for field, values in sorted(summary.items())}


def _catalog(records: Iterable[Mapping[str, Any]]) -> list[dict[str, str]]:
    """Distinct items actually present, ordered by code. Never a fixed list."""
    seen: dict[str, dict[str, str]] = {}
    for record in records:
        code = record["category_code"]
        if not code:
            continue
        entry = seen.setdefault(
            code,
            {
                "category_code": code,
                "item_label": record["item_label"],
                "unit": record["item_unit"] or record["calc_unit"],
            },
        )
        if not entry["item_label"] and record["item_label"]:
            entry["item_label"] = record["item_label"]
    return [seen[code] for code in sorted(seen)]


def _sections(records: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Distinct ``(source, section, measure_kind)`` groups actually present."""
    seen: dict[tuple[str, str, str], int] = {}
    for record in records:
        key = (record["source"], record["section"], record["measure_kind"])
        seen[key] = seen.get(key, 0) + 1
    return [
        {"source": source, "section": section, "measure_kind": kind, "rows": rows}
        for (source, section, kind), rows in sorted(seen.items())
    ]
#: Label of an admin level as shown in a UI.
LEVEL_LABEL: dict[str, str] = {
    "desa": "Desa",
    "kecamatan": "Kecamatan",
    "kabupaten": "Kabupaten/Kota",
    "provinsi": "Provinsi",
}

#: How a village's *own* level differs from the level a figure came from.
FALLBACK_MARK: dict[str, str] = {
    "desa": "data asli desa ini",
    "kecamatan": "data tingkat kecamatan induk",
    "kabupaten": "data tingkat kabupaten/kota induk",
    "provinsi": "data tingkat provinsi induk",
}

LEVEL_ORDER: tuple[str, ...] = ("desa", "kecamatan", "kabupaten", "provinsi")


def _name_index(hierarchy: Any) -> dict[str, dict[str, str]]:
    """``level -> code -> name`` from a ``RegionHierarchy`` or a plain document."""
    out: dict[str, dict[str, str]] = {}
    if hierarchy is None:
        return out
    if hasattr(hierarchy, "codes") and hasattr(hierarchy, "name"):
        for level in LEVEL_ORDER:
            out[level] = {
                code: _text(hierarchy.name(code))
                for code in hierarchy.codes(level)
            }
        return out
    if isinstance(hierarchy, Mapping):
        for level, bucket in hierarchy.get("levels", {}).items():
            out[str(level)] = {str(code): _text(name) for code, name in (bucket or {}).items()}
        return out
    for level in LEVEL_ORDER:
        out[level] = {
            code: _text(hierarchy.name(code))
            for code in hierarchy.codes(level)
        }


def _level_names(names: Mapping[str, Mapping[str, str]], level: str, code: str) -> dict[str, str]:
    """The registry identity of one level's code, blank when unknown."""
    blank = {"desa": "", "kecamatan": "", "kabupaten": "", "provinsi": ""}
    bucket = names.get(level) or {}
    if level not in bucket and bucket is not None:
        # A mapping may be keyed by level only for the levels it knows.
        pass
    return {key: bucket.get(code, "") for key in blank}


def _descend(hierarchy: Any, code: str) -> list[tuple[str, str]]:
    """``(level, code)`` of every known ancestor, finest first.

    An ancestor is a code the boundary hierarchy actually contains, at the
    level its digit count declares. A code the hierarchy does not hold yields
    nothing — no prefix is guessed, so a village can never be treated as its
    kabupaten because of string similarity.
    """
    if isinstance(hierarchy, Mapping) and not hasattr(hierarchy, "ancestors"):
        # A bare ``{"kecamatan": "ID1101022", ...}`` mapping: levels given by
        # their own keys, nothing is inferred beyond the key itself.
        out = []
        for level in LEVEL_ORDER[1:]:
            value = _text(hierarchy.get(level))
            if value:
                out.append((level, value))
        return out

    from .region_hierarchy import RegionHierarchy

    if isinstance(hierarchy, RegionHierarchy):
        return list(hierarchy.ancestors(code).items())
    if hierarchy is None:
        return []
    if hasattr(hierarchy, "ancestors"):
        try:
            return list(hierarchy.ancestors(code).items())
        except Exception:
            return []
    return []


def _local_block(code: str, records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The ``local`` block: the requested region's own records or an empty list."""
    return {
        "admin_code": code,
        "level": _level_of(code),
        "items": list(records),
        "items_total": len(records),
        "items_available": sum(1 for r in records if r["status"] == AVAILABLE),
        "items_incomplete": sum(1 for r in records if r["status"] == INCOMPLETE),
        "items_unavailable": sum(1 for r in records if r["status"] == UNAVAILABLE),
        "by_source": _source_summary(records),
        "sections": _sections(records),
        "provenance": _provenance_summary(records),
        "item_catalog": _catalog(records),
    }


def _fallback_block(
    choice: Mapping[str, Any],
    *,
    requested: str,
    names: Mapping[str, Mapping[str, str]],
) -> dict[str, Any]:
    """Describe the level the answer came from, at that level's own identity."""
    level = str(choice.get("level") or "")
    ancestor = str(choice.get("admin_code") or "")
    records = list(choice.get("items") or [])
    return {
        "fallback": True,
        "requested_code": requested,
        "requested_level": _level_of(requested),
        "attributed_to": ancestor,
        "level": level,
        "level_label": LEVEL_LABEL.get(level, level),
        "granularity": str(choice.get("granularity") or ""),
        "origin_name": _text((names or {}).get(level, {}).get(ancestor)),
        "items": records,
        "items_total": len(records),
        "items_available": sum(1 for r in records if r["status"] == AVAILABLE),
        "items_incomplete": sum(1 for r in records if r["status"] == INCOMPLETE),
        "items_unavailable": sum(1 for r in records if r["status"] == UNAVAILABLE),
        "period": _period_summary(records),
        "provenance": _provenance_summary(records),
        "note": (
            "nearest level with published rows; shown at its own level, never "
            "copied down or re-coded into the requested region"
        ),
    }


def village_needs(
    store: Any,
    admin_code: str,
    *,
    registry: Any = None,
    hierarchy: Any = None,
) -> dict[str, Any]:
    """Every published needs record for one region, or an explicit absence.

    Resolution order is **DESA -> KECAMATAN -> KABUPATEN/KOTA -> PROVINSI**: the
    nearest *level* that has published rows for a region of this village wins,
    and the answer is reported at that level, with its own origin code and
    names. A kecamatan figure is never relabelled into a village, and no code is
    ever rewritten, truncated or padded in order to reach it.

    * **A village never receives a coarser number.** The published rows keep
      their own ``admin_code``; the requesting region is only the key the search
      starts from.
    * **A level with no rows is ``unavailable``, not zero-filled.** The
      absent-everywhere case is ``no_records`` with an empty list.
    * **An unusable code is ``unavailable``, never resolved by string shape.**
    """
    code = _canonical_code(admin_code)
    if not code:
        empty = _local_block("", [])
        return {
            "admin_code": code,
            "level": "",
            "granularity": "",
            "status": "unavailable",
            "reason": "unusable admin code",
            "local": empty,
            "items": [],
            "fallback": None,
            "resolved_admin_code": "",
            "resolved_level": "",
            "unavailable_reason": "unusable admin code",
        }

    document = _load(store)
    owner = registry or _registry(store)
    resolved = hierarchy if hierarchy is not None else _hierarchy_index(store)
    by_level = _level_index(store, document, registry=owner)
    names = _name_index(resolved)

    requested_level = _level_of(code)
    own_records = by_level.get(requested_level, {}).get(code, [])

    # Desa rows first: the village's own catalog, at the village's own code.
    choice: dict[str, Any] | None = None
    if own_records:
        choice = {"level": "desa", "admin_code": code, "granularity": own_records[0].get("granularity", ""), "items": own_records}
    else:
        # Real hierarchy only — never a guessed prefix chain, never a name match.
        # The first *level* with published rows wins; that row's own code is the
        # identity it is attributed to.
        for level, ancestor in _descend(resolved, code):
            # Keyed by the ancestor code itself, so a province row never lands
            # on a kabupaten just because both sit in the same chain.
            records = by_level.get(level, {}).get(ancestor, [])
            if not records:
                continue
            choice = {"level": level, "admin_code": ancestor, "granularity": records[0].get("granularity", ""), "items": records}
            break

    fallback = None
    if choice and choice["level"] != requested_level:
        fallback = _fallback_block(choice, requested=code, names=names)
    # ``status`` describes the *requesting* region: published only when it has
    # its own rows. A village served by a kecamatan is still not published.
    status = "published" if own_records else "no_records"

    # ``local`` is ALWAYS the requesting region's own records. When the village
    # has none, ``local`` is empty and the coarser rows live only in
    # ``fallback.items``, where they stay labelled at their own level.
    local_block = _local_block(code, own_records)
    top = {k: v for k, v in local_block.items() if k not in ("admin_code", "level")}
    top.pop("items", None)
    top["items"] = list(own_records)  # a village's own rows only, never an ancestor's
    return {
        "admin_code": code,
        "level": _level_of(code),
        "granularity": (choice or {}).get("granularity", ""),
        "status": status,
        "document": _document_status(document),
        "local": local_block,
        **top,
        "fallback": fallback,
        "resolved_admin_code": (choice or {}).get("admin_code", ""),
        "resolved_level": (choice or {}).get("level", ""),
    }


def needs_overview(store: Any, *, registry: Any = None) -> dict[str, Any]:
    """Per-village needs with no cross-village merge.

    Two villages stay two entries. Totals are intentionally absent: a sum over
    villages or over commodities of different units would be a fabricated
    figure, so the caller aggregates only what it can justify.
    """
    document = _load(store)
    grouped = index_by_region(document, registry=registry or _registry(store))
    regions = []
    for code in sorted(grouped):
        records = grouped[code]
        geo = _geo(registry or _registry(store), code)
        regions.append(
            {
                "admin_code": code,
                "level": records[0]["level"],
                "granularity": records[0]["granularity"],
                **_hierarchy(records[0], code),
                **geo,
                "items_total": len(records),
                "items_available": sum(1 for r in records if r["status"] == AVAILABLE),
                "items_incomplete": sum(1 for r in records if r["status"] == INCOMPLETE),
                "items_unavailable": sum(1 for r in records if r["status"] == UNAVAILABLE),
                "by_source": _source_summary(records),
                "provenance": _provenance_summary(records),
                "item_catalog": _catalog(records),
            }
        )
    published_codes = sorted(grouped)
    return {
        "status": "published" if document else "unavailable",
        "document": _document_status(document),
        "regions_total": len(regions),
        "regions": regions,
        "region_codes": published_codes,
    }


def _period_summary(records: Sequence[Mapping[str, Any]]) -> dict[str, list[str]]:
    """Distinct source dates and method kinds, so a reader sees what it is."""
    periods = sorted({r["fetched_at"] for r in records if r.get("fetched_at")})
    kinds = sorted({r["measure_kind"] for r in records if r.get("measure_kind")})
    return {"fetched_at": periods, "measure_kind": kinds}


def fallback_for(
    store: Any,
    admin_code: str,
    *,
    registry: Any = None,
    hierarchy: Any = None,
) -> dict[str, Any] | None:
    """The nearest published coarser region that contains ``admin_code``.

    Walks the code's own ancestor chain (kecamatan -> kabupaten -> provinsi) and
    returns the first ancestor that carries published rows, wrapped with its own
    level, origin code, period and provenance. The records are never relabelled
    as the requested region: ``attributed_to`` is the ancestor and
    ``requested_code`` is the village, so a fallback is always visibly *not the
    village*. Display-only; the allocation model never reads this.
    """
    code = _canonical_code(admin_code)
    if not code:
        return None
    from .region_hierarchy import fallback_chain

    document = _load(store)
    by_level = _level_index(store, document, registry=registry or _registry(store))
    resolved = hierarchy if hierarchy is not None else _hierarchy_index(store)
    seen_keys: set[tuple[str, str, str, str]] = set()
    merged_records: list[dict[str, Any]] = []
    sources: list[dict[str, Any]] = []
    for ancestor in fallback_chain(code):
        level = _level_of(ancestor)
        if not level:
            continue
        records = by_level.get(level, {}).get(ancestor, [])
        if not records:
            continue
        name = resolved.name(ancestor) if resolved is not None else ""
        taken = 0
        for rec in records:
            key = (
                str(rec.get("category_code", "")),
                str(rec.get("subgroup_code", "")),
                str(rec.get("horizon", "")),
                str(rec.get("section", "")),
            )
            if key in seen_keys:
                continue
            seen_keys.add(key)
            taken += 1
            stamped = dict(rec)
            stamped["level"] = level
            stamped["origin_name"] = name
            stamped["attributed_to"] = ancestor
            merged_records.append(stamped)
        if taken:
            sources.append(
                {
                    "admin_code": ancestor,
                    "name": name,
                    "level": level,
                    "level_label": LEVEL_LABEL.get(level, level),
                    "granularity": records[0].get("granularity", ""),
                    "rows": taken,
                }
            )
    if merged_records:
        primary = sources[0]
        return {
            "fallback": True,
            "requested_code": code,
            "attributed_to": primary["admin_code"],
            "level": primary["level"],
            "granularity": primary["granularity"],
            "origin_name": primary["name"],
            "sources": sources,
            "items": merged_records,
            "items_total": len(merged_records),
            "items_available": sum(1 for r in merged_records if r["status"] == AVAILABLE),
            "items_unavailable": sum(1 for r in merged_records if r["status"] == UNAVAILABLE),
            "period": _period_summary(merged_records),
            "provenance": _provenance_summary(merged_records),
            "note": (
                "nearest published ancestor per item from desa upward; each row keeps "
                "its own admin level and is never copied down to the requested village"
            ),
        }
    return None


def needs_records(store: Any, *, registry: Any = None) -> list[dict]:
    """Flat record list for CSV/disk, each row keeping its own village."""
    grouped = index_by_region(_load(store), registry=registry or _registry(store))
    rows = [record for code in sorted(grouped) for record in grouped[code]]
    rows.sort(key=_sort_key)
    return rows


def _csv_row(record: Mapping[str, Any]) -> dict[str, Any]:
    row = dict(record)
    # ``None`` is written as an empty cell by ``_write_csv``; it is never 0.
    return {column: row.get(column, "") for column in CSV_COLUMNS}


def export_needs_csv(store: Any, destination: Path) -> dict[str, Any]:
    """Write the dynamic needs view to CSV plus a reproducible sidecar."""
    document = _load(store)
    if not document:
        raise NeedsViewError(f"{NEEDS} has not been published; nothing to export")
    records = needs_records(store)
    rows = [_csv_row(record) for record in records]
    text = _write_csv(rows, list(CSV_COLUMNS))
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(text, encoding="utf-8", newline="")

    source_docs = {
        source: {
            "published": True,
            "rows": sum(
                1 for record in records if record["source"] == source
            ),
        }
        for source in sorted({record["source"] for record in records})
    }
    stamp = {
        "view": "needs_dynamic",
        "csv": destination.name,
        "rows": len(rows),
        "columns": list(CSV_COLUMNS),
        "item_catalog": _catalog(records),
        "regions": sorted({record["admin_code"] for record in records}),
        # The registry identity each code resolves to, so a reader of the
        # sidecar alone can tell which village ``ID1101022001`` is.
        "region_identity": _region_identity(records),
        "sources": source_docs,
        "status_counts": _status_counts(records),
        "document": _document_status(document),
        "csv_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "exported_at": iso_now(),
    }
    destination.with_suffix(destination.suffix + ".meta.json").write_text(
        json.dumps(stamp, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return stamp


def _region_identity(records: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, str]]:
    """``admin_code`` -> the four registry names its records carry."""
    identity: dict[str, dict[str, str]] = {}
    for record in records:
        identity.setdefault(
            record["admin_code"],
            {field: record[field] for field in ("desa", "kecamatan", "kabupaten", "provinsi")},
        )
    return dict(sorted(identity.items()))


def _status_counts(records: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for record in records:
        counts[record["status"]] = counts.get(record["status"], 0) + 1
    return dict(sorted(counts.items()))
