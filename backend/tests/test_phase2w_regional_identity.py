"""Phase 2W: one canonical regional identity, and zero is not absence.

The genuine SADD export names Kemendagri ``1101022001``, which the crosswalk
proves is BPS ``ID1103040015`` — Desa Fajar Harapan, Kecamatan Kluet Utara,
Kabupaten Aceh Selatan. These tests assert that every consumer (API view, CSV
export, sidecar, dashboard labels) prints that one identity, and that a bare
``kode_wilayah`` resolves to the same record without rewriting the stored ADM4.

The zero/null half of the file uses the saved genuine SADD response (32 rows)
as a regression: an explicit ``0`` the publisher reported stays ``0``, a
missing horizon publishes nothing, and a village with no export has no rows.
"""

from __future__ import annotations

import csv
import io
import json
import unittest
from pathlib import Path

from tests.test_phase2v_needs_downstream import Phase2VCase

from integration import needs_view
from integration.integrated import build_integrated

GENUINE_PAYLOAD = Path(__file__).resolve().parents[1] / "scratch" / "sadd_getdata5.json"

KODE = "1101022001"
ADM4 = "ID1103040015"  # crosswalk-proven BPS village for KODE, the stored code
IDENTITY = {
    "desa": "Fajar Harapan",
    "kecamatan": "Kluet Utara",
    "kabupaten": "Aceh Selatan",
    "provinsi": "Aceh",
}
EMPTY_VILLAGE = "ID1101023001"  # registered (Dihit), never given a SADD export


class CanonicalIdentityCase(Phase2VCase):
    """``Phase2VCase`` already drives ``cmd_needs`` against this case's
    in-memory registry; these helpers and tests add the identity checks."""

    def import_genuine(self, kode: str = KODE):
        payload = json.loads(GENUINE_PAYLOAD.read_text(encoding="utf-8"))
        self.import_needs(payload, kode=kode)
        return self.store.read_published("fact_needs")["rows"]

    def test_fixture_registry_matches_the_live_identity(self):
        """The fixture is not allowed to invent a different geography."""
        record = self.registry.get(ADM4)
        self.assertIsNotNone(record)
        self.assertEqual(
            {field: getattr(record, field) for field in IDENTITY}, IDENTITY
        )
        self.assertEqual(record.adm3, "ID1103040")
        self.assertEqual(record.kode_wilayah, "1103040015")

    def test_bare_and_prefixed_code_resolve_to_one_record(self):
        """The BPS code and its bare digits find the same village.

        The *Kemendagri* code ``KODE`` is deliberately not accepted here: it
        names a different BPS village, and only the crosswalk may cross that
        boundary (see ``test_kemendagri_code_alone_never_selects_the_village``).
        """
        rows = self.import_genuine(KODE)
        self.assertEqual({r["admin_code"] for r in rows}, {ADM4})

        bare = needs_view.village_needs(self.store, ADM4[2:])
        prefixed = needs_view.village_needs(self.store, ADM4)
        self.assertEqual(bare["admin_code"], ADM4)
        self.assertEqual(prefixed["admin_code"], ADM4)
        self.assertEqual(bare["items"], prefixed["items"])
        self.assertEqual({i["admin_code"] for i in bare["items"]}, {ADM4})

    def test_kemendagri_code_alone_never_selects_the_village(self):
        """A raw Kemendagri code is a *different* BPS village and finds nothing."""
        self.import_genuine(KODE)
        wrong = needs_view.village_needs(self.store, KODE)
        self.assertEqual(wrong["admin_code"], "ID" + KODE)
        self.assertEqual(wrong["status"], "no_records")

    def test_bare_code_never_changes_the_stored_canonical_code(self):
        self.import_genuine(KODE)
        stored = self.store.read_published("fact_needs")["rows"]
        self.assertEqual({r["admin_code"] for r in stored}, {ADM4})
        self.assertEqual({r["adm4"] for r in stored}, {ADM4})
        self.assertEqual({r["kode_wilayah"] for r in stored}, {KODE})



class ConsumerConsistencyTest(CanonicalIdentityCase):
    def setUp(self):
        super().setUp()
        self.import_genuine(KODE)

    def test_api_payload_carries_the_registry_identity(self):
        overview = needs_view.needs_overview(self.store)["regions"]
        self.assertEqual(len(overview), 1)
        region = overview[0]
        self.assertEqual(region["admin_code"], ADM4)
        self.assertEqual({field: region[field] for field in IDENTITY}, IDENTITY)
        self.assertEqual(
            (region["adm0"], region["adm1"], region["adm2"], region["adm3"], region["adm4"]),
            ("ID", "ID11", "ID1103", "ID1103040", ADM4),
        )

        detail = needs_view.village_needs(self.store, ADM4)
        self.assertEqual({field: detail["items"][0][field] for field in IDENTITY}, IDENTITY)

    def test_csv_and_sidecar_carry_the_same_identity(self):
        destination = self.root / "needs.csv"
        stamp = needs_view.export_needs_csv(self.store, destination)
        rows = list(csv.DictReader(io.StringIO(destination.read_text(encoding="utf-8"))))
        self.assertEqual(stamp["regions"], [ADM4])
        for row in rows:
            self.assertEqual({field: row[field] for field in IDENTITY}, IDENTITY)
        sidecar = json.loads(
            destination.with_suffix(".csv.meta.json").read_text(encoding="utf-8")
        )
        self.assertEqual(sidecar["regions"], [ADM4])
        self.assertEqual(sidecar["region_identity"], {ADM4: IDENTITY})

    def test_integrated_needs_records_use_the_registry_identity(self):
        result = build_integrated(self.store, registry=self.store.registry)
        self.assertTrue(result.needs_records)
        for record in result.needs_records:
            self.assertEqual(record["admin_code"], ADM4)
            self.assertEqual({field: record[field] for field in IDENTITY}, IDENTITY)

    def test_published_metadata_carries_the_same_identity(self):
        # The producer meta is serialized into ``provenance.note`` (the same
        # place ``categories``/``horizon`` live), not top-level document meta.
        note = json.loads(
            self.store.read_published("fact_needs")["meta"]["provenance"]["note"]
        )
        self.assertEqual(note["regions"], [ADM4])
        self.assertEqual(note["region_identity"], {ADM4: IDENTITY})

    def test_dashboard_label_inputs_are_identical_for_both_forms(self):
        """``NeedsPanel`` joins ``Desa …``, ``Kec. …``, ``kabupaten`` from
        these three fields, so equality here means one label, one identity."""
        pick = ("desa", "kecamatan", "kabupaten")
        overview = needs_view.needs_overview(self.store)["regions"][0]
        detail = needs_view.village_needs(self.store, ADM4)["items"][0]
        for field in pick:
            self.assertEqual(overview[field], detail[field])
        self.assertEqual(
            [overview[f] for f in pick],
            ["Fajar Harapan", "Kluet Utara", "Aceh Selatan"],
        )


