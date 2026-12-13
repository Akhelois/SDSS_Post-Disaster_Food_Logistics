"""Phase 2AE/2AF: correct SADD identity, level separation, admin fallback.

Phase 2AE retracted a publication whose rows were bound to the wrong ``adm4``
and republished them under the crosswalk-VERIFIED village. Phase 2AF adds an
explicit administrative hierarchy and a *display-only* fallback that walks
desa -> kecamatan -> kabupaten -> provinsi.

These tests pin the guarantees that matter, not the wiring:

* a fallback is shown at its own level with its own origin code, never
  attributed to the requesting village and never merged into local values;
* a code with no ancestor rows gets ``None`` — an absence, not zeros;
* the level of a code is a property of its digits, so a province row can never
  be read as a village;
* a village's own rows are never replaced by a coarser ancestor.
"""

from __future__ import annotations

import json
import unittest
from unittest import mock

from integration import needs_view
from integration.paths import StorePaths
from integration.region_hierarchy import RegionHierarchy
from integration.registry import DesaRegistry

from integration.store import IntegrationStore
from integration.inalogpal_sadd.batch import run_batch as _unused  # noqa: F401
from tests.fixtures import DESA, StoreCase, fixture_crosswalk
from tests.test_phase2v_needs_downstream import sadd_payload

VILLAGE = "ID1103040015"  # Fajar Harapan, Kluet Utara, Aceh Selatan
SIBLING = "ID1103040013"  # Krueng Batee, same kecamatan, no published rows
KECAMATAN = "ID1103040"
KABUPATEN = "ID1103"
PROVINSI = "ID11"


class HierarchyTestCase(unittest.TestCase):
    """A small, hand-built hierarchy so tests never depend on the big parquet."""

    def setUp(self) -> None:
        self.hierarchy = RegionHierarchy(
            {
                "provinsi": {PROVINSI: "Aceh"},
                "kabupaten": {KABUPATEN: "Aceh Selatan"},
                "kecamatan": {KECAMATAN: "Kluet Utara"},
                "desa": {
                    VILLAGE: "Fajar Harapan",
                    SIBLING: "Krueng Batee",
                },
            }
        )


class HierarchyResolutionTests(HierarchyTestCase):
    def test_ancestor_codes_come_from_digits(self) -> None:
        from integration.region_hierarchy import ancestor_codes

        chain = ancestor_codes(VILLAGE)
        self.assertEqual(chain["provinsi"], PROVINSI)
        self.assertEqual(chain["kabupaten"], KABUPATEN)
        self.assertEqual(chain["kecamatan"], KECAMATAN)
        self.assertEqual(chain["desa"], VILLAGE)

    def test_fallback_chain_is_finest_first_and_excludes_self(self) -> None:
        from integration.region_hierarchy import fallback_chain

        self.assertEqual(
            fallback_chain(VILLAGE), [KECAMATAN, KABUPATEN, PROVINSI]
        )

    def test_name_is_kept_separate_per_level(self) -> None:
        # The province name is never returned for the kabupaten code.
        self.assertEqual(self.hierarchy.name(PROVINSI), "Aceh")
        self.assertEqual(self.hierarchy.name(KABUPATEN), "Aceh Selatan")
        self.assertEqual(self.hierarchy.name(KECAMATAN), "Kluet Utara")
        self.assertEqual(self.hierarchy.name(VILLAGE), "Fajar Harapan")

    def test_unknown_village_keeps_only_real_ancestors(self) -> None:
        ancestors = self.hierarchy.ancestors("ID1103049999")
        self.assertEqual(ancestors, {"kabupaten": KABUPATEN, "provinsi": PROVINSI})
        self.assertNotIn("desa", ancestors)


