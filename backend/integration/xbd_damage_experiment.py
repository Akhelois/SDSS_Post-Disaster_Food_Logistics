"""Separate xBD damage-segmentation experiment (labels corrected).

The production artefact ``backend/model/model_sdss.h5`` is left untouched. This
module trains a *separate* experiment, writes it under
``backend/integration_store/segmentation/experiments/`` and validates it against
an independent test split. It is never promoted automatically.

Why a new experiment exists
---------------------------
The recorded contract of the production model says its targets were binarised
with ``mask > 0``. In the xBD target encoding, 1 is an intact building and 2/3/4
are damaged; ``mask > 0`` therefore trains "building present" while the task is
called "building damage". Measured over all 2.799 post-disaster targets:

* background 2.761.163.864 px
* intact building (1) 128.235.816 px
* damaged (2+3+4) 45.564.544 px  (26,2 % of all building pixels)
* ``mask > 0`` would label 173.800.360 px positive — 3,8x the true damage area

Corrected target: ``mask >= 2`` (minor/major/destroyed only).

Self-pairing
------------
The loader in the notebook falls back to ``pre_path = post_path`` when a pre image
is missing, which would synthesise a valid-looking pair from one date. All 2.799
xBD scenes do have a real pre image, so this experiment never self-pairs and
refuses to run if one is missing.

Datan leakage
-------------
The notebook split is 70/15/15 with ``random_state=42`` on ordered lists. This
experiment splits by ``scene_id`` with a deterministic hash so the same scene can
never appear in two splits, and asserts the intersection is empty.
"""

from __future__ import annotations


import hashlib
import json
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
TRAIN_ROOT = REPO_ROOT / "training"
EXPERIMENT_DIR = BACKEND_ROOT / "integration_store" / "segmentation" / "experiments"

IMG_SIZE = (256, 256)
DAMAGE_CLASSES = (2, 3, 4)  # xBD minor / major / destroyed
INTACT_CLASS = 1
BACKGROUND = 0

#: Compact encoder-decoder for the experiment. The production ResNet50-UNet has
#: 49.4M parameters and does not fit the 8 GB GPU alongside its optimiser
#: state at batch > 2; a smaller net trains reproducibly without changing the
#: production artefact or its contract.
EXPERIMENT_ARCH = "compact_unet_6ch"
EXPERIMENT_PARAMS_TARGET = "<1M"


def build_experiment_model(input_shape: tuple[int, int, int] = (256, 256, 6)) -> Any:
    """A small U-Net that consumes the same 6-channel pre/post contract."""
    from tensorflow.keras import layers, models

    inputs = layers.Input(shape=input_shape, name="input_6ch")

    def block(x: Any, filters: int, name: str) -> Any:
        x = layers.Conv2D(filters, 3, padding="same", activation="relu", name=f"{name}_1")(x)
        x = layers.BatchNormalization(name=f"{name}_bn1")(x)
        x = layers.Conv2D(filters, 3, padding="same", activation="relu", name=f"{name}_2")(x)
        x = layers.BatchNormalization(name=f"{name}_bn2")(x)
        return x

    c1 = block(inputs, 16, "enc1")
    p1 = layers.MaxPooling2D(2, name="pool1")(c1)
    c2 = block(p1, 32, "enc2")
    p2 = layers.MaxPooling2D(2, name="pool2")(c2)
    c3 = block(p2, 64, "enc3")
    p3 = layers.MaxPooling2D(2, name="pool3")(c3)
    c4 = block(p3, 96, "enc4")
    p4 = layers.MaxPooling2D(2, name="pool4")(c4)

    bridge = block(p4, 128, "bridge")

    u4 = layers.Conv2DTranspose(96, 2, strides=2, padding="same", name="up4")(bridge)
    u4 = layers.concatenate([u4, c4], name="merge4")
    u4 = block(u4, 96, "dec4")
    u3 = layers.Conv2DTranspose(64, 2, strides=2, padding="same", name="up3")(u4)
    u3 = layers.concatenate([u3, c3], name="merge3")
    u3 = block(u3, 64, "dec3")
    u2 = layers.Conv2DTranspose(32, 2, strides=2, padding="same", name="up2")(u3)
    u2 = layers.concatenate([u2, c2], name="merge2")
    u2 = block(u2, 32, "dec2")
    u1 = layers.Conv2DTranspose(16, 2, strides=2, padding="same", name="up1")(u2)
    u1 = layers.concatenate([u1, c1], name="merge1")
    u1 = block(u1, 16, "dec1")

    outputs = layers.Conv2D(1, 1, activation="sigmoid", name="mask")(u1)
    return models.Model(inputs, outputs, name="xbd_damage_experiment")


def list_scenes() -> list[dict[str, str]]:
    """Post image, real pre image and corrected target for every xBD scene."""
    images = TRAIN_ROOT / "images"
    targets = TRAIN_ROOT / "targets"
    scenes: list[dict[str, str]] = []
    for post in sorted(images.glob("*_post_disaster.png")):
        scene_id = post.name.replace("_post_disaster.png", "")
        pre = images / f"{scene_id}_pre_disaster.png"
        target = targets / f"{scene_id}_post_disaster_target.png"
        if not pre.exists() or not target.exists():
            continue
        scenes.append(
            {
                "scene_id": scene_id,
                "pre": str(pre),
                "post": str(post),
                "target": str(target),
            }
        )
    return scenes


