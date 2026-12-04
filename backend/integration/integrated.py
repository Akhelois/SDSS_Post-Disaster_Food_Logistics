"""Derived analytical view joining the three published measurement families.

The join key is ``ADM4_PCODE`` and nothing else. Village names, 4-digit
suffixes and derived codes are never used to match, and no value is ever
copied into a column it does not belong to:

* population (WorldPop modelled people) and households (Dukcapil KK) are kept
  in their own columns with their own unit and reference period;
* needs (SADD calculator estimates) have a different grain — one row per
  disaster, category and horizon — so they are **not** folded into one scalar
  per village. They are emitted as their own rows carrying the population and
  household context, or left without context when a source is missing.

A village is only present in the admin-code view when at least one source
contributes a value at that exact code. Ambiguous inputs (two population years
at the same code, two household periods at the same code) are *excluded* from
the view and reported with the reason, never averaged or summed.

Everything here reads published documents; it never writes to the store and
never invents a value. The result is a pure function of the published payload
hashes, so re-running on unchanged inputs is byte-identical.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from .export_csv import _write_csv
from .paths import iso_now
from .store import IntegrationStore

POPULATION = "fact_population"
HOUSEHOLDS = "fact_households"
NEEDS = "fact_needs"

ADM4 = "adm4"
ADM4_DIGITS = 10

#: Stable column order of the admin-code view. Deterministic order is part of
#: the reproducibility contract: the same inputs always produce the same file.
ADMIN_COLUMNS: tuple[str, ...] = (
    "admin_code",
    "granularity",
    "desa",
    "kecamatan",
    "kabupaten",
    "provinsi",
    "population_value",
    "population_unit",
    "population_source",
    "population_year",
    "population_status",
    "population_release",
    "households_value",
    "households_unit",
    "households_source",
    "households_period",
    "households_semester",
    "needs_rows",
    "join_status",
    "temporal_status",
)

NEEDS_COLUMNS: tuple[str, ...] = (
    "admin_code",
    "granularity",
    "adm0",
    "adm1",
    "adm2",
    "adm3",
    "adm4",
    "desa",
    "kecamatan",
    "kabupaten",
    "provinsi",
    "need_category",
    "need_item_label",
    "need_subgroup",
    "need_subgroup_label",
    "need_section",
    "need_value",
    "need_status",
    "need_unit",
    "need_calc_unit",
    "need_item_unit",
    "disaster_type",
    "horizon",
    "horizon_days",
    "fetched_at",
    "measure_kind",
    "need_source",
    "need_label_source",
    "need_scenario_id",
    "need_calculator_version",
    "need_payload_sha256",
    "baseline",
    "population_value",
    "population_year",
    "households_value",
    "households_period",
    "context_status",
)

@dataclass
class SourceIndex:
    """One source's published rows grouped by ``admin_code`` (adm4 only)."""

    dataset: str
    published: bool
    batch_id: str = ""
    payload_sha256: str = ""
    by_code: dict[str, list[dict]] = field(default_factory=dict)
    non_adm4: int = 0
    malformed: int = 0

    @property
    def rows(self) -> int:
        return sum(len(rows) for rows in self.by_code.values())


@dataclass
class IntegratedResult:
    """Everything the builder produced, plus the reasons it produced less."""

    records: list[dict] = field(default_factory=list)
    needs_records: list[dict] = field(default_factory=list)
    report: dict[str, Any] = field(default_factory=dict)

    @property
    def rows(self) -> int:
        return len(self.records)


def _index(dataset: str, document: Mapping[str, Any] | None) -> SourceIndex:
    """Group a published document's adm4 rows by ``admin_code``.

    Coarser granularities (adm1–adm3) cannot be joined to a village, so they are
    counted and dropped — a province total is never attributed to a desa.
    """
    if not document:
        return SourceIndex(dataset=dataset, published=False)
    meta = document.get("meta", {})
    index = SourceIndex(
        dataset=dataset,
        published=True,
        batch_id=str(meta.get("batch_id", "")),
        payload_sha256=str(meta.get("payload_sha256", "")),
    )
    for row in document.get("rows", []):
        code = str(row.get("admin_code", "")).strip().upper()
        granularity = row.get("granularity", "")
        if granularity != ADM4 or not code.startswith("ID") or len(code) != 2 + ADM4_DIGITS:
            index.non_adm4 += 1
            continue
        index.by_code.setdefault(code, []).append(dict(row))
    return index


