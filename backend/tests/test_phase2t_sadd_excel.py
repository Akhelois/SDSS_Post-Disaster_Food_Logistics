"""Phase 2T: the SADD ''Export Excel'' workbook path.

**Every workbook here is synthetic.** No genuine SADD export file exists in
this repository, so these tests do not and cannot prove the adapter reads a
real export. They prove the reader agrees with the layout the page's own
SheetJS generator writes, as reconstructed from
``backend/scratch/node_2.BzQyFREd.js``:

* two header rows (0-based 1 and 2); ``Kategori`` starts each table;
* left table columns 0-7: items, population, baseline, estimasi, 1/7/14/30 days;
* right table ("Data Real") columns 9-15: the same shape, offset by 9;
* the item and population cells are merged vertically over both header rows,
  so their labels live on row 1 while row 2 holds only the day labels;
* day cells are strings formatted ``"<de-DE number> <satuan>"``;
* ``Ot`` formats with ``toLocaleString("de-DE")`` -> ``1.344`` for 1344.
"""

from __future__ import annotations

import unittest

from tests.fixtures import DESA, StoreCase

from integration.inalogpal_sadd import export as sadd
from integration.inalogpal_sadd import excel as sadd_excel
from integration.inalogpal_sadd.excel import ExcelMappingError
from integration.sources import NEEDS

try:
    import openpyxl
except ImportError:  # pragma: no cover - optional dependency
    openpyxl = None

KODE = "1101022001"  # DESA[0] without the ID prefix

# Header rows exactly as `$c`/`Ua`/`Wa`/`Gc`/`Kc` build them.
HEADER_TOP = [
    "Kategori", "Items", "Baseline (penduduk)", "Estimasi (penduduk)",
    "Estimasi Kebutuhan", None, None, None,
    "",
    "Kategori", "Items", "Baseline (penduduk)", "Estimasi (penduduk)",
    "Estimasi Kebutuhan", None, None,
]
HEADER_DAYS = [
    None, None, None, None, "1 Hari", "7 Hari", "14 Hari", "1 Bulan",
    "",
    None, None, None, None, "1 Hari", "7 Hari", "14 Hari", "1 Bulan",
]

# Data rows: item label on the first row of its group, child labels below.
DATA_ROWS = [
    ["Air Minum", "Air Minum", 1000, 1200, "15.300 Liter", "107.100 Liter",
     "214.200 Liter", "459.000 Liter", "",
     "Air Minum", "Air Minum", 1000, 1200, "20.000 Liter", "140.000 Liter",
     "280.000 Liter", "600.000 Liter"],
    ["Makanan", "Beras", None, 3, "1.344 Kg", "9.408 Kg", "", "",
     "", "Beras", None, 3, "2.000 Kg", "", "", ""],
]


