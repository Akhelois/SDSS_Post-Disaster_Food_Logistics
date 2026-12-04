"""Phase 2AG: dynamic SADD coverage across ADM1..ADM4, no cross-region leak.

What these tests prove:

* a coarse Kemendagri code (province/kabupaten/kecamatan) resolves to the BPS
  ancestor of the same level, proven by **names**, never by an ``ID``+prefix
  guess, and never borrowed from a same-named region in another province;
* a coarse SADD file is accepted, bound at its own level, and keeps ``adm4``
  empty, so it can never become a village row;
* a coarse row is never allocated to a village (allocation reads ``adm4`` rows
  only) and surfaces through ``needs_view`` as a *fallback* at its own level,
  labelled with its own name and provenance — never copied down;
* coverage keeps *local* (villages with their own rows) separate from
  *geographic* (villages reachable through an ancestor), and neither is
  zero-filled.
"""

from __future__ import annotations

import json
import unittest

from tests.fixtures import DESA, StoreCase, fixture_crosswalk
from tests.test_phase2v_needs_downstream import sadd_payload

from integration import needs_view, region_catalog
from integration.inalogpal_sadd import batch as sadd_batch
from integration.inalogpal_sadd.crosswalk import (
    KemendagriCrosswalk,
    RegionLink,
    RegionResolver,
    _build_coarse_links,
)
from integration.registry import DesaRecord
from integration.store import IntegrationStore

FETCHED_AT = "2026-12-01T00:00:00+07:00"

# Kemendagri coarse codes the fixture proves against the eight Simeulue/Aceh
# Selatan villages in ``tests.fixtures.DESA``.
KODE_PROVINSI = "11"  # -> ID11, Aceh
KODE_KABUPATEN = "1101"  # -> ID1101, Simeulue
KODE_KECAMATAN = "1101012"  # -> ID1101022, Teupah Tengah

ADM1 = "ID11"
ADM2 = "ID1101"
ADM3 = "ID1101022"
ADM4_LOCAL = "ID1101022001"  # Kahat (Teupah Tengah): a village with no rows of its own

PROVINSI = {KODE_PROVINSI: "ACEH"}
KABUPATEN = {KODE_KABUPATEN: "SIMEULUE"}
KECAMATAN = {KODE_KECAMATAN: "TEUPAH TENGAH"}


def _coarse_links(records=DESA, provinsi=PROVINSI, kabupaten=KABUPATEN, kecamatan=KECAMATAN):
    return _build_coarse_links(list(records), provinsi, kabupaten, kecamatan)


class CoarseBuilderTest(unittest.TestCase):
    def _links(self) -> dict[str, RegionLink]:
        return {link.kode_wilayah: link for link in _coarse_links()}

    def test_province_binds_to_bps_province_by_name(self):
        links = self._links()
        self.assertEqual(links[KODE_PROVINSI].admin_code, ADM1)
        self.assertEqual(links[KODE_PROVINSI].level, "provinsi")
        self.assertIn("kemendagri ACEH == bps ACEH", links[KODE_PROVINSI].evidence)

    def test_kabupaten_binds_inside_the_resolved_province(self):
        links = self._links()
        self.assertEqual(links[KODE_KABUPATEN].admin_code, ADM2)
        self.assertEqual(links[KODE_KABUPATEN].level, "kabupaten")
        self.assertEqual(links[KODE_KABUPATEN].evidence.partition(" == bps ")[0].count("/"), 1)

    def test_kecamatan_binds_inside_the_resolved_kabupaten(self):
        links = self._links()
        self.assertEqual(links[KODE_KECAMATAN].admin_code, ADM3)
        self.assertEqual(links[KODE_KECAMATAN].level, "kecamatan")
        self.assertEqual(links[KODE_KECAMATAN].evidence.partition(" == bps ")[0].count("/"), 2)

    def test_a_name_match_in_the_wrong_province_is_not_bound(self):
        # "SIMEULUE" exists only in Aceh; a kabupaten code under North Sumatra's
        # prefix must not borrow it, because the province segment disagrees.
        links = _coarse_links(provinsi={"12": "SUMATERA UTARA"}, kabupaten={"1201": "SIMEULUE"})
        self.assertEqual([link for link in links if link.level == "kabupaten"], [])

    def test_ambiguous_name_is_left_unlinked(self):
        # Two BPS kabupaten share the name; no single adm2 can be proven.
        records = [
            DesaRecord("ID1101010001", "ID1101010", "ID1101", "ID11", "ID",
                       "A", "Kec Satu", "Simeulue", "Aceh"),
            DesaRecord("ID1102010001", "ID1102010", "ID1102", "ID11", "ID",
                       "B", "Kec Dua", "Simeulue", "Aceh"),
        ]
        links = _coarse_links(records=records)
        self.assertEqual([link for link in links if link.level == "kabupaten"], [])


class CoarseBindingCase(StoreCase):
    """A store whose crosswalk proves coarse ancestor codes, not just villages."""

    def setUp(self) -> None:
        super().setUp()
        base = fixture_crosswalk()
        coarse = RegionResolver(_coarse_links())
        self.crosswalk = KemendagriCrosswalk(
            list(base.links().values()),
            sources=base.sources,
            gaps=base.gaps,
            coarse=coarse,
        )
        self.crosswalk.save(self.paths)
        self.store = IntegrationStore(self.paths, registry=self.registry)
        self.files = self.root / "exports"
        self.files.mkdir()

    def write(self, name: str, payload: dict):
        path = self.files / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def run_batch(self, *payloads, **kwargs):
        defaults = dict(
            horizon="need_7d",
            fetched_at=FETCHED_AT,
            disaster_type="Gempa",
            publish=True,
        )
        defaults.update(kwargs)
        store = IntegrationStore(self.paths, registry=self.registry)
        return sadd_batch.run_batch(store, [str(p) for p in payloads], **defaults)

    def published_rows(self) -> list[dict]:
        document = self.store.read_published("fact_needs") or {}
        return document.get("rows", [])


