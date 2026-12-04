"""Phase 2b C5 (SADD) + C6 (Dukcapil KK) acceptance tests.

Synthetic files only: no test reads project data, calls the network, or touches
the application. The point of each case is that the adapter refuses to merge
measurements it cannot prove:

* SADD values are calculator estimates with a recorded baseline,
* Jabar KK joins only through a 10-digit BPS code the registry knows,
* Demak KK is never joined because its code suffix is not BPS-ordered,
* exports are reproducible and the combined file drops non-matching rows.
"""

from __future__ import annotations

import csv
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from integration import coverage, export_csv  # noqa: E402
from integration.dukcapil import demak, jabar  # noqa: E402
from integration.inalogpal_sadd import access, export as sadd  # noqa: E402
from integration.paths import StorePaths  # noqa: E402
from integration.registry import DesaRecord, DesaRegistry  # noqa: E402
from integration.sources import get_spec  # noqa: E402
from integration.store import IntegrationStore  # noqa: E402
from integration.inalogpal_sadd.sadd_rows import bound_rows  # noqa: E402
from fixtures import fixture_crosswalk  # noqa: E402

# The registry's two desa are the BPS villages the fixture crosswalk proves from
# Kemendagri codes; the SADD cases below bind a row to ``SADD_KODE`` and expect
# exactly ``SADD_VILLAGE`` back.
SADD_KODE = "1101022001"
SADD_VILLAGE = "ID1103040015"
SADD_EVIDENCE = (
    "kemendagri FAJAR HARAPAN/KLUET UTARA/ACEH SELATAN/ACEH "
    "== bps FAJAR HARAPAN/KLUET UTARA/ACEH SELATAN/ACEH"
)
KNOWN = (SADD_VILLAGE, "ID1103040013")

#: The BPS codes the household CSV uses. They are the fixture villages the
#: crosswalk proves, so one store can hold both a SADD need and a household row
#: for the same village and the join has something to join.
BPS_A, BPS_B, BPS_UNKNOWN = "1103040015", "1103040013", "1103049999"
UNKNOWN = "ID3201010999"

def _records() -> list[DesaRecord]:
    out = []
    for adm4 in KNOWN:
        out.append(
            DesaRecord(adm4, adm4[:7], adm4[:6], adm4[:4], "ID", "Desa", "Kec", "Kab", "Prov")
        )
    return out


SADD_PAYLOAD = {
    "bencana": [],
    "estimasi": [
        {
            "kode_wilayah": SADD_KODE,
            "nama": "Air Minum",
            "satuan": "Liter",
            "unit": "daily",
            "child": [
                {
                    "nama": "Umum",
                    "baseline": 765,
                    "estimasi": 765,
                    "need_1d": 15300,
                    "need_7d": 107100,
                    "need_14d": None,
                    "need_30d": None,
                    "need_event": None,
                }
            ],
        }
    ],
}


class Case(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="p2b-c5c6-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.store = IntegrationStore(
            StorePaths.at(self.root / "store").ensure(),
            registry=DesaRegistry(_records()),
        )
        # The crosswalk every SADD row is bound through; without it no
        # Kemendagri code is provable and each needs row is refused.
        self.crosswalk = fixture_crosswalk()
        self.crosswalk.save(self.store.paths)

    def publish(self, dataset: str, rows: list[dict], source: str, provenance: dict):
        batch = self.store.stage_rows(dataset, rows, source=source, provenance=provenance)
        spec = get_spec(dataset)
        result = self.store.validate_batch(batch, spec)
        run = self.store.publish_batch(batch, spec, result)
        return batch, result, run


