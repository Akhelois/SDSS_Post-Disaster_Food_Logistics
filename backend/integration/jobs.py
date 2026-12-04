"""Concrete scheduler handlers: the Phase 2N derived chain.

Each handler is a pure-store operation: it reads published documents, writes
through :class:`~integration.store.IntegrationStore`, and returns the audit
details recorded for the run. None of them touches the network, the trained
model files, or ``backend/output``.

The chain and its inputs:

``calculate_needs``         published population + households -> ``fact_needs``
``export_features``         ``fact_needs`` + published inputs -> CSV + sidecar
``validate_training_input`` that CSV -> loader validation report
``health_check``            read-only store inventory

**Stable keys.** ``fact_needs`` is keyed on ``fetched_at``, which for a derived
row must not be the wall clock: a re-run on unchanged inputs has to produce the
*same* row keys, or the union would grow without bound and "identical batch"
could never be detected. The derived ``fetched_at`` is therefore the calculator
version plus the upstream batch ids it consumed. The real clock is kept in the
audit line and in the export sidecar.
"""

from __future__ import annotations

import json
from typing import Any, Mapping

from . import calculator
from .export_csv import _write_csv
from .integrated import build_integrated
from .inalogpal_sadd.export import COMPUTED_SECTION
from .paths import StorePaths
from .sources import CALC_UNIT, get_spec
from .store import IntegrationStore

#: Relative destination of the calculated feature table inside the store root
#: (never inside ``backend/output``).
EXPORT_DIRNAME = "exports"
EXPORT_FILENAME = "calculated_features.csv"


def export_dir(store: StorePaths) -> Any:
    path = store.root / EXPORT_DIRNAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def _view(store: StorePaths) -> IntegrationStore:
    return IntegrationStore(store)


def _derived_fetched_at(view: IntegrationStore) -> str:
    """Deterministic provenance key for a derived ``fact_needs`` row set."""
    pop = view.published_batch_id("fact_population") or "-"
    hh = view.published_batch_id("fact_households") or "-"
    return f"calc:{calculator.CALCULATOR_VERSION}:{pop}:{hh}"


def needs_rows(result: calculator.CalculationResult, fetched_at: str) -> list[dict]:
    """Flatten a calculation into one ``fact_needs`` row per village and item.

    The item set is whatever ``need_*`` columns the calculation actually
    produced, so the producer never hardcodes a commodity list: adding or
    removing an item in the calculator schema flows through unchanged.
    """
    scenario = result.report["scenario"]
    item_units = result.report.get("item_units", {})
    rows: list[dict] = []
    for record in result.rows:
        if record.get("calculation_status") != "calculated":
            continue
        for column, value in record.items():
            if not column.startswith("need_") or column == "need_value":
                continue
            if value is None:
                continue
            name = column[len("need_"):]
            rows.append(
                {
                    "admin_code": record["admin_code"],
                    "adm4": record["admin_code"],
                    "granularity": record["granularity"],
                    "source": "sdss_calculator",
                    "disaster_type": scenario["disaster_type"],
                    "category_code": name,
                    "subgroup_code": "all",
                    "section": COMPUTED_SECTION,
                    "value": value,
                    "unit": CALC_UNIT,
                    "calc_unit": item_units.get(column, ""),
                    "fetched_at": fetched_at,
                    "scenario_id": record["scenario_id"],
                    "calculator_version": record["calculator_version"],
                    "label_source": record["label_source"],
                    "measure_kind": "calculated",
                    "horizon": "scenario",
                    "horizon_days": scenario["emergency_duration"],
                    "severity_level": scenario["severity_level"],
                    "vulnerability_idx": scenario["vulnerability_idx"],
                    "model_id": record["model_id"],
                    "population_year": record["population_year"],
                    "households_period": record["households_period"],
                    "input_status": record["input_status"],
                }
            )
    rows.sort(key=lambda row: (str(row["admin_code"]), str(row["category_code"])))
    return rows