def _single(rows: Sequence[dict]) -> dict | None:
    """Return the row when a code has exactly one; ``None`` when ambiguous."""
    return rows[0] if len(rows) == 1 else None


def _geo(registry: Any, code: str) -> dict[str, str]:
    """Registry identity for a code; blank fields when it is unknown."""
    if registry is None:
        return {"desa": "", "kecamatan": "", "kabupaten": "", "provinsi": ""}
    record = registry.get(code)
    if record is None:
        return {"desa": "", "kecamatan": "", "kabupaten": "", "provinsi": ""}
    return {
        "desa": record.desa,
        "kecamatan": record.kecamatan,
        "kabupaten": record.kabupaten,
        "provinsi": record.provinsi,
    }


def _population_block(row: Mapping[str, Any] | None) -> dict[str, Any]:
    if row is None:
        return {
            "population_value": "",
            "population_unit": "",
            "population_source": "",
            "population_year": "",
            "population_status": "",
            "population_release": "",
        }
    return {
        "population_value": row.get("value", ""),
        "population_unit": row.get("unit", ""),
        "population_source": row.get("source", ""),
        "population_year": row.get("year", ""),
        "population_status": row.get("population_status", ""),
        "population_release": row.get("release", ""),
    }


def _households_block(row: Mapping[str, Any] | None) -> dict[str, Any]:
    if row is None:
        return {
            "households_value": "",
            "households_unit": "",
            "households_source": "",
            "households_period": "",
            "households_semester": "",
        }
    return {
        "households_value": row.get("value", ""),
        "households_unit": row.get("unit", ""),
        "households_source": row.get("source", ""),
        "households_period": row.get("period", ""),
        "households_semester": row.get("semester", ""),
    }


def _temporal(pop: Mapping[str, Any] | None, hh: Mapping[str, Any] | None) -> str:
    """Compare the reference periods of the two scalar sources, if both exist."""
    if pop is None or hh is None:
        return "single_source"
    pop_year = str(pop.get("year", "")).strip()
    hh_period = str(hh.get("period", "")).strip()
    if not pop_year or not hh_period:
        return "unreported"
    return "compatible" if pop_year == hh_period else "differing_periods"


def _filter_period(rows: Sequence[dict], key: str, period: str | None) -> list[dict]:
    """Keep rows for one reference period; ``None`` keeps every row (ambiguous)."""
    if period is None:
        return list(rows)
    wanted = str(period).strip()
    return [r for r in rows if str(r.get(key, "")).strip() == wanted]


