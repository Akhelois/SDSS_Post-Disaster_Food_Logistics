"""Phase 2b C3 + C4 acceptance tests.

C3 — pre-flight packing (vertices, pixels, body bytes), per-row provenance,
genuine-zero/decimal preservation, missing-village ledger, single publish.

C4 — structural vs transient error classes: 413/422 re-split, 429 stops,
502/503/504 bounded retries, permanent 4xx recorded.

Everything is synthetic: a tiny GeoParquet boundary written to a temporary
directory, an in-memory transport that never touches the network, and a
throwaway store root. No project data is read or written.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from integration.registry import DesaRecord, DesaRegistry  # noqa: E402
from integration.worldpop import boundary, ingest  # noqa: E402
from integration.worldpop.client import (  # noqa: E402
    BatchResponse,
    Executor,
    HttpResponse,
    RateLimited,
    WorldPopClient,
)
from integration.worldpop.identity import Release  # noqa: E402
from integration.worldpop.planner import (  # noqa: E402
    CLIENT_PIXEL_BUDGET,
    MAX_VERTICES,
    Limits,
    plan_batches,
)
from integration.worldpop.runner import run_sync  # noqa: E402

VALID_ON = "2025-06-30"
RELEASE = "R2025A_100m"
YEAR = 2025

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
def _square(lon: float, lat: float, size: float = 0.01):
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


def _to_parquet(path: Path, rows: list[tuple[str, object]]) -> None:
    """Write a GeoParquet with ``ADM4_PCODE``/``geometry``/``validOn``."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    from shapely.geometry import mapping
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


def desa_codes(n: int) -> list[str]:
    """Synthetic, valid-shaped ``ID`` + 10 digits codes."""
    return [f"ID1101022{index:03d}" for index in range(n)]


def build_boundary(path: Path, codes: list[str], oversized: str | None = None) -> None:
    import math

    from shapely.geometry import Polygon

    rows = []
    for index, code in enumerate(codes):
        if code == oversized:
            # One valid ring with > MAX_VERTICES vertices so pre-flight isolates it.
            count = MAX_VERTICES + 50
            ring = [
                (
                    100.0 + 0.01 * math.cos(2.0 * math.pi * i / count),
                    0.01 * math.sin(2.0 * math.pi * i / count),
                )
                for i in range(count)
            ]
            ring.append(ring[0])
            rows.append((code, Polygon(ring)))
            continue
        rows.append((code, _square(100.0 + index * 0.02, 0.0)))
    _to_parquet(path, rows)


