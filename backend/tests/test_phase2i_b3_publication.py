"""Phase 2i B3 tests: publication integrity in ``IntegrationStore.publish_batch``.

Synthetic rows and an isolated temporary store root only. Each case proves one
Phase 2h B3 blocker:

* ``payload_sha256`` is recomputable from the published file itself;
* the replaced document is backed up **with a verified sidecar** before the
  atomic swap, and a corrupt backup aborts the swap;
* the read-back check proves schema, hashes, row count, primary-key uniqueness
  and provenance, and a defect restores the previous document;
* the coverage gate never labels partial coverage complete and never turns
  NoData/missing into zero.

Nothing here touches the real integration store, network, or a model.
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
from integration.store import (  # noqa: E402
    IntegrationStore,
    _canonical_hash,
    document_hash,
)

CODES = ("ID1101022001", "ID1101022002", "ID1101023001")
DATASET = "fact_households"


def _registry() -> DesaRegistry:
    return DesaRegistry(
        [
            DesaRecord(c, c[:7], c[:6], c[:4], "ID", f"Desa {i}", "Kec", "Kab", "Aceh")
            for i, c in enumerate(CODES)
        ]
    )


def _rows(codes=CODES, value=1000, period="2024", semester="S2"):
    return [
        {
            "adm4": code,
            "period": period,
            "semester": semester,
            "value": value + index,
            "source": "dukcapil",
            "unit": "kk",
        }
        for index, code in enumerate(codes)
    ]


PROVENANCE = {
    "dataset_version": "DUKCAPIL-2024-S2",
    "importer": "p2i-b3",
    "unit": "kk",
    "source_url": "file://fixture",
}


class PublishCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="p2i-b3-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.paths = StorePaths.at(self.root / "store").ensure()
        self.store = IntegrationStore(self.paths, registry=_registry())
        self.spec = get_spec(DATASET)

    def stage(self, rows, provenance=None):
        return self.store.stage_rows(
            DATASET,
            rows,
            source="dukcapil",
            provenance=dict(provenance or PROVENANCE),
        )

    def publish(
        self,
        rows,
        *,
        expected_keys=None,
        force=False,
        provenance=None,
        nodata_keys=None,
        ledger_report=None,
        ledger_ref=None,
        allow_partial=False,
    ):
        batch = self.stage(rows, provenance=provenance)
        result = self.store.validate_batch(batch, self.spec)
        return batch, result, self.store.publish_batch(
            batch,
            self.spec,
            result,
            expected_keys=expected_keys,
            force=force,
            allow_empty=True,
            nodata_keys=nodata_keys,
            ledger_report=ledger_report,
            ledger_ref=ledger_ref,
            allow_partial=allow_partial,
        )

    def published(self):
        return self.store.read_published(DATASET)


class HashRecomputabilityTest(PublishCase):
    def test_payload_hash_is_recomputable_from_the_file(self):
        _, _, run = self.publish(_rows())
        self.assertEqual(run.status, "success")
        document = json.loads(self.paths.published_file(DATASET).read_text(encoding="utf-8"))
        meta = document["meta"]
        self.assertEqual(meta["payload_sha256"], _canonical_hash(document["rows"]))
        self.assertEqual(meta["document_sha256"], document_hash(document))
        self.assertEqual(len(meta["staged_payload_sha256"]), 64)

    def test_three_hashes_are_distinct_and_independent(self):
        batch, _, run = self.publish(_rows())
        self.assertEqual(run.status, "success")
        document = self.published()
        meta = document["meta"]
        self.assertEqual(meta["payload_sha256"], _canonical_hash(document["rows"]))
        self.assertEqual(meta["document_sha256"], document_hash(document))
        self.assertEqual(meta["staged_payload_sha256"], batch.file_hash)
        self.assertNotEqual(meta["payload_sha256"], meta["document_sha256"])

    def test_document_hash_changes_when_the_metadata_changes(self):
        document = {"meta": {"batch_id": "a", "rows": 1}, "rows": [{"v": 1}]}
        mutated = {"meta": {"batch_id": "b", "rows": 1}, "rows": [{"v": 1}]}
        self.assertNotEqual(document_hash(document), document_hash(mutated))
        # The hash field itself is excluded, so adding it cannot change the hash.
        document["meta"]["document_sha256"] = "ignored"
        self.assertEqual(document_hash(document), document_hash(
            {"meta": {"batch_id": "a", "rows": 1}, "rows": [{"v": 1}]}
        ))

    def test_payload_hash_is_order_independent(self):
        self.assertEqual(_canonical_hash(_rows()), _canonical_hash(list(reversed(_rows()))))

    def test_payload_hash_changes_with_a_value(self):
        self.assertNotEqual(_canonical_hash(_rows()), _canonical_hash(_rows(value=1001)))

    def test_staged_hash_records_the_staged_batch(self):
        batch, _, run = self.publish(_rows())
        self.assertEqual(run.status, "success")
        self.assertEqual(self.published()["meta"]["staged_payload_sha256"], batch.file_hash)

    def test_audit_trail_names_the_published_artifact(self):
        # ``batch.file_hash`` is the *staged* digest; the audit detail must name
        # the published file instead, or the two are indistinguishable to an
        # auditor reading only the run record.
        batch, _, run = self.publish(_rows())
        self.assertEqual(run.status, "success")
        document = self.published()
        meta = document["meta"]
        raw = self.paths.published_file(DATASET).read_bytes()
        self.assertEqual(run.details["payload_sha256"], meta["payload_sha256"])
        self.assertEqual(run.details["payload_sha256"], _canonical_hash(document["rows"]))
        self.assertEqual(run.details["staged_payload_sha256"], batch.file_hash)
        self.assertEqual(run.details["document_sha256"], document_hash(document))
        self.assertEqual(run.details["published_file_sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(run.file_hash, batch.file_hash)
        self.assertNotEqual(run.details["payload_sha256"], batch.file_hash)


class BackupIntegrityTest(PublishCase):
    def test_replacing_backs_up_with_a_verified_sidecar(self):
        first_batch, _, _ = self.publish(_rows())
        _, _, second = self.publish(_rows(value=2000))
        self.assertEqual(second.status, "success")
        backups = self.store.list_backups(DATASET)
        self.assertEqual([p.stem for p in backups], [first_batch.batch_id])
        sidecar = backups[0].with_name(f"{backups[0].name}.sha256")
        self.assertTrue(sidecar.exists(), "a backup must carry its digest sidecar")
        self.assertIsNone(self.store._backup_integrity(backups[0]))

    def test_corrupt_backup_aborts_the_swap(self):
        _, _, _ = self.publish(_rows())
        good_document = self.published()

        original_backup = IntegrationStore._backup_document

        def corrupting_backup(self, dataset, document, label):
            path = original_backup(self, dataset, document, label)
            sidecar = path.with_name(f"{path.name}.sha256")
            sidecar.write_text("0" * 64, encoding="ascii")
            return path

        IntegrationStore._backup_document = corrupting_backup
        try:
            _, _, run = self.publish(_rows(value=2000))
        finally:
            IntegrationStore._backup_document = original_backup

        self.assertEqual(run.status, "failed")
        self.assertIn("integrity", run.error)
        self.assertEqual(self.published(), good_document)

    def test_backup_sidecar_proves_bytes_and_rejects_tampering(self):
        _, _, _ = self.publish(_rows())
        self.publish(_rows(value=2000))
        backup = self.store.list_backups(DATASET)[0]
        self.assertIsNone(self.store._backup_integrity(backup))
        sidecar = backup.with_name(f"{backup.name}.sha256")
        self.assertTrue(sidecar.exists(), "a backup must carry its digest sidecar")
        sidecar.write_text("0" * 64, encoding="ascii")
        self.assertIn("integrity", self.store._backup_integrity(backup))
        sidecar.unlink()
        self.assertIsNone(
            self.store._backup_integrity(backup),
            "a legacy backup without a sidecar is accepted when it parses",
        )
        backup.write_text("{not json", encoding="utf-8")
        self.assertIn("unreadable", self.store._backup_integrity(backup))


class ReadBackTest(PublishCase):
    def test_tampered_write_is_detected_and_previous_document_restored(self):
        _, _, _ = self.publish(_rows())
        good_document = self.published()

        original = IntegrationStore._write_document
        def tampering_write(
            self, batch, spec, rows, provenance, coverage, **kwargs
        ):
            path = self.paths.published_file(batch.dataset)
            raw = json.dumps({"meta": {"dataset": batch.dataset}, "rows": []}).encode("utf-8")
            path.write_bytes(raw)
            return raw, {}

        IntegrationStore._write_document = tampering_write
        try:
            _, _, run = self.publish(_rows(value=2000))
        finally:
            IntegrationStore._write_document = original

        self.assertEqual(run.status, "failed")
        self.assertIn("read-back", run.error)
        self.assertTrue(run.details["restored_previous"])
        self.assertEqual(self.published(), good_document)

    def test_successful_publish_passes_every_read_back_check(self):
        batch, result, run = self.publish(_rows())
        coverage = self.published()["meta"]["coverage"]
        payload = self.paths.published_file(DATASET).read_bytes()
        defects = self.store._verify_published(
            batch, self.spec, result, "dukcapil", coverage, payload
        )

        self.assertEqual(defects, [])


class CoverageGateTest(PublishCase):
    def test_exact_coverage_is_labelled_complete(self):
        _, _, run = self.publish(_rows(), expected_keys=len(CODES))
        self.assertEqual(run.status, "success")
        self.assertEqual(run.details["coverage"]["status"], "complete")
        self.assertEqual(run.details["coverage"]["present"], len(CODES))

    def test_partial_coverage_is_refused_not_labelled_complete(self):
        _, _, run = self.publish(_rows(CODES[:2]), expected_keys=len(CODES))
        self.assertEqual(run.status, "rejected")
        self.assertIn("coverage gate", run.error)
        self.assertEqual(run.details["coverage"]["status"], "partial")
        self.assertEqual(run.details["coverage"]["present"], 2)
        self.assertIsNone(self.published(), "no partial document may be published")

    def test_partial_coverage_leaves_previous_document_intact(self):
        _, _, _ = self.publish(_rows())
        good = self.published()
        _, _, run = self.publish(_rows(CODES[:2], value=7), expected_keys=len(CODES))
        self.assertEqual(run.status, "rejected")
        self.assertEqual(self.published(), good)

    def test_duplicate_primary_keys_are_refused(self):
        # Row validation rejects a duplicate too; this pins the store's own
        # defence-in-depth check on ``valid_rows`` independently of it.
        batch = self.stage(_rows())
        result = self.store.validate_batch(batch, self.spec)
        result.valid_rows.append(dict(result.valid_rows[0]))
        run = self.store.publish_batch(batch, self.spec, result, allow_empty=True)
        self.assertEqual(run.status, "rejected")
        self.assertIn("uniqueness", run.error)
        self.assertIsNone(self.published())

    def test_zero_coverage_never_reports_complete(self):
        _, _, run = self.publish(_rows(CODES[:1], value=0), expected_keys=len(CODES))
        self.assertEqual(run.status, "rejected")
        self.assertEqual(run.details["coverage"]["status"], "partial")



def _ledger_report(*, zero=0, nodata=0, unresolved=0, status="unrecorded"):
    counts = {
        "planned": 0,
        "positive": len(CODES) - zero - nodata - unresolved,
        "zero": zero,
        "nodata": nodata,
        "missing_response": 0,
        "invalid_response": 0,
        "failed": 0,
        "geometry_failure": 0,
        "unrecorded": 0,
    }
    counts[status] = counts.get(status, 0) + unresolved
    return {"total": len(CODES), "counts": counts}


class LedgerCoverageGateTest(PublishCase):
    def test_complete_only_when_ledger_has_no_unresolved_keys(self):
        _, _, run = self.publish(
            _rows(CODES[:2]),
            expected_keys=len(CODES),
            nodata_keys=[(CODES[2], "2024")],
            ledger_report=_ledger_report(nodata=1),
        )
        self.assertEqual(run.status, "success")
        self.assertEqual(run.details["coverage"]["status"], "complete")
        document = self.published()
        self.assertEqual(document["meta"]["coverage"]["status"], "complete")
        self.assertEqual(document["meta"]["coverage"]["nodata"], 1)
        # The NoData key is not a row: never converted to zero.
        self.assertEqual([row["admin_code"] for row in document["rows"]], list(CODES[:2]))

    def test_unresolved_ledger_keys_never_claim_complete(self):
        _, _, run = self.publish(
            _rows(CODES[:2]),
            expected_keys=len(CODES),
            ledger_report=_ledger_report(unresolved=1),
        )
        self.assertEqual(run.status, "rejected")
        self.assertEqual(run.details["coverage"]["status"], "partial")
        self.assertEqual(run.details["coverage"]["unresolved"], {"unrecorded": 1})
        self.assertIsNone(self.published())

    def test_allow_partial_publishes_with_partial_status(self):
        batch = self.stage(_rows(CODES[:2]))
        result = self.store.validate_batch(batch, self.spec)
        run = self.store.publish_batch(
            batch,
            self.spec,
            result,
            allow_empty=True,
            expected_keys=len(CODES),
            ledger_report=_ledger_report(unresolved=1),
            allow_partial=True,
        )
        self.assertEqual(run.status, "success")
        self.assertEqual(self.published()["meta"]["coverage"]["status"], "partial")

    def test_row_that_is_also_nodata_is_refused(self):
        _, _, run = self.publish(
            _rows(),
            expected_keys=len(CODES),
            nodata_keys=[(CODES[0], "2024")],
        )
        self.assertEqual(run.status, "rejected")
        self.assertIn("NoData", run.error)
        self.assertEqual(run.details["coverage"]["status"], "failed")

    def test_ledger_span_contradiction_is_refused(self):
        report = _ledger_report()
        report["total"] = len(CODES) + 1
        _, _, run = self.publish(
            _rows(), expected_keys=len(CODES), ledger_report=report
        )
        self.assertEqual(run.status, "rejected")
        self.assertIn("contradicts its own ledger", run.error)

    def test_ledger_reference_is_recorded_in_the_document(self):
        batch = self.stage(_rows())
        result = self.store.validate_batch(batch, self.spec)
        run = self.store.publish_batch(
            batch,
            self.spec,
            result,
            allow_empty=True,
            expected_keys=len(CODES),
            ledger_ref={"path": "x/events.jsonl", "sha256": "a" * 64, "report": _ledger_report()},
        )
        self.assertEqual(run.status, "success")
        ledger = self.published()["meta"]["ledger"]
        self.assertEqual(ledger["sha256"], "a" * 64)
        self.assertEqual(ledger["report"]["total"], len(CODES))

class DuplicatePublishTest(PublishCase):
    def test_identical_republish_is_skipped_not_duplicated(self):
        first_batch, _, first = self.publish(_rows())
        self.assertEqual(first.status, "success")
        _, _, second = self.publish(_rows())
        self.assertEqual(second.status, "skipped_duplicate")
        self.assertEqual(second.details["previous_batch"], first_batch.batch_id)
        document = self.published()
        self.assertEqual(len(document["rows"]), len(CODES))

    def test_force_republish_records_the_replaced_batch(self):
        first_batch, _, _ = self.publish(_rows())
        _, _, forced = self.publish(_rows(), force=True)
        self.assertEqual(forced.status, "success")
        self.assertEqual(forced.details["previous_batch"], first_batch.batch_id)
        self.assertGreaterEqual(forced.details["replaced_conflicts"], 0)


class ReplacedDocumentRetentionTest(PublishCase):
    """The replaced document survives as a verified backup, never overwritten."""

    def test_previous_batch_bytes_are_recoverable(self):
        import hashlib

        first_batch, _, first = self.publish(_rows(value=1000))
        self.assertEqual(first.status, "success")
        original_rows = self.published()["rows"]

        _, _, second = self.publish(_rows(value=2000), force=True)
        self.assertEqual(second.status, "success")
        self.assertNotEqual(self.published()["rows"], original_rows)

        backup = self.paths.backup_dir(DATASET) / f"{first_batch.batch_id}.json"
        self.assertTrue(backup.exists(), "replaced batch has no backup")
        raw = backup.read_bytes()
        sidecar = backup.with_name(f"{backup.name}.sha256")
        self.assertEqual(sidecar.read_text("ascii").strip(), hashlib.sha256(raw).hexdigest())
        self.assertEqual(json.loads(raw)["rows"], original_rows)


if __name__ == "__main__":
    unittest.main()
