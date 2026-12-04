# Phase 2Q — Real-Data Evidence Pilot: Implementation Report

Status: **CODE IMPLEMENTED**, **OFFLINE TESTED**, and — on the `palu-tsunami` event —
**REAL DATA PROCESSED** and **SPATIAL ASSOCIATION VERIFIED**. Not
`INDEPENDENT DAMAGE VERIFIED`, not `PRODUCTION ACTIVATED`. Numbers and their limits:
`PHASE2Q_REAL_DATA_PILOT.md`, `PHASE2Q_SPATIAL_EVIDENCE.md`. No download, no external
API, no scheduler, no training, no weight/threshold/preprocessing change, no
integration-store write, no `output/` write, nothing committed.

Scope: run the **existing** ResNet50-UNet (`backend/model/model_sdss.h5`, version
`xbd-resnet50-unet-6ch`, threshold `0.2`) through the **existing** inference path over
one xBD event already on disk, and emit geographically attributable prediction points
with full per-point provenance. This is a research pilot, not a production path.

The pilot obeys the Phase 2O/2P rule verbatim:

> A number is only allowed to mean what its producer measured, and only when the row
> can prove who produced it.

---

## 1. What was added

| # | Component | File | State |
|---|---|---|---|
| A | Pilot driver: tile discovery, footprint loading, tile-frame pixel→lon/lat, village assignment, per-point quarantine, aggregation, reference comparison, artefact writer | `backend/integration/pilot_real_data.py` | CODE IMPLEMENTED / OFFLINE TESTED |
| B | 7-case pilot test suite on synthetic xBD fixtures | `backend/tests/test_phase2q_pilot.py` | OFFLINE TESTED |
| C | Per-row provenance evidence rows (tile/imagery/acquisition) | `backend/integration/evidence.py` | CODE IMPLEMENTED / OFFLINE TESTED |

No existing symbol was removed, renamed or re-exported. `pipeline/model.py` and
`pipeline/inference.py` are untouched; `predict_mask` is called as-is.

### 1.1 Driver surface (`pilot_real_data.py`)

```python
discover_tiles(archive_dir, event_id)  -> list[TileRecord]
load_footprints(tile)                  -> TileFootprints
predict_tile_mask(model, tile)         -> np.ndarray     # existing inference, unchanged
mask_to_tile_points(mask, threshold)   -> [(row, col, mean)]  # keeps the pixel cell
pixel_to_lonlat(px, py, grid_extent)   -> (lon, lat)     # the tile's own affine frame
assign_village(lon, lat, village_index, excluded=None) -> (adm4, reason)
footprint_support(points, footprints)  -> dict           # comparison measurement
compare_reference(points, footprints, radius_deg)        -> dict
build_village_index(boundaries)        -> (STRtree, codes)
run_pilot(...)                         -> dict           # read-only
write_artifacts(document, out_dir)     -> dict[str, str] # writes only out_dir
```

Constants: `DEFAULT_MODEL_ID = "model_sdss.h5"`,
`DEFAULT_MODEL_VERSION = "xbd-resnet50-unet-6ch"`,
`XBD_DAMAGE_SUBTYPES = ("major-damage", "destroyed")`, `XBD_UNCLASSIFIED =
"un-classified"`.

### 1.2 Reuse, not reimplementation

The per-village count is delegated to the Phase 2P
`integration.evidence.aggregate_predicted_points`, so the published measurement stays
`damage_prediction_points` / `prediction_points` with evidence class
`predicted_damage`. The pilot adds no second aggregator and no second counting rule.

### 1.3 Spatial lookups are indexed

The first draft found a point's village with `boundaries.contains(probe)` per point —
an O(points × 81 912 polygons) scan that took ~60 s on one tile. It was replaced by a
`shapely.STRtree` over the ADM4 polygons (`build_village_index`, built once per run)
queried with the exact `within` predicate, and by one `STRtree` over every tile's
footprint for the overlapping-tile guard (entries keep their `tile_id`, so a hit only
counts when it belongs to a *different* tile). On `palu-tsunami` this took the full
111-tile run from minutes-per-tile to 39.7 s end-to-end. The predicate is unchanged:
`within(point, polygon)` and the old `polygon.contains(point)` are the same test.

---

## 2. Georeferencing: the tile's own frame only