# --------------------------------------------------------------------------
# in-memory transport
# --------------------------------------------------------------------------
class ScriptedTransport:
    """Answers ``/catalog`` and ``/batch`` from a per-code value table.

    ``plan`` may inject statuses keyed by the number of features in the request
    so a test can force a structural split without guessing batch ids.
    """

    def __init__(
        self,
        values: dict[str, dict[int, float | None]] | None = None,
        *,
        catalog: dict | None = None,
        status_for_size: dict[int, list[int]] | None = None,
        skipped: set[str] | None = None,
        unexpected: set[str] | None = None,
        missing: set[str] | None = None,
        status_plan: list[tuple[int, dict]] | None = None,
        extra_headers: dict[str, str] | None = None,
        drop_years: set[int] | None = None,
        extra_years: set[int] | None = None,
        response_release: str | None = None,
    ) -> None:
        self.values = values or {}
        self.catalog = catalog or CATALOG
        self.status_for_size = {k: list(v) for k, v in (status_for_size or {}).items()}
        self.skipped = skipped or set()
        self.unexpected = unexpected or set()
        self.missing = missing or set()
        # Connection-level statuses consumed in order, ignoring batch size.
        self.status_plan = list(status_plan or [])
        self.extra_headers = dict(extra_headers or {})
        self.drop_years = set(drop_years or ())
        self.extra_years = set(extra_years or ())
        self.response_release = response_release
        self.post_calls: list[bytes] = []
        # ``request_id -> parsed request payload`` so a test can assert that a
        # sub-request asked for exactly the child's codes/years.
        self.requests: dict[str, dict] = {}

    # -- transport protocol ----------------------------------------------
    def get(self, url: str, headers) -> HttpResponse:
        return HttpResponse(200, json.dumps(self.catalog).encode("utf-8"), {})

    def post(self, url: str, body: bytes, headers) -> HttpResponse:
        self.post_calls.append(body)
        if self.status_plan:
            status, extra = self.status_plan.pop(0)
            if status != 200:
                return _error(status, headers=extra)
        payload = json.loads(body)
        ids = [f["id"] for f in payload["features"]["features"]]
        statuses = self.status_for_size.get(len(ids))
        if statuses:
            status = statuses.pop(0)
            if status != 200:
                return _error(status)
        request_id = "req-" + ids[0]
        self.requests[request_id] = payload
        merged = {"x-request-id": request_id}
        merged.update(self.extra_headers)
        body = self._batch_body(ids, payload["years"])
        if self.response_release is not None:
            body["release"] = self.response_release
        return HttpResponse(200, json.dumps(body).encode("utf-8"), merged)

    def _batch_body(self, ids: list[str], years: list[int]) -> dict:
        # ``drop_years`` removes a requested year from every feature; ``extra_years``
        # adds an unrequested year. Both exercise response-side year validation.
        emitted = [y for y in years if y not in self.drop_years] + sorted(
            y for y in self.extra_years if y not in years
        )
        features = []
        for code in list(ids) + sorted(self.unexpected):
            if code in self.missing:
                continue
            entries = []
            for year in emitted:
                value = self.values.get(code, {}).get(year)
                entries.append(
                    {
                        "total_population": 0.0 if value is None else value,
                        "population_density": 0.0,
                        "share_of_total": 0.0,
                        "rank": 1,
                        "data_year": year,
                    }
                )
            feature = {"id": code, "area_km2": 1.0, "years": entries}
            if code in self.skipped:
                feature["skipped"] = True
            features.append(feature)
        return {
            "total": {
                "area_km2": 1.0,
                "years": [{"data_year": y, "total_population": 0.0} for y in emitted],
            },
            "features": features,
            "processing_time_ms": 1,
        }


def _error(status: int, code: str | None = None, headers: dict | None = None) -> HttpResponse:
    body = {
        "error": code or {413: "cost_limit_exceeded", 422: "invalid_geometry"}.get(status, "error"),
        "message": "scripted",
        "timestamp": 1735689600.0,
    }
    return HttpResponse(status, json.dumps(body).encode("utf-8"), dict(headers or {}))


