# Phase 1 — Model Audit

Two models are in the prediction path, plus two unreferenced artifacts. All facts below were read from source and file metadata; **nothing was modified, retrained, or executed** in Phase 1.

Legend: `VERIFIED` = read/observed in code or on disk · `INFERENCE` = reasoned estimate · `RISK` = correctness hazard to preserve, not fix silently.

---

## 1. Artifact inventory (`backend/model/`)

| File | Size | Role | Loaded at runtime? |
|---|---|---|---|
| `model_sdss.h5` | 188.9 MB | DualResNet50-UNet change-detection segmentation | **Yes** — `pipeline.model.load_model` |
| `model_logistics.h5` | 630.9 KB | 7→17 itemized logistics regressor (the real trained model) | **No** (see §4) |
| `model_logistics_hgb.pkl` | 6.8 MB | HistGradientBoosting baseline | No |
| `model_logistics_rf.pkl` | 2.31 GB | RandomForest baseline | No |
| `backup/` | dir | timestamped copies of `model_sdss.h5`, max 5 kept | written by `training.backup_model` |
| `checkpoints/` | dir | training checkpoints | offline |
| `comparison_baselines/`, `comparison_cls/` | dirs | benchmark artifacts | not runtime |

## 2. Model A — segmentation ("DualResNet50-UNet")

### 2.1 Contract

| Property | Value | Source |
|---|---|---|
| Architecture | U-Net backbone/skip connections on a ResNet50 encoder, dual-branch (pre- and post-disaster) | `pipeline/model.py:build_resnet_unet` |
| Input shape | `(256, 256, 6)` — 3 pre-event RGB + 3 post-event RGB, concatenated on the channel axis | `build_resnet_unet(input_shape=(256,256,6))` |
| Output shape | `(256, 256, 1)`, sigmoid → per-pixel damage probability | `pipeline/model.py` |
| Loss | `weighted_bce_dice_loss` (weighted BCE with logits + Dice); `bce_dice_loss` used in incremental steps | `pipeline/model.py:75-130`, `training.py:47` |
| Dice metric | `dice_coef` | `pipeline/model.py:116` |
| Decision threshold | `CONF_THRESHOLD = 0.2` on probabilities | `config.py:18` |

### 2.2 Inference flow

```mermaid
flowchart LR
  E[event in new_event.flag] --> R[runner triggers]
  R --> S[subprocess pipeline.inference]
  S --> P[run_pipeline model]
  P --> IMG[read pre/post PNG 256x256x6]
  IMG --> PRED[predict mask 256x256x1]
  PRED --> PTS[threshold 0.2, 16x16 grid -> Points]
  PTS --> JOIN[spatial join desa ADM cols]
  JOIN --> GJ[(output/sdss_result.geojson)]
  JOIN --> TR{new training images?}
  TR -->|yes| INC[incremental_train 3 epochs LR 1e-5]
  INC -->|overwrite| M[(model/model_sdss.h5)]
```

Source order: `scheduler.runner` → `subprocess` `pipeline.inference` → `run_pipeline` (`inference.py:178`) → points written to GeoJSON (`inference.py:296-300`) → optional `incremental_train` (`inference.py:302-303`).

- Grid: `GRID_SIZE = 16` (`config.py:19`) — the 256×256 mask is reduced to a 16×16 cell grid, one candidate Point per above-threshold cell `[INFERENCE from constant + inference code]`.
- Spatial join: points outside all desa polygons are dropped (`sjoin` `within`, `inference.py:282-288`); the remainder get the nearest desa's `ADM*` columns (`sjoin_nearest`, max 0.5°, `inference.py:290-292`).

### 2.3 RISK — the model self-modifies

`run_pipeline` calls `incremental_train(model, train_images, train_masks)` whenever the pipeline collected new training images (`inference.py:302-303`). `incremental_train` (`training.py:34-62`):

1. backs up `model_sdss.h5` into `model/backup/` (keeps newest 5),
2. recompiles with `Adam(lr=INCREMENTAL_LR=1e-5)` and `bce_dice_loss`,
3. fine-tunes for `INCREMENTAL_EPOCHS=3` (`config.py:20-21`),
4. **saves over `model/model_sdss.h5`**.

Consequences to record, not change in Phase 1:

- Weights drift after each event that yields training images; results are not reproducible against a fixed checkpoint.
- Phase 2 integration **must not** call `run_pipeline` or anything that sets training images, or it will mutate production weights.
- Any evaluation/reproduction must operate on a copied checkpoint (`model/backup/`), never the live file.

## 3. Model B — itemized logistics (7 → 17)

### 3.1 Intended contract

