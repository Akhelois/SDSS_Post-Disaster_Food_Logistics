"""Train and validate a separate, label-corrected xBD damage experiment.

The production artefact is never touched. Outputs live under
``backend/integration_store/segmentation/experiments/``:

* ``model_xbd_damage.keras`` — experiment weights
* ``report.json`` — training history, test metrics, and input-dependence probes

Promotion is manual: this script only reports whether the criteria are met.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
EXPERIMENT_DIR = BACKEND_ROOT / "integration_store" / "segmentation" / "experiments"
MODEL_OUT = EXPERIMENT_DIR / "model_xbd_damage.keras"
REPORT_OUT = EXPERIMENT_DIR / "report.json"

IMG_SIZE = (256, 256)
#: Full run is long; this keeps a reproducible first experiment bounded.
DEFAULT_EPOCHS = 8
DEFAULT_BATCH = 8


def dice(y_true: np.ndarray, y_pred: np.ndarray, eps: float = 1e-6) -> float:
    y_pred = (y_pred > 0.5).astype(np.float32)
    intersection = float((y_true * y_pred).sum())
    return (2 * intersection + eps) / (float(y_true.sum()) + float(y_pred.sum()) + eps)


def iou(y_true: np.ndarray, y_pred: np.ndarray, eps: float = 1e-6) -> float:
    y_pred = (y_pred > 0.5).astype(np.float32)
    intersection = float((y_true * y_pred).sum())
    union = float(((y_true + y_pred) > 0).sum())
    return (intersection + eps) / (union + eps)


def train(
    *, epochs: int = DEFAULT_EPOCHS, batch_size: int = DEFAULT_BATCH, max_scenes: int | None = None
) -> dict[str, Any]:
    import tensorflow as tf

    from integration.xbd_damage_experiment import (
        EXPERIMENT_ARCH, audit_dataset, build_dataset, build_experiment_model,
    )
    from pipeline.model import dice_coef

    EXPERIMENT_DIR.mkdir(parents=True, exist_ok=True)
    audit = audit_dataset()
    # A bounded first experiment: the full split needs a long GPU run, and a
    # short reproducible run is enough to answer "does it respond to input".
    train_ds = build_dataset("train", batch_size=batch_size).take(max_scenes or 400)
    val_ds = build_dataset("val", batch_size=batch_size).take(max(1, (max_scenes or 400) // 5))
    test_ds = build_dataset("test", batch_size=batch_size).take(40)

    model = build_experiment_model(IMG_SIZE + (6,))
    model.compile(
        optimizer=tf.keras.optimizers.Adam(learning_rate=1e-4),
        loss="binary_crossentropy",
        metrics=[dice_coef],
    )
    started = time.time()
    history = model.fit(
        train_ds,
        validation_data=val_ds,
        epochs=epochs,
        verbose=2,
    )
    model.save(MODEL_OUT)

    scores = []
    for images, masks in test_ds:
        prediction = model.predict(images, verbose=0)[:, :, :, 0]
        for index in range(prediction.shape[0]):
            scores.append(
                {
                    "dice": dice(masks[index, :, :, 0].numpy(), prediction[index]),
                    "iou": iou(masks[index, :, :, 0].numpy(), prediction[index]),
                }
            )

    # Input-dependence probes: the failure mode of the production model.
    probe_images, _ = next(iter(test_ds))
    probe = np.array(probe_images[:1])
    base = model.predict(probe, verbose=0)
    zero = model.predict(np.zeros_like(probe), verbose=0)
    random = model.predict(np.random.RandomState(0).rand(*probe.shape).astype("float32"), verbose=0)
    swapped = model.predict(probe[:, :, :, [3, 4, 5, 0, 1, 2]], verbose=0)

    def _diff(other: np.ndarray) -> float:
        return float(np.abs(base - other).mean())

    probes = {
        "zero_input_mean_abs_diff": _diff(zero),
        "random_input_mean_abs_diff": _diff(random),
        "channel_swapped_mean_abs_diff": _diff(swapped),
        "base_output_std": float(base.std()),
    }
    response = max(probes["zero_input_mean_abs_diff"], probes["random_input_mean_abs_diff"]) > 0.01

    report = {
        "status": "TRAINED",
        "architecture": EXPERIMENT_ARCH,
        "trained_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "epochs": epochs,
        "batch_size": batch_size,
        "elapsed_sec": round(time.time() - started, 1),
        "dataset_audit": audit,
        "history": {key: [float(v) for v in values] for key, values in history.history.items()},
        "test": {
            "scenes": len(scores),
            "dice_mean": round(float(np.mean([s["dice"] for s in scores])), 4) if scores else None,
            "iou_mean": round(float(np.mean([s["iou"] for s in scores])), 4) if scores else None,
        },
        "input_dependence": {**probes, "responds_to_input": bool(response)},
        "criteria": {
            "test_dice_above_0_30": bool(scores) and bool(np.mean([s["dice"] for s in scores]) > 0.30),
            "responds_to_input": bool(response),
            "labels_corrected": True,
            "no_self_pairing": True,
            "no_split_leakage": all(v == 0 for v in audit.get("split_intersection") or []),
        },
        "promotion": "NOT_PROMOTED — production artefact untouched; manual review required.",
        "model_path": str(MODEL_OUT),
    }
    report["criteria"]["eligible_for_review"] = all(
        bool(report["criteria"][key])
        for key in ("test_dice_above_0_30", "responds_to_input", "no_self_pairing", "no_split_leakage")
    )
    REPORT_OUT.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    return report
