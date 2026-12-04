"""Phase 2b C1 + C2 acceptance tests.

C1 — ``fact_population.value`` is numeric (decimals preserved, genuine ``0.0``
accepted, no coercion to int).

C2 — ``source=worldpop`` rows carry source-specific row-level provenance;
``dukcapil`` and ``sadd_reference`` are not forced to provide it.

Everything is synthetic and confined to a temporary store root (``StoreCase``):
no project data is read or written, no network call is made, no application
service or model is touched.
"""

from __future__ import annotations

import argparse
import contextlib
import io

from fixtures import StoreCase
from integration.cli import cmd_validate
from integration.sources import check_provenance, get_spec, row_provenance_for
from integration.store import FORMAT_VERSION
from integration.validation import validate_rows

VillageA = "ID1101022001"
VillageB = "ID1101022002"


DOC_PROVENANCE = {
    "dataset_version": "WORLDPOP-v3-R2024A",
    "importer": "test-suite",
    "unit": "people",
    "license": "CC BY 4.0",
    "citation_doi": "10.5258/SOTON/WP00839",
}

ROW_PROVENANCE = {
    "release": "R2024A_100m",
    "retrieved_at_utc": "2026-11-25T03:04:05Z",
    "endpoint": "https://api.worldpop.org/v3/batch",
    "response_sha256": "a" * 64,
    "geometry_sha256": "b" * 64,
    "boundary_vintage": "validOn 2020-04-01",
    "population_status": "estimated",
}


def worldpop_row(adm4: str = VillageA, year: int = 2025, value=3156.06, **extra) -> dict:
    row = {
        "adm4": adm4,
        "year": year,
        "value": value,
        "source": "worldpop",
        "unit": "people",
    }
    row.update(ROW_PROVENANCE)
    row.update(extra)
    return row


def dukcapil_row(adm4: str = VillageA, year: int = 2024, value=2700) -> dict:
    return {
        "adm4": adm4,
        "year": year,
        "value": value,
        "source": "dukcapil",
        "unit": "people",
    }


def sadd_row(adm4: str = VillageA, year: int = 2024, value=2900) -> dict:
    return {
        "adm4": adm4,
        "year": year,
        "value": value,
        "source": "sadd_reference",
        "unit": "people",
    }


class PopulationCase(StoreCase):
    """Population helpers on top of the throwaway store."""

    def import_population(self, rows, source: str = "worldpop", provenance=None):
        batch = self.store.stage_rows(
            "fact_population",
            rows,
            source=source,
            provenance=dict(provenance if provenance is not None else DOC_PROVENANCE),
        )
        spec = get_spec("fact_population")
        result = self.store.validate_batch(batch, spec)
        run = self.store.publish_batch(batch, spec, result)
        return batch, result, run

    def validate_only(self, rows):
        return validate_rows(
            "fact_population", rows, spec=get_spec("fact_population"), registry=self.registry
        )

    def assert_only_error(self, result, field: str, fragment: str = "") -> None:
        self.assertFalse(result.ok)
        self.assertEqual(len(result.errors), 1, result.summary())
        self.assertEqual(result.errors[0].field, field, result.errors[0].message)
        if fragment:
            self.assertIn(fragment, result.errors[0].message)


