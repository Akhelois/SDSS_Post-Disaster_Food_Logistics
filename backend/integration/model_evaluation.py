"""Per-ADM4 evaluation of the SDSS models against real reference data.

Nothing here fabricates a reference. Scope, decided by the Phase 2J audit:

* **CNN** — evaluated against the xBD reference masks shipped with the corpus
  (``training/targets``), on the *held-out test split* of
  ``backend/model/train_model.ipynb`` reproduced exactly (sorted post images,
  ``random_state=42``, 70/15/15). A metric is attached to a village only when a
  reference mask exists inside that village's ADM4 polygon, so no village gets
  a borrowed or interpolated figure.
* **DNN** — not evaluated. ``fact_impact`` is absent and
  ``model/itemized_logistics_dl_model.h5`` does not exist; the only ADM4-level
  need figure is SADD ``estimasi``, a calculator output rather than an observed
  distribution. Those rows are ``SADD_REFERENCE`` at best, never ground truth,
  so no MAE/RMSE/MAPE is computed from them.
* **MCDA** — a deterministic scoring rule, not a prediction; it carries no
  Dice/IoU/MAE. Its per-village values come from the live payload, not here.

Reference semantics, verified against this repository's label JSON: an xBD
target pixel is ``0`` background, ``1`` no-damage building, ``2`` minor,
``3`` major, ``4`` destroyed. Damage means ``value in (2, 3, 4)``. The training
pipeline binarised with ``mask > 0`` (``train_model.ipynb:load_and_preprocess``),
which counts intact buildings as damage; that discrepancy is reported as a
finding, not silently repaired, and neither the artefact nor its threshold is
changed.

Regenerate: ``cd backend && python -m integration.model_evaluation``.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
IMAGES_DIR = REPO_ROOT / "training" / "images"
TARGETS_DIR = REPO_ROOT / "training" / "targets"
LABELS_DIR = REPO_ROOT / "training" / "labels"
BOUNDARY_PARQUET = BACKEND_ROOT / "data" / "batas_desa" / "IDN_Final_WGS84.parquet"
CNN_ARTIFACT = BACKEND_ROOT / "model" / "model_sdss.h5"
DNN_ARTIFACT = BACKEND_ROOT / "model" / "model_logistics.h5"
ITEMIZED_ARTIFACT = BACKEND_ROOT / "model" / "itemized_logistics_dl_model.h5"
FACT_IMPACT = BACKEND_ROOT / "integration_store" / "published" / "fact_impact.json"
ARTIFACT_OUT = REPO_ROOT / "frontend" / "src" / "data" / "regionEvaluation.json"

IMG_SIZE = (256, 256)
#: xBD target pixel values denoting damage (minor, major, destroyed).
REFERENCE_DAMAGE_VALUES = (2, 3, 4)
#: ``pipeline/inference.py`` binarises at 0.5; the manuscript's held-out
#: threshold t* = 0.90 was selected on the validation split. Both are reported,
#: each labelled, so neither is presented as the only truth.
MASK_THRESHOLDS = ((0.5, "production_inference_threshold"), (0.9, "validation_selected_threshold"))

SCHEMA_VERSION = 3
EVALUATION_TYPE_CNN = "cnn_segmentation_adm4"
CNN_STATUS_VALID = "VALID_REFERENCE"
EVALUATION_TYPE_DNN = "dnn_logistics_adm4"
DNN_STATUS_INSUFFICIENT = "INSUFFICIENT_REFERENCE_DATA"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# reference corpus
# ---------------------------------------------------------------------------
def reference_scenes() -> list[dict[str, Any]]:
    """Every scene with a pre image, a post image, a reference target and a label."""
    scenes: list[dict[str, Any]] = []
    for post in sorted(IMAGES_DIR.glob("*_post_disaster.png")):
        scene_id = post.name[: -len("_post_disaster.png")]
        target = TARGETS_DIR / f"{scene_id}_post_disaster_target.png"
        label = LABELS_DIR / f"{scene_id}_post_disaster.json"
        pre = IMAGES_DIR / f"{scene_id}_pre_disaster.png"
        if not (target.exists() and label.exists() and pre.exists()):
            continue
        scenes.append(
            {
                "scene_id": scene_id,
                "pre": str(pre),
                "post": str(post),
                "target": str(target),
                "label": str(label),
            }
        )
    return scenes


def held_out_test_split() -> list[dict[str, Any]]:
    """Reproduce the notebook's exact test split (``random_state=42``)."""
    from sklearn.model_selection import train_test_split

    scenes = reference_scenes()
    pairs = [(s["pre"], s["post"]) for s in scenes]
    targets = [s["target"] for s in scenes]
    _, temp_pairs, _, temp_targets = train_test_split(
        pairs, targets, test_size=0.30, random_state=42
    )
    _, test_pairs, _, test_targets = train_test_split(
        temp_pairs, temp_targets, test_size=0.50, random_state=42
    )
    by_post = {s["post"]: s for s in scenes}
    out: list[dict[str, Any]] = []
    for (_pre, post), target in zip(test_pairs, test_targets):
        record = dict(by_post[post])
        record["target"] = target
        out.append(record)
    return out