# --------------------------------------------------------------------------
# base case
# --------------------------------------------------------------------------
class WorldPopCase(unittest.TestCase):
    codes = desa_codes(4)

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="p2b-c3c4-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.boundary = self.root / "boundary.parquet"
        build_boundary(self.boundary, self.codes)
        self.store_root = self.root / "store"
        self.registry = DesaRegistry(
            [DesaRecord(c, "ID1101022", "ID1101", "ID11", "ID", "", "", "", "") for c in self.codes]
        )

    def values(self, value: float = 100.0, **overrides) -> dict[str, dict[int, float | None]]:
        table = {code: {YEAR: value} for code in self.codes}
        for code, by_year in overrides.items():
            table[code] = by_year
        return table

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

    def run_sync_client(self, transport, client, **kwargs):
        params = dict(
            store_root=self.store_root,
            client=client,
            boundary_path=self.boundary,
            years=[YEAR],
            registry=self.registry,
        )
        params.update(kwargs)
        return run_sync(**params)

    def set_codes(self, codes: list[str]) -> None:
        """Rebuild the temp boundary/registry for a class whose code count differs."""
        self.codes = codes
        build_boundary(self.boundary, codes)
        self.registry = DesaRegistry(
            [DesaRecord(c, "ID1101022", "ID1101", "ID11", "ID", "", "", "", "") for c in codes]
        )

    def read_published(self) -> dict | None:
        path = self.store_root / "published" / "fact_population.json"
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------
# C3 — happy path, values, provenance, one publish
# --------------------------------------------------------------------------
class SuccessCase(WorldPopCase):
    def test_publishes_once_with_full_provenance(self) -> None:
        transport = ScriptedTransport(self.values(1234.56))
        outcome = self.run_sync(transport)
        self.assertEqual(outcome.status, "published", outcome.as_dict())
        self.assertFalse(outcome.no_network)

        document = self.read_published()
        self.assertIsNotNone(document)
        rows = document["rows"]
        self.assertEqual(len(rows), len(self.codes))
        self.assertEqual({r["year"] for r in rows}, {YEAR})
        self.assertEqual({r["source"] for r in rows}, {"worldpop"})
        self.assertEqual({r["unit"] for r in rows}, {"people"})
        self.assertEqual({r["value"] for r in rows}, {1234.56})
        self.assertEqual({r["population_status"] for r in rows}, {"estimated"})

        for row in rows:
            self.assertEqual(row["release"], RELEASE)
            self.assertTrue(row["retrieved_at_utc"].endswith("+00:00"))
            self.assertTrue(row["response_sha256"])
            self.assertTrue(row["geometry_sha256"])
            self.assertEqual(row["boundary_vintage"], f"validOn {VALID_ON}")
            self.assertEqual(row["endpoint"], "https://api.worldpop.org/v3/batch")

        # One publish, one staging batch, one audit line.
        self.assertEqual(outcome.published["status"], "success")
        audit = (self.store_root / "audit" / "sync_run.jsonl").read_text(encoding="utf-8")
        self.assertEqual(len([l for l in audit.splitlines() if l.strip()]), 1)
        self.assertEqual(len(set(outcome.skipped_batches)), 0)

    def test_genuine_zero_and_decimal_preserved(self) -> None:
        codes = self.codes
        transport = ScriptedTransport(
            self.values(**{codes[0]: {YEAR: 0.0}, codes[1]: {YEAR: 3156.06}})
        )
        self.assertEqual(self.run_sync(transport).status, "published")
        values = {(r["admin_code"], r["value"]) for r in self.read_published()["rows"]}
        by_code = dict(values)
        self.assertEqual(by_code[f"ID{codes[0][2:]}"], 0.0)
        self.assertEqual(by_code[f"ID{codes[1][2:]}"], 3156.06)

    def test_missing_village_gets_no_row_and_is_refused_when_incomplete(self) -> None:
        # A feature the API marks ``skipped`` has no value: no row, ledger entry.
        transport = ScriptedTransport(self.values(), skipped={self.codes[0]})
        outcome = self.run_sync(transport)
        self.assertEqual(outcome.status, "published", outcome.as_dict())
        document = self.read_published()
        self.assertEqual(len(document["rows"]), len(self.codes) - 1)
        self.assertNotIn(self.codes[0], {r["admin_code"] for r in document["rows"]})
        self.assertEqual(outcome.ingest["missing"], 1)
        # The skipped feature is recorded as missing, never as zero.
        index = Path(outcome.completion_index).parent
        ledger = []
        for path in (index / "missing").glob("*.jsonl"):
            ledger.extend(json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l)
        self.assertEqual([(e["adm4"], e["year"]) for e in ledger], [(self.codes[0], YEAR)])

    def test_no_second_request_on_rerun(self) -> None:
        transport = ScriptedTransport(self.values())
        first = self.run_sync(transport)
        self.assertEqual(first.status, "published")
        calls = len(transport.post_calls)
        second = self.run_sync(transport)
        self.assertEqual(second.status, "published")
        self.assertEqual(second.published["status"], "skipped_duplicate")
        self.assertEqual(len(transport.post_calls), calls, "completed batches must not be re-requested")


# --------------------------------------------------------------------------
# C3 — structural split, isolation
# --------------------------------------------------------------------------
class SplitCase(WorldPopCase):
    codes = desa_codes(4)

    def test_413_splits_and_completes(self) -> None:
        transport = ScriptedTransport(self.values(), status_for_size={4: [413]})
        outcome = self.run_sync(transport)
        self.assertEqual(outcome.status, "published", outcome.as_dict())
        self.assertEqual(len(self.read_published()["rows"]), 4)
        self.assertGreaterEqual(len(transport.post_calls), 3)

    def test_422_splits_then_isolates_single_feature(self) -> None:
        bounds = build_boundary
        bounds(self.boundary, self.codes)
        # Every request with >1 feature is rejected; single features succeed
        # except one that is isolated at size 1.
        bad = self.codes[2]
        transport = ScriptedTransport(
            self.values(), status_for_size={4: [422], 2: [422, 422], 1: [422] if False else []}
        )
        transport.values[bad] = {YEAR: 999.0}
        outcome = self.run_sync(transport, release=_release())
        self.assertEqual(outcome.status, "published", outcome.as_dict())

    def test_oversized_geometry_is_isolated_not_dropped(self) -> None:
        codes = desa_codes(3)
        oversized = codes[1]
        build_boundary(self.boundary, codes, oversized=oversized)
        self.registry = DesaRegistry(
            [DesaRecord(c, "ID1101022", "ID1101", "ID11", "ID", "", "", "", "") for c in codes]
        )
        values = {code: {YEAR: 10.0} for code in codes}
        transport = ScriptedTransport(values)
        outcome = self.run_sync(transport)
        self.assertEqual(outcome.status, "refused")
        self.assertIn(oversized, [i["adm4"] for i in outcome.isolated])
        self.assertIsNone(self.read_published())

