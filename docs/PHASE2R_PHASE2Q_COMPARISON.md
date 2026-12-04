# Phase 2R — 2Q vs 2R Comparison

Status: **REAL DATA PROCESSED** for both runs (same event, same model, same threshold).
This document explains every material difference between the Phase 2Q pilot and the
Phase 2R reprocess of `palu-tsunami`. Counts are **not** forced to match; a change in a
village's count is a finding, not a defect to suppress.

Both runs read the identical xBD archive on disk (`../training`), the identical boundary
layer (`data/batas_desa/IDN_Final_WGS84.parquet`), and the identical model
`model/model_sdss.h5` (`xbd-resnet50-unet-6ch`, sha256
`215c4c73…294bb`, threshold `0.2`, `IMG_SIZE=(256,256)`, `GRID_SIZE=16`). Only the
pixel→lon/lat mapping changed.

Artefacts:
- 2Q: `backend/scratch/phase2q_pilot/` (`pilot_report.json`, `points.geojson`, `quarantined_points.geojson`)
- 2R: `backend/scratch/phase2r_pilot/` (same three files)
- Comparison driver: `backend/scratch/compare_phase2q_2r.py`; numeric summary logged to `backend/scratch/phase2r_comparison.json`.

---

## 1. The single change

| | Phase 2Q | Phase 2R |
|---|---|---|
| Pixel→geo mapping | bounding box of building-annotation footprints (`tile_bbox`) stretched over the whole image | affine fitted from the label's paired `xy` (pixel) ↔ `lng_lat` (geographic) vertices, i.e. the **full 1024×1024 chip frame** |
| Chip extent used | envelope of annotated buildings only | the chip's own affine transform, independent of where buildings were annotated |
| Quarantine reason when unmappable | `no_tile_extent` (no parseable footprint) | `no_chip_geotransform` (no paired pixel/geo frame) |
| Footprint envelope | mapping frame **and** comparison support | comparison support **only** |

The 2Q envelope is correct only when the annotated footprints happen to span most of the
chip. When annotations cluster in one corner — or are absent — the envelope is smaller
than the chip and the mapping is compressed/shifted. 2R removes that dependency.

---

## 2. Aggregate comparison

| Metric | Phase 2Q | Phase 2R | Interpretation |
|---|---:|---:|---|
| Tiles discovered | 113 | 113 | unchanged |
| Tiles processed | 111 | 111 | same two tiles quarantined |
| Tiles quarantined | 2 (`no_tile_extent`) | 2 (`no_chip_geotransform`) | same tiles `…049`, `…077`; no label frame → still quarantined, no assumption substituted |
| Grid cells over threshold | 11569 | 11569 | **inference identical** — only mapping changed |
| Prediction points attributed to a village | 10913 | 10284 | −629 |
| Prediction points quarantined | 656 | 1285 | +629 |
| Villages receiving points | 37 | 28 | −9 |
| Quarantine reason | `outside_any_village_polygon` = 656 | `outside_any_village_polygon` = 1285 | single reason, unchanged basis |

Key invariant: **grid cells over threshold is identical (11569) in both runs.** The model,
preprocessing and threshold are unchanged, so the predicted cells are the same set. Every
difference below is purely the corrected coordinate mapping moving points in/out of village
polygons.

---

## 3. Why attribution fell from 10913 to 10284

2Q's compressed envelope pushed points toward the map centre of each tile's building
cluster. Some of these landed inside a village polygon only because of the distortion; 2R
places them at their true chip position, which is outside every ADM4 polygon (open water,
unmapped area beyond the village layer, or across a boundary). These become
`outside_any_village_polygon` — the correct, evidence-honest outcome. The pilot does not
invent a nearest village.

---

## 4. Coordinate shift (matched cells)

Matching 2Q and 2R points by `(tile_id, pixel_x, pixel_y)` gives 10149 common cells
(others changed village or were added/removed). Their coordinate displacement:

| Statistic | Value |
|---|---:|
| Matched cells | 10149 |
| Min shift | 9.15e-05° (~10 m) |
| Median shift | 2.75e-03° (~305 m) |
| Max shift | 4.76e-03° (~529 m) |

Approximate metres assume 1° ≈ 111 km. The ~300 m median displacement is exactly the
error the 2Q envelope mapping introduced; 2R corrects it.

---

## 5. Chip extent vs footprint envelope (area ratio)

Per tile, `area(chip_extent_2R) / area(tile_extent_2Q)` over the 111 processed tiles:

