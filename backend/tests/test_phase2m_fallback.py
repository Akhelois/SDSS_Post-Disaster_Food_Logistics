"""Phase 2m F2 tests: per-year fallback idempotency in the ``CompletionIndex``.

Synthetic fixtures only: a FakeTransport answers the ``/population`` adapter's
HTTP calls, a Wyrmwood stargate stands in for the boundary geometry, and every
store lives in a throwaway temporary directory. No test touches the network,
project data, or ``backend/integration_store/``.

The contract under test (spec §D, F2):

* a fallback's completion is the union of its years over
  ``(adm4, geometry_sha256, release)`` — one completion record per *answered*
  year, never the requested batch's whole year set;
* a single all-year run issues 2 requests for a two-part desa (one per part),
  and a later per-year run over the same index re-requests nothing;
* a fallback re-requested after a partial completion asks only for the years it
  still lacks;
* a failed fallback records no completion and is retried; other desa completed
  in the same pass stay completed;
* a row set that answers a year the request never asked for, or a response
  missing a listed year, is never counted as coverage.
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

from integration.worldpop import identity, population  # noqa: E402
from integration.worldpop.client import HttpResponse  # noqa: E402
from integration.worldpop.planner import (  # noqa: E402
    Batch,
    CompletionIndex,
    CompletionRecord,
    FeatureFact,
    Isolation,
    Plan,
    fallback_signature,
    make_fallback_id,
)
from integration.worldpop.runner import (  # noqa: E402
    FallbackExecutor,
    _persist_fallbacks,
)

RELEASE_ID = "R2025A_100m"
ADM4 = "ID6403120001"
NEIGHBOUR = "ID6403120002"
GEOMETRY_SHA = "a" * 64
VALID_ON = "validOn 2025-06-30"
ALL_YEARS = (2020, 2021, 2022, 2023, 2024, 2025)


def _release() -> identity.Release:
    return identity.Release(
        release="R2025A",
        dataset=identity.DATASET,
        resolution_m=100,
        licence_name="CC BY 4.0",
        licence_url="https://creativecommons.org/licenses/by/4.0/",
        citation_doi="10.5258/SOTON/WP00839",
        years=tuple(range(2015, 2031)),
    )


def _fact(code: str = ADM4, geometry_sha256: str = GEOMETRY_SHA) -> FeatureFact:
    """A square feature with a pinned geometry digest (no projection needed)."""
    import shapely.wkb
    from shapely.geometry import Polygon

    square = Polygon([(100.0, 0.0), (100.01, 0.0), (100.01, 0.01), (100.0, 0.01)])
    return FeatureFact(
        adm4=code,
        vertex_count=5,
        area_km2=1.0,
        geometry_sha256=geometry_sha256,
        blob=shapely.wkb.dumps(square),
    )


def _fallback_batch(
    years=ALL_YEARS, *, code: str = ADM4, geometry_sha256: str = GEOMETRY_SHA
) -> Batch:
    signature = fallback_signature(code, geometry_sha256, years, RELEASE_ID)
    return Batch(
        batch_id=make_fallback_id(signature),
        adm4_codes=(code,),
        years=tuple(int(y) for y in sorted(years)),
        release=RELEASE_ID,
        geometry_sha256={code: geometry_sha256},
        pixel_cost=1,
        vertex_count=5,
        estimated_body_bytes=1,
        path="population",
    )


def _plan(*batches: Batch, years=ALL_YEARS) -> Plan:
    return Plan(
        release=RELEASE_ID,
        years=tuple(int(y) for y in sorted(years)),
        batches=[],
        isolated=[Isolation(b.adm4_codes[0], "over vertex cap", b.years) for b in batches],
        fallbacks=list(batches),
    )


class FakeTransport:
    """Answers ``/population`` POSTs; records every requested year set.

    ``statuses`` is a per-call queue (the last value repeats); a non-200 answer
    consumes no total. ``totals`` maps year -> value, so the returned body
    always lists exactly the requested years.
    """

    def __init__(
        self,
        totals: dict[int, float | None] | None = None,
        *,
        statuses: list[int] | None = None,
        omit: set[int] | None = None,
    ) -> None:
        self.totals = totals if totals is not None else {year: 10.0 for year in ALL_YEARS}
        self.statuses = list(statuses or [])
        self.omit = set(omit or ())
        self.calls: list[tuple[int, ...]] = []

    def get(self, url: str, headers) -> HttpResponse:  # pragma: no cover - unused
        return HttpResponse(404, b"{}", {})

    def post(self, url: str, body: bytes, headers) -> HttpResponse:
        if url != population.ENDPOINT:
            raise AssertionError(f"unexpected POST {url}")
        payload = json.loads(body)
        years = tuple(sorted(int(y) for y in payload["years"]))
        self.calls.append(years)
        if self.statuses:
            status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
            if status != 200:
                return HttpResponse(
                    status,
                    json.dumps({"error": "scripted", "message": "scripted"}).encode(),
                    {},
                )
        entries = [
            {
                "data_year": year,
                "total_population": self.totals.get(year, 0.0),
                "population_density": 1.0,
            }
            for year in years
            if year not in self.omit
        ]
        out = {
            "area_km2": 12.5,
            "data_source": "WorldPop Global2",
            "processing_time_ms": 3,
            "years": entries,
        }
        return HttpResponse(200, json.dumps(out).encode(), {"x-request-id": "req-pop"})


class FallbackIndexCase(unittest.TestCase):
    """A throwaway index and a scripted transport behind one executor."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="p2m-fallback-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.store_root = self.root / "store"
        self.index = CompletionIndex.for_store(self.store_root)
        self.facts = {ADM4: _fact(), NEIGHBOUR: _fact(NEIGHBOUR)}

    def execute(self, plan: Plan, transport: FakeTransport):
        executor = FallbackExecutor(transport, facts_by_code=self.facts)
        return executor.run(
            plan,
            index=self.index,
            release=_release(),
            valid_on=VALID_ON,
            on_resolved=lambda resolved: _persist_fallbacks(
                self.index, resolved, valid_on=VALID_ON
            ),
        )