def build_integrated(
    store: IntegrationStore,
    registry: Any = None,
    *,
    population_year: str | None = None,
    households_period: str | None = None,
) -> IntegratedResult:
    """Join published population, households and needs on ``admin_code``.

    A source that publishes several reference periods for the same village is
    ambiguous: without an explicit ``population_year`` / ``households_period``
    the whole code is excluded rather than summed or averaged. Selecting a
    period is a deliberate operator decision, never a default.
    """
    registry = registry if registry is not None else store.registry
    pop_idx = _index(POPULATION, store.read_published(POPULATION))
    hh_idx = _index(HOUSEHOLDS, store.read_published(HOUSEHOLDS))
    need_idx = _index(NEEDS, store.read_published(NEEDS))

    codes = sorted(set(pop_idx.by_code) | set(hh_idx.by_code) | set(need_idx.by_code))
    records: list[dict] = []
    needs_records: list[dict] = []

    exclusions: dict[str, dict[str, int]] = {
        POPULATION: {"multiple_periods": 0, "coarse_only_dropped": 0},
        HOUSEHOLDS: {"multiple_periods": 0},
        NEEDS: {"multi_row_codes": 0},
    }
    exclusions[POPULATION]["coarse_only_dropped"] = pop_idx.non_adm4
    status_counts: dict[str, int] = {}
    temporal_counts: dict[str, int] = {}

    for code in codes:
        geo = _geo(registry, code)

        pop_rows = _filter_period(pop_idx.by_code.get(code, []), "year", population_year)
        pop = _single(pop_rows)
        if pop is None and len(pop_rows) > 1:
            exclusions[POPULATION]["multiple_periods"] += 1

        hh_rows = _filter_period(hh_idx.by_code.get(code, []), "period", households_period)
        hh = _single(hh_rows)
        if hh is None and len(hh_rows) > 1:
            exclusions[HOUSEHOLDS]["multiple_periods"] += 1

        need_rows = need_idx.by_code.get(code, [])
        if len(need_rows) > 1:
            exclusions[NEEDS]["multi_row_codes"] += 1

        pop_block = _population_block(pop)
        hh_block = _households_block(hh)

        parts = []
        if pop is not None:
            parts.append("population")
        if hh is not None:
            parts.append("households")
        if need_rows:
            parts.append("needs")
        join_status = "+".join(parts) if parts else "excluded"

        temporal = _temporal(pop, hh)

        if pop is not None or hh is not None:
            records.append(
                {
                    "admin_code": code,
                    "granularity": ADM4,
                    **geo,
                    **pop_block,
                    **hh_block,
                    "needs_rows": len(need_rows),
                    "join_status": join_status,
                    "temporal_status": temporal,
                }
            )
            status_counts[join_status] = status_counts.get(join_status, 0) + 1
            temporal_counts[temporal] = temporal_counts.get(temporal, 0) + 1

        for row in sorted(
            need_rows,
            key=lambda r: (
                str(r.get("disaster_type", "")),
                str(r.get("source", "")),
                str(r.get("section", "")),
                str(r.get("category_code", "")),
                str(r.get("subgroup_code", "")),
                str(r.get("horizon", "")),
            ),
        ):
            context = []
            if pop is not None:
                context.append("population")
            if hh is not None:
                context.append("households")
            value = row.get("value")
            needs_records.append(
                {
                    "admin_code": code,
                    "granularity": ADM4,
                    **{name: str(row.get(name) or "") for name in ("adm0", "adm1", "adm2", "adm3", "adm4")},
                    **geo,
                    "need_category": row.get("category_code", ""),
                    "need_item_label": row.get("item_label", ""),
                    "need_subgroup": row.get("subgroup_code", ""),
                    "need_subgroup_label": row.get("subgroup_label", ""),
                    "need_section": row.get("section", ""),
                    # A published value is kept exactly; an absent one stays
                    # empty (never 0) and is reported as unavailable.
                    "need_value": "" if value is None else value,
                    "need_status": "unavailable" if value is None else "available",
                    "need_unit": row.get("unit", ""),
                    "need_calc_unit": row.get("calc_unit", ""),
                    "need_item_unit": row.get("item_unit", ""),
                    "disaster_type": row.get("disaster_type", ""),
                    "horizon": row.get("horizon", ""),
                    "horizon_days": str(row.get("horizon_days")) if row.get("horizon_days") is not None else "",
                    "fetched_at": row.get("fetched_at", ""),
                    "measure_kind": row.get("measure_kind", ""),
                    "need_source": row.get("source", ""),
                    "need_label_source": row.get("label_source", ""),
                    "need_scenario_id": row.get("scenario_id", ""),
                    "need_calculator_version": row.get("calculator_version", ""),
                    "need_payload_sha256": row.get("source_payload_sha256", ""),
                    "baseline": row.get("baseline", ""),
                    "population_value": pop_block["population_value"],
                    "population_year": pop_block["population_year"],
                    "households_value": hh_block["households_value"],
                    "households_period": hh_block["households_period"],
                    "context_status": "+".join(context) if context else "needs_only",
                }
            )

    report = {
        "sources": {
            POPULATION: {
                "published": pop_idx.published,
                "batch_id": pop_idx.batch_id,
                "payload_sha256": pop_idx.payload_sha256,
                "adm4_rows": pop_idx.rows,
                "non_adm4_rows": pop_idx.non_adm4,
            },
            HOUSEHOLDS: {
                "published": hh_idx.published,
                "batch_id": hh_idx.batch_id,
                "payload_sha256": hh_idx.payload_sha256,
                "adm4_rows": hh_idx.rows,
                "non_adm4_rows": hh_idx.non_adm4,
            },
            NEEDS: {
                "published": need_idx.published,
                "batch_id": need_idx.batch_id,
                "payload_sha256": need_idx.payload_sha256,
                "adm4_rows": need_idx.rows,
                "non_adm4_rows": need_idx.non_adm4,
            },
        },
        "village_codes": len(codes),
        "admin_rows": len(records),
        "needs_rows": len(needs_records),
        "join_status": dict(sorted(status_counts.items())),
        "selected_periods": {
            "population_year": population_year,
            "households_period": households_period,
        },
        "temporal_status": dict(sorted(temporal_counts.items())),
        "exclusions": {k: {kk: vv for kk, vv in v.items() if vv} for k, v in exclusions.items()},
    }
    return IntegratedResult(records=records, needs_records=needs_records, report=report)