class ZeroIsNotAbsenceTest(CanonicalIdentityCase):
    def setUp(self):
        super().setUp()
        self.import_genuine(KODE)

    def test_reported_zero_stays_zero_through_every_consumer(self):
        view = needs_view.village_needs(self.store, ADM4)
        reported = [i for i in view["items"] if i["section"] == "bencana"]
        self.assertEqual(len(reported), 16)  # 4 items x 4 subgroups
        self.assertTrue(all(i["value"] == 0.0 for i in reported))
        self.assertTrue(all(i["status"] == "available" for i in reported))

        destination = self.root / "zeros.csv"
        needs_view.export_needs_csv(self.store, destination)
        rows = [
            r for r in csv.DictReader(io.StringIO(destination.read_text(encoding="utf-8")))
            if r["section"] == "bencana"
        ]
        self.assertEqual(len(rows), 16)
        # An explicit zero is written as ``0.0``; only absence is left blank.
        self.assertEqual({r["value"] for r in rows}, {"0.0"})

    def test_zero_is_never_confused_with_a_missing_value(self):
        zero = needs_view.item_record(
            {"category_code": "beras", "section": "bencana", "source": "inalogpal_sadd",
             "value": 0},
            admin_code=ADM4,
            registry=self.registry,
        )
        missing = needs_view.item_record(
            {"category_code": "beras", "section": "bencana", "source": "inalogpal_sadd",
             "value": None},
            admin_code=ADM4,
            registry=self.registry,
        )
        self.assertEqual(zero["value"], 0.0)
        self.assertEqual(zero["status"], needs_view.AVAILABLE)
        self.assertIsNone(missing["value"])
        self.assertEqual(missing["status"], needs_view.UNAVAILABLE)

    def test_missing_horizon_is_skipped_not_zero_filled(self):
        payload = json.loads(GENUINE_PAYLOAD.read_text(encoding="utf-8"))
        for block in payload["estimasi"]:
            for child in block["child"]:
                child["need_event"] = None
        code, output = self.run_needs(payload, kode=KODE, horizon="need_event")
        self.assertEqual(code, 1, output)
        self.assertIn("need_event is null", output)
        # The refused import left the genuine 7-day document untouched: no
        # ``need_event`` row exists and no zero was written in its place.
        document = self.store.read_published("fact_needs")
        self.assertEqual({r["horizon"] for r in document["rows"]}, {"need_7d"})
        self.assertTrue(all(r["value"] is not None for r in document["rows"]))

    def test_village_without_published_needs_inherits_nothing(self):
        empty = needs_view.village_needs(self.store, EMPTY_VILLAGE)
        self.assertEqual(empty["status"], "no_records")
        self.assertEqual(empty["items"], [])
        self.assertEqual(empty["items_total"], 0)
        self.assertEqual(empty["items_available"], 0)
        self.assertEqual(empty["item_catalog"], [])
        self.assertEqual(needs_view.needs_overview(self.store)["region_codes"], [ADM4])


class SectionsStayDistinctTest(CanonicalIdentityCase):
    def setUp(self):
        super().setUp()
        self.import_genuine(KODE)

    def test_bencana_and_estimasi_never_collapse(self):
        view = needs_view.village_needs(self.store, ADM4)
        kinds = {(s["section"], s["measure_kind"]) for s in view["sections"]}
        self.assertEqual(
            kinds,
            {("estimasi", "calculator_estimate"), ("bencana", "reported_need")},
        )
        by_section = {}
        for item in view["items"]:
            by_section.setdefault(item["section"], set()).add(item["category_code"])
        self.assertEqual(by_section["estimasi"], by_section["bencana"])

        destination = self.root / "sections.csv"
        needs_view.export_needs_csv(self.store, destination)
        rows = list(csv.DictReader(io.StringIO(destination.read_text(encoding="utf-8"))))
        self.assertEqual(len(rows), 32)  # the genuine payload, whole
        self.assertEqual(
            {(r["section"], r["measure_kind"]) for r in rows},
            {("estimasi", "calculator_estimate"), ("bencana", "reported_need")},
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
