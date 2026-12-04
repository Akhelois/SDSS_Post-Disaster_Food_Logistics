"""Phase 2c tests: the WorldPop ``/population`` adapter for over-vertex desas.

Synthetic fixtures only: geometry, registry records, and API bodies are built in
memory. No test issues a network request, reads project data, or writes outside
its temporary store. The one real-file test is read-only and skips when the
boundary parquet is unavailable.

These are fixture tests. They prove the adapter's contract and publication
gating; they do **not** prove a live WorldPop result (that is an operator
decision, see docs/PHASE2C_NEXT_STEPS.md).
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

from integration.paths import StorePaths  # noqa: E402
from integration.registry import DesaRecord, DesaRegistry  # noqa: E402
from integration.sources import get_spec  # noqa: E402
from integration.store import IntegrationStore  # noqa: E402
from integration.worldpop import identity, population as wp  # noqa: E402

SEPATIN = "ID6403120001"
NEIGHBOUR = "ID6403120002"

DESA = [
    DesaRecord(SEPATIN, "ID6403120", "ID6403", "ID64", "ID", "Sepatin", "Anggana", "Kutai Kartanegara", "Kalimantan Timur"),
    DesaRecord(NEIGHBOUR, "ID6403120", "ID6403", "ID64", "ID", "Sidomulyo", "Anggana", "Kutai Kartanegara", "Kalimantan Timur"),
]


def _square(lon: float, lat: float, side: float = 0.01) -> list:
    return [
        [
            [lon, lat],
            [lon + side, lat],
            [lon + side, lat + side],
            [lon, lat + side],
            [lon, lat],
        ]
    ]


def _part(lon: float, lat: float) -> list:
    return _square(lon, lat)


def _multi(n_parts: int, *, verts_per_part: int = 5) -> dict:
    """A synthetic MultiPolygon of ``n_parts`` disjoint squares."""
    return {
        "type": "MultiPolygon",
        "coordinates": [_part(110.0 + i * 0.05, 0.0) for i in range(n_parts)],
    }


def _big_part(n_ring_points: int) -> list:
    """One ring with ``n_ring_points`` vertices (closed)."""
    ring = [[110.0 + i * 1e-5, 0.0] for i in range(n_ring_points)]
    ring.append(ring[0])
    return [ring]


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


def _body(year: int, value: float, *, data_source: str = "WorldPop Global2") -> bytes:
    return json.dumps(
        {
            "total_population": value,
            "area_km2": 12.5,
            "population_density": value / 12.5,
            "data_year": year,
            "data_source": data_source,
            "processing_time_ms": 3,
        },
        separators=(",", ":"),
    ).encode("utf-8")


def _years_body(values: dict[int, float | None]) -> bytes:
    return json.dumps(
        {
            "area_km2": 12.5,
            "data_source": "WorldPop Global2",
            "processing_time_ms": 4,
            "years": [
                {
                    "data_year": y,
                    "total_population": (v if v is not None else 0),
                    "population_density": 1.0,
                }
                for y, v in values.items()
            ],
        },
        separators=(",", ":"),
    ).encode("utf-8")


class _Response:
    def __init__(self, status: int, body: bytes, headers: dict | None = None):
        self.status = status
        self.body = body
        self.headers = headers or {}


class _Transport:
    """Records requests and replays queued responses in order."""

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls: list[tuple] = []

    def post(self, url, body, headers):
        self.calls.append((url, body, headers))
        return self._responses.pop(0)

    def get(self, url, headers):  # pragma: no cover - unused
        raise AssertionError("adapter must not GET")


class PartChunkPlanTest(unittest.TestCase):
    def test_splits_over_cap_preserving_every_part(self):
        geom = _multi(6)
        # Force a tiny cap so a 6-part polygon must split.
        geom["coordinates"] = [_part(110.0 + i * 0.05, 0.0) for i in range(6)]
        chunks = wp.plan_part_chunks(geom, max_vertices=12)  # 2 parts * 5 verts each
        self.assertEqual(len(chunks), 3)
        self.assertEqual(sum(len(c["coordinates"]) for c in chunks), 6)
        for chunk in chunks:
            self.assertLessEqual(wp.vertex_count(chunk), 12)

    def test_single_part_over_cap_refused_not_simplified(self):
        geom = {"type": "MultiPolygon", "coordinates": [_big_part(80)]}
        with self.assertRaises(wp.PopulationError):
            wp.plan_part_chunks(geom, max_vertices=50)

    def test_non_multipolygon_rejected(self):
        with self.assertRaises(wp.PopulationError):
            wp.plan_part_chunks({"type": "Polygon", "coordinates": _square(110, 0)})


class InterpretTest(unittest.TestCase):
    def test_single_year(self):
        obs = wp.interpret(_body(2020, 1234.5), [2020])
        self.assertEqual(obs.values, {2020: 1234.5})
        self.assertEqual(obs.data_source, "WorldPop Global2")

    def test_multi_year(self):
        obs = wp.interpret(_years_body({2015: 10.0, 2020: 20.0}), [2015, 2020])
        self.assertEqual(obs.values, {2015: 10.0, 2020: 20.0})

    def test_missing_year_is_coverage_error(self):
        with self.assertRaises(wp.CoverageError):
            wp.interpret(_years_body({2015: 10.0}), [2015, 2020])

    def test_unexpected_year_is_coverage_error(self):
        with self.assertRaises(wp.CoverageError):
            wp.interpret(_body(2019, 1.0), [2020])

    def test_duplicate_year_is_coverage_error(self):
        body = json.dumps(
            {
                "area_km2": 1.0,
                "data_source": "WorldPop Global2",
                "processing_time_ms": 1,
                "years": [
                    {"data_year": 2020, "total_population": 1.0, "population_density": 1.0},
                    {"data_year": 2020, "total_population": 2.0, "population_density": 1.0},
                ],
            }
        ).encode("utf-8")
        with self.assertRaises(wp.CoverageError):
            wp.interpret(body, [2020])

    def test_missing_data_source_rejected(self):
        body = json.dumps(
            {"total_population": 1.0, "area_km2": 1.0, "data_year": 2020, "processing_time_ms": 1}
        ).encode("utf-8")
        with self.assertRaises(wp.PopulationError):
            wp.interpret(body, [2020])

    def test_null_total_is_preserved_not_zero(self):
        body = json.dumps(
            {
                "total_population": None,
                "area_km2": 1.0,
                "data_year": 2020,
                "data_source": "WorldPop Global2",
                "processing_time_ms": 1,
            }
        ).encode("utf-8")
        obs = wp.interpret(body, [2020])
        self.assertIsNone(obs.values[2020])

    def test_invalid_year_rejected(self):
        with self.assertRaises(wp.PopulationError):
            wp.validate_years([2014])

    def test_too_many_years_rejected(self):
        with self.assertRaises(wp.PopulationError):
            wp.validate_years(list(range(2015, 2032)))


class DocumentProvenanceAcquisitionTest(unittest.TestCase):
    """The document endpoint must never misattribute the acquisition path."""

    def setUp(self):
        self.release = _release()
        self.population_endpoint = wp.ENDPOINT
        self.batch_endpoint = identity.BATCH_ENDPOINT

    def test_batch_path_default(self):
        block = self.release.document_provenance()
        self.assertEqual(block["endpoint"], self.batch_endpoint)
        self.assertEqual(block["acquisition_endpoints"], [self.batch_endpoint])

    def test_batch_path_explicit(self):
        block = self.release.document_provenance(
            acquisition_endpoints=[self.batch_endpoint]
        )
        self.assertEqual(block["endpoint"], self.batch_endpoint)
        self.assertEqual(block["acquisition_endpoints"], [self.batch_endpoint])

    def test_population_path_does_not_claim_batch(self):
        geom = _multi(2)
        feature = wp.Feature(SEPATIN, geom, identity.geometry_sha256(geom))
        obs = wp.interpret(_body(2020, 10.0), [2020], retrieved_at=identity.utc_now())
        desa = wp.combine(feature, [obs], derivation=wp.DERIVATION_SINGLE, parts_disjoint=True)
        block = desa.document_provenance(self.release)
        self.assertEqual(block["endpoint"], self.population_endpoint)
        self.assertEqual(block["acquisition_endpoints"], [self.population_endpoint])
        self.assertNotEqual(block["endpoint"], self.batch_endpoint)

    def test_mixed_paths_record_both_and_claim_neither(self):
        block = self.release.document_provenance(
            acquisition_endpoints=[self.batch_endpoint, self.population_endpoint]
        )
        self.assertIsNone(block["endpoint"])
        self.assertEqual(
            block["acquisition_endpoints"],
            sorted([self.batch_endpoint, self.population_endpoint]),
        )

    def test_empty_acquisition_set_is_refused(self):
        with self.assertRaises(identity.IdentityError):
            self.release.document_provenance(acquisition_endpoints=[])

    def test_release_and_catalogue_fields_preserved(self):
        made = identity.Release(
            release="R2025A",
            resolution_m=100,
            dataset=identity.DATASET,
            licence_name="CC BY 4.0",
            licence_url="https://creativecommons.org/licenses/by/4.0/",
            citation_doi="10.5258/SOTON/WP00839",
            years=(2020,),
            catalogue_retrieved_at="2026-11-26T14:03:45+00:00",
            catalogue_sha256=(
                "7baa867d11302efe4681ec262325381e0b48ca5c5cc9ed0c7fc04993b60a9ab6"
            ),
        )
        block = made.document_provenance(acquisition_endpoints=[self.population_endpoint])
        self.assertEqual(block["release"], "R2025A_100m")
        self.assertEqual(block["citation_doi"], "10.5258/SOTON/WP00839")
        self.assertEqual(block["catalogue_retrieved_at_utc"], "2026-11-26T14:03:45+00:00")
        self.assertEqual(block["catalog_endpoint"], identity.CATALOG_ENDPOINT)
        self.assertEqual(block["release_identity_source"], "catalogue_snapshot")


class CombineTest(unittest.TestCase):
    def _feature(self) -> wp.Feature:
        geom = _multi(2)
        return wp.Feature(SEPATIN, geom, identity.geometry_sha256(geom))

    def test_disjoint_chunks_sum_exactly(self):
        feature = self._feature()
        obs = [
            wp.interpret(_body(2020, 100.0), [2020], retrieved_at=identity.utc_now()),
            wp.interpret(_body(2020, 23.0), [2020], retrieved_at=identity.utc_now()),
        ]
        result = wp.combine(feature, obs, derivation=wp.DERIVATION_CHUNKED, parts_disjoint=True)
        self.assertEqual(result.values[2020], 123.0)

    def test_overlap_refused(self):
        feature = self._feature()
        obs = [wp.interpret(_body(2020, 1.0), [2020]), wp.interpret(_body(2020, 2.0), [2020])]
        with self.assertRaises(wp.DisjointnessError):
            wp.combine(feature, obs, derivation=wp.DERIVATION_CHUNKED, parts_disjoint=False)

    def test_none_in_any_chunk_makes_year_missing(self):
        feature = self._feature()
        obs = [wp.interpret(_body(2020, 5.0), [2020]), wp.interpret(_body(2020, 7.0), [2020])]
        obs[1] = wp.Observation(
            values={2020: None},
            data_source=obs[1].data_source,
            area_km2=obs[1].area_km2,
            response_sha256=obs[1].response_sha256,
            retrieved_at=obs[1].retrieved_at,
        )
        result = wp.combine(feature, obs, derivation=wp.DERIVATION_CHUNKED, parts_disjoint=True)
        self.assertIsNone(result.values[2020])

    def test_single_request_uses_single_derivation(self):
        feature = self._feature()
        transport = _Transport([_Response(200, _body(2020, 42.0))])
        client = wp.PopulationClient(transport, clock=identity.utc_now)
        result = client.fetch(feature, [2020])
        self.assertEqual(result.derivation, wp.DERIVATION_SINGLE)
        self.assertEqual(result.values[2020], 42.0)

    def test_over_cap_geometry_issues_chunked_requests(self):
        # Four disjoint parts (offset squares) so the per-part sum is exact.
        geom = {
            "type": "MultiPolygon",
            "coordinates": [_part(110.0 + i * 0.05, 0.0) for i in range(4)],
        }
        feature = wp.Feature(SEPATIN, geom, identity.geometry_sha256(geom))
        # Each request covers one chunk; sizes picked so 4 parts split into >1.
        transport = _Transport([_Response(200, _body(2020, 10.0)), _Response(200, _body(2020, 5.0))])
        original_cap = wp.MAX_VERTICES
        try:
            wp.MAX_VERTICES = 10  # 3 parts * 5 verts each -> 2 chunks (3 + 1)
            client = wp.PopulationClient(transport, clock=identity.utc_now)
            result = client.fetch(feature, [2020])
        finally:
            wp.MAX_VERTICES = original_cap
        self.assertEqual(result.derivation, wp.DERIVATION_CHUNKED)
        self.assertEqual(result.values[2020], 15.0)
        self.assertEqual(len(transport.calls), 2)


class PublicationGateTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="p2c-test-")
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.paths = StorePaths.at(root / "store").ensure()
        self.registry = DesaRegistry(DESA)
        self.store = IntegrationStore(self.paths, registry=self.registry)
        self.spec = get_spec("fact_population")
        self.release = _release()

    def _rows(self, years=(2020,), value=100.0):
        geom = _multi(2)
        feature = wp.Feature(SEPATIN, geom, identity.geometry_sha256(geom))
        obs = [wp.interpret(_body(y, value), [y], retrieved_at=identity.utc_now()) for y in years]
        result = wp.combine(feature, obs, derivation=wp.DERIVATION_SINGLE, parts_disjoint=True)
        return result.rows(self.release, valid_on="2020-04-01"), result

    def _import_population(self, rows):
        """Publish rows using the ``/population`` acquisition path metadata."""
        geom = _multi(2)
        feature = wp.Feature(SEPATIN, geom, identity.geometry_sha256(geom))
        obs = wp.interpret(_body(2020, 1.0), [2020], retrieved_at=identity.utc_now())
        desa = wp.combine(feature, [obs], derivation=wp.DERIVATION_SINGLE, parts_disjoint=True)
        return self._import(rows, provenance=desa.document_provenance(self.release))

    def _import(self, rows, *, provenance=None):
        provenance = provenance or {
            **self.release.document_provenance(),
            "dataset_version": self.release.document_provenance()["dataset_version"],
        }
        batch = self.store.stage_rows(
            "fact_population", rows, source="worldpop", provenance=provenance
        )
        result = self.store.validate_batch(batch, self.spec)
        run = self.store.publish_batch(batch, self.spec, result)
        return batch, result, run

    def test_valid_rows_publish(self):
        rows, _ = self._rows(years=(2020, 2021))
        _, result, run = self._import(rows)
        self.assertTrue(result.publishable, msg=[e.message for e in result.errors])
        self.assertEqual(run.status, "success")
        published = self.store.read_published("fact_population")
        self.assertEqual(len(published["rows"]), 2)
        for row in published["rows"]:
            self.assertEqual(row["endpoint"], wp.ENDPOINT)
            self.assertEqual(row["derivation"], wp.DERIVATION_SINGLE)
            self.assertEqual(row["population_status"], "estimated")
            self.assertEqual(row["unit"], "people")

    def test_population_path_end_to_end_provenance(self):
        rows, _ = self._rows(years=(2020, 2021))
        _, result, run = self._import_population(rows)
        self.assertTrue(result.publishable, msg=[e.message for e in result.errors])
        self.assertEqual(run.status, "success")
        document = self.store.read_published("fact_population")
        provenance = document["meta"]["provenance"]
        self.assertEqual(provenance["endpoint"], wp.ENDPOINT)
        self.assertEqual(provenance["acquisition_endpoints"], [wp.ENDPOINT])
        self.assertNotIn(identity.BATCH_ENDPOINT, provenance["acquisition_endpoints"])
        for row in document["rows"]:
            self.assertEqual(row["endpoint"], wp.ENDPOINT)

    def test_missing_provenance_field_rejected(self):
        rows, _ = self._rows()
        for row in rows:
            del row["response_sha256"]
        _, result, run = self._import(rows)
        self.assertFalse(result.publishable)
        self.assertEqual(run.status, "rejected")

    def test_invalid_admin_code_rejected(self):
        rows, _ = self._rows()
        rows[0]["adm4"] = "ID6403129999"  # not in registry
        _, result, _ = self._import(rows)
        self.assertFalse(result.publishable)

    def test_duplicate_year_rejected(self):
        rows, _ = self._rows()
        rows.append(dict(rows[0]))
        _, result, _ = self._import(rows)
        self.assertFalse(result.publishable)
        self.assertGreaterEqual(result.duplicates, 1)

    def test_wrong_unit_rejected(self):
        rows, _ = self._rows()
        rows[0]["unit"] = "persons"
        _, result, _ = self._import(rows)
        self.assertFalse(result.publishable)

    def test_empty_batch_rejected(self):
        _, result, run = self._import([])
        self.assertEqual(run.status, "rejected")

    def test_deterministic_rows(self):
        rows_a, result_a = self._rows(years=(2020, 2021))
        rows_b, result_b = self._rows(years=(2020, 2021))
        self.assertEqual(result_a.response_sha256, result_b.response_sha256)
        self.assertEqual(rows_a, rows_b)


@unittest.skipUnless(
    (BACKEND_DIR / "data" / "batas_desa" / "IDN_Final_WGS84.parquet").exists(),
    "boundary parquet not present",
)
class RealSepatinGeometryTest(unittest.TestCase):
    """Read-only check against the real boundary: disjointness + chunk fit."""

    def test_sepatin_parts_are_disjoint_and_chunkable(self):
        import pandas as pd
        from shapely import wkb
        from shapely.geometry import mapping

        df = pd.read_parquet(BACKEND_DIR / "data" / "batas_desa" / "IDN_Final_WGS84.parquet")
        row = df[df["ADM4_PCODE"] == SEPATIN].iloc[0]
        geom = wkb.loads(row["geometry"])
        parts = list(geom.geoms)
        # Pairwise overlap must be zero for the exact-sum path to hold.
        for i in range(len(parts)):
            for j in range(i + 1, len(parts)):
                self.assertEqual(parts[i].intersection(parts[j]).area, 0.0)
        chunks = wp.plan_part_chunks(mapping(geom))
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(wp.vertex_count(chunk), wp.MAX_VERTICES)
        self.assertEqual(sum(len(c["coordinates"]) for c in chunks), len(parts))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
