"""National-scale 17-item need calculation over the published store.

This module wires the existing calculator
(:mod:`services.itemized_logistics`) to the existing join
(:func:`integration.integrated.build_integrated`). It adds no arithmetic of its
own: the same model/fallback is called, and the schema is the one exported from
``services.itemized_logistics.CALC_ITEMS``.

Contract:

* **Coverage is dynamic.** Every ADM4 code the join can resolve is calculated.
  There is no record cap and no fixed region list; 17 is the *item* dimension.
  A region filter is optional and only narrows an operator's run.
* **No fabricated inputs.** A village whose household count or population is
  missing, ambiguous or carries the wrong unit is emitted with every item
  ``None`` and an explicit ``input_status``. Nothing is imputed, and a missing
  value never becomes ``0``.
* **Semantics stay separated (Phase 2O).** ``total_households`` is the
  Dukcapil administrative count. ``affected_households`` and ``damage_count``
  are disaster-impact quantities; they are only filled from a declared,
  labelled assumption (``affected_share`` / ``damage_per_affected_household``)
  and are never inferred from the administrative count. Every row carries a
  ``*_source`` column naming which case it is in (Phase 2O), and
  ``calculation_status`` is ``incomplete:impact_unavailable`` when no impact
  figure exists, never a substituted total.
* **Scenario fields are declared, not observed.** Disaster type, severity,
  duration and vulnerability come from a :class:`Scenario` whose id is recorded
  on every row, so a reader can see the assumption behind the number.
* **Reproducible.** The feature table carries ``calculator_version``,
  ``model_id``, ``label_source`` and a SHA-256 over the canonical row set, so
  re-running on unchanged published payloads is provably identical.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .evidence import (
    PREDICTED_MEASURE,
    PREDICTED_UNIT,
    SpatialAggregate,
    aggregate_predicted_points,
)
from .export_csv import _write_csv
from .impact import (
    STATUS_AMBIGUOUS,
    STATUS_AVAILABLE,
    ImpactLedger,
    VerifiedDamageLedger,
)
from .integrated import ADM4, build_integrated
from .paths import iso_now
from .store import IntegrationStore

#: Bumped whenever the input derivation or column layout changes, so a stored
#: feature table can be traced to the code that produced it.
CALCULATOR_VERSION = "phase2p/1"

#: Source labels written per row. A reader can always tell a measured Dukcapil
#: total from a measured disaster-impact record, a declared scenario
#: assumption, a model-derived damage prediction, an independently verified
#: damage figure or an absent value.
SOURCE_MEASURED = "measured:dukcapil"
SOURCE_IMPACT = "measured:disaster_impact"
SOURCE_ASSUMED = "scenario_assumption"
SOURCE_PREDICTED = "predicted:sdss_cnn"
SOURCE_VERIFIED = "verified:independent"
SOURCE_UNAVAILABLE = "unavailable"


#: Environment keys an operator uses to *declare* the disaster-impact
#: assumptions for a scheduled run. Unset means "no impact figure supplied" —
#: the run then publishes nothing rather than inventing an affected count.
ENV_AFFECTED_SHARE = "SDSS_SCENARIO_AFFECTED_SHARE"
ENV_DAMAGE_PER_HOUSEHOLD = "SDSS_SCENARIO_DAMAGE_PER_HOUSEHOLD"

DEFAULT_BATCH_SIZE = 256

#: Every input the calculator accepts, with the unit it must carry when it comes
#: from a measurement. Order is the model's feature order minus the encoded
#: disaster type, which is derived from ``disaster_type`` by the calculator.
INPUT_COLUMNS: tuple[str, ...] = (
    "total_households",
    "affected_households",
    "damage_count",
    "disaster_type",
    "severity_level",
    "emergency_duration",
    "vulnerability_idx",
)

#: Unit/provenance class per input. Administrative totals are measured; impact
#: and damage are derived from a declared scenario share, never from the total.
INPUT_UNITS: dict[str, str] = {
    "total_households": "kk (administrative, measured)",
    "affected_households": "kk (disaster impact, scenario_assumption)",
    "damage_count": "buildings (scenario_assumption)",
    "disaster_type": "category",
    "severity_level": "1..5",
    "emergency_duration": "days",
    "vulnerability_idx": "0..1",
}

IDENTITY_COLUMNS: tuple[str, ...] = (
    "admin_code",
    "granularity",
    "desa",
    "kecamatan",
    "kabupaten",
    "provinsi",
)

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
    # Phase 2P: impact adoption status and the people actually affected (never
    # the administrative population). ``scenario`` means the figure came from a
    # declared share; ``available`` means an adopted impact record supplied it;
    # ``ambiguous`` means several records disagree and nothing was adopted.
    "impact_status",
    "impact_event_id",
    "impact_record_id",
    "affected_population_value",
    "affected_population_unit",
    "affected_population_source",
    # Phase 2P: predicted damage is a *model-derived point count*, never a
    # damaged-building count and never an input to the model.
    "predicted_damage_count_value",
    "predicted_damage_count_unit",
    "predicted_damage_count_source",
    "predicted_damage_measure",
    # Phase 2P: independently verified damaged buildings (may feed the model).
    "verified_damage_count_value",
    "verified_damage_count_unit",
    "verified_damage_count_source",
)


def item_columns() -> tuple[str, ...]:
    """CSV column per calculator item, prefixed so it cannot read as observed."""
    from services.itemized_logistics import TARGET_COLUMNS

    return tuple(f"need_{name}" for name in TARGET_COLUMNS)


def item_units() -> dict[str, str]:
    """``need_<item>`` -> unit, for the export sidecar and the loader."""
    from services.itemized_logistics import CALC_ITEM_UNITS

    return {f"need_{name}": unit for name, unit in CALC_ITEM_UNITS.items()}


FEATURE_COLUMNS: tuple[str, ...] = IDENTITY_COLUMNS + STATUS_COLUMNS + item_columns()


class CalculationError(ValueError):
    """The published store cannot be calculated without inventing an input."""


@dataclass(frozen=True)
class Scenario:
    """Declared disaster assumptions for one calculation run.

    These are *not* published measurements; the id is written on every row so
    the assumption stays visible next to the number it produced.
    """

    disaster_type: str = "banjir"
    severity_level: float = 3.0
    emergency_duration: float = 10.0
    vulnerability_idx: float = 0.5
    scenario_id: str = "default"
    #: Declared disaster-impact assumptions (Phase 2O). Both default to 0.0 —
    #: i.e. "no impact figure supplied" — so a default run never invents an
    #: affected-household count or a damaged-building count. An operator who has
    #: a real impact source must set them explicitly; the values are then still
    #: labelled ``scenario_assumption`` on every row, never ``measured``.
    affected_share: float = 0.0
    damage_per_affected_household: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "scenario_id": self.scenario_id,
            "disaster_type": self.disaster_type,
            "severity_level": self.severity_level,
            "emergency_duration": self.emergency_duration,
            "vulnerability_idx": self.vulnerability_idx,
            "affected_share": self.affected_share,
            "damage_per_affected_household": self.damage_per_affected_household,
        }

    def validate(self) -> None:
        if not str(self.disaster_type).strip():
            raise CalculationError("scenario.disaster_type must be non-empty")
        if not 1 <= float(self.severity_level) <= 5:
            raise CalculationError("scenario.severity_level must be within 1..5")
        if float(self.emergency_duration) <= 0:
            raise CalculationError("scenario.emergency_duration must be positive")
        if not 0 <= float(self.vulnerability_idx) <= 1:
            raise CalculationError("scenario.vulnerability_idx must be within 0..1")



def scenario_from_env(environ: Mapping[str, str] | None = None) -> "Scenario":
    """The declared scenario a *scheduled* run uses.

    Disaster type, severity, duration and vulnerability are the documented
    default scenario. The two disaster-impact quantities come from environment
    keys an operator must set deliberately; absent means ``0.0`` ("no impact
    figure supplied"), so a scheduler-activated run publishes nothing rather
    than turning an administrative KK total into an affected count.
    """
    env = os.environ if environ is None else environ

    def _declared(key: str) -> float:
        text = str(env.get(key, "")).strip()
        if not text:
            return 0.0
        try:
            value = float(text)
        except ValueError as exc:
            raise CalculationError(f"{key} must be numeric, got {text!r}") from exc
        if value < 0:
            raise CalculationError(f"{key} must be non-negative, got {value}")
        return value

    return Scenario(
        affected_share=_declared(ENV_AFFECTED_SHARE),
        damage_per_affected_household=_declared(ENV_DAMAGE_PER_HOUSEHOLD),
    )


@dataclass
class CalculationResult:
    """Calculated feature rows plus the reasons some rows carry nulls."""

    rows: list[dict] = field(default_factory=list)
    report: dict[str, Any] = field(default_factory=dict)

    @property
    def calculated(self) -> int:
        return sum(1 for row in self.rows if row.get("calculation_status") == "calculated")

    @property
    def feature_table_sha256(self) -> str:
        return self.report.get("feature_table_sha256", "")


def _fingerprint(rows: Sequence[Mapping[str, Any]]) -> str:
    """SHA-256 over the canonical row set (sorted keys, sorted rows, no clock)."""
    canonical = json.dumps(
        [dict(row) for row in rows],
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _region_match(code: str, prefixes: Sequence[str] | None) -> bool:
    if not prefixes:
        return True
    return any(code.startswith(prefix) for prefix in prefixes)


def _number(value: Any) -> float | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number


@dataclass(frozen=True)
class ImpactResolution:
    """The impact figure a row carries, and where it came from.

    ``status`` is one of ``available`` (adopted from an impact record),
    ``scenario`` (declared share), ``unavailable`` (no record, no share) or
    ``ambiguous`` (records disagree; nothing adopted).
    """

    status: str
    households: float | None
    people: float | None
    source: str
    event_id: str = ""
    record_id: str = ""
    damage_source: str = SOURCE_UNAVAILABLE
    notes: tuple[str, ...] = ()


def _resolve_impact(
    adm4: str,
    *,
    ledger: ImpactLedger | None,
    scenario: "Scenario",
    event_id: str | None,
    kk: float | None,
    pop: float | None,
) -> ImpactResolution:
    """Adopt affected households/people for one village, without substituting.

    An adopted impact record always wins over a declared share. A declared
    share is used only when no record exists at all: ambiguity is never resolved
    by falling back to an assumption, and the administrative KK total is never
    rescaled into a measurement.
    """
    hh_value = people_value = None
    source = SOURCE_UNAVAILABLE
    adopted_event = adopted_record = ""
    ambiguous: list[str] = []

    if ledger is not None and adm4:
        hh = ledger.select(adm4, "affected_households", event_id=event_id)
        pp = ledger.select(adm4, "affected_people", event_id=event_id)
        for block, label in ((hh, "affected_households"), (pp, "affected_people")):
            status = block.get("status")
            if status == STATUS_AMBIGUOUS:
                ambiguous.append(f"{label}_ambiguous")
            elif status == STATUS_AVAILABLE:
                if label == "affected_households":
                    hh_value = block.get("value")
                else:
                    people_value = block.get("value")
                adopted_event = adopted_event or str(block.get("event_id") or "")
                adopted_record = adopted_record or str(block.get("record_id") or "")
                source = SOURCE_IMPACT
        if ambiguous:
            return ImpactResolution(
                status="ambiguous",
                households=None,
                people=None,
                source=SOURCE_UNAVAILABLE,
                notes=tuple(ambiguous),
            )
        if hh_value is not None or people_value is not None:
            return ImpactResolution(
                status="available",
                households=hh_value,
                people=people_value,
                source=source,
                event_id=adopted_event,
                record_id=adopted_record,
            )

    share = float(scenario.affected_share)
    if share > 0 and kk is not None:
        return ImpactResolution(
            status="scenario",
            households=kk * share,
            people=(pop * share) if pop is not None else None,
            source=SOURCE_ASSUMED,
            notes=("scenario_share",),
        )
    return ImpactResolution(
        status="unavailable",
        households=None,
        people=None,
        source=SOURCE_UNAVAILABLE,
        notes=("impact_unavailable",),
    )


def _resolve_damage(
    adm4: str,
    *,
    verified: VerifiedDamageLedger | None,
    scenario: "Scenario",
    event_id: str | None,
    affected_households: float | None,
) -> tuple[float | None, str, dict[str, Any]]:
    """The damaged-building input for the model, with its provenance.

    Only an independently verified record or a declared rate can supply it.
    A CNN prediction never feeds the model as an input, and the household count
    is never read as a building count.
    """
    if verified is not None and adm4:
        block = verified.select(adm4, event_id=event_id)
        if block.get("status") == STATUS_AVAILABLE:
            return float(block["value"]), SOURCE_VERIFIED, block
        if block.get("status") == STATUS_AMBIGUOUS:
            return None, SOURCE_UNAVAILABLE, block

    rate = float(scenario.damage_per_affected_household)
    if rate > 0 and affected_households is not None:
        return affected_households * rate, SOURCE_ASSUMED, {"status": "scenario"}
    return None, SOURCE_UNAVAILABLE, {"status": "unavailable"}


def _input_ledger(
    record: Mapping[str, Any],
    scenario: "Scenario",
    *,
    impact: ImpactLedger | None = None,
    verified: VerifiedDamageLedger | None = None,
    event_id: str | None = None,
) -> tuple[dict[str, Any] | None, str, list[str], ImpactResolution, float | None]:
    """Derive the numeric inputs for one joined record.

    The six quantities stay distinct end to end:

    * ``total_households`` — the Dukcapil administrative count (unit ``kk``).
      A measured value, but it is only ever a *feature*, never an impact count.
    * ``affected_households`` / ``affected_people`` — disaster impact. Taken from
      an adopted impact record, or from a declared ``scenario.affected_share``
      when no record exists. Never the administrative total.
    * ``damage_count`` — damaged buildings, from an independently verified
      record or from the declared per-household rate. Never the household count.
    * ``total_population`` — the WorldPop estimate (unit ``people``).

    Predicted CNN damage is *not* an input here: it is a model-derived output
    recorded alongside the result, never fed back into the model.

    Returns ``(inputs, status, notes, impact, damage_count)``. ``inputs is
    None`` means the record is incomplete: the caller emits null items, never a
    zero. ``impact`` and the damage figure are returned either way so the row
    can report what was found.
    """
    notes: list[str] = []
    kk = _number(record.get("households_value"))
    pop = _number(record.get("population_value"))

    if kk is None:
        notes.append("households_missing")
    elif kk <= 0:
        notes.append("households_not_positive")
    elif str(record.get("households_unit", "")).strip().lower() != "kk":
        notes.append("households_unit_not_kk")

    if pop is None:
        notes.append("population_missing")
    elif pop <= 0:
        notes.append("population_not_positive")
    elif str(record.get("population_unit", "")).strip().lower() != "people":
        notes.append("population_unit_not_people")

    resolution = _resolve_impact(
        str(record.get("admin_code", "")),
        ledger=impact,
        scenario=scenario,
        event_id=event_id,
        kk=kk,
        pop=pop,
    )

    if notes:
        return None, "incomplete:" + "+".join(notes), notes, resolution, None

    if resolution.status == "ambiguous":
        return None, "incomplete:impact_ambiguous", ["impact_ambiguous"], resolution, None
    if resolution.households is None:
        # No impact source: the administrative count is NOT an impact count.
        return None, "incomplete:impact_unavailable", ["impact_unavailable"], resolution, None
    if resolution.households <= 0:
        return None, "incomplete:impact_not_positive", ["impact_not_positive"], resolution, None

    damage, damage_source, _block = _resolve_damage(
        str(record.get("admin_code", "")),
        verified=verified,
        scenario=scenario,
        event_id=event_id,
        affected_households=resolution.households,
    )
    if damage is None:
        # Damaged buildings are not derivable from the household count; without a
        # verified record or a declared rate the input is unavailable.
        return None, "incomplete:damage_unavailable", ["damage_unavailable"], resolution, None

    resolution = replace(resolution, damage_source=damage_source)
    return (
        {
            "total_households": kk,
            "affected_households": resolution.households,
            "affected_people": resolution.people,
            "damage_count": damage,
            "total_population": pop,
        },
        "complete",
        notes,
        resolution,
        damage,
    )


def _predicted_block(
    adm4: str, predicted: SpatialAggregate | None
) -> dict[str, Any] | None:
    """The prediction block for one village, or ``None`` when none was counted."""
    if predicted is None:
        return None
    return predicted.villages.get(adm4)


def build_features(
    store: IntegrationStore,
    *,
    registry: Any = None,
    scenario: Scenario | None = None,
    population_year: str | None = None,
    households_period: str | None = None,
    region_prefixes: Sequence[str] | None = None,
    include_incomplete: bool = True,
    impact: ImpactLedger | None = None,
    verified_damage: VerifiedDamageLedger | None = None,
    predicted_damage: SpatialAggregate | Iterable[Mapping[str, Any]] | None = None,
    event_id: str | None = None,
) -> CalculationResult:
    """Calculate all 17 items for every eligible ADM4 code in the store.

    A village is eligible when the join resolved a household count **and** a
    population value for its exact code. Eligibility is decided by data, not by
    a list, so the run grows with coverage.

    Phase 2P evidence (all optional, all provenance-gated at their own layer):

    * ``impact`` — adopted per-village impact records. They take precedence over
      a declared scenario share; ambiguity is reported, never resolved.
    * ``verified_damage`` — independently verified damaged buildings. They are
      the only non-scenario source for the model's ``damage_count`` input.
    * ``predicted_damage`` — CNN prediction points, either pre-aggregated or as
      raw features. They are *outputs* recorded per row; they never feed the
      model.
    """
    scenario = scenario or Scenario()
    scenario.validate()

    from services import itemized_logistics
    from services.itemized_logistics import TARGET_COLUMNS

    label_source = "model" if itemized_logistics.model_loaded() else "fallback"

    joined = build_integrated(
        store,
        registry,
        population_year=population_year,
        households_period=households_period,
    )

    records = [
        record
        for record in joined.records
        if str(record.get("granularity", "")) == ADM4 and _region_match(str(record.get("admin_code", "")), region_prefixes)
    ]

    if predicted_damage is not None and not isinstance(predicted_damage, SpatialAggregate):
        predicted_damage = aggregate_predicted_points(
            predicted_damage, registry if registry is not None else store.registry
        )

    pending: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    skipped = {
        "incomplete": 0,
        "missing_households": 0,
        "missing_population": 0,
        "impact_unavailable": 0,
        "impact_ambiguous": 0,
        "damage_unavailable": 0,
    }

    for record in records:
        adm4 = str(record.get("admin_code", ""))
        inputs, status, notes, resolution, _damage_value = _input_ledger(
            record,
            scenario,
            impact=impact,
            verified=verified_damage,
            event_id=event_id,
        )
        row: dict[str, Any] = {
            "admin_code": record.get("admin_code", ""),
            "granularity": record.get("granularity", ""),
            "desa": record.get("desa", ""),
            "kecamatan": record.get("kecamatan", ""),
            "kabupaten": record.get("kabupaten", ""),
            "provinsi": record.get("provinsi", ""),
            "input_status": status,
            "calculation_status": "not_calculated",
            "label_source": "",
            "scenario_id": scenario.scenario_id,
            "calculator_version": CALCULATOR_VERSION,
            "model_id": itemized_logistics.MODEL_ID,
            "population_year": record.get("population_year", ""),
            "households_period": record.get("households_period", ""),
            "households_semester": record.get("households_semester", ""),
            "population_value": record.get("population_value", ""),
            "population_unit": "people",
            "population_source": record.get("population_source", ""),
            "households_value": record.get("households_value", ""),
            "households_unit": "kk",
            "households_source": record.get("households_source", ""),
            # Phase 2O: three separate impact columns, each with its own
            # provenance. Empty means "no value", never zero.
            "affected_households_value": "",
            "affected_households_unit": "kk",
            "affected_households_source": SOURCE_UNAVAILABLE,
            "damage_count_value": "",
            "damage_count_unit": "buildings",
            "damage_count_source": SOURCE_UNAVAILABLE,
            # Phase 2P: impact status + provenance, carried even on an
            # incomplete row so a reader can see what evidence was found.
            "impact_status": resolution.status,
            "impact_event_id": resolution.event_id,
            "impact_record_id": resolution.record_id,
            "affected_population_value": "",
            "affected_population_unit": "people",
            "affected_population_source": SOURCE_UNAVAILABLE,
            # Phase 2P: a model-derived point count first; a verified count only
            # when an independent record exists. They never share a column.
            "predicted_damage_count_value": "",
            "predicted_damage_count_unit": PREDICTED_UNIT,
            "predicted_damage_count_source": SOURCE_UNAVAILABLE,
            "predicted_damage_measure": PREDICTED_MEASURE,
            "verified_damage_count_value": "",
            "verified_damage_count_unit": "buildings",
            "verified_damage_count_source": SOURCE_UNAVAILABLE,
        }
        _apply_evidence_columns(
            row, adm4, resolution, predicted_damage, verified_damage, event_id
        )
        for column in item_columns():
            row[column] = None
        if inputs is None:
            skipped["incomplete"] += 1
            if "households_missing" in notes or "households_not_positive" in notes or "households_unit_not_kk" in notes:
                skipped["missing_households"] += 1
            if "population_missing" in notes or "population_not_positive" in notes or "population_unit_not_people" in notes:
                skipped["missing_population"] += 1
            if "impact_unavailable" in notes or "impact_not_positive" in notes:
                skipped["impact_unavailable"] += 1
            if "impact_ambiguous" in notes:
                skipped["impact_ambiguous"] += 1
            if "damage_unavailable" in notes:
                skipped["damage_unavailable"] += 1
            if include_incomplete:
                rows.append(row)
            continue
        row["affected_households_value"] = inputs["affected_households"]
        row["affected_households_source"] = resolution.source
        row["damage_count_value"] = inputs["damage_count"]
        row["damage_count_source"] = resolution.damage_source
        pending.append({"row": row, "inputs": inputs})

    for start in range(0, len(pending), DEFAULT_BATCH_SIZE):
        chunk = pending[start : start + DEFAULT_BATCH_SIZE]
        batch_records = [
            {
                "damage_count": item["inputs"]["damage_count"],
                "affected_kk": item["inputs"]["affected_households"],
                "total_population": item["inputs"]["total_population"],
                "disaster_type": scenario.disaster_type,
                "severity_level": scenario.severity_level,
                "emergency_duration": scenario.emergency_duration,
                "vulnerability_idx": scenario.vulnerability_idx,
            }
            for item in chunk
        ]
        predictions = itemized_logistics.predict_itemized_logistics_batch(batch_records)
        for item, prediction in zip(chunk, predictions):
            row = item["row"]
            for name in TARGET_COLUMNS:
                value = prediction.get(name)
                if value is None or float(value) < 0:
                    raise CalculationError(
                        f"calculator returned no usable value for {row['admin_code']} / {name}"
                    )
                row[f"need_{name}"] = float(value)
            row["calculation_status"] = "calculated"
            row["label_source"] = label_source
            rows.append(row)

    rows.sort(key=lambda row: str(row.get("admin_code", "")))
    report = {
        "calculator_version": CALCULATOR_VERSION,
        "model_id": itemized_logistics.MODEL_ID,
        "label_source": label_source,
        "scenario": scenario.as_dict(),
        "selected_event": event_id or "",
        "item_count": len(TARGET_COLUMNS),
        "item_units": item_units(),
        "adm4_joined": len(joined.records),
        "adm4_selected": len(records),
        "region_prefixes": list(region_prefixes or []),
        "rows": len(rows),
        "calculated": len(pending),
        "incomplete": skipped["incomplete"],
        "missing_households": skipped["missing_households"],
        "missing_population": skipped["missing_population"],
        "impact_unavailable": skipped["impact_unavailable"],
        "impact_ambiguous": skipped["impact_ambiguous"],
        "damage_unavailable": skipped["damage_unavailable"],
        "selected_periods": joined.report.get("selected_periods", {}),
        "store_sources": joined.report.get("sources", {}),
        "feature_table_sha256": _fingerprint(rows),
        # Phase 2O: the split input contract, so a sidecar reader can tell which
        # column is an administrative total, an impact assumption or a scenario
        # field, and in what unit.
        "input_columns": list(INPUT_COLUMNS),
        "input_units": INPUT_UNITS,
        "source_labels": {
            "measured": SOURCE_MEASURED,
            "impact": SOURCE_IMPACT,
            "assumed": SOURCE_ASSUMED,
            "predicted": SOURCE_PREDICTED,
            "verified": SOURCE_VERIFIED,
            "unavailable": SOURCE_UNAVAILABLE,
        },
        # Phase 2P: what evidence was supplied, and what the prediction aggregate
        # dropped. Reported even when empty so a reader can tell "none counted"
        # from "not supplied".
        "evidence": {
            "impact_rows": len(impact.rows) if impact is not None else 0,
            "verified_damage_rows": (
                len(verified_damage.rows) if verified_damage is not None else 0
            ),
            "predicted_damage": (
                predicted_damage.as_report() if predicted_damage is not None else None
            ),
        },
        "generated_at": iso_now(),
    }
    return CalculationResult(rows=rows, report=report)


def _apply_evidence_columns(
    row: dict[str, Any],
    adm4: str,
    resolution: ImpactResolution,
    predicted: SpatialAggregate | None,
    verified: VerifiedDamageLedger | None,
    event_id: str | None,
) -> None:
    """Write the Phase 2P evidence columns for one row (empty = no value)."""
    if resolution.people is not None:
        row["affected_population_value"] = resolution.people
        row["affected_population_source"] = resolution.source

    verified_block = (
        verified.select(adm4, event_id=event_id) if verified is not None and adm4 else None
    )
    if verified_block is not None and verified_block.get("status") == STATUS_AVAILABLE:
        row["verified_damage_count_value"] = verified_block["value"]
        row["verified_damage_count_source"] = SOURCE_VERIFIED

    block = _predicted_block(adm4, predicted)
    if block is not None:
        row["predicted_damage_count_value"] = block["prediction_points"]
        row["predicted_damage_count_source"] = SOURCE_PREDICTED
        row["predicted_damage_measure"] = block["measure"]
        row["predicted_damage_count_unit"] = block["unit"]


def export_features(
    store: IntegrationStore,
    destination: Any,
    *,
    registry: Any = None,
    scenario: Scenario | None = None,
    population_year: str | None = None,
    households_period: str | None = None,
    region_prefixes: Sequence[str] | None = None,
    include_incomplete: bool = True,
    impact: ImpactLedger | None = None,
    verified_damage: VerifiedDamageLedger | None = None,
    predicted_damage: SpatialAggregate | Iterable[Mapping[str, Any]] | None = None,
    event_id: str | None = None,
) -> dict[str, Any]:
    """Write the calculated feature table as CSV + reproducible sidecar."""
    result = build_features(
        store,
        registry=registry,
        scenario=scenario,
        population_year=population_year,
        households_period=households_period,
        region_prefixes=region_prefixes,
        include_incomplete=include_incomplete,
        impact=impact,
        verified_damage=verified_damage,
        predicted_damage=predicted_damage,
        event_id=event_id,
    )
    if not result.rows:
        raise CalculationError(
            "no ADM4 record could be calculated; publish households and population first"
        )
    dest = Path(destination)
    columns = list(FEATURE_COLUMNS)
    text = _write_csv(result.rows, columns)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8", newline="")

    stamp = {
        "view": "calculated_features",
        "csv": dest.name,
        "rows": len(result.rows),
        "columns": columns,
        "feature_columns": list(IDENTITY_COLUMNS) + list(STATUS_COLUMNS),
        "item_columns": list(item_columns()),
        "item_units": result.report["item_units"],
        "csv_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "feature_table_sha256": result.report["feature_table_sha256"],
        "exported_at": iso_now(),
        **{key: result.report[key] for key in (
            "calculator_version",
            "model_id",
            "label_source",
            "scenario",
            "input_columns",
            "input_units",
            "source_labels",
            "item_count",
            "adm4_joined",
            "adm4_selected",
            "region_prefixes",
            "calculated",
            "incomplete",
            "missing_households",
            "missing_population",
            "impact_unavailable",
            "impact_ambiguous",
            "damage_unavailable",
            "selected_event",
            "evidence",
            "selected_periods",
            "store_sources",
        )},
    }
    dest.with_suffix(dest.suffix + ".meta.json").write_text(
        json.dumps(stamp, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return stamp


def describe(store: IntegrationStore) -> dict[str, Any]:
    """Read-only eligibility summary used by the CLI and the scheduler."""
    joined = build_integrated(store, store.registry)
    scenario = Scenario()
    complete = 0
    for record in joined.records:
        inputs, _status, _notes, _impact, _damage = _input_ledger(record, scenario)
        if inputs is not None:
            complete += 1
    return {
        "calculator_version": CALCULATOR_VERSION,
        "adm4_joined": len(joined.records),
        "eligible": complete,
        "incomplete": len(joined.records) - complete,
        "impact_available": bool(scenario.affected_share > 0),
        "damage_available": bool(scenario.damage_per_affected_household > 0),
        "item_count": len(item_columns()),
        "store_sources": joined.report.get("sources", {}),
    }