class C1DecimalAndZeroTest(PopulationCase):
    """C1 — numeric value contract."""

    def test_decimal_is_accepted_without_rounding(self) -> None:
        _, result, run = self.import_population([worldpop_row(value=3156.06)])
        self.assertTrue(result.ok, result.summary())
        self.assertEqual(run.status, "success")
        published = self.store.read_published("fact_population")
        self.assertEqual(published["rows"][0]["value"], 3156.06)

    def test_zero_is_preserved_not_coerced(self) -> None:
        _, result, run = self.import_population([worldpop_row(value=0.0)])
        self.assertTrue(result.ok, result.summary())
        self.assertEqual(run.status, "success")
        row = self.store.read_published("fact_population")["rows"][0]
        self.assertEqual(row["value"], 0.0)
        self.assertIsInstance(row["value"], float)
        self.assertEqual(row["population_status"], "estimated")

    def test_missing_value_is_rejected(self) -> None:
        row = worldpop_row()
        del row["value"]
        self.assert_only_error(self.validate_only([row]), "value", "missing required")

    def test_null_value_is_rejected(self) -> None:
        self.assert_only_error(self.validate_only([worldpop_row(value=None)]), "value", "missing required")

    def test_negative_value_is_rejected(self) -> None:
        self.assert_only_error(self.validate_only([worldpop_row(value=-1)]), "value", ">= 0")

    def test_non_numeric_string_is_rejected(self) -> None:
        self.assert_only_error(self.validate_only([worldpop_row(value="abc")]), "value", "must be a number")

    def test_boolean_is_rejected(self) -> None:
        self.assert_only_error(self.validate_only([worldpop_row(value=True)]), "value", "boolean")

    def test_nan_and_infinity_are_rejected(self) -> None:
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=bad):
                self.assert_only_error(self.validate_only([worldpop_row(value=bad)]), "value")

    def test_year_stays_integer(self) -> None:
        self.assert_only_error(self.validate_only([worldpop_row(year=2025.5)]), "year", "whole number")

    def test_precision_survives_stage_publish_read(self) -> None:
        values = [0.01, 0.1, 3156.06, 99999.99]
        rows = [worldpop_row(adm4=VillageA, value=v) for v in values]
        # one year each -> distinct PK
        for i, row in enumerate(rows):
            row["year"] = 2015 + i
        _, result, run = self.import_population(rows)
        self.assertTrue(result.ok, result.summary())
        self.assertEqual(run.status, "success")
        published = self.store.read_published("fact_population")
        self.assertEqual([r["value"] for r in published["rows"]], values)
        for stored, expected in zip((r["value"] for r in published["rows"]), values):
            self.assertEqual(repr(stored), repr(expected))


class C2RowProvenanceTest(PopulationCase):
    """C2 — source-specific row-level provenance."""

    def test_worldpop_row_with_complete_provenance_is_accepted(self) -> None:
        result = self.validate_only([worldpop_row()])
        self.assertTrue(result.ok, result.summary())
        self.assertTrue(row_provenance_for(get_spec("fact_population"), worldpop_row()))

    def test_missing_release_is_rejected(self) -> None:
        row = worldpop_row()
        del row["release"]
        self.assert_only_error(self.validate_only([row]), "release", "missing required")

    def test_missing_other_required_fields_are_rejected(self) -> None:
        for field in (
            "retrieved_at_utc",
            "endpoint",
            "response_sha256",
            "geometry_sha256",
            "boundary_vintage",
            "population_status",
        ):
            with self.subTest(field=field):
                row = worldpop_row()
                del row[field]
                self.assert_only_error(self.validate_only([row]), field, "missing required")

    def test_optional_request_id_is_not_fabricated(self) -> None:
        _, result, run = self.import_population([worldpop_row()])
        self.assertTrue(result.ok, result.summary())
        self.assertEqual(run.status, "success")
        row = self.store.read_published("fact_population")["rows"][0]
        self.assertNotIn("request_id", row)

    def test_request_id_is_kept_when_present(self) -> None:
        _, result, _ = self.import_population([worldpop_row(request_id="req-42")])
        self.assertTrue(result.ok, result.summary())
        self.assertEqual(
            self.store.read_published("fact_population")["rows"][0]["request_id"], "req-42"
        )

    def test_worldpop_measured_status_is_rejected(self) -> None:
        self.assert_only_error(
            self.validate_only([worldpop_row(population_status="measured")]),
            "population_status",
            "not in",
        )

    def test_worldpop_estimated_status_is_accepted(self) -> None:
        result = self.validate_only([worldpop_row(population_status="estimated")])
        self.assertTrue(result.ok, result.summary())

    def test_dukcapil_is_not_forced_to_worldpop_provenance(self) -> None:
        _, result, run = self.import_population(
            [dukcapil_row()], source="dukcapil", provenance=dict(DOC_PROVENANCE, dataset_version="DUKCAPIL-2024")
        )
        self.assertTrue(result.ok, result.summary())
        self.assertEqual(run.status, "success")
        self.assertEqual(result.valid_rows[0]["source"], "dukcapil")

    def test_sadd_reference_is_not_forced_to_worldpop_provenance(self) -> None:
        _, result, run = self.import_population(
            [sadd_row()], source="sadd_reference", provenance=dict(DOC_PROVENANCE, dataset_version="SADD-2024")
        )
        self.assertTrue(result.ok, result.summary())
        self.assertEqual(run.status, "success")

    def test_invalid_source_is_rejected(self) -> None:
        self.assert_only_error(
            self.validate_only([dict(dukcapil_row(), source="bps")]), "source", "not in"
        )


