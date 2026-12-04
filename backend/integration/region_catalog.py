"""Dynamic per-region SADD coverage, kept separate by admin level.

The catalog is **grown from the published store**, never hardcoded. Every entry
comes from a row the publisher actually emitted, so a publisher that adds or
removes a village (or a whole commodity) changes this module without a code edit
here. Two facts are never conflated:

* **Different admin levels never merge.** A province/kabupaten/kecamatan figure
  and a village figure are separate observations; a coarser code is never bound
  to a village and never back-filled into one. A region with no rows at its own
  level is reported ``unavailable``; it is never filled from a deeper level.
* **Missing is not zero.** A region with no rows is ``unavailable`` (JSON
  ``null``), never ``0``; an item present but with no value is ``unavailable`` at
  the item level. Nothing here sums across regions or across units.

The module reads only ``fact_needs`` through :mod:`integration.needs_view`, so it
inherits that adapter's region separation, provenance retention and
"unavailable ≠ 0" guarantees.
"""

from __future__ import annotations

from typing import Any, Mapping

from . import needs_view

#: Admin level a code names, keyed by the digit count of its bare code, finest
#: first. ``ID`` + digits -> the matching level.
LEVEL_BY_DIGITS: tuple[tuple[int, str], ...] = (
    (10, "desa"),
    (7, "kecamatan"),
    (4, "kabupaten"),
    (2, "provinsi"),
)

LEVELS: tuple[str, ...] = tuple(level for _, level in LEVEL_BY_DIGITS)

#: Format token for each level, matching ``fact_needs``' ``granularity``.
GRANULARITY_BY_LEVEL: dict[str, str] = {
    "desa": "adm4",
    "kecamatan": "adm3",
    "kabupaten": "adm2",
    "provinsi": "adm1",
}

AVAILABLE = needs_view.AVAILABLE
UNAVAILABLE = needs_view.UNAVAILABLE
INCOMPLETE = needs_view.INCOMPLETE


class RegionCatalogError(ValueError):
    """The published document cannot be presented as coverage without lying."""


def level_of(admin_code: Any) -> str:
    """Admin level a published ``admin_code`` names, or ``""`` when unusable."""
    code = needs_view._text(admin_code).upper()
    if not code.startswith("ID"):
        return ""
    digits = len(code) - 2
    for count, level in LEVEL_BY_DIGITS:
        if digits == count:
            return level
    return ""


def _region_record(row: Mapping[str, Any]) -> dict[str, Any]:
    """One published row resolved to its own region at its own level."""
    code = needs_view._canonical_code(row.get("admin_code") or row.get("adm4"))
    level = level_of(code) or needs_view._text(row.get("granularity"))
    return {
        "admin_code": code,
        "level": level,
        "granularity": GRANULARITY_BY_LEVEL.get(level, needs_view._text(row.get("granularity"))),
    }


def _item_status(records: list[Mapping[str, Any]]) -> str:
    """Aggregate item status for a region: available only if every item is."""
    if not records:
        return UNAVAILABLE
    statuses = {r.get("status") for r in records}
    if statuses == {AVAILABLE}:
        return AVAILABLE
    if INCOMPLETE in statuses:
        return INCOMPLETE
    return UNAVAILABLE


