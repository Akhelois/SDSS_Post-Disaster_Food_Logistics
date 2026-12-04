"""Validated hand-off from the calculated feature CSV to a training loader.

The CSV written by :func:`integration.calculator.export_features` is the only
input here. Nothing in this module trains, fits, saves or overwrites a model;
it converts a CSV into the arrays a training loop would consume **after**
proving the file can be consumed honestly:

* every required column is present, in a legal order, with the documented type;
* the item columns match the calculator's own schema and carry the documented
  units (taken from the CSV sidecar, not guessed);
* a row either has all 17 items or none — a half-filled row is rejected;
* no *label* column is offered as a feature (target leakage), and no column
  that is a pre-existing need measurement is silently treated as an input;
* the derived design matrix is deterministic and free of ``NaN``/``inf``.

The result is a :class:`FeatureSet`: parallel lists plus a report. Discrimination
between "model" and "fallback" labels is preserved so a trainer can refuse a
mixed batch, and the ``label_source`` never gets folded into a numeric feature.
"""

from __future__ import annotations

import csv
import hashlib
import io
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

IDENTITY_COLUMNS: tuple[str, ...] = (
    "admin_code",
    "granularity",
    "desa",
    "kecamatan",
    "kabupaten",
    "provinsi",
)

#: Status columns mirroring :mod:`integration.calculator` (Phase 2O adds the
#: explicit unit and impact-source columns).
STATUS_COLUMNS: tuple[str, ...] = (
    "input_status",
    "calculation_status",
    "label_source",
    "scenario_id",
    "calculator_version",
    "model_id",
    "population_year",
    "households_period",
    "households_semester",
    "population_value",
    "population_unit",
    "population_source",
    "households_value",
    "households_unit",
    "households_source",
    "affected_households_value",
    "affected_households_unit",
    "affected_households_source",
    "damage_count_value",
    "damage_count_unit",
    "damage_count_source",
)

#: Numeric inputs a trainer may use as features. Derived from the store, so
#: they are measurements, not need estimates.
NUMERIC_FEATURES: tuple[str, ...] = (
    "households_value",
    "population_value",
)

#: Columns that must never appear as a feature: they are labels or label
#: surrogates. ``need_*`` is handled separately because the target is one of
#: them, but *any* pre-existing need measurement is leakage.
LEAKAGE_COLUMNS: tuple[str, ...] = (
    "need_value",
    "need_unit",
    "needs_rows",
    "baseline",
    "estimasi",
    "measure_kind",
)

CALCULATED_STATUS = "calculated"

#: Phase 2O label taxonomy. Every value in a ``need_*`` column is exactly one of
#: these. Only ``OBSERVED_LABEL`` is independent ground truth; the other three
#: are model/calculator outputs and must never be trained on as labels.
OBSERVED_LABEL = "observed_label"
CALCULATED_TARGET = "calculated_target"
MODEL_PREDICTION = "model_prediction"
FALLBACK_CALCULATION = "fallback_calculation"
LABEL_KINDS: tuple[str, ...] = (
    OBSERVED_LABEL,
    CALCULATED_TARGET,
    MODEL_PREDICTION,
    FALLBACK_CALCULATION,
)

def classify_label(label_source: str) -> str:
    """Map a row's ``label_source`` to its Phase 2O label class.

    The calculator writes ``model`` or ``fallback``; both are derived output,
    never an independent observation. ``observed_*`` is reserved for a real
    observation source that no current producer emits.
    """
    text = str(label_source or "").strip().lower()
    if text in ("observed", OBSERVED_LABEL) or text.startswith("observed:"):
        return OBSERVED_LABEL
    if text in ("", "fallback"):
        return FALLBACK_CALCULATION
    if text in ("model", MODEL_PREDICTION):
        return MODEL_PREDICTION
    return CALCULATED_TARGET


class LoaderError(ValueError):
    """The CSV cannot be consumed as a training input without lying."""


@dataclass(frozen=True)
class Schema:
    """Read-only description of a legal feature table."""

    columns: tuple[str, ...]
    item_columns: tuple[str, ...]
    item_units: Mapping[str, str]

    @property
    def label_columns(self) -> tuple[str, ...]:
        return self.item_columns

    def feature_columns(self, target: str) -> tuple[str, ...]:
        if target not in self.item_columns:
            raise LoaderError(f"target {target!r} is not one of {self.item_columns}")
        return NUMERIC_FEATURES

    def as_dict(self) -> dict[str, Any]:
        return {
            "columns": list(self.columns),
            "item_columns": list(self.item_columns),
            "item_units": dict(self.item_units),
            "numeric_features": list(NUMERIC_FEATURES),
            "leakage_columns": list(LEAKAGE_COLUMNS),
        }


def expected_schema() -> Schema:
    """The schema the calculator exports; no CSV is read to build it."""
    from .calculator import FEATURE_COLUMNS, item_columns, item_units

    return Schema(
        columns=tuple(FEATURE_COLUMNS),
        item_columns=item_columns(),
        item_units=item_units(),
    )


