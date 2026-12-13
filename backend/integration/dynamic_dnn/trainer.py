from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from .dataset_builder import DatasetSplit
from .model_registry import DynamicModelRegistry


def _compute_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float]:
    if len(y_true) == 0:
        return {"mae": 0.0, "rmse": 0.0, "n_test": 0.0}
    diff = y_pred.reshape(-1) - y_true.reshape(-1)
    mae = float(np.mean(np.abs(diff)))
    rmse = float(np.sqrt(np.mean(diff ** 2)))
    return {"mae": round(mae, 4), "rmse": round(rmse, 4), "n_test": float(len(y_true))}


def train_and_evaluate_targets(
    splits: dict[str, DatasetSplit],
    model_registry: DynamicModelRegistry,
    *,
    epochs: int = 10,
    batch_size: int = 16,
    max_mae: float | None = None,
) -> dict[str, Any]:
    import tensorflow as tf
    from tensorflow import keras

    trainable = {
        tid: sp for tid, sp in splits.items()
        if len(sp.X_train) > 0 and len(sp.X_test) > 0
    }
    if not trainable:
        return {"status": "skipped", "reason": "no_trainable_targets", "promoted": False}

    target_ids = sorted(trainable.keys())
    all_x = np.concatenate([trainable[tid].X_train for tid in target_ids], axis=0)
    norm = keras.layers.Normalization(axis=-1)
    norm.adapt(all_x)

    inp = keras.Input(shape=(4,), name="features")
    x = norm(inp)
    x = keras.layers.Dense(64, activation="relu", name="backbone_1")(x)
    x = keras.layers.Dense(32, activation="relu", name="backbone_2")(x)

    metrics: dict[str, dict[str, float]] = {}
    heads = []
    for idx, tid in enumerate(target_ids):
        sp = trainable[tid]
        out = keras.layers.Dense(1, activation="relu", name=f"head_{idx}")(x)
        head_model = keras.Model(inputs=inp, outputs=out)
        head_model.compile(optimizer=keras.optimizers.Adam(learning_rate=1e-3), loss="mae")
        val_data = (sp.X_val, sp.y_val) if len(sp.X_val) > 0 else None
        head_model.fit(
            sp.X_train,
            sp.y_train,
            validation_data=val_data,
            epochs=epochs,
            batch_size=batch_size,
            verbose=0,
        )
        preds = head_model.predict(sp.X_test, verbose=0)
        metrics[tid] = _compute_metrics(sp.y_test, preds)
        heads.append(out)

    multi_model = keras.Model(inputs=inp, outputs=heads, name="DynamicSADD_DNN")
    version = datetime.now(timezone.utc).strftime("v%Y%m%d_%H%M%S")
    artifact_path = Path(model_registry.root) / f"dynamic_dnn_{version}.keras"
    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    multi_model.save(artifact_path)

    fp = "|".join(trainable[tid].dataset_fingerprint for tid in target_ids)
    promoted = model_registry.register_and_promote(
        version=version,
        artifact_path=str(artifact_path),
        dataset_fingerprint=fp,
        supported_targets=target_ids,
        metrics=metrics,
        max_mae=max_mae,
    )
    return {
        "status": "trained",
        "version": version,
        "artifact_path": str(artifact_path),
        "supported_targets": target_ids,
        "metrics": metrics,
        "promoted": promoted,
    }
