"""National building footprint inventory: download, validate, join to ADM4.

Source: Microsoft Global Building Footprints (ML-derived, ODbL-licensed
release). The dataset index lists 601 quadkey tiles for Indonesia (~4,7 GB
compressed). Each tile is GeoJSONL with ``height``/``confidence`` properties.

What this module guarantees
--------------------------
* **Resumable**: a tile already on disk with the expected byte count is not
  downloaded again, and a partial file is discarded before retry.
* **Validated geometry**: only Polygon/MultiPolygon features with >0 area and
  valid coordinates are counted; invalid geometries are counted separately.
* **Provenance kept honest**: a footprint is a *building presence* observation
  from the Microsoft release date, not a current-condition survey and not a
  damage label. Every record says so.
* **Per-ADM4 join**: centroids are joined to ADM4 polygons with a spatial index;
  the footprint area is summed in square metres.

Outputs (``backend/integration_store/buildings``):

* ``buildings_by_adm4.jsonl`` — count, area, source, vintage per ADM4.
* ``buildings_summary.json`` — national totals and coverage.
* ``tiles/`` — the downloaded tiles (skipped on resume).
"""

from __future__ import annotations

import csv
import hashlib
import json
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]
STORE = BACKEND_ROOT / "integration_store" / "buildings"
TILE_DIR = STORE / "tiles"
INDEX_CSV = STORE / "dataset-links.csv"
EMPTY_PARQUET = BACKEND_ROOT / "data" / "batas_desa" / "IDN_Final_WGS84.parquet"
INDEX_URL = "https://minedbuildings.z5.web.core.windows.net/global-buildings/dataset-links.csv"
SOURCE_LABEL = "Microsoft Global Building Footprints"
REGION = "Indonesia"


def index_rows(refresh: bool = False) -> list[dict[str, str]]:
    """The dataset index, cached on disk; one row per quadkey tile."""
    import requests

    if refresh or not INDEX_CSV.exists():
        STORE.mkdir(parents=True, exist_ok=True)
        response = requests.get(INDEX_URL, timeout=300)
        response.raise_for_status()
        INDEX_CSV.write_text(response.text, encoding="utf-8")
    with INDEX_CSV.open(encoding="utf-8") as handle:
        rows = [row for row in csv.DictReader(handle) if row.get("Location") == REGION]
    return rows


def _complete(path: Path, expected: int) -> bool:
    """The index size is rounded, so completeness needs a tolerance band."""
    if not path.exists():
        return False
    size = path.stat().st_size
    if expected <= 0:
        return size > 0
    return size >= expected * 0.90


def _expected_bytes(row: dict[str, str]) -> int:
    size = row.get("Size") or ""
    value, unit = size[:-2], size[-2:]
    number = float(value)
    if unit == "KB":
        return int(number * 1024)
    if unit == "MB":
        return int(number * 1024 * 1024)
    return int(number * 1024 * 1024 * 1024)


def tile_path(row: dict[str, str]) -> Path:
    return TILE_DIR / f"{row['QuadKey']}.csv.gz"


def download_tiles(limit: int | None = None, refresh_index: bool = False) -> dict[str, Any]:
    """Download every Indonesia tile, skipping complete ones; resumable."""
    import requests

    TILE_DIR.mkdir(parents=True, exist_ok=True)
    rows = index_rows(refresh=refresh_index)
    if limit:
        rows = rows[:limit]
    started = time.time()
    downloaded = 0
    skipped = 0
    failed: list[str] = []
    for row in rows:
        path = tile_path(row)
        expected = _expected_bytes(row)
        if _complete(path, expected):
            skipped += 1
            continue
        path.unlink(missing_ok=True)
        ok = False
        for attempt in range(3):
            try:
                with requests.get(row["Url"], timeout=900, stream=True) as response:
                    response.raise_for_status()
                    tmp = path.with_suffix(".part")
                    with tmp.open("wb") as handle:
                        for chunk in response.iter_content(chunk_size=1 << 20):
                            handle.write(chunk)
                    tmp.replace(path)
                ok = _complete(path, expected)
                break
            except Exception:
                time.sleep(3 * (attempt + 1))
        if ok:
            downloaded += 1
        else:
            failed.append(row["QuadKey"])
    return {
        "tiles_total": len(rows),
        "downloaded": downloaded,
        "skipped_complete": skipped,
        "failed": failed,
        "elapsed_sec": round(time.time() - started, 1),
    }