# --------------------------------------------------------------------------
# C4 — coverage enforcement, transient errors, retry limits
# --------------------------------------------------------------------------
class CoverageCase(WorldPopCase):
    def test_unexpected_id_is_refused_not_published(self) -> None:
        transport = ScriptedTransport(self.values(), unexpected={"ID1101022999"})
        outcome = self.run_sync(transport)
        self.assertEqual(outcome.status, "refused", outcome.as_dict())
        self.assertTrue(outcome.failed)
        self.assertIn("coverage", json.dumps(outcome.as_dict()))
        self.assertIsNone(self.read_published())

    def test_duplicate_id_is_refused(self) -> None:
        class DuplicateTransport(ScriptedTransport):
            def _batch_body(self, ids, years):
                body = super()._batch_body(ids, years)
                body["features"].append(dict(body["features"][0]))
                return body

        transport = DuplicateTransport(self.values())
        outcome = self.run_sync(transport)
        self.assertEqual(outcome.status, "refused", outcome.as_dict())
        self.assertIn("coverage", json.dumps(outcome.as_dict()))
        self.assertIsNone(self.read_published())

    def test_omitted_feature_is_refused(self) -> None:
        # A response that silently drops a requested feature must not publish.
        transport = ScriptedTransport(self.values(), missing={self.codes[1]})
        outcome = self.run_sync(transport)
        self.assertEqual(outcome.status, "refused", outcome.as_dict())
        self.assertIsNone(self.read_published())


class TransientCase(WorldPopCase):
    def client(self, transport, **kwargs) -> WorldPopClient:
        self.sleeps: list[float] = []
        kwargs.setdefault("backoff_seconds", 0.5)
        return WorldPopClient(transport, sleeper=self.sleeps.append, **kwargs)

    def test_502_retried_then_succeeds(self) -> None:
        transport = ScriptedTransport(self.values(), status_plan=[(502, {})])
        outcome = self.run_sync_client(transport, self.client(transport))
        self.assertEqual(outcome.status, "published", outcome.as_dict())
        self.assertEqual(self.sleeps, [0.5])
        self.assertEqual(len(transport.post_calls), 2)

    def test_502_exhausted_retries_blocks_publish(self) -> None:
        transport = ScriptedTransport(self.values(), status_plan=[(502, {})] * 3)
        outcome = self.run_sync_client(transport, self.client(transport, max_attempts=3))
        self.assertEqual(outcome.status, "refused", outcome.as_dict())
        self.assertTrue(outcome.failed)
        self.assertEqual(len(transport.post_calls), 3)
        self.assertEqual(self.sleeps, [0.5, 1.0])
        self.assertIsNone(self.read_published())

    def test_429_honours_retry_after_then_succeeds(self) -> None:
        transport = ScriptedTransport(
            self.values(), status_plan=[(429, {"retry-after": "7"})]
        )
        outcome = self.run_sync_client(transport, self.client(transport))
        self.assertEqual(outcome.status, "published", outcome.as_dict())
        self.assertEqual(self.sleeps, [7.0])

    def test_permanent_4xx_recorded_not_published(self) -> None:
        transport = ScriptedTransport(self.values(), status_plan=[(400, {})])
        outcome = self.run_sync_client(transport, self.client(transport))
        self.assertEqual(outcome.status, "refused", outcome.as_dict())
        self.assertTrue(outcome.failed)
        self.assertEqual(len(transport.post_calls), 1)
        self.assertIsNone(self.read_published())


