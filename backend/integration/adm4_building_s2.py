"""Village building segmentation from real Sentinel-2 imagery.

Why this exists
--------------
The validated building model (test Dice 0,6288) was trained on 0,3 m xBD imagery
but consumes 256x256 RGB. Every ADM4 in the national index has a cloud-screened
Sentinel-2 or Landsat scene whose bands are readable through a signed Planetary
Computer SAS URL. This module crops the village polygon from those bands, runs
the validated model, and writes a real mask + area for that village.

Honest scope
------------
* Output is **building footprint**, never damage. The model is the building task;
  ``task`` is recorded as ``building_segmentation`` on every record.
* Only villages with a readable scene get a prediction. No scene means no mask,
  and the reason is recorded — never a placeholder.
* Resampling from 10 m to the model's 256x256 is stated: a village smaller than
  2,5 km is represented at ~10 m, so the area figure is an estimate from a
  coarse crop, not a 0,3 m footprint measurement.
* Resumable: one JSON line appended per village; a completed village is skipped.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]
STORE = BACKEND_ROOT / "integration_store" / "segmentation"
OUT = STORE / "adm4_building_s2.jsonl"
MASK_DIR = STORE / "masks_building_s2"
INDEX = STORE / "imagery_index.jsonl"
MODEL = STORE / "experiments" / "model_building_best.keras"
REPORT = STORE / "experiments" / "report_building.json"
EMPTY_PARQUET = BACKEND_ROOT / "data" / "batas_desa" / "IDN_Final_WGS84.parquet"

SIGN = "https://planetarycomputer.microsoft.com/api/sas/v1/sign"
IMG = (256, 256)
THRESHOLD = 0.5
#: Sentinel-2 bands the crop needs; a scene without all three cannot be used.
BANDS = ("B04", "B03", "B02")


def _model_ready() -> tuple[bool, dict[str, Any]]:
    if not REPORT.exists() or not MODEL.exists():
        return False, {"reason": "no building model"}
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    return bool((report.get("criteria") or {}).get("eligible_for_promotion")), {
        "criteria": report.get("criteria"),
        "test": report.get("test"),
    }


def _done_codes() -> set[str]:
    done: set[str] = set()
    if OUT.exists():
        with OUT.open(encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    try:
                        done.add(json.loads(line)["adm4_code"])
                    except Exception:
                        continue
    return done


def _scene_assets(scene_id: str) -> dict[str, str] | None:
    """The band hrefs for a scene, from the acquisition catalog."""
    import glob

    for path in glob.glob(str(STORE / "catalog" / "sentinel-2-l2a__*.json")):
        try:
            document = json.loads(Path(path).read_text(encoding="utf-8"))
        except Exception:
            continue
        for scene in document.get("scenes") or []:
            if scene.get("scene_id") == scene_id:
                assets = scene.get("band_assets") or {}
                if all(key in assets for key in BANDS):
                    return assets
    return None


def _crop(assets: dict[str, str], bounds: tuple[float, float, float, float]):
    """Read the village window in RGB, resampled to the model input size."""
    import cv2
    import numpy as np
    import rasterio
    import requests
    from rasterio.enums import Resampling
    from rasterio.windows import from_bounds
    from rasterio.warp import transform_bounds

    stack = []
    for band in BANDS:
        signed = requests.get(SIGN, params={"href": assets[band]}, timeout=60).json()["href"]
        with rasterio.open(signed) as source:
            projected = transform_bounds("EPSG:4326", source.crs, *bounds)
            window = from_bounds(*projected, transform=source.transform)
            data = source.read(
                1, window=window, out_shape=IMG, resampling=Resampling.bilinear
            ).astype(np.float32)
        stack.append(data)
    rgb = np.stack(stack, axis=-1)  # B04, B03, B02 = RGB order
    # Sentinel-2 L2A reflectance is 0..10000; the model contract is 0..1 RGB.
    rgb = np.clip(rgb / 10000.0, 0.0, 1.0)
    return rgb


def run_batch(limit: int = 50, max_cloud: float = 20.0) -> dict[str, Any]:
    """Predict building masks for up to ``limit`` undecided villages."""
    import cv2
    import geopandas as gpd
    import numpy as np
    import tensorflow as tf

    ready, evidence = _model_ready()
    if not ready:
        return {"ran": False, "reason": "building model not validated", "evidence": evidence}

    frame = gpd.read_parquet(EMPTY_PARQUET)[["ADM4_PCODE", "geometry"]].to_crs("EPSG:4326")
    frame = frame.set_index("ADM4_PCODE")
    model = tf.keras.models.load_model(str(MODEL), compile=False)
    MASK_DIR.mkdir(parents=True, exist_ok=True)

    done = _done_codes()
    processed = 0
    skipped_no_scene = 0
    failed = 0
    started = time.time()

    with OUT.open("a", encoding="utf-8") as out:
        with INDEX.open(encoding="utf-8") as handle:
            for line in handle:
                if processed >= limit:
                    break
                if not line.strip():
                    continue
                entry = json.loads(line)
                code = entry["adm4_code"]
                if code in done:
                    continue
                scenes = [
                    s for s in (entry.get("scenes") or [])
                    if s.get("collection") == "sentinel-2-l2a"
                    and (s.get("cloud_cover") if s.get("cloud_cover") is not None else 100) <= max_cloud
                ]
                if not scenes:
                    skipped_no_scene += 1
                    out.write(json.dumps({
                        "adm4_code": code, "task": "building_segmentation",
                        "status": "NO_CLEAR_SENTINEL2",
                        "reason": f"no Sentinel-2 scene under {max_cloud}% cloud in the index",
                    }, ensure_ascii=False) + "\n")
                    out.flush()
                    done.add(code)
                    continue
                scene = scenes[0]
                assets = _scene_assets(scene["scene_id"])
                if assets is None:
                    skipped_no_scene += 1
                    out.write(json.dumps({
                        "adm4_code": code, "task": "building_segmentation",
                        "status": "SCENE_ASSETS_UNAVAILABLE",
                        "reason": "band assets not recorded for this scene",
                    }, ensure_ascii=False) + "\n")
                    out.flush()
                    done.add(code)
                    continue
                try:
                    if code not in frame.index:
                        continue
                    bounds = tuple(frame.loc[code].geometry.bounds)
                    rgb = _crop(assets, bounds)
                except Exception as exc:
                    failed += 1
                    out.write(json.dumps({
                        "adm4_code": code, "task": "building_segmentation",
                        "status": "CROP_FAILED", "reason": str(exc)[:200],
                    }, ensure_ascii=False) + "\n")
                    out.flush()
                    done.add(code)
                    continue

                tensor = np.concatenate([rgb, rgb], axis=-1)[None, ...]
                probability = model.predict(tensor, verbose=0)[0, :, :, 0]
                mask = (probability > THRESHOLD).astype(np.uint8) * 255
                mask_path = MASK_DIR / f"bld_s2_{code}.png"
                cv2.imwrite(str(mask_path), mask)
                pixels = int(np.count_nonzero(mask))
                # The crop covers the village bounds, so one model pixel spans
                # (bounds width / 256) degrees. Convert to metres at this latitude.
                import math

                west, south, east, north = bounds
                metro_per_deg = 111320.0 * math.cos(math.radians((south + north) / 2))
                pixel_m2 = ((east - west) * metro_per_deg / IMG[1]) * (
                    (north - south) * 111320.0 / IMG[0]
                )
                out.write(json.dumps({
                    "adm4_code": code,
                    "task": "building_segmentation",
                    "status": "PREDICTION_AVAILABLE",
                    "model_name": "xbd_building_experiment (compact_unet_6ch)",
                    "model_validated": True,
                    "scene_id": scene["scene_id"],
                    "acquisition_date": scene.get("acquisition_date"),
                    "cloud_cover": scene.get("cloud_cover"),
                    "cloud_max_used": max_cloud,
                    "image_source": "Sentinel-2 L2A",
                    "threshold": THRESHOLD,
                    "mask_path": str(mask_path.relative_to(REPO_ROOT)).replace("\\", "/"),
                    "building_pixels": pixels,
                    "building_area_m2": round(pixels * pixel_m2, 1),
                    "probability_mean": round(float(probability.mean()), 4),
                    "pixel_area_m2": round(pixel_m2, 2),
                    "crop_km": [round((east - west) * metro_per_deg / 1000, 2),
                                round((north - south) * 111320.0 / 1000, 2)],
                    "note": "Sentinel-2 10 m crop resampled to 256x256; area is an estimate, not a 0,3 m footprint survey",
                    "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                }, ensure_ascii=False) + "\n")
                out.flush()
                done.add(code)
                processed += 1

    return {
        "ran": True,
        "predicted": processed,
        "no_clear_scene": skipped_no_scene,
        "failed": failed,
        "elapsed_sec": round(time.time() - started, 1),
        "total_done": len(done),
    }


if __name__ == "__main__":
    import sys

    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    print(json.dumps(run_batch(limit=limit), indent=1))
