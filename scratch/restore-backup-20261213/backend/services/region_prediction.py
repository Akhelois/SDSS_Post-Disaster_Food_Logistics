"""Per-village, per-commodity prediction for the Detail Alokasi view.

The production regressor (``model/model_logistics.h5``, 7 inputs x 17 fixed
outputs) cannot express a dynamic commodity catalog: its output order is
:data:`services.itemized_logistics.CALC_ITEMS` and nothing else. This module
therefore makes the model's *capability* explicit instead of pretending the
17-way head speaks SADD item labels, and returns a prediction only where the
capability is real.

Three capability checks, all data-driven:

* the village's measured inputs must lie inside the envelope the artifact was
  trained on (:data:`SUPPORT`, read from the trainer and cross-checked against
  the ``normalization`` layer). A 765-household village is answered by no
  training row, and the dense head there bends downwards, so it is refused with
  the offending field, its value and the trained range (see
  :func:`input_support`);
* the SADD ``category_code`` must resolve to a ``CALC_ITEMS`` column through the
  item name alone (``Beras (Kg)`` -> ``beras_kg``); and
* the SADD item unit must match that column's unit, so a ``kg`` prediction is
  never attached to a ``Kkal`` row.

Anything else is reported as ``prediction_unavailable`` with a reason. A
village without the model inputs (affected households, population) is likewise
unavailable — never borrowed from a neighbour, never guessed from a damage
count.

**Horizon conversion.** The model emits an event-total quantity over
``emergency_duration`` days. A SADD row with a day horizon (``need_7d``) is
converted with the one rule the producer's own data demonstrates
(``need_7d = 7 x need_1d``): ``qty * horizon_days / emergency_duration``. The
rule name is written on every record so a reader can replay it.

Callers must keep three categories apart: this module emits **predictions**
only. It never copies a SADD estimate or a Data Real entry into
``predicted_quantity``.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from . import itemized_logistics

#: Artifact the inference path actually loads. ``model_logistics.h5`` is the
#: live regressor; ``itemized_logistics.H5_MODEL_PATH`` names a deployment file
#: that Phase 2a records as absent, so it is deliberately not the source here.
ARTIFACT = os.path.join(itemized_logistics.MODEL_DIR, "model_logistics.h5")

UNAVAILABLE = "prediction_unavailable"
AVAILABLE = "available"

#: Training envelope declared by ``model/train_logistics_model.ipynb`` (the
#: generator cell: ``damage_count = randint(1, 200)``, ``affected_kk =
#: max(1, round(damage_count * U(0.9, 1.2)))``, ``total_population =
#: affected_kk * randint(3, 6)``, ``severity_level = randint(1, 5)``,
#: ``emergency_duration = choice([3, 7, 10, 14])``, ``vulnerability_idx =
#: U(0.1, 1.0)``). The generated rows are not in the repository, so the bounds
#: come from the trainer and are cross-checked against the artifact's own
#: ``normalization`` layer: damage mean/var 99.8/3292, affected 104.8/3729,
#: population 419.7/69865, severity 3.01/2.00, duration 8.51/16.32 (= the
#: variance of 3/7/10/14 exactly), vulnerability 0.55/0.067 — every one
#: matches the generator above, so the declared generator is the real one.
#:
#: Nothing outside these ranges is modelled: the dense head is linear past its
#: support and turns *downwards* (765 households emits 127.6 kg/7d against a
#: linear expectation of ~3825 kg), so such an input is reported unavailable
#: instead of being served as a number.
SUPPORT: Mapping[str, tuple[float, float]] = {
    "damage_count": (1.0, 240.0),
    "affected_kk": (1.0, 240.0),
    "total_population": (3.0, 1200.0),
    "severity_level": (1.0, 5.0),
    "emergency_duration": (3.0, 14.0),
    "vulnerability_idx": (0.1, 1.0),
}


def input_support(inputs: "Inputs") -> dict[str, Any]:
    """The support verdict for these inputs, as data a caller can echo.

    ``ok`` is true when every numeric input lies inside :data:`SUPPORT`;
    otherwise ``violations`` names each offending field with its value and the
    trained range it broke. Exposed as data so a reader sees *why* a prediction
    was withheld rather than an opaque refusal.
    """
    values = inputs.as_dict()
    violations: list[dict[str, Any]] = []
    for name, (low, high) in SUPPORT.items():
        value = float(values[name])
        if low <= value <= high:
            continue
        violations.append(
            {
                "field": name,
                "value": value,
                "trained_low": low,
                "trained_high": high,
            }
        )
    return {"ok": not violations, "violations": violations}


def outside_support(inputs: "Inputs") -> list[str]:
    """The model inputs this village has that the artifact was never trained on.

    Empty when every numeric input sits inside :data:`SUPPORT`. A reason is a
    complete sentence naming the field, the value and the trained range, so a
    reader can see why a prediction was withheld.
    """
    values = inputs.as_dict()
    reasons: list[str] = []
    for name, (low, high) in SUPPORT.items():
        value = float(values[name])
        if low <= value <= high:
            continue
        trained = f"{low:g}" if low == high else f"{low:g}..{high:g}"
        reasons.append(
            f"{name}={value:g} is outside the model's training range {trained}"
        )
    return reasons

#: Name of the only horizon conversion this module applies. Linear in days,
#: anchored on the model's own ``emergency_duration``; recorded on each record.
CONVERSION_RULE = "linear_daily"


def model_registry_dir(store_root: Any = None) -> Path:
    """The Dynamic DNN registry of the store being served.

    Defaults to the backend's own store only when no root is supplied, so a
    caller serving a different store (a test, a second deployment) never reads
    the production registry behind its back.
    """
    root = Path(store_root) if store_root is not None else Path(__file__).resolve().parent.parent / "integration_store"
    return root / "model_registry"

DISASTER_CODES: dict[str, int] = {
    "banjir": 0,
    "gempa bumi": 1,
    "gempa": 1,
    "tanah longsor": 2,
    "longsor": 2,
    "angin kencang": 3,
    "tsunami": 4,
    "kebakaran": 5,
    "kebakaran hutan": 5,
}

#: Default declared scenario when the caller supplies no disaster context. The
#: values are the calculator's own defaults (``integration.calculator.Scenario``)
#: and are echoed on every prediction so the assumption stays visible.
DEFAULT_SCENARIO: Mapping[str, Any] = {
    "disaster_type": "banjir",
    "severity_level": 3.0,
    "emergency_duration": 10.0,
    "vulnerability_idx": 0.5,
}


class PredictionUnavailable(RuntimeError):
    """A prediction was requested for a region/item the model cannot serve."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Inputs:
    """Measured model inputs for one village, each traceable to a source."""

    affected_households: float
    total_population: float
    damage_count: float
    disaster_type: str
    severity_level: float
    emergency_duration: float
    vulnerability_idx: float
    provenance: Mapping[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "damage_count": self.damage_count,
            "affected_kk": self.affected_households,
            "total_population": self.total_population,
            "disaster_type": self.disaster_type,
            "severity_level": self.severity_level,
            "emergency_duration": self.emergency_duration,
            "vulnerability_idx": self.vulnerability_idx,
        }


