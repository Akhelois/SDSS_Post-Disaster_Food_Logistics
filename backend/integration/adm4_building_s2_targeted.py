"""Run building segmentation for an explicit list of villages (acceptance set)."""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

from integration.adm4_building_s2 import (
    IMG, OUT, THRESHOLD, _crop, _model_ready, _scene_assets,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
STORE = REPO_ROOT / "backend" / "integration_store" / "segmentation"
MASK_DIR = STORE / "masks_building_s2"
MODEL = STORE / "experiments" / "model_building_best.keras"


def run_for(codes: list[str], max_cloud: float = 25.0) -> dict:
    import cv2
    import geopandas as gpd
    import numpy as np
    import tensorflow as tf

    ready, evidence = _model_ready()
    if not ready:
        return {"ran": False, "reason": "model not validated", "evidence": evidence}

    frame = gpd.read_parquet(
        REPO_ROOT / "backend" / "data" / "batas_desa" / "IDN_Final_WGS84.parquet"
    )[["ADM4_PCODE", "geometry"]].to_crs("EPSG:4326").set_index("ADM4_PCODE")
    model = tf.keras.models.load_model(str(MODEL), compile=False)
    MASK_DIR.mkdir(parents=True, exist_ok=True)

    # village -> best scene from the imagery index
    wanted = set(codes)
    scenes: dict[str, dict] = {}
    with (STORE / "imagery_index.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            entry = json.loads(line)
            code = entry["adm4_code"]
            if code not in wanted or code in scenes:
                continue
            candidates = [
                s for s in entry.get("scenes") or []
                if s.get("collection") == "sentinel-2-l2a"
                and (s.get("cloud_cover") if s.get("cloud_cover") is not None else 100) <= max_cloud
            ]
            if candidates:
                scenes[code] = candidates[0]

    results = {}
    with OUT.open("a", encoding="utf-8") as out:
        for code in codes:
            scene = scenes.get(code)
            if scene is None:
                results[code] = {"status": "NO_CLEAR_SENTINEL2"}
                out.write(json.dumps({
                    "adm4_code": code, "task": "building_segmentation",
                    "status": "NO_CLEAR_SENTINEL2",
                    "reason": f"no Sentinel-2 under {max_cloud}% cloud in the index",
                }, ensure_ascii=False) + "\n")
                continue
            assets = _scene_assets(scene["scene_id"])
            if assets is None:
                results[code] = {"status": "SCENE_ASSETS_UNAVAILABLE"}
                continue
            bounds = tuple(frame.loc[code].geometry.bounds)
            rgb = _crop(assets, bounds)
            tensor = np.concatenate([rgb, rgb], axis=-1)[None, ...]
            probability = model.predict(tensor, verbose=0)[0, :, :, 0]
            mask = (probability > THRESHOLD).astype(np.uint8) * 255
            path = MASK_DIR / f"bld_s2_{code}.png"
            cv2.imwrite(str(path), mask)
            # Keep the exact crop the model saw, and a composed overlay, so the
            # UI shows real imagery instead of a redraw.
            crop_u8 = (rgb[:, :, ::-1] * 255).astype("uint8")  # RGB -> BGR for imwrite
            crop_path = MASK_DIR / f"crop_s2_{code}.png"
            cv2.imwrite(str(crop_path), crop_u8)
            overlay = crop_u8.copy()
            overlay[mask > 0] = (0.35 * overlay[mask > 0] + 0.65 * np.array([0, 0, 255])).astype("uint8")
            overlay_path = MASK_DIR / f"overlay_s2_{code}.png"
            cv2.imwrite(str(overlay_path), overlay)
            pixels = int(np.count_nonzero(mask))
            west, south, east, north = bounds
            m_per_deg = 111320.0 * math.cos(math.radians((south + north) / 2))
            pixel_m2 = ((east - west) * m_per_deg / IMG[1]) * ((north - south) * 111320.0 / IMG[0])
            record = {
                "adm4_code": code,
                "task": "building_segmentation",
                "status": "PREDICTION_AVAILABLE",
                "model_name": "xbd_building_experiment (compact_unet_6ch)",
                "model_validated": True,
                "scene_id": scene["scene_id"],
                "acquisition_date": scene.get("acquisition_date"),
                "cloud_cover": scene.get("cloud_cover"),
                "image_source": "Sentinel-2 L2A",
                "threshold": THRESHOLD,
                "mask_path": str(path.relative_to(REPO_ROOT)).replace("\\", "/"),
                "crop_path": str(crop_path.relative_to(REPO_ROOT)).replace("\\", "/"),
                "overlay_path": str(overlay_path.relative_to(REPO_ROOT)).replace("\\", "/"),
                "building_pixels": pixels,
                "building_area_m2": round(pixels * pixel_m2, 1),
                "probability_mean": round(float(probability.mean()), 4),
                "pixel_area_m2": round(pixel_m2, 2),
                "crop_km": [round((east - west) * m_per_deg / 1000, 2),
                            round((north - south) * 111320.0 / 1000, 2)],
                "note": "Sentinel-2 10 m crop resampled to 256x256; area is an estimate",
                "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            }
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
            results[code] = {"status": "PREDICTION_AVAILABLE", "pixels": pixels,
                             "area": record["building_area_m2"], "scene": scene["scene_id"][:30]}
    return {"ran": True, "results": results}


if __name__ == "__main__":
    print(json.dumps(run_for([
        "ID1371110021", "ID6208021004", "ID8106010010", "ID3671042002",
    ]), indent=1))
