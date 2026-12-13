"""The Detail Alokasi payload: one village's SADD items, kept in three colours.

Every record in this view belongs to exactly one of three categories, and the
three are never summed, merged or substituted for one another:

``estimasi``
    SADD's computed need (``measure_kind='calculator_estimate'``). Published
    numbers, returned unchanged — including a published ``0``.

``data_real``
    SADD's operator-entered Data Real row (``measure_kind='reported_need'``).
    An entry, not stock and not a delivery. A published ``0`` stays ``0``; an
    absent value stays ``null`` with ``status='unavailable'``.

``prediction``
    The SDSS model's output for the same (item, recipient group, horizon).
    Produced by :mod:`services.region_prediction` from *measured* model inputs;
    it is never a copy of either SADD number and its absence is an explicit
    ``prediction_unavailable`` with a reason.

Nothing is invented here: a village with no published rows returns
``status='no_records'`` and no items. A village is identified only by its
ADM4 code; names are decoration read from the registry.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

from . import region_prediction
from .region_prediction import Inputs

NEEDS = "fact_needs"
POPULATION = "fact_population"
HOUSEHOLDS = "fact_households"
IMPACT = "fact_impact"

ESTIMASI = "estimasi"
DATA_REAL = "data_real"
SUMMARY_CATEGORIES: tuple[str, ...] = (ESTIMASI, DATA_REAL)

CATEGORY_LABEL = {
    ESTIMASI: "Estimasi SADD",
    DATA_REAL: "Data Real SADD",
    "prediction": "Prediksi Model SDSS",
}

#: ``baseline`` unit token -> measure it names. SADD's baseline is the affected
#: *population* the operator entered ("baseline (penduduk)"), never a household
#: count; the token check keeps a mislabelled row from becoming an ``kk`` input.
BASELINE_MEASURES: dict[str, str] = {"jiwa": "people", "kk": "kk", "": "unknown"}

#: Measure a SADD ``baseline`` is procedurally declared to be, by column key.
#: ``estimasi`` carries the affected population that produced the estimate; no
#: published column states its unit, so a ``kk`` reading is never assumed.
ESTIMASI_BASELINE_MEASURE = "people"


#: The one population rule: when a code has several reference years, the most
#: recent published year is used and that year is written into provenance. Two
#: values in the *same* year are ambiguous and yield no population.
def population_for(store: Any, code: str) -> tuple[float | None, dict[str, Any]]:
    document = store.read_published(POPULATION)
    if not document:
        return None, {"status": "unavailable", "reason": "fact_population not published"}
    rows = [
        row
        for row in document.get("rows", [])
        if region_prediction.admin_code(row.get("admin_code")) == code
    ]
    if not rows:
        return None, {"status": "unavailable", "reason": "no population row for this ADM4"}
    by_year: dict[str, list[dict]] = {}
    for row in rows:
        by_year.setdefault(str(row.get("year", "")), []).append(row)
    latest_year = sorted(by_year)[-1]
    candidates = by_year[latest_year]
    values = {
        float(row["value"])
        for row in candidates
        if isinstance(row.get("value"), (int, float))
    }
    if len(values) != 1:
        return None, {
            "status": "ambiguous",
            "reason": f"{len(values)} distinct population values in year {latest_year}",
            "year": latest_year,
        }
    row = candidates[0]
    return values.pop(), {
        "status": "published",
        "year": latest_year,
        "release": row.get("release", ""),
        "source": row.get("source", ""),
        "unit": row.get("unit", ""),
        "retrieved_at_utc": row.get("retrieved_at_utc", ""),
        "derivation": row.get("derivation", ""),
        "population_status": row.get("population_status", ""),
    }


def region_index(store: Any) -> dict[str, list[dict[str, Any]]]:
    """The published SADD catalog grouped by ADM4, built once per document."""
    from integration import needs_view

    document = store.read_published(NEEDS)
    grouped = getattr(store, "_nv_region_index", None)
    if grouped is None or getattr(store, "_nv_region_doc", None) is not document:
        grouped = needs_view.index_by_region(document, registry=getattr(store, "registry", None))
        try:
            store._nv_region_index = grouped
            store._nv_region_doc = document
        except Exception:
            pass
    return grouped


def households_total(store: Any, code: str) -> tuple[float | None, dict[str, Any]]:
    """The Dukcapil administrative KK *total* for one village.

    This is the registered household count — the administrative universe, never
    an affected figure and never a population. The most recent published period
    is used and echoed; two values in the same period are ambiguous and yield no
    total. An absent row is ``unavailable`` (never 0), so a national gap cannot
    read as "no households".
    """
    document = store.read_published(HOUSEHOLDS)
    if not document:
        return None, {"status": "unavailable", "reason": "fact_households not published"}
    rows = [
        row
        for row in document.get("rows", [])
        if region_prediction.admin_code(row.get("admin_code")) == code
    ]
    if not rows:
        return None, {"status": "unavailable", "reason": "no Dukcapil KK row for this ADM4"}
    by_period: dict[str, list[dict]] = {}
    for row in rows:
        key = f"{row.get('period', '')}-{row.get('semester', '')}".strip("-")
        by_period.setdefault(key, []).append(row)
    latest = sorted(by_period)[-1]
    candidates = by_period[latest]
    values = {
        float(row["value"])
        for row in candidates
        if isinstance(row.get("value"), (int, float))
    }
    if len(values) != 1:
        return None, {
            "status": "ambiguous",
            "reason": f"{len(values)} distinct KK values in period {latest}",
            "period": latest,
        }
    row = candidates[0]
    return values.pop(), {
        "status": "published",
        "period": row.get("period", ""),
        "semester": row.get("semester", ""),
        "source": row.get("source", ""),
        "unit": row.get("unit", ""),
        "batch_id": (document.get("meta") or {}).get("batch_id", ""),
        "payload_sha256": (document.get("meta") or {}).get("payload_sha256", ""),
        "publisher": row.get("source_label", "dukcapil"),
    }


def _dukcapil_population_for(store: Any, code: str, period: str) -> tuple[float | None, dict[str, Any]]:
    document = store.read_published(POPULATION)
    if not document or not period:
        return None, {"status": "unavailable", "reason": "penduduk Dukcapil tidak tersedia"}
    rows = [
        row
        for row in document.get("rows", [])
        if region_prediction.admin_code(row.get("admin_code")) == code
        and str(row.get("source", "")).strip().lower() == "dukcapil"
        and str(row.get("year", "")).strip() == str(period).strip()
    ]
    if not rows:
        return None, {"status": "unavailable", "reason": "penduduk Dukcapil pada periode yang sama tidak tersedia"}
    values = {float(r["value"]) for r in rows if isinstance(r.get("value"), (int, float)) and float(r["value"]) > 0}
    if len(values) != 1:
        return None, {"status": "ambiguous", "reason": "nilai penduduk Dukcapil ganda"}
    return values.pop(), {"status": "published", "year": str(period), "source": "dukcapil"}


def reconcile_dukcapil_worldpop(
    store: Any,
    code: str,
    total_households: float | None,
    total_provenance: Mapping[str, Any],
    population: float | None,
    population_provenance: Mapping[str, Any],
) -> dict[str, Any]:
    wp_year = population_provenance.get("year", "")
    wp_release = population_provenance.get("release", "")
    wp_source = str(population_provenance.get("source", "") or "")
    base = {
        "official_dukcapil_kk": total_households,
        "dukcapil_period": total_provenance.get("period", ""),
        "worldpop_population": population,
        "worldpop_year": wp_year,
        "worldpop_resolution": "100m",
        "worldpop_release": wp_release,
        "worldpop_source": wp_source,
        "worldpop_retrieved_at": population_provenance.get("retrieved_at_utc", ""),
    }
    if total_households is None:
        return {
            **base,
            "value": None,
            "status": "unavailable",
            "reason": "KK Dukcapil tidak tersedia; WorldPop tidak dapat menggantikan KK",
            "method": None,
        }
    dk_pop, dk_prov = _dukcapil_population_for(store, code, str(total_provenance.get("period", "")))
    if dk_pop is None or dk_pop <= 0 or population is None:
        return {
            **base,
            "value": None,
            "status": "unavailable",
            "reason": dk_prov.get("reason", "denominator penduduk Dukcapil tidak tersedia"),
            "method": None,
        }
    ratio = float(population) / float(dk_pop)
    return {
        **base,
        "value": round(float(total_households) * ratio, 2),
        "status": "available",
        "dukcapil_population": dk_pop,
        "adjustment_ratio": round(ratio, 6),
        "method": "KK Dukcapil * (Populasi WorldPop / Penduduk Dukcapil)",
    }


def impact_ledger(store: Any) -> tuple[Any, dict[str, Any]]:
    """The published ``fact_impact`` rows as an :class:`ImpactLedger`.

    Only adopted observations are read: the rows already passed the store's
    evidence gate at publication time. A missing or unreadable document yields
    ``None`` — never an empty ledger that would make every village look
    "no impact" rather than "not reported".
    """
    from integration.impact import ImpactLedger

    document = store.read_published(IMPACT)
    if not document:
        return None, {"status": "unavailable", "reason": "fact_impact not published"}
    rows = document.get("rows", [])
    try:
        ledger = ImpactLedger.from_rows(rows, getattr(store, "registry", None))
    except Exception as exc:  # noqa: BLE001 - surfaced, never guessed around
        return None, {
            "status": "error",
            "reason": f"published fact_impact failed evidence validation: {exc}",
        }
    meta = document.get("meta") or {}
    return ledger, {
        "status": "published",
        "rows": len(rows),
        "batch_id": meta.get("batch_id", ""),
        "payload_sha256": meta.get("payload_sha256", ""),
        "published_at": meta.get("published_at", ""),
    }


def _identity(row: Mapping[str, Any]) -> tuple[str, str, str]:
    """One SADD item identity: commodity, recipient group, horizon."""
    return (
        str(row.get("category_code", "")),
        str(row.get("subgroup_code", "")),
        str(row.get("horizon", "")),
    )


@dataclass(frozen=True)
class Affected:
    """The SADD-derived affected input, tagged with the measure it actually is."""

    value: float | None
    measure: str  # "people" | "kk" | "unknown" | "none"
    provenance: dict[str, Any]


def affected_from_sadd(records: Sequence[Mapping[str, Any]]) -> Affected:
    """The SADD affected-population input, with its real measure attached.

    SADD carries one ``baseline`` per demographic row. The ``Umum`` row is the
    operator's whole-affected-population entry; subgroup baselines are slices of
    it, so they are never summed (that would double count). Without a ``Umum``
    row the maximum baseline is used and that choice is named in provenance.

    The baseline is the affected **population** (jiwa) that produced the
    estimate, not an affected-household (KK) count. ``measure`` reports that, so
    a caller cannot silently feed it into an ``affected_kk`` input.
    """
    estimasi = [r for r in records if r.get("measure_kind") == "calculator_estimate"]
    candidates = estimasi or list(records)
    umum = [r for r in candidates if str(r.get("subgroup_code", "")) == "umum"]
    baseline_source = "umum"
    rows = umum
    if not rows:
        rows = candidates
        baseline_source = "max_subgroup"
    values = [
        float(r["baseline"])
        for r in rows
        if isinstance(r.get("baseline"), (int, float)) and float(r["baseline"]) > 0
    ]
    if not values:
        return Affected(
            value=None,
            measure="none",
            provenance={"status": "unavailable", "reason": "SADD baseline absent"},
        )
    value = max(values)
    return Affected(
        value=value,
        measure=ESTIMASI_BASELINE_MEASURE,
        provenance={
            "status": "published",
            "rule": baseline_source,
            "measure": ESTIMASI_BASELINE_MEASURE,
            "row_baseline": value,
            "note": (
                "SADD 'Umum' affected-population baseline (jiwa)"
                if baseline_source == "umum"
                else "largest subgroup baseline, no Umum row (jiwa)"
            ),
        },
    )


def _collapsed(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate rows sharing an identity; conflicting values are flagged.

    Two published rows for the same item/group/horizon that carry the same value
    collapse to one record. Different values cannot be shown as one number, so
    the record becomes ``ambiguous`` with both values listed and no scalar.
    """
    grouped: dict[tuple[str, str, str], list[Mapping[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(_identity(row), []).append(row)
    collapsed: list[dict[str, Any]] = []
    for key in sorted(grouped):
        bucket = grouped[key]
        values = {row.get("value") for row in bucket}
        record = dict(bucket[0])
        if len(values) > 1:
            record["status"] = "ambiguous"
            record["reason"] = "several published values for the same identity"
            record["published_values"] = sorted(
                (v for v in values if v is not None), key=float
            )
            record["value"] = None
        else:
            record["published_values"] = [record.get("value")]
        record["rows"] = len(bucket)
        record["provenance"] = {
            key_name: record.get(key_name, "")
            for key_name in (
                "source",
                "measure_kind",
                "label_source",
                "source_payload_sha256",
                "access_mode",
                "fetched_at",
                "calculator_version",
            )
        }
        collapsed.append(record)
    return collapsed


def _public(record: Mapping[str, Any]) -> dict[str, Any]:
    """A presentation record with the three-category tag attached."""
    keys = (
        "admin_code",
        "item_label",
        "category_code",
        "subgroup_label",
        "subgroup_code",
        "section",
        "horizon",
        "horizon_days",
        "unit",
        "item_unit",
        "calc_unit",
        "value",
        "status",
        "reason",
        "published_values",
        "measure_kind",
        "source",
        "provenance",
        # The period is what makes an item comparable: a 7-day need must not be
        # read as a total. It never merges two horizons.
        "horizon_label",
    )
    out = {key: record.get(key) for key in keys}
    out["horizon_label"] = _period(record).get("label") or _period(record).get("horizon") or ""
    out["level"] = record.get("level") or _LEVEL_OF(record.get("admin_code", ""))
    return out


def _merge_prediction(
    record: Mapping[str, Any], prediction: Mapping[str, Any] | None
) -> dict[str, Any] | None:
    if prediction is None:
        return None
    merged = dict(prediction)
    # The prediction carries its own unit; a disagreement is a capability bug,
    # surfaced rather than hidden.
    if (
        record.get("item_unit")
        and merged.get("unit")
        and str(record["item_unit"]).lower() != str(merged["unit"]).lower()
    ):
        merged["status"] = region_prediction.UNAVAILABLE
        merged["reason"] = (
            f"prediction unit {merged['unit']!r} differs from SADD unit "
            f"{record['item_unit']!r}"
        )
        merged["predicted_quantity"] = None
    return merged


HORIZON_LABEL = {
    "need_1d": "1 hari",
    "need_7d": "7 hari",
    "need_14d": "14 hari",
    "need_30d": "30 hari",
    "need_event": "Per kejadian",
}


def _period(anchor: Mapping[str, Any]) -> dict[str, Any]:
    """The horizon this row answers for; never a total across horizons."""
    horizon = str(anchor.get("horizon", ""))
    days = anchor.get("horizon_days")
    return {
        "horizon": horizon,
        "days": days,
        "label": HORIZON_LABEL.get(horizon) or (f"{days} hari" if days else horizon),
    }


def _side(record: Mapping[str, Any] | None, *, kind: str) -> dict[str, Any]:
    """Availability of one published SADD category, with its own reason."""
    if record is None:
        return {"status": "unavailable", "reason": f"no {kind} row for this item"}
    status = str(record.get("status") or "")
    block = {"status": "available" if status == "available" else status}
    if status != "available":
        block["reason"] = str(record.get("reason") or f"{kind} row is {status or 'incomplete'}")
    return block


def _availability(
    estimasi: Mapping[str, Any] | None,
    data_real: Mapping[str, Any] | None,
    prediction: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Per-item status of the three categories, kept apart, never merged."""
    est = _side(estimasi, kind="estimasi")
    real = _side(data_real, kind="data_real")
    if prediction is None:
        pred = {"status": "unavailable", "reason": "no prediction computed for this item"}
    else:
        status = str(prediction.get("status") or "")
        pred = {"status": "available" if status == region_prediction.AVAILABLE else "unavailable"}
        if pred["status"] != "available":
            pred["reason"] = str(prediction.get("reason") or "")
    published = [est, real]
    if any(block["status"] == "available" for block in published):
        overall = "available"
    elif any(block["status"] not in ("unavailable",) for block in published):
        overall = "incomplete"
    else:
        overall = "unavailable"
    return {
        "status": overall,
        "estimasi": est,
        "data_real": real,
        "prediction": pred,
    }


def allocation_for_records(
    admin_code: str,
    records: Sequence[Mapping[str, Any]],
    *,
    inputs: Inputs | None,
    inputs_reason: str,
    provenance: Mapping[str, Any],
    lookup: Mapping[tuple[str, str, str], Mapping[str, Any]] | None = None,
    prediction_reason: str = "",
    dynamic_features: Mapping[str, float] | None = None,
    store_root: Any = None,
) -> list[dict[str, Any]]:
    """Assemble one view row per published SADD item identity."""
    predictions = predict_or_load(
        admin_code, records, inputs=inputs, provenance=provenance,
        lookup=lookup, reason=prediction_reason or inputs_reason,
        dynamic_features=dynamic_features, store_root=store_root,
    )
    prediction_by_key = {
        (p["item_code"], p["subgroup_code"], p["horizon"]): p for p in predictions
    }

    estimasi = _collapsed(
        r for r in records if r.get("measure_kind") == "calculator_estimate"
    )
    data_real = _collapsed(
        r for r in records if r.get("measure_kind") == "reported_need"
    )
    estimasi_by_key = {_identity(r): r for r in estimasi}
    data_real_by_key = {_identity(r): r for r in data_real}

    keys = sorted(set(estimasi_by_key) | set(data_real_by_key))
    items: list[dict[str, Any]] = []
    for key in keys:
        est = estimasi_by_key.get(key)
        real = data_real_by_key.get(key)
        anchor = est or real
        assert anchor is not None
        prediction = _merge_prediction(anchor, prediction_by_key.get(key))
        items.append(
            {
                "identity": {
                    "admin_code": region_prediction.admin_code(admin_code),
                    "item_code": key[0],
                    "item_name": anchor.get("item_label", ""),
                    "recipient_group": anchor.get("subgroup_label", ""),
                    "subgroup_code": key[1],
                    "unit": anchor.get("item_unit") or anchor.get("calc_unit") or "",
                    "horizon": key[2],
                    "horizon_days": anchor.get("horizon_days"),
                },
                "period": _period(anchor),
                "estimasi": _public(est) if est else None,
                "data_real": _public(real) if real else None,
                "prediction": prediction,
                "availability": _availability(est, real, prediction),
            }
        )
    return items


def predict_or_load(
    admin_code: str,
    records: Sequence[Mapping[str, Any]],
    *,
    inputs: Inputs | None,
    provenance: Mapping[str, Any],
    lookup: Mapping[tuple[str, str, str], Mapping[str, Any]] | None = None,
    reason: str = "",
    dynamic_features: Mapping[str, float] | None = None,
    store_root: Any = None,
) -> list[dict[str, Any]]:
    """Predictions for this village from the model, or from a caller's lookup."""
    if lookup is not None:
        return [dict(value) for value in lookup.values()]
    return region_prediction.predict_region_items(
        admin_code, records, inputs=inputs, provenance=provenance, reason=reason,
        dynamic_features=dynamic_features, store_root=store_root,
    )


def _affected_households_for(
    code: str,
    *,
    impact: Any = None,
    event_id: str | None = None,
) -> tuple[float | None, dict[str, Any]]:
    """The disaster-affected KK, adopted only from an impact record.

    The administrative Dukcapil total is never used here, and the SADD
    ``baseline`` (affected *people*) is never divided by a national average to
    manufacture households. No record means ``unavailable``.
    """
    if impact is None:
        return None, {
            "status": "unavailable",
            "reason": "no adopted disaster-impact record supplied",
            "source": "impact",
        }
    block = impact.select(code, "affected_households", event_id=event_id)
    if block.get("status") != "available" or block.get("value") is None:
        return None, {**block, "source": "impact"}
    return float(block["value"]), {**block, "source": "impact"}


def _damage_for(
    code: str,
    *,
    verified_damage: Any = None,
    event_id: str | None = None,
) -> tuple[float | None, dict[str, Any]]:
    """Damaged buildings, adopted only from independently verified damage."""
    if verified_damage is None:
        return None, {
            "status": "unavailable",
            "reason": "no verified building-damage record supplied",
            "source": "verified",
        }
    block = verified_damage.select(code, event_id=event_id)
    if block.get("status") != "available" or block.get("value") is None:
        return None, {**block, "source": "verified"}
    return float(block["value"]), {**block, "source": "verified"}


def _missing_reason(parts: Sequence[tuple[str, str]]) -> str:
    """One sentence naming every input the prediction is missing."""
    gaps = [f"{name} {reason}" for name, reason in parts if reason]
    return "; ".join(gaps)


def _active_model_capability(store_root: Any = None) -> dict[str, Any]:
    capability = region_prediction.model_capability()
    try:
        from integration.dynamic_dnn.model_registry import DynamicModelRegistry

        reg_dir = region_prediction.model_registry_dir(store_root)
        rec = DynamicModelRegistry(reg_dir).active_record()
        if rec is not None and rec.promoted and capability.get("loaded"):
            return {
                "artifact": capability.get("artifact", rec.artifact_path),
                "artifact_present": True,
                "loaded": True,
                "model_id": "DNN Multi-Output Regression",
                "model_version": rec.version,
                "input_dim": 4,
                "output_item_codes": list(rec.supported_targets),
                "active_targets_count": len(rec.supported_targets),
                "reason": "",
            }
    except Exception:
        pass
    return capability


def build_allocation(
    store: Any,
    admin_code_value: Any,
    *,
    disaster_type: Any = None,
    scenario: Mapping[str, Any] | None = None,
    lookup: Mapping[tuple[str, str, str], Mapping[str, Any]] | None = None,
    impact: Any = None,
    verified_damage: Any = None,
    event_id: str | None = None,
) -> dict[str, Any]:
    """The full Detail Alokasi document for one ADM4 village.

    Five quantities stay distinct and are never substituted for each other:

    * ``dukcapil.total_households`` — administrative KK total (never a feature
      of the prediction, never an affected count);
    * ``affected_people`` — SADD's affected *population* baseline;
    * ``affected_households`` — adopted impact record only;
    * ``damage_count`` — independently verified buildings only;
    * ``population`` — WorldPop.
    """
    from integration import needs_view
    from integration.dukcapil import national

    code = region_prediction.admin_code(admin_code_value)
    store_root = getattr(getattr(store, "paths", None), "root", None)
    document = store.read_published(NEEDS)
    records = region_index(store).get(code, [])
    total_households, total_provenance = households_total(store, code)
    population, population_provenance = population_for(store, code)
    reconciled_kk = reconcile_dukcapil_worldpop(
        store, code, total_households, total_provenance, population, population_provenance
    )
    dukcapil_block = {
        "total_households": total_households,
        "unit": "kk",
        "status": total_provenance.get("status", "unavailable"),
        "provenance": total_provenance,
        "national": national.national_status(store),
        "reconciled": reconciled_kk,
        "_role": "administrative universe; not an impact count and not a model input",
    }

    if not records:
        # No village-level rows. This does **not** mean "nothing to show": the
        # nearest published ancestor (KECAMATAN -> KABUPATEN/KOTA -> PROVINSI)
        # is surfaced as a *fallback*, labelled with its own level and origin
        # code, so a reader can see what was published for the parent region.
        #
        # The fallback is display-only. Its numbers are **not** turned into
        # allocation inputs, predictions or any figure attributed to the
        # village: ``items`` stays empty and every prediction stays
        # ``unavailable``. An ancestor is never copied down to a village.
        fallback = None
        try:
            from integration import needs_view as _nv

            fallback = _nv.fallback_for(store, code)
        except Exception:
            fallback = None
        body = {
            "model": _active_model_capability(store_root),
            "status": "no_records",
            "reason": "no SADD rows published for this ADM4 code",
            "document": _document_status(document),
            "model": _active_model_capability(store_root),
            "dukcapil": dukcapil_block,
            "items": [],
            "fallback": None,
        }
        if fallback:
            fb_items = list(fallback.get("items", []))
            if population is not None:
                dyn_features = {
                    "population": float(population or 0.0),
                    "households": float(total_households or 0.0),
                    "affected_kk": 0.0,
                    "damage_count": 0.0,
                }
                fb_preds = region_prediction.predict_region_items(
                    code,
                    fb_items,
                    inputs=None,
                    provenance={"needs": fallback.get("provenance", {}), "total_households": total_provenance},
                    dynamic_features=dyn_features,
                    store_root=store_root,
                )
                pred_by_key = {
                    (p["item_code"], p["subgroup_code"], p["horizon"]): p
                    for p in fb_preds
                }
                enriched_fb = []
                for r in fb_items:
                    rc = dict(r)
                    pk = (
                        str(r.get("category_code", "")),
                        str(r.get("subgroup_code", "")),
                        str(r.get("horizon", "")),
                    )
                    rc["prediction"] = pred_by_key.get(pk)
                    enriched_fb.append(rc)
                fb_items = enriched_fb
            body["fallback"] = {
                "attributed_to": fallback.get("attributed_to", ""),
                "origin_name": fallback.get("origin_name", ""),
                "level": fallback.get("level", ""),
                "granularity": fallback.get("granularity", ""),
                "sources": fallback.get("sources", []),
                "items": fb_items,
                "items_total": fallback.get("items_total", 0),
                "items_available": fallback.get("items_available", 0),
                "items_unavailable": fallback.get("items_unavailable", 0),
                "period": fallback.get("period", {}),
                "provenance": fallback.get("provenance", {}),
                "note": fallback.get("note", ""),
            }
            body["reason"] = (
                "no SADD rows published for this ADM4 code; "
                "showing the nearest published ancestor instead"
            )
        return body

    identity = {
        key: records[0].get(key, "")
        for key in ("desa", "kecamatan", "kabupaten", "provinsi", "adm3", "adm2", "adm1")
    }
    affected = affected_from_sadd(records)
    impact_meta: dict[str, Any] = {}
    if impact is None:
        # The API has no caller to hand it a ledger, so it reads the published
        # one. An unpublished/empty document stays ``None`` and the value is
        # ``unavailable`` — the Dukcapil total is never used in its place.
        impact, impact_meta = impact_ledger(store)
    affected_kk, affected_kk_provenance = _affected_households_for(
        code, impact=impact, event_id=event_id
    )
    damage, damage_provenance = _damage_for(
        code, verified_damage=verified_damage, event_id=event_id
    )

    inputs, _inputs_reason = region_prediction.build_inputs(
        affected_households=affected_kk,
        total_population=population,
        damage_count=damage,
        disaster_type=disaster_type or records[0].get("disaster_type"),
        scenario=scenario,
        provenance={
            "affected_households": affected_kk_provenance.get("source", "impact"),
            "damage_count": damage_provenance.get("source", "verified"),
            "population_year": str(population_provenance.get("year", "")),
        },
    )
    gaps = [
        ("affected households", "" if affected_kk is not None else
         str(affected_kk_provenance.get("reason") or "not published")),
        ("population", "" if population is not None else
         str(population_provenance.get("reason") or "not published")),
        ("damaged buildings", "" if damage is not None else
         str(damage_provenance.get("reason") or "not published")),
    ]
    inputs_reason = "" if inputs is not None else _missing_reason(gaps)

    provenance = {
        "needs": _document_status(document),
        "population": population_provenance,
        "impact_document": impact_meta,
        "affected_households": affected_kk_provenance,
        "affected_people": affected.provenance,
        "damage_count": damage_provenance,
        "total_households": total_provenance,
        "sadd_payload_sha256": records[0].get("source_payload_sha256", ""),
        "fetched_at": records[0].get("fetched_at", ""),
    }
    dyn_features = None
    if population is not None or total_households is not None:
        dyn_features = {
            "population": float(population or 0.0),
            "households": float(total_households or 0.0),
            "affected_kk": float(affected_kk or 0.0),
            "damage_count": float(inputs.damage_count if inputs is not None else 0.0),
        }
    items = allocation_for_records(
        code,
        records,
        inputs=inputs,
        inputs_reason=inputs_reason,
        provenance=provenance,
        lookup=lookup,
        dynamic_features=dyn_features,
        store_root=store_root,
    )
    supported = sum(1 for i in items if (i["prediction"] or {}).get("status") == region_prediction.AVAILABLE)
    return {
        "admin_code": code,
        "status": "published",
        "identity": identity,
        "level": needs_view._level_of(code),
        "level_label": needs_view.LEVEL_LABEL.get(needs_view._level_of(code),
                                                  needs_view._level_of(code).capitalize()),
        "identity_level_label": needs_view.LEVEL_LABEL.get(needs_view._level_of(code),
                                                           needs_view._level_of(code).capitalize()),
        "document": _document_status(document),
        "model": _active_model_capability(store_root),
        "dukcapil": dukcapil_block,
        "inputs": inputs.as_dict() if inputs is not None else {},
        "inputs_basis": {
            "total_households": {"value": total_households, "provenance": total_provenance},
            "affected_people": {
                "value": affected.value,
                "measure": affected.measure,
                "provenance": affected.provenance,
            },
            "affected_households": {
                "value": affected_kk,
                "provenance": affected_kk_provenance,
            },
            "damage_count": {"value": damage, "provenance": damage_provenance},
            "population": {"value": population, "provenance": population_provenance},
        },
        "input_support": (
            region_prediction.input_support(inputs) if inputs is not None else {"ok": False, "violations": []}
        ),
        "inputs_reason": inputs_reason,
        "provenance": provenance,
        "categories": {
            ESTIMASI: CATEGORY_LABEL[ESTIMASI],
            DATA_REAL: CATEGORY_LABEL[DATA_REAL],
            "prediction": CATEGORY_LABEL["prediction"],
        },
        "items": items,
        "items_total": len(items),
        "predictions_available": supported,
        "predictions_unavailable": len(items) - supported,
        "recipient_groups": sorted(
            {i["identity"]["recipient_group"] for i in items if i["identity"]["recipient_group"]}
        ),
    }


def _document_status(document: Mapping[str, Any] | None) -> dict[str, Any]:
    if not document:
        return {"published": False, "batch_id": "", "payload_sha256": "", "published_at": ""}
    meta = document.get("meta", {})
    return {
        "published": True,
        "dataset": NEEDS,
        "batch_id": meta.get("batch_id", ""),
        "payload_sha256": meta.get("payload_sha256", ""),
        "document_sha256": meta.get("document_sha256", ""),
        "published_at": meta.get("published_at", ""),
        "dataset_version": (meta.get("provenance") or {}).get("dataset_version", ""),
        "rows": meta.get("rows"),
    }


def allocation_summary(store: Any) -> dict[str, Any]:
    """Coverage of the dynamic catalog across every published village."""

    document = store.read_published(NEEDS)
    grouped = region_index(store)
    villages = []
    for code in sorted(grouped):
        records = grouped[code]
        catalog = sorted({r.get("category_code", "") for r in records if r.get("category_code")})
        villages.append(
            {
                "admin_code": code,
                "desa": records[0].get("desa", ""),
                "items_total": len(catalog),
                "item_codes": catalog,
                "rows": len(records),
            }
        )
    return {
        "status": "published" if document else "unavailable",
        "document": _document_status(document),
        "model": _active_model_capability(),
        "villages_total": len(villages),
        "villages": villages,
    }