def catalog(document: Mapping[str, Any] | None, *, registry: Any = None) -> dict[str, Any]:
    """Every region the published document actually carries, split by level.

    A row is attributed to the level its ``admin_code`` names; a village code
    lands under ``desa`` and a province code under ``provinsi`` and the two never
    share a bucket. A level with no rows is reported empty, not fabricated.
    """
    by_level: dict[str, dict[str, dict[str, Any]]] = {level: {} for level in LEVELS}
    if not document:
        return {
            "status": UNAVAILABLE,
            "reason": "fact_needs has no published document",
            "levels": {level: {} for level in LEVELS},
            "counts": {level: 0 for level in LEVELS},
        }

    for row in document.get("rows", []):
        region = _region_record(row)
        code, level = region["admin_code"], region["level"]
        if not code or level not in by_level:
            # An unusable or unknown-level code is skipped, never guessed into a
            # bucket: a wrong level is a wrong place.
            continue
        record = needs_view.item_record(row, admin_code=code, registry=registry)
        entry = by_level[level].setdefault(
            code,
            {
                "admin_code": code,
                "level": level,
                "granularity": region["granularity"],
                **needs_view._geo(registry, code),
                "_records": [],
            },
        )
        entry["_records"].append(record)

    levels_out: dict[str, dict[str, Any]] = {}
    counts: dict[str, int] = {}
    for level in LEVELS:
        regions = by_level[level]
        built: dict[str, Any] = {}
        for code in sorted(regions):
            entry = regions[code]
            records = entry.pop("_records")
            items = {r["category_code"] for r in records if r["category_code"]}
            built[code] = {
                **entry,
                "items_total": len(items),
                "items_available": sum(1 for r in records if r["status"] == AVAILABLE),
                "items_incomplete": sum(1 for r in records if r["status"] == INCOMPLETE),
                "items_unavailable": sum(1 for r in records if r["status"] == UNAVAILABLE),
                "item_codes": sorted(items),
                "status": _item_status(records),
            }
        levels_out[level] = built
        counts[level] = len(built)

    return {
        "status": "published",
        "document": needs_view._document_status(document),
        "levels": levels_out,
        "counts": counts,
    }


def coverage(
    document: Mapping[str, Any] | None,
    *,
    registry: Any = None,
    hierarchy: Any = None,
) -> dict[str, Any]:
    """Coverage by level, plus the *absent* levels the publisher did not reach.

    ``missing`` names each level with no rows and why: it is explicitly
    ``unavailable`` rather than an implicit zero, so a reader can see the gap.
    When ``hierarchy`` is supplied, ``geographic`` reports how many villages are
    reachable through their own or an ancestor's rows, distinct from ``local``
    (villages with their own rows, i.e. ``counts["desa"]``).
    """
    report = catalog(document, registry=registry)
    report["local"] = {"counts": dict(report.get("counts", {}))}
    report["geographic"] = _geographic(document, hierarchy)
    if report["status"] == UNAVAILABLE:
        return {
            **report,
            "missing": {level: "document unavailable" for level in LEVELS},
        }
    missing = {
        level: "no rows published at this level"
        for level in LEVELS
        if report["counts"].get(level, 0) == 0
    }
    report["missing"] = missing
    report["national"] = False
    report["note"] = (
        "coverage lists only regions with published rows at their own admin "
        "level; levels are kept separate and a gap is reported, never zero-filled"
    )
    return report


def _geographic(document: Mapping[str, Any] | None, hierarchy: Any) -> dict[str, Any] | None:
    """Villages reachable through their own *or* an ancestor's published rows.

    Two coverages are kept apart. *Local* is a village with its own published
    rows (``counts`` from :func:`catalog`). *Geographic* is a village whose needs
    are answerable at all: it has local rows, or its kecamatan/kabupaten/provinsi
    has rows the reader may fall back to. The walk is over the real hierarchy the
    boundary file names, not over code prefixes, so a village is only reached
    through an ancestor that actually exists for it.
    """
    if hierarchy is None or not hasattr(hierarchy, "codes"):
        return None
    provinces = set(hierarchy.codes("provinsi"))
    kabupaten = set(hierarchy.codes("kabupaten"))
    kecamatan = set(hierarchy.codes("kecamatan"))
    desa = hierarchy.codes("desa")
    present = _present_codes(document)
    reachable = sorted(
        code for code in desa if code in present or _ancestor_present(code, present)
    )
    return {
        "villages_mapped": len(desa),
        "villages_reachable": len(reachable),
        "villages_local": sum(1 for code in desa if code in present),
        "villages_unreachable": len(desa) - len(reachable),
        "provinces_mapped": len(provinces),
        "kabupaten_mapped": len(kabupaten),
        "kecamatan_mapped": len(kecamatan),
        "reachable_codes": reachable,
    }


def _present_codes(document: Mapping[str, Any] | None) -> set[str]:
    """Every canonical ``admin_code`` the document publishes at its own level."""
    codes: set[str] = set()
    for row in (document or {}).get("rows", []):
        region = _region_record(row)
        if region["admin_code"] and region["level"]:
            codes.add(region["admin_code"])
    return codes


def _ancestor_present(code: str, present: set[str]) -> bool:
    """True when any ancestor of ``code`` carries published rows at its level."""
    from .region_hierarchy import fallback_chain

    return any(ancestor in present for ancestor in fallback_chain(code))