class PrimaryKeyAndCoexistenceTest(PopulationCase):
    """Primary key unchanged: ``(admin_code, source, year)``."""

    def test_worldpop_and_dukcapil_coexist_for_same_village_year(self) -> None:
        rows = [worldpop_row(year=2024), dukcapil_row(year=2024)]
        result = self.validate_only(rows)
        self.assertTrue(result.ok, result.summary())
        keys = {(r["admin_code"], r["source"], r["year"]) for r in result.valid_rows}
        self.assertEqual(len(keys), 2)

    def test_different_years_for_same_village_are_accepted(self) -> None:
        rows = [worldpop_row(year=2024), worldpop_row(year=2025)]
        result = self.validate_only(rows)
        self.assertTrue(result.ok, result.summary())
        self.assertEqual(result.rows_valid, 2)

    def test_duplicate_primary_key_is_rejected(self) -> None:
        rows = [worldpop_row(), worldpop_row(value=4000.0)]
        result = self.validate_only(rows)
        self.assertFalse(result.ok)
        self.assertEqual(result.duplicates, 1)
        self.assert_only_error(result, "primary_key", "duplicate primary key")

    def test_duplicate_primary_key_is_rejected_across_publications(self) -> None:
        # Document the *unchanged* Phase 2a semantics: a re-published row with
        # the same key is flagged as duplicate_of_batch, not silently renamed.
        self.import_population([worldpop_row(value=1000.0)])
        _, result, _ = self.import_population([worldpop_row(value=2000.0)])
        self.assertTrue(result.ok, result.summary())
        self.assertIn("duplicate_of_batch", result.valid_rows[0])


class PublicationAndSerializationTest(PopulationCase):
    """Stage → publish → read must preserve value and every provenance field."""

    def test_round_trip_preserves_value_and_row_provenance(self) -> None:
        row = worldpop_row(value=3156.06, request_id="req-7")
        self.import_population([row])
        stored = self.store.read_published("fact_population")["rows"][0]
        self.assertEqual(stored["value"], 3156.06)
        for key, expected in ROW_PROVENANCE.items():
            self.assertEqual(stored[key], expected, key)
        self.assertEqual(stored["request_id"], "req-7")
        self.assertNotIn("admin_code_raw", stored)

    def test_document_is_self_describing(self) -> None:
        self.import_population([worldpop_row()], provenance=dict(DOC_PROVENANCE))
        meta = self.store.read_published("fact_population")["meta"]
        self.assertEqual(meta["format_version"], FORMAT_VERSION)
        self.assertEqual(FORMAT_VERSION, "2b.1")
        profile = meta["spec"]["row_provenance"]["worldpop"]
        self.assertEqual(set(profile["required"]), {
            "release",
            "retrieved_at_utc",
            "endpoint",
            "response_sha256",
            "geometry_sha256",
            "boundary_vintage",
            "population_status",
        })
        self.assertEqual(profile["enums"]["population_status"], ["estimated"])
        self.assertEqual(
            set(profile["validators"]),
            {
                "retrieved_at_utc",
                "response_sha256",
                "geometry_sha256",
                "endpoint",
                "release",
                "boundary_vintage",
            },
        )
        self.assertEqual(meta["spec"]["primary_key"], ["admin_code", "source", "year"])

    def test_document_level_license_and_doi_are_preserved(self) -> None:
        self.import_population([worldpop_row()])
        provenance = self.store.read_published("fact_population")["meta"]["provenance"]
        self.assertEqual(provenance["license"], "CC BY 4.0")
        self.assertEqual(provenance["citation_doi"], "10.5258/SOTON/WP00839")

    def test_backup_and_restore_survive_row_provenance(self) -> None:
        first, _, run1 = self.import_population([worldpop_row(value=3156.06)])
        self.assertEqual(run1.status, "success")
        _, _, run2 = self.import_population(
            [dict(worldpop_row(value=4000.25), release="R2025B_100m")]
        )
        self.assertEqual(run2.status, "success")
        self.assertEqual([p.stem for p in self.store.list_backups("fact_population")], [first.batch_id])

        restored = self.store.restore("fact_population")
        self.assertEqual(restored.status, "restored")
        row = self.store.read_published("fact_population")["rows"][0]
        self.assertEqual(row["value"], 3156.06)
        self.assertEqual(row["release"], ROW_PROVENANCE["release"])
        self.assertEqual(row["geometry_sha256"], ROW_PROVENANCE["geometry_sha256"])

    def test_rejected_worldpop_row_publishes_nothing(self) -> None:
        bad = worldpop_row()
        del bad["release"]
        _, result, run = self.import_population([bad])
        self.assertFalse(result.ok)
        self.assertEqual(run.status, "rejected")
        self.assertIsNone(self.store.read_published("fact_population"))


