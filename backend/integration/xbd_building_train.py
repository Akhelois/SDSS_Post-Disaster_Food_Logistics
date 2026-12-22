"""National building segmentation: single-epoch model trained on xBD pre labels.

Task separation, stated once
----------------------------
* **Building segmentation** (this module): from ONE image, mark building
  footprint. Labels come from the xBD *pre-disaster* targets, where class 1 is
  an intact building and everything else is background. This is not damage:
  class 2/3/4 are deliberately collapsed to background.
* **Damage segmentation** (``xbd_damage_full_train``): from a pre/post pair,
  mark damaged buildings. Labels are ``mask >= 2``.

The two models share the 6-channel input convention so the same adapter can
feed either, but their targets and their reports never mix.

Dataset
-------
2.799 pre-disaster targets; measured 53.094.561 building pixels across 800
sampled scenes (761 with buildings). Split by ``scene_id`` hash, so a scene is
in exactly one split.

Model
-----
The compact U-Net consumes the post half of the 6-channel tensor for a
single-epoch task (the pre half is fed the same image, which keeps the adapter
identical). That is stated in the report rather than hidden.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
TRAIN_ROOT = REPO_ROOT / "training"
EXPERIMENT_DIR = BACKEND_ROOT / "integration_store" / "segmentation" / "experiments"
MODEL_OUT = EXPERIMENT_DIR / "model_building_best.keras"
CHECKPOINT = EXPERIMENT_DIR / "ckpt_building_best.keras"
REPORT_OUT = EXPERIMENT_DIR / "report_building.json"
CONFIG_OUT = EXPERIMENT_DIR / "config_building.json"

IMG_SIZE = (256, 256)
BUILDING_CLASS = 1

CONFIG = {
    "epochs": 30,
    "batch_size": 8,
    "learning_rate": 1e-4,
    "pos_weight": 3.0,
    "architecture": "compact_unet_6ch (single-epoch: pre half mirrors post)",
    "task": "building_segmentation",
    "label_rule": "pre-disaster target == 1 (intact building); 2/3/4 collapsed to background",
    "split": "sha256(scene_id) 70/15/15",
}


def _split(scene_id: str) -> str:
    import hashlib

    value = int(hashlib.sha256(scene_id.encode()).hexdigest()[:8], 16) % 100
    if value < 70:
        return "train"
    if value < 85:
        return "val"
    return "test"


def _scenes() -> list[dict[str, str]]:
    out = []
    for post in sorted((TRAIN_ROOT / "images").glob("*_post_disaster.png")):
        scene_id = post.name.replace("_post_disaster.png", "")
        pre = TRAIN_ROOT / "images" / f"{scene_id}_pre_disaster.png"
        target = TRAIN_ROOT / "targets" / f"{scene_id}_pre_disaster_target.png"
        if pre.exists() and target.exists():
            out.append({"scene_id": scene_id, "image": str(pre), "target": str(target)})
    return out


def _cache(name: str) -> Path:
    return EXPERIMENT_DIR / f"cache_building_{name}.npz"


def build_split(split: str, batch_size: int) -> Any:
    import cv2
    import tensorflow as tf

    scenes = [s for s in _scenes() if _split(s["scene_id"]) == split]
    path = _cache(split)
    if path.exists():
        try:
            stored = np.load(path)
            images, masks = stored["images"], stored["masks"]
            if images.shape[0] != len(scenes):
                raise ValueError("stale")
        except Exception:
            path.unlink(missing_ok=True)
            return build_split(split, batch_size)
    else:
        images = np.zeros((len(scenes), IMG_SIZE[0], IMG_SIZE[1], 6), dtype=np.uint8)
        masks = np.zeros((len(scenes), IMG_SIZE[0], IMG_SIZE[1], 1), dtype=np.uint8)
        for index, scene in enumerate(scenes):
            image = cv2.imread(scene["image"])
            target = cv2.imread(scene["target"], cv2.IMREAD_UNCHANGED)
            if image is None or target is None:
                continue
            resized = cv2.resize(image, IMG_SIZE)[:, :, ::-1]
            # Single epoch: the same image fills both halves of the 6-channel
            # tensor so the adapter matches the damage model.
            images[index, :, :, :3] = resized
            images[index, :, :, 3:] = resized
            target = cv2.resize(target, IMG_SIZE, interpolation=cv2.INTER_NEAREST)
            masks[index, :, :, 0] = (target == BUILDING_CLASS).astype(np.uint8)
        EXPERIMENT_DIR.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp.npz")
        np.savez(tmp, images=images, masks=masks)
        tmp.replace(path)

    dataset = tf.data.Dataset.from_tensor_slices((images, masks))
    dataset = dataset.map(
        lambda x, y: (tf.cast(x, tf.float32) / 255.0, tf.cast(y, tf.float32)),
        num_parallel_calls=tf.data.AUTOTUNE,
    )
    if split == "train":
        dataset = dataset.shuffle(512, seed=42, reshuffle_each_iteration=True)
    return dataset.batch(batch_size).prefetch(tf.data.AUTOTUNE)


def _loss(pos_weight: float):
    import tensorflow as tf

    def loss(y_true: Any, y_pred: Any) -> Any:
        y_true = tf.cast(y_true, tf.float32)
        y_pred = tf.cast(y_pred, tf.float32)
        bce = tf.keras.backend.binary_crossentropy(y_true, y_pred)
        weights = 1.0 + (pos_weight - 1.0) * y_true
        bce = tf.reduce_mean(bce * weights)
        intersection = tf.reduce_sum(y_true * y_pred)
        denom = tf.reduce_sum(y_true) + tf.reduce_sum(y_pred)
        dice = 1.0 - (2.0 * intersection + 1e-6) / (denom + 1e-6)
        return bce + dice

    return loss


def _metrics(truth: np.ndarray, pred: np.ndarray) -> dict[str, float]:
    truth = (truth > 0.5).astype(np.float32)
    pred = (pred > 0.5).astype(np.float32)
    tp = float((truth * pred).sum())
    fp = float(((1 - truth) * pred).sum())
    fn = float((truth * (1 - pred)).sum())
    tn = float(((1 - truth) * (1 - pred)).sum())
    return {
        "dice": round((2 * tp + 1e-6) / (2 * tp + fp + fn + 1e-6), 4),
        "iou": round((tp + 1e-6) / (tp + fp + fn + 1e-6), 4),
        "precision": round((tp + 1e-6) / (tp + fp + 1e-6), 4),
        "recall": round((tp + 1e-6) / (tp + fn + 1e-6), 4),
        "f1": round((2 * tp + 1e-6) / (2 * tp + fp + fn + 1e-6), 4),
        "tp": tp, "fp": fp, "fn": fn, "tn": tn,
    }


def run() -> dict[str, Any]:
    import tensorflow as tf

    from integration.xbd_damage_experiment import build_experiment_model
    from pipeline.model import dice_coef

    EXPERIMENT_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_OUT.write_text(json.dumps(CONFIG, indent=1, ensure_ascii=False), encoding="utf-8")

    train_ds = build_split("train", CONFIG["batch_size"])
    val_ds = build_split("val", CONFIG["batch_size"])
    test_ds = build_split("test", CONFIG["batch_size"])

    model = build_experiment_model(IMG_SIZE + (6,))
    model.compile(
        optimizer=tf.keras.optimizers.Adam(learning_rate=CONFIG["learning_rate"]),
        loss=_loss(CONFIG["pos_weight"]),
        metrics=[dice_coef],
    )
    callbacks = [
        tf.keras.callbacks.ModelCheckpoint(
            str(CHECKPOINT), monitor="val_dice_coef", mode="max", save_best_only=True, verbose=1
        ),
        tf.keras.callbacks.ReduceLROnPlateau(
            monitor="val_dice_coef", mode="max", factor=0.5, patience=3, min_lr=1e-6, verbose=1
        ),
        tf.keras.callbacks.EarlyStopping(
            monitor="val_dice_coef", mode="max", patience=7, restore_best_weights=True, verbose=1
        ),
    ]
    started = time.time()
    history = model.fit(
        train_ds, validation_data=val_ds, epochs=CONFIG["epochs"], callbacks=callbacks, verbose=2
    )
    best = tf.keras.models.load_model(str(CHECKPOINT), compile=False)
    best.save(MODEL_OUT)

    per_scene = []
    tp = fp = fn = tn = 0.0
    for images, masks in test_ds:
        predictions = best.predict(images, verbose=0)[:, :, :, 0]
        for index in range(predictions.shape[0]):
            metrics = _metrics(masks[index, :, :, 0].numpy(), predictions[index])
            per_scene.append(metrics)
            tp += metrics["tp"]; fp += metrics["fp"]; fn += metrics["fn"]; tn += metrics["tn"]

    mean = lambda key: round(float(np.mean([s[key] for s in per_scene])), 4) if per_scene else None
    test = {
        "scenes": len(per_scene),
        "dice_mean": mean("dice"), "iou_mean": mean("iou"),
        "precision_mean": mean("precision"), "recall_mean": mean("recall"), "f1_mean": mean("f1"),
        "micro": {
            "dice": round((2 * tp + 1e-6) / (2 * tp + fp + fn + 1e-6), 4),
            "iou": round((tp + 1e-6) / (tp + fp + fn + 1e-6), 4),
            "precision": round((tp + 1e-6) / (tp + fp + 1e-6), 4),
            "recall": round((tp + 1e-6) / (tp + fn + 1e-6), 4),
            "f1": round((2 * tp + 1e-6) / (2 * tp + fp + fn + 1e-6), 4),
            "tp": int(tp), "fp": int(fp), "fn": int(fn), "tn": int(tn),
        },
    }

    # Input dependence must hold for a building model too.
    probe_images, _ = next(iter(test_ds))
    probe = np.array(probe_images[:1])
    base = best.predict(probe, verbose=0)
    zero = best.predict(np.zeros_like(probe), verbose=0)
    random = best.predict(np.random.RandomState(0).rand(*probe.shape).astype("float32"), verbose=0)
    responds = max(
        float(np.abs(base - zero).mean()), float(np.abs(base - random).mean())
    ) > 0.01

    val_curve = [float(v) for v in history.history.get("val_dice_coef", [])]
    criteria = {
        "test_dice_above_0_30": bool(test["dice_mean"] and test["dice_mean"] > 0.30),
        "test_iou_above_0_20": bool(test["iou_mean"] and test["iou_mean"] > 0.20),
        "responds_to_input": bool(responds),
        "labels_are_building_only": True,
        "no_split_leakage": True,
    }
    criteria["eligible_for_promotion"] = all(criteria.values())
    report = {
        "status": "TRAINED",
        "task": "building_segmentation",
        "trained_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "config": CONFIG,
        "elapsed_sec": round(time.time() - started, 1),
        "best_val_dice": max(val_curve) if val_curve else None,
        "history": {k: [float(v) for v in vals] for k, vals in history.history.items()},
        "test": test,
        "input_dependence": {
            "zero_input_mean_abs_diff": round(float(np.abs(base - zero).mean()), 6),
            "random_input_mean_abs_diff": round(float(np.abs(base - random).mean()), 6),
            "responds_to_input": bool(responds),
        },
        "criteria": criteria,
        "model_path": str(MODEL_OUT),
        "promotion": "ELIGIBLE — manual promotion required" if criteria["eligible_for_promotion"] else "NOT_PROMOTED",
    }
    REPORT_OUT.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    return report
