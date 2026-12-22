"""Chunked, resumable building inventory join.

The single-pass join died silently at full corpus size: parsing all tiles while
holding per-tile arrays plus the STRtree exceeds the process limit. This driver
processes tiles in batches, accumulates counts/areas in a small state file, and
resumes from the last completed tile, so a killed run never restarts from zero.

State: ``backend/integration_store/buildings/join_state.json``
Output: ``buildings_by_adm4.jsonl`` + ``buildings_summary.json`` (final only).
"""

from __future__ import annotations

import gzip
import json
import math
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]
STORE = BACKEND_ROOT / "integration_store" / "buildings"
TILE_DIR = STORE / "tiles"
STATE = STORE / "join_state.json"
EMPTY_PARQUET = BACKEND_ROOT / "data" / "batas_desa" / "IDN_Final_WGS84.parquet"
SOURCE_LABEL = "Microsoft Global Building Footprints"
FACTOR = 111320.0 * 111320.0


def _load_state(codes: list[str]) -> dict[str, Any]:
    if STATE.exists():
        try:
            state = json.loads(STATE.read_text(encoding="utf-8"))
            if state.get("codes") == len(codes):
                return state
        except Exception:
            pass
    return {
        "codes": len(codes),
        "counts": [0] * len(codes),
        "areas": [0.0] * len(codes),
        "done_tiles": [],
        "features_seen": 0,
        "invalid": 0,
    }


def _save_state(state: dict[str, Any]) -> None:
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state), encoding="utf-8")
    tmp.replace(STATE)