class HouseholdAndNeedsRegressionTest(PopulationCase):
    """C1/C2 must not touch the other dataset contracts."""

    def test_household_numeric_contract_unchanged(self) -> None:
        households = get_spec("fact_households")
        self.assertEqual(households.numeric["value"][0], "int")
        self.assertFalse(households.row_provenance)
        rows = [{
            "adm4": VillageA, "period": "2024", "semester": "S2",
            "value": -5, "source": "dukcapil", "unit": "kk",
        }]
        result = validate_rows("fact_households", rows, spec=households, registry=self.registry)
        self.assert_only_error(result, "value")

    def test_household_decimal_households_still_rejected_as_int(self) -> None:
        rows = [{
            "adm4": VillageA, "period": "2024", "semester": "S2",
            "value": 1000.5, "source": "dukcapil", "unit": "kk",
        }]
        result = validate_rows(
            "fact_households", rows, spec=get_spec("fact_households"), registry=self.registry
        )
        self.assert_only_error(result, "value", "whole number")

    def test_needs_contract_unchanged(self) -> None:
        needs = get_spec("fact_needs")
        self.assertEqual(needs.numeric["value"], ("number", 0.0))
        # Phase 2T gave the operator-exported SADD source its own row contract:
        # every row names its response section and carries the export's hash,
        # and a row lacking them is rejected instead of silently admitted.
        self.assertIsNotNone(row_provenance_for(needs, {"source": "inalogpal_sadd"}))
        self.assertIsNotNone(row_provenance_for(needs, {"source": "sdss_calculator"}))
        base = {
            "adm4": VillageA, "disaster_type": "earthquake", "category_code": "food",
            "subgroup_code": "umum", "source": "inalogpal_sadd",
            "fetched_at": "2026-11-25T00:00:00Z", "value": 125.5, "unit": "calc_unit",
        }
        provable = {
            **base,
            "section": "estimasi",
            "measure_kind": "calculator_estimate",
            "horizon": "need_7d",
            "item_label": "Makanan",
            "source_payload_sha256": "0" * 64,
            "identity_evidence": (
                "kemendagri FAJAR HARAPAN/KLUET UTARA/ACEH SELATAN/ACEH "
                "== bps FAJAR HARAPAN/KLUET UTARA/ACEH SELATAN/ACEH"
            ),
        }
        result = validate_rows("fact_needs", [provable], spec=needs, registry=self.registry)
        self.assertTrue(result.ok, result.summary())
        unprovable = validate_rows("fact_needs", [base], spec=needs, registry=self.registry)
        self.assertFalse(unprovable.ok)

    def test_household_publication_behaviour_unchanged(self) -> None:
        _, result, run = self.import_households()
        self.assertTrue(result.ok, result.summary())
        self.assertEqual(run.status, "success")
        meta = self.store.read_published("fact_households")["meta"]
        self.assertEqual(meta["format_version"], "2b.1")
        self.assertNotIn("row_provenance", meta["spec"])
        stored = self.store.read_published("fact_households")["rows"][0]
        self.assertIsInstance(stored["value"], int)


