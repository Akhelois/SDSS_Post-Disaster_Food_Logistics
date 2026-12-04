# Phase 2R — Next Steps

This note records what Phase 2R may and may not claim, and what the next phase would need to
add to raise the ceiling. Written before any target is promised, so it is not retrofitted to
what happened to be achievable.

---

## 1. Status ladder (verbatim vocabulary)

| Status | Meaning |
|---|---|
| `CODE IMPLEMENTED` | Code exists and is importable; no runtime evidence yet. |
| `OFFLINE TESTED` | Exercised by tests on synthetic fixtures; no real data. |
| `REAL DATA PROCESSED` | Executed over a genuine event archive on disk; counts are real. |
| `SPATIAL ASSOCIATION VERIFIED` | Each retained point assigned to a registered ADM4 village by point-in-polygon on the real boundary layer, with quarantine counted and independently re-joined. |
| `INDEPENDENT DAMAGE VERIFIED` | Field or photo-interpreted damage confirming the predicted buildings. |
| `PRODUCTION ACTIVATED` | Wired into a scheduled, monitored production path writing to the production store. |

---

## 2. Ceiling reached by Phase 2R

The `palu-tsunami` run reaches **CODE IMPLEMENTED / OFFLINE TESTED / REAL DATA PROCESSED /
SPATIAL ASSOCIATION VERIFIED**. It may **not** reach:

- `INDEPENDENT DAMAGE VERIFIED` — the xBD annotation is a reference from the same dataset
  family that trained the model, and the unit is a 16-px cell, not a building.
- `PRODUCTION ACTIVATED` — the pilot is not scheduled, not monitored, and writes nothing to
  the integration store or `output/`.

Georeferencing is now geodetically sound (affine residual ≤ 2.3e-09° across 111 tiles), so
the remaining gap to a higher status is **evidence of damage**, not **place of prediction**.

---

## 3. What would raise the ceiling

| Status | What it needs |
|---|---|
| `INDEPENDENT DAMAGE VERIFIED` | A damage layer from a source independent of xBD training — a BPBD/BNPB post-event building-damage record, or photo-interpreted polygons over the same event — matched to the predicted points and reported with its own provenance. Until then, verification stays `null`. |
| `PRODUCTION ACTIVATED` | A scheduled job running the pilot over a monitored event feed, writing to the production store with the same per-point provenance, and alarming on provenance or geotransform gaps. Requires an explicit activation decision. |

---

## 4. Known gaps and follow-ups

1. **Two tiles have no chip geotransform** (`palu-tsunami_00000049`, `…077`), quarantined
   with `no_chip_geotransform`. If a future label revision supplies paired vertices, they
   can be recovered; until then they are correctly excluded, not assumed.
2. **1285 points fall outside every ADM4 polygon** — open water or area beyond the current
   boundary layer. This is evidence-honest quarantine, not lost data. If a denser ADM4 layer
   or a land mask becomes available, the figure can be re-examined; the pilot will not
   invent a nearest village.
3. **Footprint support drops vs 2Q** (2476 vs 4147 inside footprints) purely because
   corrected coordinates spread points across the true chip. The figure stays a
   comparison-only measurement; it is not a detection-accuracy claim.
4. **Single event.** Generalization is untested for other xBD events; only `palu-tsunami`
   has been reprocessed under 2R.

---

## 5. Non-goals (unchanged)

No download, external API, scheduler, training, weight/threshold/preprocessing change,
integration-store write, `output/` write, or Git commit is part of this phase or its
follow-ups unless explicitly activated above.