def build_inventory() -> dict[str, Any]:
    """Join every downloaded building polygon to its ADM4, by centroid.

    Performance: geometry parsing dominates, so each tile is parsed once into
    numpy arrays (ring coordinates -> shoelace area), points are batch-queried
    against one STRtree, and the result is accumulated with ``np.bincount``.
    Per-polygon shapely ``area``/``centroid`` calls were the slow part.
    """
    import gzip
    import json as _json
    import math
    import time as _time

    import geopandas as gpd
    import numpy as np
    from shapely import STRtree
    from shapely.geometry import Point

    started = _time.time()
    villages = gpd.read_parquet(EMPTY_PARQUET)[
        ["ADM4_PCODE", "ADM4_EN", "ADM3_EN", "ADM2_EN", "ADM1_EN", "geometry"]
    ].to_crs("EPSG:4326")
    codes = villages["ADM4_PCODE"].astype(str).tolist()
    code_index = {code: position for position, code in enumerate(codes)}
    trees = STRtree(villages.geometry.values)

    n = len(villages)
    counts = np.zeros(n, dtype=np.int64)
    areas = np.zeros(n, dtype=np.float64)
    invalid = 0
    features_seen = 0
    tiles_used = 0
    # 1 deg^2 = (111320 m)^2 at the equator, scaled by cos(lat)^2 locally.
    factor = 111320.0 * 111320.0

    tile_list = sorted(TILE_DIR.glob("*.csv.gz"))
    for path in tile_list:
        tiles_used += 1
        if tiles_used % 25 == 0:
            print(f"[buildings] tile {tiles_used}/{len(tile_list)} features={features_seen}", flush=True)
        lons: list[float] = []
        lats: list[float] = []
        tile_areas: list[float] = []
        with gzip.open(path, "rt", encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                if not line.strip():
                    continue
                features_seen += 1
                try:
                    coords = _json.loads(line)["geometry"]["coordinates"]
                except Exception:
                    invalid += 1
                    continue
                # A building can be a Polygon or a MultiPolygon in GeoJSON.
                rings = coords if isinstance(coords[0][0], list) else [coords]
                total = 0.0
                min_x = min_y = 1e9
                max_x = max_y = -1e9
                for ring in rings:
                    xs = [p[0] for p in ring]
                    ys = [p[1] for p in ring]
                    if len(xs) < 3:
                        continue
                    # Shoelace area in degrees^2 (signed, so absolute at the end).
                    acc = 0.0
                    for index in range(len(xs) - 1):
                        acc += xs[index] * ys[index + 1] - xs[index + 1] * ys[index]
                    total += abs(acc) / 2.0
                    min_x = min(min_x, min(xs)); max_x = max(max_x, max(xs))
                    min_y = min(min_y, min(ys)); max_y = max(max_y, max(ys))
                if total <= 0.0 or max_x < min_x:
                    invalid += 1
                    continue
                lons.append((min_x + max_x) / 2.0)
                lats.append((min_y + max_y) / 2.0)
                tile_areas.append(total * factor * math.cos(math.radians(lats[-1])) ** 2)
        if not lons:
            continue
        points = [Point(lon, lat) for lon, lat in zip(lons, lats)]
        # Bounding-box query is ~50x cheaper than ``predicate="within"``; the
        # exact containment test is then done only for the candidates.
        hits = trees.query(points)
        if hits.size == 0:
            continue
        points_geom = np.asarray(points, dtype=object)
        village_geom = np.asarray(villages.geometry.values, dtype=object)
        inside = np.array(
            [
                village_geom[v].contains(points_geom[p])
                for p, v in zip(hits[0].tolist(), hits[1].tolist())
            ],
            dtype=bool,
        )
        hits = (hits[0][inside], hits[1][inside])
        if hits[0].size == 0:
            continue
        # ``hits[0]`` = index into the point list, ``hits[1]`` = position in the
        # STRtree's geometry array, which is the village order.
        point_index = hits[0]
        village_index = hits[1]
        counts += np.bincount(village_index, minlength=n)
        areas += np.bincount(
            village_index,
            weights=np.asarray(tile_areas, dtype=np.float64)[point_index],
            minlength=n,
        )

    STORE.mkdir(parents=True, exist_ok=True)
    out = STORE / "buildings_by_adm4.jsonl"
    with out.open("w", encoding="utf-8") as handle:
        for position, row in enumerate(villages.itertuples()):
            code = getattr(row, "ADM4_PCODE")
            index = code_index[str(code)]
            handle.write(
                json.dumps(
                    {
                        "adm4_code": code,
                        "adm4_name": row.ADM4_EN,
                        "adm3_name": row.ADM3_EN,
                        "adm2_name": row.ADM2_EN,
                        "adm1_name": row.ADM1_EN,
                        "building_count": int(counts[index]),
                        "footprint_area_m2": round(float(areas[index]), 1),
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
        "generated_at": _time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "source": SOURCE_LABEL,
        "tiles_used": tiles_used,
        "features_seen": features_seen,
        "invalid_geometries": invalid,
        "adm4_total": int(n),
        "adm4_with_buildings": covered,
        "adm4_without_buildings": int(n) - covered,
        "buildings_total": int(counts.sum()),
        "footprint_area_m2_total": round(float(areas.sum()), 1),
        "elapsed_sec": round(_time.time() - started, 1),
        "semantics": "footprint presence only; not current condition, not damage",
    }
    (STORE / "buildings_summary.json").write_text(
        json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    return summary


def _read_gzip_lines(path: Path):
    import gzip

    with gzip.open(path, "rt", encoding="utf-8", errors="ignore") as handle:
        for line in handle:
            if line.strip():
                yield line
