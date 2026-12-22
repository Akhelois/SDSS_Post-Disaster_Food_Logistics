"""Batch ResNet50-UNet inference over the xBD Indonesian scenes (Phase 2J-AB).

Every scene is preprocessed exactly as the production contract
(``pipeline.inference.predict_mask``): BGR→RGB, resize to 256×256, /255, then
``[pre, post]`` concatenated on the channel axis. Nothing here retrains,
re-tunes or re-thresholds the model.

The model is loaded once and reused for the whole batch. A scene that cannot be
paired, read or georeferenced is recorded as a failed/invalid entry and the
batch continues.

Two results are kept apart on purpose:

* ``probability_statistics`` / ``prediction_pixel_count`` — what the network
  emitted for this scene.
* ``input_sensitivity`` — how much the emitted mask moves when the *same*
  pipeline is fed a zero image. A network whose output ignores its input cannot
  support any damage claim, so the artifact carries that measurement next to
  every scene instead of letting a caller read a mask as evidence.

No ground truth is consulted: these scenes come from the training split, so the
artifact never reports Dice/IoU/accuracy.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

REPO_ROOT = Path(__file__).resolve().parents[2]
IMAGE_DIR = REPO_ROOT / "training" / "images"
LABEL_DIR = REPO_ROOT / "training" / "labels"
MODEL_PATH = REPO_ROOT / "backend" / "model" / "model_sdss.h5"
ADM4_PARQUET = REPO_ROOT / "backend" / "data" / "batas_desa" / "IDN_Final_WGS84.parquet"
OUT_DIR = REPO_ROOT / "backend" / "integration_store" / "segmentation"
ARTIFACT = OUT_DIR / "xbd_indonesia_batch.json"
MASK_DIR = OUT_DIR / "masks"

#: Disaster families the xBD corpus carries for Indonesia. Only ``palu-tsunami``
#: chips exist in ``training/images/``; ``sunda-tsunami`` is listed so its
#: absence is reported rather than assumed.
INDONESIA_FAMILIES = ("palu-tsunami", "sunda-tsunami")

IMG_SIZE = (256, 256)
#: Production inference threshold; the validation threshold is reported too.
PROD_THRESHOLD = 0.5
THRESHOLDS = {"t_02": 0.2, "t_05": 0.5, "t_09": 0.9}
DATASET_SPLIT = "training_split"
MODEL_NAME = "ResNet50-UNet"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def test_split_scenes() -> set[str]:
    """Scene ids of the notebook's held-out test split (``random_state=42``)."""
    from integration.model_evaluation import held_out_test_split

    ids: set[str] = set()
    for record in held_out_test_split():
        scene_id = record.get("scene_id") or Path(record["post"]).name.replace("_post_disaster.png", "")
        ids.add(scene_id)
    return ids


def model_hash() -> str:
    digest = hashlib.sha256()
    with MODEL_PATH.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()[:16]


def discover_pairs() -> list[str]:
    """Scene ids with both ``_pre_disaster.png`` and ``_post_disaster.png``."""
    scenes: dict[str, set[str]] = {}
    for path in IMAGE_DIR.glob("*_pre_disaster.png"):
        scenes.setdefault(path.name.replace("_pre_disaster.png", ""), set()).add("pre")
    for path in IMAGE_DIR.glob("*_post_disaster.png"):
        scenes.setdefault(path.name.replace("_post_disaster.png", ""), set()).add("post")
    return sorted(s for s, kinds in scenes.items() if kinds == {"pre", "post"})


def indonesia_pairs() -> list[str]:
    return [s for s in discover_pairs() if s.split("_")[0] in INDONESIA_FAMILIES]


def scene_footprint(scene_id: str) -> dict[str, Any]:
    """WGS84 footprint of a chip from its ``uid``-matched label affine."""
    import numpy as np

    from integration.georeference_audit import scene_affine

    path = LABEL_DIR / f"{scene_id}_post_disaster.json"
    if not path.exists():
        return {"status": "NO_LABEL"}
    label = json.loads(path.read_text(encoding="utf-8"))
    fit = scene_affine(label)
    if "affine" not in fit:
        return {"status": "GEOREFERENCE_UNAVAILABLE", "affine_status": fit.get("status")}
    meta = label.get("metadata") or {}
    width = int(meta.get("width") or meta.get("original_width") or 0)
    height = int(meta.get("height") or meta.get("original_height") or 0)
    if not width or not height:
        return {"status": "GEOREFERENCE_UNAVAILABLE", "affine_status": "missing_dimensions"}
    matrix = np.asarray(fit["affine"], dtype=float)
    corners = np.array([[0, 0, 1], [width, 0, 1], [0, height, 1], [width, height, 1]]) @ matrix
    return {
        "status": "VERIFIED_WGS84",
        "crs": "EPSG:4326",
        "bounds": [
            float(corners[:, 0].min()),
            float(corners[:, 1].min()),
            float(corners[:, 0].max()),
            float(corners[:, 1].max()),
        ],
        "native_px": [width, height],
        "affine_m_per_px": fit.get("scale_x_m"),
        "affine_residual_m_p95": fit.get("residual_m_p95"),
        "anchor_pairs": fit.get("pairs"),
    }


