"""Phase 2AE: legacy retraction plus dynamic per-level SADD coverage.

What these tests prove:

* a batch whose rows were bound to the wrong ``adm4`` can be **corrected**:
  republishing the same bytes under ``allow_reimport`` yields rows bound to the
  crosswalk-VERIFIED ``adm4`` only;
* the wrong publication can be **retracted**: its rows leave the document, the
  exact prior bytes survive as a verified backup, an audit line records why,
  and a ``meta.retractions`` tombstone survives the next successful publish;
* ``region_catalog.coverage`` keeps admin levels separate, marks an absent
  level ``unavailable`` (never ``0``), and never files a coarser code under a
  village;
* ``needs_view`` exposes ``level``/``granularity``/``provenance`` on both the
  overview and a single village, and a coarser row never appears in a village.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.fixtures import KEMENDAGRI_A, StoreCase
from tests.test_phase2v_needs_downstream import sadd_payload

from integration import needs_view, region_catalog
from integration.region_hierarchy import RegionHierarchy
from integration.inalogpal_sadd import batch as sadd_batch
from integration.store import IntegrationStore

VILLAGE_A = KEMENDAGRI_A  # 1101022001 -> ID1103040015 Fajar Harapan
LEGACY = "ID1101022001"  # the bare "ID" + kode string, never a real BPS village
ADM4_A = "ID1103040015"
FETCHED_AT = "2026-11-20T10:00:00+07:00"


class RetractAndRepublishCase(StoreCase):
    def setUp(self) -> None:
        super().setUp()
        self.files = self.root / "exports"
        self.files.mkdir()

    def write(self, name: str, payload: dict) -> Path:
        path = self.files / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def run_batch(self, *payloads, **kwargs):
        defaults = dict(
            horizon="need_7d",
            fetched_at=FETCHED_AT,
            disaster_type="Banjir",
            publish=True,
        )
        defaults.update(kwargs)
        store = IntegrationStore(self.paths, registry=self.registry)
        return sadd_batch.run_batch(store, [str(p) for p in payloads], **defaults)

    def rows(self) -> list[dict]:
        document = self.store.read_published("fact_needs") or {}
        return document.get("rows", [])


class RepublishUnderVerifiedAdm4Test(RetractAndRepublishCase):
    def test_reimport_binds_rows_to_the_verified_adm4(self):
        path = self.write("a.json", sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"))
        first = self.run_batch(path)
        self.assertEqual(first["verdict"], "published", first)

        # The same bytes are refused as a duplicate unless explicitly reimported.
        again = self.run_batch(path)
        self.assertEqual(again["verdict"], "skipped", again)

        reimport = self.run_batch(path, allow_reimport=True)
        self.assertEqual(reimport["verdict"], "published", reimport)
        codes = {row["adm4"] for row in self.rows()}
        self.assertEqual(codes, {ADM4_A})
        self.assertNotIn(LEGACY, codes)

    def test_retraction_drops_rows_keeps_backup_and_tombstone(self):
        path = self.write("a.json", sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"))
        self.run_batch(path)
        self.assertTrue(self.rows())

        # Simulate a legacy publication: rebind the published rows to the wrong
        # adm4 so the retraction has something real to remove.
        document = self.store.read_published("fact_needs")
        for row in document["rows"]:
            row["admin_code"] = LEGACY
            row["adm4"] = LEGACY
        self.store.paths.published_file("fact_needs").write_text(
            json.dumps(document, ensure_ascii=False, indent=1, sort_keys=True),
            encoding="utf-8",
        )

        before = self.store.read_published("fact_needs")
        run = self.store.retract(
            "fact_needs",
            reason="legacy adm4",
            admin_codes=[LEGACY],
            replacement_batch_id="replacement",
            actor="test",
            label="legacy-batch",
        )
        self.assertEqual(run.status, "success", run.error)
        self.assertEqual(run.details["rows_retracted"], len(before["rows"]))
        self.assertEqual(self.rows(), [])

        document = self.store.read_published("fact_needs")
        history = document["meta"]["retractions"]
        self.assertEqual(history[0]["label"], "legacy-batch")
        self.assertEqual(history[0]["admin_codes"], [LEGACY])

        backup = self.paths.backup_dir("fact_needs") / "legacy-batch.json"
        self.assertTrue(backup.exists(), "retracted bytes must be preserved")
        preserved = json.loads(backup.read_text(encoding="utf-8"))
        self.assertEqual(len(preserved["rows"]), len(before["rows"]))

        audit = [r for r in self.store.audit.read() if r["source"] == "retract"]
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0]["details"]["reason"], "legacy adm4")

    def test_retraction_refused_when_nothing_matches(self):
        path = self.write("a.json", sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"))
        self.run_batch(path)
        run = self.store.retract(
            "fact_needs", reason="noop", admin_codes=[LEGACY], actor="test"
        )
        self.assertEqual(run.status, "rejected")
        self.assertTrue(self.rows(), "a refused retraction must not touch the document")

    def test_tombstone_survives_the_next_publish(self):
        path = self.write("a.json", sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"))
        self.run_batch(path)
        document = self.store.read_published("fact_needs")
        for row in document["rows"]:
            row["admin_code"] = LEGACY
            row["adm4"] = LEGACY
        self.store.paths.published_file("fact_needs").write_text(
            json.dumps(document, ensure_ascii=False, indent=1, sort_keys=True),
            encoding="utf-8",
        )
        self.store.retract(
            "fact_needs", reason="legacy adm4", admin_codes=[LEGACY],
            actor="test", label="legacy-batch",
        )

        other = self.write("b.json", sadd_payload(VILLAGE_A, "Air", base=4, satuan="Liter"))
        summary = self.run_batch(other, fetched_at="2026-11-26T12:00:00+07:00")
        self.assertEqual(summary["verdict"], "published", summary)

        document = self.store.read_published("fact_needs")
        self.assertEqual(len(document["meta"]["retractions"]), 1)
        self.assertEqual(
            {row["adm4"] for row in document["rows"]}, {ADM4_A}
        )


class CoverageSeparatesLevelsTest(unittest.TestCase):
    def _doc(self, rows):
        return {"rows": rows, "meta": {"batch_id": "x"}}

    def test_village_row_lands_under_desa_only(self):
        document = self._doc(
            [{"admin_code": ADM4_A, "granularity": "adm4", "value": 1,
              "category_code": "beras_kg", "section": "estimasi", "source": "inalogpal_sadd"}]
        )
        coverage = region_catalog.coverage(document)
        self.assertEqual(coverage["counts"]["desa"], 1)
        self.assertEqual(coverage["counts"]["provinsi"], 0)
        self.assertIn("provinsi", coverage["missing"])
        self.assertFalse(coverage["national"])

    def test_province_row_is_not_filed_as_a_village(self):
        document = self._doc(
            [{"admin_code": "ID11", "granularity": "adm1", "value": 1000,
              "category_code": "beras_kg", "section": "estimasi", "source": "inalogpal_sadd"}]
        )
        coverage = region_catalog.coverage(document)
        self.assertEqual(coverage["counts"]["provinsi"], 1)
        self.assertEqual(coverage["counts"]["desa"], 0)
        self.assertIn("desa", coverage["missing"])

    def test_missing_value_is_unavailable_not_zero(self):
        document = self._doc(
            [{"admin_code": ADM4_A, "granularity": "adm4", "value": None,
              "category_code": "beras_kg", "section": "estimasi", "source": "inalogpal_sadd"}]
        )
        coverage = region_catalog.coverage(document)
        region = coverage["levels"]["desa"][ADM4_A]
        self.assertEqual(region["status"], "unavailable")
        self.assertEqual(region["items_available"], 0)


class NeedsViewLevelsTest(unittest.TestCase):
    def test_overview_carries_level_and_provenance(self):
        document = {
            "rows": [
                {"admin_code": ADM4_A, "granularity": "adm4", "value": 10,
                 "category_code": "beras_kg", "section": "estimasi",
                 "source": "inalogpal_sadd", "measure_kind": "calculator_estimate"}
            ],
            "meta": {"batch_id": "x"},
        }

        class _Store:
            def read_published(self, _):
                return document

            registry = None

        overview = needs_view.needs_overview(_Store())
        region = overview["regions"][0]
        self.assertEqual(region["level"], "desa")
        self.assertEqual(region["granularity"], "adm4")
        self.assertEqual(
            region["provenance"]["measure_kind"], ["calculator_estimate"]
        )

    def test_coarser_row_never_enters_a_village(self):
        document = {
            "rows": [
                {"admin_code": "ID11", "granularity": "adm1", "value": 1000,
                 "category_code": "beras_kg", "section": "estimasi",
                 "source": "inalogpal_sadd"}
            ],
            "meta": {"batch_id": "x"},
        }

        class _Store:
            def read_published(self, _):
                return document

            registry = None

        overview = needs_view.needs_overview(_Store())
        # The overview only groups village rows, so a provincial row is not a
        # region there.
        self.assertEqual(overview["regions"], [])
        detail = needs_view.village_needs(_Store(), ADM4_A)
        # ``status`` is the *village's*, and the village has no rows of its own.
        self.assertEqual(detail["status"], "no_records")
        self.assertEqual(detail["granularity"], "adm1")
        self.assertEqual(detail["resolved_level"], "provinsi")
        # Never folded into the village's own items; it is a fallback of its own.
        self.assertEqual(detail["local"]["items"], [])
        self.assertIsNotNone(detail["fallback"])
        self.assertEqual(detail["fallback"]["attributed_to"], "ID11")
        self.assertEqual(detail["fallback"]["level"], "provinsi")
        self.assertEqual(detail["fallback"]["attributed_to"], "ID11")

    def test_coarser_row_without_a_hierarchy_stays_absent(self):
        """No hierarchy means no ancestor is ever inferred from a code prefix."""
        document = {
            "rows": [
                {"admin_code": "ID11", "granularity": "adm1", "value": 1000,
                 "category_code": "beras_kg", "section": "estimasi",
                 "source": "inalogpal_sadd"}
            ],
            "meta": {"batch_id": "x"},
        }

        class _Store:
            def read_published(self, _):
                return document

            registry = None

        detail = needs_view.village_needs(
            _Store(), ADM4_A, hierarchy=RegionHierarchy.from_document({"levels": {}})
        )
        self.assertEqual(detail["status"], "no_records")
        self.assertEqual(detail["items"], [])
        self.assertIsNone(detail["fallback"])

if __name__ == "__main__":
    unittest.main()