def _polygon_points(wkt: str) -> list[tuple[float, float]]:
    numbers = [float(v) for v in re.findall(r"-?\d+\.?\d*", wkt)]
    return [(numbers[i], numbers[i + 1]) for i in range(0, len(numbers) - 1, 2)]


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# georeferencing
# ---------------------------------------------------------------------------
def scene_affine(label: dict[str, Any]) -> tuple[list[list[float]], str]:
    """Least-squares affine map (native pixel -> lon/lat), paired by polygon ``uid``.

    ``features.xy`` and ``features.lng_lat`` hold the same footprints in two
    coordinate systems. Pairing by ``uid`` matters: in this corpus the two
    arrays are not always parallel (several scenes have a different vertex
    count per polygon), so index pairing silently mismatches vertices. With
    ``uid`` pairing the residual is ~1e-9 degrees, i.e. exactly invertible.
    """
    import numpy as np

    xy = {f["properties"]["uid"]: f["wkt"] for f in label["features"]["xy"]}
    ll = {f["properties"]["uid"]: f["wkt"] for f in label["features"]["lng_lat"]}
    rows: list[list[float]] = []
    cols: list[list[float]] = []
    for uid, wkt in xy.items():
        other = ll.get(uid)
        if other is None:
            continue
        a = _polygon_points(wkt)
        b = _polygon_points(other)
        if len(a) != len(b):
            continue
        for (x, y), (lon, lat) in zip(a, b):
            rows.append([x, y, 1.0])
            cols.append([lon, lat])
    if len(rows) < 3:
        return [], "insufficient_anchor_pairs"
    coef, *_ = np.linalg.lstsq(np.asarray(rows), np.asarray(cols), rcond=None)
    return [[float(v) for v in row] for row in coef], "affine_from_uid_matched_xy_lng_lat"


def grid_coordinates(coef: list[list[float]], native_px: int) -> tuple[Any, float]:
    """Grid-centre lon/lat (256x256) and the area of one grid pixel in m².

    ``native_px`` is the scene's native pixel width (``metadata.width``), i.e.
    what the 256x256 grid resamples from. The pixel area comes from the affine's
    own scale — the reference's georeferencing — so no resolution is assumed.
    """
    import numpy as np

    step = native_px / IMG_SIZE[0]
    idx = (np.arange(IMG_SIZE[0]) + 0.5) * step
    xx, yy = np.meshgrid(idx, idx)
    ones = np.ones_like(xx)
    stacked = np.stack([xx.ravel(), yy.ravel(), ones.ravel()], axis=1)
    mapped = stacked @ np.asarray(coef)
    lon = mapped[:, 0].reshape(IMG_SIZE)
    lat = mapped[:, 1].reshape(IMG_SIZE)
    metres_per_deg_lat = 111132.92
    metres_per_deg_lon = 111320.0 * float(np.cos(np.deg2rad(float(np.mean(lat)))))
    m_per_px_lon = abs(coef[0][0]) * metres_per_deg_lon * step
    m_per_px_lat = abs(coef[1][1]) * metres_per_deg_lat * step
    return (lon, lat), float(m_per_px_lon * m_per_px_lat)


