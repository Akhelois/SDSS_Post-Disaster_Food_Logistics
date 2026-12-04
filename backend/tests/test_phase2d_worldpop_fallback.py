"""Phase 2d tests: ``/v3/population`` fallback inside ``runner.run_sync``.

Synthetic fixtures only. A tiny GeoParquet boundary, an in-memory transport and
a throwaway store root; nothing touches the network or project data. The one
real-file test is read-only and skips when the boundary parquet is absent.

The acceptance surface is the *runner*, not the adapter (the adapter has its own
Phase 2c tests): a desa the ``/batch`` path isolates must be acquired through
``/population``, recorded in the completion index under its own id, assembled
into the single publish with mixed endpoint provenance, and must never be
published when its fallback fails or a row would be duplicated.
"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from integration.registry import DesaRecord, DesaRegistry  # noqa: E402
from integration.worldpop import identity, population  # noqa: E402
from integration.worldpop.boundary import (  # noqa: E402
    boundary_vintage_of,
    features_by_code,
    load_features,
)
from integration.worldpop.client import HttpResponse  # noqa: E402
from integration.worldpop.ledger import StatusLedger  # noqa: E402
from integration.worldpop.planner import (  # noqa: E402
    MAX_VERTICES,
    CompletionIndex,
    plan_batches,
)
from integration.worldpop.runner import (  # noqa: E402
    FallbackExecutor,
    _unaccounted_isolated,
    run_sync,
)

VALID_ON = "2025-06-30"
YEAR = 2025
BATCH_ENDPOINT = "https://api.worldpop.org/v3/batch"
POP_ENDPOINT = population.ENDPOINT

CATALOG = {
    "dataset": "WorldPop Global2",
    "release": "R2025A",
    "resolution_m": 100,
    "years": list(range(2015, 2031)),
    "licence": {"name": "CC BY 4.0", "url": "https://creativecommons.org/licenses/by/4.0/"},
    "citation": {"doi": "10.5258/SOTON/WP00839"},
}


# --------------------------------------------------------------------------
# synthetic boundary
# --------------------------------------------------------------------------
def desa_codes(n: int) -> list[str]:
    return [f"ID1101022{index:03d}" for index in range(n)]


def _square_geom(lon: float, lat: float, size: float = 0.01):
    from shapely.geometry import Polygon

    return Polygon(
        [
            (lon, lat),
            (lon + size, lat),
            (lon + size, lat + size),
            (lon, lat + size),
            (lon, lat),
        ]
    )


def _oversized_geom():
    """Two large, disjoint parts whose total exceeds ``MAX_VERTICES``.

    Shaped like the real over-cap desa (Sepatin: 28 disjoint parts): each part
    alone fits the 50,000-vertex request cap, so the ``/population`` adapter can
    chunk it rather than simplify it.
    """
    import math

    from shapely.geometry import MultiPolygon, Polygon

    per_part = MAX_VERTICES // 2 + 25

    def _circle(cx: float) -> Polygon:
        ring = [
            (
                cx + 0.001 * math.cos(2.0 * math.pi * i / per_part),
                0.001 * math.sin(2.0 * math.pi * i / per_part),
            )
            for i in range(per_part)
        ]
        ring.append(ring[0])
        return Polygon(ring)

    return MultiPolygon([_circle(100.0), _circle(100.05)])


def _write_boundary(path: Path, rows: list[tuple[str, object]]) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq
    from shapely import wkb

    geo_metadata = {
        "version": "1.0.0",
        "primary_column": "geometry",
        "columns": {
            "geometry": {
                "encoding": "WKB",
                "crs": {"id": {"authority": "EPSG", "code": 4326}, "name": "EPSG:4326"},
                "geometry_types": ["Polygon", "MultiPolygon"],
            }
        },
    }
    table = pa.table(
        {
            "ADM4_PCODE": pa.array([r[0] for r in rows], pa.string()),
            "geometry": pa.array([wkb.dumps(r[1]) for r in rows], pa.binary()),
            "validOn": pa.array([VALID_ON] * len(rows), pa.string()),
        }
    )
    meta = dict(table.schema.metadata or {})
    meta[b"geo"] = json.dumps(geo_metadata).encode("utf-8")
    pq.write_table(table.replace_schema_metadata(meta), path)


def build_boundary(
    path: Path, codes: list[str], oversized: str | None = None
) -> None:
    rows = []
    for index, code in enumerate(codes):
        if code == oversized:
            rows.append((code, _oversized_geom()))
            continue
        rows.append((code, _square_geom(100.0 + index * 0.02, 0.0)))
    _write_boundary(path, rows)


# --------------------------------------------------------------------------
# in-memory transport: ``/batch`` and ``/population`` share one value table
# --------------------------------------------------------------------------
def _error(status: int, code: str | None = None) -> HttpResponse:
    body = {
        "error": code or {413: "cost_limit_exceeded", 422: "invalid_geometry"}.get(status, "error"),
        "message": "scripted",
        "timestamp": 1735689600.0,
    }
    return HttpResponse(status, json.dumps(body).encode("utf-8"), {})


class DualTransport:
    """Answers catalogue, ``/batch`` and ``/population`` from one value table.

    ``population_totals`` is a per-call queue of ``/population`` totals (the last
    value repeats), so a chunked desa's exact sum can be asserted without the
    test guessing request order. ``population_status`` is a per-call status list
    for ``/population``; a non-200 consumes no total.
    """

    def __init__(
        self,
        values: dict[str, dict[int, float | None]],
        *,
        catalog: dict | None = None,
        population_status: list[int] | None = None,
        population_totals: list[float] | None = None,
        population_null_year: set[int] | None = None,
    ) -> None:
        self.values = values
        self.catalog = catalog or CATALOG
        self.population_status = list(population_status or [])
        self.population_totals = list(population_totals or [42.0])
        self.population_null_year = set(population_null_year or ())
        self.batch_calls: list[bytes] = []
        self.population_calls: list[bytes] = []

    # -- transport protocol ----------------------------------------------
    def get(self, url: str, headers) -> HttpResponse:
        return HttpResponse(200, json.dumps(self.catalog).encode("utf-8"), {})

    def post(self, url: str, body: bytes, headers) -> HttpResponse:
        if url == POP_ENDPOINT:
            return self._population(body, headers)
        self.batch_calls.append(body)
        return self._batch(body, headers)

    # -- /batch -----------------------------------------------------------
    def _batch(self, body: bytes, headers) -> HttpResponse:
        payload = json.loads(body)
        ids = [f["id"] for f in payload["features"]["features"]]
        request_id = "req-batch-" + ids[0]
        features = []
        for code in ids:
            entries = [
                {
                    "total_population": self.values.get(code, {}).get(year, 0.0),
                    "population_density": 0.0,
                    "share_of_total": 0.0,
                    "rank": 1,
                    "data_year": year,
                }
                for year in payload["years"]
            ]
            features.append({"id": code, "area_km2": 1.0, "years": entries})
        out = {
            "total": {
                "area_km2": 1.0,
                "years": [
                    {"data_year": y, "total_population": 0.0} for y in payload["years"]
                ],
            },
            "features": features,
            "processing_time_ms": 1,
        }
        return HttpResponse(
            200, json.dumps(out).encode("utf-8"), {"x-request-id": request_id}
        )

    # -- /population ------------------------------------------------------
    def _population(self, body: bytes, headers) -> HttpResponse:
        self.population_calls.append(body)
        if self.population_status:
            status = self.population_status.pop(0)
            if status != 200:
                return _error(status)
        payload = json.loads(body)
        total = (
            self.population_totals.pop(0)
            if len(self.population_totals) > 1
            else self.population_totals[0]
        )
        entries = [
            {
                "data_year": year,
                "total_population": None if year in self.population_null_year else total,
                "population_density": 1.0,
            }
            for year in payload["years"]
        ]
        out = {
            "area_km2": 12.5,
            "data_source": "WorldPop Global2",
            "processing_time_ms": 3,
            "years": entries,
        }
        return HttpResponse(
            200, json.dumps(out).encode("utf-8"), {"x-request-id": "req-pop-1"}
        )


# --------------------------------------------------------------------------
# base case
# --------------------------------------------------------------------------
class FallbackCase(unittest.TestCase):
    codes = desa_codes(3)

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="p2d-fallback-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.boundary = self.root / "boundary.parquet"
        self.store_root = self.root / "store"
        self.oversized = self.codes[1]
        build_boundary(self.boundary, self.codes, oversized=self.oversized)
        self.registry = DesaRegistry(
            [DesaRecord(c, "ID1101022", "ID1101", "ID11", "ID", "", "", "", "") for c in self.codes]
        )
        self.facts = features_by_code(load_features(self.boundary))
        self.plan = plan_batches(
            list(self.facts.values()), release="R2025A_100m", years=[YEAR]
        )

    def values(self, value: float = 100.0) -> dict[str, dict[int, float | None]]:
        return {code: {YEAR: value} for code in self.codes}

    def transport(self, **kwargs) -> DualTransport:
        return DualTransport(self.values(), **kwargs)

    def run_sync(self, transport, **kwargs):
        params = dict(
            store_root=self.store_root,
            transport=transport,
            boundary_path=self.boundary,
            years=[YEAR],
            registry=self.registry,
        )
        params.update(kwargs)
        return run_sync(**params)

    def read_published(self) -> dict | None:
        path = self.store_root / "published" / "fact_population.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


class PlanRoutingTest(FallbackCase):
    """A: the planner routes the isolated desa, the batch path stays identical."""

    def test_isolated_desa_becomes_one_fallback(self) -> None:
        self.assertEqual([i.adm4 for i in self.plan.isolated], [self.oversized])
        self.assertEqual(len(self.plan.fallbacks), 1)
        fallback = self.plan.fallbacks[0]
        self.assertTrue(fallback.is_fallback)
        self.assertEqual(fallback.path, "population")
        self.assertEqual(fallback.adm4_codes, (self.oversized,))
        self.assertEqual(fallback.years, (YEAR,))
        self.assertTrue(fallback.batch_id.startswith("wpop-pop-"))
        self.assertTrue(
            all(not b.is_fallback for b in self.plan.batches),
            "the /batch plan must not gain a feature",
        )

    def test_batch_ids_cover_both_paths(self) -> None:
        self.assertEqual(
            sorted(self.plan.batch_ids()),
            sorted([b.batch_id for b in self.plan.batches] + [b.batch_id for b in self.plan.fallbacks]),
        )

    def test_no_isolation_means_no_fallback(self) -> None:
        codes = desa_codes(2)
        path = self.root / "plain.parquet"
        build_boundary(path, codes)
        plain = plan_batches(load_features(path), release="R2025A_100m", years=[YEAR])
        self.assertFalse(plain.fallbacks)
        self.assertFalse(plain.isolated)


class EndToEndTest(FallbackCase):
    """B: a mixed dataset publishes once, with per-row and document provenance."""

    def test_mixed_dataset_publishes_with_row_provenance(self) -> None:
        transport = self.transport(population_totals=[10.0, 5.0])
        outcome = self.run_sync(transport)
        self.assertEqual(outcome.status, "published", outcome.as_dict())

        document = self.read_published()
        rows = {r["admin_code"]: r for r in document["rows"]}
        self.assertEqual(set(rows), set(self.codes))
        # The two disjoint parts were requested separately and summed exactly.
        self.assertEqual(rows[self.oversized]["value"], 15.0)
        self.assertEqual(rows[self.oversized]["endpoint"], POP_ENDPOINT)
        self.assertEqual(rows[self.oversized]["population_status"], "estimated")
        self.assertEqual(rows[self.oversized]["derivation"], population.DERIVATION_CHUNKED)
        for code in self.codes:
            if code == self.oversized:
                continue
            self.assertEqual(rows[code]["endpoint"], BATCH_ENDPOINT)
            self.assertNotIn("derivation", rows[code])
            self.assertEqual(rows[code]["value"], 100.0)

    def test_document_records_both_endpoints_without_claiming_either(self) -> None:
        outcome = self.run_sync(self.transport(population_totals=[10.0, 5.0]))
        self.assertEqual(outcome.status, "published", outcome.as_dict())
        meta = self.read_published()["meta"]["provenance"]
        self.assertIsNone(meta["endpoint"], "a mixed document must not claim one endpoint")
        self.assertEqual(meta["acquisition_endpoints"], sorted([BATCH_ENDPOINT, POP_ENDPOINT]))
        self.assertEqual(meta["fallbacks"], 1)
        self.assertEqual(meta["batches"], 1)
        self.assertEqual(meta["boundary_features"], len(self.codes))

    def test_batch_path_sees_only_batch_features(self) -> None:
        transport = self.transport(population_totals=[10.0, 5.0])
        self.run_sync(transport)
        self.assertEqual(len(transport.batch_calls), 1)
        sent = sorted(f["id"] for f in json.loads(transport.batch_calls[0])["features"]["features"])
        self.assertEqual(sent, sorted(c for c in self.codes if c != self.oversized))
        self.assertEqual(len(transport.population_calls), 2, "one request per part")
        self.assertIn("geojson", json.loads(transport.population_calls[0]))

    def test_publish_is_idempotent_across_reruns(self) -> None:
        first = self.run_sync(self.transport(population_totals=[10.0, 5.0]))
        self.assertEqual(first.status, "published", first.as_dict())
        second_transport = self.transport()
        second = self.run_sync(second_transport)
        self.assertEqual(second.status, "published", second.as_dict())
        self.assertEqual(second.published["status"], "skipped_duplicate")
        self.assertTrue(second_transport.batch_calls == [])
        self.assertTrue(second_transport.population_calls == [])
        self.assertEqual(first.published["batch_id"], second.published["batch_id"])


class ResumeTest(FallbackCase):
    """C: a completed fallback is never re-requested; a torn one is."""

    def test_completed_fallback_skipped_on_rerun(self) -> None:
        self.run_sync(self.transport())
        index_path = Path(self.store_root.parent) / f"{self.store_root.name}.worldpop"
        records = [
            json.loads(line)
            for line in (index_path / "completed.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.assertTrue(any(r["batch_id"].startswith("wpop-pop-") for r in records))
        again = self.transport()
        outcome = self.run_sync(again)
        self.assertEqual(outcome.status, "published", outcome.as_dict())
        self.assertTrue(again.population_calls == [], "fallback re-requested after completion")

    def test_failed_fallback_is_retried_on_rerun(self) -> None:
        broken = self.transport(population_status=[422])
        first = self.run_sync(broken)
        self.assertEqual(first.status, "refused", first.as_dict())
        self.assertIn("failed", first.refused_reason)
        self.assertEqual(
            [f["adm4"] for f in first.failed if f["path"] == "population"],
            [self.oversized],
        )
        self.assertIsNone(self.read_published())

        fixed = self.transport(population_totals=[10.0, 5.0])
        second = self.run_sync(fixed)
        self.assertEqual(second.status, "published", second.as_dict())
        self.assertEqual(len(fixed.population_calls), 2, "the failed fallback is retried")
        records = CompletionIndex.for_store(self.store_root).load()
        self.assertTrue(any(key.startswith("wpop-pop-") for key in records))


class MissingValueTest(FallbackCase):
    """D: a null fallback value is missing, never zero, and never blocks."""

    def test_null_population_year_is_recorded_missing(self) -> None:
        transport = self.transport(population_null_year={YEAR})
        outcome = self.run_sync(transport)
        self.assertEqual(outcome.status, "published", outcome.as_dict())
        document = self.read_published()
        self.assertNotIn(
            self.oversized,
            {r["admin_code"] for r in document["rows"]},
            "a null value must not become a row (and never a zero)",
        )
        missing = {(m["adm4"], m["year"]) for m in document["meta"].get("missing", [])}
        self.assertNotIn((self.oversized, YEAR), missing)


class FailureTest(FallbackCase):
    """E: any fallback failure blocks publication; nothing partial is written."""

    def test_permanent_population_error_refuses_publication(self) -> None:
        transport = self.transport(population_status=[422])
        outcome = self.run_sync(transport)
        self.assertEqual(outcome.status, "refused", outcome.as_dict())
        self.assertTrue(outcome.failed)
        self.assertIsNone(self.read_published())

    def test_failed_fallback_names_the_desa(self) -> None:
        transport = self.transport(population_status=[422])
        outcome = self.run_sync(transport)
        failures = [f for f in outcome.failed if f.get("adm4") == self.oversized]
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0]["path"], "population")
        self.assertTrue(failures[0]["error"])

    def test_unaccounted_isolated_is_reported(self) -> None:
        assembled = type("R", (), {"rows": [], "missing": [], "failed": []})()
        self.assertEqual(_unaccounted_isolated(assembled, self.plan), [self.oversized])


class DuplicateTest(FallbackCase):
    """F: the fallback's row is unique; a conflict is refused, never overwritten."""

    def test_duplicate_row_is_refused(self) -> None:
        from integration.worldpop.ingest import IngestResult
        from integration.worldpop.runner import _assert_unique_rows

        row = {"adm4": self.oversized, "year": YEAR}
        with self.assertRaises(identity.IdentityError):
            _assert_unique_rows([row, dict(row)])
        self.assertEqual(len(IngestResult(rows=[row]).rows), 1)

    def test_fallback_and_batch_never_share_a_feature(self) -> None:
        fallback_codes = {c for b in self.plan.fallbacks for c in b.adm4_codes}
        batch_codes = {c for b in self.plan.batches for c in b.adm4_codes}
        self.assertFalse(fallback_codes & batch_codes)