def calculate_needs(job: Any, store: StorePaths) -> Mapping[str, Any]:
    """Run the 17-item calculator over every eligible ADM4 village, then publish.

    The scenario is the *declared* one (:func:`calculator.scenario_from_env`).
    With no declared impact share the calculator returns no calculated row and
    this handler publishes nothing — an administrative KK total is never used
    as an affected count.
    """
    view = _view(store)
    result = calculator.build_features(
        view, registry=view.registry, scenario=calculator.scenario_from_env()
    )
    fetched_at = _derived_fetched_at(view)
    rows = needs_rows(result, fetched_at)
    details: dict[str, Any] = {
        "job": job.name,
        "adm4_selected": result.report["adm4_selected"],
        "calculated": result.report["calculated"],
        "incomplete": result.report["incomplete"],
        "item_count": result.report["item_count"],
        "label_source": result.report["label_source"],
        "scenario": result.report["scenario"],
        "fetched_at_key": fetched_at,
        "feature_table_sha256": result.report["feature_table_sha256"],
    }
    if not rows:
        details.update({"published": False, "reason": "no eligible ADM4 row"})
        return details

    provenance = {
        "dataset_version": calculator.CALCULATOR_VERSION,
        "importer": "sdss_calculator",
        "unit": CALC_UNIT,
        "calculator_version": calculator.CALCULATOR_VERSION,
        "model_id": result.report["model_id"],
        "label_source": result.report["label_source"],
        "scenario": result.report["scenario"],
        "feature_table_sha256": result.report["feature_table_sha256"],
        "derived_from": result.report["store_sources"],
    }
    batch = view.stage_rows("fact_needs", rows, source="sdss_calculator", provenance=provenance)
    spec = get_spec("fact_needs")
    validation = view.validate_batch(batch, spec)
    if not validation.publishable:
        raise RuntimeError(
            f"calculated needs failed validation: {validation.summary()}"
        )
    run = view.publish_union(batch, spec, validation, actor="scheduler")
    details.update(
        {
            "batch_id": batch.batch_id,
            "rows_staged": len(rows),
            "published": run.status in ("success", "skipped_duplicate"),
            "publication_status": run.status,
        }
    )
    return details


def export_features(job: Any, store: StorePaths) -> Mapping[str, Any]:
    """Export the calculated feature table (CSV + reproducible sidecar)."""
    view = _view(store)
    destination = export_dir(store) / EXPORT_FILENAME
    result = calculator.build_features(
        view, registry=view.registry, scenario=calculator.scenario_from_env()
    )
    if not result.rows:
        raise RuntimeError("nothing to export: no ADM4 record could be calculated")
    from pathlib import Path

    text = _write_csv(result.rows, list(calculator.FEATURE_COLUMNS))
    Path(destination).write_text(text, encoding="utf-8", newline="")
    import hashlib

    stamp = {
        "view": "calculated_features",
        "csv": destination.name,
        "rows": len(result.rows),
        "columns": list(calculator.FEATURE_COLUMNS),
        "item_columns": list(calculator.item_columns()),
        "item_units": result.report["item_units"],
        "csv_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "feature_table_sha256": result.report["feature_table_sha256"],
        "exported_at": result.report["generated_at"],
        **{
            key: result.report[key]
            for key in (
                "calculator_version",
                "model_id",
                "label_source",
                "scenario",
                "item_count",
                "adm4_joined",
                "adm4_selected",
                "region_prefixes",
                "calculated",
                "incomplete",
                "missing_households",
                "missing_population",
                "selected_periods",
                "store_sources",
            )
        },
    }
    Path(str(destination) + ".meta.json").write_text(
        json.dumps(stamp, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return {
        "job": job.name,
        "csv": str(destination),
        "rows": stamp["rows"],
        "csv_sha256": stamp["csv_sha256"],
        "feature_table_sha256": stamp["feature_table_sha256"],
        "calculated": stamp["calculated"],
        "incomplete": stamp["incomplete"],
    }


def validate_training_input(job: Any, store: StorePaths) -> Mapping[str, Any]:
    """Validate the exported CSV against the training schema. Never trains."""
    from .training_loader import validate_directory

    report = validate_directory(export_dir(store), pattern="*.csv")
    if report["failures"]:
        raise RuntimeError(f"training input validation failed: {report['failures']}")
    if not report["files"]:
        raise RuntimeError("no feature CSV to validate; run export_features first")
    return {
        "job": job.name,
        "files": report["files"],
        "total_rows": report["total_rows"],
        "label_sources": report["label_sources"],
        "trained": False,
        "reports": report["reports"],
    }


def health_check(job: Any, store: StorePaths) -> Mapping[str, Any]:
    """Read-only integrity view of the store (no repair, no publication)."""
    view = _view(store)
    datasets: dict[str, Any] = {}
    for name in ("fact_population", "fact_households", "fact_needs"):
        document = view.read_published(name)
        if not document:
            datasets[name] = {"published": False}
            continue
        meta = document.get("meta", {})
        datasets[name] = {
            "published": True,
            "batch_id": meta.get("batch_id", ""),
            "payload_sha256": meta.get("payload_sha256", ""),
            "rows": len(document.get("rows", [])),
        }
    joined = build_integrated(view, view.registry)
    return {
        "job": job.name,
        "datasets": datasets,
        "adm4_joined": len(joined.records),
        "join_status": joined.report["join_status"],
    }
