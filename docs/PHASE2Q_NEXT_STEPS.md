# Phase 2Q — Evidence Ceiling and Next Steps

This note records what Phase 2Q may and may not claim, and what the next phase would
need to add to raise the ceiling. It is written before any target is promised, so the
target list is not retrofitted to what happened to be achievable.

---

## 1. Status ladder (verbatim vocabulary)

| Status | Meaning |
|---|---|
| `CODE IMPLEMENTED` | Code exists and is importable; no runtime evidence yet. |
| `OFFLINE TESTED` | Exercised by tests on synthetic fixtures; no real data. |
| `REAL DATA PROCESSED` | Executed over a genuine event archive on disk; counts are real. |
| `SPATIAL ASSOCIATION VERIFIED` | Each retained point was assigned to a registered ADM4 village by point-in-polygon on the real boundary layer, with quarantine counted. |
| `INDEPENDENT DAMAGE VERIFIED` | Field or photo-interpreted damage confirming the predicted buildings. |
| `PRODUCTION ACTIVATED` | Wired into a scheduled, monitored production path writing to the production store. |

---

## 2. Ceiling of the current evidence

The pilot produces **prediction points**, not verified damaged buildings. Even after a
successful real-archive run and a verified spatial association, the highest status the
pilot may reach is:

- `CODE IMPLEMENTED`
- `OFFLINE TESTED`
- `REAL DATA PROCESSED` (if the run completes over genuine tiles)
- `SPATIAL ASSOCIATION VERIFIED` (if every retained point has a registered ADM4 village)

It may **not** reach `INDEPENDENT DAMAGE VERIFIED`: the xBD annotation is a reference
measurement produced by the same dataset that trained the model, not an independent
field observation, and the model's unit (16-px cell) is not a building.

It may **not** reach `PRODUCTION ACTIVATED`: the pilot is not scheduled, not monitored,
and deliberately writes nothing to the integration store or `output/`.

---

## 3. What would raise the ceiling

| Status | What it needs |
|---|---|
| `INDEPENDENT DAMAGE VERIFIED` | A damage layer from a source independent of xBD training — e.g. a BPBD/BNPB post-event building-damage record or photo-interpreted polygons over the same event — matched to the predicted points and reported with its own provenance. Until then, missing verification stays `null`. |
| `PRODUCTION ACTIVATED` | A scheduled job that runs the pilot over a monitored event feed, writes to the production store with the same provenance, and alarms on provenance gaps. Requires an explicit activation decision. |

---

## 4. Honest gaps in the pilot itself

1. **Pixel→lon/lat uses the footprint envelope, not the label geotransform, whenever
   footprints exist.** Measured on `palu-tsunami`: 38 of 111 processed tiles have a
   footprint envelope under 80 % of the median tile span (0.004398°), and the four
   tiles contributing all 656 quarantined points include spans as low as 10–15 % of
   median because their chip content is one small cluster. Consequence: predictions on
   bare ground near the chip edge are discarded as `outside_any_village_polygon`, and
   settlement/building presence cannot be claimed per tile. Fix: take the chip's corner
   coordinates from the xBD imagery metadata (or a full-chip geotransform) as the
   affine frame, keeping the footprint envelope only for `footprint_support`. The two
   tiles with no coordinates at all (`palu-tsunami_00000049`, `…77`, empty `features`)
   stay quarantined regardless.
2. **The overlapping-tile guard compares points against other tiles' *building*
   footprints only.** Ground overlap with no buildings in the overlap band is not
   detected; such a point can be attributed twice (counted once per tile because the
   key includes `tile_id`). Measured on `palu-tsunami`: tile envelopes share 0.0000 %
   area and 0 pairs overlap, so the guard's blind spot was never exercised here.
3. **`mask_to_tile_points` re-derives the grid branch** because
   `pipeline.inference.mask_to_points` discards the tile pixel. If that grid rule
   changes, the pilot must be updated in lock-step; this is a duplicate of one small
   rule, deliberately, to keep provenance.
4. **Village assignment depends on `IDN_Final_WGS84.parquet`.** A point in a village
   absent from the registry is quarantined as unregistered by the 2P aggregator, not
   silently attributed. Measured on `palu-tsunami`: 0 unregistered.

---

## 5. Candidate next phase (not started)

1. Acquire an **independent** damage record for one event (not xBD) and load it via the
   Phase 2P `VerifiedDamageLedger`; report `INDEPENDENT DAMAGE VERIFIED` only if it
   covers the predicted villages.
2. Add a **calibration** report comparing prediction-point density against the reference
   footprint density per village — reported as a comparison, never as accuracy.
3. Only then consider a scheduled path; that is the gate to `PRODUCTION ACTIVATED`.