# --------------------------------------------------------------------------
# data-quality / coverage report
# --------------------------------------------------------------------------
def quality_report(
    store: IntegrationStore,
    registry: Any = None,
    *,
    population_year: str | None = None,
    households_period: str | None = None,
) -> dict[str, Any]:
    """Per-dataset quality plus the join feasibility of the three families.

    Counts are derived from the published payloads only. An unpublished dataset
    is reported as ``published: false`` with zero rows rather than an assumed
    national figure. ``periods`` lists every published reference period so the
    operator can see the choices before selecting one.
    """
    registry = registry if registry is not None else store.registry
    result = build_integrated(
        store,
        registry,
        population_year=population_year,
        households_period=households_period,
    )
    datasets: dict[str, Any] = {}
    for dataset in (POPULATION, HOUSEHOLDS, NEEDS):
        document = store.read_published(dataset)
        if not document:
            datasets[dataset] = {"published": False, "rows": 0}
            continue
        rows = document.get("rows", [])
        meta = document.get("meta", {})
        adm4 = [r for r in rows if r.get("granularity") == ADM4]
        units = sorted({str(r.get("unit", "")) for r in rows if r.get("unit")})
        periods = sorted(
            {str(r.get("period") or r.get("year") or "") for r in rows if (r.get("period") or r.get("year"))}
        )
        datasets[dataset] = {
            "published": True,
            "batch_id": meta.get("batch_id", ""),
            "rows": len(rows),
            "adm4_rows": len(adm4),
            "units": units,
            "periods": periods,
            "horizons": sorted({str(r.get("horizon", "")) for r in rows if r.get("horizon")}),
            "sources": sorted({str(r.get("source", "")) for r in rows if r.get("source")}),
            "needs_null_horizons": sum(
                1 for r in rows if r.get("horizon") and r.get("horizon_days") is None
            ),
        }
    return {
        "datasets": datasets,
        "join": result.report,
        "registry": {"codes": len(registry) if registry is not None else 0},
    }


# --------------------------------------------------------------------------
# deterministic export
# --------------------------------------------------------------------------
def export_integrated(
    store: IntegrationStore,
    destination: Any,
    *,
    needs_destination: Any = None,
    registry: Any = None,
    population_year: str | None = None,
    households_period: str | None = None,
) -> dict[str, Any]:
    """Write the admin-code view (and optionally the needs view) as CSV.

    Each file gets a sibling ``.meta.json`` sidecar recording source batch ids,
    payload hashes, row counts, the selected reference periods, column order and
    the output SHA-256 so a re-export on unchanged inputs is provably identical.
    """
    result = build_integrated(
        store,
        registry,
        population_year=population_year,
        households_period=households_period,
    )
    dest = Path(destination)
    stamps: dict[str, Any] = {}

    text = _write_csv(result.records, list(ADMIN_COLUMNS))
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8", newline="")

    admin_stamp = {
        "view": "integrated_admin",
        "csv": dest.name,
        "rows": len(result.records),
        "columns": list(ADMIN_COLUMNS),
        "sources": {
            dataset: {
                "batch_id": info["batch_id"],
                "payload_sha256": info["payload_sha256"],
                "published": info["published"],
            }
            for dataset, info in result.report["sources"].items()
        },
        "join_status": result.report["join_status"],
        "exclusions": result.report["exclusions"],
        "csv_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "exported_at": iso_now(),
        "selected_periods": result.report["selected_periods"],
    }
    dest.with_suffix(dest.suffix + ".meta.json").write_text(
        json.dumps(admin_stamp, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    stamps["admin"] = admin_stamp

    if needs_destination is not None:
        ndest = Path(needs_destination)
        ntext = _write_csv(result.needs_records, list(NEEDS_COLUMNS))
        ndest.parent.mkdir(parents=True, exist_ok=True)
        ndest.write_text(ntext, encoding="utf-8", newline="")
        needs_stamp = {
            "view": "integrated_needs",
            "csv": ndest.name,
            "rows": len(result.needs_records),
            "columns": list(NEEDS_COLUMNS),
            "sources": {
                dataset: {
                    "batch_id": info["batch_id"],
                    "payload_sha256": info["payload_sha256"],
                    "published": info["published"],
                }
                for dataset, info in result.report["sources"].items()
            },
            "csv_sha256": hashlib.sha256(ntext.encode("utf-8")).hexdigest(),
            "exported_at": iso_now(),
            "selected_periods": result.report["selected_periods"],
        }
        ndest.with_suffix(ndest.suffix + ".meta.json").write_text(
            json.dumps(needs_stamp, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        stamps["needs"] = needs_stamp

    return stamps
