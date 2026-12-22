"""Compatibility entrypoint for retraining the village-level dynamic DNN.

Training is delegated to :mod:`integration.dynamic_dnn.pipeline`, which owns
the ADM4-only SADD labels, WorldPop-only feature schema, target identity,
province-safe split, per-target Keras artifacts, and active registry metadata.
This module intentionally contains no second feature builder or artifact
format that could drift from the inference path.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def train(
    *,
    min_samples: int = 30,
    epochs: int = 8,
    max_mae: float | None = None,
) -> dict[str, Any]:
    """Prepare/train per-target models using the canonical dynamic pipeline."""
    from .pipeline import run_dynamic_pipeline

    return run_dynamic_pipeline(
        BACKEND_ROOT / "integration_store",
        min_samples=min_samples,
        epochs=epochs,
        max_mae=max_mae,
    )


if __name__ == "__main__":
    print(json.dumps(train(), ensure_ascii=False, indent=2))
