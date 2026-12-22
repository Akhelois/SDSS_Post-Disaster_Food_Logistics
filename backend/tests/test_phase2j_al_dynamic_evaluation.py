"""Phase 2J-AL: the per-village evaluation is dynamic, section-aware and honest.

The panel under test is the one the dashboard renders for the selected village
(``GET /api/allocation/evaluation/{adm4}``). The ATT requires that no constant
4-commodity or 17-target list survives anywhere on that path, that every
prediction is the batch model's own output for *that* target identity, that the
two SADD sections are never collapsed, and that unavailable numbers stay absent.

The assertions read the published artefacts and the batch output the API serves.
No model is trained or run here.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from integration import dnn_lookup  # noqa: E402
from integration.dynamic_dnn.model_registry import DynamicModelRegistry  # noqa: E402
from integration.store import IntegrationStore  # noqa: E402
from services import region_evaluation  # noqa: E402

APP_JSX = BACKEND.parent / "frontend" / "src" / "App.jsx"
SERVICE = BACKEND / "services" / "region_evaluation.py"

VILLAGE_WITH_SADD = "ID6201060001"
VILLAGE_WITHOUT_SADD = "ID3508130005"


def _store() -> IntegrationStore:
    return IntegrationStore(paths=None)


def _evaluation(code: str) -> dict:
    return region_evaluation.evaluate_region(_store(), code)


class DynamicTargetSetTest(unittest.TestCase):
    """The target list comes from the published catalog, not a fixed count."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.store = _store()
        cls.doc = _evaluation(VILLAGE_WITH_SADD)
        cls.targets = cls.doc["targets"]
        cls.rows = cls.targets["rows"]

    def test_target_count_is_not_four_or_seventeen(self) -> None:
        total = self.targets["summary"]["targets_total"]
        self.assertNotIn(total, (0, 4, 17))

    def test_target_count_matches_published_catalog(self) -> None:
        from services.region_allocation import build_allocation

        allocation = build_allocation(self.store, VILLAGE_WITH_SADD)
        published = 0
        for item in allocation["items"]:
            if item.get("estimasi"):
                published += 1
            if item.get("data_real"):
                published += 1
        self.assertEqual(self.targets["summary"]["targets_total"], published)
        self.assertEqual(len(self.rows), published)

    def test_identity_is_the_five_part_key(self) -> None:
        self.assertIn("category_code", self.targets["identity_rule"])
        self.assertIn("subgroup_code", self.targets["identity_rule"])
        self.assertIn("section", self.targets["identity_rule"])
        self.assertIn("unit", self.targets["identity_rule"])
        ids = [row["target_id"] for row in self.rows]
        self.assertEqual(len(ids), len(set(ids)))
        for row in self.rows:
            self.assertEqual(len(row["target_id"].split("::")), 5)

    def test_sections_are_kept_apart(self) -> None:
        by_key = {(r["item_code"], r["subgroup_code"], r["period"]["horizon"]): set() for r in self.rows}
        for row in self.rows:
            by_key[(row["item_code"], row["subgroup_code"], row["period"]["horizon"])].add(row["section"])
        both = [k for k, v in by_key.items() if len(v) > 1]
        self.assertTrue(both, "this village publishes both estimator and reported-need rows")
        for row in self.rows:
            self.assertIn(row["section"], ("estimasi", "bencana", "data_real"))

    def test_batch_with_missing_features_is_not_used(self) -> None:
        batch = dnn_lookup.record(VILLAGE_WITH_SADD)
        self.assertIsNotNone(batch)
        measured = batch.get("features", {}).get("measured", {})
        required = ("population", "households", "affected_kk", "damage_count")
        if any(measured.get(name) is None for name in required):
            self.assertIsNone(region_evaluation.allocation_lookup(batch))
            self.assertFalse(self.doc["dnn"]["batch_precomputed"])

    def test_batch_mapping_does_not_depend_on_insertion_order(self) -> None:
        active = DynamicModelRegistry(BACKEND / "integration_store" / "model_registry").active_record()
        self.assertIsNotNone(active)
        target = active.supported_targets[0]
        expected_constant = (
            {"affected_kk": 0.0, "damage_count": 0.0}
            if active.version == "v20261209_060357"
            else {}
        )
        measured = {
            "population": 100.0,
            "households": 20.0,
            "affected_kk": 5.0,
            "damage_count": 2.0,
        }
        vector = (
            [100.0, 20.0, 0.0, 0.0]
            if expected_constant
            else [100.0, 20.0, 5.0, 2.0]
        )
        batch = {
            "adm4_code": VILLAGE_WITH_SADD,
            "status": "PREDICTION_AVAILABLE",
            "model_version": active.version,
            "features": {
                "vector": vector,
                "order": ["population", "households", "affected_kk", "damage_count"],
                "measured": measured,
                "constant": expected_constant,
            },
            "predictions": {target: 0.0},
        }
        forward = region_evaluation.allocation_lookup(batch)
        reversed_batch = dict(batch)
        reversed_batch["predictions"] = dict(reversed(list(batch["predictions"].items())))
        backward = region_evaluation.allocation_lookup(reversed_batch)
        self.assertEqual(set(forward), set(backward))
        self.assertEqual(len(next(iter(forward))), 5)
        for key in forward:
            self.assertEqual(forward[key]["predicted_quantity"], backward[key]["predicted_quantity"])
            self.assertEqual(forward[key]["section"], backward[key]["section"])

    def test_registered_zero_head_stays_a_prediction(self) -> None:
        active = DynamicModelRegistry(BACKEND / "integration_store" / "model_registry").active_record()
        target = active.supported_targets[0]
        expected_constant = (
            {"affected_kk": 0.0, "damage_count": 0.0}
            if active.version == "v20261209_060357"
            else {}
        )
        batch = {
            "status": "PREDICTION_AVAILABLE",
            "model_version": active.version,
            "features": {
                "vector": [100.0, 20.0, 0.0, 0.0] if expected_constant else [100.0, 20.0, 5.0, 2.0],
                "order": ["population", "households", "affected_kk", "damage_count"],
                "measured": {
                    "population": 100.0,
                    "households": 20.0,
                    "affected_kk": 5.0,
                    "damage_count": 2.0,
                },
                "constant": expected_constant,
            },
            "predictions": {target: 0.0},
        }
        mapped = region_evaluation.allocation_lookup(batch)
        parts = target.split("::")
        key = (parts[0], parts[1], parts[2], parts[3], parts[4])
        self.assertEqual(mapped[key]["predicted_quantity"], 0.0)

    def test_residual_only_for_valid_pairs(self) -> None:
        for row in self.rows:
            prediction = row.get("prediction") or {}
            residual = row.get("residual")
            if residual is None:
                continue
            self.assertEqual(row["published_status"], "available")
            self.assertEqual(prediction["status"], "available")
            self.assertEqual(
                str(row["unit"]).lower(), str(prediction["unit"]).lower()
            )
            self.assertAlmostEqual(
                residual["difference"],
                float(prediction["predicted_quantity"]) - float(row["published_value"]),
                places=3,
            )
        counted = sum(
            1 for r in self.rows
            if r["section"] == "estimasi" and r.get("residual")
        )
        self.assertEqual(self.targets["summary"]["residual_pairs_estimasi"], counted)

    def test_no_prediction_is_invented_for_a_missing_target(self) -> None:
        for row in self.rows:
            if row.get("prediction") is None:
                self.assertIsNone(row.get("residual"))
                continue
            if row["prediction"]["status"] != "available":
                self.assertTrue(row["prediction"].get("reason"))
                self.assertIsNone(row.get("residual"))