# ---------------------------------------------------------------------------
# identity / capability
# ---------------------------------------------------------------------------
def admin_code(value: Any) -> str:
    """The ``ID``-prefixed ADM4 form; anything else is returned unchanged."""
    code = "" if value is None else str(value).strip().upper()
    if code.startswith("ID"):
        return code
    if code.isdigit() and len(code) == 10:
        return "ID" + code
    return code


def item_code_from_label(label: Any) -> str:
    """The SADD item slug for a label, the same rule the importer applies."""
    from integration.inalogpal_sadd.export import category_code

    return category_code(label)


_model_cache: Any = None


def _load() -> Any:
    """The ``model_logistics.h5`` regressor, or ``None`` when it cannot load."""
    global _model_cache
    if _model_cache is None and os.path.exists(ARTIFACT):
        try:
            from tensorflow import keras

            _model_cache = keras.models.load_model(ARTIFACT, compile=False)
        except Exception:
            _model_cache = None
    return _model_cache


def reload() -> None:
    """Drop the cached model (tests swap artefact paths through :func:`predict`)."""
    global _model_cache
    _model_cache = None


def _infer(inputs: Inputs) -> dict[str, float]:
    """One model evaluation for a village, keyed by ``CALC_ITEMS`` column."""
    model = _load()
    if model is None:
        raise PredictionUnavailable("model artefact not loaded")
    import numpy as np

    encoded = DISASTER_CODES.get(str(inputs.disaster_type).strip().lower(), 0)
    row = np.array(
        [[
            inputs.damage_count,
            inputs.affected_households,
            inputs.total_population,
            encoded,
            inputs.severity_level,
            inputs.emergency_duration,
            inputs.vulnerability_idx,
        ]],
        dtype=np.float32,
    )
    output = model.predict(row, verbose=0)[0]
    columns = list(itemized_logistics.TARGET_COLUMNS)[: len(output)]
    return {name: float(value) for name, value in zip(columns, output)}


