"""Phase 2i B1 tests: ``/population`` request budget + deterministic year chunking.

No network. A scripted transport answers ``/population`` from a value table; the
adapter's own client limits (``CLIENT_PIXEL_BUDGET`` / ``MAX_BODY_BYTES``) are
used to prove that an oversized or over-budget request is rejected locally and
that a combined multi-year request is split deterministically instead.
"""

from __future__ import annotations

import json
import math
import sys
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from integration.worldpop import population  # noqa: E402
from integration.worldpop.client import HttpResponse  # noqa: E402
from integration.worldpop.planner import (  # noqa: E402
    CLIENT_PIXEL_BUDGET,
    MAX_BODY_BYTES,
)

YEARS = (2020, 2021, 2022, 2023, 2024, 2025)


def _square(lon: float, lat: float, size: float = 0.01) -> dict:
    return {
        "type": "Polygon",
        "coordinates": [
            [
                (lon, lat),
                (lon + size, lat),
                (lon + size, lat + size),
                (lon, lat + size),
                (lon, lat),
            ]
        ],
    }


def _vertex_polygon(vertices: int) -> dict:
    """A circular polygon with roughly ``vertices`` points."""
    ring = [
        (
            100.0 + 0.01 * math.cos(2 * math.pi * i / vertices),
            0.01 * math.sin(2 * math.pi * i / vertices),
        )
        for i in range(vertices)
    ]
    ring.append(ring[0])
    return {"type": "Polygon", "coordinates": [ring]}


def _two_part_polygon(vertices_per_part: int) -> dict:
    """Two far-apart disjoint parts, each a big ring (chunked by vertex cap)."""

    def ring(cx: float) -> list:
        pts = [
            (
                cx + 0.01 * math.cos(2 * math.pi * i / vertices_per_part),
                0.01 * math.sin(2 * math.pi * i / vertices_per_part),
            )
            for i in range(vertices_per_part)
        ]
        pts.append(pts[0])
        return pts

    return {"type": "MultiPolygon", "coordinates": [[ring(100.0)], [ring(110.0)]]}


def _feature(adm4: str, geometry: dict) -> population.Feature:
    return population.Feature(adm4=adm4, geometry=geometry, geometry_sha256=f"sha-{adm4}")


class ScriptedTransport:
    """Answers ``/population``; records every body and scripted statuses."""

    def __init__(
        self,
        totals: list[float] | None = None,
        *,
        statuses: list[int] | None = None,
    ) -> None:
        self.calls: list[bytes] = []
        self.totals = list(totals or [42.0])
        self.statuses = list(statuses or [])

    def post(self, url: str, body: bytes, headers) -> HttpResponse:
        self.calls.append(body)
        if self.statuses:
            status = self.statuses.pop(0)
            if status != 200:
                return HttpResponse(status, json.dumps({"error": "scripted"}).encode(), {})
        payload = json.loads(body)
        total = self.totals.pop(0) if len(self.totals) > 1 else self.totals[0]
        entries = [
            {"data_year": year, "total_population": total, "population_density": 1.0}
            for year in payload["years"]
        ]
        out = {
            "area_km2": 1.0,
            "data_source": "WorldPop Global2",
            "processing_time_ms": 1,
            "years": entries,
        }
        return HttpResponse(200, json.dumps(out).encode(), {"x-request-id": "req"})

    def get(self, url: str, headers):  # pragma: no cover - unused here
        raise AssertionError("unexpected GET")