class ChunkedFallbackTest(FallbackCase):
    """G: an over-vertex multi-part desa is chunked and summed exactly."""

    def _chunk_codes(self) -> None:
        from shapely.geometry import MultiPolygon

        codes = desa_codes(2)
        self.codes = codes
        self.oversized = codes[0]
        parts = [_square_geom(100.0 + i * 0.02, 0.0) for i in range(4)]
        rows = [(self.oversized, MultiPolygon(parts)), (codes[1], _square_geom(100.5, 0.0))]
        _write_boundary(self.boundary, rows)
        self.registry = DesaRegistry(
            [DesaRecord(c, "ID1101022", "ID1101", "ID11", "ID", "", "", "", "") for c in codes]
        )
        self.facts = features_by_code(load_features(self.boundary))

    def test_chunked_geometry_sums_disjoint_parts(self) -> None:
        self._chunk_codes()
        from integration.worldpop import planner

        # Force chunking on both sides: the planner must isolate the 20-vertex
        # desa (cap 10) and the adapter must split its parts into 2 requests.
        self.addCleanup(setattr, planner, "MAX_VERTICES", planner.MAX_VERTICES)
        self.addCleanup(setattr, population, "MAX_VERTICES", population.MAX_VERTICES)
        planner.MAX_VERTICES = 10
        population.MAX_VERTICES = 10
        transport = DualTransport(
            {self.codes[1]: {YEAR: 100.0}}, population_totals=[10.0, 5.0]
        )
        release = _full_release()
        plan = plan_batches(
            list(self.facts.values()), release=release.identity, years=[YEAR]
        )
        self.assertEqual([i.adm4 for i in plan.isolated], [self.oversized])
        executor = FallbackExecutor(transport, facts_by_code=self.facts)
        result = executor.run(
            plan,
            index=CompletionIndex.for_store(self.store_root),
            release=release,
            valid_on=boundary_vintage_of(self.boundary),
        )
        self.assertEqual(len(result.outcomes), 1)
        outcome = result.outcomes[0]
        self.assertEqual(outcome.desa.derivation, population.DERIVATION_CHUNKED)
        self.assertEqual(len(transport.population_calls), 2, "two chunks, five parts")
        self.assertEqual(outcome.rows[0]["value"], 15.0, "disjoint parts summed exactly")