| Statistic | Ratio |
|---|---:|
| Min | 1.0024 |
| Median | 1.1125 |
| Max | 304.65 |

Largest discrepancies (2Q envelope far smaller than the true chip):

| Tile | Ratio | 2Q pts | 2R pts |
|---|---:|---:|---:|
| `palu-tsunami_00000103` | 304.7× | 2 | 2 |
| `palu-tsunami_00000003` | 79.6× | 0 | 0 |
| `palu-tsunami_00000042` | 14.6× | 12 | 12 |
| `palu-tsunami_00000157` | 14.0× | 10 | 10 |
| `palu-tsunami_00000007` | 12.8× | 0 | 0 |

`_00000103` shows the failure mode plainly: a few annotated footprints occupy a tiny
corner of a full chip, so the 2Q envelope was ~304× too small and its mapping severely
compressed. No tile had ratio exactly 1.0 — the envelope never equals the chip.

---

## 6. Per-village deltas

37 villages in 2Q, 28 in 2R, no new villages in 2R (2R ⊆ 2Q). Villages appearing in 2Q
only are villages whose entire 2Q count came from compressing points into polygons that
2R's true coordinates place outside.

### 6.1 Villages absent from 2R (9, total 597 points lost from 2Q)

| ADM4 | Desa | 2Q pts |
|---|---|---:|
| ID7210120008 | Sidera | 36 |
| ID7210120010 | Pombewe | 13 |
| ID7210120012 | Kalukubula | 34 |
| ID7271010006 | Siranindi | 273 |
| ID7271030003 | Besusu Timur | 131 |
| ID7271030004 | Lolu Utara | 27 |
| ID7271031008 | Talise Valangguni | 5 |
| ID7271040003 | Kayumalue Pajeko | 76 |
| ID7271041003 | Baiya | 2 |

### 6.2 Largest increases after correction

| ADM4 | Desa | 2Q | 2R | Δ |
|---|---|---:|---:|---:|
| ID7271012001 | Donggala Kodi | 436 | 662 | +226 |
| ID7271010005 | Baru | 407 | 628 | +221 |
| ID7271020005 | Petobo | 737 | 857 | +120 |
| ID7271012002 | Kabonena | 649 | 749 | +100 |
| ID7271010011 | Lere | 1029 | 1109 | +80 |
| ID7271040009 | Mamboro Barat | 377 | 457 | +80 |

### 6.3 Largest decreases after correction

| ADM4 | Desa | 2Q | 2R | Δ |
|---|---|---:|---:|---:|
| ID7271010006 | Siranindi | 273 | 0 | −273 |
| ID7271031006 | Tondo | 998 | 823 | −175 |
| ID7271040001 | Mamboro | 157 | 2 | −155 |
| ID7271010008 | Balaroa | 638 | 517 | −121 |
| ID7271031001 | Talise | 856 | 766 | −90 |
| ID7271010013 | Mpanau | 330 | 244 | −86 |


Full per-village table is produced by `compare_phase2q_2r.py` (`village_deltas`).

Every delta is explained by the same mechanism: the mapping moved by up to ~500 m, so a
point previously attributed to one polygon now falls in a different polygon (or outside all
of them). This is the corrected geography, not a model change.

---

## 7. Footprint-support comparison (unchanged unit)

Footprint support is the **comparison-only** measurement (never a damage count):

| | 2Q | 2R |
|---|---:|---:|
| Points inside any footprint | 4147 | 2476 |
| Points inside damaged footprint | 497 | 422 |
| Points inside undamaged footprint | 3650 | 2054 |
| Points outside all footprints | 6766 | 7808 |

The drop in "inside footprint" reflects the same shift: 2Q's compressed points clustered
over annotated buildings; 2R's true positions are more spread across the chip and thus
overlap footprints less. Neither figure is a detection-accuracy claim (unit mismatch:
16-px cell point vs building polygon, stated in `reference_comparison`).

---

## 8. What stayed identical

- Model, weights, threshold, `IMG_SIZE`, `GRID_SIZE`, inference path — untouched.
- Tiles discovered/processed/quarantined-count — identical (111/2).
- Grid cells over threshold — identical (11569).
- Evidence classification, measure (`damage_prediction_points`), unit
  (`prediction_points`) — identical.
- No building counts, no verified damage, no invented coordinates.

**Conclusion.** 2R is the same inference with corrected georeferencing. The 629-point
attribution shift and the 9 villages that emerge or disappear are the measurable size of
the 2Q envelope error, now removed.
