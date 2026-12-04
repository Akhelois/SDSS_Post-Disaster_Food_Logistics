# Phase 2Q — Spatial Evidence and Its Limitations

Status: **SPATIAL ASSOCIATION VERIFIED** for the pilot output. The settlement/building
*extent* per tile is **partially unverifiable** — see §6. This is evidence about what the
pilot computed and checked, not a claim that the model detects damage.

---

## 1. What "spatial association" means here

For every retained prediction point the pilot asserts exactly one thing: **which
registered ADM4 village polygon contains it**. That is verified in two independent ways
below. Nothing in this document asserts that the point marks a real damaged building.

---

## 2. Georeferencing chain

```mermaid
flowchart TD
  A["xBD tile label<br/>post_disaster.json"] --> B["features.lng_lat WKT<br/>(building footprints)"]
  B --> C{"footprints parse?"}
  C -- yes --> D["tile_bbox = tile's own<br/>footprint envelope"]
  C -- no --> E["metadata.geotransform"]
  E -- absent --> Q["tile quarantined<br/>no_tile_extent"]
  D --> F["predict_mask<br/>(existing model path)"]
  E --> F
  F --> G["mask → 16-px cell centres<br/>→ pixel (x, y)"]
  G --> H["pixel_to_lonlat<br/>within the tile's own extent"]
  H --> I["STRtree query over ADM4 polygons<br/>predicate = within"]
  I --> J{"containing polygons"}
  J -- "1" --> K["attributed point"]
  J -- "0" --> L["outside_any_village_polygon"]
  J -- ">1" --> M["ambiguous_multiple_villages"]
  K --> N{"inside footprint of<br/>a DIFFERENT tile?"}
  N -- yes --> O["inside_other_tile_annotation"]
  N -- no --> P["published prediction point"]
```

The affine frame is per tile. A global bounding box is never substituted; xBD chips are
north-up, so pixel (0,0) is the north-west corner of the tile's own extent.

---

## 3. Verification 1 — pilot internal reasons

From `scratch/phase2q_pilot/pilot_report.json`:

| Check | Result |
|---|---|
| Points emitted | 10 913 |
| Points with a registered `ADM4_PCODE` | 10 913 (100 %) |
| `unattributed` (no ADM4) | 0 |
| `unregistered` (ADM4 not in registry) | 0 |
| `duplicate_features` | 0 |
| Quarantined points | 656, all `outside_any_village_polygon` |

Every published point has exactly one village code and no village code came from a
fallback.

---

## 4. Verification 2 — independent re-join

Independent of the pilot's own index, the written GeoJSON was re-joined to the raw
boundary layer with `geopandas.sjoin(points, boundaries, predicate="within")`:

```
points 10913 crs EPSG:4326
joined 10913 unmatched 0
exactly-one village 10913
mismatches 0
quarantined 656  {'outside_any_village_polygon': 656}
quarantined inside any village polygon: 0
```

| Claim | Independent result |
|---|---|
| Every point lies inside an ADM4 polygon | 10 913/10 913, 0 unmatched |
| Every point lies inside **exactly one** polygon | 10 913/10 913 |
| Stored `ADM4_PCODE` equals the polygon's `ADM4_PCODE` | 0 mismatches |
| Quarantined points lie outside every polygon | 0 of 656 inside a polygon |

This is the basis for **SPATIAL ASSOCIATION VERIFIED**: a second, independent
point-in-polygon pass reproduces the pilot's assignment exactly.

---

## 5. Overlapping-tile guard

xBD chips can overlap. The pilot quarantines a point that falls inside an annotation
footprint belonging to a **different** tile, so the same ground cannot be counted twice.

Measured on this event: the 111 tiles' footprint envelopes share **0.0000 %** area and
**0** tile pairs overlap. Hence `inside_other_tile_annotation = 0`: the guard is live but
correctly never fires. In an archive with overlap it would.

---

## 6. Settlement / building extent: the honest limitation

The pilot derives each tile's geographic extent from **its own annotation footprints**
(`tile_bbox`), not from the chip's 1024×1024 pixel extent. For a sparsely built-up tile
the footprint envelope is much smaller than the chip, so the affine scale is compressed:
features are placed inside the built-up cluster, and predictions on bare ground at the
chip edges can fall outside the derived footprint envelope and be discarded as
`outside_any_village_polygon`.

Measured: median tile longitude span 0.004398°. **38 of 111** processed tiles have a
footprint envelope under 80 % of that median; the four tiles that contributed 100 % of
the 656 quarantined points are among the most compressed (spans 10–15 % of median
because their chip content sits in one small cluster). This is consistent with the
georeferencing choice, and it is **not** a village-boundary problem.

Consequence: **settlement/buildings cannot be claimed as verified present/absent from
this pilot** — the extent proxy is the footprint envelope. A chip-level geotransform or
a full-chip corner coordinate would remove this limitation; only the two empty tiles
(`…49`, `…77`) lack any coordinate at all. That is the single defect a follow-up must
close (§ `PHASE2Q_NEXT_STEPS.md` §4 c.1).

---

## 7. What is verified vs. not

| Statement | Status |
|---|---|
| CNN ran on 111 genuine xBD tiles with unchanged weights/threshold | REAL DATA PROCESSED |
| Every published point is inside exactly one registered ADM4 polygon | SPATIAL ASSOCIATION VERIFIED |
| Every point carries event/tile/imagery/model/threshold/timestamp provenance | CODE IMPLEMENTED + OFFLINE TESTED |
| The prediction count is `damage_prediction_points`, never a building count | CODE IMPLEMENTED + OFFLINE TESTED |
| Predicted damage corresponds to independently observed damage | NOT established (xBD is the training source, not independent) |
| Settlement/building presence is verified per tile | NOT established (footprint envelope approximates the chip) |