class BudgetReasonTest(unittest.TestCase):
    """Strict ``>``: exactly-at-limit passes, one-above fails."""

    def test_exactly_at_pixel_budget_passes(self) -> None:
        metrics = population.RequestMetrics(
            years=(2025,),
            vertices=10,
            pixels=CLIENT_PIXEL_BUDGET,
            estimated_body_bytes=10,
            body_bytes=10,
        )
        self.assertEqual(population.budget_reasons(metrics), {})

    def test_one_above_pixel_budget_fails(self) -> None:
        metrics = population.RequestMetrics(
            years=(2025,),
            vertices=10,
            pixels=CLIENT_PIXEL_BUDGET + 1,
            estimated_body_bytes=10,
            body_bytes=10,
        )
        self.assertEqual(population.budget_reasons(metrics), {"pixels": CLIENT_PIXEL_BUDGET})

    def test_exactly_at_body_limit_passes(self) -> None:
        metrics = population.RequestMetrics(
            years=(2025,),
            vertices=10,
            pixels=1,
            estimated_body_bytes=MAX_BODY_BYTES,
            body_bytes=MAX_BODY_BYTES,
        )
        self.assertEqual(population.budget_reasons(metrics), {})

    def test_one_above_body_limit_fails(self) -> None:
        metrics = population.RequestMetrics(
            years=(2025,),
            vertices=10,
            pixels=1,
            estimated_body_bytes=MAX_BODY_BYTES + 1,
            body_bytes=MAX_BODY_BYTES + 1,
        )
        self.assertEqual(population.budget_reasons(metrics), {"body_bytes": MAX_BODY_BYTES})


class YearChunkingTest(unittest.TestCase):
    """Deterministic split, exact behaviour at the limit, single-year refusal."""

    def test_small_polygon_keeps_one_request(self) -> None:
        geometry = _square(100.0, 0.0)
        self.assertEqual(population.plan_requests(geometry, (2020, 2021, 2022)), [(2020, 2021, 2022)])

    def test_six_years_split_under_pixel_budget(self) -> None:
        # Pixel cost scales with the year count: a ~0.4-degree box fits one year
        # but not six, so the splitter must emit several chunks.
        geometry = _square(100.0, 0.0, 0.4)
        one = population.request_metrics(geometry, YEARS[:1])
        six = population.request_metrics(geometry, YEARS)
        self.assertLessEqual(one.pixels, CLIENT_PIXEL_BUDGET)
        self.assertGreater(six.pixels, CLIENT_PIXEL_BUDGET)
        chunks = population.plan_requests(geometry, YEARS)
        self.assertGreater(len(chunks), 1)
        self.assertEqual([y for chunk in chunks for y in chunk], list(YEARS))
        for chunk in chunks:
            self.assertEqual(population.budget_reasons(population.request_metrics(geometry, chunk)), {})

    def test_single_polygon_over_pixel_budget_raises(self) -> None:
        geometry = _square(100.0, 0.0, 1.0)  # ~1° box -> single year over the pixel budget
        with self.assertRaises(population.RequestBudgetError) as ctx:
            population.plan_requests(geometry, (2020, 2021))
        self.assertIn("pixels", ctx.exception.reasons)

    def test_oversized_body_raises_before_send(self) -> None:
        # 49k vertices keeps the vertex cap but one year already exceeds the body
        # limit (~24 B/vertex), so the request is refused before it is sent.
        geometry = _vertex_polygon(49_000)
        transport = ScriptedTransport()
        client = population.PopulationClient(transport)
        with self.assertRaises(population.RequestBudgetError) as ctx:
            client.fetch(_feature("ID6403120001", geometry), (2025,))
        self.assertIn("body_bytes", ctx.exception.reasons)
        self.assertEqual(transport.calls, [], "no request is sent when over budget")


