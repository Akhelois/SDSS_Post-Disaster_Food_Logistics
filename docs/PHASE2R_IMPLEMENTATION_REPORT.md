# Phase 2R — Full-Chip Georeferencing: Implementation Report

Status: **CODE IMPLEMENTED**, **OFFLINE TESTED**, and — on the `palu-tsunami` event —
**REAL DATA PROCESSED** and **SPATIAL ASSOCIATION VERIFIED**. Not
`INDEPENDENT DAMAGE VERIFIED`, not `PRODUCTION ACTIVATED`. Numbers and their limits:
`PHASE2R_SPATIAL_VALIDATION.md`, `PHASE2R_PHASE2Q_COMPARISON.md`. No download, no external
API, no scheduler, no training, no weight/threshold/preprocessing change, no
integration-store write, no `output/` write, nothing committed.

Scope: correct the single georeferencing limitation of Phase 2Q — prediction points were
mapped through the envelope of building annotations rather than the full chip — and
reprocess the same event with the corrected mapping. The model, inference path,
preprocessing, `IMG_SIZE=(256,256)`, `CONF_THRESHOLD=0.2` and `GRID_SIZE=16` are unchanged.

> A number is only allowed to mean what its producer measured, and only when the row can
> prove who produced it. (Phase 2O/2P rule, unchanged.)

---

## 1. The limitation being fixed

Phase 2Q mapped a 16-px prediction cell to lon/lat by stretching the **bounding box of the
annotated building footprints** (`tile_bbox`) over the whole image. That frame equals the
chip extent only when the annotated buildings span the image. When annotations cluster in a
corner — or are absent — the envelope is smaller than the chip, so the mapping is compressed
and shifted. Measured on 2Q artefacts, the chip area was up to **304×** larger than the
envelope a tile was mapped through (`PHASE2R_PHASE2Q_COMPARISON.md` §5). The result was a
wrong village for many points and wrongly quarantined points.

---

## 2. What was added / changed

All in `backend/integration/pilot_real_data.py`; no symbol removed, renamed or re-exported
except the two obsolete envelope helpers deleted in §2.3.

| # | Component | State |
|---|---|---|
| A | `fit_chip_geotransform(tile)` — affine from paired `xy`↔`lng_lat` label vertices | CODE IMPLEMENTED / OFFLINE TESTED |
| B | `points_to_features` / `run_pilot` map via the chip affine, not the envelope | CODE IMPLEMENTED / OFFLINE TESTED |
| C | `validate_spatial_join` — independent re-join of every retained/quarantined point | CODE IMPLEMENTED / OFFLINE TESTED |
| D | `ChipGeotransform` dataclass + per-tile `chip_extent`, `chip_corners`, `chip_size`, `geotransform_residual_deg`, `geotransform_vertex_pairs` | CODE IMPLEMENTED / OFFLINE TESTED |
| E | 9-case test suite `backend/tests/test_phase2r_georeferencing.py` | OFFLINE TESTED |
| F | Reprocessing driver `backend/scratch/run_phase2r_pilot.py` | CODE IMPLEMENTED / REAL DATA PROCESSED |

### 2.1 `fit_chip_geotransform`

xBD post-disaster label files (`*_post_disaster.json`) carry no explicit geotransform. Their
only authoritative pixel↔geo pairing is `features.xy[*]` (pixel-space WKT polygon, keyed by
`uid`) matched to `features.lng_lat[*]` (geographic WKT, same `uid`). Per
`_chip_affine_pairs`, exterior vertices of matching uids are paired, then a least-squares
affine is fit:

```
lon = a·x + b·y + c
lat = d·x + e·y + f
```

Guards, returning `None` (→ tile quarantined, never assumed):

- fewer than 3 vertex pairs;
- degenerate design (rank < 3, e.g. collinear or single-point annotations);
- residual RMS above `MAX_GEOTRANSFORM_RESIDUAL_DEG = 1e-6` (≈11 cm) or non-finite.

Chip size is taken from the label metadata (`width`/`height`) with `IMG_SIZE` as fallback.
The fit is **authoritative** (from the dataset's own georeferencing), not inferred from
building positions.

### 2.2 Mapping and quarantine

`points_to_features` converts each grid-cell centre `(px, py)` — with the half-pixel offset
that centres a 16-px cell on its coordinate — through `pixel_to_lonlat(px, py, chip)`.
`tile_bbox` / the envelope are retained **only** for footprint-support comparison. A tile
with no chip geotransform is quarantined with reason `no_chip_geotransform` instead of 2Q's
`no_tile_extent`.

### 2.3 Independent spatial validation

`validate_spatial_join` rebuilds a **fresh** `STRtree` over the ADM4 geometries (no index
carried from the run) and re-answers `within` for every point. It proves: every retained
point falls in exactly one village; the stored `ADM4_PCODE` equals the independently joined
code; every quarantined point is genuinely not cleanly attributable. Results in
`PHASE2R_SPATIAL_VALIDATION.md`.

### 2.4 Removed

Obsolete envelope-half-width / pixels-per-degree helpers used by the 2Q mapping, now dead
after the affine cutover. No other callers existed.

---

## 3. Reuse, not reimplementation

- Per-village counts still delegated to `integration.evidence.aggregate_predicted_points`
  (measure `damage_prediction_points`, unit `prediction_points`, class `predicted_damage`).
- Inference still calls `pipeline.inference.predict_mask` and the existing model loader;
  `pipeline/model.py` and `pipeline/inference.py` untouched.
- Boundary layer loaded via `DesaRegistry.load(source_path=..., use_cache=False)` — no
  integration-store or cache write.

---

## 4. Real-data run

Command (from `backend/`): `python scratch/run_phase2r_pilot.py > scratch/phase2r_full.log 2>&1`.

| Item | Value |
|---|---|
| Event | `palu-tsunami` |
| Model | `model_sdss.h5` / `xbd-resnet50-unet-6ch` / threshold 0.2 |
| Registry | 81912 desa (no cache write) |
| Wall time | 49.1 s |
| Tiles discovered / processed | 113 / 111 |
| Tiles quarantined | 2 (`palu-tsunami_00000049`, `…077`, reason `no_chip_geotransform`) |
| Total geotransform vertex pairs used (min/max per tile) | 20 / 23052 |
| Geotransform residual (per tile, max) | ≤ 2.31e-09° (~0.26 mm) |
| Grid cells over threshold | 11569 (identical to 2Q) |
| Prediction points attributed | 10284 |
| Points quarantined | 1285, all `outside_any_village_polygon` |
| Villages receiving points | 28 |

Artefacts: `backend/scratch/phase2r_pilot/{pilot_report.json,points.geojson,quarantined_points.geojson}`.

The residual ceiling of ~2.3e-09° across all 111 tiles confirms the affine is an exact fit
of the label's own pixel/geo pairing — the correction is geodetically sound, not a
approximation.

---

## 5. Evidence boundary (unchanged from 2Q)

- Measurement unit is still the 16-px prediction cell point, class `predicted_damage`; this
  is **not** verified damage and **not** a building count.
- Footprint envelopes remain a comparison-only support figure, never a damage observation.
- xBD annotations are a reference from the same dataset family, not independent field
  verification.

See `PHASE2R_NEXT_STEPS.md` for what would raise the ceiling.