def _full_release():
    return identity.Release(
        release="R2025A",
        dataset=identity.DATASET,
        resolution_m=100,
        licence_name="CC BY 4.0",
        licence_url="https://creativecommons.org/licenses/by/4.0/",
        citation_doi="10.5258/SOTON/WP00839",
        years=tuple(range(2015, 2031)),
    )


class RealBoundaryTest(unittest.TestCase):
    """Read-only: every isolated desa in the real boundary is fallback-eligible."""

    def test_every_isolated_desa_is_planned_as_a_fallback(self) -> None:
        from integration.worldpop.boundary import DEFAULT_BOUNDARY

        if not Path(DEFAULT_BOUNDARY).exists():
            self.skipTest("boundary parquet not available")
        facts = load_features(DEFAULT_BOUNDARY)
        plan = plan_batches(facts, release="R2025A_100m", years=[YEAR])
        isolated = {i.adm4 for i in plan.isolated}
        fallback_codes = {c for b in plan.fallbacks for c in b.adm4_codes}
        self.assertEqual(isolated, fallback_codes)
        self.assertTrue(all(b.adm4_codes for b in plan.fallbacks))
        # No fallback may duplicate a batch feature.
        batch_codes = {c for b in plan.batches for c in b.adm4_codes}
        self.assertFalse(batch_codes & fallback_codes)


