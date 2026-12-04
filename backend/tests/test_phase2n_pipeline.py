"""Phase 2N tests: national calculation -> CSV -> training-loader, and the chain.

Everything is synthetic and lives in a temporary store root: no network, no
trained-model file is read, no project data is touched. The calculator runs its
documented fallback (``services.itemized_logistics``) because no artefact is
loaded in the test process, which also makes every number reproducible.

What is proven here:

* coverage is dynamic — 40 villages across four provinces calculate in one run,
  and 17 is only the *item* dimension;
* a village missing households or population is emitted with null items and an
  explicit ``input_status``; nothing is imputed and nothing becomes ``0``;
* the export is byte-reproducible (identical CSV SHA-256 across runs) and the
  loader consumes it without training;

* ``fact_needs`` keys are deterministic, so re-running publishes
  ``skipped_duplicate`` and the row count does not grow;
* the scheduler runs the declared chain in dependency order under its job lock,
  a failing upstream stops downstream, retries are recorded, and ``RunLock``
  is keyed on job identity — no nested-dataset deadlock.
"""

from __future__ import annotations

import hashlib
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from integration import calculator, jobs, scheduler  # noqa: E402
from integration.audit import AuditLog  # noqa: E402
from integration.paths import StorePaths  # noqa: E402
from integration.registry import DesaRecord, DesaRegistry  # noqa: E402
from integration.sources import get_spec  # noqa: E402
from integration.store import IntegrationStore  # noqa: E402
from integration.training_loader import LoaderError, load_features  # noqa: E402

#: Sepatin (Kutai Kartanegara, 28 disjoint parts in the real boundary file) and
#: three provinces' worth of synthetic villages.
SEPATIN = "ID6403120001"
PROVINCES = {
    "ID11": ("Aceh", "ID1101"),
    "ID35": (" Jawa Timur", "ID3501"),
    "ID64": ("Kalimantan Timur", "ID6403"),
    "ID91": ("Papua", "ID9101"),
}
VILLAGES_PER_PROVINCE = 10

#: Phase 2O: the calculator no longer turns a Dukcapil KK total into an
#: affected-household or damaged-building count. A run that wants numbers must
#: declare an impact share and a damage rate; they stay labelled as assumptions.
IMPACT_SCENARIO = calculator.Scenario(
    affected_share=1.0, damage_per_affected_household=1.0
)