def model_capability() -> dict[str, Any]:
    """What the loaded artifact can emit, read from its own output shape."""
    model = _load()
    present = os.path.exists(ARTIFACT)
    if model is None:
        return {
            "artifact": ARTIFACT,
            "artifact_present": present,
            "loaded": False,
            "model_id": itemized_logistics.MODEL_ID,
            "input_dim": None,
            "output_item_codes": [],
            "reason": "model artefact not loaded",
        }
    shape = getattr(model, "output_shape", None)
    width = shape[-1] if isinstance(shape, tuple) and shape else None
    codes = list(itemized_logistics.TARGET_COLUMNS)[:width] if width else []
    return {
        "artifact": ARTIFACT,
        "artifact_present": True,
        "loaded": True,
        "model_id": itemized_logistics.MODEL_ID,
        "input_dim": 7,
        "output_item_codes": codes,
        "reason": "",
    }


def capability_for(item_code: str, unit: str | None, *, columns: Sequence[str] | None = None) -> tuple[bool, str]:
    """Whether the loaded regressor can emit this SADD item, in this unit.

    ``columns`` lets a caller that already evaluated the model reuse its output
    shape; otherwise the artefact is consulted (and loaded, if needed).
    """
    if columns is None:
        cap = model_capability()
        if not cap["loaded"]:
            return False, cap["reason"] or "model unavailable"
        columns = cap["output_item_codes"]
    if item_code not in columns:
        return False, (
            "model output has no column for this item; the 17-way head predates "
            "the SADD catalog entry"
        )
    expected = itemized_logistics.CALC_ITEM_UNITS.get(item_code, "")
    if unit and expected and str(unit).strip().lower() != expected.lower():
        return False, f"unit {unit!r} does not match model column unit {expected!r}"
    return True, ""