`pixel_to_lonlat` maps a 16-px cell centre to lon/lat using the extent of the **same
tile's** annotation footprints (`tile_bbox`). When a tile carries no parseable
footprint, the driver falls back to the label geotransform (`_metadata_extent`) and,
failing that, quarantines the tile (`no_tile_extent`) **before** running inference. A
global bounding box is never used; the inference grid branch in
`pipeline.inference.mask_to_points` is deliberately bypassed because it stretches over a
bbox and discards provenance.

---

## 3. Provenance carried by every point

| Field | Source | Missing value |
|---|---|---|
| `event_id` | archive event id | never empty |
| `tile_id` | xBD tile id | never empty |
| `imagery_id` | `catalog_id` from the label metadata, else tile id | tile id |
| `imagery_acquired_at` | `capture_date` from the label metadata | empty string |
| `inference_at` | UTC timestamp of the run | never empty |
| `model_id`, `model_version`, `threshold` | run parameters | never defaulted silently |
| `model_sha256` | hash of the weights file (report header) | `""` if file absent |
| `pixel_x`, `pixel_y`, `mask_mean` | the 16-px cell that triggered | never empty |
| `ADM4_PCODE` | point-in-polygon on the ADM4 layer | empty → quarantined |

Nothing is synthesised: a missing acquisition date stays `""` rather than being
guessed, and a point that cannot be attributed to a registered village is quarantined
with a recorded reason (see §4).

---

## 4. Quarantine: three reasons, nothing dropped silently

A candidate point is **retained only if** it falls inside exactly one registered village
polygon. Otherwise it is emitted into `quarantined_points` with a
`quarantine_reason` and counted in `quarantine_reasons`:

| Reason | Meaning |
|---|---|
| `outside_any_village_polygon` | The point falls outside every ADM4 polygon. |
| `ambiguous_multiple_villages` | The point falls inside more than one polygon (overlapping boundary features). |
| `inside_other_tile_annotation` | The point falls inside an annotation footprint that belongs to a **different** tile covering the same ground — an overlapping-tile double-count guard. |

A tile whose extent cannot be established is `status: quarantined`,
`reason: no_tile_extent`, and is excluded from inference entirely.

---

## 5. Two comparison measurements, never merged with damage evidence

| Block | Question it answers | Unit | Evidence class |
|---|---|---|---|
| `prediction_evidence` | How many prediction points per registered village? | `prediction_points` | `predicted_damage` |
| `footprint_support` | How many prediction points land inside a label footprint (damaged / undamaged) and how many do not? | point count | comparison only |
| `reference_comparison` | How many prediction points sit within one tile-pixel of an annotated damaged-footprint centroid? | point count | comparison only |
| `reference` | How many building footprints did the annotators draw, and how many are damaged/destroyed/unclassified? | footprint count | `verified_damage` (reference measurement) |

`reference_comparison.measurement_boundary` states in-band that the prediction unit
(16-px cell) and the reference unit (building polygon) are **not comparable as
detection accuracy**. The `reference` block records `measure_kind: verified_damage` but
is never written into a `predicted_damage` row and never used as a model input.

---

## 6. What the pilot deliberately does not do

- It does not label CNN output `verified_damage`.
- It does not convert prediction points into building counts.
- It does not derive observed impact from population or household totals.
- It does not read pre-disaster imagery unless `predict_mask` itself does so through its
  existing signature (`pre_img_path`), and does not change that signature.
- It writes nothing outside the caller-supplied `out_dir`.

---

## 7. Artefacts

`write_artifacts(document, out_dir)` produces:

| File | Content | CRS |
|---|---|---|
| `points.geojson` | attributed prediction points | OGC:CRS84 |
| `quarantined_points.geojson` | quarantined points with `quarantine_reason` | OGC:CRS84 |
| `pilot_report.json` | all report keys except the raw point arrays, plus `artifact_paths` | n/a |

Report keys: `phase`, `event_id`, `model{model_id, model_version, model_path,
model_sha256, threshold, img_size, inference_at}`, `inputs{archive_dir,
boundaries_path, tiles_discovered, tiles_processed}`, `per_tile[]`,
`prediction_evidence{measure, unit, evidence_class, aggregate, villages}`,
`quarantine_reasons`, `footprint_support`, `reference_comparison`, `reference`, plus
`artifact_paths` added at write time.
