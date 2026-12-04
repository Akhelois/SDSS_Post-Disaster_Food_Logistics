from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from integration.sadd_dnn_dataset import build_sadd_dnn_dataset, evaluate_dnn_against_sadd
from services.region_allocation import build_allocation


class _MemoryStore:
    def __init__(self, docs: dict[str, dict], root: Path) -> None:
        self._docs = docs
        self.paths = type("P", (), {"root": root, "registry": root / "registry"})()
        self.registry = None

    def read_published(self, dataset: str):
        return self._docs.get(dataset)

    def invalidate_published(self, dataset: str) -> None:
        return None


def _sadd_row(code: str, level: str, value, *, section: str = "estimasi", cat: str = "beras_kg", label: str = "Beras (Kg)"):
    gran = {"desa": "adm4", "kecamatan": "adm3", "kabupaten": "adm2", "provinsi": "adm1"}[level]
    mk = "calculator_estimate" if section == "estimasi" else "reported_need"
    row = {
        "admin_code": code,
        "granularity": gran,
        "category_code": cat,
        "item_label": label,
        "subgroup_code": "umum",
        "subgroup_label": "Umum",
        "section": section,
        "source": "inalogpal_sadd",
        "measure_kind": mk,
        "value": value,
        "unit": "calc_unit",
        "item_unit": "Kg",
        "calc_unit": "kg",
        "horizon": "need_7d",
        "horizon_days": 7,
        "baseline": 100,
        "fetched_at": "2026-12-04T00:00:00Z",
        "source_payload_sha256": "a" * 64,
        "identity_evidence": "kemendagri A/B/C/D == bps A/B/C/D" if gran == "adm4" else "kemendagri A/B == bps A/B",
        "desa": "Desa Uji" if gran == "adm4" else "",
        "kecamatan": "Kec Uji",
        "kabupaten": "Kab Uji",
        "provinsi": "Prov Uji",
        "adm1": code[:4],
        "adm2": code[:6] if len(code) >= 6 else "",
        "adm3": code[:9] if len(code) >= 9 else "",
        "adm4": code if gran == "adm4" else "",
    }
    return row