class VillageWithoutPublishedRowsTest(unittest.TestCase):
    """A village with no SADD rows must not borrow its parent's numbers."""

    def test_no_village_targets_and_no_residual(self) -> None:
        doc = _evaluation(VILLAGE_WITHOUT_SADD)
        summary = doc["targets"]["summary"]
        self.assertEqual(summary["targets_total"], 0)
        self.assertEqual(summary["residual_pairs_estimasi"], 0)
        self.assertEqual(summary["residual_pairs_data_real"], 0)
        self.assertEqual(doc["residual"]["estimasi"], [])
        self.assertEqual(doc["residual"]["data_real"], [])
        self.assertEqual(doc["bnpb"]["rows"], [])

    def test_ancestor_rows_are_labelled_as_parent_scale(self) -> None:
        doc = _evaluation(VILLAGE_WITHOUT_SADD)
        rows = doc["targets"]["fallback_rows"]
        self.assertGreater(len(rows), 0)
        for row in rows:
            self.assertIsNone(row.get("residual"))
            self.assertIn("bukan kebutuhan desa", row["note"])


class BnpbComparisonTest(unittest.TestCase):
    """BNPB rows are per comparable item and never use a prediction as truth."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.doc = _evaluation(VILLAGE_WITH_SADD)

    def test_rows_only_for_items_with_a_standard(self) -> None:
        doc = self.doc
        mapped = set(doc["bnpb"]["mapped_items"])
        for row in doc["bnpb"]["rows"]:
            self.assertIn(row["item_code"], mapped)
            self.assertIn("bukan terhadap prediksi", doc["bnpb"]["basis"])

    def test_percentage_is_null_without_affected_households(self) -> None:
        for row in self.doc["bnpb"]["rows"]:
            if row["standard_quantity"] is None:
                self.assertIsNone(row["sadd_vs_standard_pct"])
                self.assertEqual(row["status"], "unavailable")
                self.assertTrue(row["reason"])
            else:
                self.assertAlmostEqual(
                    row["sadd_vs_standard_pct"],
                    round(row["sadd_value"] / row["standard_quantity"] * 100, 2),
                    places=2,
                )


class NoHardcodedEvalPathTest(unittest.TestCase):
    """Static guard: the evaluation code and panel carry no fixed 4/17 list."""

    def test_service_has_no_fixed_target_count(self) -> None:
        source = SERVICE.read_text(encoding="utf-8")
        for needle in ("17 item", "17 target", "17 output", "four commodities"):
            self.assertNotIn(needle.lower(), source.lower())

    def test_panel_has_no_fixed_commodity_series(self) -> None:
        source = APP_JSX.read_text(encoding="utf-8")
        start = source.index("const localAuditData = useMemo")
        end = source.index("}, [selectedZone, localEval]);")
        memo = source[start:end]
        for needle in ("beras", "minyak", "indomie", "sarden", "17"):
            self.assertNotIn(needle, memo.lower())
        panel_start = source.index("localAuditData.bnpb.rows.map")
        panel = source[panel_start:panel_start + 1200]
        self.assertIn("row.sadd_vs_standard_pct", panel)
        self.assertNotIn("comparison.beras", source)


class EndpointPayloadTest(unittest.TestCase):
    """The payload the panel reads carries the batch provenance and counts."""

    def test_document_exposes_model_version_and_counts(self) -> None:
        doc = _evaluation(VILLAGE_WITH_SADD)
        self.assertEqual(
            doc["dnn"]["model"]["active_targets_count"],
            len(doc["dnn"]["model"]["output_item_codes"]),
        )
        summary = doc["targets"]["summary"]
        self.assertEqual(
            summary["targets_total"],
            summary["targets_estimasi"] + summary["targets_data_real"],
        )
        self.assertIn("valid_evaluation_pairs", doc["dnn"])


if __name__ == "__main__":
    unittest.main()