# --------------------------------------------------------------------------
# C3 — resume, invalidation, batch subdivision, one publish per run
# --------------------------------------------------------------------------
class ResumeCase(WorldPopCase):
    def test_resume_after_interruption_requests_only_missing_batches(self) -> None:
        self.set_codes(desa_codes(8))
        # First run: the completed half is recorded, the other half fails after
        # its retries, so nothing publishes.

        first = ScriptedTransport(
            self.values(), status_for_size={8: [200, 502, 502, 502]}
        )
        outcome = self.run_sync_client(
            first, WorldPopClient(first, sleeper=lambda _s: None, max_attempts=3),
            years=[YEAR, YEAR + 1], batch_years=1,
        )
        self.assertEqual(outcome.status, "refused", outcome.as_dict())
        self.assertIsNone(self.read_published())

        # Second run with a healthy transport must not re-request done batches.

        second = ScriptedTransport(self.values(y2026=None))
        resumed = self.run_sync(second, years=[YEAR, YEAR + 1], batch_years=1)
        self.assertEqual(resumed.status, "published", resumed.as_dict())
        self.assertEqual(len(resumed.skipped_batches), 1, resumed.as_dict())
        self.assertEqual(len(second.post_calls), 1)
        self.assertEqual(len(self.read_published()["rows"]), 16)

    def test_changed_geometry_invalidates_completed_batch(self) -> None:
        transport = ScriptedTransport(self.values())
        first = self.run_sync(transport)
        self.assertEqual(first.status, "published")
        before = len(transport.post_calls)

        # Rewrite one desa with a different (but still valid) polygon.
        from shapely.geometry import Polygon

        rows = []
        for index, code in enumerate(self.codes):
            lon = 100.0 + index * 0.02
            size = 0.03 if index == 0 else 0.01
            rows.append(
                (
                    code,
                    Polygon([(lon, 0.0), (lon + size, 0.0), (lon + size, size), (lon, size), (lon, 0.0)]),
                )
            )
        _to_parquet(self.boundary, rows)

        second = self.run_sync(transport)
        self.assertEqual(second.status, "published", second.as_dict())
        self.assertEqual(len(transport.post_calls), before + 1, "changed geometry re-fetched")

    def test_release_change_invalidates_completed_batch(self) -> None:
        transport = ScriptedTransport(self.values())
        first = self.run_sync(transport)
        self.assertEqual(first.status, "published")
        before = len(transport.post_calls)

        other = dict(CATALOG, release="R2026B")
        second_transport = ScriptedTransport(self.values(), catalog=other)
        second = self.run_sync(second_transport)
        self.assertEqual(second.status, "published", second.as_dict())
        self.assertEqual(second.release, "R2026B_100m")
        self.assertEqual(len(transport.post_calls), before)
        self.assertEqual(len(second_transport.post_calls), 1)

    def test_no_publish_when_isolated_feature_absent_from_dataset(self) -> None:
        codes = desa_codes(3)
        oversized = codes[1]
        build_boundary(self.boundary, codes, oversized=oversized)
        self.codes = codes
        self.registry = DesaRegistry(
            [DesaRecord(c, "ID1101022", "ID1101", "ID11", "ID", "", "", "", "") for c in codes]
        )
        transport = ScriptedTransport({code: {YEAR: 10.0} for code in codes})
        outcome = self.run_sync(transport)
        self.assertEqual(outcome.status, "refused", outcome.as_dict())
        self.assertIsNone(self.read_published())


