"""Phase 2V: dynamic ``fact_needs`` is preserved end-to-end downstream.

Most fixtures in this module are **synthetic** and clearly labelled: payloads
are shaped exactly like a saved SADD ``get-data`` body (see
``inalogpal_sadd.export``) and the SDSS calculator row is built by hand. One
case (:class:`GenuinePayloadTest`) drives the real saved export in
``scratch/sadd_getdata5.json`` — a genuine SADD response for 1101022001 — and
asserts the same downstream guarantees on real numbers.

What these tests prove:

* downstream consumers read the item records the producer actually wrote —
  a fixture with 3 items and another with 1 item both survive unchanged, and no
  module declares a 17-item or named-commodity list;
* two villages publish different items/units and never merge in the view, the
  API response, or the CSV;
* a village with no records is reported ``no_records``/``unavailable``, never
  another village's rows and never zeros;
* missing values stay ``null``/empty and are marked ``unavailable``;
* SADD and SDSS-calculator provenance stay distinguishable end-to-end;
* the real saved SADD payload reaches the view with its own item set, units and
  two separate sections, and its zero ``bencana`` values are kept as 0 (a real
  zero) rather than treated as missing.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import io
import json
import unittest
from pathlib import Path
from unittest import mock
from tests.fixtures import KEMENDAGRI_A, KEMENDAGRI_B, StoreCase

from integration import needs_view, source_cli
from integration.store import IntegrationStore
from integration.integrated import NEEDS_COLUMNS, build_integrated, export_integrated
from integration.sources import get_spec

FETCHED_AT = "2026-11-30T00:00:00Z"
GENUINE_PAYLOAD = Path(__file__).resolve().parents[1] / "scratch" / "sadd_getdata5.json"

# The Kemendagri codes are picked from the fixture crosswalk; the BPS ``adm4``
# each one is *proven* to be is the identity every downstream reader sees.
VILLAGE_A = KEMENDAGRI_A  # 1101022001 -> ID1103040015 Fajar Harapan
VILLAGE_B = KEMENDAGRI_B  # 1101022002 -> ID1103040013 Krueng Batee
ADM4_A = "ID1103040015"
ADM4_B = "ID1103040013"


def sadd_payload(kode: str, name: str, *, base: int, satuan: str,
                 child: str = "Umum", horizons: dict | None = None) -> dict:
    """Synthetic saved ``get-data`` body: one item block, one subgroup."""
    values = horizons if horizons is not None else {"need_1d": base, "need_7d": base * 7}
    return {
        "estimasi": [
            {
                "kode_wilayah": kode,
                "nama": name,
                "satuan": satuan,
                "unit": "daily",
                "show_parent": True,
                "child": [
                    {
                        "nama": child,
                        "baseline": base,
                        "estimasi": base,
                        **values,
                    }
                ],
            }
        ]
    }


def multi_payload(kode: str, blocks: list[dict], *, population: int = 500) -> dict:
    """Synthetic body with several item blocks (different sections/items).

    Every block of one village is estimated from the *same* affected
    population, so ``population`` is the shared baseline and each block's
    demand is what varies. A file whose blocks disagree on the baseline is a
    cross-village leak and cannot be published.
    """
    estimasi = []
    for block in blocks:
        estimasi.append(
            {
                "kode_wilayah": kode,
                "nama": block["name"],
                "satuan": block["satuan"],
                "unit": "daily",
                "show_parent": True,
                "child": [
                    {
                        "nama": block.get("child", "Umum"),
                        "baseline": population,
                        "estimasi": population,
                        "need_1d": block["base"],
                        "need_7d": block["base"] * 7,
                    }
                ],
            }
        )
    return {"estimasi": estimasi}


class Phase2VCase(StoreCase):
    def run_needs(self, payload: dict, *, kode: str, horizon: str = "need_7d",
                  disaster_type: str = "Banjir", require_registry: bool = True):
        path = self.paths.root / f"sadd_{(kode or 'all')}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")
        # ``cmd_needs`` builds its own store (reading the machine's boundary
        # file); bind it to this case's in-memory registry.
        fixture_store = IntegrationStore(self.paths, registry=self.registry)
        patcher = mock.patch.object(source_cli, "_make_store", lambda args: fixture_store)
        patcher.start()
        self.addCleanup(patcher.stop)
        ns = argparse.Namespace(
            store=str(self.paths.root),
            payload=str(path),
            horizon=horizon,
            fetched_at=FETCHED_AT,
            disaster_type=disaster_type,
            kode_wilayah="",
            sheet="",
            cadence="",
            estimasi_only=False,
            version="v1",
            require_registry=require_registry,
            publish=True,
            allow_overwrite=False,
        )
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = source_cli.cmd_needs(ns)
        return code, out.getvalue() + err.getvalue()

    def import_needs(self, payload: dict, **kwargs) -> None:
        code, output = self.run_needs(payload, **kwargs)
        self.assertEqual(code, 0, output)

    def publish_calculator_row(self, code, *, category, value, unit_pairs):
        """A synthetic ``sdss_calculator`` row plus its items, by hand."""
        row = {
            "adm4": code,
            "source": "sdss_calculator",
            "unit": "calc_unit",
            "value": value,
            "disaster_type": "Banjir",
            "category_code": category,
            "subgroup_code": "all",
            "section": "komputasi",
            "fetched_at": "calc:2V:test",
            "calc_unit": unit_pairs,
            "measure_kind": "calculated",
            "label_source": "fallback",
            "scenario_id": "2V-scenario",
            "calculator_version": "phase2v-text",
        }
        batch = self.store.stage_rows(
            "fact_needs",
            [row],
            source="sdss_calculator",
            provenance={
                "dataset_version": "2V",
                "importer": "phase2v-test",
                "unit": "calc_unit",
            },
        )
        result = self.store.validate_batch(batch, get_spec("fact_needs"))
        self.store.publish_union(batch, get_spec("fact_needs"), result, actor="test")


class DynamicItemsTest(Phase2VCase):
    def test_item_count_follows_the_payload(self):
        """Adding/removing items changes the view with no code change."""
        self.import_needs(sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"), kode=VILLAGE_A)
        one = needs_view.village_needs(self.store, ADM4_A)
        self.assertEqual(one["items_total"], 1)
        self.assertEqual(one["item_catalog"][0]["item_label"], "Beras")

        self.import_needs(
            multi_payload(
                VILLAGE_B,
                [
                    {"name": "Beras", "satuan": "Kg", "base": 12},
                    {"name": "Air Minum", "satuan": "Liter", "base": 30},
                    {"name": "Selimut", "satuan": "Lembar", "base": 5},
                ],
            ),
            kode=VILLAGE_B,
        )
        three = needs_view.village_needs(self.store, ADM4_B)
        self.assertEqual(three["items_total"], 3)
        labels = {c["item_label"] for c in three["item_catalog"]}
        self.assertEqual(labels, {"Beras", "Air Minum", "Selimut"})
        units = {c["category_code"]: c["unit"] for c in three["item_catalog"]}
        self.assertEqual(units["selimut"], "Lembar")

    def test_no_fixed_item_list_in_downstream_consumers(self):
        """The view/API modules never name a commodity or a fixed count."""
        import integration.needs_view as mod

        source = Path(mod.__file__).read_text(encoding="utf-8")
        for needle in ("CALC_ITEMS", "TARGET_COLUMNS", "beras", "Beras", "indomie", "17-item"):
            self.assertNotIn(needle, source, f"fixed item assumption {needle!r} leaked")
        api = Path("services/needs_api.py").read_text(encoding="utf-8")
        for needle in ("CALC_ITEMS", "beras", "Beras", "indomie"):
            self.assertNotIn(needle, api)

    def test_calculator_producer_has_no_fixed_item_loop(self):
        """``jobs.needs_rows`` iterates the produced columns, not ``CALC_ITEMS``."""
        jobs = Path("integration/jobs.py").read_text(encoding="utf-8")
        self.assertNotIn("from services.itemized_logistics import CALC_ITEMS", jobs)
        self.assertNotIn("for name, _unit in CALC_ITEMS", jobs)


class RegionalSeparationTest(Phase2VCase):
    def test_two_villages_keep_different_items_and_units(self):
        self.import_needs(sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"), kode=VILLAGE_A)
        self.import_needs(sadd_payload(VILLAGE_B, "Air Minum", base=40, satuan="Liter"), kode=VILLAGE_B)

        a = needs_view.village_needs(self.store, ADM4_A)
        b = needs_view.village_needs(self.store, ADM4_B)
        self.assertEqual([i["category_code"] for i in a["items"]], ["beras"])
        self.assertEqual([i["category_code"] for i in b["items"]], ["air_minum"])
        self.assertNotEqual(a["items"][0]["value"], b["items"][0]["value"])
        self.assertEqual(a["items"][0]["unit"], b["items"][0]["unit"])  # both calc_unit
        self.assertEqual(a["items"][0]["item_unit"], "Kg")
        self.assertEqual(b["items"][0]["item_unit"], "Liter")

        overview = needs_view.needs_overview(self.store)
        self.assertEqual(overview["region_codes"], sorted([ADM4_A, ADM4_B]))
        for region in overview["regions"]:
            if region["admin_code"] == ADM4_A:
                self.assertEqual([c["category_code"] for c in region["item_catalog"]], ["beras"])

    def test_village_without_records_is_not_filled_or_zeroed(self):
        self.import_needs(sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"), kode=VILLAGE_A)
        empty = needs_view.village_needs(self.store, ADM4_B)
        self.assertEqual(empty["status"], "no_records")
        self.assertEqual(empty["items"], [])
        self.assertEqual(empty["items_total"], 0)

    def test_unpublished_document_is_unavailable_not_empty(self):
        view = needs_view.needs_overview(self.store)
        self.assertEqual(view["status"], "unavailable")
        self.assertFalse(view["document"]["published"])
        self.assertEqual(view["regions"], [])


class SectionsAndProvenanceTest(Phase2VCase):
    def test_multiple_sections_stay_separate(self):
        payload = sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg")
        payload["bencana"] = [
            {
                "kode_wilayah": VILLAGE_A,
                "nama": "Beras",
                "satuan": "Kg",
                "unit": "daily",
                "show_parent": True,
                "child": [{"nama": "Umum", "baseline": 10, "estimasi": 10,
                           "need_1d": 10, "need_7d": 70}],
            }
        ]
        self.import_needs(payload, kode=VILLAGE_A)
        view = needs_view.village_needs(self.store, ADM4_A)
        sections = {(s["section"], s["measure_kind"]) for s in view["sections"]}
        self.assertIn(("estimasi", "calculator_estimate"), sections)
        self.assertIn(("bencana", "reported_need"), sections)

    def test_mixed_sadd_and_calculator_provenance(self):
        self.import_needs(sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"), kode=VILLAGE_A)
        self.publish_calculator_row(ADM4_A, category="beras_kg", value=99.0,
                                    unit_pairs="kg")
        view = needs_view.village_needs(self.store, ADM4_A)
        sources = {i["source"] for i in view["items"]}
        self.assertEqual(sources, {"inalogpal_sadd", "sdss_calculator"})
        self.assertEqual(view["by_source"]["inalogpal_sadd"]["available"], 1)
        self.assertEqual(view["by_source"]["sdss_calculator"]["available"], 1)
        calc = [i for i in view["items"] if i["source"] == "sdss_calculator"][0]
        self.assertEqual(calc["label_source"], "fallback")
        self.assertEqual(calc["scenario_id"], "2V-scenario")

    def test_missing_value_is_not_zero(self):
        payload = sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg",
                               horizons={"need_1d": 10, "need_7d": None})
        # A null horizon yields no row at all; the producer refuses to publish a
        # zero-filled batch rather than inventing a value.
        code, output = self.run_needs(payload, kode=VILLAGE_A)
        self.assertEqual(code, 1, output)
        self.assertIn("need_7d is null", output)
        self.assertIsNone(self.store.read_published("fact_needs"))

        # Publishing the horizon that does carry a value keeps that value.
        self.import_needs(payload, kode=VILLAGE_A, horizon="need_1d")
        view = needs_view.village_needs(self.store, ADM4_A)
        self.assertEqual([i["value"] for i in view["items"]], [10.0])
        self.assertEqual(view["items_unavailable"], 0)

        # A published row whose value is blank renders unavailable, not 0.
        record = needs_view.item_record(
            {"category_code": "beras", "section": "estimasi", "source": "inalogpal_sadd",
             "value": None, "horizon": "need_7d"},
            admin_code=ADM4_A,
        )
        self.assertIsNone(record["value"])
        self.assertEqual(record["status"], "unavailable")

        # A row missing its identity is incomplete, never silently dropped.
        nameless = needs_view.item_record(
            {"section": "estimasi", "source": "inalogpal_sadd", "value": 5},
            admin_code=ADM4_A,
        )
        self.assertEqual(nameless["status"], "incomplete")


class RoundTripTest(Phase2VCase):
    def setUp(self):
        super().setUp()
        self.import_needs(sadd_payload(VILLAGE_A, "Beras", base=10, satuan="Kg"), kode=VILLAGE_A)
        self.import_needs(
            multi_payload(VILLAGE_B, [
                {"name": "Air Minum", "satuan": "Liter", "base": 30},
                {"name": "Selimut", "satuan": "Lembar", "base": 5},
            ]),
            kode=VILLAGE_B,
        )

    def test_csv_preserves_every_item_and_region(self):
        dest = self.root / "needs.csv"
        stamp = needs_view.export_needs_csv(self.store, dest)
        rows = list(csv.DictReader(io.StringIO(dest.read_text(encoding="utf-8"))))
        self.assertEqual(stamp["rows"], 3)
        regions = {r["admin_code"] for r in rows}
        self.assertEqual(regions, {ADM4_A, ADM4_B})
        by_code = {r["category_code"]: r for r in rows}
        self.assertEqual(set(by_code), {"beras", "air_minum", "selimut"})
        self.assertEqual(by_code["selimut"]["item_unit"], "Lembar")
        self.assertEqual(by_code["air_minum"]["admin_code"], ADM4_B)
        self.assertEqual(list(next(csv.reader(dest.read_text(encoding="utf-8").splitlines()))),
                         list(needs_view.CSV_COLUMNS))

    def test_database_round_trip_keeps_values_and_identity(self):
        rows = self.store.read_published("fact_needs")["rows"]
        stored = {(r["admin_code"], r["category_code"]) for r in rows}
        self.assertIn((ADM4_B, "selimut"), stored)
        selimut = [r for r in rows if r["category_code"] == "selimut"][0]
        self.assertEqual(selimut["value"], 35.0)  # base 5 * 7 days
        self.assertEqual(selimut["item_label"], "Selimut")
        self.assertEqual(selimut["source"], "inalogpal_sadd")
        # The view re-reads those exact records.
        view = needs_view.village_needs(self.store, ADM4_B)
        self.assertEqual([i["category_code"] for i in view["items"]], ["air_minum", "selimut"])

    def test_integrated_needs_view_keeps_identity(self):
        result = build_integrated(self.store, registry=self.store.registry)
        self.assertEqual(len(result.needs_records), 3)
        for record in result.needs_records:
            self.assertEqual(tuple(record.keys()), NEEDS_COLUMNS)
            self.assertTrue(record["adm4"])
            self.assertTrue(record["need_item_label"])
        codes = {r["admin_code"] for r in result.needs_records}
        self.assertEqual(codes, {ADM4_A, ADM4_B})

    def test_api_response_shape(self):
        overview = needs_view.needs_overview(self.store)
        payload = json.loads(json.dumps(overview))  # JSON-serializable like FastAPI
        self.assertEqual(payload["status"], "published")
        self.assertEqual({r["admin_code"] for r in payload["regions"]},
                         {ADM4_A, ADM4_B})
        detail = json.loads(json.dumps(needs_view.village_needs(self.store, ADM4_A)))
        self.assertEqual(detail["items"][0]["admin_code"], ADM4_A)
        self.assertEqual(detail["items"][0]["item_label"], "Beras")
        self.assertEqual(detail["items"][0]["status"], "available")


class GenuinePayloadTest(Phase2VCase):
    """The real saved SADD export, not a fixture, driven to the dashboard view."""

    def setUp(self):
        super().setUp()
        if not GENUINE_PAYLOAD.exists():
            self.skipTest(f"genuine SADD payload missing: {GENUINE_PAYLOAD.name}")
        payload = json.loads(GENUINE_PAYLOAD.read_text(encoding="utf-8"))
        self.import_needs(payload, kode="", horizon="need_7d")

    def test_real_items_sections_and_units_survive(self):
        view = needs_view.village_needs(self.store, ADM4_A)
        self.assertEqual(view["status"], "published")
        self.assertEqual(view["admin_code"], ADM4_A)
        # Four real commodities, each with its own source unit.
        self.assertEqual(
            {c["category_code"]: c["unit"] for c in view["item_catalog"]},
            {
                "bahan_pokok_lainnya_kg": "Kg",
                "beras_kg": "Kg",
                "lauk_pauk_kkal": "KKal",
                "siap_saji_paket": "Paket",
            },
        )
        sections = {(s["source"], s["section"], s["measure_kind"]) for s in view["sections"]}
        self.assertEqual(
            sections,
            {
                ("inalogpal_sadd", "bencana", "reported_need"),
                ("inalogpal_sadd", "estimasi", "calculator_estimate"),
            },
        )
        # One village only: nothing from another village is attributed here.
        self.assertEqual(needs_view.needs_overview(self.store)["region_codes"], [ADM4_A])

    def test_real_estimates_and_reported_zero(self):
        view = needs_view.village_needs(self.store, ADM4_A)
        estimasi = [
            i for i in view["items"]
            if i["section"] == "estimasi" and i["subgroup_code"] == "umum"
        ]
        values = {i["category_code"]: i["value"] for i in estimasi}
        self.assertEqual(values["beras_kg"], 1344.0)
        self.assertEqual(values["siap_saji_paket"], 16065.0)
        # ``bencana`` reports 0 for every item: a genuine zero, kept as 0.
        bencana = [i for i in view["items"] if i["section"] == "bencana"]
        self.assertTrue(bencana)
        self.assertTrue(all(i["value"] == 0.0 for i in bencana))
        self.assertTrue(all(i["status"] == "available" for i in view["items"]))
        self.assertEqual(view["items_unavailable"], 0)

    def test_real_payload_reaches_csv(self):
        dest = self.root / "genuine.csv"
        stamp = needs_view.export_needs_csv(self.store, dest)
        self.assertEqual(stamp["rows"], 32)
        rows = list(csv.DictReader(io.StringIO(dest.read_text(encoding="utf-8"))))
        self.assertEqual({r["admin_code"] for r in rows}, {ADM4_A})
        self.assertEqual({r["category_code"] for r in rows},
                         {"bahan_pokok_lainnya_kg", "beras_kg", "lauk_pauk_kkal", "siap_saji_paket"})



if __name__ == "__main__":  # pragma: no cover
    unittest.main()