class CoarseFileAcceptanceTest(CoarseBindingCase):
    def test_kecamatan_file_binds_at_its_level_not_a_village(self):
        path = self.write("kec.json", sadd_payload(KODE_KECAMATAN, "Beras", base=10, satuan="Kg"))
        summary = self.run_batch(path)
        self.assertEqual(summary["verdict"], "published", summary)

        rows = self.published_rows()
        self.assertTrue(rows)
        self.assertEqual({r["admin_code"] for r in rows}, {ADM3})
        self.assertEqual({r["granularity"] for r in rows}, {"adm3"})
        for row in rows:
            self.assertEqual(row.get("adm4", ""), "")

    def test_coarse_rows_never_enter_a_village_grouping(self):
        path = self.write("kec.json", sadd_payload(KODE_KECAMATAN, "Beras", base=10, satuan="Kg"))
        self.run_batch(path)

        grouped = needs_view.index_by_region(
            self.store.read_published("fact_needs"), registry=self.registry
        )
        self.assertEqual(grouped, {})

    def test_village_with_no_local_rows_sees_a_coarse_fallback(self):
        path = self.write("kec.json", sadd_payload(KODE_KECAMATAN, "Beras", base=10, satuan="Kg"))
        self.run_batch(path)

        detail = needs_view.village_needs(self.store, ADM4_LOCAL)
        self.assertEqual(detail["local"]["items"], [])
        self.assertEqual(detail["status"], "no_records")
        self.assertIsNotNone(detail["fallback"])
        self.assertEqual(detail["fallback"]["requested_code"], ADM4_LOCAL)
        self.assertEqual(detail["fallback"]["attributed_to"], ADM3)
        self.assertEqual(detail["fallback"]["level"], "kecamatan")
        self.assertTrue(detail["fallback"]["items"])

    def test_build_allocation_surfaces_coarse_fallback_not_village_numbers(self):
        # The Detail Alokasi allocation path must expose the same coarse
        # ancestor as a labelled fallback, with empty village items (the
        # ancestor's values are never copied down into the village).
        from services import region_allocation

        path = self.write("kec.json", sadd_payload(KODE_KECAMATAN, "Beras", base=10, satuan="Kg"))
        self.run_batch(path)

        allocation = region_allocation.build_allocation(self.store, ADM4_LOCAL)
        self.assertEqual(allocation["status"], "no_records")
        self.assertEqual(allocation["items"], [])
        fb = allocation.get("fallback")
        self.assertIsNotNone(fb, "expected a kecamatan fallback on the allocation")
        self.assertEqual(fb.get("attributed_to"), ADM3)
        self.assertEqual(fb.get("level"), "kecamatan")
        self.assertEqual(fb.get("items_total"), 1)
        # need_7d scales the base 10 by the 7-day horizon.
        self.assertEqual(fb["items"][0].get("value"), 70.0)

    def test_uncovered_coarse_code_is_quarantined(self):
        path = self.write("other.json", sadd_payload("1105010", "Beras", base=10, satuan="Kg"))
        summary = self.run_batch(path, allow_partial=True)
        self.assertEqual(summary["counts"]["accepted"], 0, summary)
        self.assertEqual(summary["counts"]["quarantined"], 1, summary)


class CoverageSplitTest(CoarseBindingCase):
    def test_local_and_geographic_stay_separate(self):
        from integration.region_hierarchy import RegionHierarchy

        path = self.write("kec.json", sadd_payload(KODE_KECAMATAN, "Beras", base=10, satuan="Kg"))
        self.run_batch(path)

        hierarchy = RegionHierarchy(
            {
                "provinsi": {ADM1: "Aceh"},
                "kabupaten": {ADM2: "Simeulue"},
                "kecamatan": {ADM3: "Teupah Tengah", "ID1101030": "Simeulue Tengah"},
                "desa": {
                    "ID1101022001": "Kahat",
                    "ID1101022002": "Busung Indah",
                    "ID1101023001": "Dihit",
                },
            }
        )
        report = region_catalog.coverage(
            self.store.read_published("fact_needs"),
            registry=self.registry,
            hierarchy=hierarchy,
        )
        # Local: only the kecamatan carries rows, zero villages.
        self.assertEqual(report["local"]["counts"]["desa"], 0)
        self.assertEqual(report["local"]["counts"]["kecamatan"], 1)
        # Geographic: two villages under the covered kecamatan are reachable;
        # Dihit (Simeulue Tengah, no rows) is not.
        geo = report["geographic"]
        self.assertEqual(geo["villages_mapped"], 3)
        self.assertEqual(geo["villages_reachable"], 2)
        self.assertEqual(geo["villages_unreachable"], 1)
        self.assertNotIn("ID1101023001", geo["reachable_codes"])
        self.assertIn("ID1101022001", geo["reachable_codes"])


if __name__ == "__main__":
    unittest.main()
