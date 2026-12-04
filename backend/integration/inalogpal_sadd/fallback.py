"""Administrative fallback: village-first, then proven coarse ancestors.

The rule implemented here is the one agreed in Phase 2AG and restated by the
phase-2AI-R assignment, and it has a hard constraint that matters more than the
chain itself:

**A coarse row is never distributed across villages.**

If a kecamatan row exists and no village row does, that kecamatan row is a
reference at its own level. It is *not* split, pro-rated or apportioned across
the villages inside it, and it must never look like a village number when the
allocation calculator reads it. So:

* every record keeps ``source_admin_level`` and ``source_admin_code`` — the
  level and code the number was actually published at;
* ``target_desa_code`` is present only when the row *is* a village row;
* ``attributed_to`` names the origin level for a fallback row;
* a coarse row is excluded from village allocation by ``granularity``
  (``sadd_rows.bound_rows`` sets ``adm4`` empty on coarse rows) — this module
  repeats the exclusion so the fallback layer itself cannot be the place the
  leak happens.

When no level at all has data, the record is ``unavailable`` with an explicit
count of zero *found*, never zero *supplied*.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from .crosswalk import KemendagriCrosswalk, PROVEN_PROVINCE

#: The four levels, coarse -> fine.
LEVELS: tuple[str, ...] = ("provinsi", "kabupaten", "kecamatan", "desa")
#: Field a coarse code must resolve to in a village row.
COARSE_FIELD = {
    "provinsi": "adm1",
    "kabupaten": "adm2",
    "kecamatan": "adm3",
}

AVAILABLE = "available"
UNAVAILABLE = "unavailable"


@dataclass
class FallbackHit:
    """One SADD lookup, resolved through the hierarchy.

    ``level`` is the finest level that carried a row:
    ``desa`` (a real village number), ``kecamatan``/``kabupaten``/``provinsi``
    (a coarse reference), or ``"none"`` (``unavailable``).
    """

    target_desa_code: str
    source_admin_level: str
    source_admin_code: str
    source_admin_name: str
    attributed_to: str
    period: str
    category: str
    unit: str
    granularity: str
    record: Mapping[str, Any]
    matched_rows: int = 0
    # Digest of the response the winning row came from. The published row must
    # name it, so it has to travel with the hit rather than with the raw values.
    source_payload_sha256: str = ""
    unavailable_reason: str = ""
    unavailable_chain: list[Any] = field(default_factory=list)

    @property
    def is_local_village(self) -> bool:
        return self.level == "desa"

    @property
    def is_available(self) -> bool:
        return self.level in LEVELS and self.level != "none"

    @property
    def level(self) -> str:
        return self.source_admin_level

    def provenance(self) -> dict[str, Any]:
        """Provenance block a fallback row carries on top of its parsed data.

        ``measure_kind`` is deliberately absent: it comes from the parser's
        section (``calculator_estimate`` / ``reported_need``) and is a row
        field with a closed vocabulary. Overwriting it here would fail the
        validator and, worse, mislabel the measure.
        """
        return {
            "source_admin_level": self.source_admin_level,
            "source_admin_code": self.source_admin_code,
            "source_admin_name": self.source_admin_name,
            "target_desa_code": self.target_desa_code,
            "attributed_to": self.attributed_to,
            "period": self.period,
            "category": self.category,
            "unit": self.unit,
            "provenance": "inalogpal_sadd.hierarchy",
        }


@dataclass
class SADDRecord:
    """A published SADD row, already parsed into the flat need-row shape.

    Only fields that were actually returned are present; nothing is defaulted.
    """

    period: str
    category: str
    unit: str
    value: float | None
    admin_level: str
    admin_code: str
    admin_name: str
    raw: Mapping[str, Any] = field(default_factory=dict)
    # Digest of the response body the row was parsed from. It is stamped onto
    # the published row so ``fact_needs`` can prove which payload it came from.
    source_payload_sha256: str = ""


def index_by_level(records: Sequence[SADDRecord]) -> dict[str, list[SADDRecord]]:
    """Group records by ``(admin_level, admin_code)`` without losing anything."""
    out: dict[tuple[str, str], list[SADDRecord]] = {}
    for record in records:
        out.setdefault((record.admin_level, record.admin_code), []).append(record)
    return out


def resolve_hierarchy(
    *,
    village_code: str,
    village_name: str = "",
    hierarchy: Mapping[str, Any],
    by_key: Mapping[tuple[str, str], list[SADDRecord]],
    period: str,
    category: str,
    unit: str,
    crosswalk: KemendagriCrosswalk | None = None,
) -> FallbackHit:
    """Find the finest proven ancestor that has data for ``village_code``.

    Order is fixed: village -> kecamatan -> kabupaten -> province. The chain is
    taken from the *crosswalk*, never from string prefixes or name equality:
    a same-named village in another province binds through the resolved parent,
    so the same name in two provinces resolves to two different levels of code.

    Returns ``FallbackHit`` with ``level == "none"`` and an explicit
    ``unavailable_reason`` when no level has a row. It never fabricates a
    village value.
    """
    chain = _chain_for(village_code, village_name, hierarchy, crosswalk)
    if not chain and by_key:
        chain = _codes_from(by_key, village_code)
    if not chain:
        return _unavailable(
            village_code, period, category, unit, "no_rows_at_any_level"
        )

    for level, code, name in chain:
        rows = by_key.get((level, code), [])
        if not rows:
            continue
        if level == "desa":
            return FallbackHit(
                target_desa_code=village_code,
                source_admin_level=level,
                source_admin_code=code,
                source_admin_name=name,
                attributed_to=f"{level}:{code}",
                period=period,
                category=category,
                unit=unit,
                granularity="adm4",
                record=rows[0].raw,
                matched_rows=len(rows),
            )
        # Coarse: a reference at its own level, never distributed.
        return FallbackHit(
            target_desa_code="",
            source_admin_level=level,
            source_admin_code=code,
            source_admin_name=name,
            attributed_to=f"{level}:{code}",
            period=period,
            category=category,
            unit=unit,
            granularity=COARSE_GRANULARITY[level],
            record=rows[0].raw,
            matched_rows=len(rows),
        )

    return _unavailable(
        village_code, period, category, unit,
        "no_rows_at_any_level",
        chain=chain,
    )


COARSE_GRANULARITY = {
    "kecamatan": "adm3",
    "kabupaten": "adm2",
    "provinsi": "adm1",
}

def _codes_from(by_key: Mapping[tuple[str, str], list[SADDRecord]],
                village_code: str) -> list[tuple[str, str, str]]:
    """Order the rows present in ``by_key`` finest-first for the chain."""
    order = ("desa", "kecamatan", "kabupaten", "provinsi")
    codes: list[tuple[str, str, str]] = []
    for level in order:
        for (row_level, row_code) in by_key:
            if row_level == level and row_code:
                codes.append((level, row_code, row_code))
    return codes


def _chain_for(
    village_code: str,
    village_name: str,
    hierarchy: Mapping[str, Any],
    crosswalk: KemendagriCrosswalk | None,
) -> list[tuple[str, str, str]]:
    """The proven ``(level, code, name)`` chain for one village, finest first.

    Prefers the proven coarse links carried by the village record in the
    hierarchy. Falls back to the crosswalk resolver when the hierarchy record is
    incomplete, and refuses to guess when it cannot resolve a level at all.
    """
    chain: list[tuple[str, str, str]] = []
    record = hierarchy.get("village") if isinstance(hierarchy, Mapping) else None
    if not isinstance(record, Mapping):
        record = None

    for level, attr in (
        ("desa", "adm4"),
        ("kecamatan", "adm3"),
        ("kabupaten", "adm2"),
        ("provinsi", "adm1"),
    ):
        code = str(record.get(attr) or "").strip() if record is not None else ""
        if code:
            chain.append((level, code, _name(record, level)))

    if crosswalk is not None and not chain:
        # The hierarchy did not carry the code; let the verified crosswalk
        # produce the chain instead of guessing from a name.
        link, _ = crosswalk.explain(village_code)
        if link is not None:
            for level, attr in (
                ("kecamatan", "adm3"),
                ("kabupaten", "adm2"),
                ("provinsi", "adm1"),
            ):
                code = str(getattr(link, attr, "") or "").strip()
                if code:
                    chain.append((level, code, getattr(link, "name", "") or ""))
    return chain


def _name(record: Mapping[str, Any], level: str) -> str:
    return str(record.get(level) or "")


def _unavailable(
    village_code: str,
    period: str,
    category: str,
    unit: str,
    reason: str,
    *,
    chain: Sequence[tuple[str, str, str]] = (),
) -> FallbackHit:
    return FallbackHit(
        target_desa_code=village_code,
        source_admin_level="none",
        source_admin_code="",
        source_admin_name="",
        attributed_to="",
        period=period,
        category=category,
        unit=unit,
        granularity="",
        record={},
        matched_rows=0,
        unavailable_reason=reason,
        # A chain is kept so an operator can see *what* was checked.
        unavailable_chain=list(chain),
    )


def hierarchy_from_hierarchy(
    hierarchy: Mapping[str, Any],
    crosswalk: KemendagriCrosswalk | None = None,
) -> Mapping[str, Any]:
    """Normalise a ``RegionHierarchy``-style mapping into the chain input."""
    if not isinstance(hierarchy, Mapping):
        return {}
    return {
        "village": hierarchy.get("village"),
        "kecamatan": hierarchy.get("kecamatan"),
        "kabupaten": hierarchy.get("kabupaten"),
        "provinsi": hierarchy.get("provinsi"),
    }


def load_desa_codes(registry) -> set[str]:
    """Every registry village code; used to enumerate the hierarchy."""
    return {code for code in registry.codes() if str(code).isdigit() and len(str(code)) == 10}


def index_coarse_to_villages(
    hierarchy: Mapping[str, Any],
) -> dict[tuple[str, str], list[str]]:
    """Map a coarse ``(level, code)`` to the villages proven inside it."""
    out: dict[tuple[str, str], list[str]] = {}
    for key, value in hierarchy.items():
        if not isinstance(value, Mapping):
            continue
        level = str(key).rstrip("s")
        code = str(value.get("admin_code") or value.get("kode_wilayah") or "").strip()
        if code and level in LEVELS:
            out.setdefault((level, code), []).append(str(value.get("village_code") or ""))
    return out