"""Phase 2i B2 tests: durable per-``(ADM4_PCODE, year)`` status ledger.

Synthetic keys and an isolated temporary root only. Every case exercises one
Phase 2h B2 blocker: durability/crash recovery, resume-safety, atomicity,
duplicate-freedom, transition history, national coverage arithmetic, and the
"NoData is never zero" rule. No project store, network call or model is touched.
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

import os
import subprocess
from integration.worldpop import ledger as ledger_mod  # noqa: E402
from integration.worldpop.ledger import (  # noqa: E402
    NATIONAL_ADM4_COUNT,
    N_YEARS,
    STATUSES,
    StatusLedger,
    status_for,
)

YEARS = (2020, 2021, 2022, 2023, 2024, 2025)
CODES = ("ID1101022001", "ID1101022002", "ID1101023001")


def _key_product(codes=CODES, years=YEARS):
    return list(ledger_mod.national_keys(codes, years))



def _run_writer(store_root: Path, *args: str) -> subprocess.CompletedProcess:
    """Run one ledger transition in a *separate* process (a real writer)."""
    script = (
        "import sys\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "from integration.worldpop.ledger import StatusLedger\n"
        "StatusLedger.for_store(Path(sys.argv[2])).set(sys.argv[3], int(sys.argv[4]), sys.argv[5])\n"
    )
    return subprocess.run(
        [sys.executable, "-c", script, str(BACKEND_DIR), str(store_root), *args],
        capture_output=True,
        text=True,
        timeout=120,
    )


_HOLD_LOCK = (
    "import sys, time\n"
    "from pathlib import Path\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "from integration.worldpop.ledger import StatusLedger\n"
    "ledger = StatusLedger.for_store(Path(sys.argv[2]))\n"
    "ledger.directory.mkdir(parents=True, exist_ok=True)\n"
    "ledger._acquire_lock()\n"
    "sys.stdout.write('locked\\n'); sys.stdout.flush()\n"
    "time.sleep(600)\n"
)


def _spawn_lock_holder(store_root: Path) -> subprocess.Popen:
    """A real process that takes the writer lock and then wedges holding it."""
    proc = subprocess.Popen(
        [sys.executable, "-c", _HOLD_LOCK, str(BACKEND_DIR), str(store_root)],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    assert proc.stdout is not None
    if proc.stdout.readline().strip() != "locked":
        proc.kill()
        proc.stdout.close()
        raise AssertionError("helper writer never reported holding the lock")
    proc.stdout.close()
    return proc

class LedgerCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="p2i-ledger-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.store_root = self.root / "store"
        self.ledger = StatusLedger.for_store(self.store_root)
        ledger_mod.NATIONAL_ADM4_COUNT  # imported constant must exist


class KeySpaceTest(LedgerCase):
    def test_national_key_space_is_491_472(self):
        self.assertEqual(NATIONAL_ADM4_COUNT, 81_912)
        self.assertEqual(N_YEARS, 6)
        self.assertEqual(NATIONAL_ADM4_COUNT * N_YEARS, 491_472)

    def test_keys_are_deterministic_and_complete(self):
        keys = _key_product()
        self.assertEqual(len(keys), len(CODES) * len(YEARS))
        self.assertEqual(keys, sorted(keys))
        self.assertEqual(set(keys), {(c, y) for c in CODES for y in YEARS})

    def test_empty_ledger_coverage_is_unrecorded_not_complete(self):
        report = self.ledger.coverage_report(CODES, YEARS)
        self.assertEqual(report["total"], 18)
        self.assertEqual(report["counts"]["unrecorded"], 18)
        self.assertEqual(sum(report["counts"].values()), 18)
        self.assertFalse(report["complete"])
        self.assertEqual(report["coverage_fraction"], 0.0)


class DurabilityTest(LedgerCase):
    def test_transition_survives_a_new_instance(self):
        self.assertTrue(self.ledger.set(CODES[0], 2020, "positive"))
        reopened = StatusLedger.for_store(self.store_root)
        self.assertEqual(reopened.status_of(CODES[0], 2020), "positive")

    def test_torn_tail_line_is_ignored_and_valid_prefix_kept(self):
        self.ledger.set(CODES[0], 2020, "positive")
        self.ledger.set(CODES[0], 2021, "zero")
        with open(self.ledger.path, "a", encoding="utf-8") as handle:
            handle.write('{"adm4": "ID1101022001", "year": 2022, "sta')
        state = self.ledger.fold()
        self.assertEqual(state[(CODES[0], 2020)].status, "positive")
        self.assertEqual(state[(CODES[0], 2021)].status, "zero")
        self.assertNotIn((CODES[0], 2022), state)

    def test_lock_refuses_a_second_writer(self):
        held = self.ledger._acquire_lock()  # simulate a running writer
        try:
            with self.assertRaises(ledger_mod.LedgerLockedError):
                self.ledger.set(CODES[0], 2020, "positive")
        finally:
            self.ledger._release_lock(held)
        self.assertTrue(self.ledger.set(CODES[0], 2020, "positive"))

    def test_replay_is_idempotent(self):
        self.assertTrue(self.ledger.set(CODES[0], 2020, "positive"))
        self.assertFalse(self.ledger.set(CODES[0], 2020, "positive"))
        self.assertEqual(len(self.ledger.history(CODES[0], 2020)), 1)

    def test_set_many_skips_unchanged_keys(self):
        keys = _key_product()
        self.assertEqual(self.ledger.set_many(keys, "planned"), len(keys))
        self.assertEqual(self.ledger.set_many(keys, "planned"), 0)
        self.assertEqual(sum(1 for _ in self.ledger), len(keys))

    def test_replay_after_reopen_writes_nothing(self):
        self.ledger.set_many(_key_product(), "planned")
        reopened = StatusLedger.for_store(self.store_root)
        self.assertEqual(reopened.set_many(_key_product(), "planned"), 0)
        self.assertEqual(len(reopened.pending_keys(CODES, YEARS)), len(CODES) * len(YEARS))


class ResumeTest(LedgerCase):
    def test_pending_shrinks_incrementally(self):
        keys = _key_product()
        self.ledger.plan(keys)
        self.assertEqual(len(self.ledger.pending_keys(CODES, YEARS)), 18)

        done = keys[:7]
        self.ledger.set_many(done, "positive")
        self.assertEqual(len(self.ledger.completed_keys(CODES, YEARS)), 7)
        self.assertEqual(len(self.ledger.pending_keys(CODES, YEARS)), 11)

        self.ledger.set_many(keys[7:], "zero")
        self.assertEqual(self.ledger.pending_keys(CODES, YEARS), [])
        report = self.ledger.coverage_report(CODES, YEARS)
        self.assertEqual(report["counts"]["positive"], 7)
        self.assertEqual(report["counts"]["zero"], 11)
        self.assertTrue(report["complete"])

    def test_plan_never_overwrites_a_recorded_status(self):
        self.ledger.set(CODES[0], 2020, "positive")
        self.ledger.plan(_key_product())
        self.assertEqual(self.ledger.status_of(CODES[0], 2020), "positive")


class AuditTest(LedgerCase):
    def test_history_lists_every_transition_in_order(self):
        self.ledger.set(CODES[1], 2023, "planned")
        self.ledger.set(CODES[1], 2023, "failed")
        self.ledger.set(CODES[1], 2023, "positive")
        self.assertEqual(self.ledger.history(CODES[1], 2023), ["planned", "failed", "positive"])
        entry = self.ledger.get(CODES[1], 2023)
        self.assertEqual(entry.transitions, 3)
        self.assertNotEqual(entry.first_written, "")

    def test_each_line_is_one_valid_json_record(self):
        self.ledger.set_many(_key_product()[:4], "nodata", at="2026-01-01T00:00:00+07:00")
        with open(self.ledger.path, encoding="utf-8") as handle:
            lines = [json.loads(line) for line in handle if line.strip()]
        self.assertEqual(len(lines), 4)
        for record in lines:
            self.assertEqual(sorted(record), ["adm4", "at", "status", "year"])
            self.assertEqual(record["at"], "2026-01-01T00:00:00+07:00")

    def test_every_status_is_an_allowed_value(self):
        for index, status in enumerate(STATUSES):
            self.ledger.set(CODES[0], 2020, status)
            self.assertEqual(self.ledger.status_of(CODES[0], 2020), status)

    def test_unknown_status_is_refused(self):
        with self.assertRaises(ledger_mod.LedgerError):
            self.ledger.set(CODES[0], 2020, "probably_fine")
        with self.assertRaises(ledger_mod.LedgerError):
            self.ledger.set_many([(CODES[0], 2020)], "probably_fine")


class NoDataNeverZeroTest(LedgerCase):
    def test_missing_value_maps_to_nodata_not_zero(self):
        self.assertEqual(status_for(None), "nodata")
        self.assertEqual(status_for(0), "zero")
        self.assertEqual(status_for(0.0), "zero")
        self.assertEqual(status_for(1), "positive")

    def test_recorded_values_distinguish_zero_from_missing(self):
        self.ledger.record_values(
            CODES[0], {2020: 0, 2021: None, 2022: 1234}
        )
        self.assertEqual(self.ledger.status_of(CODES[0], 2020), "zero")
        self.assertEqual(self.ledger.status_of(CODES[0], 2021), "nodata")
        self.assertEqual(self.ledger.status_of(CODES[0], 2022), "positive")

    def test_coverage_report_separates_zero_nodata_and_unrecorded(self):
        self.ledger.record_values(CODES[0], {2020: 0, 2021: None})
        report = self.ledger.coverage_report(CODES, YEARS)
        self.assertEqual(report["counts"]["zero"], 1)
        self.assertEqual(report["counts"]["nodata"], 1)
        self.assertEqual(report["counts"]["unrecorded"], 16)
        self.assertEqual(sum(report["counts"].values()), report["total"])
        self.assertFalse(report["complete"])



class CrashRecoveryTest(LedgerCase):
    """A real subprocess dies holding the lock, then a fresh process resumes."""

    def test_live_writer_blocks_a_second_writer(self):
        holder = _spawn_lock_holder(self.store_root)
        try:
            with self.assertRaises(ledger_mod.LedgerLockedError):
                self.ledger.set(CODES[0], 2020, "positive")
        finally:
            holder.kill()
            holder.wait(timeout=60)

    def test_killed_writer_is_reclaimed_and_resume_adds_no_duplicates(self):
        holder = _spawn_lock_holder(self.store_root)
        holder.kill()
        holder.wait(timeout=60)
        self.assertTrue(self.ledger.lock_path.exists(), "a dead writer left no lock to reclaim")

        # The owner pid is dead: the stranded lock is reclaimed, not refused.
        done = _run_writer(self.store_root, CODES[0], "2020", "positive")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(self.ledger.lock_path.exists())

        # Resume in another process; re-recording the same key is a no-op.
        again = _run_writer(self.store_root, CODES[0], "2020", "positive")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(self.ledger.status_of(CODES[0], 2020), "positive")
        self.assertEqual(self.ledger.history(CODES[0], 2020), ["positive"])
        self.assertEqual(len(list(self.ledger)), 1)

    def test_torn_tail_is_repaired_so_the_next_append_is_intact(self):
        self.ledger.set(CODES[0], 2020, "positive")
        with open(self.ledger.path, "a", encoding="utf-8") as handle:
            handle.write('{"adm4": "ID1101023001", "year": 2025, "sta')
        self.assertTrue(self.ledger.set(CODES[1], 2021, "zero"))
        lines = self.ledger.path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 3)
        self.assertEqual(json.loads(lines[2])["year"], 2021)
        self.assertEqual(self.ledger.fold()[(CODES[1], 2021)].status, "zero")

    def test_reading_never_steals_a_live_writers_lock(self):
        holder = _spawn_lock_holder(self.store_root)
        try:
            self.assertEqual(self.ledger.fold(), {})
            report = self.ledger.coverage_report(CODES, YEARS)
            self.assertEqual(report["counts"]["unrecorded"], 18)
            self.assertTrue(self.ledger.lock_path.exists(), "a read deleted the writer's lock")
        finally:
            holder.kill()
            holder.wait(timeout=60)

class ProtectionTest(LedgerCase):
    def test_ledger_under_protected_tree_is_refused(self):
        from integration import paths as paths_mod

        for tree in paths_mod.PROTECTED_TREES:
            with self.assertRaises(ledger_mod.LedgerError):
                StatusLedger(tree / "ledger" / "events.jsonl")


class NationalScaleTest(LedgerCase):
    """The full national key space folds without a status ambiguity."""

    def test_national_subset_coverage_sums_exactly(self):
        codes = [f"ID{index:010d}" for index in range(NATIONAL_ADM4_COUNT)]
        report = self.ledger.coverage_report(codes, YEARS)
        self.assertEqual(report["total"], NATIONAL_ADM4_COUNT * N_YEARS)
        self.assertEqual(report["desa"], NATIONAL_ADM4_COUNT)
        self.assertEqual(report["counts"]["unrecorded"], NATIONAL_ADM4_COUNT * N_YEARS)
        self.assertFalse(report["complete"])


if __name__ == "__main__":
    unittest.main()
