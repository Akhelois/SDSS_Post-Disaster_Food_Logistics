"""Authoritative administrative hierarchy: desa -> kecamatan -> kabupaten -> provinsi.

Built from the repository's own boundary file (``batas_desa/IDN_Final_WGS84``),
the same source :mod:`integration.registry` trusts for village identity. Every
code is taken from the file, never invented, so a partial ``P-code`` can be
resolved to the region that actually contains it rather than a guessed ancestor.

The hierarchy is used **only** to label a fallback: when a publication carries no
rows for a village, the nearest ancestor level that *does* have rows can be shown
as a clearly-marked fallback, tagged with its own level and origin code. It is
never copied down and never attributed to the village, and it is deliberately
kept out of the allocation maths (see :mod:`services.region_allocation`).

Rows are kept separate per level: a province name is stored as a province, so a
kabupaten lookup can never be answered with a province name by mistake.
"""

from __future__ import annotations

import os
from typing import Any, Iterable, Mapping

HIERARCHY_LEVELS: tuple[str, ...] = ("provinsi", "kabupaten", "kecamatan", "desa")

#: Digit count of the bare (``ID``-stripped) code at each level.
DIGITS_BY_LEVEL: dict[str, int] = {
    "provinsi": 2,
    "kabupaten": 4,
    "kecamatan": 7,
    "desa": 10,
}

#: Finest first: the order a fallback walks *outwards* through, i.e. from a
#: village up toward its province.
FALLBACK_ORDER: tuple[str, ...] = ("desa", "kecamatan", "kabupaten", "provinsi")


class RegionHierarchyError(ValueError):
    """The hierarchy cannot be built without inventing a region."""


def level_of(admin_code: Any) -> str:
    """Level a canonical ``ID``-prefixed code names, or ``""`` when unusable.

    Kept length-based on purpose: it must agree with :mod:`integration.needs_view`
    and declare nothing about the region beyond how many digits its code has.
    """
    code = "" if admin_code is None else str(admin_code).strip().upper()
    if not code.startswith("ID"):
        return ""
    digits = len(code) - 2
    for level, count in DIGITS_BY_LEVEL.items():
        if digits == count:
            return level
    return ""


def canonical(admin_code: Any) -> str:
    """``ID``-prefixed, upper-cased form of a code of any declared length."""
    code = "" if admin_code is None else str(admin_code).strip().upper()
    if not code:
        return ""
    if code.startswith("ID"):
        return code
    if code.isdigit():
        return "ID" + code
    return code


def _digits(admin_code: Any) -> str:
    return canonical(admin_code)[2:]


def ancestor_codes(admin_code: Any) -> dict[str, str]:
    """Every level's canonical code derived from ``admin_code``'s digits.

    A ten-digit village code yields itself at ``desa`` and its 7/4/2-digit
    prefixes at the coarser levels. Prefixes that are too short to reach a level
    are simply absent — never padded, never guessed.
    """
    digits = _digits(admin_code)
    chain: dict[str, str] = {}
    for level, count in DIGITS_BY_LEVEL.items():
        if len(digits) >= count:
            chain[level] = "ID" + digits[:count]
    return chain


def fallback_chain(admin_code: Any) -> list[str]:
    """Ancestor codes from the code's own level *upwards*, excluding itself.

    Ordered finest-to-coarsest. Empty for an unusable code.
    """
    chain = ancestor_codes(admin_code)
    own = level_of(admin_code)
    if not own:
        return []
    start = FALLBACK_ORDER.index(own)
    return [chain[level] for level in FALLBACK_ORDER[start + 1:] if level in chain]


def _load_rows(source: str | os.PathLike[str] | None = None) -> Iterable[Mapping[str, Any]]:
    """Rows of the boundary file, selected columns only.

    The parquet is the primary source; the shapefile is a fallback when pyarrow
    is unavailable. A missing column is an error: a partial hierarchy would let
    a kabupaten quietly answer for a province.
    """
    import pandas as pd

    if source is not None:
        path = str(source)
    else:
        from .paths import BACKEND_DIR

        base = BACKEND_DIR / "data" / "batas_desa"
        parquet = base / "IDN_Final_WGS84.parquet"
        path = str(parquet if parquet.exists() else base / "IDN_Final_WGS84.shp")

    columns = [
        "ADM1_PCODE",
        "ADM2_PCODE",
        "ADM3_PCODE",
        "ADM4_PCODE",
        "ADM1_EN",
        "ADM2_EN",
        "ADM3_EN",
        "ADM4_EN",
    ]
    if path.lower().endswith(".parquet"):
        frame = pd.read_parquet(path, columns=columns)
    else:  # pragma: no cover - shapefile fallback
        import geopandas as gpd

        frame = gpd.read_file(path)[columns]
    return frame.to_dict("records")