# --------------------------------------------------------------------------
# C5 — SADD calculator
# --------------------------------------------------------------------------
class SaddCase(Case):
    def payload_file(self) -> Path:
        path = self.root / "sadd.json"
        path.write_text(json.dumps(SADD_PAYLOAD), encoding="utf-8")
        return path

    def test_estimates_keep_baseline_and_horizon(self) -> None:
        export = sadd.load_file(
            self.payload_file(), horizon="need_7d", fetched_at="2026-11-20T10:00:00+07:00"
        )
        self.assertEqual(len(export.rows), 1)
        row = export.rows[0]
        self.assertEqual(row["value"], 107100.0)
        self.assertEqual(row["baseline"], 765, "affected population must stay attached")
        self.assertEqual(row["measure_kind"], "calculator_estimate")
        self.assertEqual(row["horizon"], "need_7d")
        self.assertTrue(export.payload_sha256)

    def test_null_horizon_is_absent_not_zero(self) -> None:
        export = sadd.load_file(
            self.payload_file(), horizon="need_14d", fetched_at="2026-11-20T10:00:00+07:00"
        )
        self.assertEqual(export.rows, [])
        self.assertEqual(export.skipped[0]["reason"], "need_14d is null")

    def test_url_input_is_refused_even_though_api_is_verified(self) -> None:
        # The calculator's own JSON API is verified (phase 2AJ), but this
        # loader ingests a *file*; a URL is still refused, never fetched.
        with self.assertRaises(access.ManualExportRequired):
            sadd.load_file("https://satudata.inalogpal.go.id/data", horizon="need_1d", fetched_at="x")
        self.assertTrue(access.POLICY.automated_fetch)

    def test_integration_mechanism_is_the_verified_json_api(self) -> None:
        mechanism = access.POLICY.integration_mechanism()
        self.assertEqual(mechanism["kind"], "verified_public_json_api_of_the_operator_calculator")
        self.assertEqual(mechanism["automated_retrieval_authorized"], "yes, with operator opt-in + authorization")
        self.assertEqual(mechanism["page_url"], "https://inalogpal.bnpb.go.id/sadd/")

    def test_publishes_to_fact_needs(self) -> None:
        export = sadd.load_file(
            self.payload_file(), horizon="need_1d", fetched_at="2026-11-20T10:00:00+07:00"
        )
        # The parser only guesses ``"ID" + kode_wilayah``; the store path binds
        # through the crosswalk, which is what this case must exercise.
        rows = bound_rows(self.store, export.rows)
        self.assertEqual({r["adm4"] for r in rows}, {SADD_VILLAGE})
        _, result, run = self.publish(
            "fact_needs",
            rows,
            "inalogpal_sadd",
            {"dataset_version": "SADD-EXPORT-TEST", "importer": "test", "unit": "calc_unit"},
        )
        self.assertEqual(result.provenance_errors, [])
        self.assertEqual(run.status, "success", run.error)
        published = self.store.read_published("fact_needs")
        self.assertEqual(published["rows"][0]["admin_code"], SADD_VILLAGE)
        self.assertEqual(published["rows"][0]["baseline"], 765)