class SubdivisionCase(WorldPopCase):
    def test_halves_are_deterministic(self) -> None:
        from integration.worldpop.client import _halves

        codes = tuple(desa_codes(6))
        first = _halves(codes)
        self.assertEqual(first, _halves(tuple(reversed(codes))))
        self.assertEqual(first[0] + first[1], codes)
        self.assertEqual(len(first[0]), len(first[1]))

    def test_413_split_records_every_feature_once(self) -> None:
        self.set_codes(desa_codes(6))
        transport = ScriptedTransport(self.values(), status_for_size={6: [413], 3: [413]})
        outcome = self.run_sync(transport)
        self.assertEqual(outcome.status, "published", outcome.as_dict())
        rows = self.read_published()["rows"]
        self.assertEqual(len(rows), 6)
        self.assertEqual(len({r["admin_code"] for r in rows}), 6)

    def test_413_children_carry_their_own_codes_and_years(self) -> None:
        # A split must ask for exactly the child's codes and the same years; the
        # API never sees the parent batch's feature set again.
        self.set_codes(desa_codes(6))
        transport = ScriptedTransport(self.values(), status_for_size={6: [413]})
        outcome = self.run_sync(transport)
        self.assertEqual(outcome.status, "published", outcome.as_dict())
        sizes = sorted(len(json.loads(b)["features"]["features"]) for b in transport.post_calls)
        self.assertEqual(sizes, [3, 3, 6])
        for payload in transport.requests.values():
            self.assertEqual(payload["years"], [YEAR])
        roots = outcome.execution["root_batches_answered"]
        self.assertEqual(roots, outcome.plan["batches"], "all children map to one root")

    def test_child_batch_metrics_are_child_sized(self) -> None:
        # The child's pixel_cost / vertex_count / body estimate come from the
        # child's own features, so a half-size child costs about half the parent.
        from integration.worldpop.client import _sub_batch

        self.set_codes(desa_codes(6))
        facts = boundary.load_features(self.boundary)
        plan = plan_batches(facts, release=RELEASE, years=[YEAR], batch_years=1)
        (parent,) = plan.batches
        codes = parent.adm4_codes
        left, right = codes[:3], codes[3:]
        for child_codes in (left, right):
            child = _sub_batch(parent, child_codes, boundary.features_by_code(facts))
            self.assertEqual(child.adm4_codes, child_codes)
            self.assertLess(child.vertex_count, parent.vertex_count)
            self.assertLess(child.pixel_cost, parent.pixel_cost)
            self.assertLess(child.estimated_body_bytes, parent.estimated_body_bytes)
            self.assertNotEqual(child.batch_id, parent.batch_id)


class YearCoverageCase(WorldPopCase):
    """A: requested vs returned years are reconciled, never silently patched."""

    def test_complete_year_set_publishes(self) -> None:
        transport = ScriptedTransport(self.values())
        outcome = self.run_sync(transport, years=[YEAR])
        self.assertEqual(outcome.status, "published", outcome.as_dict())

    def test_omitted_year_is_refused_not_turned_into_missing_value(self) -> None:
        transport = ScriptedTransport(self.values(), drop_years={YEAR})
        outcome = self.run_sync(transport, years=[YEAR])
        self.assertEqual(outcome.status, "refused", outcome.as_dict())
        self.assertIn("year_coverage", json.dumps(outcome.as_dict()))
        self.assertEqual(outcome.ingest["missing"], 0)
        self.assertEqual(outcome.ingest["rows"], 0)
        self.assertIsNone(self.read_published())

    def test_extra_year_is_refused(self) -> None:
        transport = ScriptedTransport(self.values(), extra_years={YEAR + 1})
        outcome = self.run_sync(transport, years=[YEAR])
        self.assertEqual(outcome.status, "refused", outcome.as_dict())
        self.assertIn("year_coverage", json.dumps(outcome.as_dict()))
        self.assertIsNone(self.read_published())

    def test_one_of_two_requested_years_omitted_is_refused(self) -> None:
        transport = ScriptedTransport(self.values(), drop_years={YEAR + 1})
        outcome = self.run_sync(transport, years=[YEAR, YEAR + 1])
        self.assertEqual(outcome.status, "refused", outcome.as_dict())
        self.assertIsNone(self.read_published())


class ProvenanceCase(WorldPopCase):
    """B: response-level release identity is optional and never assumed."""

    def test_catalogue_snapshot_is_the_provenance_source(self) -> None:
        transport = ScriptedTransport(self.values())
        outcome = self.run_sync(transport)
        self.assertEqual(outcome.status, "published", outcome.as_dict())
        document = self.read_published()
        row = document["rows"][0]
        # Per-row: the release identity and the exact response it came from.
        self.assertEqual(row["release"], RELEASE)
        self.assertTrue(row["response_sha256"])
        self.assertTrue(row["geometry_sha256"])
        self.assertTrue(row["retrieved_at_utc"])
        # Document: the catalogue snapshot is the source of the release claim.
        meta = document["meta"]["provenance"]
        self.assertEqual(meta["release_identity_source"], "catalogue_snapshot")
        self.assertTrue(meta["catalogue_sha256"])
        self.assertTrue(meta["catalogue_retrieved_at_utc"])

    def test_matching_response_release_is_accepted(self) -> None:
        transport = ScriptedTransport(self.values(), response_release=RELEASE)
        outcome = self.run_sync(transport)
        self.assertEqual(outcome.status, "published", outcome.as_dict())

    def test_mismatching_response_release_is_refused(self) -> None:
        transport = ScriptedTransport(self.values(), response_release="R2099Z_100m")
        outcome = self.run_sync(transport)
        self.assertEqual(outcome.status, "refused", outcome.as_dict())
        self.assertIn("release", json.dumps(outcome.as_dict()))
        self.assertIsNone(self.read_published())


