# Phase 2Q — Real-Data Pilot on `palu-tsunami`

Status: **CODE IMPLEMENTED**, **OFFLINE TESTED**, **REAL DATA PROCESSED**,
**SPATIAL ASSOCIATION VERIFIED**.

NOT `INDEPENDENT DAMAGE VERIFIED`: the only damage layer used is the xBD annotation
that trained the model. NOT `PRODUCTION ACTIVATED`: nothing was scheduled, nothing was
written to the integration store or `output/`.

---

## 1. What was run

| Item | Value |
|---|---|
| Event | `palu-tsunami` (xBD, 2018 Sulawesi earthquake and tsunami) |
| Archive | `training/` — 113 tile triplets discovered on disk |
| Imagery | WorldView-02, acquisition `2018-10-01T02:26:02Z`, catalog `10300100841CB500`, GSD 2.8247 m |
| Model | `backend/model/model_sdss.h5`, version `xbd-resnet50-unet-6ch`, sha256 `215c4c73…5294bb` |
| Threshold | `CONF_THRESHOLD = 0.2` (unchanged) |
| Input size | `IMG_SIZE = (256, 256)` (unchanged) |
| Inference | `pipeline.inference.predict_mask` — unchanged, no retraining |
| Boundaries | `backend/data/batas_desa/IDN_Final_WGS84.parquet` (EPSG:4326) |
| Command | `run_pilot(..., max_tiles=None)` then `write_artifacts(doc, "scratch/phase2q_pilot")` |
| Wall time | 39.7 s end-to-end (model load included) |
| Inference timestamp | `2026-11-29T12:50:09+00:00` |
| Log | `backend/scratch/phase2q_full.log` |

---

## 2. Results

### 2.1 Input handling

| Quantity | Count |
|---|---|
| Tiles discovered | 113 |
| Tiles processed (inference run) | 111 |
| Tiles quarantined, `no_tile_extent` | 2 (`palu-tsunami_00000049`, `palu-tsunami_00000077`) |
| Grid cells over threshold, all tiles | 11 569 |
| Points attributed to a registered village | 10 913 |
| Points quarantined | 656 |

The two quarantined tiles have **empty annotation files** (`features.lng_lat == []`,
`features.xy == []`) and no geotransform in their metadata. Their ground position is
therefore unknown from the files on disk, so no inference was spent on them and no
coordinate was invented. They are reported as `status: quarantined`, `reason:
no_tile_extent`, not silently dropped.

### 2.2 Quarantine

| Reason | Points |
|---|---|
| `outside_any_village_polygon` | 656 |
| `ambiguous_multiple_villages` | 0 |
| `inside_other_tile_annotation` | 0 |

The 656 unattributable points come from four tiles whose footprints fall outside every
ADM4 polygon in the boundary layer (`palu-tsunami_00000003`, `…07`, `…16`, `…110`);
each of those tiles has **zero** attributed points and all of its predictions
quarantined. The tile mosaic of this event **does not overlap** (0 overlapping tile
pairs, overlap area 0.0000 %), so the double-count guard never fired — consistent with
the archive layout, not with a disabled check.

### 2.3 Per-village prediction points

Measurement: `damage_prediction_points`, unit `prediction_points`, evidence class
`predicted_damage`. Aggregated by `integration.evidence.aggregate_predicted_points`
against the desa registry.

| Aggregate | Value |
|---|---|
| Villages with at least one attributed point | 37 |
| Unique prediction points | 10 913 |
| Duplicate features | 0 |
| Unattributed | 0 |
| Unregistered ADM4 | 0 |