# ---------------------------------------------------------------------------
# inputs
# ---------------------------------------------------------------------------
def _positive(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number <= 0:  # NaN or non-positive
        return None
    return number


def build_inputs(
    *,
    affected_households: Any,
    total_population: Any,
    damage_count: Any,
    disaster_type: Any = None,
    scenario: Mapping[str, Any] | None = None,
    provenance: Mapping[str, str] | None = None,
) -> tuple[Inputs | None, str]:
    """Assemble model inputs from *measured* values, or explain the gap.

    ``affected_households``, ``total_population`` and ``damage_count`` must each
    be a positive measured figure. None is ever derived from another, from a
    neighbouring village, or defaulted: a missing damaged-building count is an
    unavailable prediction (Phase 2AA), not a fabricated ``0.0`` that the model
    would read as "one household, one building". ``provenance`` names where each
    of the three came from so the row can be traced to its source.
    """
    households = _positive(affected_households)
    if households is None:
        return None, "affected households not published for this village"
    population = _positive(total_population)
    if population is None:
        return None, "population not published for this village"
    damage = _positive(damage_count)
    if damage is None:
        return None, "damaged-building count not published for this village"

    scen = dict(DEFAULT_SCENARIO)
    if scenario:
        scen.update({k: v for k, v in scenario.items() if v is not None})
    declared_disaster = str(disaster_type or scen.get("disaster_type") or "").strip()

    return (
        Inputs(
            affected_households=households,
            total_population=population,
            damage_count=damage,
            disaster_type=declared_disaster or str(DEFAULT_SCENARIO["disaster_type"]),
            severity_level=float(scen["severity_level"]),
            emergency_duration=float(scen["emergency_duration"]),
            vulnerability_idx=float(scen["vulnerability_idx"]),
            provenance=dict(provenance or {}),
        ),
        "",
    )


# ---------------------------------------------------------------------------
# prediction
# ---------------------------------------------------------------------------
def _timestamp() -> str:
    from integration.paths import iso_now

    return iso_now()


def _short_hash(inputs: Inputs) -> str:
    values = inputs.as_dict()
    payload = "|".join(
        f"{key}={values[key]!r}"
        for key in ("damage_count", "affected_kk", "total_population", "disaster_type")
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:10]


def _horizon_days(record: Mapping[str, Any]) -> int | None:
    raw = record.get("horizon_days")
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _convert(quantity: float, record: Mapping[str, Any], inputs: Inputs) -> tuple[float, str]:
    """Event-total quantity -> the SADD row's own horizon."""
    days = _horizon_days(record)
    if days is None:
        return quantity, ""
    duration = inputs.emergency_duration
    if duration is None or duration <= 0:
        return quantity, ""
    # ``need_event`` is the model's native horizon: no conversion, no label.
    if record.get("horizon") == "need_event":
        return quantity, ""
    return quantity * days / duration, CONVERSION_RULE


def _record(
    *,
    code: str,
    source_record: Mapping[str, Any],
    quantity: float | None,
    conversion: str,
    inputs: Inputs | None,
    provenance: Mapping[str, Any],
    reason: str,
) -> dict[str, Any]:
    model_id = itemized_logistics.MODEL_ID
    scenario = (
        {
            "severity_level": inputs.severity_level,
            "emergency_duration_days": inputs.emergency_duration,
            "vulnerability_idx": inputs.vulnerability_idx,
            "disaster_type": inputs.disaster_type,
        }
        if inputs is not None
        else {}
    )
    return {
        "admin_code": code,
        "item_code": source_record.get("category_code", ""),
        "item_name": source_record.get("item_label", ""),
        "recipient_group": source_record.get("subgroup_label", ""),
        "subgroup_code": source_record.get("subgroup_code", ""),
        "unit": source_record.get("item_unit") or source_record.get("calc_unit") or "",
        "horizon": source_record.get("horizon", ""),
        "predicted_quantity": quantity,
        "status": AVAILABLE if quantity is not None else UNAVAILABLE,
        "reason": reason,
        "conversion_rule": conversion,
        "model_id": model_id,
        "model_version": f"{model_id}/{_short_hash(inputs)}" if inputs else model_id,
        "prediction_timestamp": _timestamp(),
        "scenario": scenario,
        "inputs": inputs.as_dict() if inputs is not None else {},
        "source_data_provenance": dict(provenance),
        "category": "model_prediction",
    }


def predict_region_items(
    admin_code_value: Any,
    records: Sequence[Mapping[str, Any]],
    *,
    inputs: Inputs | None,
    provenance: Mapping[str, Any] | None = None,
    reason: str = "",
    dynamic_features: Mapping[str, float] | None = None,
    store_root: Any = None,
) -> list[dict[str, Any]]:
    """One prediction per (item, subgroup, horizon) row published for a village.

    ``records`` are :func:`integration.needs_view.item_record` rows for exactly
    this village. Each distinct item/subgroup/horizon receives either a
    prediction from the model or an explicit ``prediction_unavailable`` entry.
    No row is emitted for an item the village did not publish, and no row copies
    a SADD value.
    """
    code = admin_code(admin_code_value)
    prov = dict(provenance or {})
    reg_dir = model_registry_dir(store_root)
    from integration.dynamic_dnn.model_registry import DynamicModelRegistry
    from integration.dynamic_dnn.pipeline import infer_dynamic_batch
    from integration.dynamic_dnn.target_registry import TargetRegistry, build_target_id

    mreg = DynamicModelRegistry(reg_dir)
    active_rec = mreg.active_record()

    if (
        active_rec is not None
        and active_rec.promoted
        and dynamic_features is not None
        and inputs is not None
        and not outside_support(inputs)
        and model_capability().get("loaded")
    ):
        feat_vec = [
            float(dynamic_features.get("population") or 0.0),
            float(dynamic_features.get("households") or 0.0),
            float(dynamic_features.get("affected_kk") or 0.0),
            float(dynamic_features.get("damage_count") or 0.0),
        ]
        row_tids = []
        for record in records:
            cat = str(record.get("category_code", "") or "")
            sub = str(record.get("subgroup_code", "") or "")
            sec = str(record.get("section", "") or "")
            hor = str(record.get("horizon", "") or "")
            unit = str(record.get("calc_unit") or record.get("item_unit") or record.get("unit") or "")
            row_tids.append(build_target_id(cat, sub, sec, hor, unit))
        if all(mreg.supports_target(tid) for tid in row_tids):
            try:
                batch_preds = infer_dynamic_batch(reg_dir.parent, row_tids, feat_vec)
                dyn_out: list[dict[str, Any]] = []
                for record, tid in zip(records, row_tids):
                    qty = batch_preds.get(tid)
                    if qty is not None:
                        import math
                        raw_qty = max(0.0, float(qty))
                        ceil_qty = int(math.ceil(raw_qty)) if raw_qty > 0.0 else 0
                        rec = _record(
                            code=code,
                            source_record=record,
                            quantity=ceil_qty,
                            conversion="multi_output_regression",
                            inputs=None,
                            provenance=prov,
                            reason="",
                        )
                        rec["raw_predicted_quantity"] = round(raw_qty, 4)
                        rec["model_id"] = "DNN Multi-Output Regression"
                        rec["model_version"] = active_rec.version
                        rec["model_artifact"] = active_rec.artifact_path
                        rec["target_id"] = tid
                        rec["prediction_category"] = "prediction_available"
                        dyn_out.append(rec)
                if len(dyn_out) == len(records):
                    return dyn_out
            except Exception as exc:
                err_out: list[dict[str, Any]] = []
                for record in records:
                    rec = _record(
                        code=code,
                        source_record=record,
                        quantity=None,
                        conversion="",
                        inputs=None,
                        provenance=prov,
                        reason=f"Inference gagal: {exc}",
                    )
                    rec["prediction_category"] = "inference_failed"
                    err_out.append(rec)
                return err_out

    if inputs is None:
        from integration.dynamic_dnn.model_registry import DynamicModelRegistry
        from integration.dynamic_dnn.target_registry import TargetRegistry, build_target_id

        treg = TargetRegistry(reg_dir / "target_registry.json")
        mreg = DynamicModelRegistry(reg_dir)

        out_rows = []
        for record in records:
            cat = str(record.get("category_code", "") or "")
            sub = str(record.get("subgroup_code", "") or "")
            sec = str(record.get("section", "") or "")
            hor = str(record.get("horizon", "") or "")
            unit = str(record.get("calc_unit") or record.get("item_unit") or record.get("unit") or "")
            tid = build_target_id(cat, sub, sec, hor, unit)
            supported, _ = capability_for(cat, unit)
            if mreg.supports_target(tid) or supported:
                row_reason = reason or "Input belum tersedia: KK terdampak / kerusakan bangunan belum tersedia"
                pred_cat = "input_belum_tersedia"
            else:
                entry = treg.get(tid)
                if entry and entry.status == "trained":
                    row_reason = entry.reason or "Menunggu validasi model"
                    pred_cat = "menunggu_validasi_model"
                elif entry:
                    row_reason = entry.reason or "Menunggu data pelatihan"
                    pred_cat = "menunggu_data_pelatihan"
                else:
                    row_reason = "Menunggu data pelatihan dan pendaftaran target SADD"
                    pred_cat = "menunggu_data_pelatihan"
            rec = _record(
                code=code,
                source_record=record,
                quantity=None,
                conversion="",
                inputs=None,
                provenance=prov,
                reason=row_reason,
            )
            rec["prediction_category"] = pred_cat
            out_rows.append(rec)
        return out_rows

    # The SADD rows for a village repeat the same (item, subgroup, horizon) for
    # both sections. Predict once per distinct identity so estimasi and bencana
    # rows cannot diverge into different predictions for the same requirement.
    distinct: list[Mapping[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for record in records:
        key = (
            record.get("category_code", ""),
            record.get("subgroup_code", ""),
            record.get("horizon", ""),
        )
        if key in seen:
            continue
        seen.add(key)
        distinct.append(record)

    outside = outside_support(inputs)
    if outside:
        # The artifact would still answer here, with a number the trainer never
        # demonstrated. Refuse once for the whole village so every row carries
        # the same explicit reason instead of a fabricated-looking quantity.
        reason = "; ".join(outside)
        return [
            _record(
                code=code,
                source_record=record,
                quantity=None,
                conversion="",
                inputs=inputs,
                provenance=prov,
                reason=reason,
            )
            for record in records
        ]

    # Evaluate the model once for the village.
    try:
        model_result = _infer(inputs)
        failure = ""
    except PredictionUnavailable as exc:
        model_result = {}
        failure = exc.reason
    except Exception as exc:  # a raised inference is not a prediction
        model_result = {}
        failure = f"model inference failed: {exc}"

    # The columns the artefact emits; empty when it could not be loaded.
    columns = tuple(model_capability()["output_item_codes"])

    predictions: list[dict[str, Any]] = []
    for record in distinct:
        item_code = record.get("category_code", "")
        unit = record.get("item_unit") or record.get("calc_unit") or ""
        if failure:
            supported, why = False, failure
        else:
            supported, why = capability_for(item_code, unit, columns=columns)
        quantity = None
        conversion = ""
        if supported:
            raw = model_result.get(item_code)
            if raw is None:
                supported, why = False, "model produced no value for this column"
            else:
                quantity, conversion = _convert(float(raw), record, inputs)
        predictions.append(
            _record(
                code=code,
                source_record=record,
                quantity=quantity,
                conversion=conversion,
                inputs=inputs,
                provenance=prov,
                reason="" if supported else why,
            )
        )
    return predictions