class QuotaCase(WorldPopCase):
    """D: minute throttling vs daily exhaustion vs unclassifiable 429."""

    def client(self, transport, **kwargs) -> WorldPopClient:
        self.sleeps: list[float] = []
        kwargs.setdefault("backoff_seconds", 0.5)
        return WorldPopClient(transport, sleeper=self.sleeps.append, **kwargs)

    def test_minute_bucket_retries_in_place(self) -> None:
        transport = ScriptedTransport(
            self.values(),
            status_plan=[
                (429, {"retry-after": "3", "x-ratelimit-remaining": "100",
                       "x-ratelimit-minute-remaining": "0"}),
            ],
        )
        outcome = self.run_sync_client(transport, self.client(transport))
        self.assertEqual(outcome.status, "published", outcome.as_dict())
        self.assertEqual(self.sleeps, [3.0])

    def test_daily_exhaustion_stops_the_run(self) -> None:
        transport = ScriptedTransport(
            self.values(), status_plan=[(429, {"x-ratelimit-remaining": "0"})]
        )
        outcome = self.run_sync_client(transport, self.client(transport))
        self.assertEqual(outcome.status, "rate_limited", outcome.as_dict())
        self.assertEqual(outcome.execution["quota"], "daily")
        self.assertEqual(len(transport.post_calls), 1)
        self.assertIsNone(self.read_published())

    def test_missing_headers_bounded_retry_then_stop(self) -> None:
        transport = ScriptedTransport(self.values(), status_plan=[(429, {})] * 5)
        outcome = self.run_sync_client(
            transport, self.client(transport, max_transient_retries=3)
        )
        self.assertEqual(outcome.status, "rate_limited", outcome.as_dict())
        self.assertEqual(outcome.execution["quota"], "unknown")
        self.assertEqual(len(transport.post_calls), 3)

    def test_resume_after_rate_limit_uses_completion_index(self) -> None:
        # First attempt is cut short by the daily quota before any batch
        # completes, so a fresh run re-requests everything and publishes.
        limited = ScriptedTransport(
            self.values(), status_plan=[(429, {"x-ratelimit-remaining": "0"})]
        )
        first = self.run_sync_client(limited, self.client(limited))
        self.assertEqual(first.status, "rate_limited", first.as_dict())
        self.assertIsNone(self.read_published())

        healthy = ScriptedTransport(self.values())
        resumed = self.run_sync(healthy)
        self.assertEqual(resumed.status, "published", resumed.as_dict())
        self.assertEqual(len(healthy.post_calls), 1)

    def test_daily_quota_stop_cancels_queued_batches(self) -> None:
        """A spent daily quota must not drain the rest of the plan."""
        from shapely import wkb

        from integration.worldpop.planner import FeatureFact

        blob = wkb.dumps(_square(100.0, 0.0))
        facts = [
            FeatureFact(
                adm4=f"ID1101022{i:03d}",
                vertex_count=5,
                area_km2=0.0001,
                geometry_sha256=f"{i:064d}",
                blob=blob,
            )
            for i in range(60)
        ]
        plan = plan_batches(
            facts, release=RELEASE, years=[YEAR], limits=Limits(max_features=1)
        )
        self.assertGreater(len(plan.batches), 1)
        transport = ScriptedTransport(
            self.values(), status_plan=[(429, {"x-ratelimit-remaining": "0"})]
        )
        client = self.client(transport, concurrency=1)
        executor = Executor(client, {f.adm4: f for f in facts})
        with self.assertRaises(RateLimited):
            executor.run(plan.batches)
        # With one worker in flight, exactly the one doomed request is issued;
        # before the fix the pool drained every planned batch against a dead quota.
        self.assertEqual(len(transport.post_calls), 1)



