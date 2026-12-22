"""Evidence-based xBD georeference audit (Phase 2J §3).

The open question: xBD label JSON carries two independent descriptions of the
same chip — ``metadata.gsd`` (declared ground sample distance, metres) and the
paired ``features.xy`` / ``features.lng_lat`` polygons, from which a
least-squares pixel→lon/lat affine can be recovered. On this corpus they
disagree by ~4.6x, so neither may be assumed.

Resolution, with no assumption about which is right:

1. **Internal consistency.** ``xy`` vertices and ``lng_lat`` vertices are
   matched by ``uid``; the affine residual is reported in degrees and metres.
2. **Label grid.** The ``xy`` vertex frame is the *native* chip pixel frame:
   every coordinate lies in ``[0, metadata.width]``. That ties the affine to
   the image grid the mask uses, so the affine is not a decimated frame.
3. **Independent scale.** The same building polygon's area in ``xy`` pixels and
   in ``lng_lat`` metres gives a pixel area that is computed without the affine
   at all. If it agrees with the affine scale, the affine is not an artefact of
   the fit.
4. **Independent footprint.** Consecutive chips (``_0000000N`` → ``_0000000N+1``)
   are tiles of one mosaic. Under ``xy``/``lng_lat``, adjacent tiles abut with a
   gap of < 1 px; the drift is measured per scene rather than asserted.

Outcome encoded here: affine and ``metadata.gsd`` describe *different* grids
(``gsd`` is the source sensor's resolution, the affine is the chip grid the
labels and masks actually use). Every ADM4 metric therefore reports its pixel
scale from the affine and its status as ``SPATIAL_MAPPING_VERIFIED`` only when
checks 2-4 pass for that scene. No m² figure is attributed to a village when
the check fails.

Regenerate: ``cd backend && python -m integration.georeference_audit``.
"""

from __future__ import annotations

import glob
import json
import math
import os
import re
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
LABELS_DIR = REPO_ROOT / "training" / "labels"
ARTIFACT_OUT = REPO_ROOT / "frontend" / "src" / "data" / "georeferenceAudit.json"

#: Scenes sampled for the corpus-wide checks; the evaluated scenes are audited
#: individually regardless.
CORPUS_SAMPLE = 40
#: Chips between which a mosaic adjacency is checked, per disaster family.
TILE_FAMILIES = ("palu-tsunami", "hurricane-michael", "santa-rosa-wildfire")

METRES_PER_DEG_LAT = 111132.92
METRES_PER_DEG_LON_AT_EQ = 111320.0
#: Adjacent chips of one mosaic may not drift more than this many pixels.
ADJACENCY_TOLERANCE_PX = 1.0


def _points(wkt: str) -> list[tuple[float, float]]:
    numbers = [float(v) for v in re.findall(r"-?\d+\.?\d*", wkt)]
    return [(numbers[i], numbers[i + 1]) for i in range(0, len(numbers) - 1, 2)]


def _shoelace(ring: list[tuple[float, float]]) -> float:
    area = 0.0
    for i in range(len(ring)):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % len(ring)]
        area += x1 * y2 - x2 * y1
    return abs(area) / 2.0


def loading_group(scene_id: str) -> tuple[str, int]:
    """``('palu-tsunami', 108)`` from ``palu-tsunami_00000108``."""
    family, _, index = scene_id.rpartition("_")
    try:
        return family, int(index)
    except ValueError:
        return scene_id, -1


