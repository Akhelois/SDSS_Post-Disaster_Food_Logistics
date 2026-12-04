"""Phase 2N tests: acquisition interfaces for the two authorization-gated sources.

National Dukcapil and live SADD are **not** available to this phase. What is
tested is the interface that a future authorized run must use, and that it
cannot invent a value:

* the national Dukcapil reader derives the ADM4 code from the boundary file's
  10-digit ``bps_kode_desa_kelurahan``, never from a village name, keeps
  unmatched codes in a ledger, and turns a blank KK cell into a skip (never 0);
* a delivery whose rows belong to another semester is skipped, not relabelled;
* the SADD ingest recognises a re-delivered payload by its SHA-256
  (incremental), keeps ``fetched_at`` caller-supplied (idempotent keys), and
  refuses any URL — the publisher's robots/Content-Signal policy forbids fetch;
* the scheduler declares both jobs with an explicit gate and registers no
  handler for them, so they stay blocked rather than silently no-op.

Temporary files and an in-memory registry only; no network, no real store.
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

from integration import scheduler  # noqa: E402
from integration.dukcapil import national  # noqa: E402
from integration.inalogpal_sadd import access, export, ingest  # noqa: E402
from integration.paths import StorePaths  # noqa: E402
from integration.registry import DesaRecord, DesaRegistry  # noqa: E402
from integration.store import IntegrationStore  # noqa: E402

SEPATIN = "ID6403120001"
NEIGHBOUR = "ID6403120002"
NATIONAL_HEADER = (
    "tahun,semester,satuan,provinsi,kabupaten_kota,kecamatan,desa_kelurahan,"
    "bps_kode_desa_kelurahan,jumlah_kepala_keluarga\n"
)


def _national_csv(rows: list[tuple[str, str, str, str]]) -> bytes:
    lines = [NATIONAL_HEADER]
    for code, kk, year, semester in rows:
        lines.append(
            f"{year},{semester},KEPALA KELUARGA,Aceh,Aceh Selatan,Kluet Utara,"
            f"Desa,{code},{kk}\n"
        )
    return "".join(lines).encode("utf-8")


class NationalIntakeTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="p2n-nat-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.registry = DesaRegistry(
            [
                DesaRecord(SEPATIN, "ID6403120", "ID6403", "ID64", "ID", "Sepatin", "Anggana", "Kutai Kartanegara", "Kalimantan Timur"),
                DesaRecord(NEIGHBOUR, "ID6403120", "ID6403", "ID64", "ID", "Sidomulyo", "Anggana", "Kutai Kartanegara", "Kalimantan Timur"),
            ]
        )

    def _delivery(self, payload: bytes, year: str = "2024", semester: str = "S2"):
        path = self.root / f"{year}-{semester}.csv"
        path.write_bytes(payload)
        return national.Delivery(year=year, semester=semester, path=path)

    def test_codes_are_matched_by_boundary_code_only(self) -> None:
        delivery = self._delivery(
            _national_csv(
                [
                    ("6403120001", "1200", "2024", "S2"),
                    ("6403120002", "1300", "2024", "S2"),
                ]
            )
        )
        result = national.read_delivery(delivery, known_adm4=self.registry.codes())

        self.assertEqual([row["adm4"] for row in result.rows], [SEPATIN, NEIGHBOUR])
        self.assertEqual([row["value"] for row in result.rows], [1200, 1300])
        self.assertEqual({row["unit"] for row in result.rows}, {"kk"})
        self.assertEqual(result.unmatched, [])
        self.assertEqual(result.as_meta()["authorization_gate"], "E4")

    def test_unmatched_code_is_ledgered_not_dropped_silently(self) -> None:
        delivery = self._delivery(
            _national_csv([("9999012001", "50", "2024", "S2")])
        )
        result = national.read_delivery(delivery, known_adm4=self.registry.codes())

        self.assertEqual(result.rows, [])
        self.assertEqual(len(result.unmatched), 1)
        self.assertEqual(result.unmatched[0]["adm4"], "ID9999012001")
        self.assertEqual(result.unmatched[0]["value"], 50)

    def test_blank_kk_is_skipped_never_zero(self) -> None:
        delivery = self._delivery(
            _national_csv([("6403120001", "", "2024", "S2")])
        )
        result = national.read_delivery(delivery, known_adm4=self.registry.codes())
        self.assertEqual(result.rows, [])
        self.assertEqual(result.skipped[0]["reason"], "blank jumlah_kepala_keluarga")

    def test_row_from_another_semester_is_not_relabelled(self) -> None:
        delivery = self._delivery(
            _national_csv([("6403120001", "10", "2023", "S1")])
        )
        result = national.read_delivery(delivery, known_adm4=self.registry.codes())
        self.assertEqual(result.rows, [])
        self.assertIn("does not match delivery", result.skipped[0]["reason"])

    def test_url_delivery_is_refused(self) -> None:
        delivery = national.Delivery(
            year="2024", semester="S2", path=Path("https://example.invalid/x.csv")
        )
        with self.assertRaises(national.NationalIntakeError):
            national.read_delivery(delivery)

    def test_plan_reports_duplicates_and_missing_files(self) -> None:
        payload = _national_csv([("6403120001", "10", "2024", "S2")])
        first = self._delivery(payload)
        second = self._delivery(payload)
        missing = national.Delivery(
            year="2024", semester="S1", path=self.root / "absent.csv"
        )
        plan = national.plan([first, second, missing])
        self.assertFalse(plan["ready"])
        self.assertEqual(plan["duplicate_deliveries"], ["2024-S2"])
        self.assertEqual(len(plan["missing_files"]), 1)

    def test_status_never_claims_complete_national_coverage(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="p2n-nat-store-")
        self.addCleanup(tmp.cleanup)
        store = IntegrationStore(
            StorePaths.at(Path(tmp.name) / "store").ensure(), registry=self.registry
        )
        status = national.national_status(store)
        self.assertFalse(status["complete_national"])
        self.assertEqual(status["authorization_gate"], "E4")
        self.assertIn("no authorized national Dukcapil", status["reason"])


def _sadd_payload(kode: str = "6403120001", value: float = 12.5) -> dict:
    return {
        "estimasi": [
            {
                "kode_wilayah": kode,
                "nama": "Air Minum",
                "unit": "daily",
                "satuan": "liter",
                "child": [
                    {
                        "nama": "KK terdampak",
                        "need_7d": value,
                        "baseline": 300,
                        "estimasi": value,
                    }
                ],
            }
        ]
    }


class SaddIngestTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="p2n-sadd-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.paths = StorePaths.at(self.root / "store").ensure()
        self.registry = DesaRegistry(
            [DesaRecord(SEPATIN, "ID6403120", "ID6403", "ID64", "ID", "Sepatin", "Anggana", "Kutai Kartanegara", "Kalimantan Timur")]
        )
        self.store = IntegrationStore(self.paths, registry=self.registry)

    def _save(self, payload: dict, name: str = "sadd.json") -> Path:
        path = self.root / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_url_input_is_refused_while_api_is_verified(self) -> None:
        # require_manual_export guards a *file* intake: a URL is refused even
        # though the calculator's own JSON API is verified (phase 2AJ).
        with self.assertRaises(access.ManualExportRequired):
            access.require_manual_export("https://satudata.inalogpal.go.id/api")
        self.assertTrue(access.POLICY.automated_fetch)

    def test_plan_recognises_re_delivery_by_sha256(self) -> None:
        path = self._save(_sadd_payload())
        digest = export.load_file(path, horizon="need_7d", fetched_at="2026-11-25T00:00:00Z").payload_sha256
        candidate = {
            "path": str(path),
            "horizon": "need_7d",
            "fetched_at": "2026-11-25T00:00:00Z",
            "payload_sha256": digest,
        }
        fresh = ingest.plan([candidate])
        self.assertTrue(fresh.as_dict()["ready"])
        again = ingest.plan([candidate], already_ingested=[digest])
        self.assertEqual(len(again.duplicate), 1)
        self.assertEqual(again.new, [])

    def test_stage_payload_builds_fact_needs_rows_without_publishing(self) -> None:
        path = self._save(_sadd_payload())
        details = ingest.stage_payload(
            self.store, path, horizon="need_7d", fetched_at="2026-11-25T00:00:00Z"
        )
        self.assertEqual(details["rows_staged"], 1)
        self.assertEqual(details["provenance"]["authorization_gate"], "E1")
        self.assertIsNone(self.store.read_published("fact_needs"))

    def test_null_horizon_is_data_not_zero(self) -> None:
        payload = _sadd_payload()
        payload["estimasi"][0]["child"][0]["need_7d"] = None
        path = self._save(payload)
        parsed = export.load_file(path, horizon="need_7d", fetched_at="2026-11-25T00:00:00Z")
        self.assertEqual(parsed.rows, [])
        self.assertEqual(parsed.skipped[0]["reason"], "need_7d is null")

    def test_scheduler_declares_gated_jobs_without_handlers(self) -> None:
        handlers = scheduler.default_handlers()
        for name in ("dukcapil_import", "inalogpal_needs_refresh", "worldpop_refresh"):
            spec = scheduler.get_job(name)
            self.assertNotIn(name, handlers)
            if name != "worldpop_refresh":
                self.assertTrue(spec.requires_authorization)
                self.assertTrue(spec.authorization_gate)

    def test_status_reports_gate_and_never_claims_automation(self) -> None:
        status = ingest.status(self.store)
        self.assertEqual(status["authorization_gate"], "E1")
        self.assertTrue(status["requires_authorization"])
        self.assertFalse(status["automated_fetch"])


if __name__ == "__main__":
    unittest.main()
