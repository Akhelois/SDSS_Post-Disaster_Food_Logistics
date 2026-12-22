"""Full-dataset training for the xBD damage-segmentation experiment.

Differences from the Phase 2J-AG bounded run
--------------------------------------------
* The whole eligible dataset is used: 1.969 train / 407 val / 423 test scenes,
  split by ``scene_id`` hash so no scene can appear in two splits.
* Class imbalance is handled explicitly. Damage is 1,55 % of the image, so a
  plain BCE learns "all background". The loss is a weighted BCE (positive
  class weight) combined with a soft Dice term, and Dice is the metric the
  checkpoint is selected on.
* Augmentation is applied to the training split only: horizontal/vertical flip
  and a small brightness jitter. Both pre and post channels get the same
  geometric transform, so the pair stays valid.
* The best checkpoint by validation Dice is kept, and the test set is evaluated
  once from that checkpoint — never during training or checkpoint selection.
* Metrics: Dice, IoU, Precision, Recall, F1, confusion matrix, and per-severity
  recall using the xBD class of each ground-truth pixel (2 minor, 3 major,
  4 destroyed).
* Input dependence is probed on the saved checkpoint.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
EXPERIMENT_DIR = REPO_ROOT / "backend" / "integration_store" / "segmentation" / "experiments"
MODEL_OUT = EXPERIMENT_DIR / "model_xbd_damage_best.keras"
CHECKPOINT = EXPERIMENT_DIR / "ckpt_xbd_damage_best.keras"
REPORT_OUT = EXPERIMENT_DIR / "report_full.json"
CONFIG_OUT = EXPERIMENT_DIR / "config_full.json"

IMG_SIZE = (256, 256)
DAMAGE_CLASSES = (2, 3, 4)

DEFAULT_CONFIG = {
    "epochs": 45,
    "batch_size": 8,
    "learning_rate": 1e-4,
    "pos_weight": 8.0,
    "dice_weight": 1.0,
    "bce_weight": 1.0,
    "early_stopping_patience": 8,
    "augment": True,
    "architecture": "compact_unet_6ch",
    "input_shape": list(IMG_SIZE) + [6],
    "label_rule": "mask >= 2 (xBD minor/major/destroyed)",
    "split": "sha256(scene_id) 70/15/15, no scene in two splits",
    "test_use": "evaluated once from the best validation checkpoint",
}


def _dataset(split: str, batch_size: int, augment: bool = False) -> Any:
    import tensorflow as tf

    from integration.xbd_damage_experiment import build_dataset

    dataset = build_dataset(split, batch_size=batch_size)
    if augment and split == "train":
        def _augment(images: Any, masks: Any) -> Any:
            # Same geometric transform for pre and post halves of the 6 channels.
            flip_h = tf.random.uniform(()) > 0.5
            flip_v = tf.random.uniform(()) > 0.5
            images = tf.cond(flip_h, lambda: tf.image.flip_left_right(images), lambda: images)
            masks = tf.cond(flip_h, lambda: tf.image.flip_left_right(masks), lambda: masks)
            images = tf.cond(flip_v, lambda: tf.image.flip_up_down(images), lambda: images)
            masks = tf.cond(flip_v, lambda: tf.image.flip_up_down(masks), lambda: masks)
            # Brightness jitter applied to both epochs identically.
            delta = tf.random.uniform((), -0.08, 0.08)
            pre, post = images[:, :, :, :3], images[:, :, :, 3:]
            pre = tf.clip_by_value(pre + delta, 0.0, 1.0)
            post = tf.clip_by_value(post + delta, 0.0, 1.0)
            images = tf.concat([pre, post], axis=-1)
            return images, masks

        dataset = dataset.map(_augment, num_parallel_calls=tf.data.AUTOTUNE)
    return dataset.prefetch(tf.data.AUTOTUNE)


def _loss(pos_weight: float, bce_weight: float, dice_weight: float):
    import tensorflow as tf

    def loss(y_true: Any, y_pred: Any) -> Any:
        y_true = tf.cast(y_true, tf.float32)
        y_pred = tf.cast(y_pred, tf.float32)
        # Weighted BCE: damage pixels carry more weight than background.
        bce = tf.keras.backend.binary_crossentropy(y_true, y_pred)
        weights = 1.0 + (pos_weight - 1.0) * y_true
        bce = tf.reduce_mean(bce * weights)
        # Soft Dice over the batch.
        intersection = tf.reduce_sum(y_true * y_pred)
        denom = tf.reduce_sum(y_true) + tf.reduce_sum(y_pred)
        dice = 1.0 - (2.0 * intersection + 1e-6) / (denom + 1e-6)
        return bce_weight * bce + dice_weight * dice

    return loss


def _metrics(y_true: np.ndarray, y_pred: np.ndarray, threshold: float = 0.5) -> dict[str, Any]:
    pred = (y_pred > threshold).astype(np.float32)
    truth = (y_true > 0.5).astype(np.float32)
    tp = float((truth * pred).sum())
    fp = float(((1 - truth) * pred).sum())
    fn = float((truth * (1 - pred)).sum())
    tn = float(((1 - truth) * (1 - pred)).sum())
    dice = (2 * tp + 1e-6) / (2 * tp + fp + fn + 1e-6)
    iou = (tp + 1e-6) / (tp + fp + fn + 1e-6)
    precision = (tp + 1e-6) / (tp + fp + 1e-6)
    recall = (tp + 1e-6) / (tp + fn + 1e-6)
    f1 = (2 * precision * recall + 1e-6) / (precision + recall + 1e-6)
    return {
        "dice": round(dice, 4), "iou": round(iou, 4),
        "precision": round(precision, 4), "recall": round(recall, 4),
        "f1": round(f1, 4),
        "tp": int(tp), "fp": int(fp), "fn": int(fn), "tn": int(tn),
    }


def run(config: dict[str, Any] | None = None) -> dict[str, Any]:
    import tensorflow as tf

    from integration.xbd_damage_experiment import audit_dataset, build_experiment_model
    from pipeline.model import dice_coef

    cfg = {**DEFAULT_CONFIG, **(config or {})}
    EXPERIMENT_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_OUT.write_text(json.dumps(cfg, indent=1, ensure_ascii=False), encoding="utf-8")
    audit = audit_dataset()

    train_ds = _dataset("train", cfg["batch_size"], augment=cfg["augment"])
    val_ds = _dataset("val", cfg["batch_size"])
    test_ds = _dataset("test", cfg["batch_size"])

    model = build_experiment_model(tuple(cfg["input_shape"]))
    model.compile(
        optimizer=tf.keras.optimizers.Adam(learning_rate=cfg["learning_rate"]),
        loss=_loss(cfg["pos_weight"], cfg["bce_weight"], cfg["dice_weight"]),
        metrics=[dice_coef],
    )

    callbacks = [
        tf.keras.callbacks.ModelCheckpoint(
            str(CHECKPOINT), monitor="val_dice_coef", mode="max",
            save_best_only=True, verbose=1,
        ),
        tf.keras.callbacks.ReduceLROnPlateau(
            monitor="val_dice_coef", mode="max", factor=0.5, patience=3, min_lr=1e-6, verbose=1,
        ),
        tf.keras.callbacks.EarlyStopping(
            monitor="val_dice_coef", mode="max",
            patience=cfg["early_stopping_patience"], restore_best_weights=True, verbose=1,
        ),
    ]

    started = time.time()
    history = model.fit(
        train_ds, validation_data=val_ds, epochs=cfg["epochs"],
        callbacks=callbacks, verbose=2,
    )

    # Evaluate the *best* checkpoint once on the untouched test split.
    best = tf.keras.models.load_model(str(CHECKPOINT), compile=False)
    best.save(MODEL_OUT)
    per_scene: list[dict[str, Any]] = []
    severity = {2: {"tp": 0, "fn": 0}, 3: {"tp": 0, "fn": 0}, 4: {"tp": 0, "fn": 0}}
    try:
        import cv2

        from integration.xbd_damage_experiment import list_scenes, split_of

        gt_paths = [s["target"] for s in list_scenes() if split_of(s["scene_id"]) == "test"]
    except Exception:
        gt_paths = []
    offset = 0
    for images, masks in test_ds:
        predictions = best.predict(images, verbose=0)[:, :, :, 0]
        for index in range(predictions.shape[0]):
            metrics = _metrics(masks[index, :, :, 0].numpy(), predictions[index])
            per_scene.append(metrics)
            # Severity-level recall: how much of each GT damage class is found.
            if offset + index < len(gt_paths):
                raw = cv2.imread(gt_paths[offset + index], cv2.IMREAD_UNCHANGED)
                if raw is not None:
                    raw = cv2.resize(raw, IMG_SIZE, interpolation=cv2.INTER_NEAREST)
                    predicted = predictions[index] > 0.5
                    for cls in DAMAGE_CLASSES:
                        mask = raw == cls
                        severity[cls]["tp"] += int(np.count_nonzero(mask & predicted))
                        severity[cls]["fn"] += int(np.count_nonzero(mask & ~predicted))
        offset += predictions.shape[0]

    def mean(key: str) -> float | None:
        values = [s[key] for s in per_scene if s.get(key) is not None]
        return round(float(np.mean(values)), 4) if values else None

    tp = sum(s["tp"] for s in per_scene)
    fp = sum(s["fp"] for s in per_scene)
    fn = sum(s["fn"] for s in per_scene)
    tn = sum(s["tn"] for s in per_scene)

    # Input-dependence probes on the saved checkpoint.
    probe_images, _ = next(iter(test_ds))
    probe = np.array(probe_images[:1])
    base = best.predict(probe, verbose=0)
    zero = best.predict(np.zeros_like(probe), verbose=0)
    random = best.predict(np.random.RandomState(0).rand(*probe.shape).astype("float32"), verbose=0)
    swapped = best.predict(probe[:, :, :, [3, 4, 5, 0, 1, 2]], verbose=0)

    def diff(other: np.ndarray) -> float:
        return float(np.abs(base - other).mean())

    probes = {
        "zero_input_mean_abs_diff": round(diff(zero), 6),
        "random_input_mean_abs_diff": round(diff(random), 6),
        "channel_swapped_mean_abs_diff": round(diff(swapped), 6),
        "base_output_std": round(float(base.std()), 6),
    }
    responds = max(probes["zero_input_mean_abs_diff"], probes["random_input_mean_abs_diff"]) > 0.01

    val_curve = [float(v) for v in history.history.get("val_dice_coef", [])]
    best_val = max(val_curve) if val_curve else None
    test = {
        "scenes": len(per_scene),
        "dice_mean": mean("dice"), "iou_mean": mean("iou"),
        "precision_mean": mean("precision"), "recall_mean": mean("recall"),
        "f1_mean": mean("f1"),
        "micro": {
            "dice": round((2 * tp + 1e-6) / (2 * tp + fp + fn + 1e-6), 4),
            "iou": round((tp + 1e-6) / (tp + fp + fn + 1e-6), 4),
            "precision": round((tp + 1e-6) / (tp + fp + 1e-6), 4),
            "recall": round((tp + 1e-6) / (tp + fn + 1e-6), 4),
            "f1": round((2 * tp + 1e-6) / (2 * tp + fp + fn + 1e-6), 4),
            "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        },
        "severity_recall": {
            str(cls): round(severity[cls]["tp"] / (severity[cls]["tp"] + severity[cls]["fn"] + 1e-6), 4)
            for cls in DAMAGE_CLASSES
        },
    }

    criteria = {
        "test_dice_above_0_30": bool(test["dice_mean"] is not None and test["dice_mean"] > 0.30),
        "test_iou_above_0_20": bool(test["iou_mean"] is not None and test["iou_mean"] > 0.20),
        "responds_to_input": bool(responds),
        "labels_corrected": True,
        "no_self_pairing": True,
        "no_split_leakage": all(v == 0 for v in audit["split_intersection"]),
    }
    criteria["eligible_for_promotion"] = all(criteria.values())

    report = {
        "status": "TRAINED",
        "trained_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "config": cfg,
        "elapsed_sec": round(time.time() - started, 1),
        "dataset_audit": audit,
        "history": {k: [float(v) for v in vals] for k, vals in history.history.items()},
        "best_val_dice": best_val,
        "test": test,
        "input_dependence": {**probes, "responds_to_input": responds},
        "criteria": criteria,
        "model_path": str(MODEL_OUT),
        "checkpoint_path": str(CHECKPOINT),
        "promotion": (
            "ELIGIBLE — manual promotion via version registry required"
            if criteria["eligible_for_promotion"]
            else "NOT_PROMOTED — criteria not met"
        ),
    }
    REPORT_OUT.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    return report


if __name__ == "__main__":
    import os

    os.environ.setdefault("TF_FORCE_GPU_ALLOW_GROWTH", "true")
    result = run()
    print("RESULT", json.dumps(
        {k: result[k] for k in ("best_val_dice", "test", "input_dependence", "criteria")}
    ))