class FallbackProjectionTests(StoreCase):
    """Publish a village row, then ask for a sibling with no rows."""

    def _publish_village_row(self) -> None:
        rows = [
            {
                "admin_code": VILLAGE,
                "adm4": VILLAGE,
                "granularity": "adm4",
                "category_code": "beras_kg",
                "item_label": "Beras",
                "section": "Estimasi",
                "source": "inalogpal_sadd",
                "measure_kind": "calculator_estimate",
                "value": 765.0,
                "calc_unit": "kg",
                "horizon": "need_7d",
                "disaster_type": "Banjir",
                "subgroup_code": "umum",
                "identity_evidence": "kemendagri FAJAR HARAPAN/KLUET UTARA/ACEH SELATAN/ACEH == bps FAJAR HARAPAN/KLUET UTARA/ACEH SELATAN/ACEH",
                "source_payload_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                "fetched_at": "2026-11-20T10:00:00+07:00",
            }
        ]
        batch = self.store.stage_rows(
            "fact_needs", rows, source="inalogpal_sadd", provenance={"unit": "kg", "dataset_version": "TEST", "importer": "tests", "source_url": "file://fixture"}
        )
        from integration.sources import get_spec

        spec = get_spec("fact_needs")
        result = self.store.validate_batch(batch, spec)
        self.store.publish_batch(batch, spec, result)

    def _store_with_hierarchy(self) -> IntegrationStore:
        store = IntegrationStore(self.paths, registry=DesaRegistry(DESA))
        return store

    def test_village_with_own_rows_has_no_fallback(self) -> None:
        self._publish_village_row()
        store = self._store_with_hierarchy()
        result = needs_view.village_needs(store, VILLAGE, hierarchy=RegionHierarchy.from_document({
            "levels": {"desa": {VILLAGE: "Fajar Harapan"}}
        }))
        self.assertEqual(result["status"], "published")
        self.assertGreater(result["local"]["items_total"], 0)
        self.assertIsNone(result["fallback"])

    def test_village_without_rows_has_no_ancestor_data(self) -> None:
        self._publish_village_row()
        store = self._store_with_hierarchy()
        result = needs_view.village_needs(store, SIBLING, hierarchy=self._hierarchy())
        # No coarser rows are published, so there is no fallback to show —
        # the honest answer is an absence, never zero-filled.
        self.assertEqual(result["status"], "no_records")
        self.assertEqual(result["local"]["items_total"], 0)
        self.assertIsNone(result["fallback"])

    def test_fallback_projection_never_attributes_ancestor_to_village(self) -> None:
        document = {
            "meta": {"batch_id": "synthetic", "payload_sha256": "", "published_at": ""},
            "rows": [
                {
                    "admin_code": KECAMATAN,
                    "granularity": "adm3",
                    "category_code": "beras_kg",
                    "item_label": "Beras",
                    "section": "Estimasi",
                    "source": "inalogpal_sadd",
                    "measure_kind": "calculator_estimate",
                    "value": 9999.0,
                    "calc_unit": "kg",
                    "horizon": "need_7d",
                    "fetched_at": "2026-11-20T10:00:00+07:00",
                }
            ],
        }
        with mock.patch.object(needs_view, "_load", return_value=document):
            fallback = needs_view.fallback_for(
                None, SIBLING, registry=None, hierarchy=self._hierarchy()
            )
        self.assertIsNotNone(fallback)
        self.assertTrue(fallback["fallback"])
        self.assertEqual(fallback["level"], "kecamatan")
        self.assertEqual(fallback["attributed_to"], KECAMATAN)
        self.assertEqual(fallback["requested_code"], SIBLING)
        self.assertTrue(all(r["admin_code"] == KECAMATAN for r in fallback["items"]))
        self.assertEqual(fallback["origin_name"], "Kluet Utara")

    def _hierarchy(self) -> RegionHierarchy:
        return RegionHierarchy(
            {
                "provinsi": {PROVINSI: "Aceh"},
                "kabupaten": {KABUPATEN: "Aceh Selatan"},
                "kecamatan": {KECAMATAN: "Kluet Utara"},
                "desa": {VILLAGE: "Fajar Harapan", SIBLING: "Krueng Batee"},
            }
        )