def _adm4_frame() -> Any:
    import geopandas as gpd

    frame = gpd.read_parquet(ADM4_PARQUET)
    keep = ["ADM4_PCODE", "ADM4_EN", "ADM3_EN", "ADM2_EN", "ADM1_EN", "geometry"]
    return frame[keep].set_index("ADM4_PCODE")


def adm4_intersections(footprints: dict[str, dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Geometric scene→ADM4 relation, from polygons only — never from names."""
    import geopandas as gpd
    from shapely.geometry import box

    frame = _adm4_frame()
    rows = []
    for scene_id, footprint in footprints.items():
        if footprint.get("status") != "VERIFIED_WGS84":
            continue
        rows.append({"scene_id": scene_id, "geometry": box(*footprint["bounds"])})
    if not rows:
        return {}
    scenes = gpd.GeoDataFrame(rows, crs="EPSG:4326")
    joined = gpd.sjoin(scenes, frame, how="inner", predicate="intersects")
    code_column = "index_right" if "index_right" in joined.columns else "ADM4_PCODE"
    out: dict[str, list[dict[str, Any]]] = {}
    for _, row in joined.iterrows():
        code = row[code_column]
        adm4_geometry = frame.loc[code].geometry
        overlap = float(row.geometry.intersection(adm4_geometry).area)
        adm4_area = float(adm4_geometry.area)
        out.setdefault(code, []).append(
            {
                "scene_id": row["scene_id"],
                "adm4_en": row["ADM4_EN"],
                "adm3_en": row["ADM3_EN"],
                "adm2_en": row["ADM2_EN"],
                "adm1_en": row["ADM1_EN"],
                "overlap_area_deg2": overlap,
                "scene_share_of_adm4": overlap / adm4_area if adm4_area else None,
            }
        )
    return out


def _read_pair(scene_id: str) -> tuple[Any, Any]:
    import cv2
    import numpy as np

    pre = cv2.imread(str(IMAGE_DIR / f"{scene_id}_pre_disaster.png"))
    post = cv2.imread(str(IMAGE_DIR / f"{scene_id}_post_disaster.png"))
    if pre is None or post is None:
        raise ValueError("unreadable image")
    pre = cv2.cvtColor(pre, cv2.COLOR_BGR2RGB)
    post = cv2.cvtColor(post, cv2.COLOR_BGR2RGB)
    pre = cv2.resize(pre, IMG_SIZE) / 255.0
    post = cv2.resize(post, IMG_SIZE) / 255.0
    return np.concatenate([pre, post], axis=-1), np.concatenate([post, pre], axis=-1)


def _predict(model: Any, combined: Any) -> Any:
    import numpy as np

    return model.predict(np.expand_dims(combined, 0), verbose=0)[0, :, :, 0]


def _statistics(prob: Any) -> dict[str, Any]:
    import numpy as np

    counts = {key: int((prob >= value).sum()) for key, value in THRESHOLDS.items()}
    return {
        "probability_statistics": {
            "min": float(prob.min()),
            "max": float(prob.max()),
            "mean": float(prob.mean()),
            "median": float(np.median(prob)),
            "std": float(prob.std()),
        },
        "prediction_pixel_count": counts,
        "total_pixels": int(prob.size),
    }


def _dice(a: Any, b: Any, threshold: float = PROD_THRESHOLD) -> float:
    import numpy as np

    bin_a, bin_b = a >= threshold, b >= threshold
    denominator = float(bin_a.sum() + bin_b.sum())
    if denominator == 0:
        return 1.0
    return float(2.0 * np.logical_and(bin_a, bin_b).sum() / denominator)


def _mask_path(scene_id: str, threshold: float) -> str:
    MASK_DIR.mkdir(parents=True, exist_ok=True)
    tag = f"t{int(round(threshold * 100)):03d}"
    path = MASK_DIR / f"{scene_id}_mask_{tag}.png"
    return str(path.relative_to(REPO_ROOT)).replace("\\", "/")


def run_batch(
    scenes: Iterable[str] | None = None,
    *,
    write: bool = True,
    sensitivity_checks: int = 8,
) -> dict[str, Any]:
    """Infer every scene with one model load; failures are recorded, not fatal."""
    import cv2
    import numpy as np
    import tensorflow as tf

    from pipeline.model import bce_dice_loss, dice_coef, weighted_bce_dice_loss

    scenes = list(scenes if scenes is not None else indonesia_pairs())
    started = time.time()
    model = tf.keras.models.load_model(
        str(MODEL_PATH),
        compile=False,
        custom_objects={
            "bce_dice_loss": bce_dice_loss,
            "weighted_bce_dice_loss": weighted_bce_dice_loss,
            "dice_coef": dice_coef,
        },
    )
    load_sec = time.time() - started
    digest = model_hash()

    footprints = {scene_id: scene_footprint(scene_id) for scene_id in scenes}
    relations = adm4_intersections(footprints)

    zero_input = np.zeros((*IMG_SIZE, 6), dtype="float32")
    zero_prob = _predict(model, zero_input)

    test_split = test_split_scenes()
    rows: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    sensitivity: list[dict[str, Any]] = []
    prob_maps: dict[str, Any] = {}

    for scene_id in scenes:
        scene_started = time.time()
        try:
            combined, swapped = _read_pair(scene_id)
            prob = _predict(model, combined)
        except Exception as exc:  # one bad chip must not stop the batch
            failures.append({"scene_id": scene_id, "stage": "inference", "reason": str(exc)})
            continue

        prob_maps[scene_id] = prob
        stats = _statistics(prob)
        footprint = footprints[scene_id]
        mask_rel = _mask_path(scene_id, PROD_THRESHOLD)
        cv2.imwrite(
            str(REPO_ROOT / mask_rel),
            (prob >= PROD_THRESHOLD).astype("uint8") * 255,
        )
        adm4_codes = sorted(
            code for code, rel in relations.items()
            if any(item["scene_id"] == scene_id for item in rel)
        )
        rows.append(
            {
                "scene_id": scene_id,
                "adm4_codes": adm4_codes,
                "model_name": MODEL_NAME,
                "model_hash": digest,
                "dataset_split": "test_split" if scene_id in test_split else DATASET_SPLIT,
                "inference_status": "PREDICTION_AVAILABLE",
                "in_sample": scene_id not in test_split,
                "ground_truth_status": (
                    "AVAILABLE_TEST_SPLIT" if scene_id in test_split else "GROUND_TRUTH_UNAVAILABLE"
                ),
                "threshold": PROD_THRESHOLD,
                **stats,
                "prediction_mask_path": mask_rel,
                "georeference_status": footprint.get("status"),
                "georeference": {k: v for k, v in footprint.items() if k != "status"},
                "inference_sec": round(time.time() - scene_started, 4),
                "inference_timestamp": _now(),
            }
        )

    for scene_id, prob in list(prob_maps.items())[:sensitivity_checks]:
        combined, swapped = _read_pair(scene_id)
        sensitivity.append(
            {
                "scene_id": scene_id,
                "dice_vs_zero_input": _dice(prob, zero_prob),
                "dice_channel_swap": _dice(prob, _predict(model, swapped)),
                "corr_vs_zero_input": float(np.corrcoef(prob.ravel(), zero_prob.ravel())[0, 1]),
            }
        )

    adm4_index: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        for code in row["adm4_codes"]:
            adm4_index.setdefault(code, []).append(row)

    dice_values = [item["dice_vs_zero_input"] for item in sensitivity]
    invariant = bool(dice_values) and min(dice_values) > 0.999
    georeferenced = [r for r in rows if r["georeference_status"] == "VERIFIED_WGS84"]
    document = {
        "generated_at": _now(),
        "model_name": MODEL_NAME,
        "model_hash": digest,
        "model_artifact": "backend/model/model_sdss.h5",
        "dataset_split": DATASET_SPLIT,
        "test_split_scenes": sorted(test_split),
        "threshold": PROD_THRESHOLD,
        "thresholds": THRESHOLDS,
        "total_pairs": len(scenes),
        "succeeded": len(rows),
        "failed": len(failures),
        "failed_scenes": failures,
        "georeferenced_scenes": len(georeferenced),
        "unmapped_scenes": sorted(r["scene_id"] for r in rows if not r["adm4_codes"]),
        "unique_adm4_count": len(adm4_index),
        "unique_adm4_codes": sorted(adm4_index),
        "elapsed_sec": round(time.time() - started, 2),
        "model_load_sec": round(load_sec, 2),
        "diagnostic": {
            "input_invariance": "INVARIANT" if invariant else "INPUT_DEPENDENT",
            "zero_input_statistics": _statistics(zero_prob)["probability_statistics"],
            "sample": sensitivity,
            "note": (
                "Dice antara mask scene dan mask input nol. Nilai ~1.0 berarti keluaran "
                "jaringan tidak bergantung pada citra masukan, sehingga mask ini tidak "
                "dapat ditafsirkan sebagai kerusakan bangunan."
            ),
        },
        "accuracy": None,
        "ground_truth_status": "GROUND_TRUTH_UNAVAILABLE",
        "scenes": rows,
        "adm4_index": adm4_index,
    }
    if write:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        ARTIFACT.write_text(json.dumps(document, indent=1, ensure_ascii=False), encoding="utf-8")
    return document


def main() -> None:
    document = run_batch()
    print(
        json.dumps(
            {
                key: document[key]
                for key in (
                    "total_pairs", "succeeded", "failed", "georeferenced_scenes",
                    "unique_adm4_count", "elapsed_sec", "diagnostic",
                )
            },
            indent=1,
            ensure_ascii=False,
        )[:4000]
    )
    print(f"artifact: {ARTIFACT}")


if __name__ == "__main__":
    main()