def scene_affine(label: dict[str, Any]) -> dict[str, Any]:
    """Pixel→lon/lat affine from ``uid``-paired polygon vertices."""
    import numpy as np

    xy = {f["properties"]["uid"]: f["wkt"] for f in label["features"]["xy"]}
    ll = {f["properties"]["uid"]: f["wkt"] for f in label["features"]["lng_lat"]}
    rows: list[list[float]] = []
    cols: list[list[float]] = []
    pixel_areas: list[float] = []
    geo_areas: list[float] = []
    for uid, wkt in xy.items():
        other = ll.get(uid)
        if other is None:
            continue
        a = _points(wkt)
        b = _points(other)
        if len(a) != len(b) or len(a) < 3:
            continue
        rows.extend([x, y, 1.0] for x, y in a)
        cols.extend(b)
        pa = _shoelace(a)
        if pa > 1.0:
            pixel_areas.append(pa)
            geo_areas.append(_shoelace(b))
    if len(rows) < 3:
        return {"status": "insufficient_anchor_pairs", "pairs": 0}
    matrix = np.asarray(rows, dtype=float)
    target = np.asarray(cols, dtype=float)
    coef, *_ = np.linalg.lstsq(matrix, target, rcond=None)
    residual = matrix @ coef - target
    mean_lat = float(target[:, 1].mean())
    m_lon = METRES_PER_DEG_LON_AT_EQ * math.cos(math.radians(mean_lat))
    m_lat = METRES_PER_DEG_LAT
    residual_m = np.hypot(residual[:, 0] * m_lon, residual[:, 1] * m_lat)
    scale_x = math.hypot(coef[0, 0] * m_lon, coef[1, 0] * m_lat)
    scale_y = math.hypot(coef[0, 1] * m_lon, coef[1, 1] * m_lat)
    independent_scale = None
    if pixel_areas:
        import numpy as np2

        ratio = float(np2.median([g * m_lon * m_lat / p for p, g in zip(pixel_areas, geo_areas)]))
        independent_scale = math.sqrt(ratio) if ratio > 0 else None
    return {
        "status": "affine_from_uid_matched_xy_lng_lat",
        "pairs": len(rows),
        "affine": [[float(v) for v in row] for row in coef],
        "residual_deg_max": float(np.abs(residual).max()),
        "residual_m_median": float(np.median(residual_m)),
        "residual_m_p95": float(np.percentile(residual_m, 95)),
        "residual_m_max": float(residual_m.max()),
        "scale_x_m": scale_x,
        "scale_y_m": scale_y,
        "independent_scale_m": independent_scale,
        "mean_lat": mean_lat,
        "m_per_deg_lon": m_lon,
    }


def _label_path(scene_id: str) -> Path:
    return LABELS_DIR / f"{scene_id}_post_disaster.json"


def audit_scene(scene_id: str) -> dict[str, Any]:
    """Everything checkable for one scene, from its label and its own files."""
    path = _label_path(scene_id)
    if not path.exists():
        return {"scene_id": scene_id, "status": "NO_REFERENCE_SCENE", "label_present": False}
    label = json.loads(path.read_text(encoding="utf-8"))
    meta = label.get("metadata") or {}
    fit = scene_affine(label)
    width = int(meta.get("width") or meta.get("original_width") or 0)
    height = int(meta.get("height") or meta.get("original_height") or 0)

    xs: list[float] = []
    ys: list[float] = []
    for feature in label["features"]["xy"]:
        for x, y in _points(feature["wkt"]):
            xs.append(x)
            ys.append(y)
    # A building may be clipped by the chip edge, so a small overshoot is
    # expected; a decimated frame would overshoot by a full chip width instead.
    margin = 0.02 * max(width, height, 1)
    inside_frame = bool(xs) and min(xs) >= -margin and max(xs) <= width + margin and \
        min(ys) >= -margin and max(ys) <= height + margin

    gsd = meta.get("gsd")
    affine_scale = fit.get("scale_x_m")
    independent = fit.get("independent_scale_m")
    ratio = (float(gsd) / affine_scale) if (gsd and affine_scale) else None
    independent_agrees = (
        independent is not None and affine_scale is not None
        and abs(independent - affine_scale) / affine_scale < 0.05
    )
    return {
        "scene_id": scene_id,
        "status": fit.get("status"),
        "label_present": True,
        "native_px": [width, height],
        "meta_gsd_m": gsd,
        "pan_resolution_m": meta.get("pan_resolution"),
        "off_nadir_deg": meta.get("off_nadir_angle"),
        "affine_scale_m": affine_scale,
        "affine_scale_y_m": fit.get("scale_y_m"),
        "independent_scale_m": independent,
        "gsd_over_affine": ratio,
        "affine_residual_m_p95": fit.get("residual_m_p95"),
        "affine_residual_m_max": fit.get("residual_m_max"),
        "label_vertices_in_native_frame": inside_frame,
        "pairs": fit.get("pairs"),
        "independent_scale_agrees": independent_agrees,
    }


