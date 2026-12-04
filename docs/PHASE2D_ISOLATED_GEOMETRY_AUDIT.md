# Phase 2D — Isolated Desa Geometry Audit

**Scope:** every desa that the Phase 2C `/v3/batch` planner isolates must be acquirable through the `/v3/population` adapter, or Phase 2D cannot claim national coverage.
**Method:** offline only. `boundary.load_features` → `planner.plan_batches` → `population.examine` → `population.plan_part_chunks`. No HTTP request was issued; no store was written.

Boundary source: `backend/data/batas_desa/IDN_Final_WGS84.parquet`, `validOn = 2020-04-01`, 81,912 desa.

## Plan scale (release `R2025A_100m`, year 2025)

| Quantity | Value |
|---|---|
| Boundary features | 81,912 |
| `/batch` requests (`plan.batches`) | 489 |
| Features carried by `/batch` | 81,911 |
| Isolated desa (`plan.isolated`) | 1 |
| `/population` fallbacks (`plan.fallbacks`) | 1 |
| Sum of `pixel_cost` over batch requests | 64,574,626,182 |
| Largest estimated `/batch` body | 1,264,960 bytes |

`isolated == fallbacks` holds exactly: `{i.adm4 for i in plan.isolated} == {c for b in plan.fallbacks for c in b.adm4_codes}`.

## Isolated desa

| ADM4_PCODE | Province | Area (km²) | Geometry | Vertices | Parts | Part overlap (m²) | Chunkable | Chunks | Fallback ID | Fallback body (est.) |
|---|---|---|---|---|---|---|---|---|---|---|
| ID6403120001 (Sepatin, Kutai Kartanegara) | ID64 Kalimantan Timur | 311.5 | MultiPolygon | 68,824 | 28 | 0.0 | yes | 2 | `wpop-pop-22af5df7c8eee2af1bae` | 1,652,416 B |

Isolation reason recorded by the planner: `68824 vertices exceeds the 50000 limit`.

## Findings

1. **Exactly one desa in the whole national boundary is affected.** Phase 2D's fallback path is therefore a one-desa path in practice, but it is general: any future boundary release that adds an over-cap desa routes through the same code with no change.
2. **The geometry is genuinely disjoint.** `examine` computed the pairwise intersection area of all 28 parts from the stored geometry: `0.0 m²`. This is the precondition for summing per-chunk `/population` totals exactly; the adapter refuses to combine without it (`DisjointnessError`), and `examine` proves it rather than assuming it.
3. **It is chunkable, not simplifiable.** No single part exceeds 50,000 vertices, so `plan_part_chunks` packs the 28 parts (in stored order) into 2 chunks under the cap. Boundary simplification is never an option here: it would change area and therefore the modelled count.
4. **No part-count limit pressure.** 28 parts against `MAX_PARTS = 1_000`.
5. **Geometry is valid.** `geom.is_valid` is `True`, and `load_features` already rejects invalid/empty geometry, so the fallback never receives a boundary the adapter would refuse.

## Chunk plan

| Chunk | Contained parts | Sum of vertices |
|---|---|---|
| 1 | leading parts in stored order until the next part would cross 50,000 | ≤ 50,000 |
| 2 | remaining parts | ≤ 50,000 |

Exact per-chunk vertex split is deterministic from the stored part order (`plan_part_chunks` places each part whole, in order, and never reorders). Two requests → two `total_population` values summed to the desa total.

## Consequence for coverage

Because the fallback covers the only isolated desa and is planned for the same years as the batch path, `ingest.assert_exact_coverage` over `plan.batch_ids()` can succeed nationally: 81,911 features via `/batch` + 1 feature via `/population` = 81,912. Any other desa that failed to appear in either path is a hard refusal (`_unaccounted_isolated`), never a silent gap.

## Reproduction

```bash
cd backend && python - <<'PY'
from integration.worldpop.boundary import DEFAULT_BOUNDARY, load_features, geometry_object
from integration.worldpop.planner import plan_batches
from integration.worldpop import population
import shapely.wkb as W

facts = load_features(DEFAULT_BOUNDARY)
by = {f.adm4: f for f in facts}
plan = plan_batches(facts, release="R2025A_100m", years=[2025])
for iso in plan.isolated:
    geo = geometry_object(W.loads(by[iso.adm4].blob))
    ev = population.examine(iso.adm4, geo, by[iso.adm4].geometry_sha256)
    chunks = population.plan_part_chunks(geo) if ev.vertex_count > population.MAX_VERTICES else []
    print(iso.adm4, ev.vertex_count, ev.part_count, ev.overlap_area, len(chunks))
PY
```

Expected: `ID6403120001 68824 28 0.0 2`.