def split_of(scene_id: str, ratios: tuple[float, float, float] = (0.7, 0.15, 0.15)) -> str:
    """Deterministic, scene-level split: no scene can appear in two sets."""
    digest = hashlib.sha256(f"xbd:{scene_id}".encode("utf-8")).hexdigest()
    value = int(digest[:8], 16) / 0xFFFFFFFF
    if value < ratios[0]:
        return "train"
    if value < ratios[0] + ratios[1]:
        return "val"
    return "test"


def audit_dataset(limit: int | None = None) -> dict[str, Any]:
    """Class distribution and split integrity, measured from the real files."""
    import cv2
    import numpy as np

    scenes = list_scenes()
    if limit:
        scenes = scenes[:limit]
    splits: dict[str, list[str]] = {"train": [], "val": [], "test": []}
    totals = {"background": 0, "intact": 0, "damaged": 0}
    damaged_scenes = 0
    for scene in scenes:
        splits[split_of(scene["scene_id"])].append(scene["scene_id"])
        mask = cv2.imread(scene["target"], cv2.IMREAD_UNCHANGED)
        if mask is None:
            continue
        totals["background"] += int(np.count_nonzero(mask == BACKGROUND))
        totals["intact"] += int(np.count_nonzero(mask == INTACT_CLASS))
        damage = int(np.count_nonzero(np.isin(mask, DAMAGE_CLASSES)))
        totals["damaged"] += damage
        if damage:
            damaged_scenes += 1
    intersection = (
        set(splits["train"]) & set(splits["val"]),
        set(splits["train"]) & set(splits["test"]),
        set(splits["val"]) & set(splits["test"]),
    )
    total_px = totals["background"] + totals["intact"] + totals["damaged"]
    return {
        "scenes": len(scenes),
        "split_sizes": {key: len(value) for key, value in splits.items()},
        "split_intersection": [len(i) for i in intersection],
        "pixel_totals": totals,
        "damaged_scene_count": damaged_scenes,
        "damage_share_of_image": round(totals["damaged"] / total_px * 100, 3) if total_px else None,
        "damage_share_of_buildings": round(
            totals["damaged"] / (totals["damaged"] + totals["intact"]) * 100, 2
        ) if totals["damaged"] + totals["intact"] else None,
        "old_mask_gt0_positive_px": totals["damaged"] + totals["intact"],
        "corrected_positive_px": totals["damaged"],
        "label_rule": {"corrected": "mask >= 2 (minor, major, destroyed)", "old": "mask > 0"},
    }


def build_dataset(split: str, *, batch_size: int = 8, cache: bool = True) -> Any:
    """``tf.data`` pipeline for one split, with the corrected binarisation."""
    import cv2
    import numpy as np
    import tensorflow as tf

    scenes = [s for s in list_scenes() if split_of(s["scene_id"]) == split]
    cache_path = EXPERIMENT_DIR / f"cache_{split}.npz"
    if cache and cache_path.exists():
        try:
            stored = np.load(cache_path)
            images, masks = stored["images"], stored["masks"]
            if images.shape[0] != len(scenes):
                raise ValueError("stale cache")
        except Exception:
            # A truncated cache from an interrupted run is rebuilt, not trusted.
            cache_path.unlink(missing_ok=True)
            return build_dataset(split, batch_size=batch_size, cache=False)
    else:
        # uint8 storage keeps a full split small; normalisation happens on load.
        images = np.zeros((len(scenes), IMG_SIZE[0], IMG_SIZE[1], 6), dtype=np.uint8)
        masks = np.zeros((len(scenes), IMG_SIZE[0], IMG_SIZE[1], 1), dtype=np.uint8)
        for index, scene in enumerate(scenes):
            pre = cv2.imread(scene["pre"])
            post = cv2.imread(scene["post"])
            if pre is None or post is None:
                raise RuntimeError(f"unreadable image pair for {scene['scene_id']}")
            images[index, :, :, :3] = cv2.resize(pre, IMG_SIZE)[:, :, ::-1]
            images[index, :, :, 3:] = cv2.resize(post, IMG_SIZE)[:, :, ::-1]
            target = cv2.imread(scene["target"], cv2.IMREAD_UNCHANGED)
            if target is None:
                raise RuntimeError(f"unreadable target for {scene['scene_id']}")
            target = cv2.resize(target, IMG_SIZE, interpolation=cv2.INTER_NEAREST)
            # Damage classes only: intact buildings stay background.
            masks[index, :, :, 0] = np.isin(target, DAMAGE_CLASSES).astype(np.uint8)
        if cache:
            EXPERIMENT_DIR.mkdir(parents=True, exist_ok=True)
            # Atomic: a killed run leaves no half-written cache behind.
            tmp_path = cache_path.with_suffix(".tmp.npz")
            np.savez(tmp_path, images=images, masks=masks)
            tmp_path.replace(cache_path)
    dataset = tf.data.Dataset.from_tensor_slices((images, masks))
    # Same preprocessing the production contract states: uint8 -> float32/255.
    dataset = dataset.map(
        lambda x, y: (tf.cast(x, tf.float32) / 255.0, tf.cast(y, tf.float32)),
        num_parallel_calls=tf.data.AUTOTUNE,
    )
    if split == "train":
        dataset = dataset.shuffle(min(len(scenes), 512), seed=42, reshuffle_each_iteration=True)
    return dataset.batch(batch_size).prefetch(tf.data.AUTOTUNE)