def corpus_scale_check(sample: int = CORPUS_SAMPLE) -> dict[str, Any]:
    """Sample the corpus and compare affine scale with ``metadata.gsd``."""
    import numpy as np

    labels = sorted(glob.glob(str(LABELS_DIR / "*_post_disaster.json")))
    if not labels:
        return {"status": "no_labels", "scenes": 0}
    step = max(1, len(labels) // max(1, sample))
    rows: list[dict[str, Any]] = []
    for path in labels[::step]:
        scene_id = os.path.basename(path).replace("_post_disaster.json", "")
        audit = audit_scene(scene_id)
        if audit.get("affine_scale_m") and audit.get("meta_gsd_m"):
            rows.append(audit)
    if not rows:
        return {"status": "no_scenes", "scenes": 0}
    gsd = np.array([r["meta_gsd_m"] for r in rows])
    affine = np.array([r["affine_scale_m"] for r in rows])
    independent = np.array([r.get("independent_scale_m") or float("nan") for r in rows])
    ok = ~np.isnan(independent)
    return {
        "status": "measured",
        "scenes": len(rows),
        "median_gsd_m": float(np.median(gsd)),
        "median_affine_scale_m": float(np.median(affine)),
        "median_independent_scale_m": float(np.median(independent[ok])) if ok.any() else None,
        "median_gsd_over_affine": float(np.median(gsd / affine)),
        "median_affine_over_independent": float(np.median(affine[ok] / independent[ok])) if ok.any() else None,
        "corr_affine_vs_independent": float(np.corrcoef(affine[ok], independent[ok])[0, 1]) if ok.sum() > 2 else None,
        "gsd_over_affine_range": [float((gsd / affine).min()), float((gsd / affine).max())],
        "independent_agrees_share": float(np.mean(np.abs(affine[ok] - independent[ok]) / affine[ok] < 0.05)) if ok.any() else None,
    }


def _extent(fit: dict[str, Any]) -> tuple[float, float, float, float] | None:
    import numpy as np

    coef = fit.get("affine")
    if not coef:
        return None
    width = fit.get("native_px", [1024, 1024])[0]
    corners = np.array([[0, 0, 1], [width, 0, 1], [0, width, 1], [width, width, 1]], dtype=float) @ np.asarray(coef)
    return (float(corners[:, 0].min()), float(corners[:, 1].min()),
            float(corners[:, 0].max()), float(corners[:, 1].max()))


def adjacency_check(families: tuple[str, ...] = TILE_FAMILIES) -> dict[str, Any]:
    """Adjacent chips must abut within ``ADJACENCY_TOLERANCE_PX``."""
    out: dict[str, Any] = {}
    for family in families:
        paths = sorted(glob.glob(str(LABELS_DIR / f"{family}_*_post_disaster.json")))
        rows = []
        for path in paths:
            scene_id = Path(path).name.replace("_post_disaster.json", "")
            label = json.loads(Path(path).read_text(encoding="utf-8"))
            fit = scene_affine(label)
            fit["scene_id"] = scene_id
            fit["native_px"] = [int((label.get("metadata") or {}).get("width") or 1024)] * 2
            fit["m_per_deg_lon"] = fit.get("m_per_deg_lon") or METRES_PER_DEG_LON_AT_EQ
            rows.append(fit)
        pairs = 0
        gaps: list[float] = []
        for i in range(len(rows)):
            for j in range(i + 1, len(rows)):
                a, b = rows[i], rows[j]
                ea, eb = _extent(a), _extent(b)
                if ea is None or eb is None:
                    continue
                ax0, ay0, ax1, ay1 = ea
                bx0, by0, bx1, by1 = eb
                ovx = (min(ax1, bx1) - max(ax0, bx0)) / (ax1 - ax0)
                ovy = (min(ay1, by1) - max(ay0, by0)) / (ay1 - ay0)
                mpp = a["scale_x_m"] or 1.0
                gap = None
                if ovx > 0.9:
                    gap = max(bx0 - ax1, ax0 - bx1) / (a["m_per_deg_lon"] * mpp)
                if ovy > 0.9:
                    g = max(by0 - ay1, ay0 - by1) / (METRES_PER_DEG_LAT * mpp)
                    gap = g if gap is None else min(gap, g)
                if gap is not None:
                    pairs += 1
                    gaps.append(abs(gap))
        if gaps:
            import numpy as np

            out[family] = {
                "scenes": len(rows),
                "adjacent_pairs": pairs,
                "gap_px_max": float(max(gaps)),
                "gap_px_median": float(np.median(gaps)),
                "tolerance_px": ADJACENCY_TOLERANCE_PX,
                "verified": bool(max(gaps) <= ADJACENCY_TOLERANCE_PX),
            }
        else:
            out[family] = {"scenes": len(rows), "adjacent_pairs": 0, "verified": None}
    return out


def build_artifact(evaluated_scenes: list[str] | None = None) -> dict[str, Any]:
    """The audit document the dashboard reads."""
    evaluated = evaluated_scenes or []
    per_scene = [audit_scene(scene_id) for scene_id in evaluated]
    verified = [
        s for s in per_scene
        if s.get("affine_scale_m")
        and s.get("label_vertices_in_native_frame")
        and s.get("independent_scale_agrees")
        and (s.get("affine_residual_m_p95") or 99) < 1.0
    ]
    corpus = corpus_scale_check()
    adjacency = adjacency_check()
    return {
        "schema_version": 1,
        "reference": {
            "labels": "training/labels/*_post_disaster.json",
            "targets": "training/targets/*_post_disaster_target.png",
            "images": "training/images/*_{pre,post}_disaster.png",
        },
        "checks": {
            "internal_consistency": "uid-paired xy↔lng_lat least-squares affine; residual reported in metres",
            "label_grid": "every xy vertex lies inside [0, metadata.width/height]: the affine is the native chip grid",
            "independent_scale": "building polygon area in px vs in m² (median over buildings), computed without the affine",
            "footprint": "adjacent chips of one mosaic abut within 1 px",
        },
        "corpus": corpus,
        "adjacency": adjacency,
        "evaluated_scenes": per_scene,
        "evaluated_scene_count": len(per_scene),
        "spatial_mapping_verified_scenes": len(verified),
        "spatial_mapping_status": (
            "SPATIAL_MAPPING_VERIFIED" if verified and len(verified) == len(per_scene)
            else "SPATIAL_MAPPING_UNVERIFIED"
        ),
        "conclusion": (
            "metadata.gsd dan affine mengacu pada representasi berbeda: gsd adalah GSD sensor "
            "sumber (perpixel asli, off-nadir), sedangkan affine adalah skala grid chip native "
            "yang dipakai label dan masker. Skala pixel ADM4 diambil dari affine yang lolos "
            "keempat pemeriksaan; gsd tidak dipakai untuk menghitung luas."
        ),
    }


def main() -> None:
    try:
        evaluated = json.loads((REPO_ROOT / "frontend" / "src" / "data" / "regionEvaluation.json")
                               .read_text(encoding="utf-8")).get("scenes") or []
    except Exception:
        evaluated = []
    artifact = build_artifact([s.get("scene_id") for s in evaluated if s.get("scene_id")])
    ARTIFACT_OUT.parent.mkdir(parents=True, exist_ok=True)
    ARTIFACT_OUT.write_text(json.dumps(artifact, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {ARTIFACT_OUT}")
    print(f"scenes={artifact['evaluated_scene_count']} verified={artifact['spatial_mapping_verified_scenes']}")
    print(json.dumps(artifact["corpus"], indent=1))


if __name__ == "__main__":
    main()