#: Boundary-file column index for each level.
_ADM_INDEX: dict[str, int] = {"provinsi": 1, "kabupaten": 2, "kecamatan": 3, "desa": 4}


def _names(records: Iterable[Mapping[str, Any]], level: str) -> dict[str, str]:
    index = _ADM_INDEX[level]
    code_col = f"ADM{index}_PCODE"
    name_col = f"ADM{index}_EN"
    out: dict[str, str] = {}
    for row in records:
        code = canonical(row.get(code_col))
        name = "" if row.get(name_col) is None else str(row.get(name_col)).strip()
        if code and code not in out:
            out[code] = name
    return out


class RegionHierarchy:
    """Code -> name per level, plus the parent link each level's code implies."""

    def __init__(self, levels: Mapping[str, Mapping[str, str]], source: str = "in-memory") -> None:
        self._levels = {
            level: {canonical(code): name for code, name in levels.get(level, {}).items()}
            for level in HIERARCHY_LEVELS
        }
        self.source = source

    # -- lookup -----------------------------------------------------------
    def name(self, admin_code: Any) -> str:
        """The region's own name at its own level, or ``""``."""
        code = canonical(admin_code)
        level = level_of(code)
        if not level:
            return ""
        return self._levels.get(level, {}).get(code, "")

    def contains(self, admin_code: Any) -> bool:
        code = canonical(admin_code)
        level = level_of(code)
        return bool(level) and code in self._levels.get(level, {})

    def codes(self, level: str) -> list[str]:
        return sorted(self._levels.get(level, {}))

    def count(self, level: str) -> int:
        return len(self._levels.get(level, {}))

    def ancestors(self, admin_code: Any) -> dict[str, str]:
        """Every known ancestor of ``admin_code``, keyed by level, finest first.

        An ancestor is included only when the hierarchy actually holds that code,
        so ``""``-name prefixes are never surfaced as if they were regions.
        """
        out: dict[str, str] = {}
        for code in fallback_chain(admin_code):
            level = level_of(code)
            if level and self.contains(code):
                out[level] = code
        return out

    def to_document(self) -> dict[str, Any]:
        return {
            "cache_version": 1,
            "source": self.source,
            "counts": {level: self.count(level) for level in HIERARCHY_LEVELS},
            "levels": {level: dict(sorted(self._levels[level].items())) for level in HIERARCHY_LEVELS},
        }

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> "RegionHierarchy":
        return cls(document.get("levels", {}), source=document.get("source", "cache"))

    def save(self, path: os.PathLike[str] | str) -> None:
        import json
        from pathlib import Path

        from .paths import atomic_replace

        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        tmp = destination.with_suffix(destination.suffix + ".tmp")
        tmp.write_text(json.dumps(self.to_document(), ensure_ascii=False), encoding="utf-8")
        atomic_replace(tmp, destination)

    # -- loading ----------------------------------------------------------
    @classmethod
    def load(
        cls,
        source_path: str | os.PathLike[str] | None = None,
        *,
        cache_path: os.PathLike[str] | str | None = None,
        use_cache: bool = True,
    ) -> "RegionHierarchy":
        """Build the hierarchy from the boundary file, caching the compact form."""
        import json
        from pathlib import Path

        if use_cache and cache_path is not None and Path(cache_path).exists():
            try:
                document = json.loads(Path(cache_path).read_text(encoding="utf-8"))
                return cls.from_document(document)
            except (OSError, ValueError, KeyError, TypeError):
                pass  # unreadable cache: rebuild from the boundary file

        records = list(_load_rows(source_path))
        levels = {level: _names(records, level) for level in HIERARCHY_LEVELS}
        hierarchy = cls(levels, source="batas_desa")
        if use_cache and cache_path is not None:
            hierarchy.save(cache_path)
        return hierarchy