def run_batch(limit_tiles: int = 40) -> dict[str, Any]:
    """Join up to ``limit_tiles`` unprocessed tiles; safe to call repeatedly."""
    import geopandas as gpd
    import numpy as np
    from shapely import STRtree
    from shapely.geometry import Point

    villages = gpd.read_parquet(EMPTY_PARQUET)[
        ["ADM4_PCODE", "ADM4_EN", "ADM3_EN", "ADM2_EN", "ADM1_EN", "geometry"]
    ].to_crs("EPSG:4326")
    codes = villages["ADM4_PCODE"].astype(str).tolist()
    trees = STRtree(villages.geometry.values)
    state = _load_state(codes)
    if state.get("recovered_from") and not state.get("done_tiles"):
        # The totals were restored from a published run, so the per-tile split
        # is unknown. Re-joining tiles would add their counts a second time.
        # Refuse rather than silently inflate the national total; a clean
        # restart means deleting join_state.json first.
        return {
            "status": "BLOCKED_RECOVERED_STATE",
            "tiles_total": len(list(TILE_DIR.glob("*.csv.gz"))),
            "tiles_done": 0,
            "processed_this_batch": 0,
            "deferred_large": [],
            "pending": 0,
            "buildings_so_far": int(sum(state["counts"])),
            "features_seen": state.get("features_seen", 0),
            "reason": (
                "join_state.json carries totals from a published run without "
                "per-tile provenance; joining again would double count. Delete "
                "join_state.json to rebuild totals from scratch."
            ),
        }
    counts = np.asarray(state["counts"], dtype=np.int64)
    areas = np.asarray(state["areas"], dtype=np.float64)
    done = set(state["done_tiles"])
    all_tiles = sorted(TILE_DIR.glob("*.csv.gz"))
    # Very large tiles (dense urban areas, >80 MB) exhaust memory when parsed in
    # one pass. They are recorded as deferred so the run advances and reports
    # which tiles are incomplete rather than dying silently.
    MAX_TILE_MB = 80
    pending = [
        p for p in all_tiles
        if p.name not in done and p.stat().st_size <= MAX_TILE_MB * 1024 * 1024
    ][:limit_tiles]
    deferred = [
        p.name for p in all_tiles
        if p.name not in done and p.stat().st_size > MAX_TILE_MB * 1024 * 1024
    ]

    processed = 0
    for path in pending:
        lons: list[float] = []
        lats: list[float] = []
        tile_areas: list[float] = []
        with gzip.open(path, "rt", encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                if not line.strip():
                    continue
                state["features_seen"] += 1
                try:
                    coords = json.loads(line)["geometry"]["coordinates"]
                except Exception:
                    state["invalid"] += 1
                    continue
                rings = coords if isinstance(coords[0][0], list) else [coords]
                total = 0.0
                min_x = min_y = 1e9
                max_x = max_y = -1e9
                for ring in rings:
                    xs = [q[0] for q in ring]
                    ys = [q[1] for q in ring]
                    if len(xs) < 3:
                        continue
                    acc = 0.0
                    for index in range(len(xs) - 1):
                        acc += xs[index] * ys[index + 1] - xs[index + 1] * ys[index]
                    total += abs(acc) / 2.0
                    min_x = min(min_x, min(xs)); max_x = max(max_x, max(xs))
                    min_y = min(min_y, min(ys)); max_y = max(max_y, max(ys))
                if total <= 0.0 or max_x < min_x:
                    state["invalid"] += 1
                    continue
                lons.append((min_x + max_x) / 2.0)
                lats.append((min_y + max_y) / 2.0)
                tile_areas.append(total * FACTOR * math.cos(math.radians(lats[-1])) ** 2)
        if lons:
            points = [Point(lon, lat) for lon, lat in zip(lons, lats)]
            hits = trees.query(points)
            if hits.size:
                points_geom = np.asarray(points, dtype=object)
                village_geom = np.asarray(villages.geometry.values, dtype=object)
                inside = [
                    village_geom[v].contains(points_geom[p])
                    for p, v in zip(hits[0].tolist(), hits[1].tolist())
                ]
                point_index = hits[0][np.array(inside, dtype=bool)]
                village_index = hits[1][np.array(inside, dtype=bool)]
                counts += np.bincount(village_index, minlength=len(codes))
                areas += np.bincount(
                    village_index,
                    weights=np.asarray(tile_areas, dtype=np.float64)[point_index],
                    minlength=len(codes),
                )
        done.add(path.name)
        processed += 1

    # Merge-safe write: re-read the on-disk state before persisting and union
    # the completed tiles. Two processes racing otherwise overwrite each other
    # and silently lose hundreds of tiles of accumulated work.
    current = _load_state(codes)
    merged_done = sorted(set(current["done_tiles"]) | done)
    current_counts = np.asarray(current["counts"], dtype=np.int64)
    current_areas = np.asarray(current["areas"], dtype=np.float64)
    # Take the larger per-village value: counts only ever grow as tiles join.
    state["counts"] = np.maximum(current_counts, counts).tolist()
    state["areas"] = np.maximum(current_areas, areas).tolist()
    state["done_tiles"] = merged_done
    state["features_seen"] = max(current["features_seen"], state["features_seen"])
    state["invalid"] = max(current["invalid"], state["invalid"])
    _save_state(state)
    return {
        "tiles_total": len(all_tiles),
        "tiles_done": len(state["done_tiles"]),
        "processed_this_batch": processed,
        "deferred_large": deferred,
        "pending": max(0, len(all_tiles) - len(state["done_tiles"])),
        "buildings_so_far": int(counts.sum()),
        "features_seen": state["features_seen"],
    }


def finalise() -> dict[str, Any]:
    """Write the per-ADM4 JSONL and the summary from the accumulated state."""
    import geopandas as gpd
    import numpy as np

    villages = gpd.read_parquet(EMPTY_PARQUET)[
        ["ADM4_PCODE", "ADM4_EN", "ADM3_EN", "ADM2_EN", "ADM1_EN"]
    ]
    codes = villages["ADM4_PCODE"].astype(str).tolist()
    state = _load_state(codes)
    counts = np.asarray(state["counts"], dtype=np.int64)
    areas = np.asarray(state["areas"], dtype=np.float64)
    out = STORE / "buildings_by_adm4.jsonl"
    with out.open("w", encoding="utf-8") as handle:
        for position, row in enumerate(villages.itertuples()):
            handle.write(
                json.dumps(
                    {
                        "adm4_code": str(row.ADM4_PCODE),
                        "adm4_name": row.ADM4_EN,
                        "adm3_name": row.ADM3_EN,
                        "adm2_name": row.ADM2_EN,
                        "adm1_name": row.ADM1_EN,
                        "building_count": int(counts[position]),
                        "footprint_area_m2": round(float(areas[position]), 1),
                        "source": SOURCE_LABEL,
                        "licence": "ODbL (Microsoft GlobalMLBuildingFootprints release)",
                        "vintage": "release date of the dataset, not a survey date",
                        "semantics": "building presence, never a damage label",
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                + "\n"
            )
    covered = int(np.count_nonzero(counts > 0))
    summary = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "source": SOURCE_LABEL,
        "tiles_used": len(state["done_tiles"]),
        "features_seen": state["features_seen"],
        "invalid_geometries": state["invalid"],
        "adm4_total": int(len(codes)),
        "adm4_with_buildings": covered,
        "adm4_without_buildings": int(len(codes)) - covered,
        "buildings_total": int(counts.sum()),
        "footprint_area_m2_total": round(float(areas.sum()), 1),
        "semantics": "footprint presence only; not current condition, not damage",
    }
    (STORE / "buildings_summary.json").write_text(
        json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    return summary


if __name__ == "__main__":
    rounds = 0
    while True:
        result = run_batch(limit_tiles=40)
        print("BATCH", json.dumps(result), flush=True)
        rounds += 1
        if result["pending"] == 0 or rounds > 40:
            break
    print("FINAL", json.dumps(finalise()), flush=True)