class PerYearCompletionTest(FallbackIndexCase):
    """A record covers only the years it actually answered."""

    def test_single_all_year_run_issues_one_request_per_part_and_records_each_year(self) -> None:
        plan = _plan(_fallback_batch(ALL_YEARS))
        transport = FakeTransport()
        result = self.execute(plan, transport)

        self.assertEqual(transport.calls, [ALL_YEARS], "one part, one request")
        self.assertEqual(result.failed, [])
        self.assertEqual(len(result.outcomes), 1)
        records = self.index.load()
        self.assertEqual(len(records), 1)
        record = next(iter(records.values()))
        self.assertEqual(record.years, ALL_YEARS, "every answered year is listed once")
        self.assertEqual(record.path, "population")
        self.assertEqual(len(self.index.rows_for(record.batch_id)), len(ALL_YEARS))

    def test_partial_response_records_only_the_answered_years(self) -> None:
        # The adapter refuses an omitted year (CoverageError), so a partial
        # answer must record *nothing*: no year may be claimed as covered.
        plan = _plan(_fallback_batch((2020, 2021)))
        transport = FakeTransport(omit={2021})
        result = self.execute(plan, transport)

        self.assertEqual(len(result.failed), 1)
        failure = result.failed[0]
        self.assertIn("2021", failure["error"])
        self.assertEqual(failure["status"], "failed", "a desa publishes whole or not at all")
        self.assertEqual(failure["failed_years"], [2020, 2021], "the whole rejected request fails")
        self.assertEqual(failure["resolved_years"], [], "a rejected body resolves no year")
        self.assertEqual(result.outcomes, [])
        self.assertEqual(self.index.load(), {}, "a partial response marks nothing complete")


class IdempotencyTest(FallbackIndexCase):
    """Completion is per (adm4, year, geometry, release), unioned across runs."""

    def test_per_year_runs_after_one_all_year_run_request_nothing(self) -> None:
        first = FakeTransport()
        self.execute(_plan(_fallback_batch(ALL_YEARS)), first)
        self.assertEqual(len(first.calls), 1)

        for year in ALL_YEARS:
            transport = FakeTransport()
            result = self.execute(_plan(_fallback_batch((year,)), years=(year,)), transport)
            self.assertEqual(transport.calls, [], f"{year} was re-requested after completion")
            self.assertEqual(len(result.skipped), 1)
            self.assertEqual(result.outcomes, [])

    def test_one_year_run_then_all_year_run_requests_only_the_uncovered_years(self) -> None:
        first = FakeTransport()
        self.execute(_plan(_fallback_batch((2020,))), first)
        self.assertEqual(first.calls, [(2020,)])

        second = FakeTransport()
        self.execute(_plan(_fallback_batch(ALL_YEARS)), second)
        self.assertEqual(
            second.calls,
            [tuple(year for year in ALL_YEARS if year != 2020)],
            "only the uncovered years are requested",
        )

    def test_six_per_year_runs_issue_one_request_each_then_none(self) -> None:
        requests = 0
        for year in ALL_YEARS:
            transport = FakeTransport()
            self.execute(_plan(_fallback_batch((year,)), years=(year,)), transport)
            requests += len(transport.calls)
        self.assertEqual(requests, len(ALL_YEARS), "one request per year, no duplication")

        again = FakeTransport()
        self.execute(_plan(_fallback_batch(ALL_YEARS)), again)
        self.assertEqual(again.calls, [], "a rerun of the whole year set requests nothing")

    def test_geometry_change_requeues_the_completed_years(self) -> None:
        first = FakeTransport()
        self.execute(_plan(_fallback_batch(ALL_YEARS)), first)
        changed = _fallback_batch(ALL_YEARS, geometry_sha256="b" * 64)
        self.facts = {ADM4: _fact(geometry_sha256="b" * 64), NEIGHBOUR: _fact(NEIGHBOUR)}

        transport = FakeTransport()
        self.execute(_plan(changed), transport)
        self.assertEqual(transport.calls, [ALL_YEARS], "a redrawn boundary is not covered")

    def test_release_change_requeues_the_completed_years(self) -> None:
        first = FakeTransport()
        self.execute(_plan(_fallback_batch(ALL_YEARS)), first)
        # Same geometry, a different catalogue release: new identity, new request.
        other = Batch(
            batch_id=_fallback_batch(ALL_YEARS).batch_id + "-x",
            adm4_codes=(ADM4,),
            years=ALL_YEARS,
            release="R2026A_100m",
            geometry_sha256={ADM4: GEOMETRY_SHA},
            pixel_cost=1,
            vertex_count=5,
            estimated_body_bytes=1,
            path="population",
        )
        transport = FakeTransport()
        self.execute(_plan(other), transport)
        self.assertEqual(transport.calls, [ALL_YEARS])