class LevelFallbackOrderTest(StoreCase):
    """DESA -> KECAMATAN -> KABUPATEN -> PROVINSI, over published rows.

    The production crosswalk proves village codes only (18 links, 0 coarse), so a
    kecamatan SADD export is quarantined at import. The fallback is therefore
    driven over rows the real importer published at each level, which is the
    boundary the UI reads.
    """

    village = "ID1103040015"
    sibilant = "ID1103040013"
    adm3 = "ID1103040"
    adm2 = "ID1103"
    adm1 = "ID11"

    _EVIDENCE = ("kemendagri FAJAR HARAPAN/KLUET UTARA/ACEH SELATAN/ACEH "
                 "== bps FAJAR HARAPAN/KLUET UTARA/ACEH SELATAN/ACEH")

    def setUp(self) -> None:
        super().setUp()
        from integration.inalogpal_sadd import crosswalk as crosswalk_mod
        from integration.inalogpal_sadd.batch import run_batch
        from integration.inalogpal_sadd.crosswalk import (
            KemendagriCrosswalk, RegionResolver,
        )

        base = fixture_crosswalk()
        coarse = RegionResolver(
            crosswalk_mod._build_coarse_links(
                list(DESA), {"11": "ACEH"}, {"1103": "ACEH SELATAN"}, {"1103040": "KLUET UTARA"}
            )
        )
        self.crosswalk = KemendagriCrosswalk(
            list(base.links().values()), sources=base.sources, gaps=base.gaps, coarse=coarse
        )
        self.crosswalk.save(self.paths)
        self.store = IntegrationStore(self.paths, registry=self.registry)
        self.files = self.root / "exports"
        self.files.mkdir()
        self.batch = run_batch

    def _publish(self, kode_wilayah: str, name: str, base_value: float = 10.0):
        """Publish one SADD export, binding a coarse code to its own level."""
        from tests.test_phase2v_needs_downstream import sadd_payload

        path = self.files / name
        path.write_text(
            json.dumps(sadd_payload(kode_wilayah, "Beras", base=base_value, satuan="Kg")),
            encoding="utf-8",
        )
        return self.batch(
            self.store, [str(path)],
            horizon="need_7d", fetched_at="2026-11-20T10:00:00+07:00",
            disaster_type="Banjir", publish=True,
        )

    def _hierarchy(self) -> RegionHierarchy:
        return RegionHierarchy(
            {
                "provinsi": {self.adm1: "Aceh"},
                "kabupaten": {self.adm2: "Aceh Selatan"},
                "kecamatan": {self.adm3: "Kluet Utara"},
                "desa": {self.village: "Fajar Harapan", self.sibilant: "Krueng Batee"},
            }
        )

    def _detail(self, village: str):
        return needs_view.village_needs(self.store, village, hierarchy=self._hierarchy())

    def test_village_own_rows_win_over_every_ancestor(self) -> None:
        summary = self._publish("1101022001", "village.json", base_value=10.0)
        self.assertEqual(summary["verdict"], "published", summary)
        # A kecamatan export for the same item must not be refused for differing
        # values; it is a different level, so it never conflicts with the village.
        self.assertEqual(self._publish("1103040", "kec.json")["verdict"], "published")
        detail = self._detail(self.village)
        self.assertEqual(detail["status"], "published")
        self.assertIsNone(detail["fallback"])
        self.assertEqual(detail["resolved_admin_code"], self.village)
        self.assertEqual(detail["local"]["items"][0]["admin_code"], self.village)
        self.assertEqual(detail["fallback"], None)

    def test_kecamatan_is_used_when_the_village_has_none(self) -> None:
        self.assertEqual(self._publish("1103040", "kec.json")["verdict"], "published")
        self.assertEqual(self._publish("1103", "kab.json")["verdict"], "published")
        self.assertEqual(self._publish("11", "prov.json")["verdict"], "published")

        detail = self._detail(self.sibilant)
        self.assertEqual(detail["status"], "no_records")
        self.assertEqual(detail["resolved_level"], "kecamatan")
        self.assertEqual(detail["resolved_admin_code"], self.adm3)
        self.assertEqual(detail["local"]["items"], [])
        self.assertEqual(detail["fallback"]["level"], "kecamatan")
        self.assertEqual(detail["fallback"]["attributed_to"], self.adm3)
        self.assertEqual(detail["fallback"]["origin_name"], "Kluet Utara")
        self.assertEqual(detail["fallback"]["requested_code"], self.sibilant)
        # The kecamatan value is a *different* level's figure, kept whole and
        # never re-scaled into a village number.
        self.assertEqual(detail["fallback"]["items"][0]["value"], 70.0)
        self.assertEqual(detail["fallback"]["items"][0]["admin_code"], self.adm3)
        for item in detail["fallback"]["items"]:
            self.assertEqual(item["admin_code"], self.adm3)

    def test_kabupaten_then_provinsi_when_narrower_levels_are_absent(self) -> None:
        self.assertEqual(self._publish("1103", "kab.json")["verdict"], "published")
        detail = self._detail(self.sibilant)
        self.assertEqual(detail["fallback"]["level"], "kabupaten")
        self.assertEqual(detail["fallback"]["attributed_to"], self.adm2)

        self.assertEqual(self._publish("11", "prov.json")["verdict"], "published")
        detail = self._detail(self.sibilant)
        self.assertEqual(detail["fallback"]["level"], "kabupaten")  # kabupaten wins

    def test_a_coarser_code_is_never_rewrobed_as_a_village(self) -> None:
        self._publish("1103040", "kec.json")
        detail = self._detail(self.sibilant)
        self.assertEqual(detail["resolved_admin_code"], self.adm3)
        self.assertNotEqual(detail["resolved_admin_code"], self.sibilant)
        self.assertEqual(detail["resolved_admin_code"][-3:], "040")
        for item in detail["fallback"]["items"]:
            self.assertEqual(item["admin_code"], self.adm3)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

