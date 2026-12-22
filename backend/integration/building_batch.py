"""Resumable national building-segmentation driver.

``building_tiled.segment`` does one village. This walks every ADM4 that has no
record yet, one at a time, and appends results. It is designed to be stopped and
resumed: a completed village is skipped, and the index is rebuilt at the end of
each run so the API can serve whatever exists.

Cost, measured on this machine: ~0,16 s per imagery tile, 5,8 M tiles at z16 for
the whole country ≈ 250 h of downloads. The driver therefore runs in bounded
slices (``--bulk`` villages per call) and never inside a web request. Villages
too large for the tile budget are handled by ``_choose_zoom`` (degraded
resolution recorded in the record), not skipped.

Usage:
    python -m integration.building_batch --limit 50
    python -m integration.building_batch --limit 20 --max-cloud 15
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from integration.building_tiled import (
    OUT_DIR,
    INDEX_PATH,
    rebuild_index,
    segment,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
STORE = REPO_ROOT / "backend" / "integration_store"
COVERAGE = STORE / "coverage" / "adm4_evaluation.jsonl"
STATE = OUT_DIR / "batch_state.json"


def _done() -> set[str]:
    return {
        path.stem.replace("record_", "")
        for path in OUT_DIR.glob("record_*.json")
    }


def _candidates(limit: int | None) -> list[dict[str, Any]]:
    """Villages without a record, smallest administrative area first.

    Small villages fit the tile budget at full resolution, so starting with them
    yields usable masks earliest. Bounds come from the coverage record.
    """
    done = _done()
    rows: list[dict[str, Any]] = []
    if not COVERAGE.exists():
        return rows
    with COVERAGE.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            code = row.get("adm4_code")
            bounds = row.get("bounds")
            if not code or code in done or not bounds:
                continue
            span = (bounds[2] - bounds[0]) * (bounds[3] - bounds[1])
            rows.append({"adm4_code": code, "desa": row.get("desa"), "span": span})
    rows.sort(key=lambda item: item["span"])
    return rows[:limit] if limit else rows


def run(limit: int = 25) -> dict[str, Any]:
    """Segment up to ``limit`` villages; every outcome is recorded, never guessed."""
    started = time.time()
    candidates = _candidates(limit)
    results: list[dict[str, Any]] = []
    for item in candidates:
        try:
            # ``segment`` takes no cloud filter: Esri tiles are cloud-free,
            # which is why this path does not need the Sentinel-2 screen.
            record = segment(item["adm4_code"])
            results.append({
                "adm4_code": item["adm4_code"],
                "status": record.get("status"),
                "area_m2": record.get("building_area_m2"),
                "zoom": record.get("imagery_zoom"),
                "elapsed_sec": record.get("elapsed_sec"),
            })
        except Exception as exc:  # one failure must not abort the batch
            results.append({
                "adm4_code": item["adm4_code"],
                "status": "FAILED",
                "reason": str(exc)[:200],
            })
    index = rebuild_index()
    summary = {
        "ran_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "attempted": len(results),
        "ok": sum(1 for row in results if row.get("status") == "PREDICTION_AVAILABLE"),
        "no_scene": sum(1 for row in results if row.get("status") == "NO_IMAGERY"),
        "failed": sum(1 for row in results if row.get("status") == "FAILED"),
        "villages_in_index": index.get("villages"),
        "elapsed_sec": round(time.time() - started, 1),
        "results": results,
    }
    try:
        STATE.write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return summary


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Resumable national building segmentation")
    parser.add_argument("--limit", type=int, default=25)
    args = parser.parse_args()
    print(json.dumps(run(limit=args.limit), indent=1, ensure_ascii=False))