# ---------------------------------------------------------------------------
# imagery / inference
# ---------------------------------------------------------------------------
def _load_rgb(path: str):
    import cv2

    image = cv2.imread(str(path))
    if image is None:
        raise FileNotFoundError(path)
    image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    return cv2.resize(image, IMG_SIZE).astype("float32") / 255.0


def _load_reference(path: str):
    import cv2
    import numpy as np

    mask = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if mask is None:
        raise FileNotFoundError(path)
    mask = cv2.resize(mask, IMG_SIZE, interpolation=cv2.INTER_NEAREST)
    return np.isin(mask, REFERENCE_DAMAGE_VALUES)


_MODEL = None


def load_cnn():
    global _MODEL
    if _MODEL is None:
        from tensorflow import keras

        from pipeline.model import bce_dice_loss, dice_coef, weighted_bce_dice_loss

        _MODEL = keras.models.load_model(
            str(CNN_ARTIFACT),
            compile=False,
            custom_objects={
                "bce_dice_loss": bce_dice_loss,
                "weighted_bce_dice_loss": weighted_bce_dice_loss,
                "dice_coef": dice_coef,
            },
        )
    return _MODEL


def predict_probability(scene: dict[str, Any]):
    """6-channel [pre, post] inference — the artefact's own training contract."""
    import numpy as np

    model = load_cnn()
    pre = _load_rgb(scene["pre"])
    post = _load_rgb(scene["post"])
    combined = np.concatenate([pre, post], axis=-1)[None]
    return model.predict(combined, verbose=0)[0, :, :, 0]


# ---------------------------------------------------------------------------
# boundaries
# ---------------------------------------------------------------------------
def load_boundaries():
    import geopandas as gpd
    import pandas as pd
    from shapely import wkb

    frame = pd.read_parquet(BOUNDARY_PARQUET)
    frame["geometry"] = [wkb.loads(b) for b in frame["geometry"]]
    return gpd.GeoDataFrame(frame, geometry="geometry", crs="EPSG:4326")


def _inside_polygon(lon: Any, lat: Any, polygon):
    """Boolean grid: which grid centres fall inside this lon/lat polygon."""
    import numpy as np
    from matplotlib.path import Path as MplPath

    if polygon.geom_type == "MultiPolygon":
        inside = np.zeros(lon.shape, dtype=bool)
        for part in polygon.geoms:
            inside |= _inside_polygon(lon, lat, part)
        return inside
    path = MplPath(np.asarray(polygon.exterior.coords))
    return path.contains_points(np.column_stack([lon.ravel(), lat.ravel()])).reshape(lon.shape)


# ---------------------------------------------------------------------------
# metrics
# ---------------------------------------------------------------------------
def pixel_metrics(pred: Any, reference: Any, threshold: float, area_m2: float) -> dict[str, Any]:
    import numpy as np

    binary = pred >= threshold
    tp = int(np.count_nonzero(binary & reference))
    fp = int(np.count_nonzero(binary & ~reference))
    fn = int(np.count_nonzero(~binary & reference))
    tn = int(np.count_nonzero(~binary & ~reference))
    ref_px = int(np.count_nonzero(reference))
    pred_px = int(np.count_nonzero(binary))
    return {
        "threshold": threshold,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "dice": round((2.0 * tp) / (2.0 * tp + fp + fn), 6) if (2 * tp + fp + fn) else None,
        "iou": round(tp / (tp + fp + fn), 6) if (tp + fp + fn) else None,
        "precision": round(tp / (tp + fp), 6) if (tp + fp) else None,
        "recall": round(tp / (tp + fn), 6) if (tp + fn) else None,
        "reference_damaged_px": ref_px,
        "predicted_damaged_px": pred_px,
        "reference_area_m2": round(ref_px * area_m2, 1),
        "predicted_area_m2": round(pred_px * area_m2, 1),
    }


