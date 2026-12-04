"""Disaster impact and building-damage evidence classes.

Phase 2P. This module is the single place where the *kind* of a damage/impact
number is decided. It adds no arithmetic: it classifies rows, checks that a row
carries the provenance its class requires, and aggregates existing CNN
prediction points onto ADM4 village codes without duplicating them.

Evidence classes (never interchanged, never inferred from one another):

``affected_impact``
    A measured per-village disaster-impact figure from an authoritative record
    (affected households or affected people). Only an adopted impact record can
    produce it; a Dukcapil administrative total is not one.

``predicted_damage``
    Building damage inferred by the existing ResNet50-UNet CNN
    (:mod:`pipeline.inference`). Its most defensible per-village measurement is
    a **count of damage prediction points**, one point standing for one
    building footprint whose local mask mean passed ``CONF_THRESHOLD``. It is
    never field-verified damage and its points are never damaged pixels.

``verified_damage``
    Damage established independently of the CNN: field inspection or an
    authoritative record. Requires its own provenance (observer/record id,
    observation date). A prediction can never be promoted into it here.

``scenario_assumption``
    A hypothetical figure declared for simulation. It stays in the calculator's
    ``Scenario`` and is never adopted as an observation.

The module is pure: it reads mappings, writes dicts, contacts nothing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

# --------------------------------------------------------------------------
# class vocabulary
# --------------------------------------------------------------------------
EVIDENCE_IMPACT = "affected_impact"
EVIDENCE_PREDICTED = "predicted_damage"
EVIDENCE_VERIFIED = "verified_damage"
EVIDENCE_SCENARIO = "scenario_assumption"

EVIDENCE_CLASSES: tuple[str, ...] = (
    EVIDENCE_IMPACT,
    EVIDENCE_PREDICTED,
    EVIDENCE_VERIFIED,
    EVIDENCE_SCENARIO,
)

#: ``measure_kind`` values written on damage rows (see ``integration.sources``).
KIND_PREDICTED = "predicted_damage"
KIND_VERIFIED = "verified_damage"

#: ``evidence_class`` value written on impact rows.
KIND_AFFECTED = "affected_impact"

#: Source tokens that may legally carry each class. A source is not a free-text
#: label: an unknown token cannot claim a class merely by spelling its name.
PREDICTED_SOURCES: frozenset[str] = frozenset({"sdss_cnn"})
VERIFIED_SOURCES: frozenset[str] = frozenset({"field_survey", "bnpb_dibi", "verified_record"})
IMPACT_SOURCES: frozenset[str] = frozenset({"bnpb_dibi", "field_survey", "verified_record"})

#: Impact measures a record may carry. ``affected_households`` is KK,
#: ``affected_people`` is people; neither is ever the administrative total.
IMPACT_MEASURES: tuple[str, ...] = ("affected_households", "affected_people")

IMPACT_UNITS: dict[str, str] = {
    "affected_households": "kk",
    "affected_people": "people",
}

#: The only measurement the existing CNN pipeline can defend per village.
PREDICTED_MEASURE = "damage_prediction_points"
PREDICTED_UNIT = "prediction_points"


class EvidenceError(ValueError):
    """An evidence row cannot be classified without guessing."""


# --------------------------------------------------------------------------
# row classification
# --------------------------------------------------------------------------
def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def evidence_class(row: Mapping[str, Any]) -> str:
    """The class a row declares, validated against its source and its kind.

    Raises :class:`EvidenceError` when the declaration is unsupported: a row may
    not call itself ``verified_damage`` under a prediction source, nor
    ``predicted_damage`` without a model source token.
    """
    measure_kind = _text(row.get("measure_kind")).lower()
    source = _text(row.get("source")).lower()
    declared = _text(row.get("evidence_class")).lower()

    if measure_kind == KIND_PREDICTED:
        if source not in PREDICTED_SOURCES:
            raise EvidenceError(
                f"source {source!r} may not carry {KIND_PREDICTED!r}; "
                f"allowed: {sorted(PREDICTED_SOURCES)}"
            )
        return EVIDENCE_PREDICTED
    if measure_kind == KIND_VERIFIED:
        if source not in VERIFIED_SOURCES:
            raise EvidenceError(
                f"source {source!r} may not carry {KIND_VERIFIED!r}; an independent "
                f"observer is required, allowed: {sorted(VERIFIED_SOURCES)}"
            )
        return EVIDENCE_VERIFIED
    if declared == EVIDENCE_IMPACT:
        if source not in IMPACT_SOURCES:
            raise EvidenceError(
                f"source {source!r} may not declare {EVIDENCE_IMPACT!r}; "
                f"allowed: {sorted(IMPACT_SOURCES)}"
            )
        return EVIDENCE_IMPACT
    if declared == EVIDENCE_SCENARIO and measure_kind == EVIDENCE_SCENARIO:
        return EVIDENCE_SCENARIO
    raise EvidenceError(
        f"row declares measure_kind={measure_kind!r} evidence_class={declared!r} "
        "which names no supported evidence class"
    )


# --------------------------------------------------------------------------
# provenance contracts
# --------------------------------------------------------------------------
#: Provenance a predicted-damage row must retain to be traceable to its run.
PREDICTED_PROVENANCE: tuple[str, ...] = (
    "event_id",
    "imagery_id",
    "imagery_acquired_at",
    "tile_id",
    "model_id",
    "model_version",
    "inference_at",
    "threshold",
)

#: Provenance an independently *verified* damage row must carry. Note that
#: ``verified_by`` and ``observed_at`` cannot be produced by the CNN: they name
#: the independent observer and the inspection/record.
VERIFIED_PROVENANCE: tuple[str, ...] = (
    "verified_by",
    "observed_at",
    "damage_geometry",
)

#: Provenance an adopted impact record must carry.
IMPACT_PROVENANCE: tuple[str, ...] = (
    "disaster_event_id",
    "reporting_date",
    "observation_period",
    "record_id",
)


def provenance_problems(row: Mapping[str, Any], keys: Sequence[str]) -> list[str]:
    """Missing-value problems for the named provenance fields (empty = ok)."""
    problems: list[str] = []
    for key in keys:
        if not _text(row.get(key)):
            problems.append(f"missing provenance field '{key}'")
    return problems


# --------------------------------------------------------------------------
# spatial aggregation of prediction points
# --------------------------------------------------------------------------
@dataclass
class SpatialAggregate:
    """Per-village prediction-point counts plus everything that was dropped."""

    #: ADM4 code -> measurement block (count, unit, per-event split).
    villages: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Feature keys seen more than once; counted once, never twice.
    duplicate_features: int = 0
    #: Feature keys counted exactly once.
    unique_features: int = 0
    #: Points without a usable ADM4 code (never attributed to a parent village).
    unattributed: int = 0
    #: Points whose ADM4 code is not a registered village (quarantined).
    unregistered: int = 0
    #: Textual reasons, one entry per distinct rejection reason.
    reasons: list[str] = field(default_factory=list)

    def as_report(self) -> dict[str, Any]:
        return {
            "villages": len(self.villages),
            "unique_features": self.unique_features,
            "duplicate_features": self.duplicate_features,
            "unattributed": self.unattributed,
            "unregistered": self.unregistered,
            "measure": PREDICTED_MEASURE,
            "unit": PREDICTED_UNIT,
            "reasons": list(self.reasons),
        }


def feature_key(feature: Mapping[str, Any]) -> tuple | None:
    """Stable identity of one prediction point, independent of list order.

    A point is identified by its village, its model-run provenance and its
    geometry. Two list entries with the same identity are the *same* point
    (a repeated sjoin row, a re-emitted scene), so counting both would inflate
    the village count.
    """
    props = feature.get("properties") if "properties" in feature else feature
    geometry = feature.get("geometry") if isinstance(feature, Mapping) else None
    lon = lat = None
    if isinstance(geometry, Mapping):
        coords = geometry.get("coordinates")
        if isinstance(coords, (list, tuple)) and len(coords) >= 2:
            lon, lat = coords[0], coords[1]
    if lon is None or lat is None:
        lon, lat = props.get("lon"), props.get("lat")
    try:
        lon_s = f"{float(lon):.6f}"
        lat_s = f"{float(lat):.6f}"
    except (TypeError, ValueError):
        return None
    adm4 = _text(props.get("ADM4_PCODE")).upper()
    return (
        adm4,
        _text(props.get("source")),
        _text(props.get("scene_id")),
        _text(props.get("tile_id") or props.get("scene_id")),
        lon_s,
        lat_s,
    )


#: Scene identity fields a point may carry instead of ``scene_id``. Harmonized
#: 2P points used ``scene_id``; per-tile pilots write ``event_id``/``tile_id``.
_EVENT_KEYS = ("event_id", "scene_id")
_TILE_KEYS = ("tile_id", "scene_id")

def _first_text(props: Mapping[str, Any], keys: Sequence[str]) -> str:
    for key in keys:
        value = _text(props.get(key))
        if value:
            return value
    return ""

def predicted_event_block(
    props: Mapping[str, Any],
    *,
    source: str = "sdss_cnn",
    model_id: str = "",
    model_version: str = "",
    threshold: Any = None,
) -> dict[str, Any]:
    """The per-event provenance block one prediction point belongs to.

    A point may carry either the Phase 2P ``scene_id`` harmonisation or the
    pilot's explicit ``event_id`` + ``tile_id`` + ``imagery_id`` +
    ``imagery_acquired_at`` + ``inference_at`` fields. Every value is read from
    the point itself; nothing here invents provenance.
    """
    event_id = _first_text(props, _EVENT_KEYS)
    return {
        "event_id": event_id,
        "imagery_id": _text(props.get("imagery_id")),
        "imagery_acquired_at": _text(props.get("imagery_acquired_at"))
        or _text(props.get("event_date")),
        "tile_id": _first_text(props, _TILE_KEYS),
        "prediction_points": 0,
        "inference_at": _text(props.get("inference_at"))
        or _text(props.get("processed_at")),
        "source": source,
        "model_id": model_id,
        "model_version": model_version,
        "threshold": threshold,
    }

def aggregate_predicted_points(
    features: Iterable[Mapping[str, Any]],
    registry: Any,
    *,
    source: str = "sdss_cnn",
    model_id: str = "",
    model_version: str = "",
    threshold: Any = None,
) -> SpatialAggregate:
    """Count prediction points per registered ADM4 village, without inflation.

    Only registered villages are attributed: a point with a missing or unknown
    ``ADM4_PCODE`` is quarantined (``unattributed`` / ``unregistered``), never
    assigned to the nearest village by name. Duplicate identities collapse to
    one count. The result is a count of *prediction points*, never of pixels and
    never of field-verified buildings.
    """
    seen: set[tuple] = set()
    aggregate = SpatialAggregate()
    reason_seen: set[str] = set()
    blocks: dict[tuple[str, str, str], dict[str, Any]] = {}

    for position, feature in enumerate(features):
        props = feature.get("properties") if "properties" in feature else feature
        if not isinstance(props, Mapping):
            if "not_an_object" not in reason_seen:
                reason_seen.add("not_an_object")
                aggregate.reasons.append("feature without a properties object")
            continue
        key = feature_key(feature)
        if key is None:
            aggregate.unattributed += 1
            if "no_geometry" not in reason_seen:
                reason_seen.add("no_geometry")
                aggregate.reasons.append("feature without usable coordinates")
            continue
        adm4 = key[0]
        if not adm4:
            aggregate.unattributed += 1
            if "no_adm4" not in reason_seen:
                reason_seen.add("no_adm4")
                aggregate.reasons.append("feature without ADM4_PCODE (not attributed)")
            continue
        if registry is not None and not registry.contains(adm4):
            aggregate.unregistered += 1
            if "unregistered" not in reason_seen:
                reason_seen.add("unregistered")
                aggregate.reasons.append(
                    "ADM4_PCODE absent from the desa registry (quarantined)"
                )
            continue
        if key in seen:
            aggregate.duplicate_features += 1
            continue
        seen.add(key)

        block = aggregate.villages.setdefault(
            adm4,
            {
                "measure": PREDICTED_MEASURE,
                "unit": PREDICTED_UNIT,
                "events": {},
            },
        )
        block_key = (adm4, key[2], key[1])
        event = blocks.get(block_key)
        if event is None:
            event = predicted_event_block(
                props,
                source=source or key[1],
                model_id=model_id,
                model_version=model_version,
                threshold=threshold,
            )
            event["event_id"] = event["event_id"] or key[2]
            event["tile_id"] = event["tile_id"] or key[3]
            blocks[block_key] = event
            block["events"][event["event_id"] + "|" + event["tile_id"]] = event
        event["prediction_points"] += 1

    aggregate.unique_features = len(seen)
    for block in aggregate.villages.values():
        block["prediction_points"] = sum(
            event["prediction_points"] for event in block["events"].values()
        )
        block["events_for_village"] = len(block["events"])
        block["events"] = list(block["events"].values())
    return aggregate