class FetchCoverageTest(unittest.TestCase):
    """Send path: chunked-by-year fetch covers every year exactly once."""

    def test_multi_year_fetch_covers_every_year_once(self) -> None:
        # A ~0.4-degree box splits six years into several requests (pixel budget);
        # the combined total must still cover every year exactly once.
        geometry = _square(100.0, 0.0, 0.4)
        transport = ScriptedTransport(totals=[10.0])
        desa = population.PopulationClient(transport).fetch(_feature("ID6210011001", geometry), YEARS)
        self.assertEqual(sorted(desa.values), list(YEARS))
        self.assertTrue(all(value == 10.0 for value in desa.values.values()))
        self.assertGreater(len(transport.calls), 1, "six years must be split into chunks")

    def test_partial_chunk_failure_carries_resolved_outcomes(self) -> None:
        # Two disjoint parts (total over the vertex cap, so chunked by part); the
        # second part's request fails 422, so part one's result must survive.
        geometry = _two_part_polygon(30_000)
        transport = ScriptedTransport(totals=[10.0], statuses=[200, 422])
        client = population.PopulationClient(transport)
        with self.assertRaises(population.PartialFailureError) as ctx:
            client.fetch(_feature("ID6501040004", geometry), YEARS)
        error = ctx.exception
        self.assertTrue(error.outcomes, "resolved observations travel with the failure")
        self.assertTrue(error.failures, "the failing part/year subset is named")
        failed_parts = {index for index, _subset, _exc in error.failures}
        # The resolved observations come only from the parts that succeeded (the
        # failure record names a part; a partial result keeps the other parts).
        self.assertEqual(failed_parts, {1})
        self.assertTrue(all(obs.values for obs in error.outcomes))

class BudgetSourcingTest(unittest.TestCase):
    """The adapter costs requests with the planner's own limits, not copies."""

    def test_limits_are_the_planner_constants(self) -> None:
        from integration.worldpop import planner

        self.assertIs(population.CLIENT_PIXEL_BUDGET, planner.CLIENT_PIXEL_BUDGET)
        self.assertIs(population.MAX_BODY_BYTES, planner.MAX_BODY_BYTES)
        self.assertIs(population.SERVER_PIXEL_CAP, planner.SERVER_PIXEL_CAP)

    def test_measured_cost_matches_the_planner_model(self) -> None:
        from integration.worldpop import planner

        geometry = _square(100.0, 0.0, 0.05)
        metrics = population.request_metrics(geometry, (2020, 2021))
        from shapely.geometry import shape

        area = abs(shape(geometry).area)  # degrees^2, only a magnitude check
        self.assertGreater(area, 0.0)
        self.assertEqual(
            metrics.estimated_body_bytes,
            planner.estimated_body_bytes(
                [population._RequestCost(vertex_count=5, pixel_cost=float(population.MIN_PART_SIZE))],
                (2020, 2021),
            ),
        )
        self.assertLessEqual(metrics.body_bytes, metrics.body_upper_bound)

    def test_planning_is_deterministic(self) -> None:
        geometry = _square(100.0, 0.0, 0.4)
        first = population.plan_requests(geometry, YEARS)
        second = population.plan_requests(geometry, YEARS)
        self.assertEqual(first, second)
        self.assertEqual([year for chunk in first for year in chunk], list(YEARS))


class ChunkedCoverageTest(unittest.TestCase):
    """A 28-part disjoint desa covers every part and year exactly once."""

    def test_twenty_eight_parts_survive_chunking_and_cover_all_years(self) -> None:
        parts = []
        for index in range(28):
            ring = [
                (
                    100.0 + 0.2 * index + 0.01 * math.cos(2 * math.pi * i / 2_600),
                    0.01 * math.sin(2 * math.pi * i / 2_600),
                )
                for i in range(2_600)
            ]
            ring.append(ring[0])
            parts.append([ring])
        geometry = {"type": "MultiPolygon", "coordinates": parts}
        chunks = population.plan_part_chunks(geometry, max_vertices=population.MAX_VERTICES)
        self.assertGreaterEqual(len(chunks), 2)
        self.assertEqual(sum(len(chunk["coordinates"]) for chunk in chunks), 28)
        for chunk in chunks:
            self.assertLessEqual(population.vertex_count(chunk), population.MAX_VERTICES)

        transport = ScriptedTransport(totals=[1.0])
        feature = _feature("ID6403120001", geometry)
        desa = population.PopulationClient(transport).fetch(feature, (2020, 2021))
        self.assertEqual(sorted(desa.values), [2020, 2021])
        # Every chunk submits exactly one request for both years, and the union
        # total sums one unit per chunk because the parts are disjoint.
        self.assertGreater(len(transport.calls), 1)
        self.assertEqual(desa.values[2020], len(transport.calls) * 1.0)
        self.assertEqual(desa.values[2021], len(transport.calls) * 1.0)
        for body in transport.calls:
            self.assertEqual(sorted(json.loads(body)["years"]), [2020, 2021])

    def test_duplicate_year_coverage_is_refused(self) -> None:
        geometry = _square(100.0, 0.0)
        observation = population.interpret(
            json.dumps(
                {
                    "area_km2": 1.0,
                    "data_source": "WorldPop Global2",
                    "years": [{"data_year": 2020, "total_population": 5.0}],
                }
            ).encode(),
            (2020,),
            request_id="r1",
        )
        # Two chunk observations covering the same year is exact for two parts…
        population.assert_single_coverage([observation, observation], (2020,), parts=2)
        with self.assertRaises(population.CoverageError):
            # …but a year requested from one part that never arrived is an omission.
            population.assert_single_coverage([observation], (2020, 2021), parts=1)
        with self.assertRaises(population.CoverageError):
            # …and one observation cannot satisfy a two-part submission.
            population.assert_single_coverage([observation], (2020,), parts=2)



