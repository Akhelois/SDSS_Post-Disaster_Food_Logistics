"""Phase 2C integration hardening: backup integrity, restore safety, conflicts.

Every test runs against a throwaway store root built from in-memory fixtures —
no test reads or writes ``backend/integration_store/``.
"""

from __future__ import annotations

import hashlib
import unittest

from fixtures import StoreCase, household_rows
from integration.sources import get_spec


class BackupIntegrityTest(StoreCase):
    """A backup is only restorable when the bytes read equal the bytes written."""

    def setUp(self) -> None:
        super().setUp()
        _, _, first = self.import_households()
        self.first_batch = first.batch_id
        self.import_households(household_rows(value=4321))
        self.backup = self.paths.backup_dir("fact_households") / f"{self.first_batch}.json"
        self._pristine = self.backup.read_bytes()
        self._sidecar = self.backup.with_name(f"{self.backup.name}.sha256")

    def _restore(self):
        return self.store.restore("fact_households", self.first_batch)

    def test_publish_writes_sha256_sidecar(self) -> None:
        self.assertTrue(self._sidecar.exists())
        self.assertEqual(
            self._sidecar.read_text(encoding="ascii").strip(),
            hashlib.sha256(self._pristine).hexdigest(),
        )

    def test_list_backups_excludes_sidecars(self) -> None:
        names = [p.name for p in self.store.list_backups("fact_households")]
        self.assertIn(f"{self.first_batch}.json", names)
        self.assertFalse(any(n.endswith(".sha256") for n in names))

    def test_digest_mismatch_is_refused(self) -> None:
        self._sidecar.write_text("deadbeef", encoding="ascii")
        run = self._restore()
        self.assertEqual(run.status, "failed")
        self.assertIn("integrity", run.error)

    def test_corrupt_backup_is_refused(self) -> None:
        self.backup.write_bytes(self._pristine[:-5] + b"garbage")
        run = self._restore()
        self.assertEqual(run.status, "failed")
        self.assertIn(self.first_batch, run.error)
        self.assertIn("unreadable", run.error)

    def test_intact_backup_restores_with_preserved_bytes(self) -> None:
        published_before = self.paths.published_file("fact_households").read_bytes()
        run = self._restore()
        self.assertEqual(run.status, "restored")
        self.assertEqual(self.store.read_published("fact_households")["meta"]["batch_id"], self.first_batch)
        # the restored document is byte-identical to the backed-up copy
        self.assertEqual(
            self.paths.published_file("fact_households").read_bytes().strip(),
            self._pristine.strip(),
        )
        self.assertNotEqual(published_before, self._pristine)


class RestoreLabelSafetyTest(StoreCase):
    """Operator-supplied labels never escape the dataset's backup directory."""

    def setUp(self) -> None:
        super().setUp()
        _, _, first = self.import_households()
        self.first_batch = first.batch_id
        self.import_households(household_rows(value=4321))

    def test_path_escape_labels_rejected(self) -> None:
        for label in ("../escape", "..", ".", "a\\b", "sub/x"):
            with self.subTest(label=label):
                run = self.store.restore("fact_households", label)
                self.assertEqual(run.status, "failed")
                self.assertIn("plain file name", run.error)

    def test_missing_label_reported(self) -> None:
        run = self.store.restore("fact_households", "does_not_exist")
        self.assertEqual(run.status, "failed")
        self.assertIn("not found", run.error)

    def test_restore_does_not_touch_other_datasets(self) -> None:
        other = self.paths.root / "published" / "fact_needs.json"
        other.write_text('{"meta": {}, "rows": []}', encoding="utf-8")
        before = hashlib.sha256(other.read_bytes()).hexdigest()
        self.assertEqual(self.store.restore("fact_households", self.first_batch).status, "restored")
        self.assertEqual(hashlib.sha256(other.read_bytes()).hexdigest(), before)


class ConflictReportingTest(StoreCase):
    """Re-publishing a live primary key is a batch swap that is never silent."""

    def test_replaced_keys_and_previous_batch_recorded(self) -> None:
        _, _, first = self.import_households()
        _, _, second = self.import_households(household_rows(value=4321))
        self.assertEqual(second.status, "success")
        self.assertEqual(second.details["previous_batch"], first.batch_id)
        # A household row cannot name its delivery, so a changed value is a
        # supersession (incoming wins, backed up), not an irreconcilable
        # conflict; both are counted in the Phase 2c ``replaced_conflicts``.
        self.assertEqual(second.details["replaced_conflicts"], 2)
        self.assertEqual(len(second.details["superseded_keys"]), 2)
        self.assertEqual(second.details["conflicting_keys"], [])
        # the replaced document was backed up before the swap
        backups = [p.name for p in self.store.list_backups("fact_households")]
        self.assertIn(f"{first.batch_id}.json", backups)

    def test_identical_payload_is_skipped_not_rewritten(self) -> None:
        _, _, first = self.import_households()
        published = self.paths.published_file("fact_households").read_bytes()
        _, _, again = self.import_households()
        self.assertEqual(again.status, "skipped_duplicate")
        self.assertEqual(again.details["previous_batch"], first.batch_id)
        self.assertEqual(self.paths.published_file("fact_households").read_bytes(), published)

    def test_non_overlapping_keys_drop_the_previous_document(self) -> None:
        self.import_households()
        rows = household_rows(value=500)
        for row in rows:
            row["period"] = "2025"
        _, _, run = self.import_households(rows)
        self.assertEqual(run.status, "success")
        # A stated whole-dataset swap: the two 2024 keys are dropped and named.
        self.assertEqual(run.details["replaced_conflicts"], 2)
        self.assertEqual(run.details["conflicting_keys"], [])
        self.assertEqual(
            set(run.details["superseded_keys"]),
            {"ID1101022001/2024/S2/dukcapil", "ID1101022002/2024/S2/dukcapil"},
        )

    def test_superseded_keys_are_primary_keys(self) -> None:
        self.import_households()
        _, _, run = self.import_households(household_rows(value=4321))
        spec = get_spec("fact_households")
        self.assertEqual(
            {k.count("/") for k in run.details["superseded_keys"]},
            {len(spec.primary_key) - 1},
        )


if __name__ == "__main__":
    unittest.main()