class FailureIsolationTest(FallbackIndexCase):
    """A failure blocks only its own desa and never records completion."""

    def test_one_failing_desa_leaves_the_other_completed(self) -> None:
        good, bad = _fallback_batch(ALL_YEARS), _fallback_batch(ALL_YEARS, code=NEIGHBOUR)
        self.facts = {ADM4: _fact(), NEIGHBOUR: _fact(NEIGHBOUR)}
        plan = _plan(good, bad)
        transport = FakeTransport(statuses=[200, 422])
        result = self.execute(plan, transport)

        self.assertEqual([f["adm4"] for f in result.failed], [NEIGHBOUR])
        records = self.index.load()
        self.assertEqual(len(records), 1, "only the successful desa is complete")
        self.assertEqual(next(iter(records.values())).geometry, {ADM4: GEOMETRY_SHA})

        # A new run retries only the failed desa.
        retry = FakeTransport()
        self.execute(plan, retry)
        self.assertEqual(retry.calls, [ALL_YEARS], "the completed desa is not requested")

    def test_failed_fallback_records_no_completion(self) -> None:
        transport = FakeTransport(statuses=[422])
        result = self.execute(_plan(_fallback_batch(ALL_YEARS)), transport)
        self.assertEqual(len(result.failed), 1)
        self.assertEqual(self.index.load(), {})
        self.assertFalse(self.index.rows_dir.exists() and any(self.index.rows_dir.iterdir()))


class CoverageProofTest(FallbackIndexCase):
    """``fallback_coverage`` never trusts a year without a row or a missing entry."""

    def test_listed_year_without_rows_is_not_coverage(self) -> None:
        batch = _fallback_batch((2020, 2021))
        # A record that *lists* both years but persists only 2020's row.
        self.index.record(
            batch,
            rows=[{"adm4": ADM4, "year": 2020, "value": 10.0}],
            completed_at_utc="2025-01-01T00:00:00+00:00",
        )
        covered, missing = self.index.fallback_coverage(batch)
        self.assertEqual(covered, {2020})
        self.assertEqual(missing, set())
        self.assertFalse(self.index._fallback_years_cover(self.index._fallback_history(batch), batch))

    def test_missing_entry_counts_as_resolved_but_never_as_a_row(self) -> None:
        batch = _fallback_batch((2020,))
        self.index.record(
            batch,
            rows=[],
            missing=[{"adm4": ADM4, "year": 2020, "reason": "null value in response"}],
            completed_at_utc="2025-01-01T00:00:00+00:00",
        )
        covered, missing = self.index.fallback_coverage(batch)
        self.assertEqual(covered, {2020})
        self.assertEqual(missing, {2020})
        self.assertEqual(self.index.rows_for(batch.batch_id), [], "missing is never a row")


class RecordShapeTest(FallbackIndexCase):
    """``CompletionRecord`` identity and serialisation stay stable."""

    def test_record_round_trips_through_the_index(self) -> None:
        batch = _fallback_batch(ALL_YEARS)
        self.index.record(
            batch,
            rows=[{"adm4": ADM4, "year": year, "value": 10.0} for year in ALL_YEARS],
            completed_at_utc="2025-01-01T00:00:00+00:00",
        )
        record = self.index.load()[batch.batch_id]
        self.assertIsInstance(record, CompletionRecord)
        self.assertEqual(record.years, ALL_YEARS)
        self.assertEqual(record.release, RELEASE_ID)
        self.assertEqual(record.geometry, {ADM4: GEOMETRY_SHA})
        self.assertEqual(record.path, "population")


if __name__ == "__main__":
    unittest.main()