# --------------------------------------------------------------------------
# C6 — Dukcapil households
# --------------------------------------------------------------------------
def write_jabar_csv(path: Path, rows: list[tuple[str, str, int, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "id",
                "kode_provinsi",
                "nama_provinsi",
                "bps_kode_kabupaten_kota",
                "bps_nama_kabupaten_kota",
                "bps_kode_kecamatan",
                "bps_nama_kecamatan",
                "bps_kode_desa_kelurahan",
                "bps_nama_desa_kelurahan",
                "jumlah_kepala_keluarga",
                "satuan",
                "tahun",
            ]
        )
        for index, (code, year, value, _) in enumerate(rows, start=1):
            writer.writerow(
                [
                    index,
                    "32",
                    "JAWA BARAT",
                    "3201",
                    "KABUPATEN BOGOR",
                    "3201010",
                    "KEC",
                    code,
                    "DESA",
                    value,
                    "KEPALA KELUARGA",
                    year,
                ]
            )


class JabarCase(Case):
    def test_matches_known_codes_and_flags_the_rest(self) -> None:
        path = self.root / "wjb.csv"
        write_jabar_csv(
            path,
            [
                (BPS_A, "2023", 111, ""),
                (BPS_B, "2023", 222, ""),
                (BPS_UNKNOWN, "2023", 333, ""),
            ],
        )
        export = jabar.load_csv(path, known_adm4=KNOWN)
        self.assertEqual(len(export.rows), 2)
        self.assertEqual(len(export.unmatched), 1)
        self.assertEqual(export.unmatched[0]["source_code"], BPS_UNKNOWN)
        self.assertEqual(export.unmatched[0]["join_status"], "unmatched")
        self.assertNotIn("adm4", export.unmatched[0])

    def test_publishes_three_years_as_separate_rows(self) -> None:
        path = self.root / "wjb.csv"
        write_jabar_csv(
            path,
            [
                (BPS_A, "2020", 100, ""),
                (BPS_A, "2022", 120, ""),
                (BPS_A, "2023", 140, ""),
            ],
        )
        export = jabar.load_csv(path, known_adm4=KNOWN)
        _, result, run = self.publish(
            "fact_households",
            export.rows,
            "dukcapil",
            {"dataset_version": "DUKCAPIL-JABAR-TEST", "importer": "test", "unit": "kk"},
        )
        self.assertEqual(result.errors, [], result.summary())
        self.assertEqual(run.status, "success", run.error)
        published = self.store.read_published("fact_households")
        self.assertEqual(len(published["rows"]), 3)
        self.assertEqual({r["period"] for r in published["rows"]}, {"2020", "2022", "2023"})
        for row in published["rows"]:
            self.assertEqual(row["unit"], "kk")


def write_demak_xls(path: Path) -> None:
    path.write_text(
        """<?xml version="1.0"?>
<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"
 xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">
 <Worksheet ss:Name="Page 1"><Table>
  <Row><Cell><Data ss:Type="String">Laporan Jumlah KK</Data></Cell></Row>
  <Row><Cell><Data ss:Type="String">Kabupaten/Kota : 33.21 DEMAK</Data></Cell></Row>
  <Row><Cell><Data ss:Type="String">Kecamatan : 33.21.01 MRANGGEN</Data></Cell></Row>
  <Row><Cell><Data ss:Type="String">No</Data></Cell><Cell><Data ss:Type="String">Desa/Kelurahan</Data></Cell></Row>
  <Row><Cell><Data ss:Type="String">Kode</Data></Cell><Cell><Data ss:Type="String">Nama</Data></Cell></Row>
  <Row>
   <Cell><Data ss:Type="String">1</Data></Cell>
   <Cell><Data ss:Type="String">2001</Data></Cell>
   <Cell><Data ss:Type="String">BANYUMENENG</Data></Cell>
   <Cell ss:Index="8"><Data ss:Type="Number">2649</Data></Cell>
  </Row>
  <Row>
   <Cell><Data ss:Type="String">2</Data></Cell>
   <Cell><Data ss:Type="String">2002</Data></Cell>
   <Cell><Data ss:Type="String">KEBONBATUR</Data></Cell>
  </Row>
  <Row><Cell><Data ss:Type="String">Jumlah Total</Data></Cell>
   <Cell ss:Index="8"><Data ss:Type="Number">2649</Data></Cell></Row>
 </Table></Worksheet>
</Workbook>
""",
        encoding="utf-8",
    )


class DemakCase(Case):
    def test_parses_by_column_index_and_skips_blank(self) -> None:
        path = self.root / "demak.xls"
        write_demak_xls(path)
        export = demak.load_workbook(path, period="2024")
        self.assertEqual(export.kabupaten, "33.21 DEMAK")
        self.assertEqual(len(export.rows), 1)
        self.assertEqual(export.rows[0]["value"], 2649)
        self.assertEqual(export.total_kk, 2649)
        self.assertEqual(export.declared_total, 2649)
        self.assertTrue(any("blank" in s["reason"] for s in export.skipped))

    def test_never_produces_an_adm4(self) -> None:
        path = self.root / "demak.xls"
        write_demak_xls(path)
        export = demak.load_workbook(path, period="2024")
        for row in export.rows:
            self.assertNotIn("adm4", row)
            self.assertEqual(row["source_code"], "2001")

    def test_period_is_required(self) -> None:
        path = self.root / "demak.xls"
        write_demak_xls(path)
        with self.assertRaises(demak.WorkbookError):
            demak.load_workbook(path, period="")


# --------------------------------------------------------------------------
# coverage + export
# --------------------------------------------------------------------------
class CoverageExportCase(Case):
    def _publish_households(self) -> None:
        path = self.root / "wjb.csv"
        write_jabar_csv(path, [(BPS_A, "2023", 140, ""), (BPS_B, "2023", 90, "")])
        export = jabar.load_csv(path, known_adm4=KNOWN)
        self.publish(
            "fact_households",
            export.rows,
            "dukcapil",
            {"dataset_version": "DUKCAPIL-JABAR-TEST", "importer": "test", "unit": "kk"},
        )

    def test_coverage_reports_published_rows(self) -> None:
        self._publish_households()
        report = coverage.inventory(self.store)
        fam = report["families"]["fact_households"]
        self.assertTrue(fam["published"]["published"])
        self.assertEqual(fam["published"]["rows"], 2)
        self.assertIn("dukcapil_jabar", fam["sources"])
        self.assertIn("fact_needs", report["families"])

    def test_export_is_reproducible(self) -> None:
        self._publish_households()
        first = self.root / "a.csv"
        second = self.root / "b.csv"
        stamp_a = export_csv.export_dataset(self.store, "fact_households", first)
        stamp_b = export_csv.export_dataset(self.store, "fact_households", second)
        self.assertEqual(first.read_text(encoding="utf-8"), second.read_text(encoding="utf-8"))
        # The export timestamp differs; the CSV hash must not.
        self.assertEqual(stamp_a["csv_sha256"], stamp_b["csv_sha256"])
        meta = json.loads(Path(str(first) + ".meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["rows"], 2)

    def test_join_drops_rows_missing_on_either_side(self) -> None:
        # Households cover only the first desa; needs cover both known desa, so
        # the join must drop the one without a household row.
        path = self.root / "wjb.csv"
        write_jabar_csv(path, [(BPS_A, "2023", 140, "")])
        self.publish(
            "fact_households",
            jabar.load_csv(path, known_adm4=KNOWN).rows,
            "dukcapil",
            {"dataset_version": "DUKCAPIL-JABAR-TEST", "importer": "test", "unit": "kk"},
        )
        needs_rows = []
        for village, kode, evidence in (
            (SADD_VILLAGE, SADD_KODE, SADD_EVIDENCE),
            ("ID1103040013", "1101022002", (
                "kemendagri KRUENG BATEE/KLUET UTARA/ACEH SELATAN/ACEH "
                "== bps KRUENG BATEE/KLUET UTARA/ACEH SELATAN/ACEH"
            )),
        ):
            needs_rows.append(
                {
                    "adm4": village,
                    "kode_wilayah": kode,
                    "source": "inalogpal_sadd",
                    "disaster_type": "Banjir",
                    "category_code": "air_minum",
                    "subgroup_code": "umum",
                    "item_label": "Air Minum",
                    "section": "estimasi",
                    "measure_kind": "calculator_estimate",
                    "horizon": "need_7d",
                    "source_payload_sha256": "d" * 64,
                    "identity_evidence": evidence,
                    "value": 10.0,
                    "unit": "calc_unit",
                    "fetched_at": "2026-11-20T10:00:00+07:00",
                }
            )
        self.publish(
            "fact_needs",
            needs_rows,
            "inalogpal_sadd",
            {"dataset_version": "SADD-TEST", "importer": "test", "unit": "calc_unit"},
        )
        out = self.root / "join.csv"
        stamp = export_csv.export_join(
            self.store, out, left="fact_households", right="fact_needs"
        )
        self.assertEqual(stamp["rows"], 1, "only the shared ADMIN code may appear")
        text = out.read_text(encoding="utf-8")
        self.assertIn(SADD_VILLAGE, text)
        self.assertNotIn("ID1103040013", text)


if __name__ == "__main__":
    unittest.main()