class C2ProvenanceFormatTest(PopulationCase):
    """Corrective C1/C2: format checks on the seven required WorldPop fields."""

    def test_valid_timestamp_with_offset_is_accepted(self) -> None:
        result = self.validate_only([worldpop_row(retrieved_at_utc="2026-11-25T03:04:05+00:00")])
        self.assertTrue(result.ok, result.summary())

    def test_invalid_timestamp_is_rejected(self) -> None:
        self.assert_only_error(
            self.validate_only([worldpop_row(retrieved_at_utc="25-11-2026 03:04")]),
            "retrieved_at_utc",
            "invalid UTC timestamp",
        )

    def test_timestamp_without_timezone_is_rejected(self) -> None:
        self.assert_only_error(
            self.validate_only([worldpop_row(retrieved_at_utc="2026-11-25T03:04:05")]),
            "retrieved_at_utc",
            "invalid UTC timestamp",
        )

    def test_timestamp_in_non_utc_offset_is_rejected(self) -> None:
        self.assert_only_error(
            self.validate_only([worldpop_row(retrieved_at_utc="2026-11-25T10:04:05+07:00")]),
            "retrieved_at_utc",
            "invalid UTC timestamp",
        )

    def test_sha256_too_short_is_rejected(self) -> None:
        self.assert_only_error(
            self.validate_only([worldpop_row(response_sha256="a" * 63)]),
            "response_sha256",
            "64-hex",
        )

    def test_geometry_sha256_too_short_is_rejected(self) -> None:
        self.assert_only_error(
            self.validate_only([worldpop_row(geometry_sha256="b" * 63)]),
            "geometry_sha256",
            "64-hex",
        )

    def test_sha256_with_non_hex_characters_is_rejected(self) -> None:
        for bad in ("z" * 64, ("a" * 63) + "-", "g" * 64):
            with self.subTest(digest=bad):
                self.assert_only_error(
                    self.validate_only([worldpop_row(response_sha256=bad)]),
                    "response_sha256",
                    "64-hex",
                )

    def test_endpoint_must_be_https(self) -> None:
        for bad in ("http://api.worldpop.org/v3/batch", "/v3/batch", "ftp://x/y"):
            with self.subTest(endpoint=bad):
                self.assert_only_error(
                    self.validate_only([worldpop_row(endpoint=bad)]),
                    "endpoint",
                    "HTTPS",
                )

    def test_https_endpoint_without_host_is_rejected(self) -> None:
        self.assert_only_error(
            self.validate_only([worldpop_row(endpoint="https://")]), "endpoint", "HTTPS"
        )

    def test_release_identity_format_is_enforced(self) -> None:
        for bad in ("R2024A", "R2024A_", "_100m", "R 2024A_100m"):
            with self.subTest(release=bad):
                self.assert_only_error(
                    self.validate_only([worldpop_row(release=bad)]),
                    "release",
                    "<PREFIX>_<ID>",
                )

    def test_boundary_vintage_format_is_enforced(self) -> None:
        for bad in ("validOn", "2020-04-01", "validOn 2020-13-01"):
            with self.subTest(vintage=bad):
                self.assert_only_error(
                    self.validate_only([worldpop_row(boundary_vintage=bad)]),
                    "boundary_vintage",
                    "validOn YYYY-MM-DD",
                )

    def test_valid_worldpop_rows_are_accepted(self) -> None:
        rows = [
            worldpop_row(adm4=VillageA, year=2024, value=0.0),
            worldpop_row(adm4=VillageB, year=2025, value=3156.06, request_id="req-9"),
        ]
        _, result, run = self.import_population(rows)
        self.assertTrue(result.ok, result.summary())
        self.assertEqual(run.status, "success")

    def test_request_id_absent_is_accepted_and_not_fabricated(self) -> None:
        _, result, _ = self.import_population([worldpop_row()])
        self.assertTrue(result.ok, result.summary())
        self.assertNotIn("request_id", self.store.read_published("fact_population")["rows"][0])


class SourceConsistencyTest(PopulationCase):
    """One batch, one source — enforced before publication."""

    def test_worldpop_batch_with_dukcapil_row_is_rejected(self) -> None:
        batch = self.store.stage_rows(
            "fact_population",
            [worldpop_row(), dukcapil_row()],
            source="worldpop",
            provenance=dict(DOC_PROVENANCE),
        )
        spec = get_spec("fact_population")
        result = self.store.validate_batch(batch, spec)
        self.assertFalse(result.ok)
        fields = {e.field for e in result.errors}
        self.assertIn("source", fields)
        run = self.store.publish_batch(batch, spec, result)
        self.assertEqual(run.status, "rejected")
        self.assertIsNone(self.store.read_published("fact_population"))

    def test_dukcapil_batch_with_worldpop_row_is_rejected(self) -> None:
        batch = self.store.stage_rows(
            "fact_population",
            [dukcapil_row(), worldpop_row()],
            source="dukcapil",
            provenance=dict(DOC_PROVENANCE, dataset_version="DUKCAPIL-2024"),
        )
        spec = get_spec("fact_population")
        result = self.store.validate_batch(batch, spec)
        self.assertFalse(result.ok)
        self.assertTrue(any(e.field == "source" for e in result.errors))
        run = self.store.publish_batch(batch, spec, result)
        self.assertEqual(run.status, "rejected")
        self.assertIsNone(self.store.read_published("fact_population"))

    def test_dukcapil_row_cannot_bypass_worldpop_profile_in_worldpop_batch(self) -> None:
        # A Dukcapil row without any WorldPop provenance would pass its own
        # (absent) profile; the batch-level source check must still stop it.
        batch = self.store.stage_rows(
            "fact_population",
            [dukcapil_row()],
            source="worldpop",
            provenance=dict(DOC_PROVENANCE),
        )
        spec = get_spec("fact_population")
        result = self.store.validate_batch(batch, spec)
        self.assertFalse(result.ok)
        self.assert_only_error(result, "source", "does not match batch source")