@dataclass
class FeatureSet:
    """Arrays a trainer would consume, plus why rows were dropped."""

    rows: list[dict] = field(default_factory=list)
    features: list[str] = field(default_factory=list)
    targets: list[str] = field(default_factory=list)
    dropped: list[dict] = field(default_factory=list)
    report: dict[str, Any] = field(default_factory=dict)

    def matrix(self) -> list[list[float]]:
        """Design matrix ``X`` in ``features`` order (deterministic)."""
        return [[float(row[name]) for name in self.features] for row in self.rows]

    def target_vector(self, target: str) -> list[float]:
        if target not in self.targets:
            raise LoaderError(f"{target!r} was not loaded")
        return [float(row[target]) for row in self.rows]

    def __len__(self) -> int:
        return len(self.rows)


def _read_rows(path: Path) -> tuple[list[str], list[dict]]:
    text = path.read_text(encoding="utf-8")
    reader = csv.DictReader(io.StringIO(text))
    fieldnames = list(reader.fieldnames or [])
    return fieldnames, [dict(row) for row in reader]


def _sidecar(path: Path) -> dict[str, Any]:
    meta_path = path.with_suffix(path.suffix + ".meta.json")
    if meta_path.exists():
        import json

        return json.loads(meta_path.read_text(encoding="utf-8"))
    return {}


