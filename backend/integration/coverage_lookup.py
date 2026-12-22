"""Byte-offset index over the national ADM4 coverage records.

The coverage file is 73 MB and holds one JSON line per village. Reading it per
request would cost a full parse; the offsets are written once next to the file
and a single record costs one seek plus one ``json.loads``. The index is
invalidated by file size, so a rebuilt coverage file is never read through a
stale offset.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
STORE = REPO_ROOT / "backend" / "integration_store" / "coverage"
RECORDS = STORE / "adm4_evaluation.jsonl"
OFFSETS = STORE / "adm4_evaluation.offsets.json"
INDEX = STORE / "adm4_evaluation_index.json"

_OFFSET_CACHE: dict[str, int] | None = None
_OFFSET_SIZE = -1


def _offsets() -> dict[str, int]:
    global _OFFSET_CACHE, _OFFSET_SIZE
    size = RECORDS.stat().st_size if RECORDS.exists() else -1
    if _OFFSET_CACHE is not None and _OFFSET_SIZE == size:
        return _OFFSET_CACHE
    stored: dict[str, int] = {}
    if OFFSETS.exists():
        try:
            document = json.loads(OFFSETS.read_text(encoding="utf-8"))
            if document.get("size") == size:
                stored = document.get("offsets") or {}
        except Exception:
            stored = {}
    if not stored and size > 0:
        position = 0
        with RECORDS.open("rb") as handle:
            for line in handle:
                try:
                    code = json.loads(line).get("adm4_code")
                except Exception:
                    code = None
                if code:
                    stored[code] = position
                position += len(line)
        try:
            OFFSETS.write_text(json.dumps({"size": size, "offsets": stored}),
                               encoding="utf-8")
        except Exception:
            pass
    _OFFSET_CACHE = stored
    _OFFSET_SIZE = size
    return stored


def record(admin_code: Any) -> dict[str, Any] | None:
    """One village's coverage record, or ``None`` when it does not exist."""
    code = str(admin_code or "").strip().upper()
    if not code:
        return None
    if not code.startswith("ID") and code.isdigit() and len(code) == 10:
        code = "ID" + code
    position = _offsets().get(code)
    if position is None or not RECORDS.exists():
        return None
    with RECORDS.open("rb") as handle:
        handle.seek(position)
        return json.loads(handle.readline())


def summary() -> dict[str, Any]:
    """The batch index's own counts and artifact versions."""
    try:
        return json.loads(INDEX.read_text(encoding="utf-8"))
    except Exception:
        return {"status": "UNAVAILABLE",
                "reason": "coverage index belum dibangun (integration.coverage_batch)"}