| Property | Value | Source |
|---|---|---|
| Target artifact | `model/itemized_logistics_dl_model.h5` | `services/itemized_logistics.py:6` |
| Inputs (order-sensitive) | 1 `damage_count`, 2 `affected_kk`, 3 `total_population`, 4 `disaster_type_enc`, 5 `severity_level`, 6 `emergency_duration`, 7 `vulnerability_idx` | `itemized_logistics.py:43-51` |
| Disaster encoding | `{banjir:0, gempa bumi/gempa:1, tanah longsor/longsor:2, angin kencang:3, tsunami:4, kebakaran/kebakaran hutan:5}`, default `0` | `itemized_logistics.py:23-35` |
| Outputs (order-sensitive, 17) | `beras_kg, minyak_liter, gula_kg, indomie_pcs, roma_sari_gandum_pack, roma_malkist_abon_pack, roma_kelapa_pack, roma_marie_susu_pack, sarden_pcs, kornet_pcs, susu_full_cream_pcs, susu_dancow_box, matras_pcs, kasur_lipat_pcs, kompor_set, karpet_plastik_pcs, kipas_angin_pcs` | `itemized_logistics.py:58-64, 100-106` |
| Rounding | kg/liter → 2 dp; counts → integer; clamp ≥ 0 | `itemized_logistics.py:68` |

### 3.2 RISK — the DL model is never loaded

`H5_MODEL_PATH` points at `itemized_logistics_dl_model.h5`. **That file does not exist** (`backend/model/` listing: only `model_logistics.h5`). `_load_model()` returns `None`, so:

- every call silently falls through to the **rule-based heuristic** (`itemized_logistics.py:73-92` and `:142-164`);
- current dashboard quantities are therefore deterministic rules, not ML output;
- the trained `model_logistics.h5` (630 KB) sits unused; the rule heuristic is only *approximately* linear in `affected_kk` and `emergency_duration/10`.

This is a pre-existing defect. Phase 1 documents it; fixing the filename/loading is a Phase 2 decision (and it changes outputs, so it needs sign-off, not a silent rename).

## 4. Other logistics baseline constants in `config.py`

`LOGISTIK_PER_KK` (`config.py:85`) is a static per-KK cargo table used by the **aggregate** `total_logistics` path in `main.py` (see DB audit D6), separate from the itemized model. It is not a model but must be treated as a fixed output contract for the dashboard.

## 4.1 How the existing models relate to the broader operational workflow

The BNPB interview expands the operational scope (impact → requirements → available resources → gap → assistance sources → distribution). The existing models occupy **only two narrow slots** in that workflow and are treated as **frozen black boxes** with unchanged contracts.

| Workflow stage | Existing model involvement | Contract that must not change |
|---|---|---|
| Damage assessment | Model A (DualResNet50-UNet) → damage points | input `(256,256,6)`, output `(256,256,1)`, threshold 0.2 |
| Population / affected-population estimation | none (WorldPop/Dukcapil + rapid assessment are separate data components) | — |
| Requirements calculation (standards × affected pop × horizon) | none directly; Model B's 17-item outputs are a *legacy demand proxy*, **not** standards-driven | Model B contract (7 inputs → 17 outputs) unchanged |
| Available resources / gap / assistance sources / distribution | **none** — these are new operational components, explicitly outside any model | — |

Consequences:

- The four planning horizons (3/7/14 days, first month) and the configurable standards (`dim_standard`) must be computed by a **new requirements component**, not by altering Model B's feature vector or by adding horizon inputs to it.
- The gap calculation (`PHASE1_DATABASE_AUDIT.md` §7.5) is arithmetic over standards-driven requirements and confirmed availability; it is **not** a model and must not be routed through `itemized_logistics`.
- No interview finding justifies any architecture, feature, output, weight, or inference change. If a future need *appears* to require such a change, it must first be shown that no existing documented model contract supports it; otherwise it becomes a separate component.

### 4.2 Preserved risk register (documented, not fixed)

| # | Risk | Evidence |
|---|---|---|
| M1 | `incremental_train` may **overwrite `model/model_sdss.h5`** on every pipeline run that produced training images (§2.3). | `inference.py:302-303`, `training.py:34-62` |
| M2 | `services/itemized_logistics.py` references a **missing** model file `model/itemized_logistics_dl_model.h5`; all outputs are the rule fallback (§3.2). | `itemized_logistics.py:6` |
| M3 | The real trained `model/model_logistics.h5` (630.9 KB) is **unused** by the itemized pipeline. | `_load_model()` returns `None` |
| M4 | `worldpop_cache.json` uses **non-unique village-name keys** (lowercased desa name), a latent correctness bug for population lookups. | DB audit D1, `services/population.py:78` |

These are recorded for the integration owner. None is repaired in this revision.

### 4.3 Strict model-preservation requirement

The interview findings must **not** be used as grounds to change any model. Prohibited, without exception, in all later work derived from this documentation:

- changing model architecture;
- changing input feature dimensions or order;
- changing output dimensions or order;
- retraining or fine-tuning;
- replacing model weights;
- changing inference behavior;
- automatically running existing training pipelines.

Logistics-requirement and gap-analysis functionality is a **separate operational component** unless an existing documented model contract explicitly supports the needed function (none does).

## 5. Non-goals / no-modification statement

Phase 1 did **not**:

- open, retrain, or overwrite any `.h5`/`.pkl`;
- change `input_shape`, feature order, output order, thresholds, or metrics;
- change `pipeline/inference.py`, `pipeline/model.py`, `pipeline/training.py`, `services/itemized_logistics.py`, or `config.py`;
- invoke the FastAPI app (which would start the scheduler and can trigger `run_pipeline` → `incremental_train`).

All observations were static reads (source files, `ls` metadata, and `rg`). Reproducing any model output requires first copying `model/model_sdss.h5` and `model/model_logistics.h5` out of the live tree.