def pooled_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Pool integer counts, then derive the ratios — never average ratios."""
    tp = sum(r["tp"] for r in rows)
    fp = sum(r["fp"] for r in rows)
    fn = sum(r["fn"] for r in rows)
    tn = sum(r["tn"] for r in rows)
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "dice": round((2.0 * tp) / (2.0 * tp + fp + fn), 6) if (2 * tp + fp + fn) else None,
        "iou": round(tp / (tp + fp + fn), 6) if (tp + fp + fn) else None,
        "precision": round(tp / (tp + fp), 6) if (tp + fp) else None,
        "recall": round(tp / (tp + fn), 6) if (tp + fn) else None,
        "reference_damaged_px": sum(r["reference_damaged_px"] for r in rows),
        "predicted_damaged_px": sum(r["predicted_damaged_px"] for r in rows),
        "reference_area_m2": round(sum(r["reference_area_m2"] for r in rows), 1),
        "predicted_area_m2": round(sum(r["predicted_area_m2"] for r in rows), 1),
    }


# ---------------------------------------------------------------------------
# per-region CNN evaluation
# ---------------------------------------------------------------------------
def evaluate_cnn(boundaries=None) -> dict[str, Any]:
    import numpy as np
    from shapely.geometry import box

    boundaries = boundaries if boundaries is not None else load_boundaries()
    scenes = held_out_test_split()
    per_region: dict[str, dict[str, Any]] = {}
    skipped: list[dict[str, Any]] = []
    scene_index: list[dict[str, Any]] = []
    hash_parts: list[str] = []

    for scene in scenes:
        label = _load_json(Path(scene["label"]))
        coef, method = scene_affine(label)
        if not coef:
            skipped.append({"scene_id": scene["scene_id"], "reason": method})
            continue
        native_px = int(label["metadata"].get("width") or IMG_SIZE[0])
        (lon, lat), pixel_area = grid_coordinates(coef, native_px)
        extent = (float(lon.min()), float(lat.min()), float(lon.max()), float(lat.max()))
        candidates = boundaries[boundaries.intersects(box(*extent))]
        if candidates.empty:
            skipped.append(
                {"scene_id": scene["scene_id"], "reason": "footprint outside every ADM4 polygon"}
            )
            continue

        prob = predict_probability(scene)
        reference = _load_reference(scene["target"])
        pre_capture = _load_json(LABELS_DIR / f"{scene['scene_id']}_pre_disaster.json")["metadata"]
        post_capture = label["metadata"]
        scene_index.append(
            {
                "scene_id": scene["scene_id"],
                "capture_pre": pre_capture.get("capture_date"),
                "capture_post": post_capture.get("capture_date"),
                "disaster": post_capture.get("disaster"),
                "gsd_m": post_capture.get("gsd"),
                "native_px": native_px,
                "georeference_method": method,
                "grid_pixel_area_m2": round(pixel_area, 3),
                "adm4_codes": [str(c) for c in candidates["ADM4_PCODE"].tolist()],
            }
        )
        hash_parts.append(
            f"{scene['scene_id']}:{_sha256_file(Path(scene['target']))}:{_sha256_file(Path(scene['pre']))}"
        )

        for _, village in candidates.iterrows():
            inside = _inside_polygon(lon, lat, village.geometry)
            sampled = int(np.count_nonzero(inside))
            if sampled == 0:
                continue
            code = str(village["ADM4_PCODE"]).strip()
            entry = per_region.setdefault(
                code,
                {
                    "adm4_code": code,
                    "desa": str(village.get("ADM4_EN") or ""),
                    "kecamatan": str(village.get("ADM3_EN") or ""),
                    "kabupaten": str(village.get("ADM2_EN") or ""),
                    "provinsi": str(village.get("ADM1_EN") or ""),
                    "evaluation_type": EVALUATION_TYPE_CNN,
                    "model_artifact": "model/model_sdss.h5",
                    "reference_source": "xBD reference mask (training/targets, held-out test split)",
                    "reference_semantics": (
                        "xBD pixel value in {2 minor, 3 major, 4 destroyed} = damaged; "
                        "1 no-damage building; 0 background"
                    ),
                    "reference_period": None,
                    "prediction_period": None,
                    "georeference_method": method,
                    "scenes": [],
                    "samples": [],
                },
            )
            entry["scenes"].append(scene["scene_id"])
            start_period = pre_capture.get("capture_date")
            end_period = post_capture.get("capture_date")
            if start_period:
                entry["reference_period"] = start_period
            entry["prediction_period"] = end_period
            for threshold, kind in MASK_THRESHOLDS:
                metrics = pixel_metrics(prob[inside], reference[inside], threshold, pixel_area)
                metrics["threshold_kind"] = kind
                metrics["sampled_px"] = sampled
                metrics["scene_id"] = scene["scene_id"]
                metrics["grid_pixel_area_m2"] = round(pixel_area, 3)
                entry["samples"].append(metrics)

    for entry in per_region.values():
        # One threshold is one full sampling of the grid; a scene is counted once,
        # from the production threshold, never summed across both thresholds.
        production = MASK_THRESHOLDS[0][0]
        entry["sample_count"] = len({s["scene_id"] for s in entry["samples"]})
        entry["pixel_count"] = sum(
            s["sampled_px"] for s in entry["samples"] if s["threshold"] == production
        )
        entry["scenes"] = sorted(set(entry["scenes"]))
        by_threshold: dict[str, dict[str, Any]] = {}
        for threshold, kind in MASK_THRESHOLDS:
            rows = [s for s in entry["samples"] if s["threshold"] == threshold]
            summary = pooled_metrics(rows)
            summary["threshold"] = threshold
            summary["threshold_kind"] = kind
            summary["scene_count"] = len(rows)
            summary["sampled_px"] = sum(r["sampled_px"] for r in rows)
            by_threshold[str(threshold)] = summary
        entry["metrics_by_threshold"] = by_threshold
        entry["metric_status"] = CNN_STATUS_VALID if entry["sample_count"] > 0 else "NO_SAMPLE"
        # The sample list is the reproducible trace; the summary is derived.
        entry["evaluation_data_hash"] = _sha256_json(
            {
                "adm4_code": entry["adm4_code"],
                "scenes": entry["scenes"],
                "samples": entry["samples"],
            }
        )

    return {
        "per_region": per_region,
        "skipped_scenes": skipped,
        "scene_index": scene_index,
        "corpus_hash": _sha256_text("|".join(sorted(hash_parts))),
    }


def _sha256_json(payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return _sha256_text(canonical)


# ---------------------------------------------------------------------------
# DNN: reference availability (no metric can be computed)
# ---------------------------------------------------------------------------
def _published(name: str) -> dict[str, Any] | None:
    path = BACKEND_ROOT / "integration_store" / "published" / f"{name}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _latest_by_code(document: dict[str, Any] | None, key: str) -> dict[str, dict[str, Any]]:
    """The most recent published row per ADM4 code (same rule as the store)."""
    if not document:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for row in document.get("rows", []):
        code = str(row.get("admin_code") or "").strip().upper()
        if not code:
            continue
        current = out.get(code)
        if current is None or str(row.get(key, "")) >= str(current.get(key, "")):
            out[code] = row
    return out


def sadd_estimasi_beras() -> dict[str, dict[str, Any]]:
    """SADD ``estimasi`` beras rows per ADM4 — a *calculator* output, not a measurement.

    Only ``beras_kg`` overlaps the model's 17 columns, and only in the same unit
    (``Kg``). Everything else in SADD's catalog is either a different item or a
    different unit, so it is not comparable to any model head.
    """
    document = _published("fact_needs")
    out: dict[str, dict[str, Any]] = {}
    if not document:
        return out
    for row in document.get("rows", []):
        if str(row.get("granularity") or "") != "adm4":
            continue
        if str(row.get("category_code") or "") != "beras_kg":
            continue
        if str(row.get("section") or "") != "estimasi":
            continue
        if str(row.get("subgroup_code") or "") != "umum":
            continue
        if str(row.get("horizon") or "") != "need_7d":
            continue
        code = str(row.get("admin_code") or "").strip().upper()
        if not code:
            continue
        value = row.get("value")
        if value is None or float(value) <= 0:
            continue
        out[code] = {
            "desa": row.get("desa"),
            "kecamatan": row.get("kecamatan"),
            "kabupaten": row.get("kabupaten"),
            "provinsi": row.get("provinsi"),
            "value": float(value),
            "unit": "kg",
            "item_label": row.get("item_label"),
            "measure_kind": row.get("measure_kind"),
            "section": row.get("section"),
            "horizon": row.get("horizon"),
            "horizon_days": row.get("horizon_days"),
            "period": row.get("period"),
            "fetched_at": row.get("fetched_at"),
            "record_id": row.get("record_id"),
            "source_payload_sha256": row.get("source_payload_sha256"),
            "baseline": row.get("baseline"),
            "baseline_unit": row.get("calc_unit"),
            "identity_evidence": row.get("identity_evidence"),
        }
    return out


def evaluate_dnn(adm4_codes: list[str]) -> dict[str, Any]:
    """Per-village DNN status. Every village is ``INSUFFICIENT_REFERENCE_DATA``.

    Why the verdict is the same for all villages, from the data itself:

    * ``fact_impact`` is not published, so no village has a measured
      ``affected_kk`` or ``damage_count``; ``build_inputs`` in
      :mod:`services.region_prediction` refuses those villages, so there is no
      model prediction to compare against.
    * ``model/itemized_logistics_dl_model.h5`` is absent, so the payload's 17
      values come from the documented arithmetic fallback.
    * SADD ``estimasi`` ``beras_kg`` exists for a subset of villages, but it is
      SADD's own calculator output (``measure_kind='calculator_estimate'``),
      i.e. an external estimate rather than a recorded distribution. It is
      published here as ``SADD_REFERENCE`` for comparison only; no MAE, RMSE or
      MAPE is derived from it.
    """
    population = _latest_by_code(_published("fact_population"), "year")
    households = _latest_by_code(_published("fact_households"), "period")
    sadd_beras = sadd_estimasi_beras()

    per_region: dict[str, dict[str, Any]] = {}
    for code in sorted(adm4_codes):
        pop_row = population.get(code)
        hh_row = households.get(code)
        reference = sadd_beras.get(code)
        missing = []
        if pop_row is None:
            missing.append("total_population")
        if hh_row is None:
            missing.append("dukcapil_kk")
        missing.extend(["affected_kk", "damage_count"])
        per_region[code] = {
            "adm4_code": code,
            "desa": (reference or {}).get("desa") or "",
            "kecamatan": (reference or {}).get("kecamatan") or "",
            "kabupaten": (reference or {}).get("kabupaten") or "",
            "provinsi": (reference or {}).get("provinsi") or "",
            "evaluation_type": EVALUATION_TYPE_DNN,
            "model_artifact": "model/model_logistics.h5",
            "model_version": _sha256_file(DNN_ARTIFACT)[:12] if DNN_ARTIFACT.exists() else None,
            "metric_status": DNN_STATUS_INSUFFICIENT,
            "reason": (
                "Tidak ada target referensi terukur per desa: fact_impact belum "
                "dipublikasikan sehingga affected_kk dan damage_count tidak ada, "
                "dan artefak model/itemized_logistics_dl_model.h5 tidak tersedia. "
                "17 nilai pada payload berasal dari formula cadangan."
            ),
            "missing_model_inputs": missing,
            "inputs_available": {
                "total_population": (
                    float(pop_row["value"]) if pop_row and pop_row.get("value") is not None else None
                ),
                "total_population_source": "WorldPop R2025A_100m" if pop_row else None,
                "dukcapil_total_kk": (
                    float(hh_row["value"]) if hh_row and hh_row.get("value") is not None else None
                ),
                "dukcapil_period": hh_row.get("period") if hh_row else None,
                "affected_kk": None,
                "damage_count": None,
            },
            "sadd_reference": None
            if reference is None
            else {
                "label": "SADD_REFERENCE",
                "reference_source": "inalogpal_sadd",
                "reference_measure": "calculator_estimate",
                "reference_period": reference["period"],
                "reference_horizon": reference["horizon"],
                "reference_horizon_days": reference["horizon_days"],
                "item_code": "beras_kg",
                "value": reference["value"],
                "unit": reference["unit"],
                "record_id": reference["record_id"],
                "source_payload_sha256": reference["source_payload_sha256"],
                "period_fetched_at": reference["fetched_at"],
                "comparable_to_model": (
                    "Hanya bila affected_kk/damage_count terukur tersedia dan horizon "
                    "dikonversi dengan aturan linear_daily; keduanya belum terpenuhi."
                ),
            },
        }

    return {
        "per_region": per_region,
        "artifacts": {
            "model_logistics.h5": {
                "present": DNN_ARTIFACT.exists(),
                "sha256": _sha256_file(DNN_ARTIFACT) if DNN_ARTIFACT.exists() else None,
                "used_by_payload": False,
            },
            "itemized_logistics_dl_model.h5": {
                "present": ITEMIZED_ARTIFACT.exists(),
                "sha256": _sha256_file(ITEMIZED_ARTIFACT) if ITEMIZED_ARTIFACT.exists() else None,
                "used_by_payload": True,
            },
            "fact_impact": {"present": FACT_IMPACT.exists()},
        },
        "sadd_reference_available": len(sadd_beras),
        "population_available": len(population),
        "households_available": len(households),
    }


# ---------------------------------------------------------------------------
# artifact assembly
# ---------------------------------------------------------------------------
def build_artifact() -> dict[str, Any]:
    """Compose the static per-region evaluation artifact the dashboard reads.

    The per-village universe is ``CNN-referenced ∪ SADD-referenced``. Villages
    outside it carry no reference of any kind, so they are reported as coverage
    gaps rather than as villages scored zero.
    """
    boundaries = load_boundaries()
    cnn = evaluate_cnn(boundaries)
    sadd_codes = set(sadd_estimasi_beras())
    cnn_codes = set(cnn["per_region"])
    dnn = evaluate_dnn(sorted(cnn_codes | sadd_codes))

    dnn_evaluable = [c for c, r in dnn["per_region"].items() if r["metric_status"] != DNN_STATUS_INSUFFICIENT]
    total_adm4 = int(len(boundaries))
    coverage = {
        "adm4_total": total_adm4,
        "adm4_with_cnn_reference": len(cnn_codes),
        "adm4_with_dnn_reference": len(dnn_evaluable),
        "adm4_with_sadd_reference_only": len(sadd_codes - cnn_codes),
        "adm4_without_any_reference": total_adm4 - len(cnn_codes | sadd_codes),
        "test_scenes_total": len(held_out_test_split()),
        "test_scenes_evaluated": len(cnn["scene_index"]),
        "test_scenes_skipped": len(cnn["skipped_scenes"]),
    }

    payload = {
        "schema_version": SCHEMA_VERSION,
        "generated_at_utc": _now(),
        "evaluation_status": "PARTIAL_REFERENCE",
        "summary": (
            "Evaluasi per ADM4 hanya tersedia untuk segmen CNN, dan hanya pada desa "
            "yang memuat masker referensi xBD dari test split. DNN dan MCDA tidak "
            "memiliki target referensi per desa sehingga tidak ada MAE/RMSE/MAPE."
        ),
        "coverage": coverage,
        "artifacts": {
            "cnn": {
                "path": "model/model_sdss.h5",
                "sha256": _sha256_file(CNN_ARTIFACT),
                "input_shape": [256, 256, 6],
                "output_name": "output_mask",
                "mask_thresholds": [{"value": v, "kind": k} for v, k in MASK_THRESHOLDS],
            },
            "dnn": dnn["artifacts"],
        },
        "reference": {
            "cnn": {
                "source": "xBD reference masks (training/targets)",
                "split": "held-out test split, train_test_split(random_state=42), 70/15/15",
                "semantics": "damage = xBD pixel in {2,3,4}; 1 = no-damage building; 0 = background",
                "corpus_hash": cnn["corpus_hash"],
                "training_binarization_finding": (
                    "train_model.ipynb load_and_preprocess binarised with mask > 0, "
                    "which classifies intact buildings as damage. The artefact was "
                    "trained on that rule and is not re-labelled here."
                ),
            },
            "dnn": {
                "status": DNN_STATUS_INSUFFICIENT,
                "sadd_reference_available_adm4": dnn["sadd_reference_available"],
                "fact_impact_present": dnn["artifacts"]["fact_impact"]["present"],
                "note": (
                    "SADD estimasi beras_kg (need_7d, umum) is published as "
                    "SADD_REFERENCE for comparison, never as ground truth."
                ),
            },
            "mcda": {
                "status": "NOT_A_PREDICTION_MODEL",
                "note": (
                    "Skor MCDA adalah aturan pembobotan deterministik, bukan prediksi. "
                    "Ia tidak memiliki target referensi sehingga Dice/IoU/MAE/RMSE "
                    "tidak berlaku; nilai per desa dibaca dari payload live."
                ),
            },
        },
        "scenes": cnn["scene_index"],
        "skipped_scenes": cnn["skipped_scenes"],
        "cnn_by_adm4": cnn["per_region"],
        "dnn_by_adm4": dnn["per_region"],
    }
    payload["artifact_hash"] = _sha256_json(
        {
            "coverage": payload["coverage"],
            "cnn_by_adm4": payload["cnn_by_adm4"],
            "dnn_by_adm4": payload["dnn_by_adm4"],
        }
    )
    return payload


def write_artifact(path: Path = ARTIFACT_OUT) -> Path:
    payload = build_artifact()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    return path


def main() -> None:
    artifact = build_artifact()
    ARTIFACT_OUT.parent.mkdir(parents=True, exist_ok=True)
    ARTIFACT_OUT.write_text(json.dumps(artifact, indent=1, ensure_ascii=False), encoding="utf-8")
    coverage = artifact["coverage"]
    print(f"wrote {ARTIFACT_OUT}")
    print(
        "coverage: "
        f"cnn_reference={coverage['adm4_with_cnn_reference']} "
        f"dnn_reference={coverage['adm4_with_dnn_reference']} "
        f"scenes={coverage['test_scenes_evaluated']}/{coverage['test_scenes_total']} "
        f"skipped={coverage['test_scenes_skipped']}"
    )
    print(f"artifact_hash={artifact['artifact_hash']}")


if __name__ == "__main__":
    main()