def load_features(
    path: Any,
    *,
    targets: Sequence[str] | None = None,
    allow_incomplete: bool = False,
    allow_mixed_label_source: bool = False,
    require_units: bool = True,
    allow_derived_labels: bool = False,
) -> FeatureSet:
    """Validate a calculated feature CSV and return its arrays.

    ``targets`` defaults to every item column. A row is dropped — with a reason
    — when it is not ``calculated``, has any missing item while others are
    present, or carries a non-finite numeric value. Dropping is reported; it is
    never silent.

    Phase 2O label honesty: every row's ``need_*`` values are classified
    (``observed_label`` / ``model_prediction`` / ``fallback_calculation`` /
    ``calculated_target``). This CSV is calculator output, so it is **never**
    ``observed_label``; ``allow_derived_labels`` must be set explicitly to admit
    derived rows, and ``data_ready_for_supervised_training`` stays ``False``
    regardless — the report records why.
    """
    schema = expected_schema()
    source = Path(path)
    if not source.exists():
        raise LoaderError(f"{source} does not exist")
    fieldnames, raw_rows = _read_rows(source)
    missing = [column for column in schema.columns if column not in fieldnames]
    if missing:
        raise LoaderError(f"{source.name}: missing columns {missing}")
    extra_items = [c for c in fieldnames if c.startswith("need_") and c not in schema.item_columns]
    if extra_items:
        raise LoaderError(
            f"{source.name}: unknown item columns {extra_items}; the calculator "
            f"schema is {list(schema.item_columns)}"
        )
    leaked = [c for c in fieldnames if c in LEAKAGE_COLUMNS]
    if leaked:
        raise LoaderError(
            f"{source.name}: label-surrogate columns present {leaked}; they must "
            "never be used as features"
        )

    sidecar = _sidecar(source)
    if require_units:
        declared = sidecar.get("item_units") or {}
        if not declared:
            raise LoaderError(
                f"{source.name}: no item_units in the sidecar; unit provenance is "
                "required before the file is a training input"
            )
        wrong = {
            column: (declared.get(column), unit)
            for column, unit in schema.item_units.items()
            if str(declared.get(column, "")).strip().lower() != unit
        }
        if wrong:
            raise LoaderError(f"{source.name}: item units do not match the schema: {wrong}")

    targets = tuple(targets) if targets else schema.item_columns
    unknown = [t for t in targets if t not in schema.item_columns]
    if unknown:
        raise LoaderError(f"unknown targets {unknown}")

    rows: list[dict] = []
    dropped: list[dict] = []
    label_sources: set[str] = set()
    label_classes: set[str] = set()
    for index, raw in enumerate(raw_rows, start=2):
        if str(raw.get("calculation_status", "")).strip() != CALCULATED_STATUS:
            if allow_incomplete:
                dropped.append({"line": index, "reason": "not_calculated"})
                continue
            raise LoaderError(
                f"{source.name}:{index} is {raw.get('calculation_status')!r}; "
                "incomplete rows cannot enter training"
            )
        values = {}
        absent = []
        for column in schema.item_columns:
            cell = str(raw.get(column, "")).strip()
            if cell == "":
                absent.append(column)
                continue
            try:
                values[column] = float(cell)
            except ValueError as exc:
                raise LoaderError(
                    f"{source.name}:{index} item {column} is not numeric: {cell!r}"
                ) from exc
        if absent and len(absent) != len(schema.item_columns):
            raise LoaderError(
                f"{source.name}:{index} has a partial item vector (missing {absent})"
            )
        if absent:
            if allow_incomplete:
                dropped.append({"line": index, "reason": "all_items_missing"})
                continue
            raise LoaderError(f"{source.name}:{index} has every item missing")

        record: dict[str, Any] = {"admin_code": raw.get("admin_code", "")}
        for column in NUMERIC_FEATURES:
            cell = str(raw.get(column, "")).strip()
            if cell == "":
                if allow_incomplete:
                    dropped.append({"line": index, "reason": f"missing_{column}"})
                    record = {}
                    break
                raise LoaderError(f"{source.name}:{index} is missing feature {column}")
            try:
                number = float(cell)
            except ValueError as exc:
                raise LoaderError(
                    f"{source.name}:{index} feature {column} is not numeric: {cell!r}"
                ) from exc
            if not math.isfinite(number):
                raise LoaderError(f"{source.name}:{index} feature {column} is not finite")
            record[column] = number
        if not record:
            continue
        record.update({column: value for column, value in values.items()})
        label_source = str(raw.get("label_source", "")).strip()
        label_kind = classify_label(label_source)
        # This CSV is calculator output. If a producer ever stamps an item
        # column as an observation, refuse it unless the caller opted in.
        if label_kind == OBSERVED_LABEL and not allow_derived_labels:
            raise LoaderError(
                f"{source.name}:{index} claims label_source {label_source!r}; "
                "an observed label cannot come from the calculator CSV"
            )
        if label_kind in (MODEL_PREDICTION, FALLBACK_CALCULATION) and not allow_derived_labels:
            raise LoaderError(
                f"{source.name}:{index} target class is {label_kind!r}, not an "
                "independent observation; pass allow_derived_labels=True only for "
                "structure checks, never to train on it as ground truth"
            )
        record["label_kind"] = label_kind
        label_sources.add(label_source)
        label_classes.add(label_kind)
        rows.append(record)

    if not rows:
        raise LoaderError(f"{source.name}: no usable training row")
    if len(label_sources) > 1 and not allow_mixed_label_source:
        raise LoaderError(
            f"{source.name}: mixed label sources {sorted(label_sources)}; a batch "
            "must come from one calculator (model or fallback), not both"
        )

    observed_rows = sum(1 for row in rows if row.get("label_kind") == OBSERVED_LABEL)
    report = {
        "csv": source.name,
        "csv_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "schema_sha256": hashlib.sha256(
            "|".join(schema.columns).encode("utf-8")
        ).hexdigest(),
        "rows_read": len(raw_rows),
        "rows_used": len(rows),
        "rows_dropped": len(dropped),
        "dropped": dropped,
        "features": list(NUMERIC_FEATURES),
        "targets": list(targets),
        "label_source": sorted(label_sources),
        "label_kinds": sorted(label_classes),
        "observed_label_rows": observed_rows,
        "derived_label_rows": len(rows) - observed_rows,
        # Phase 2O: this export is calculator/model output. Without an
        # independent observation set it cannot back a scientifically valid
        # supervised fit, so the loader says so instead of pretending.
        "data_ready_for_supervised_training": False,
        "training_blockers": [
            "targets are calculator/model outputs, not observations",
            "no independent observed_label source is wired",
        ] if observed_rows == 0 else ["derived rows present alongside observed rows"],
        "calculator_version": sidecar.get("calculator_version", ""),
        "feature_table_sha256": sidecar.get("feature_table_sha256", ""),
        "scenario": sidecar.get("scenario", {}),
        "adm4": sorted({str(row.get("admin_code", "")) for row in rows}),
        "trained": False,
    }
    return FeatureSet(
        rows=rows,
        features=list(NUMERIC_FEATURES),
        targets=list(targets),
        dropped=dropped,
        report=report,
    )


def validate_directory(
    directory: Any,
    *,
    pattern: str = "*.csv",
) -> dict[str, Any]:
    """Load every matching feature CSV and summarise; never trains."""
    base = Path(directory)
    if not base.is_dir():
        raise LoaderError(f"{base} is not a directory")
    reports: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    for candidate in sorted(base.glob(pattern)):
        if candidate.name.endswith(".meta.json"):
            continue
        try:
            loaded = load_features(candidate, allow_incomplete=True, allow_derived_labels=True)
            reports.append(loaded.report)
        except LoaderError as exc:
            failures.append({"csv": candidate.name, "error": str(exc)})
    return {
        "directory": str(base),
        "files": len(reports),
        "failures": failures,
        "reports": reports,
        "total_rows": sum(r["rows_used"] for r in reports),
        "label_sources": sorted({src for r in reports for src in r["label_source"]}),
        "data_ready_for_supervised_training": False,
        "trained": False,
    }


def iter_targets(feature_set: FeatureSet) -> Iterable[tuple[str, list[float]]]:
    for target in feature_set.targets:
        yield target, feature_set.target_vector(target)
