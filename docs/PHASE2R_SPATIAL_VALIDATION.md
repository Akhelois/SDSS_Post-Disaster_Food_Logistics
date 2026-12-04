# Phase 2R — Spatial Validation

Status: **SPATIAL ASSOCIATION VERIFIED** on the `palu-tsunami` event. This is the highest
spatial claim available: every retained prediction point belongs to exactly one registered
ADM4 village, and the assignment is confirmed by an **independent** re-join. It is not
`INDEPENDENT DAMAGE VERIFIED` — the measurement is prediction points, not confirmed damaged
buildings.

---

## 1. What "spatial association verified" means here

A retained point passes only if, on the real boundary layer
(`data/batas_desa/IDN_Final_WGS84.parquet`, `ADM4_PCODE`), point-in-polygon `within`
yields exactly one village, and that village equals the point's stored `ADM4_PCODE`. A
quarantined point passes only if it is genuinely not cleanly attributable (outside every
polygon, or inside more than one).

---

## 2. Two independent checks

### 2.1 Attribution at run time

During `run_pilot`, each chip-affine-mapped point is assigned by `assign_village` against
the registry's STRtree. Unassignable points are quarantined with an explicit reason and are
absent from `points.geojson`.

### 2.2 Independent re-join (`validate_spatial_join`)

After the run, `validate_spatial_join` builds a **fresh** `STRtree` directly over
`boundaries.geometry` — no index or code list carried over from the run — and re-answers
`within` for every retained and quarantined point. It reports:

| Field | Meaning |
|---|---|
| `retained_points` | count of retained prediction points re-checked |
| `exactly_one_village` | retained points falling inside exactly one polygon |
| `stored_code_mismatch` | retained points whose stored `ADM4_PCODE` ≠ independently joined code |
| `retained_outside_any_village` | retained points outside all polygons (should be 0) |
| `retained_ambiguous` | retained points inside >1 polygon (should be 0) |
| `quarantined_points` | count of quarantined points re-checked |
| `quarantined_cleanly_attributable` | quarantined points that a fresh join *could* attribute (should be 0) |
| `consistent` | all of the above at their safe values |

---

## 3. Result (`palu-tsunami`)

From `backend/scratch/phase2r_pilot/pilot_report.json` → `spatial_validation`:

```json
{
  "retained_points": 10284,
  "exactly_one_village": 10284,
  "stored_code_mismatch": 0,
  "retained_outside_any_village": 0,
  "retained_ambiguous": 0,
  "mismatch_examples": [],
  "quarantined_points": 1285,
  "quarantined_cleanly_attributable": 0,
  "consistent": true
}
```

Reading:

- **10284 / 10284** retained points resolve to exactly one village.
- **0** code mismatches between stored attribution and the independent join.
- **0** retained points outside every polygon, **0** ambiguous.
- **0** of the 1285 quarantined points are cleanly attributable by the independent join —
  the quarantine is not hiding a village assignment.

The run-time attribution and the independent re-join agree perfectly.

---

## 4. Geodetic integrity of the mapping

The chip affine is fitted from the label's own paired `xy`↔`lng_lat` vertices, so the
mapping's correctness is measurable per tile:

| Field | Observed (`palu-tsunami`) |
|---|---|
| Vertex pairs per tile (min / max) | 20 / 23052 |
| Affine residual RMS (max over 111 tiles) | 2.31e-09° (~0.26 mm) |

A residual near machine precision means the affine reproduces the dataset's own pixel/geo
pairing exactly; the full 1024×1024 chip is georeferenced, not just the building envelope.
Per-tile values are in `per_tile[*].geotransform_residual_deg` and
`per_tile[*].geotransform_vertex_pairs`.

---

## 5. Why 2Q differed (sanity cross-check)

In 2Q the same event yielded 10913 / 37-village attribution with 656 quarantined. The
independent join in 2R is consistent at 10284 / 28 villages with 1285 quarantined. The
~300 m median coordinate shift (`PHASE2R_PHASE2Q_COMPARISON.md` §4) is the envelope error
2R removes; the 2R figures are the geographically correct ones.

---

## 6. Upper bound of this evidence

This verifies **where** each predicted point is and **which village** contains it. It does
**not** verify that damage occurred there. That requires an independent damage source
(BPBD/BNPB record, photo interpretation) — see `PHASE2R_NEXT_STEPS.md`.