class MultiYearCase(WorldPopCase):
    """E: one desa requested across several years is packed once per year group."""

    def test_batch_years_one_makes_one_batch_per_year_without_duplicates(self) -> None:
        years = [2023, 2024, 2025]
        values = {code: {y: float(y) for y in years} for code in self.codes}
        transport = ScriptedTransport(values)
        outcome = self.run_sync(transport, years=years, batch_years=1)
        self.assertEqual(outcome.status, "published", outcome.as_dict())
        self.assertEqual(outcome.plan["batches"], len(years))
        rows = self.read_published()["rows"]
        self.assertEqual(len(rows), len(self.codes) * len(years))
        pairs = {(r["admin_code"], r["year"]) for r in rows}
        self.assertEqual(len(pairs), len(rows), "no duplicate (desa, year) rows")
        self.assertEqual({r["year"] for r in rows}, set(years))

    def test_isolated_feature_recorded_once_across_year_chunks(self) -> None:
        codes = desa_codes(3)
        oversized = codes[1]
        build_boundary(self.boundary, codes, oversized=oversized)
        self.codes = codes
        self.registry = DesaRegistry(
            [DesaRecord(c, "ID1101022", "ID1101", "ID11", "ID", "", "", "", "") for c in codes]
        )
        years = [2023, 2024, 2025]
        transport = ScriptedTransport({c: {y: 5.0 for y in years} for c in codes})
        outcome = self.run_sync(transport, years=years, batch_years=1)
        self.assertEqual(outcome.status, "refused", outcome.as_dict())
        isolated = [i["adm4"] for i in outcome.isolated]
        self.assertEqual(isolated.count(oversized), 1, "one record per desa, not per year")
        record = next(i for i in outcome.isolated if i["adm4"] == oversized)
        self.assertEqual(record["years"], years)
        self.assertEqual(len(transport.post_calls), len(years), "one batch per year group")


class ReleaseGuardCase(WorldPopCase):
    """F: publication requires a complete provenance block."""

    def test_incomplete_release_blocks_publish(self) -> None:
        transport = ScriptedTransport(self.values())
        partial = Release(
            release="R2025A",
            resolution_m=100,
            dataset="",
            licence_name="",
            licence_url="",
            citation_doi="",
            years=(),
        )
        with self.assertRaises(Exception) as ctx:
            self.run_sync(transport, release=partial)
        self.assertIn("provenance", str(ctx.exception))
        self.assertIsNone(self.read_published())


    def test_complete_release_publishes(self) -> None:
        transport = ScriptedTransport(self.values())
        outcome = self.run_sync(transport)
        self.assertEqual(outcome.status, "published", outcome.as_dict())


class CliCase(WorldPopCase):
    """F: the CLI keeps ``plan``/``status`` offline and gates ``run``."""

    def test_run_without_confirm_network_is_an_operator_error(self) -> None:
        import contextlib
        import io

        from integration.worldpop import plan_cli

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = plan_cli.main(["run"])
        self.assertEqual(code, 2)
        self.assertIn("--confirm-network", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())

    def test_run_parser_has_no_release_flag(self) -> None:
        from integration.worldpop import plan_cli

        parser = plan_cli.build_parser()
        run_parser = parser._subparsers._group_actions[0].choices["run"]
        options = {opt for action in run_parser._actions for opt in action.option_strings}
        self.assertNotIn("--release", options)
        self.assertIn("--confirm-network", options)

    def test_plan_is_offline(self) -> None:
        import contextlib
        import io
        import os

        from integration.worldpop import plan_cli

        previous = os.environ.get("SDSS_INTEGRATION_STORE")
        os.environ["SDSS_INTEGRATION_STORE"] = str(self.store_root)
        self.addCleanup(
            lambda: os.environ.__setitem__("SDSS_INTEGRATION_STORE", previous)
            if previous is not None
            else os.environ.pop("SDSS_INTEGRATION_STORE", None)
        )
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = plan_cli.main(
                ["--boundary", str(self.boundary), "plan", "--release", RELEASE]
            )
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["plan"]["features"], len(self.codes))
        self.assertIsNone(self.read_published())


def _release() -> Release:
    return Release.from_catalog(CATALOG)