| Desa | Kecamatan | Kabupaten | ADM4 | Points |
|---|---|---|---|---|
| Lere | Palu Barat | Kota Palu | ID7271010011 | 1029 |
| Tondo | Mantikulore | Kota Palu | ID7271031006 | 998 |
| Talise | Mantikulore | Kota Palu | ID7271031001 | 856 |
| Silae | Ulujadi | Kota Palu | ID7271012003 | 804 |
| Petobo | Palu Selatan | Kota Palu | ID7271020005 | 737 |
| Kabonena | Ulujadi | Kota Palu | ID7271012002 | 649 |
| Balaroa | Palu Barat | Kota Palu | ID7271010008 | 638 |
| Donggala Kodi | Ulujadi | Kota Palu | ID7271012001 | 436 |
| Baru | Palu Barat | Kota Palu | ID7271010005 | 407 |
| Pantoloan | Tawaeli | Kota Palu | ID7271041004 | 405 |
| Mamboro Barat | Palu Utara | Kota Palu | ID7271040009 | 377 |
| Mpanau | Sigi Biromaru | Sigi | ID7210120013 | 330 |
| Duyu | Tatanga | Kota Palu | ID7271011001 | 326 |
| Kamonji | Palu Barat | Kota Palu | ID7271010007 | 296 |
| Siranindi | Palu Barat | Kota Palu | ID7271010006 | 273 |
| Watusampu | Ulujadi | Kota Palu | ID7271012006 | 249 |
| Loli Oge | Banawa | Donggala | ID7205080013 | 233 |
| Besusu Tengah | Palu Timur | Kota Palu | ID7271030002 | 220 |
| Panau | Tawaeli | Kota Palu | ID7271041001 | 219 |
| Buluri | Ulujadi | Kota Palu | ID7271012005 | 188 |
| Mamboro | Palu Utara | Kota Palu | ID7271040001 | 157 |
| Layana Indah | Mantikulore | Kota Palu | ID7271031007 | 148 |
| Ujuna | Palu Barat | Kota Palu | ID7271010004 | 135 |
| Besusu Timur | Palu Timur | Kota Palu | ID7271030003 | 131 |
| Besusu Barat | Palu Timur | Kota Palu | ID7271030001 | 128 |
| Tipo | Ulujadi | Kota Palu | ID7271012004 | 107 |
| Loli Saluran | Banawa | Donggala | ID7205080031 | 97 |
| Kayumalue Pajeko | Palu Utara | Kota Palu | ID7271040003 | 76 |
| Taipa | Palu Utara | Kota Palu | ID7271040002 | 55 |
| Jono Oge | Sigi Biromaru | Sigi | ID7210120009 | 54 |
| Langaleso | Dolo | Sigi | ID7210110007 | 38 |
| Sidera | Sigi Biromaru | Sigi | ID7210120008 | 36 |
| Kalukubula | Sigi Biromaru | Sigi | ID7210120012 | 34 |
| Lolu Utara | Palu Timur | Kota Palu | ID7271030004 | 27 |
| Pombewe | Sigi Biromaru | Sigi | ID7210120010 | 13 |
| Talise Valangguni | Mantikulore | Kota Palu | ID7271031008 | 5 |
| Baiya | Tawaeli | Kota Palu | ID7271041003 | 2 |

By kabupaten: Kota Palu 29 villages / 10 078 points, Sigi 6 / 505, Donggala 2 / 330.

These are **counts of 16-px prediction cells**, not damaged buildings and not affected
people. They are not comparable with any building count.

### 2.4 Reference measurement (kept separate)

| Quantity | Value |
|---|---|
| Tiles searched | 113 |
| Tiles with parsed footprints | 111 |
| Footprints in the annotation | 31 394 |
| Footprints `major-damage` / `destroyed` | 5 537 |
| Footprints `un-classified` | 401 |
| `measure_kind` | `verified_damage` (reference only) |

The annotation is the xBD label set — the same dataset the model was trained on. It is
recorded as an independent *reference* measurement, never merged with, and never used
as an input to, `prediction_evidence`.

### 2.5 Comparison measurements (not damage evidence)

| Block | Result |
|---|---|
| `footprint_support` | 4 147 points inside a footprint (497 inside a damaged footprint, 3 650 inside an undamaged one); 6 766 points outside every footprint |
| `reference_comparison` | 184 of 10 913 points within one tile pixel (3.44 × 10⁻⁵ °) of an annotated damaged-footprint centroid; median nearest distance 2.53 × 10⁻⁵ ° |

These are **implementation comparisons**, not accuracy: the prediction unit is a 16-px
cell and the reference unit is a building polygon. The comparison radius is one tile
pixel, derived from the tiles' own footprint extents, so it is a coarse coincidence
test only.

---

## 3. Artefacts

Written to `backend/scratch/phase2q_pilot/` (scratch, not `output/`):

| File | Size | Content |
|---|---|---|
| `points.geojson` | 6.1 MB | 10 913 attributed points, CRS84, full provenance |
| `quarantined_points.geojson` | 401.7 KB | 656 quarantined points with `quarantine_reason` |
| `pilot_report.json` | 85.5 KB | every report block except the raw point arrays |

Nothing was written to the integration store, to `backend/output/`, or to the model
file. No commit was made.

---

## 4. Honest reading of the numbers

- 10 913 prediction cells over 37 villages are a **model output**, not an observed
  impact. They say where the CNN sees damage evidence, with provenance.
- The high point counts in Lere (1029), Tondo (998) and Talise (856) track the dense
  urban cores of Kota Palu, which is where the annotation also concentrates damage; the
  comparison is deliberately not dressed up as agreement.
- Only 4.5 % of points (497/10 913) land inside a damaged footprint even though they are
  inside an annotated footprint in 38 % of cases (4 147/10 913). The model's 16-px grid
  is materially coarser than the building polygons; this is a **calibration gap
  measured, not a detection accuracy**.
- The 656 quarantined points are real outputs the pilot refuses to attribute. They are
  preserved in `quarantined_points.geojson` so the loss is auditable.
