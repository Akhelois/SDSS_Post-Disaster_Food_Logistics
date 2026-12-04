"""Read-only desa index derived from the authoritative boundary file.

Source of truth: ``backend/data/batas_desa/IDN_Final_WGS84.parquet`` (or the
``.shp`` fallback). Phase 1 verified 81,912 unique ``ADM4_PCODE`` with zero
nulls. This module never writes to the boundary files; it only reads selected
columns and caches a compact JSON copy under the integration store.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, Iterator

from .paths import BACKEND_DIR, StorePaths, atomic_replace

DEFAULT_DESA_PARQUET = BACKEND_DIR / "data" / "batas_desa" / "IDN_Final_WGS84.parquet"
DEFAULT_DESA_SHP = BACKEND_DIR / "data" / "batas_desa" / "IDN_Final_WGS84.shp"
ENV_DESA_SOURCE = "SDSS_DESA_SOURCE"

_REQUIRED_COLUMNS = (
    "ADM4_PCODE",
    "ADM3_PCODE",
    "ADM2_PCODE",
    "ADM1_PCODE",
    "ADM0_PCODE",
    "ADM4_EN",
    "ADM3_EN",
    "ADM2_EN",
    "ADM1_EN",
)
_CACHE_VERSION = 1


@dataclass(frozen=True)
class DesaRecord:
    """One administrative village as published in ``batas_desa``."""

    adm4: str
    adm3: str
    adm2: str
    adm1: str
    adm0: str
    desa: str
    kecamatan: str
    kabupaten: str
    provinsi: str

    @property
    def kode_wilayah(self) -> str:
        """10-digit code compatible with InaLogPal ``kode_wilayah``."""
        return self.adm4[2:] if self.adm4.startswith("ID") else self.adm4


class DesaRegistry:
    """Lookup table from administrative code to :class:`DesaRecord`."""

    def __init__(self, records: Iterable[DesaRecord], source: str = "in-memory") -> None:
        self._by_code: dict[str, DesaRecord] = {}
        for record in records:
            self._by_code[record.adm4.upper()] = record
        self.source = source

    # -- lookup -----------------------------------------------------------
    def get(self, adm4_pcode: str) -> DesaRecord | None:
        return self._by_code.get(str(adm4_pcode).upper())

    def contains(self, adm4_pcode: str) -> bool:
        return str(adm4_pcode).upper() in self._by_code

    def codes(self) -> Iterator[str]:
        return iter(self._by_code)

    def __len__(self) -> int:
        return len(self._by_code)

    def __contains__(self, adm4_pcode: object) -> bool:
        return isinstance(adm4_pcode, str) and self.contains(adm4_pcode)

    # -- persistence ------------------------------------------------------
    def to_document(self) -> dict:
        return {
            "cache_version": _CACHE_VERSION,
            "source": self.source,
            "count": len(self._by_code),
            "records": [asdict(r) for r in self._by_code.values()],
        }

    @classmethod
    def from_document(cls, doc: dict) -> "DesaRegistry":
        return cls(
            (DesaRecord(**row) for row in doc["records"]),
            source=doc.get("source", "cache"),
        )

    # -- persistence ------------------------------------------------------
    def save(self, store: StorePaths, *, source_signature: str = "") -> None:
        """Persist this registry as the store's desa-index cache.

        Writes the same document shape :meth:`load` reads back, so a registry
        built in memory (e.g. a test fixture) and one read from the boundary
        file are interchangeable. ``source_signature`` is left empty unless the
        caller read the source file itself; :meth:`load` treats a mismatched
        signature as stale and rebuilds from the source path.
        """
        store.ensure()
        payload = self.to_document()
        payload["source_signature"] = source_signature
        tmp = store.desa_index.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        atomic_replace(tmp, store.desa_index)

    # -- loading ----------------------------------------------------------
    @classmethod
    def load(
        cls,
        store: StorePaths | None = None,
        source_path: str | os.PathLike[str] | None = None,
        use_cache: bool = True,
    ) -> "DesaRegistry":
        """Load the index, rebuilding the JSON cache when the source changes."""
        path = _resolve_source(source_path)
        signature = _signature(path)
        store = store or StorePaths.at()
        if use_cache and store.desa_index.exists():
            try:
                cached = json.loads(store.desa_index.read_text(encoding="utf-8"))
                if (
                    cached.get("cache_version") == _CACHE_VERSION
                    and cached.get("source_signature") == signature
                ):
                    registry = cls.from_document(cached)
                    registry.source = str(path)
                    return registry
            except (OSError, ValueError, KeyError, TypeError):
                pass  # unreadable cache: fall through to rebuild

        registry = cls(_read_records(path), source=str(path))
        if use_cache:
            store.ensure()
            payload = registry.to_document()
            payload["source_signature"] = signature
            tmp = store.desa_index.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            atomic_replace(tmp, store.desa_index)
        return registry


def _resolve_source(source_path: str | os.PathLike[str] | None) -> Path:
    if source_path is not None:
        return Path(source_path)
    if os.environ.get(ENV_DESA_SOURCE):
        return Path(os.environ[ENV_DESA_SOURCE])
    if DEFAULT_DESA_PARQUET.exists():
        return DEFAULT_DESA_PARQUET
    return DEFAULT_DESA_SHP


def _signature(path: Path) -> dict:
    stat = path.stat()
    return {"path": str(path), "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}


def _read_records(path: Path) -> list[DesaRecord]:
    if path.suffix == ".parquet":
        rows = _read_parquet(path)
    elif path.suffix in (".shp", ".geojson", ".gpkg"):
        rows = _read_vector(path)
    else:
        raise ValueError(f"unsupported boundary source: {path}")
    return _build(rows)


def _read_parquet(path: Path) -> list[dict]:
    import pyarrow.parquet as pq

    table = pq.read_table(path, columns=list(_REQUIRED_COLUMNS))
    data = table.to_pydict()
    return [
        {col: data[col][i] for col in _REQUIRED_COLUMNS}
        for i in range(table.num_rows)
    ]


def _read_vector(path: Path) -> list[dict]:
    import geopandas as gpd

    gdf = gpd.read_file(path, columns=list(_REQUIRED_COLUMNS))
    return gdf[list(_REQUIRED_COLUMNS)].to_dict("records")


def _clean(value: object) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text.lower() in ("nan", "none") else text


def _build(rows: Iterable[dict]) -> list[DesaRecord]:
    records: list[DesaRecord] = []
    for row in rows:
        adm4 = _clean(row.get("ADM4_PCODE")).upper()
        if not adm4:
            continue  # boundary without a code cannot join; skipped, never guessed
        records.append(
            DesaRecord(
                adm4=adm4,
                adm3=_clean(row.get("ADM3_PCODE")).upper(),
                adm2=_clean(row.get("ADM2_PCODE")).upper(),
                adm1=_clean(row.get("ADM1_PCODE")).upper(),
                adm0=_clean(row.get("ADM0_PCODE")).upper(),
                desa=_clean(row.get("ADM4_EN")),
                kecamatan=_clean(row.get("ADM3_EN")),
                kabupaten=_clean(row.get("ADM2_EN")),
                provinsi=_clean(row.get("ADM1_EN")),
            )
        )
    return records