class ProductionCrosswalkLinksTest(StoreCase):
    """What the *production* crosswalk actually proves.

    This is the evidence the fallback must never work around: the published
    crosswalk proves village codes only, so a kecamatan SADD export is refused
    at import rather than bound to an invented ancestor.
    """

    def test_production_crosswalk_has_no_coarse_links(self) -> None:
        import json
        from pathlib import Path

        document = json.loads(
            (Path(__file__).resolve().parent.parent
             / "integration_store" / "registry" / "kemendagri_crosswalk.json").read_text(
                encoding="utf-8"
            )
        )
        links = document.get("links") or []
        coarse = document.get("coarse") or []
        self.assertGreater(len(links), 0, "the production crosswalk must still prove villages")
        for link in links:
            self.assertEqual(len(str(link["kode_wilayah"])), 10)
            self.assertTrue(link["adm4"].startswith("ID"), link)
        self.assertEqual(len(coarse), 0, "no coarse (kecamatan/kabupaten/provinsi) links are published")

if __name__ == "__main__":  # pragma: no cover
    unittest.main()

class ProductionCrosswalkLinksTest(StoreCase):
    """What the *production* crosswalk actually proves.

    This is the evidence the fallback must never work around: the published
    crosswalk proves village codes only, so a kecamatan SADD export is refused
    at import rather than bound to an invented ancestor.
    """

    def test_production_crosswalk_has_no_coarse_links(self) -> None:
        import json
        from pathlib import Path

        document = json.loads(
            (Path(__file__).resolve().parent.parent
             / "integration_store" / "registry" / "kemendagri_crosswalk.json").read_text(
                encoding="utf-8"
            )
        )
        links = document.get("links") or []
        coarse = document.get("coarse") or []
        self.assertGreater(len(links), 0, "the production crosswalk must still prove villages")
        for link in links:
            self.assertEqual(len(str(link["kode_wilayah"])), 10)
            self.assertTrue(link["adm4"].startswith("ID"), link)
        self.assertEqual(len(coarse), 0, "no coarse (kecamatan/kabupaten/provinsi) links are published")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

class ProductionCrosswalkLinksTest(StoreCase):
    """What the *production* crosswalk actually proves.

    The published crosswalk proves village codes *and* coarse ancestor codes.
    Both are name-verified against the code lists the calculator serves, and a
    coarse link binds a code to the region it names, never to a village: that
    is what lets a kecamatan/kabupaten/provinsi observation be published at its
    own level instead of being refused or bound to an invented ancestor.
    """

    def test_production_crosswalk_proves_villages_and_coarse_codes(self) -> None:
        import json
        from pathlib import Path

        document = json.loads(
            (Path(__file__).resolve().parent.parent
             / "integration_store" / "registry" / "kemendagri_crosswalk.json").read_text(
                encoding="utf-8"
            )
        )
        links = document.get("links") or []
        coarse = document.get("coarse") or []
        self.assertGreater(len(links), 0, "the production crosswalk must still prove villages")
        for link in links:
            self.assertEqual(len(str(link["kode_wilayah"])), 10)
            self.assertTrue(link["adm4"].startswith("ID"), link)
        self.assertGreater(len(coarse), 0, "coarse codes are proven too, or no fallback row can bind")
        levels = {link["level"] for link in coarse}
        self.assertTrue(levels <= {"provinsi", "kabupaten", "kecamatan"}, levels)
        for link in coarse:
            self.assertEqual(link["status"], "verified", link)
            self.assertEqual(len(str(link["kode_wilayah"])), len(link["admin_code"]) - 2)

    def test_per_commodity_fallback_merges_kabupaten_and_provinsi_without_duplication(self) -> None:
        from integration.store import IntegrationStore
        from services.region_allocation import build_allocation

        store = IntegrationStore()
        res = build_allocation(store, "ID1105181010")
        self.assertEqual(res.get("status"), "no_records")
        fb = res.get("fallback") or {}
        items = fb.get("items") or []
        self.assertGreater(len(items), 2)
        by_level = {}
        seen_keys = set()
        for r in items:
            key = (r.get("category_code", ""), r.get("subgroup_code", ""), r.get("section", ""))
            self.assertNotIn(key, seen_keys)
            seen_keys.add(key)
            lv = r.get("level", "")
            by_level[lv] = by_level.get(lv, 0) + 1
        self.assertGreaterEqual(by_level.get("kabupaten", 0), 1)
        self.assertGreaterEqual(by_level.get("provinsi", 0), 1)


if __name__ == "__main__":
    unittest.main()