def _square_for_pixels(target: int, latitude: float) -> dict:
    """A latitude-square box costing ~``target`` pixels per requested year.

    The adapter's pixel cost is the geodesic area of the bounding box times
    ``PIXELS_PER_KM2``, so the box side is solved by iteration until the model
    reports exactly ``target``. This reproduces the Phase 2h measured costs
    (105.7 M / 100.2 M / 149.3 M px per year) without any network call.
    """

    def box(d_lat: float) -> dict:
        d_lon = d_lat / math.cos(math.radians(latitude))
        ring = [
            (100.0 - d_lon, latitude - d_lat),
            (100.0 + d_lon, latitude - d_lat),
            (100.0 + d_lon, latitude + d_lat),
            (100.0 - d_lon, latitude + d_lat),
            (100.0 - d_lon, latitude - d_lat),
        ]
        return {"type": "Polygon", "coordinates": [ring]}

    d_lat = math.sqrt(target / population.PIXELS_PER_KM2) / 111.32
    geometry = box(d_lat)
    for _ in range(60):
        cost = population._geo_part_cost(geometry, "synthetic")
        if round(cost) == target:
            break
        d_lat *= math.sqrt(target / cost)
        geometry = box(d_lat)
    return geometry


#: The three villages Phase 2h measured over the client budget for two years.
PHASE2H_COSTS = {
    "ID6210011001": 105_700_000,
    "ID6404020001": 100_200_000,
    "ID6501040004": 149_300_000,
}