class Phase2AMTests(unittest.TestCase):
    def test_zero_and_null_handling_and_village_vs_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "registry").mkdir(parents=True, exist_ok=True)
            hierarchy = {
                "levels": {
                    "desa": {"ID3201010001": "Desa Satu", "ID3201010002": "Desa Dua", "ID3202010001": "Desa Tiga"},
                    "kecamatan": {"ID3201010": "Kec Satu"},
                    "kabupaten": {"ID3201": "Kab Satu", "ID3202": "Kab Dua"},
                    "provinsi": {"ID32": "Jawa Barat"},
                }
            }
            (root / "registry" / "region_hierarchy.json").write_text(json.dumps(hierarchy), encoding="utf-8")
            docs = {
                "fact_needs": {
                    "meta": {"batch_id": "b1", "payload_sha256": "1" * 64},
                    "rows": [
                        _sadd_row("ID3201010001", "desa", 0.0, section="bencana"),
                        _sadd_row("ID3201010001", "desa", None, section="estimasi"),
                        _sadd_row("ID3201010", "kecamatan", 500.0),
                        _sadd_row("ID3202", "kabupaten", 9000.0),
                    ],
                },
                "fact_population": {"meta": {"batch_id": "p1"}, "rows": []},
                "fact_households": {"meta": {"batch_id": "h1"}, "rows": []},
            }
            store = _MemoryStore(docs, root)

            a1 = build_allocation(store, "ID3201010001")
            self.assertEqual(a1["status"], "published")
            self.assertEqual(a1["items"][0]["data_real"]["value"], 0.0)
            self.assertEqual(a1["items"][0]["data_real"]["status"], "available")
            self.assertIsNone(a1["items"][0]["estimasi"]["value"])
            self.assertEqual(a1["items"][0]["estimasi"]["status"], "unavailable")

            a2 = build_allocation(store, "ID3201010002")
            self.assertEqual(a2["status"], "no_records")
            self.assertEqual(a2["fallback"]["level"], "kecamatan")
            self.assertEqual(a2["fallback"]["attributed_to"], "ID3201010")

            a3 = build_allocation(store, "ID3202010001")
            self.assertEqual(a3["status"], "no_records")
            self.assertEqual(a3["fallback"]["level"], "kabupaten")
            self.assertEqual(a3["fallback"]["attributed_to"], "ID3202")

    def test_dukcapil_worldpop_reconciliation_and_unavailable_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs = {
                "fact_needs": {"meta": {"batch_id": "b1"}, "rows": [_sadd_row("ID3201010001", "desa", 100.0)]},
                "fact_households": {
                    "meta": {"batch_id": "h1"},
                    "rows": [
                        {"admin_code": "ID3201010001", "period": "2020", "semester": "S1", "source": "dukcapil", "value": 1000, "unit": "kk"}
                    ],
                },
                "fact_population": {
                    "meta": {"batch_id": "p1"},
                    "rows": [
                        {"admin_code": "ID3201010001", "year": 2020, "source": "dukcapil", "value": 4000, "unit": "people"},
                        {"admin_code": "ID3201010001", "year": 2025, "source": "worldpop", "release": "R2025A_100m", "value": 4400, "unit": "people"},
                        {"admin_code": "ID7104030001", "year": 2025, "source": "worldpop", "release": "R2025A_100m", "value": 1711, "unit": "people"},
                    ],
                },
            }
            store = _MemoryStore(docs, root)

            a_both = build_allocation(store, "ID3201010001")
            self.assertEqual(a_both["dukcapil"]["total_households"], 1000.0)
            recon = a_both["dukcapil"]["reconciled"]
            self.assertEqual(recon["status"], "available")
            self.assertEqual(recon["value"], 1100.0)
            self.assertEqual(recon["official_dukcapil_kk"], 1000.0)

            a_wp_only = build_allocation(store, "ID7104030001")
            self.assertIsNone(a_wp_only["dukcapil"]["total_households"])
            self.assertEqual(a_wp_only["dukcapil"]["status"], "unavailable")
            self.assertEqual(a_wp_only["dukcapil"]["reconciled"]["status"], "unavailable")

    def test_sadd_dnn_dataset_versioning_and_filtering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs = {
                "fact_needs": {
                    "meta": {"batch_id": "b1", "payload_sha256": "1" * 64},
                    "rows": [
                        _sadd_row("ID3201010001", "desa", 200.0),
                        _sadd_row("ID3201010", "kecamatan", 500.0),
                    ],
                },
                "fact_population": {"meta": {"batch_id": "p1"}, "rows": []},
                "fact_households": {"meta": {"batch_id": "h1"}, "rows": []},
            }
            store = _MemoryStore(docs, root)
            m1 = build_sadd_dnn_dataset(store, output_root=root / "ds", persist=True)
            self.assertEqual(m1["counts"]["valid_adm4_rows"], 1)
            self.assertEqual(m1["counts"]["dropped_rows"]["not_adm4"], 1)
            self.assertFalse(m1["data_ready_for_supervised_training"])
            self.assertEqual(m1["model_id"], "model_logistics_dnn")

            docs["fact_needs"]["meta"]["batch_id"] = "b2"
            docs["fact_needs"]["meta"]["payload_sha256"] = "2" * 64
            ev2 = evaluate_dnn_against_sadd(store, output_root=root / "ds")
            self.assertNotEqual(ev2["manifest"]["dataset_version"], m1["dataset_version"])
            self.assertNotEqual(ev2["manifest"]["dataset_sha256"], m1["dataset_sha256"])
            self.assertFalse(ev2["evaluation"]["production_model_replaced"])


if __name__ == "__main__":
    unittest.main()
