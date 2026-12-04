"""Phase 2X: a multi-file SADD batch with per-file provenance and safe publication.

Every fixture body is shaped exactly like a saved SADD ``get-data`` response
(see :mod:`integration.inalogpal_sadd.export`) and every store is a throwaway
temporary directory with an in-memory registry of four Simeulue villages. One
class (:class:`GenuineSingleFileTest`) additionally drives the real saved export
in ``scratch/sadd_getdata5.json`` when that file is present, and asserts the
honest limits: one genuine file, one genuine village, not a national figure.

What these tests prove:

* two accepted files for two villages publish as one union, each row carrying
  the SHA-256 of the exact file it came from;
* the same bytes imported twice are reported ``duplicate`` and change nothing;
* a file naming a village the registry does not hold is quarantined, and the
  strict default publishes *nothing* for the whole batch;
* ``--allow-partial`` publishes only the accepted files and still reports the
  batch as partial;
* a dry run writes no archive, ledger line, staging directory or summary;
* accepted bytes are preserved verbatim under ``originals/`` and the ledger
  records filename, digest, timestamp and verdict for each;
* an Excel workbook with no operator-given code is quarantined, never matched
  by sheet name;
* the published rows reach ``needs_view``, the CSV/sidecar and the API payload
  shape per village, and coverage counts only genuine files.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.fixtures import (
    KEMENDAGRI_A,
    KEMENDAGRI_B,
    KEMENDAGRI_GAP,
    StoreCase,
    fixture_crosswalk,
)
from tests.test_phase2v_needs_downstream import sadd_payload

from integration import coverage, needs_view, source_cli
from integration.inalogpal_sadd import batch as sadd_batch
from integration.inalogpal_sadd import export as sadd_export
from integration.store import IntegrationStore

GENUINE_PAYLOAD = Path(__file__).resolve().parents[1] / "scratch" / "sadd_getdata5.json"

FETCHED_AT = "2026-11-30T00:00:00+07:00"
# Kemendagri codes, and the BPS villages the fixture crosswalk proves they are.
# ``ADM4_*`` is the only identity a publication may carry.
VILLAGE_A = KEMENDAGRI_A  # 1101022001 -> ID1103040015 Fajar Harapan
VILLAGE_B = KEMENDAGRI_B  # 1101022002 -> ID1103040013 Krueng Batee
ADM4_A = "ID1103040015"
ADM4_B = "ID1103040013"
GAP = KEMENDAGRI_GAP  # 1101022015 RUAK: a recorded gap, never bound
UNKNOWN = "9999999999"  # shaped like a code; absent from the crosswalk

class BatchCase(StoreCase):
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
        # ``run_batch`` must not reach the machine's boundary file.
        store = IntegrationStore(self.paths, registry=self.registry)
        return sadd_batch.run_batch(store, [str(p) for p in payloads], **defaults)

    def ledger(self) -> list[dict]:
        return sadd_batch.read_ledger(IntegrationStore(self.paths, registry=self.registry))

    def published_rows(self) -> list[dict]:
        document = self.store.read_published("fact_needs") or {}
        return document.get("rows", [])

class MultiFilePublishTest(BatchCase):
    def test_two_files_publish_one_union_with_per_file_provenance(self):
        a = self.write("a.json", sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"))
        b = self.write("b.json", sadd_payload(VILLAGE_B, "Air", base=4, satuan="Liter"))
        summary = self.run_batch(a, b)

        self.assertEqual(summary["verdict"], "published", summary)
        self.assertEqual(summary["counts"]["accepted"], 2)
        rows = self.published_rows()
        self.assertEqual({r["admin_code"] for r in rows}, {ADM4_A, ADM4_B})
        digests = {r["admin_code"]: r["source_payload_sha256"] for r in rows}
        self.assertEqual(len(set(digests.values())), 2, "each village keeps its own file digest")
        self.assertEqual(
            digests[ADM4_A], sadd_batch.file_sha256(a)
        )

        ledger = self.ledger()
        self.assertEqual(len(ledger), 2)
        self.assertEqual({e["verdict"] for e in ledger}, {"accepted"})
        self.assertEqual({e["filename"] for e in ledger}, {"a.json", "b.json"})
        for entry in ledger:
            self.assertEqual(len(entry["sha256"]), 64)
            self.assertTrue(entry["imported_at"])
            self.assertEqual(entry["origin"], "genuine")
            self.assertTrue(Path(entry["archived"]).exists())

    def test_originals_are_byte_exact(self):
        a = self.write("a.json", sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"))
        self.run_batch(a)
        archived = Path(self.ledger()[0]["archived"])
        self.assertEqual(archived.read_bytes(), a.read_bytes())
        self.assertIn("originals", archived.parts)

    def test_same_bytes_twice_is_a_duplicate(self):
        a = self.write("a.json", sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"))
        self.assertEqual(self.run_batch(a)["verdict"], "published")
        before = len(self.published_rows())

        again = self.run_batch(a)
        self.assertEqual(again["verdict"], "skipped")
        self.assertEqual(again["counts"]["duplicate"], 1)
        self.assertIn("already imported", again["files"][0]["reason"])
        self.assertEqual(len(self.published_rows()), before)

    def test_same_file_twice_in_one_call_is_a_duplicate(self):
        a = self.write("a.json", sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"))
        b = self.write("b.json", sadd_payload(VILLAGE_B, "Air", base=4, satuan="Liter"))
        summary = self.run_batch(a, b, a)
        self.assertEqual(summary["verdict"], "published")
        self.assertEqual(summary["counts"]["duplicate"], 1)

    def test_dry_run_writes_nothing(self):
        a = self.write("a.json", sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"))
        b = self.write("b.json", sadd_payload(VILLAGE_B, "Air", base=4, satuan="Liter"))
        staging_before = list(self.paths.staging.rglob("*"))
        summary = self.run_batch(a, b, dry_run=True)

        self.assertEqual(summary["verdict"], "dry_run")
        self.assertEqual(summary["counts"]["accepted"], 2)
        self.assertEqual(len(summary["files"][0]["digest"]), 64)
        self.assertFalse(self.paths.sadd_ledger.exists())
        self.assertEqual(list(self.paths.staging.rglob("*")), staging_before)
        self.assertEqual(list(self.paths.originals.iterdir()), [])
        self.assertEqual(self.published_rows(), [])

class IdentityGateTest(BatchCase):
    def test_unknown_village_is_quarantined_and_blocks_the_batch(self):
        good = self.write("good.json", sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"))
        bad = self.write("bad.json", sadd_payload(UNKNOWN, "Beras", base=10, satuan="Kg"))
        summary = self.run_batch(good, bad)

        self.assertEqual(summary["verdict"], "refused")
        self.assertEqual(summary["counts"]["quarantined"], 1)
        self.assertIn(UNKNOWN, summary["files"][1]["reason"])
        self.assertEqual(self.published_rows(), [], "a refused file publishes nothing")
        # The refused bytes are preserved for re-examination.
        quarantined = [e for e in self.ledger() if e["verdict"] == "quarantined"]
        self.assertEqual(len(quarantined), 1)
        self.assertIn("quarantine", Path(quarantined[0]["archived"]).parts)

    def test_allow_partial_publishes_only_the_accepted_file(self):
        good = self.write("good.json", sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"))
        bad = self.write("bad.json", sadd_payload(UNKNOWN, "Beras", base=10, satuan="Kg"))
        summary = self.run_batch(good, bad, allow_partial=True)

        self.assertEqual(summary["verdict"], "partial_published")
        self.assertEqual(
            {r["admin_code"] for r in self.published_rows()}, {ADM4_A}
        )

    def test_multi_village_file_is_quarantined(self):
        body = {"estimasi": []}
        for kode in (VILLAGE_A, VILLAGE_B):
            body["estimasi"].extend(
                sadd_payload(kode, "Beras", base=5, satuan="Kg")["estimasi"]
            )
        path = self.write("two.json", body)
        summary = self.run_batch(path)
        self.assertEqual(summary["verdict"], "refused")
        self.assertEqual(summary["files"][0]["status"], sadd_batch.QUARANTINED)
        self.assertTrue(summary["files"][0]["reason"].startswith("file names 2 villages"))

    def test_crosswalk_gap_is_quarantined_with_its_own_reason(self):
        # GAP (1101022015 RUAK) has no exact BPS village in Kluet Utara; the
        # crosswalk records a gap, so it must never publish under a guessed code.
        path = self.write("gap.json", sadd_payload(GAP, "Beras", base=10, satuan="Kg"))
        summary = self.run_batch(path)
        self.assertEqual(summary["verdict"], "refused")
        self.assertEqual(summary["files"][0]["status"], sadd_batch.QUARANTINED)
        self.assertIn("unproven crosswalk gap", summary["files"][0]["reason"])
        self.assertEqual(self.published_rows(), [])

    def test_two_villages_of_one_kecamatan_publish_separately(self):
        a = self.write("a.json", sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"))
        b = self.write("b.json", sadd_payload(VILLAGE_B, "Air", base=4, satuan="Liter"))
        summary = self.run_batch(a, b)
        self.assertEqual(summary["verdict"], "published", summary)
        self.assertEqual({r["admin_code"] for r in self.published_rows()}, {ADM4_A, ADM4_B})
    def test_parser_never_stamps_the_guessed_adm4(self):
        # ``"ID" + kode_wilayah`` names a *different* village than the one the
        # code denotes (proven collision), so the parser must not stamp it. The
        # parsed rows stay unbound; only the crosswalk may set ``adm4``.
        path = self.write("one.json", sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"))
        parsed = sadd_export.load_file(
            path,
            horizon="need_7d",
            fetched_at=FETCHED_AT,
            disaster_type="Banjir",
            kode_wilayah=VILLAGE_A,
        )
        self.assertTrue(parsed.rows, "fixture should parse to at least one row")
        self.assertTrue(all("adm4" not in row for row in parsed.rows))

    def test_cross_village_block_baselines_are_quarantined(self):
        # Two item blocks of one village must share one affected-population
        # baseline. If they do not, the file merged another village's block and
        # the whole file is unprovable: it must quarantine, never publish.
        body = sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg")
        second = sadd_payload(VILLAGE_A, "Air", base=4, satuan="Liter")["estimasi"][0]
        second["child"][0]["baseline"] = 999  # a different population vector
        body["estimasi"].append(second)
        path = self.write("merged.json", body)
        summary = self.run_batch(path)
        self.assertEqual(summary["verdict"], "refused", summary)
        self.assertEqual(summary["files"][0]["status"], sadd_batch.QUARANTINED)
        self.assertIn("baseline", summary["files"][0]["reason"])
        self.assertEqual(self.published_rows(), [])

    def test_unparseable_file_is_rejected(self):
        path = self.files / "broken.json"
        path.write_text("{not json", encoding="utf-8")
        good = self.write("good.json", sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"))
        summary = self.run_batch(good, path)
        self.assertEqual(summary["verdict"], "refused")
        self.assertEqual(summary["counts"]["rejected"], 1)

class ExcelMappingTest(BatchCase):
    def test_unmapped_workbook_is_quarantined_not_guessed(self):
        path = self.files / "export.xlsx"
        path.write_bytes(b"PK\x03\x04 not a real workbook")
        summary = self.run_batch(path)
        self.assertEqual(summary["files"][0]["status"], sadd_batch.QUARANTINED)
        self.assertIn("kode_wilayah", summary["files"][0]["reason"])
        self.assertEqual(self.published_rows(), [])

class ConflictTest(BatchCase):
    def test_changed_value_under_same_key_is_a_conflict(self):
        first = self.write("v1.json", sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"))
        self.assertEqual(self.run_batch(first)["verdict"], "published")

        second = self.write("v2.json", sadd_payload(VILLAGE_A, "Beras", base=99, satuan="Kg"))
        refused = self.run_batch(second)
        self.assertEqual(refused["verdict"], "conflict")
        self.assertIn("conflict", refused["published"]["error"])
        self.assertEqual({r["value"] for r in self.published_rows()}, {70.0})

    def test_allow_overwrite_replaces_the_value(self):
        first = self.write("v1.json", sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"))
        self.run_batch(first)
        second = self.write("v2.json", sadd_payload(VILLAGE_A, "Beras", base=99, satuan="Kg"))
        allowed = self.run_batch(second, allow_overwrite=True)
        self.assertEqual(allowed["verdict"], "published")
        self.assertEqual({r["value"] for r in self.published_rows()}, {693.0})

class DownstreamTest(BatchCase):
    def test_published_batch_reaches_every_downstream_reader(self):
        a = self.write("a.json", sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"))
        b = self.write("b.json", sadd_payload(VILLAGE_B, "Air", base=4, satuan="Liter"))
        self.run_batch(a, b)

        one = needs_view.village_needs(self.store, ADM4_A)
        self.assertEqual(one["admin_code"], ADM4_A)
        self.assertEqual(one["local"]["items_total"], 1)
        self.assertEqual(one["local"]["item_catalog"][0]["item_label"], "Beras")
        self.assertIsNone(one["fallback"])
        other = needs_view.village_needs(self.store, ADM4_B)
        self.assertEqual(other["local"]["item_catalog"][0]["item_label"], "Air")

        destination = self.root / "needs.csv"
        stamp = needs_view.export_needs_csv(self.store, destination)
        self.assertEqual(stamp["rows"], len(self.published_rows()))
        sidecar = json.loads(Path(str(destination) + ".meta.json").read_text(encoding="utf-8"))
        self.assertEqual(sidecar["rows"], stamp["rows"])

    def test_coverage_counts_only_genuine_files(self):
        a = self.write("a.json", sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"))
        self.run_batch(a)
        report = coverage.inventory(self.store)["sadd_coverage"]
        self.assertEqual(report["genuine"]["villages"], [ADM4_A])
        self.assertEqual(len(report["genuine_source_files"]), 1)
        self.assertFalse(report["national"])

    def test_synthetic_origin_is_not_counted_as_genuine(self):
        a = self.write("a.json", sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"))
        self.run_batch(a, origin=sadd_batch.ORIGIN_SYNTHETIC)
        report = coverage.inventory(self.store)["sadd_coverage"]
        self.assertEqual(report["genuine"]["village_count"], 0)
        self.assertEqual(report["unaccounted"]["villages"], [ADM4_A])

class CliTest(BatchCase):
    def _namespace(self, payloads, **overrides):
        values = dict(
            store=str(self.paths.root),
            payload=[str(p) for p in payloads],
            horizon="need_7d",
            fetched_at=FETCHED_AT,
            disaster_type="Banjir",
            kode_wilayah="",
            sheet="",
            cadence="",
            estimasi_only=False,
            origin=sadd_batch.ORIGIN_GENUINE,
            publish=True,
            dry_run=False,
            allow_overwrite=False,
            allow_partial=False,
            no_registry=False,
        )
        values.update(overrides)
        return argparse.Namespace(**values)

    def _run(self, ns):
        store = IntegrationStore(self.paths, registry=self.registry)
        patcher = mock.patch.object(source_cli, "_make_store", lambda args: store)
        patcher.start()
        self.addCleanup(patcher.stop)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = source_cli.cmd_needs_batch(ns)
        return code, out.getvalue() + err.getvalue()

    def test_cli_publishes_and_returns_zero(self):
        a = self.write("a.json", sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"))
        b = self.write("b.json", sadd_payload(VILLAGE_B, "Air", base=4, satuan="Liter"))
        code, output = self._run(self._namespace([a, b]))
        self.assertEqual(code, 0, output)
        self.assertEqual(json.loads(output)["verdict"], "published")

    def test_cli_refuses_batch_with_unknown_village(self):
        good = self.write("good.json", sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"))
        bad = self.write("bad.json", sadd_payload(UNKNOWN, "Beras", base=10, satuan="Kg"))
        code, output = self._run(self._namespace([good, bad]))
        self.assertEqual(code, 1, output)
        self.assertEqual(json.loads(output)["verdict"], "refused")

class GenuineSingleFileTest(unittest.TestCase):
    """The real saved export is one village; the report must say exactly that."""

    def setUp(self) -> None:
        if not GENUINE_PAYLOAD.exists():
            self.skipTest("genuine scratch/sadd_getdata5.json is not present")
        self._tmp = tempfile.TemporaryDirectory(prefix="p2x-genuine-")
        self.addCleanup(self._tmp.cleanup)
        from integration.paths import StorePaths
        from integration.registry import DesaRecord, DesaRegistry

        self.paths = StorePaths.at(Path(self._tmp.name) / "store").ensure()
        # The genuine export's Kemendagri code 1101022001 is Fajar Harapan
        # (Kluet Utara, Aceh Selatan) = BPS ID1103040015, not ID1101022001
        # (Kahat, Simeulue) — that collision is why the crosswalk exists.
        self.registry = DesaRegistry(
            [
                DesaRecord(
                    "ID1103040015", "ID1103040", "ID1103", "ID11", "ID",
                    "Fajar Harapan", "Kluet Utara", "Aceh Selatan", "Aceh",
                )
            ]
        )
        fixture_crosswalk().save(self.paths)
        self.store = IntegrationStore(self.paths, registry=self.registry)

    def test_one_genuine_file_one_village_not_national(self):
        summary = sadd_batch.run_batch(
            self.store,
            [str(GENUINE_PAYLOAD)],
            horizon="need_7d",
            fetched_at=FETCHED_AT,
            publish=True,
        )
        self.assertEqual(summary["verdict"], "published", summary)
        self.assertEqual(summary["files"][0]["identity"], {"1101022001": "ID1103040015"})

        report = coverage.sadd_coverage(self.store)
        self.assertEqual(report["genuine"]["villages"], ["ID1103040015"])
        self.assertEqual(len(report["genuine_source_files"]), 1)
        self.assertEqual(
            report["genuine_source_files"][0]["sha256"], sadd_batch.file_sha256(GENUINE_PAYLOAD)
        )
        self.assertFalse(report["national"])

if __name__ == "__main__":
    unittest.main()