class Phase2hBudgetReproductionTest(unittest.TestCase):
    """Reproduce the Phase 2h per-year costs and prove every two-year POST is split.

    A two-year request for any of these villages is 211.4 M / 200.4 M / 298.6 M
    pixels, all above ``CLIENT_PIXEL_BUDGET`` (200 M). None of them may ever be
    sent: the splitter must emit single-year requests that each fit every limit.
    """

    def test_per_year_costs_match_phase2h_measurements(self) -> None:
        for adm4, expected in PHASE2H_COSTS.items():
            with self.subTest(adm4=adm4):
                geometry = _square_for_pixels(expected, 2.0)
                metrics = population.request_metrics(geometry, (2025,))
                self.assertEqual(metrics.pixels, expected)
                self.assertEqual(population.budget_reasons(metrics), {})

    def test_two_year_requests_are_over_budget_before_any_post(self) -> None:
        expected_two_year = {
            "ID6210011001": 211_400_000,
            "ID6404020001": 200_400_000,
            "ID6501040004": 298_600_000,
        }
        for adm4, expected in expected_two_year.items():
            with self.subTest(adm4=adm4):
                geometry = _square_for_pixels(PHASE2H_COSTS[adm4], 2.0)
                metrics = population.request_metrics(geometry, (2024, 2025))
                self.assertEqual(metrics.pixels, expected)
                self.assertIn("pixels", population.budget_reasons(metrics))
                # The splitter must never emit a chunk carrying both years.
                self.assertNotIn(
                    (2024, 2025), population.plan_requests(geometry, YEARS)
                )

    def test_six_year_fetch_sends_only_single_year_requests_within_every_cap(self) -> None:
        for adm4 in PHASE2H_COSTS:
            with self.subTest(adm4=adm4):
                geometry = _square_for_pixels(PHASE2H_COSTS[adm4], 2.0)
                transport = ScriptedTransport(totals=[7.0])
                desa = population.PopulationClient(transport).fetch(
                    _feature(adm4, geometry), YEARS
                )
                self.assertEqual(len(transport.calls), len(YEARS))
                seen: list[int] = []
                for body in transport.calls:
                    payload = json.loads(body)
                    self.assertEqual(len(payload["years"]), 1, "a year pair was sent")
                    metrics = population.request_metrics(
                        payload["geojson"], payload["years"]
                    )
                    self.assertEqual(population.budget_reasons(metrics), {})
                    seen.extend(payload["years"])
                self.assertEqual(sorted(seen), list(YEARS), "every year requested once")
                self.assertEqual(desa.values, {year: 7.0 for year in YEARS})

    def test_a_fitting_village_still_packs_years_into_one_request(self) -> None:
        # 12 M px/yr: six years is 72 M, well inside the budget, so a correct
        # splitter must not over-split it into six requests.
        geometry = _square_for_pixels(12_000_000, 2.0)
        self.assertEqual(population.plan_requests(geometry, YEARS), [YEARS])
        transport = ScriptedTransport(totals=[3.0])
        population.PopulationClient(transport).fetch(
            _feature("ID1101022001", geometry), YEARS
        )
        self.assertEqual(len(transport.calls), 1)


class PartBudgetTest(unittest.TestCase):
    """``plan_budget_chunks`` sizes one year per chunk; the year split is separate."""

    def test_chunks_are_sized_for_one_year_not_the_year_count(self) -> None:
        # Two adjacent 90 M px parts: together one year costs 180 M (fits), two
        # years cost 360 M (does not). The part planner must therefore keep them
        # together — a per-year budget is *not* divided by the year count — and
        # the year planner must emit one request per year.
        first = _square_for_pixels(90_000_000, 2.0)
        width = 2 * (max(lon for lon, _ in first["coordinates"][0]) - 100.0)
        ring = [(lon + width, lat) for lon, lat in first["coordinates"][0]]
        geometry = {"type": "MultiPolygon", "coordinates": [first["coordinates"], [ring]]}
        chunks = population.plan_budget_chunks(geometry, YEARS)
        self.assertEqual(len(chunks), 1, "one year per chunk needs no part split")
        one_year = population.request_metrics(chunks[0], (2025,))
        self.assertEqual(population.budget_reasons(one_year), {})
        self.assertEqual(
            population.plan_requests(chunks[0], YEARS), [(year,) for year in YEARS]
        )

    def test_part_alone_over_the_pixel_budget_raises_before_send(self) -> None:
        geometry = _square_for_pixels(CLIENT_PIXEL_BUDGET + 10_000_000, 2.0)
        multi = {"type": "MultiPolygon", "coordinates": [geometry["coordinates"]]}
        with self.assertRaises(population.RequestBudgetError) as ctx:
            population.plan_budget_chunks(multi, YEARS)
        self.assertIn("pixels", ctx.exception.reasons)
        transport = ScriptedTransport()
        with self.assertRaises(population.PopulationError):
            population.PopulationClient(transport).fetch(
                _feature("ID9999999999", multi), YEARS
            )
        self.assertEqual(transport.calls, [], "no request is sent when over budget")

if __name__ == "__main__":
    unittest.main()
