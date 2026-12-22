"""Paginated ADM4 registry over the coverage records.

The coverage file holds one 900-byte JSON line per village (73 MB total). A
client that only needs to list villages must not parse it, so this module
builds a compact sidecar once — code, names, population — and answers a search
with an in-memory scan of that small array plus a slice.

Nothing here invents data: every field comes from the coverage record that
``integration.coverage_batch`` wrote from published sources.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
STORE = REPO_ROOT / "backend" / "integration_store" / "coverage"
RECORDS = STORE / "adm4_evaluation.jsonl"
SIDECAR = STORE / "adm4_registry.json"

_LOCK = threading.Lock()
_ROWS: list[dict[str, Any]] | None = None
_STAMP = -1

#: Upper bound on a page; the UI never needs more than this.
MAX_LIMIT = 200


def _compact(row: dict[str, Any]) -> dict[str, Any]:
    population = row.get("population") or {}
    return {
        "adm4_code": row.get("adm4_code"),
        "desa": row.get("desa"),
        "kecamatan": row.get("kecamatan"),
        "kabupaten": row.get("kabupaten"),
        "provinsi": row.get("provinsi"),
        "centroid": row.get("centroid"),
        "bounds": row.get("bounds"),
        "population": population.get("value"),
        "population_source": population.get("source"),
        "population_year": population.get("year"),
        "building_segmentation": (row.get("building_segmentation") or {}).get("status"),
        "damage_segmentation": (row.get("damage_segmentation") or {}).get("status"),
    }


def _build() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not RECORDS.exists():
        return rows
    with RECORDS.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                rows.append(_compact(json.loads(line)))
            except Exception:
                continue
    try:
        SIDECAR.write_text(json.dumps({"rows": rows}, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return rows


def _rows() -> list[dict[str, Any]]:
    """The compact rows, rebuilt only when the coverage file changes."""
    global _ROWS, _STAMP
    stamp = RECORDS.stat().st_mtime_ns if RECORDS.exists() else -1
    with _LOCK:
        if _ROWS is not None and _STAMP == stamp:
            return _ROWS
        cached: list[dict[str, Any]] | None = None
        if SIDECAR.exists():
            try:
                document = json.loads(SIDECAR.read_text(encoding="utf-8"))
                if document.get("stamp") == stamp:
                    cached = document.get("rows")
            except Exception:
                cached = None
        _ROWS = cached if cached is not None else _build()
        if cached is None:
            try:
                SIDECAR.write_text(
                    json.dumps({"stamp": stamp, "rows": _ROWS}, ensure_ascii=False),
                    encoding="utf-8",
                )
            except Exception:
                pass
        _STAMP = stamp
        return _ROWS


def search(
    *,
    query: str = "",
    limit: int = 50,
    offset: int = 0,
    province: str = "",
) -> dict[str, Any]:
    """A page of villages matching a text query, plus the total match count."""
    rows = _rows()
    province_needle = (province or "").strip().lower()
    matched = rows
    if province_needle:
        matched = [r for r in matched if province_needle in str(r.get("provinsi") or "").lower()]
    # Tokens are ANDed and each may hit any field, so "kuta badung" finds the
    # Bali village among a thousand Kutai names.
    tokens = [t for t in (query or "").lower().replace(",", " ").split() if t]
    if tokens:
        def haystack(row: dict[str, Any]) -> str:
            return " ".join(
                str(row.get(key) or "").lower()
                for key in ("adm4_code", "desa", "kecamatan", "kabupaten", "provinsi")
            )

        matched = [
            r for r in matched
            if all(token in haystack(r) for token in tokens)
        ]
    size = max(1, min(int(limit or 50), MAX_LIMIT))
    start = max(0, int(offset or 0))
    page = matched[start:start + size]
    return {
        "status": "ok" if rows else "UNAVAILABLE",
        "total": len(rows),
        "matched": len(matched),
        "limit": size,
        "offset": start,
        "rows": page,
        "has_more": start + len(page) < len(matched),
    }