class ValidationCliTest(PopulationCase):
    """``cmd_validate`` exit code follows the publication gate, end to end."""

    def _validate_args(self, batch):
        return argparse.Namespace(
            store=str(self.paths.root),
            dataset="fact_population",
            batch=batch.batch_id,
        )

    def _run_cli(self, batch) -> int:
        with contextlib.redirect_stdout(io.StringIO()):
            return cmd_validate(self._validate_args(batch))

    def test_valid_batch_exits_zero(self) -> None:
        batch = self.store.stage_rows(
            "fact_population",
            [worldpop_row()],
            source="worldpop",
            provenance=dict(DOC_PROVENANCE),
        )
        self.assertEqual(self._run_cli(batch), 0)

    def test_invalid_batch_exits_one(self) -> None:
        batch = self.store.stage_rows(
            "fact_population",
            [worldpop_row(retrieved_at_utc="2026-11-25 03:04:05")],
            source="worldpop",
            provenance=dict(DOC_PROVENANCE),
        )
        self.assertEqual(self._run_cli(batch), 1)

    def test_missing_document_provenance_is_an_error_not_a_warning(self) -> None:
        batch = self.store.stage_rows(
            "fact_population",
            [worldpop_row()],
            source="worldpop",
            provenance={"importer": "test-suite"},  # no dataset_version
        )
        spec = get_spec("fact_population")
        result = self.store.validate_batch(batch, spec)
        self.assertTrue(result.errors == [])  # rows themselves are fine
        self.assertTrue(result.ok)  # row-level contract still holds
        self.assertTrue(result.provenance_errors)
        self.assertFalse(result.publishable)
        self.assertNotIn("dataset_version", " ".join(result.warnings))
        run = self.store.publish_batch(batch, spec, result)
        self.assertEqual(run.status, "rejected")
        self.assertIn("dataset_version", run.error)
        self.assertIsNone(self.store.read_published("fact_population"))

    def test_summary_exposes_provenance_errors(self) -> None:
        batch = self.store.stage_rows(
            "fact_population",
            [worldpop_row()],
            source="worldpop",
            provenance={"importer": "test-suite"},
        )
        result = self.store.validate_batch(batch, get_spec("fact_population"))
        self.assertIn("provenance_errors", result.summary())


class PublicationGateTest(PopulationCase):
    """``publishable`` — not ``ok`` — is the authoritative publication gate."""

    def test_provenance_errors_block_publication_when_document_metadata_passes(self) -> None:
        spec = get_spec("fact_population")
        provenance = dict(DOC_PROVENANCE)
        # Document metadata (with the batch source merged in, as the store
        # does) is valid: the defense-in-depth recheck cannot be what
        # rejects this batch.
        self.assertEqual(check_provenance(spec, {**provenance, "source": "worldpop"}), [])

        batch = self.store.stage_rows(
            "fact_population",
            [worldpop_row()],
            source="worldpop",
            provenance=provenance,
        )
        result = self.store.validate_batch(batch, spec)
        self.assertTrue(result.ok, result.summary())

        # No row errors, but a document-level provenance failure is present.
        result.provenance_errors.append("injected document provenance failure")
        self.assertTrue(result.ok)
        self.assertFalse(result.publishable)

        run = self.store.publish_batch(batch, spec, result)
        self.assertEqual(run.status, "rejected")
        self.assertIn("provenance:", run.error)
        self.assertIn("injected document provenance failure", run.error)
        self.assertIsNone(self.store.read_published("fact_population"))

        # Replace path: an already-published dataset must not be overwritten.
        self.store.publish_batch(batch, spec, self.store.validate_batch(batch, spec))
        published_batch = self.store.published_batch_id("fact_population")
        self.assertEqual(published_batch, batch.batch_id)

        second = self.store.stage_rows(
            "fact_population",
            [worldpop_row(value=4000.0)],
            source="worldpop",
            provenance=provenance,
        )
        blocked = self.store.validate_batch(second, spec)
        blocked.provenance_errors.append("injected document provenance failure")
        run = self.store.publish_batch(second, spec, blocked)
        self.assertEqual(run.status, "rejected")
        self.assertEqual(self.store.published_batch_id("fact_population"), batch.batch_id)


if __name__ == "__main__":
    unittest.main()
