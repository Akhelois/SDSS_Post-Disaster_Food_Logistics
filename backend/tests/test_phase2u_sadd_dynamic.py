"""Phase 2U: SADD ``fact_needs`` is dynamic per region.

These tests use **synthetic** payloads shaped exactly like a saved
``get-data`` JSON response (see ``inalogpal_sadd.export``), and a registry
built from the shared :data:`tests.fixtures.DESA` records. They do not claim a
genuine SADD export exists in the repository — that remains blocked — but they
do prove the integration has no shared-default defect:

* two different villages with different baselines publish **different**
  quantities, units and identities, i.e. no universal 17-item default;
* the full ``adm0``–``adm4`` hierarchy is retained on every published row;
* ``--require-registry`` refuses the whole import when a village code is
  unknown, instead of silently importing it under a wrong hierarchy;
* a second village's publication is a union, not a replacement or a cache hit,
  so one region's result never overwrites another's.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from tests.fixtures import KEMENDAGRI_A, KEMENDAGRI_B, StoreCase

from integration import source_cli
from integration.sources import NEEDS
from integration.store import IntegrationStore

FETCHED_AT = "2026-11-30T00:00:00Z"


def sadd_payload(kode: str, *, base: int, item: str, satuan: str, kid: str) -> dict:
    """A ``get-data`` export body: one item, one affected subgroup."""
    return {
        "bencana": [],
        "estimasi": [
            {
                "kode_wilayah": kode,
                "nama": f"{item} ({satuan})",
                "satuan": satuan,
                "unit": "daily",
                "show_parent": False,
                "child": [
                    {
                        "nama": kid,
                        "baseline": base,
                        "estimasi": base,
                        "need_1d": base,
                        "need_7d": base * 7,
                        "need_14d": base * 14,
                        "need_30d": base * 30,
                        "need_event": None,
                    }
                ],
            }
        ],
    }


class SaddDynamicCase(StoreCase):
    def setUp(self) -> None:
        super().setUp()
        # ``cmd_needs`` builds its own store (reading the machine's boundary
        # file); bind it to this case's in-memory registry so the hierarchy
        # asserted below is the fixture's, not whatever .parquet is installed.
        fixture_store = IntegrationStore(self.paths, registry=self.registry)
        patcher = mock.patch.object(source_cli, "_make_store", lambda args: fixture_store)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_needs(
        self,
        payload: dict,
        *,
        require_registry: bool = True,
        allow_overwrite: bool = False,
        publish: bool = True,
    ) -> tuple[int, str]:
        path = self.root / f"export_{payload['estimasi'][0]['kode_wilayah']}.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        ns = argparse.Namespace(
            store=str(self.paths.root),
            payload=str(path),
            horizon="need_7d",
            fetched_at=FETCHED_AT,
            disaster_type="Banjir",
            kode_wilayah="",
            sheet="",
            cadence="",
            estimasi_only=False,
            version="v1",
            require_registry=require_registry,
            publish=publish,
            allow_overwrite=allow_overwrite,
        )
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = source_cli.cmd_needs(ns)
        return code, out.getvalue() + err.getvalue()

    def import_needs(self, payload: dict, **kwargs) -> None:
        code, output = self.run_needs(payload, **kwargs)
        self.assertEqual(code, 0, output)

    # -- dynamics ---------------------------------------------------------
    def test_two_regions_do_not_share_a_result(self) -> None:
        self.import_needs(
            sadd_payload(KEMENDAGRI_A, base=100, item="Beras", satuan="Kg", kid="Dewasa")
        )
        self.import_needs(
            sadd_payload(KEMENDAGRI_B, base=250, item="Selimut", satuan="Lembar", kid="Lansia")
        )
        rows = self.store.read_published("fact_needs")["rows"]
        by_village = {r["admin_code"]: r for r in rows}
        # The Kemendagri codes resolve to their proven BPS villages; neither
        # keeps the parser's ``"ID" + kode`` guess.
        self.assertEqual(
            set(by_village),
            {"ID1103040015", "ID1103040013"},
            "both villages must stay published; one must not overwrite the other",
        )

        one, two = by_village["ID1103040015"], by_village["ID1103040013"]
        self.assertEqual(one["value"], 100 * 7)  # need_7d of its own baseline
        self.assertEqual(two["value"], 250 * 7)
        self.assertNotEqual(one["value"], two["value"])
        self.assertEqual(one["item_unit"], "Kg")
        self.assertEqual(two["item_unit"], "Lembar")
        self.assertNotEqual(one["item_label"], two["item_label"])
        # Identity comes from the registry record of the proven BPS village.
        self.assertEqual(one["desa"], "Fajar Harapan")
        self.assertEqual(one["kecamatan"], "Kluet Utara")
        self.assertEqual(two["desa"], "Krueng Batee")

    def test_reimporting_same_village_updates_in_place(self) -> None:
        self.import_needs(
            sadd_payload(KEMENDAGRI_A, base=100, item="Beras", satuan="Kg", kid="Dewasa")
        )
        # Same village, same item, new value: an identical primary key with a
        # different value is a conflict the store refuses by default, so the
        # operator must pass ``--allow-overwrite`` to reconcile it.
        code, output = self.run_needs(
            sadd_payload(KEMENDAGRI_A, base=180, item="Beras", satuan="Kg", kid="Dewasa")
        )
        self.assertEqual(code, 1)
        self.assertIn("conflict", output)
        self.import_needs(
            sadd_payload(KEMENDAGRI_A, base=180, item="Beras", satuan="Kg", kid="Dewasa"),
            allow_overwrite=True,
        )
        rows = self.store.read_published("fact_needs")["rows"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["value"], 180 * 7)

    # -- hierarchy --------------------------------------------------------
    def test_full_hierarchy_is_retained(self) -> None:
        self.import_needs(
            sadd_payload(KEMENDAGRI_A, base=100, item="Beras", satuan="Kg", kid="Dewasa")
        )
        row = self.store.read_published("fact_needs")["rows"][0]
        self.assertEqual(
            {level: row[level] for level in ("adm0", "adm1", "adm2", "adm3", "adm4")},
            {"adm0": "ID", "adm1": "ID11", "adm2": "ID1103", "adm3": "ID1103040", "adm4": "ID1103040015"},
        )
        self.assertEqual(row["admin_code"], row["adm4"])
        self.assertEqual(row["granularity"], "adm4")

    # -- registry gate ----------------------------------------------------
    def test_require_registry_refuses_unknown_village(self) -> None:
        code, output = self.run_needs(
            sadd_payload("9999999999", base=100, item="Beras", satuan="Kg", kid="Dewasa")
        )
        self.assertEqual(code, 2)
        self.assertIn("9999999999", output)
        self.assertIsNone(self.store.read_published("fact_needs"))

    def test_unknown_village_dropped_when_gate_off(self) -> None:
        code, output = self.run_needs(
            sadd_payload("9999999999", base=100, item="Beras", satuan="Kg", kid="Dewasa"),
            require_registry=False,
            publish=False,
        )
        self.assertEqual(code, 0, output)
        self.assertEqual(json.loads(output)["unmatched"], 1)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
