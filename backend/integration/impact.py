"""Adoption of authoritative impact records (Phase 2P, part A/C).

A village's affected households/people are only ever taken from an *adopted
impact record* — a per-village observation of actual disaster impact. When no
such record exists the value is ``None`` and the village is incomplete: the
Dukcapil administrative total is never substituted, and a population estimate is
never substituted for affected people.

Ambiguity is never resolved silently: two events (or two disagreeing records)
serving one village and no operator-selected event make the figure *ambiguous*
rather than "the latest one".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from .evidence import (
    EVIDENCE_IMPACT,
    EVIDENCE_VERIFIED,
    IMPACT_MEASURES,
    IMPACT_PROVENANCE,
    IMPACT_UNITS,
    VERIFIED_PROVENANCE,
    EvidenceError,
    evidence_class,
    provenance_problems,
)

STATUS_AVAILABLE = "available"
STATUS_UNAVAILABLE = "unavailable"
STATUS_AMBIGUOUS = "ambiguous"


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise EvidenceError("a boolean is not a measured count")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise EvidenceError(f"{value!r} is not numeric") from exc
    if number < 0:
        raise EvidenceError(f"negative impact value {number!r}")
    return number


@dataclass
class ImpactLedger:
    """Validated per-village impact records.

    Every row must classify as ``affected_impact`` and carry the record
    provenance (event, reporting date, observation period, record id). Rows are
    rejected at construction time — never silently dropped downstream.
    """

    rows: list[dict] = field(default_factory=list)

    @classmethod
    def from_rows(
        cls, rows: Iterable[Mapping[str, Any]], registry: Any = None
    ) -> "ImpactLedger":
        ledger = cls()
        for index, row in enumerate(rows):
            r = dict(row)
            try:
                klass = evidence_class(r)
            except EvidenceError as exc:
                raise EvidenceError(f"impact row {index}: {exc}") from exc
            if klass != EVIDENCE_IMPACT:
                raise EvidenceError(
                    f"impact row {index} classifies as {klass!r}, not {EVIDENCE_IMPACT!r}"
                )
            measure = _text(r.get("measure_kind")).lower()
            if measure not in IMPACT_MEASURES:
                raise EvidenceError(
                    f"impact row {index}: measure {measure!r} not in {IMPACT_MEASURES}"
                )
            problems = provenance_problems(r, IMPACT_PROVENANCE)
            if problems:
                raise EvidenceError(f"impact row {index}: " + "; ".join(problems))
            adm4 = _text(r.get("adm4")).upper()
            if not adm4:
                raise EvidenceError(f"impact row {index}: missing adm4")
            if registry is not None and not registry.contains(adm4):
                raise EvidenceError(
                    f"impact row {index}: adm4 {adm4!r} is not a registered village"
                )
            unit = _text(r.get("unit")).lower() or IMPACT_UNITS[measure]
            if unit != IMPACT_UNITS[measure]:
                raise EvidenceError(
                    f"impact row {index}: unit {unit!r} != {IMPACT_UNITS[measure]!r} "
                    f"for {measure}"
                )
            r["adm4"] = adm4
            r["unit"] = unit
            r["value"] = _number(r.get("value"))  # None kept as "no observation"
            ledger.rows.append(r)
        return ledger

    # -- selection ------------------------------------------------------
    def candidates(
        self, adm4: str, measure: str, event_id: str | None = None
    ) -> list[dict]:
        adm4 = _text(adm4).upper()
        measure = _text(measure).lower()
        out = [
            row
            for row in self.rows
            if row["adm4"] == adm4 and _text(row.get("measure_kind")).lower() == measure
        ]
        if event_id is not None:
            wanted = _text(event_id)
            out = [row for row in out if _text(row.get("disaster_event_id")) == wanted]
        return out

    def select(
        self,
        adm4: str,
        measure: str,
        *,
        event_id: str | None = None,
    ) -> dict[str, Any]:
        """Adopt one impact figure for one village, or explain why not.

        Returns a block with ``status`` (``available`` / ``unavailable`` /
        ``ambiguous``), the ``value``/``unit`` when available and the provenance
        of the adopted record. It never falls back to another measure.
        """
        measure = _text(measure).lower()
        rows = self.candidates(adm4, measure, event_id)
        base = {
            "adm4": _text(adm4).upper(),
            "measure": measure,
            "unit": IMPACT_UNITS.get(measure, ""),
            "value": None,
            "evidence_class": EVIDENCE_IMPACT,
        }
        if not rows:
            return {**base, "status": STATUS_UNAVAILABLE, "reason": "no impact record"}

        events = {_text(row.get("disaster_event_id")) for row in rows}
        if event_id is None and len(events) > 1:
            return {
                **base,
                "status": STATUS_AMBIGUOUS,
                "reason": f"{len(events)} events serve this village; select one",
                "events": sorted(events),
            }

        observed = [row for row in rows if row["value"] is not None]
        if not observed:
            return {
                **base,
                "status": STATUS_UNAVAILABLE,
                "reason": "record present but no observed value",
            }

        values = {round(row["value"], 6) for row in observed}
        if len(values) > 1:
            return {
                **base,
                "status": STATUS_AMBIGUOUS,
                "reason": "disagreeing records for the same event",
            }

        adopted = observed[0]
        return {
            **base,
            "status": STATUS_AVAILABLE,
            "value": adopted["value"],
            "source": _text(adopted.get("source")),
            "record_id": _text(adopted.get("record_id")),
            "event_id": _text(adopted.get("disaster_event_id")),
            "reporting_date": _text(adopted.get("reporting_date")),
            "observation_period": _text(adopted.get("observation_period")),
        }


# --------------------------------------------------------------------------
# independently verified building damage
# --------------------------------------------------------------------------
@dataclass
class VerifiedDamageLedger:
    """Rows whose damage was established independently of the CNN."""

    rows: list[dict] = field(default_factory=list)

    @classmethod
    def from_rows(
        cls, rows: Iterable[Mapping[str, Any]], registry: Any = None
    ) -> "VerifiedDamageLedger":
        ledger = cls()
        for index, row in enumerate(rows):
            r = dict(row)
            try:
                klass = evidence_class(r)
            except EvidenceError as exc:
                raise EvidenceError(f"verified row {index}: {exc}") from exc
            if klass != EVIDENCE_VERIFIED:
                raise EvidenceError(
                    f"verified row {index} classifies as {klass!r}; "
                    "a prediction cannot be labelled verified damage"
                )
            problems = provenance_problems(r, VERIFIED_PROVENANCE)
            if problems:
                raise EvidenceError(f"verified row {index}: " + "; ".join(problems))
            adm4 = _text(r.get("adm4")).upper()
            if not adm4:
                raise EvidenceError(f"verified row {index}: missing adm4")
            if registry is not None and not registry.contains(adm4):
                raise EvidenceError(
                    f"verified row {index}: adm4 {adm4!r} is not a registered village"
                )
            r["adm4"] = adm4
            r["unit"] = _text(r.get("unit")).lower() or "buildings"
            r["damaged_buildings"] = _number(r.get("damaged_buildings"))
            ledger.rows.append(r)
        return ledger

    def select(
        self, adm4: str, *, event_id: str | None = None
    ) -> dict[str, Any]:
        adm4 = _text(adm4).upper()
        rows = [row for row in self.rows if row["adm4"] == adm4]
        if event_id is not None:
            wanted = _text(event_id)
            rows = [r for r in rows if _text(r.get("event_id")) == wanted]
        base = {"adm4": adm4, "measure": "damaged_buildings", "unit": "buildings"}
        if not rows:
            return {**base, "status": STATUS_UNAVAILABLE, "value": None}
        events = {_text(r.get("event_id")) for r in rows}
        if event_id is None and len(events) > 1:
            return {
                **base,
                "status": STATUS_AMBIGUOUS,
                "value": None,
                "reason": f"{len(events)} verified events; select one",
            }
        observed = [r for r in rows if r["damaged_buildings"] is not None]
        if not observed:
            return {**base, "status": STATUS_UNAVAILABLE, "value": None}
        values = {round(r["damaged_buildings"], 6) for r in observed}
        if len(values) > 1:
            return {
                **base,
                "status": STATUS_AMBIGUOUS,
                "value": None,
                "reason": "disagreeing verification records",
            }
        adopted = observed[0]
        return {
            **base,
            "status": STATUS_AVAILABLE,
            "value": adopted["damaged_buildings"],
            "source": _text(adopted.get("source")),
            "verified_by": _text(adopted.get("verified_by")),
            "observed_at": _text(adopted.get("observed_at")),
            "event_id": _text(adopted.get("event_id")),
        }