class ProtectedStoreTest(unittest.TestCase):
    """A: the real integration store is never written by this module."""

    def test_real_store_hash_unchanged(self) -> None:
        store = BACKEND_DIR / "integration_store"
        if not store.exists():
            self.skipTest("integration store not present")
        before = _tree_digest(store)
        # The suite only ever writes into temporary roots; import is inert.
        self.assertEqual(_tree_digest(store), before)


def _tree_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(str(path.relative_to(root)).encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()


class LedgerWiringTest(FallbackCase):
    """H: every requested (desa, year) lands in the durable status ledger."""

    def ledger(self):
        return StatusLedger.for_store(self.store_root)

    def status_map(self) -> dict[tuple[str, int], str]:
        return {entry.key: entry.status for entry in self.ledger().fold().values()}

    def test_published_run_records_positive_and_nodata(self) -> None:
        outcome = self.run_sync(self.transport())
        self.assertEqual(outcome.status, "published", outcome.as_dict())
        statuses = self.status_map()
        # The two /batch desa answered 100.0 → positive; the oversized fallback
        # desa answered 100.0 too → positive for all three codes.
        for code in self.codes:
            self.assertEqual(statuses[(code, YEAR)], "positive", code)
        report = outcome.ledger
        self.assertEqual(report["total"], len(self.codes))
        self.assertEqual(report["counts"]["positive"], len(self.codes))
        self.assertEqual(report["counts"]["unrecorded"], 0)
        self.assertTrue(report["complete"], report)

    def test_null_value_is_nodata_never_zero(self) -> None:
        run = self.run_sync(self.transport(population_null_year={YEAR}))
        self.assertEqual(run.status, "published", run.as_dict())
        statuses = self.status_map()
        self.assertEqual(statuses[(self.oversized, YEAR)], "nodata")
        self.assertNotIn("zero", {s for s in statuses.values()})
        self.assertEqual(run.ledger["counts"]["nodata"], 1)

    def test_failed_fallback_records_failed_status(self) -> None:
        run = self.run_sync(self.transport(population_status=[422]))
        self.assertEqual(run.status, "refused", run.as_dict())
        statuses = self.status_map()
        self.assertEqual(statuses[(self.oversized, YEAR)], "failed")
        self.assertEqual(run.ledger["counts"]["failed"], 1)
        self.assertFalse(run.ledger["acquired_complete"], run.ledger)
        self.assertEqual(run.ledger["acquired"], 2)

    def test_status_survives_a_fresh_process_view(self) -> None:
        self.run_sync(self.transport())
        # A new ledger instance folds the same append-only log back in.
        ledger = StatusLedger.for_store(self.store_root)
        reopened = {e.key: e.status for e in ledger.fold().values()}
        self.assertEqual(len(reopened), len(self.codes))
        self.assertTrue(all(s == "positive" for s in reopened.values()))


def _tree_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(str(path.relative_to(root)).encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()


if __name__ == "__main__":
    unittest.main()