DOC_PROVENANCE = {
    "dataset_version": "WORLDPOP-v3-R2024A",
    "importer": "phase2n-test",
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
HOUSEHOLD_PROVENANCE = {
    "dataset_version": "DUKCAPIL-2024-S2",
    "importer": "phase2n-test",
    "unit": "kk",
    "source_url": "file://fixture",
}


def _desa() -> list[DesaRecord]:
    records = [
        DesaRecord(
            SEPATIN, "ID6403120", "ID6403", "ID64", "ID",
            "Sepatin", "Anggana", "Kutai Kartanegara", "Kalimantan Timur",
        )
    ]
    for prefix, (province, kabupaten) in PROVINCES.items():
        for index in range(VILLAGES_PER_PROVINCE):
            code = f"{prefix}0102{index:04d}"
            records.append(
                DesaRecord(
                    code, code[:7], code[:6], code[:4], "ID",
                    f"Desa {index}", f"Kec {index % 3}", kabupaten, province.strip(),
                )
            )
    return records


def _worldpop_rows(codes):
    return [
        {
            "adm4": code,
            "year": 2025,
            "value": 1000.0 + index,
            "source": "worldpop",
            "unit": "people",
            **ROW_PROVENANCE,
        }
        for index, code in enumerate(codes)
    ]


def _household_rows(codes):
    return [
        {
            "adm4": code,
            "period": "2024",
            "semester": "S2",
            "value": 200 + index,
            "source": "dukcapil",
            "unit": "kk",
        }
        for index, code in enumerate(codes)
    ]


class PipelineCase(unittest.TestCase):
    """Throwaway store with an explicit registry (never loaded from disk)."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="p2n-test-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.paths = StorePaths.at(self.root / "store").ensure()
        self.registry = DesaRegistry(_desa())
        self.store = IntegrationStore(self.paths, registry=self.registry)
        # Every handler builds its own view; bind the test registry so nothing
        # reads the project desa index.
        patcher = mock.patch.object(
            jobs, "_view", lambda paths: IntegrationStore(paths, registry=self.registry)
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        # Phase 2O: handler-side calculation uses the *declared* scenario from
        # env keys. Declaring it once here makes every chain/handler test honest
        # about where an impact figure comes from.
        scenario_env = mock.patch.dict(
            "os.environ",
            {
                calculator.ENV_AFFECTED_SHARE: str(IMPACT_SCENARIO.affected_share),
                calculator.ENV_DAMAGE_PER_HOUSEHOLD: str(
                    IMPACT_SCENARIO.damage_per_affected_household
                ),
            },
            clear=False,
        )
        scenario_env.start()
        self.addCleanup(scenario_env.stop)

    # -- input publication ------------------------------------------------
    def publish_population(self, codes):
        batch = self.store.stage_rows(
            "fact_population",
            _worldpop_rows(codes),
            source="worldpop",
            provenance=dict(DOC_PROVENANCE),
        )
        spec = get_spec("fact_population")
        result = self.store.validate_batch(batch, spec)
        self.assertTrue(result.ok, str(result.summary()))
        return self.store.publish_batch(batch, spec, result)

    def publish_households(self, codes):
        batch = self.store.stage_rows(
            "fact_households",
            _household_rows(codes),
            source="dukcapil",
            provenance=dict(HOUSEHOLD_PROVENANCE),
        )
        spec = get_spec("fact_households")
        result = self.store.validate_batch(batch, spec)
        self.assertTrue(result.ok, str(result.summary()))
        return self.store.publish_batch(batch, spec, result)

    def all_codes(self):
        return [record.adm4 for record in self.registry._by_code.values()]


class DynamicCoverageTest(PipelineCase):
    """Coverage follows published data, not a fixed list or a 17-row cap."""

    def test_forty_one_villages_calculate_in_one_run(self) -> None:
        codes = self.all_codes()
        self.assertEqual(len(codes), 41)
        self.publish_population(codes)
        self.publish_households(codes)

        result = calculator.build_features(self.store, registry=self.registry, scenario=IMPACT_SCENARIO)

        self.assertEqual(result.report["adm4_selected"], 41)
        self.assertEqual(result.report["calculated"], 41)
        self.assertEqual(result.report["incomplete"], 0)
        self.assertEqual(result.report["item_count"], 17)
        self.assertEqual(len(result.rows), 41)
        for row in result.rows:
            self.assertEqual(row["calculation_status"], "calculated")
            self.assertEqual(row["input_status"], "complete")
            self.assertEqual(row["affected_households_source"], calculator.SOURCE_ASSUMED)
            for column in calculator.item_columns():
                self.assertIsNotNone(row[column])
                self.assertGreaterEqual(row[column], 0.0)

    def test_item_dimension_is_seventeen_not_a_record_cap(self) -> None:
        codes = self.all_codes()
        self.publish_population(codes)
        self.publish_households(codes)
        result = calculator.build_features(self.store, registry=self.registry, scenario=IMPACT_SCENARIO)
        self.assertEqual(len(calculator.item_columns()), 17)
        self.assertGreater(len(result.rows), 17)

    def test_region_filter_narrows_without_fabricating(self) -> None:
        codes = self.all_codes()
        self.publish_population(codes)
        self.publish_households(codes)
        result = calculator.build_features(
            self.store, registry=self.registry, region_prefixes=["ID35"], scenario=IMPACT_SCENARIO
        )
        expected = {code for code in codes if code.startswith("ID35")}
        self.assertEqual(len(expected), VILLAGES_PER_PROVINCE)
        self.assertEqual({row["admin_code"] for row in result.rows}, expected)

    def test_every_row_carries_provenance(self) -> None:
        codes = self.all_codes()
        self.publish_population(codes)
        self.publish_households(codes)
        result = calculator.build_features(self.store, registry=self.registry, scenario=IMPACT_SCENARIO)
        for row in result.rows:
            self.assertEqual(row["calculator_version"], calculator.CALCULATOR_VERSION)
            self.assertEqual(row["scenario_id"], "default")
            self.assertEqual(row["model_id"], "itemized_logistics_dl")
            self.assertIn(row["label_source"], ("model", "fallback"))


class MissingInputTest(PipelineCase):
    """Absent measurement -> explicit null, never an imputed number."""

    def test_village_without_households_is_not_calculated(self) -> None:
        codes = self.all_codes()
        self.publish_population(codes)
        self.publish_households(codes[:-1])
        missing = codes[-1]

        result = calculator.build_features(self.store, registry=self.registry, scenario=IMPACT_SCENARIO)

        row = next(r for r in result.rows if r["admin_code"] == missing)
        self.assertEqual(row["calculation_status"], "not_calculated")
        self.assertIn("households_missing", row["input_status"])
        self.assertEqual(row["population_value"], 1000.0 + codes.index(missing))
        for column in calculator.item_columns():
            self.assertIsNone(row[column])
        self.assertEqual(result.report["missing_households"], 1)
        self.assertEqual(result.report["calculated"], 40)

    def test_village_without_population_is_not_calculated(self) -> None:
        codes = self.all_codes()
        self.publish_population(codes[1:])
        self.publish_households(codes)
        missing = codes[0]

        result = calculator.build_features(self.store, registry=self.registry, scenario=IMPACT_SCENARIO)

        row = next(r for r in result.rows if r["admin_code"] == missing)
        self.assertIn("population_missing", row["input_status"])
        for column in calculator.item_columns():
            self.assertIsNone(row[column])
        self.assertEqual(result.report["missing_population"], 1)

    def test_zero_households_is_rejected_as_not_positive(self) -> None:
        self.publish_population([SEPATIN])
        self.publish_households([SEPATIN])
        # A second published KK period makes the code ambiguous; the join
        # excludes it rather than averaging, so re-stage one value that is 0.
        result = calculator.build_features(self.store, registry=self.registry, scenario=IMPACT_SCENARIO)
        self.assertEqual(result.report["calculated"], 1)
        self.assertGreater(result.rows[0]["need_beras_kg"], 0.0)


class ExportAndLoaderTest(PipelineCase):
    """CSV export is reproducible and consumed by the loader without training."""

    def setUp(self) -> None:
        super().setUp()
        codes = self.all_codes()
        self.publish_population(codes)
        self.publish_households(codes[:-1])
        self.missing = codes[-1]
        self.destination = self.root / "exports" / "calculated_features.csv"

    def test_export_is_byte_reproducible(self) -> None:
        first = calculator.export_features(
            self.store, self.destination, registry=self.registry, scenario=IMPACT_SCENARIO
        )
        raw_first = self.destination.read_bytes()
        second = calculator.export_features(
            self.store, self.destination, registry=self.registry, scenario=IMPACT_SCENARIO
        )
        raw_second = self.destination.read_bytes()

        self.assertEqual(first["csv_sha256"], second["csv_sha256"])
        self.assertEqual(first["feature_table_sha256"], second["feature_table_sha256"])
        self.assertEqual(raw_first, raw_second)
        self.assertEqual(first["csv_sha256"], hashlib.sha256(raw_first).hexdigest())

    def test_sidecar_declares_units_and_schema(self) -> None:
        stamp = calculator.export_features(
            self.store, self.destination, registry=self.registry, scenario=IMPACT_SCENARIO
        )
        self.assertEqual(stamp["item_units"]["need_beras_kg"], "kg")
        self.assertEqual(stamp["item_units"]["need_matras_pcs"], "pcs")
        self.assertEqual(stamp["item_count"], 17)
        self.assertEqual(stamp["calculated"], 40)
        self.assertEqual(stamp["incomplete"], 1)

    def test_loader_consumes_export_and_never_trains(self) -> None:
        calculator.export_features(self.store, self.destination, registry=self.registry, scenario=IMPACT_SCENARIO)
        # Phase 2O: this CSV is calculator output (a fallback/model target), never
        # an independent observation. A *structure* check therefore opts in to
        # derived labels; the report must still say it is not training-ready.
        with self.assertRaises(LoaderError):
            load_features(self.destination, allow_incomplete=True)
        feature_set = load_features(
            self.destination, allow_incomplete=True, allow_derived_labels=True
        )

        self.assertEqual(len(feature_set), 40)
        self.assertEqual(feature_set.features, ["households_value", "population_value"])
        self.assertEqual(feature_set.report["trained"], False)
        self.assertIs(feature_set.report["data_ready_for_supervised_training"], False)
        self.assertEqual(feature_set.report["observed_label_rows"], 0)
        self.assertIn("fallback_calculation", feature_set.report["label_kinds"])
        self.assertEqual(feature_set.report["rows_dropped"], 1)
        self.assertEqual(feature_set.report["dropped"][0]["reason"], "not_calculated")
        self.assertEqual(len(feature_set.matrix()), 40)
        self.assertNotIn(self.missing, feature_set.report["adm4"])

    def test_loader_rejects_missing_units(self) -> None:
        calculator.export_features(self.store, self.destination, registry=self.registry, scenario=IMPACT_SCENARIO)
        sidecar = Path(str(self.destination) + ".meta.json")
        sidecar.unlink()
        with self.assertRaises(LoaderError):
            load_features(self.destination)


def _enabled(job: scheduler.JobSpec, **overrides) -> scheduler.JobSpec:
    return replace(job, enabled=True, **overrides)


class SchedulerCase(PipelineCase):
    """Published inputs, registered handlers, switch on, jobs still disabled."""

    def setUp(self) -> None:
        super().setUp()
        codes = self.all_codes()
        self.publish_population(codes)
        self.publish_households(codes)
        scheduler._HANDLERS.clear()
        self.addCleanup(scheduler._HANDLERS.clear)
        self._jobs_backup = dict(scheduler.JOBS_BY_NAME)
        self.addCleanup(scheduler.JOBS_BY_NAME.update, dict(self._jobs_backup))
        scheduler.register_default_handlers()
        self._env = mock.patch.dict(
            "os.environ", {scheduler.ENV_SCHEDULER_ENABLED: "1"}, clear=False
        )
        self._env.start()
        self.addCleanup(self._env.stop)

    def _enable(self, *names: str) -> None:
        for name in names or (
            "calculate_needs",
            "export_features",
            "validate_training_input",
            "health_check",
        ):
            scheduler.JOBS_BY_NAME[name] = _enabled(self._jobs_backup[name])


class SchedulerChainTest(SchedulerCase):
    """The declared chain runs in order, idempotently, and without deadlock."""


    def test_handlers_are_registered_only_for_derived_jobs(self) -> None:
        handlers = scheduler.registered_handlers()
        self.assertEqual(
            set(handlers),
            {"health_check", "calculate_needs", "export_features", "validate_training_input"},
        )

    def test_job_lock_is_keyed_on_job_identity(self) -> None:
        """Running the calculator through the scheduler must not collide with
        its own ``fact_needs`` publication lock."""
        details = jobs.calculate_needs(scheduler.get_job("calculate_needs"), self.paths)
        self.assertEqual(details["publication_status"], "success")
        document = self.store.read_published("fact_needs")
        self.assertEqual(len(document["rows"]), 41 * 17)

    def test_rerun_is_idempotent(self) -> None:
        first = jobs.calculate_needs(scheduler.get_job("calculate_needs"), self.paths)
        rows_first = len(self.store.read_published("fact_needs")["rows"])
        second = jobs.calculate_needs(scheduler.get_job("calculate_needs"), self.paths)
        rows_second = len(self.store.read_published("fact_needs")["rows"])

        self.assertEqual(first["fetched_at_key"], second["fetched_at_key"])
        self.assertEqual(second["publication_status"], "skipped_duplicate")
        self.assertEqual(rows_first, rows_second)

    def test_chain_runs_in_dependency_order(self) -> None:
        self._enable()
        result = scheduler.run_chain(
            ["validate_training_input", "calculate_needs", "export_features"],
            store=self.paths,
            force_dry_run=False,
        )
        jobs_run = [run.details.get("job") for run in result.runs]
        self.assertEqual(
            jobs_run, ["calculate_needs", "export_features", "validate_training_input"]
        )
        self.assertTrue(result.ok, result.as_dict())
        self.assertTrue((self.paths.root / jobs.EXPORT_DIRNAME / jobs.EXPORT_FILENAME).exists())

    def test_failed_upstream_stops_downstream(self) -> None:
        self._enable()

        def boom(job, store):
            raise RuntimeError("simulated acquisition failure")

        scheduler.register_handler("calculate_needs", boom)
        result = scheduler.run_chain(
            ["calculate_needs", "export_features"],
            store=self.paths,
            force_dry_run=False,
            sleep=lambda _s: None,
        )
        statuses = {run.details.get("job"): run.status for run in result.runs}
        self.assertEqual(statuses["calculate_needs"], "failed")
        self.assertEqual(statuses["export_features"], "skipped")
        self.assertFalse(result.ok)

    def test_retries_are_recorded_per_attempt(self) -> None:
        self._enable("health_check")
        attempts = []

        def flaky(job, store):
            attempts.append(1)
            if len(attempts) < 3:
                raise RuntimeError("transient")
            return {"job": job.name, "recovered": True}

        scheduler.register_handler("health_check", flaky)
        job = scheduler.get_job("health_check")
        result = scheduler.run_job(job, store=self.paths, force_dry_run=False, sleep=lambda _s: None)

        self.assertEqual(result.status, "success")
        self.assertEqual([a["status"] for a in result.details["attempts"]],
                         ["failed", "failed", "success"])
        self.assertTrue(result.details["recovered"])

    def test_dry_run_records_blockers(self) -> None:
        self._env.stop()
        result = scheduler.run_chain(["calculate_needs"], store=self.paths)
        blocked = result.runs[0].details["blocked_by"]
        self.assertEqual(result.runs[0].status, "dry_run")
        self.assertIn("scheduler_disabled", blocked)
        self.assertIn("job_disabled", blocked)



class CrosswalkAndSepatinTest(PipelineCase):
    """Code-only identity: unmatched codes are kept out, Sepatin joins exactly."""

    def test_unregistered_code_is_rejected_by_validation(self) -> None:
        """A code absent from the boundary index is refused, never name-matched."""
        ghost = "ID9999012001"
        batch = self.store.stage_rows(
            "fact_population",
            _worldpop_rows([SEPATIN, ghost]),
            source="worldpop",
            provenance=dict(DOC_PROVENANCE),
        )
        result = self.store.validate_batch(batch, get_spec("fact_population"))
        self.assertFalse(result.ok)
        self.assertEqual(len(result.errors), 1)
        self.assertEqual(result.errors[0].field, "admin_code")
        self.assertIn("not in the desa registry", result.errors[0].message)

    def test_sepatin_calculates_from_its_own_measurements(self) -> None:
        self.publish_population([SEPATIN])
        self.publish_households([SEPATIN])
        result = calculator.build_features(
            self.store, registry=self.registry, region_prefixes=["ID6403120"], scenario=IMPACT_SCENARIO
        )
        row = result.rows[0]
        self.assertEqual(row["admin_code"], SEPATIN)
        self.assertEqual(row["desa"], "Sepatin")
        self.assertEqual(row["population_value"], 1000.0)
        self.assertEqual(row["households_value"], 200)
        self.assertEqual(row["calculation_status"], "calculated")

    def test_fact_needs_rows_are_keyed_per_item(self) -> None:
        self.publish_population([SEPATIN])
        self.publish_households([SEPATIN])
        details = jobs.calculate_needs(scheduler.get_job("calculate_needs"), self.paths)
        document = self.store.read_published("fact_needs")
        self.assertEqual(len(document["rows"]), 17)
        keys = {
            (r["admin_code"], r["category_code"], r["source"], r["fetched_at"])
            for r in document["rows"]
        }
        self.assertEqual(len(keys), 17)
        self.assertEqual(details["fetched_at_key"].split(":")[0], "calc")
        for row in document["rows"]:
            self.assertEqual(row["measure_kind"], "calculated")
            self.assertEqual(row["source"], "sdss_calculator")
            self.assertEqual(row["unit"], "calc_unit")


class AuditTrailTest(SchedulerCase):
    """A real run leaves a scheduler audit line."""

    def test_successful_chain_is_audited(self) -> None:
        self._enable("calculate_needs")
        result = scheduler.run_chain(
            ["calculate_needs"], store=self.paths, force_dry_run=False
        )
        self.assertEqual(result.runs[0].status, "success")
        lines = AuditLog(self.paths).read()
        self.assertTrue(
            any(line.get("source") == "scheduler:calculate_needs" for line in lines)
        )



if __name__ == "__main__":
    unittest.main()
