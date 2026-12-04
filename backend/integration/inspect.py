"""Read-only inspection of the *existing* storage that Phase 2a preserves.

Requirement (§4A, §9.1): existing storage must be inspectable without
modification. Everything here opens files in binary/read mode only; the
returned report is a plain dict so it can be journalled or asserted on.

The inventory intentionally mirrors what Phase 1 documented so a discrepancy
between documentation and disk is visible as data, not as prose.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .paths import BACKEND_DIR

OUTPUT_DIR = BACKEND_DIR / "output"
MODEL_DIR = BACKEND_DIR / "model"
DATA_DIR = BACKEND_DIR / "data"

# Phase 1 claims these artifacts exist or do not exist; record reality.
EXPECTED_ABSENT = (
    MODEL_DIR / "itemized_logistics_dl_model.h5",
    OUTPUT_DIR / "hub_status.json",
)
MODEL_ARTIFACTS = (
    MODEL_DIR / "model_sdss.h5",
    MODEL_DIR / "model_logistics.h5",
    MODEL_DIR / "model_logistics_hgb.pkl",
    MODEL_DIR / "model_logistics_rf.pkl",
)


@dataclass
class FileInfo:
    path: str
    exists: bool
    size_bytes: int = 0
    mtime_ns: int = 0
    sha256: str = ""
    error: str = ""

    @property
    def present(self) -> bool:
        return self.exists and not self.error


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def describe_file(path: Path, *, hash_file: bool = True) -> FileInfo:
    """Describe one file without modifying it."""
    if not path.exists():
        return FileInfo(path=str(path), exists=False)
    stat = path.stat()
    digest = ""
    error = ""
    if hash_file:
        try:
            digest = sha256_of(path)
        except OSError as exc:  # locked file, permissions, etc.
            error = str(exc)
    return FileInfo(
        path=str(path),
        exists=True,
        size_bytes=stat.st_size,
        mtime_ns=stat.st_mtime_ns,
        sha256=digest,
        error=error,
    )


def _json_shape(path: Path) -> dict:
    """Structural summary of a JSON file; never returns the payload."""
    if not path.exists():
        return {"exists": False}
    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, ValueError) as exc:
        return {"exists": True, "error": str(exc)}
    if isinstance(payload, list):
        return {"exists": True, "type": "array", "length": len(payload)}
    if isinstance(payload, dict):
        keys = list(payload)
        return {"exists": True, "type": "object", "keys": keys[:20], "key_count": len(keys)}
    return {"exists": True, "type": type(payload).__name__}


def _geojson_shape(path: Path) -> dict:
    if not path.exists():
        return {"exists": False}
    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
        features = payload.get("features", [])
        properties: dict[str, int] = {}
        for feature in features[:200]:
            for key in feature.get("properties", {}):
                properties[key] = properties.get(key, 0) + 1
        return {
            "exists": True,
            "type": payload.get("type"),
            "feature_count": len(features),
            "property_keys_sampled": sorted(properties),
        }
    except (OSError, ValueError, AttributeError) as exc:
        return {"exists": True, "error": str(exc)}


def inventory(*, hash_models: bool = False) -> dict[str, Any]:
    """Describe existing storage without touching it.

    ``hash_models`` defaults to ``False``: the 188 MB segmentation weights and
    the 2.3 GB RandomForest baseline are only hashed when explicitly asked, so
    routine inspection stays cheap. Their sizes/mtimes are always recorded.
    """
    output_files = [
        "sdss_result.geojson",
        "processed_events.json",
        "processed_scenes.json",
        "worldpop_cache.json",
        "building_cache.json",
        "new_event.flag",
    ]
    files = [describe_file(OUTPUT_DIR / name) for name in output_files]
    files += [describe_file(model, hash_file=hash_models) for model in MODEL_ARTIFACTS]

    return {
        "read_only": True,
        "output": {
            "directory": str(OUTPUT_DIR),
            "files": [asdict(info) for info in files[: len(output_files)]],
            "sdss_result_geojson": _geojson_shape(OUTPUT_DIR / "sdss_result.geojson"),
            "processed_events": _json_shape(OUTPUT_DIR / "processed_events.json"),
            "worldpop_cache": _json_shape(OUTPUT_DIR / "worldpop_cache.json"),
        },
        "models": {
            "directory": str(MODEL_DIR),
            "files": [asdict(info) for info in files[len(output_files) :]],
            "expected_absent_present": {
                str(path.relative_to(BACKEND_DIR)): path.exists() for path in EXPECTED_ABSENT
            },
        },
        "credentials": {
            "note": "not part of the inventory; never read or logged",
        },
    }


def model_fingerprint() -> dict[str, str]:
    """Hashes of every model weight/notebook file (empty value when absent).

    Used by the preservation test: values must be identical before and after
    Phase 2a work.
    """
    result: dict[str, str] = {}
    if not MODEL_DIR.exists():
        return result
    for path in sorted(MODEL_DIR.rglob("*")):
        if path.is_file() and path.suffix in (".h5", ".pkl", ".keras", ".ipynb"):
            result[str(path.relative_to(MODEL_DIR))] = sha256_of(path)
    return result
