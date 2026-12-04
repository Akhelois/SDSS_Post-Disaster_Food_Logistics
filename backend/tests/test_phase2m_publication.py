"""Phase 2m F1 tests: staged publication is a **union**, never a whole swap.

Every case builds a throwaway store under ``tempfile`` and drives
``IntegrationStore.publish_union`` / ``publish_batch`` with synthetic WorldPop
rows. Nothing reads or writes ``integration_store/``, no network is touched and
no model is imported.

The blockers under test:

* ``publish_union`` accumulates rows across batches keyed by
  ``admin_code + source + year`` — publishing 2020 then 2021 must retain 2020.
* An identical re-delivery is a no-op (``skipped_duplicate``) and is never
  counted as new coverage.
* A contradiction (same key, same release, same geometry, different value) is
  refused with both rows reported and the published file byte-identical.
* A *supersession* (same key, different release or redrawn boundary) is
  published, reported in ``superseded``, and the previous document is backed up.
* ``publish_batch`` keeps its whole-document contract and records every dropped
  key as ``replaced_conflicts``.
* A legacy document with no ``batch_id`` can still be unioned into.
* The real Sepatin records (copied verbatim into a temp store) survive a later
  union that adds a different village. The 2020-2023 rows are a byte-for-byte
  fixture; the live store also carries a 2025 row joined through a union, so the
  preservation case derives the expected years from the copy instead of pinning
  a row count that the store may legitimately grow past.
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

from integration.paths import StorePaths  # noqa: E402
from integration.registry import DesaRecord, DesaRegistry  # noqa: E402
from integration.sources import get_spec  # noqa: E402
from integration.store import IntegrationStore, document_hash  # noqa: E402

DATASET = "fact_population"

# The 2020-2023 Sepatin records fixed at publication time; the live store also
# carries a unioned 2025 row (see SepatinPreservationTest).
SEPATIN = "ID6403120001"
NEIGHBOUR_CODES = ("ID6403120002", "ID6403120003")
CODES = (SEPATIN,) + NEIGHBOUR_CODES

SEPATIN_GEOMETRY_SHA = "6e3d7d0ec2ba7137fc9707328cdf9bbb642a0bb616ee86a960141ea06e4ab9ab"
SEPATIN_ROWS = [
    {"admin_code": SEPATIN, "year": year, "value": value}
    for year, value in ((2020, 3231.9), (2021, 3249.8), (2022, 3261.73), (2023, 3279.87))
]

DOC_PROVENANCE = {
    "dataset_version": "WorldPop Global2 R2025A_100m",
    "importer": "integration.worldpop",
    "unit": "people",
    "license": "CC BY 4.0",
    "license_url": "https://creativecommons.org/licenses/by/4.0/",
    "citation_doi": "10.5258/SOTON/WP00839",
    "release": "R2025A_100m",
    "resolution_m": 100,
    "endpoint": "https://api.worldpop.org/v3/batch",
    "source": "worldpop",
}

ROW_PROVENANCE = {
    "release": "R2025A_100m",
    "retrieved_at_utc": "2026-11-26T14:00:40+00:00",
    "endpoint": "https://api.worldpop.org/v3/batch",
    "response_sha256": "a" * 64,
    "geometry_sha256": SEPATIN_GEOMETRY_SHA,
    "boundary_vintage": "validOn 2020-04-01",
    "population_status": "estimated",
}


def _registry() -> DesaRegistry:
    return DesaRegistry(
        [
            DesaRecord(code, code[:7], code[:6], code[:4], "ID", f"Desa {i}", "Kec", "Kab", "Aceh")
            for i, code in enumerate(CODES)
        ]
    )


def pop_row(
    adm4: str = SEPATIN,
    year: int = 2020,
    value: float = 3231.9,
    *,
    geometry_sha256: str | None = None,
    **extra,
) -> dict:
    row = {
        "adm4": adm4,
        "year": year,
        "value": value,
        "source": "worldpop",
        "unit": "people",
    }
    row.update(ROW_PROVENANCE)
    if geometry_sha256 is not None:
        row["geometry_sha256"] = geometry_sha256
    row.update(extra)
    return row


def sepatin_rows(**extra) -> list[dict]:
    return [pop_row(year=row["year"], value=row["value"], **extra) for row in SEPATIN_ROWS]


class UnionCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="p2m-pub-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.paths = StorePaths.at(self.root / "store").ensure()
        self.store = IntegrationStore(self.paths, registry=_registry())
        self.spec = get_spec(DATASET)
        self.published_file = self.paths.published_file(DATASET)

    # -- helpers ---------------------------------------------------------
    def stage(self, rows, provenance=None):
        return self.store.stage_rows(
            DATASET, rows, source="worldpop", provenance=dict(provenance or DOC_PROVENANCE)
        )

    def publish_union(self, rows, *, provenance=None):
        batch = self.stage(rows, provenance=provenance)
        result = self.store.validate_batch(batch, self.spec)
        return self.store.publish_union(batch, self.spec, result)

    def publish_batch(self, rows, *, force=False):
        batch = self.stage(rows)
        result = self.store.validate_batch(batch, self.spec)
        return self.store.publish_batch(batch, self.spec, result, force=force)

    def keys(self) -> set[tuple]:
        document = self.store.read_published(DATASET) or {}
        spec = self.spec
        return {
            tuple(str(row[field]) for field in spec.primary_key)
            for row in document.get("rows", [])
        }

    def bytes_now(self) -> bytes:
        return self.published_file.read_bytes()

    def rehash(self) -> str:
        return hashlib.sha256(self.bytes_now()).hexdigest()


class UnionAccumulationTest(UnionCase):
    def test_publishing_a_later_year_retains_the_earlier_one(self) -> None:
        first = self.publish_union([pop_row(year=2020)])
        self.assertEqual(first.status, "success", first.error)
        self.assertEqual(self.keys(), {(SEPATIN, "worldpop", "2020")})

        second = self.publish_union([pop_row(year=2021, value=3249.8)])
        self.assertEqual(second.status, "success", second.error)
        self.assertEqual(
            self.keys(),
            {(SEPATIN, "worldpop", "2020"), (SEPATIN, "worldpop", "2021")},
            "the 2020 row must survive a 2021 union",
        )
        self.assertEqual(second.details["union"]["added"], 1)
        self.assertEqual(second.details["union"]["merged_rows"], 2)

    def test_two_villages_of_one_year_are_both_kept(self) -> None:
        self.publish_union([pop_row(adm4=NEIGHBOUR_CODES[0], year=2024, value=100.0)])
        run = self.publish_union([pop_row(adm4=NEIGHBOUR_CODES[1], year=2024, value=200.0)])
        self.assertEqual(run.status, "success", run.error)
        self.assertEqual(
            self.keys(),
            {(NEIGHBOUR_CODES[0], "worldpop", "2024"), (NEIGHBOUR_CODES[1], "worldpop", "2024")},
        )

    def test_a_subset_republication_is_a_no_op(self) -> None:
        self.publish_union(sepatin_rows())
        before = self.rehash()

        again = self.publish_union([pop_row(year=2021, value=3249.8)])
        self.assertEqual(again.status, "skipped_duplicate", again.error)
        self.assertEqual(self.rehash(), before, "an identical union must not rewrite a byte")
        self.assertEqual(again.details["union"]["identical"], 1)

    def test_identical_redelivery_under_new_acquisition_metadata_is_not_conflict(self) -> None:
        self.publish_union([pop_row(year=2020)])
        run = self.publish_union(
            [pop_row(year=2020, request_id="new-request", retrieved_at_utc="2030-01-01T00:00:00+00:00")]
        )
        # Every value-bearing field matched the published row, so nothing merges.
        self.assertEqual(run.status, "skipped_duplicate", run.error)
        self.assertEqual(run.details["union"]["conflicts"], 0)

    def test_union_writes_recomputable_hashes_and_union_block(self) -> None:
        run = self.publish_union(sepatin_rows())
        self.assertEqual(run.status, "success", run.error)
        document = json.loads(self.bytes_now())
        meta = document["meta"]
        self.assertEqual(meta["document_sha256"], document_hash(document))
        self.assertEqual(meta["union"]["mode"], "union")
        self.assertEqual(meta["union"]["merged_rows"], 4)
        self.assertEqual(meta["rows"], 4)


class ConflictPolicyTest(UnionCase):
    def test_changed_value_same_release_and_geometry_is_refused(self) -> None:
        self.publish_union([pop_row(year=2020, value=3231.9)])
        before = self.rehash()

        run = self.publish_union([pop_row(year=2020, value=9999.0)])
        self.assertEqual(run.status, "rejected", run.error)
        self.assertIn("union conflict", run.error)
        self.assertEqual(run.details["union"]["conflicts"], 1)
        detail = run.details["union"]["conflict_detail"][0]
        self.assertEqual(detail["key"], f"{SEPATIN}/worldpop/2020")
        self.assertEqual(detail["previous"]["value"], 3231.9)
        self.assertEqual(detail["incoming"]["value"], 9999.0)
        self.assertEqual(self.rehash(), before, "a refused union leaves the document untouched")

    def test_new_release_supersedes_and_backs_up_the_previous_document(self) -> None:
        self.publish_union([pop_row(year=2020, value=3231.9)])
        previous = json.loads(self.bytes_now())

        run = self.publish_union([pop_row(year=2020, value=3300.0, release="R2026A_100m")])
        self.assertEqual(run.status, "success", run.error)
        self.assertEqual(run.details["union"]["superseded"], 1)
        self.assertEqual(run.details["union"]["superseded_keys"], [f"{SEPATIN}/worldpop/2020"])
        self.assertEqual(run.details["superseded_keys"], [f"{SEPATIN}/worldpop/2020"])
        self.assertNotEqual(run.details["backup"], "", "the replaced document is backed up")

        backup = self.paths.backup_dir(DATASET) / run.details["backup"]
        self.assertEqual(json.loads(backup.read_text(encoding="utf-8")), previous)

        document = json.loads(self.bytes_now())
        self.assertEqual(document["rows"][0]["value"], 3300.0)
        self.assertEqual(document["rows"][0]["release"], "R2026A_100m")

    def test_redrawn_boundary_supersedes(self) -> None:
        self.publish_union([pop_row(year=2020, value=3231.9)])
        run = self.publish_union([pop_row(year=2020, value=3307.5, geometry_sha256="b" * 64)])
        self.assertEqual(run.status, "success", run.error)
        self.assertEqual(run.details["union"]["superseded"], 1)
        self.assertEqual(run.details["union"]["superseded_detail"][0]["reasons"], ["geometry_sha256"])

    def test_replace_mode_still_swaps_and_records_dropped_keys(self) -> None:
        self.publish_union([pop_row(year=2020), pop_row(year=2021, value=3249.8)])
        run = self.publish_batch([pop_row(year=2020, value=3231.9)])
        self.assertEqual(run.status, "success", run.error)
        self.assertEqual(run.details["mode"], "replace")
        self.assertEqual(run.details["replaced_conflicts"], 1, "the dropped 2021 key is recorded")
        self.assertEqual(run.details["superseded_keys"], [f"{SEPATIN}/worldpop/2021"])
        self.assertEqual(
            self.keys(), {(SEPATIN, "worldpop", "2020")}, "replace is a whole-document swap"
        )


class AtomicityTest(UnionCase):
    def test_additional_overwrite_flag_is_the_only_way_past_a_conflict(self) -> None:
        self.publish_union([pop_row(year=2020, value=3231.9)])
        batch = self.stage([pop_row(year=2020, value=9999.0)])
        result = self.store.validate_batch(batch, self.spec)

        refused = self.store._publish(
            batch,
            self.spec,
            result,
            union=True,
            actor="",
            allow_empty=False,
            force=True,
            expected_keys=None,
            nodata_keys=None,
            ledger_report=None,
            ledger_ref=None,
            allow_partial=False,
            allow_conflict_overwrite=False,
        )
        self.assertEqual(refused.status, "rejected", refused.error)

        accepted = self.store._publish(
            batch,
            self.spec,
            result,
            union=True,
            actor="",
            allow_empty=False,
            force=True,
            expected_keys=None,
            nodata_keys=None,
            ledger_report=None,
            ledger_ref=None,
            allow_partial=False,
            allow_conflict_overwrite=True,
        )
        self.assertEqual(accepted.status, "success", accepted.error)
        document = json.loads(self.bytes_now())
        self.assertEqual(document["rows"][0]["value"], 9999.0)

    def test_coverage_gate_rejects_a_shortfall_without_allow_partial(self) -> None:
        batch = self.stage([pop_row(year=2020)])
        result = self.store.validate_batch(batch, self.spec)
        run = self.store.publish_union(batch, self.spec, result, expected_keys=4)
        self.assertEqual(run.status, "rejected", run.error)
        self.assertIn("partial", run.error)
        self.assertFalse(self.published_file.exists(), "a refused first publication writes nothing")


class LegacyDocumentTest(UnionCase):
    def _seed_legacy(self, rows: list[dict]) -> None:
        """Write a pre-F1 document with no ``batch_id`` and no union block."""
        document = {
            "meta": {
                "format_version": "2b.1",
                "dataset": DATASET,
                "spec": {"primary_key": list(self.spec.primary_key)},
                "source": "worldpop",
                "provenance": dict(DOC_PROVENANCE),
                "rows": len(rows),
                "payload_sha256": "",
                "coverage": {"status": "complete"},
            },
            "rows": rows,
        }
        document["meta"]["document_sha256"] = document_hash(document)
        self.published_file.parent.mkdir(parents=True, exist_ok=True)
        self.published_file.write_text(
            json.dumps(document, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8"
        )

    def legacy_rows(self) -> list[dict]:
        rows = []
        for row in SEPATIN_ROWS:
            merged = pop_row(year=row["year"], value=row["value"])
            merged["admin_code"] = SEPATIN
            merged.pop("adm4", None)
            rows.append(merged)
        return rows

    def test_union_into_a_document_without_a_batch_id(self) -> None:
        self._seed_legacy(self.legacy_rows())
        run = self.publish_union([pop_row(adm4=NEIGHBOUR_CODES[0], year=2024, value=123.0)])
        self.assertEqual(run.status, "success", run.error)
        self.assertEqual(run.details["previous_batch"], None, "a legacy document names no batch")
        self.assertEqual(len(self.keys()), 5, "the four legacy keys are retained")

    def test_legacy_backup_is_named_legacy(self) -> None:
        self._seed_legacy(self.legacy_rows())
        run = self.publish_union([pop_row(adm4=NEIGHBOUR_CODES[0], year=2024, value=123.0)])
        self.assertEqual(run.details["backup"], "legacy.json")


class SepatinPreservationTest(UnionCase):
    """The Sepatin records must survive on a simulated copy of the real store.

    The store legitimately grows: the four 2020-2023 rows were fixed at
    publication, and a later WorldPop union added the 2025 row. The invariant is
    *preservation*, not a frozen row count — every Sepatin year in the copy must
    still be there, byte for byte, after a union that touches another village.
    """

    def seed_real_store_copy(self) -> list[dict]:
        source = BACKEND_DIR / "integration_store" / "published" / "fact_population.json"
        if not source.exists():
            self.skipTest("real published document is not present")
        document = json.loads(source.read_text(encoding="utf-8"))
        sepatin = [row for row in document["rows"] if row.get("admin_code") == SEPATIN]
        self.assertGreaterEqual(len(sepatin), 4, "the real store lost a Sepatin row")
        self.published_file.parent.mkdir(parents=True, exist_ok=True)
        self.published_file.write_bytes(source.read_bytes())
        return sepatin

    def test_a_later_union_keeps_sepatin_rows_byte_for_byte(self) -> None:
        sepatin = self.seed_real_store_copy()
        before = {row["year"]: row for row in sepatin}

        run = self.publish_union([pop_row(adm4=NEIGHBOUR_CODES[0], year=2024, value=87.5)])
        self.assertEqual(run.status, "success", run.error)

        document = json.loads(self.bytes_now())
        after = {row["year"]: row for row in document["rows"] if row.get("admin_code") == SEPATIN}
        self.assertEqual(sorted(after), sorted(before), "no Sepatin year is lost")
        for year, row in before.items():
            self.assertEqual(after[year], row, f"Sepatin {year} is unchanged")
