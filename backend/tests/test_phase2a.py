"""Phase 2a acceptance tests (requirements §9).

Run from ``backend/``::

    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import socket
import unittest
from pathlib import Path

from fixtures import PROVENANCE, StoreCase, household_rows
from integration import inspect as inspect_mod
from integration import scheduler as sched_mod
from integration.cli import main as cli_main
from integration.paths import BACKEND_DIR, JAKARTA, ProtectedPathError, StorePaths
from integration.sources import get_spec
from integration.store import IntegrationStore, _canonical_hash, document_hash
from integration.validation import admin_level, normalize_admin_code


class ExistingStorageInspectionTest(StoreCase):
    """§9.1 — existing storage is inspected without modification."""

    def test_inventory_is_read_only(self) -> None:
        targets = [inspect_mod.OUTPUT_DIR, inspect_mod.MODEL_DIR]
        before = {
            p: (p.stat().st_size, p.stat().st_mtime_ns)
            for directory in targets
            if directory.exists()
            for p in directory.iterdir()
            if p.is_file()
        }
        report = inspect_mod.inventory()
        after = {
            p: (p.stat().st_size, p.stat().st_mtime_ns)
            for directory in targets
            if directory.exists()
            for p in directory.iterdir()
            if p.is_file()
        }

        self.assertEqual(before, after, "inspection must not modify existing storage")
        self.assertTrue(report["read_only"])
        self.assertIn("sdss_result_geojson", report["output"])
        self.assertTrue(report["output"]["sdss_result_geojson"]["exists"])

    def test_phase1_findings_are_observable(self) -> None:
        report = inspect_mod.inventory()
        absent = report["models"]["expected_absent_present"]
        # Phase 1 M2: itemized_logistics_dl_model.h5 does not exist.
        self.assertFalse(absent["model\\itemized_logistics_dl_model.h5"])

    def test_store_may_not_live_in_protected_trees(self) -> None:
        with self.assertRaises(ProtectedPathError):
            StorePaths.at(BACKEND_DIR / "output" / "integration")
        with self.assertRaises(ProtectedPathError):
            StorePaths.at(BACKEND_DIR / "model")


class ValidationTest(StoreCase):
    """§9.2-§9.5 — valid passes, invalid/missing/geo failures are rejected."""

    def test_valid_dataset_passes(self) -> None:
        batch = self.store.stage_rows(
            "fact_households", household_rows(), source="dukcapil", provenance=dict(PROVENANCE)
        )
        result = self.store.validate_batch(batch, get_spec("fact_households"))
        self.assertTrue(result.ok, result.summary())
        self.assertEqual(result.rows_valid, 2)
        self.assertEqual(result.valid_rows[0]["admin_code"], "ID1101022001")
        self.assertEqual(result.valid_rows[0]["unit"], "kk")

    def test_invalid_values_are_rejected(self) -> None:
        rows = household_rows()
        rows[0]["value"] = -5
        rows[1]["unit"] = "people"
        batch = self.store.stage_rows(
            "fact_households", rows, source="dukcapil", provenance=dict(PROVENANCE)
        )
        result = self.store.validate_batch(batch, get_spec("fact_households"))
        self.assertFalse(result.ok)
        fields = {e.field for e in result.errors}
        self.assertEqual(fields, {"value", "unit"})
        self.assertEqual(result.rows_valid, 0)

    def test_missing_required_field_is_detected(self) -> None:
        rows = household_rows()
        del rows[0]["period"]
        batch = self.store.stage_rows(
            "fact_households", rows, source="dukcapil", provenance=dict(PROVENANCE)
        )
        result = self.store.validate_batch(batch, get_spec("fact_households"))
        self.assertFalse(result.ok)
        self.assertEqual(result.errors[0].field, "period")
        self.assertIn("missing required field", result.errors[0].message)

    def test_geographic_identifier_validation(self) -> None:
        unknown = household_rows()
        unknown[0]["adm4"] = "ID9999999999"
        malformed = household_rows()
        malformed[0]["adm4"] = "ID12XX"
        batch = self.store.stage_rows(
            "fact_households", unknown + malformed, source="dukcapil", provenance=dict(PROVENANCE)
        )
        result = self.store.validate_batch(batch, get_spec("fact_households"))
        self.assertFalse(result.ok)
        messages = [e.message for e in result.errors]
        self.assertTrue(any("desa registry" in m for m in messages))
        self.assertTrue(any("no usable administrative code" in m for m in messages))

    def test_code_normalization(self) -> None:
        self.assertEqual(normalize_admin_code(" 1101022001 "), "ID1101022001")
        self.assertEqual(normalize_admin_code("id1101022001"), "ID1101022001")
        self.assertEqual(normalize_admin_code("12345"), "")  # no invented digits
        self.assertEqual(admin_level("ID1101022001"), "adm4")
        self.assertEqual(admin_level("ID1101022"), "adm3")

    def test_cross_level_rows_keep_granularity(self) -> None:
        rows = [
            {"adm3": "ID1101022", "period": "2024", "semester": "S2",
             "value": 500, "source": "dukcapil", "unit": "kk"},
        ]
        batch = self.store.stage_rows(
            "fact_households", rows, source="dukcapil", provenance=dict(PROVENANCE)
        )
        result = self.store.validate_batch(batch, get_spec("fact_households"))
        self.assertTrue(result.ok, result.summary())
        self.assertEqual(result.valid_rows[0]["granularity"], "adm3")
        self.assertEqual(result.valid_rows[0]["admin_code"], "ID1101022")


class ProvenanceAndVersionTest(StoreCase):
    """§9.6 — version/provenance recorded in the published document and audit."""

    def test_provenance_is_persisted(self) -> None:
        provenance = dict(PROVENANCE, source_url="https://example.invalid/x.pdf", note="semester 2")
        batch, result, run = self.import_households(provenance=provenance)
        self.assertTrue(result.ok, result.summary())
        self.assertEqual(run.status, "success")

        published = self.store.read_published("fact_households")
        meta = published["meta"]
        self.assertEqual(meta["provenance"]["dataset_version"], "DUKCAPIL-2024-S2")
        self.assertEqual(meta["provenance"]["source_url"], provenance["source_url"])
        self.assertEqual(meta["source"], "dukcapil")
        self.assertEqual(meta["batch_id"], batch.batch_id)
        # B3 contract: payload_sha256 covers the normalized rows (independently
        # recomputable); the staged-bytes hash is preserved separately.
        self.assertEqual(meta["staged_payload_sha256"], batch.file_hash)
        self.assertEqual(meta["payload_sha256"], _canonical_hash(published["rows"]))
        # B3: document_sha256 covers the canonical document (its own field
        # omitted), so it is distinct from the row payload hash yet still
        # recomputable from the published file alone.
        self.assertEqual(meta["document_sha256"], document_hash(published))
        self.assertNotEqual(meta["document_sha256"], meta["payload_sha256"])

        audit = self.store.audit.read()[-1]
        self.assertEqual(audit["dataset_version"], "DUKCAPIL-2024-S2")
        self.assertEqual(audit["file_hash"], batch.file_hash)

    def test_missing_provenance_never_publishes(self) -> None:
        incomplete = {"importer": "test-suite"}  # no dataset_version
        batch, result, run = self.import_households(provenance=incomplete)
        self.assertTrue(result.ok)  # rows are fine; provenance is the blocker
        self.assertEqual(run.status, "rejected")
        self.assertIn("dataset_version", run.error)
        self.assertIsNone(self.store.read_published("fact_households"))

    def test_unit_conflation_is_refused(self) -> None:
        rows = household_rows()
        rows[0]["unit"] = "people"  # KK must never be stored as people
        batch, result, _ = self.import_households(rows)
        self.assertFalse(result.ok)


class PublicationSafetyTest(StoreCase):
    """§9.7-§9.11 — duplicates, failed imports, atomicity, backup, audit."""

    def test_duplicate_import_is_skipped(self) -> None:
        _, _, first = self.import_households()
        self.assertEqual(first.status, "success")
        published_before = self.store.paths.published_file("fact_households").read_bytes()

        _, _, second = self.import_households()
        self.assertEqual(second.status, "skipped_duplicate")
        self.assertEqual(
            published_before,
            self.store.paths.published_file("fact_households").read_bytes(),
            "duplicate must not rewrite the published dataset",
        )

    def test_failed_import_preserves_last_good_dataset(self) -> None:
        _, _, ok_run = self.import_households()
        self.assertEqual(ok_run.status, "success")
        good = self.store.read_published("fact_households")

        bad_rows = household_rows(value=5)
        bad_rows[1]["adm4"] = "ID9999999999"
        batch = self.store.stage_rows(
            "fact_households", bad_rows, source="dukcapil", provenance=dict(PROVENANCE)
        )
        spec = get_spec("fact_households")
        rejected = self.store.publish_batch(batch, spec, self.store.validate_batch(batch, spec))
        self.assertEqual(rejected.status, "rejected")
        self.assertEqual(self.store.read_published("fact_households"), good)

    def test_publication_leaves_no_partial_files(self) -> None:
        self.import_households()
        published_dir = self.paths.published
        leftovers = [p.name for p in published_dir.iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])
        # A reader loading the file must always get complete JSON.
        payload = json.loads(self.paths.published_file("fact_households").read_text(encoding="utf-8"))
        self.assertEqual(payload["meta"]["rows"], 2)

    def test_publication_failure_keeps_previous_document(self) -> None:
        _, _, _ = self.import_households()
        good_bytes = self.paths.published_file("fact_households").read_bytes()

        original = IntegrationStore._write_document

        def boom(*args, **kwargs):
            raise OSError("disk full")

        IntegrationStore._write_document = boom
        try:
            batch, result, run = self.import_households(household_rows(value=2000))
        finally:
            IntegrationStore._write_document = original

        self.assertEqual(run.status, "failed")
        self.assertIn("disk full", run.error)
        self.assertEqual(self.paths.published_file("fact_households").read_bytes(), good_bytes)

    def test_backup_and_restore(self) -> None:
        _, _, first = self.import_households()
        _, _, second = self.import_households(household_rows(value=4321))
        self.assertEqual(second.status, "success")

        backups = self.store.list_backups("fact_households")
        self.assertEqual([p.stem for p in backups], [first.batch_id])

        restored = self.store.restore("fact_households")
        self.assertEqual(restored.status, "restored")
        document = self.store.read_published("fact_households")
        self.assertEqual(document["meta"]["batch_id"], first.batch_id)
        self.assertEqual(document["rows"][0]["value"], 1000)

    def test_restore_without_backup_is_reported(self) -> None:
        run = self.store.restore("fact_households")
        self.assertEqual(run.status, "failed")
        self.assertIn("no backups", run.error)

    def test_audit_log_records_success_and_failure(self) -> None:
        self.import_households()
        bad = household_rows()
        bad[0]["value"] = -1
        batch = self.store.stage_rows(
            "fact_households", bad, source="dukcapil", provenance=dict(PROVENANCE)
        )
        spec = get_spec("fact_households")
        self.store.publish_batch(batch, spec, self.store.validate_batch(batch, spec))

        statuses = [r["status"] for r in self.store.audit.read()]
        self.assertIn("success", statuses)
        self.assertIn("rejected", statuses)
        for record in self.store.audit.read():
            self.assertIn("+07:00", record["finished_at"], "timestamps must carry Jakarta offset")
            for key in ("run_id", "dataset", "source", "started_at"):
                self.assertTrue(record[key])

    def test_duplicate_run_is_refused_by_lock(self) -> None:
        from integration.audit import RunLock

        with RunLock(self.paths, "fact_households"):
            with self.assertRaises(RuntimeError):
                RunLock(self.paths, "fact_households", ttl_seconds=3600).acquire()


class SchedulerTest(StoreCase):
    """§9.12 — scheduler is disabled by default and executes nothing."""

    def test_disabled_by_default(self) -> None:
        os.environ.pop(sched_mod.ENV_SCHEDULER_ENABLED, None)
        status = sched_mod.describe()
        self.assertFalse(status["enabled"])
        self.assertFalse(status["auto_start_on_app_startup"])
        self.assertFalse(status["executes_in_phase_2a"])
        self.assertEqual(status["timezone"], "Asia/Jakarta")
        self.assertTrue(all(not job["enabled"] for job in status["jobs"]))

    def test_jobs_are_timezone_aware_and_declared(self) -> None:
        self.assertEqual(str(JAKARTA), "Asia/Jakarta")
        names = {job["name"] for job in sched_mod.schedules()}
        # Phase 2N adds the derived chain (calculate -> export -> validate);
        # the four Phase 2a jobs stay declared and disabled.
        self.assertEqual(
            names,
            {
                "worldpop_refresh",
                "dukcapil_import",
                "inalogpal_needs_refresh",
                "health_check",
                "calculate_needs",
                "export_features",
                "validate_training_input",
            },
        )
        for job in sched_mod.schedules():
            self.assertEqual(job["timezone"], "Asia/Jakarta")
            self.assertFalse(job["enabled"])

    def test_run_job_only_writes_dry_run(self) -> None:
        job = sched_mod.JOBS[0]
        run = sched_mod.run_job(job, store=self.paths)
        self.assertEqual(run.status, "dry_run")
        self.assertIn("scheduler_disabled", run.details["blocked_by"])
        self.assertFalse(self.store.audit.read()[-1]["status"] != "dry_run")

    def test_enabling_flag_still_cannot_execute_in_phase_2a(self) -> None:
        os.environ[sched_mod.ENV_SCHEDULER_ENABLED] = "1"
        self.addCleanup(os.environ.pop, sched_mod.ENV_SCHEDULER_ENABLED, None)
        run = sched_mod.run_job(sched_mod.JOBS[0], store=self.paths)
        self.assertEqual(run.status, "dry_run")
        self.assertIn("phase_2a_force_dry_run", run.details["blocked_by"])

    def test_application_does_not_import_scheduler(self) -> None:
        # §9.12 forbids the application from wiring the *scheduler*. The app may
        # still read the published store through the integration package (Phase
        # 2AA did exactly that via ``IntegrationStore`` and the allocation
        # router), so the check is scoped to the scheduler import and the
        # disable-by-default facts, not to the substring "integration".
        source = (BACKEND_DIR / "main.py").read_text(encoding="utf-8", errors="replace")
        self.assertNotIn("integration.scheduler", source)
        self.assertNotIn("integration import scheduler", source)
        status = sched_mod.describe()
        self.assertFalse(status["auto_start_on_app_startup"])
        self.assertFalse(status["executes_in_phase_2a"])


class NoExternalAccessTest(StoreCase):
    """§9.13 — no external API request is made by the foundation."""

    def test_network_is_never_used(self) -> None:
        calls: list[tuple] = []
        original_connect = socket.socket.connect
        original_create = socket.create_connection

        def guard_connect(self, address, *args, **kwargs):  # noqa: ANN001
            calls.append(address)
            raise AssertionError(f"network access attempted: {address}")

        def guard_create(address, *args, **kwargs):  # noqa: ANN001
            calls.append(address)
            raise AssertionError(f"network access attempted: {address}")

        socket.socket.connect = guard_connect  # type: ignore[method-assign]
        socket.create_connection = guard_create  # type: ignore[assignment]
        try:
            self.import_households()
            sched_mod.run_job(sched_mod.JOBS[1], store=self.paths)
            inspect_mod.inventory()
        finally:
            socket.socket.connect = original_connect  # type: ignore[method-assign]
            socket.create_connection = original_create  # type: ignore[assignment]
        self.assertEqual(calls, [])

class CliTest(StoreCase):
    """The operator CLI emits one JSON document per command and stages clean ids."""

    def _run(self, *argv: str) -> tuple[int, dict]:
        with contextlib.redirect_stdout(io.StringIO()) as captured:
            code = cli_main(["--store", str(self.paths.root), *argv])
        # Exactly one JSON document: json.loads raises "Extra data" on two.
        return code, json.loads(captured.getvalue())

    def _stage(self, rows: list[dict]) -> str:
        path = self.root / "rows.json"
        path.write_text(json.dumps(rows), encoding="utf-8")
        code, payload = self._run(
            "stage",
            "--dataset",
            "fact_households",
            "--source",
            "dukcapil",
            "--version",
            "DUKCAPIL-2024-S2",
            "--from-file",
            str(path),
        )
        self.assertEqual(code, 0)
        batch_id = payload["batch_id"]
        self.assertEqual(batch_id, batch_id.strip(), "batch id must copy/paste cleanly")
        return batch_id

    def test_publish_command_emits_a_single_json_document(self) -> None:
        good = self._stage(household_rows())
        code, payload = self._run(
            "publish", "--dataset", "fact_households", "--batch", good
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["status"], "success")

        bad = self._stage(household_rows(value=-5))
        code, payload = self._run(
            "publish", "--dataset", "fact_households", "--batch", bad
        )
        self.assertEqual(code, 1)
        self.assertEqual(payload["status"], "rejected")
        self.assertIn("validation", payload)

class PreservationTest(unittest.TestCase):
    """§9.14 — ML files and application contracts remain unchanged."""

    def test_model_and_pipeline_sources_untouched(self) -> None:
        """Compare live hashes against the baseline manifest recorded at Phase 2a start."""
        manifest = BACKEND_DIR.parent / "docs" / "PHASE2A_BASELINE_SHA256.txt"
        if not manifest.exists():
            self.skipTest("baseline manifest missing")
        expected: dict[str, str] = {}
        prefix = "docs:"
        for line in manifest.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            digest, _, relative = line.partition("  ")
            if relative.startswith(prefix):
                continue
            expected[relative.strip()] = digest
        for relative, digest in expected.items():
            path = BACKEND_DIR.parent / relative.replace("\\", "/")
            self.assertTrue(path.exists(), f"{relative} disappeared")
            self.assertEqual(inspect_mod.sha256_of(path), digest, f"{relative} changed")

    def test_integration_layer_does_not_import_application_modules(self) -> None:
        banned = ("config", "services", "core", "pipeline", "scheduler.runner", "main")
        package = BACKEND_DIR / "integration"
        for path in package.glob("*.py"):
            source = path.read_text(encoding="utf-8")
            for module in banned:
                self.assertNotIn(
                    f"import {module}\n",
                    source,
                    f"{path.name} imports application module {module}",
                )
            for banned_import in ("import tensorflow", "import keras", "from keras", "import requests"):
                self.assertNotIn(banned_import, source)


if __name__ == "__main__":
    unittest.main()