@unittest.skipIf(openpyxl is None, "openpyxl not installed")
class SaddWorkbookCase(StoreCase):
    def write(self, rows=None, *, sheet_name="Aceh Selatan", extra_sheets=()):
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.title = sheet_name
        for row in rows if rows is not None else [HEADER_TOP, HEADER_DAYS, *DATA_ROWS]:
            sheet.append(row)
        for name in extra_sheets:
            extra = book.create_sheet(name)
            for row in [HEADER_TOP, HEADER_DAYS, *DATA_ROWS]:
                extra.append(row)
        path = self.root / "sadd-synthetic.xlsx"
        book.save(path)
        return path

    # -- payload level -------------------------------------------------
    def test_payload_keeps_both_tables_and_dynamic_labels(self):
        payload = sadd_excel.workbook_to_payload(self.write(), kode_wilayah=KODE, cadence="daily")
        self.assertEqual([b["nama"] for b in payload["estimasi"]], ["Air Minum", "Makanan"])
        self.assertEqual([b["nama"] for b in payload["bencana"]], ["Air Minum"])
        self.assertEqual(payload["estimasi"][1]["child"][0]["nama"], "Beras")
        air = payload["estimasi"][0]
        self.assertEqual(air["kode_wilayah"], KODE)
        self.assertEqual(air["satuan"], "Liter")
        self.assertEqual(air["child"][0]["need_7d"], 107100.0)
        self.assertEqual(payload["cadence"], "daily")

    def test_missing_cells_stay_null(self):
        payload = sadd_excel.workbook_to_payload(self.write(), kode_wilayah=KODE, cadence="daily")
        beras = payload["estimasi"][1]["child"][0]
        self.assertIsNone(beras["baseline"])
        self.assertIsNone(beras["need_14d"])
        self.assertIsNone(beras["need_30d"])
        self.assertEqual(sadd_excel.split_value_and_unit(""), (None, None))

    def test_estimasi_only_skips_data_real(self):
        payload = sadd_excel.workbook_to_payload(
            self.write(), kode_wilayah=KODE, cadence="daily", include_reported=False
        )
        self.assertEqual(payload["bencana"], [])

    # -- export level --------------------------------------------------
    def test_parse_export_emits_distinct_sections(self):
        export = sadd.load_file(
            self.write(),
            kode_wilayah=KODE,
            horizon="need_7d",
            fetched_at="2026-11-26T00:00:00Z",
            disaster_type="Banjir",
            cadence="daily",
        )
        self.assertEqual(len(export.rows), 3)
        self.assertEqual(export.sections, {"estimasi": 2, "bencana": 1})
        self.assertEqual(export.skipped, [])
        kinds = {r["section"]: r["measure_kind"] for r in export.rows}
        self.assertEqual(kinds, {"estimasi": "calculator_estimate", "bencana": "reported_need"})
        by_key = {(r["category_code"], r["section"]): r for r in export.rows}
        self.assertEqual(by_key[("air_minum", "estimasi")]["value"], 107100.0)
        self.assertEqual(by_key[("air_minum", "bencana")]["value"], 140000.0)
        self.assertEqual(by_key[("makanan", "estimasi")]["value"], 9408.0)
        self.assertEqual(by_key[("makanan", "estimasi")]["subgroup_code"], "beras")
        # The parser never guesses the BPS village from the Kemendagri code:
        # ``"ID"+kode`` is a different village on a collision, so adm4 stays
        # empty here and only the crosswalk may bind it.
        self.assertNotIn("adm4", by_key[("air_minum", "estimasi")])
        # The stamped hash is over the bytes actually read.
        import hashlib

        self.assertEqual(
            export.payload_sha256,
            hashlib.sha256((self.root / "sadd-synthetic.xlsx").read_bytes()).hexdigest(),
        )

    def test_horizon_null_is_skipped_not_zero(self):
        export = sadd.load_file(
            self.write(), kode_wilayah=KODE, horizon="need_30d",
            fetched_at="2026-11-26T00:00:00Z", cadence="daily",
        )
        # Beras has no 30-day cell in either table; only the two Air Minum rows remain.
        self.assertEqual(sorted(r["value"] for r in export.rows), [459000.0, 600000.0])
        self.assertEqual({s["reason"] for s in export.skipped}, {"need_30d is null"})

    # -- refusals ------------------------------------------------------
    def test_multiple_sheets_need_the_sheet_named(self):
        path = self.write(extra_sheets=("Krueng Batee",))
        with self.assertRaises(ExcelMappingError):
            sadd_excel.workbook_to_payload(path, kode_wilayah=KODE, cadence="daily")
        only = sadd_excel.workbook_to_payload(
            path, kode_wilayah=KODE, sheet="Krueng Batee", cadence="daily"
        )
        self.assertEqual(len(only["estimasi"]), 2)  # just the named sheet
        with self.assertRaises(ExcelMappingError):
            sadd_excel.workbook_to_payload(
                path, kode_wilayah=KODE, sheet="Rumus", cadence="daily"
            )

    def test_xlsx_without_village_code_is_refused(self):
        with self.assertRaises(ExcelMappingError):
            sadd.load_file(
                self.write(), horizon="need_1d", fetched_at="2026-11-26T00:00:00Z",
                cadence="daily",
            )

    def test_per_sheet_codes_must_cover_every_sheet(self):
        path = self.write(extra_sheets=("Krueng Batee",))
        with self.assertRaises(ExcelMappingError):
            sadd_excel.workbook_to_payload(
                path, kode_wilayah_by_sheet={"Aceh Selatan": KODE}, cadence="daily"
            )
        both = sadd_excel.workbook_to_payload(
            path,
            kode_wilayah_by_sheet={"Aceh Selatan": KODE, "Krueng Batee": "1101022002"},
            cadence="daily",
        )
        self.assertEqual(
            {b["kode_wilayah"] for b in both["estimasi"]}, {KODE, "1101022002"}
        )

    def test_ambiguous_cadence_is_refused(self):
        rows = [list(r) for r in (HEADER_TOP, HEADER_DAYS, DATA_ROWS[0])]
        for horizon_column in (5, 6, 7):  # blank every column but the first day
            rows[-1][horizon_column] = ""
            rows[-1][horizon_column + 9] = ""
        with self.assertRaises(ExcelMappingError):
            sadd_excel.workbook_to_payload(self.write(rows), kode_wilayah=KODE)

    # -- store ---------------------------------------------------------
    def test_workbook_rows_validate_and_publish(self):
        from integration.inalogpal_sadd import ingest

        result = ingest.stage_payload(
            self.store, str(self.write()), horizon="need_7d",
            fetched_at="2026-11-26T00:00:00Z", disaster_type="Banjir",
            kode_wilayah=KODE, cadence="daily",
        )
        self.assertEqual(result["rows_staged"], 3)
        from integration.store import IntegrationStore

        batch = IntegrationStore.load_batch("fact_needs", result["batch_id"], self.paths)
        report = self.store.validate_batch(batch, NEEDS)
        self.assertTrue(report.publishable, (report.errors, report.provenance_errors))
        run = self.store.publish_union(batch, NEEDS, report, actor="test")
        self.assertEqual(run.status, "success")
        document = self.store.read_published("fact_needs")
        published = {(r["category_code"], r["section"]) for r in document["rows"]}
        self.assertEqual(published, {("air_minum", "estimasi"), ("makanan", "estimasi"),
                                     ("air_minum", "bencana")})
        self.assertTrue(all(r["source_payload_sha256"] == result["payload_sha256"]
                            for r in document["rows"]))

    def test_registry_unmatched_village_is_visible_to_the_caller(self):
        export = sadd.load_file(
            self.write(sheet_name="Paya Dapur"), kode_wilayah="9999999999",
            horizon="need_1d", fetched_at="2026-11-26T00:00:00Z", cadence="daily",
        )
        self.assertTrue(export.rows)
        self.assertNotIn("ID9999999999", set(self.store.registry.codes()))


class NumberParsingCase(unittest.TestCase):
    def test_de_de_number_and_unit(self):
        self.assertEqual(sadd_excel.split_value_and_unit("1.344 Kg"), (1344.0, "Kg"))
        self.assertEqual(sadd_excel.split_value_and_unit("1.234,5"), (1234.5, None))
        self.assertEqual(sadd_excel.split_value_and_unit(""), (None, None))
        self.assertEqual(sadd_excel.parse_localized_number(" 459.000 "), 459000.0)
        self.assertIsNone(sadd_excel.parse_localized_number(""))
        self.assertEqual(DESA[0].adm4, "ID" + KODE)


if __name__ == "__main__":
    unittest.main()
