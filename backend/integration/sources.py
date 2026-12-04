"""Dataset specifications and the source registry.

Each spec describes what a staged dataset must look like and what provenance
it must carry before it can be published. Specs contain **no standard values**
and **no measurement values** — only shape. This keeps the Phase 2a layer
neutral: it cannot invent population, household, or need numbers.

Measurements that must never be conflated are separate datasets with separate
primary keys and units:

======================  ===================  ==============================
dataset                 unit                 source class
======================  ===================  ==============================
``fact_population``     people / KK          ``worldpop`` / ``dukcapil``
``fact_households``     KK                   ``dukcapil``
``fact_needs``          per category unit    ``inalogpal_sadd``
======================  ===================  ==============================
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from .validation import PROVENANCE_CHECKS, normalize_admin_code


def _norm_text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _norm_lower(value: Any) -> str:
    return _norm_text(value).lower()


def normalize_source(value: Any) -> str:
    """Canonical ``source`` value used for every comparison and profile lookup."""
    return _norm_lower(value)


def _norm_unit(value: Any) -> str:
    return _norm_text(value).lower()


def _norm_period(value: Any) -> str:
    return _norm_text(value).upper()


def _norm_semester(value: Any) -> str:
    text = _norm_text(value).upper().replace(" ", "")
    return text  # S1 / S2 as published; not mapped to dates here


@dataclass(frozen=True)
class RowProvenance:
    """Per-row provenance profile that applies to one ``source``.

    ``required`` fields must be non-empty on every row of that source;
    ``enums`` pin a field to a fixed value set; ``validators`` run a named
    format check (see :data:`validation.PROVENANCE_CHECKS`) on present values.
    A field that is neither required nor constrained is optional and is never
    fabricated — absent stays absent.
    """

    required: tuple[str, ...] = ()
    enums: Mapping[str, frozenset[str]] = field(default_factory=dict)
    validators: tuple[str, ...] = ()

    def problems_for(self, row: Mapping[str, Any]) -> list[str]:
        """Return human-readable row-level provenance problems (empty = ok)."""
        problems: list[str] = []
        for key in self.required:
            value = row.get(key)
            if value is None or str(value).strip() == "":
                problems.append(f"missing required field '{key}'")
        for key, allowed in self.enums.items():
            value = row.get(key)
            if value is None or not str(value).strip():
                continue
            if str(value).strip().lower() not in allowed:
                problems.append(f"'{key}'={value!r} not in {sorted(allowed)}")
        # A validator may be level-aware (an identity proof names as many levels
        # as the row is published at); give it the row's own granularity rather
        # than letting it assume a village.
        level = str(row.get("granularity") or row.get("admin_level") or "").strip()
        for key in self.validators:
            value = row.get(key)
            if value is None or not str(value).strip():
                continue
            check = PROVENANCE_CHECKS[key]
            try:
                message = check(value, level) if key in _LEVEL_AWARE_CHECKS else check(value)
            except TypeError:
                message = check(value)
            if message:
                problems.append(f"'{key}' {message}")
        return problems

    def as_meta(self) -> dict:
        meta: dict[str, Any] = {
            "required": list(self.required),
            "enums": {key: sorted(values) for key, values in self.enums.items()},
        }
        if self.validators:
            meta["validators"] = list(self.validators)
        return meta


#: Validators whose contract depends on the row's admin level.
_LEVEL_AWARE_CHECKS: frozenset[str] = frozenset({"identity_evidence"})

#: Admin levels a fallback SADD row may be published at, finest first. The
#: stored order *is* the fallback order (village -> kecamatan -> kabupaten ->
#: provinsi) and the allocation guard: index 0 is a village and only a village.
NEEDS_GEO_LEVELS: tuple[str, ...] = ("adm4", "adm3", "adm2", "adm1")
@dataclass(frozen=True)
class DatasetSpec:
    """Shape contract for one staged dataset."""

    name: str
    description: str
    primary_key: tuple[str, ...]
    geo_levels: tuple[str, ...]
    required_text: tuple[str, ...] = ()
    numeric: dict[str, tuple[str, float]] = field(default_factory=dict)
    normalizers: dict[str, Callable[[Any], Any]] = field(default_factory=dict)
    allowed_values: dict[str, frozenset[str]] = field(default_factory=dict)
    expected_unit: str | None = None
    provenance_required: tuple[str, ...] = (
        "source",
        "dataset_version",
        "importer",
    )
    provenance_enums: dict[str, frozenset[str]] = field(default_factory=dict)
    # Per-source row contract; keyed by normalized ``source``. Empty means no
    # row-level provenance is enforced (households/needs are unaffected).
    row_provenance: dict[str, RowProvenance] = field(default_factory=dict)
    # A dataset whose unit follows a row field (impact: KK vs people) declares
    # the field and its legal unit per value; ``expected_unit`` stays ``None``.
    unit_by_field: str = ""
    unit_map: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        missing = set(self.primary_key) - {"admin_code"} - set(self.required_text) - set(self.numeric)
        if missing:
            raise ValueError(f"{self.name}: primary key fields not validated: {sorted(missing)}")
        if not self.geo_levels:
            raise ValueError(f"{self.name}: geo_levels must not be empty")


POPULATION = DatasetSpec(
    name="fact_population",
    description=(
        "Residents in an area. WorldPop is a spatial model estimate; Dukcapil "
        "may publish an administrative count. Both are stored as separate rows "
        "keyed by source, never merged."
    ),
    primary_key=("admin_code", "source", "year"),
    geo_levels=("adm4", "adm3", "adm2", "adm1"),
    required_text=("source",),
    numeric={"year": ("int", 1900), "value": ("number", 0.0)},
    normalizers={"source": _norm_lower, "unit": _norm_unit},
    allowed_values={
        "source": frozenset({"worldpop", "dukcapil", "sadd_reference"}),
    },
    expected_unit="people",
    provenance_enums={
        "source": frozenset({"worldpop", "dukcapil", "sadd_reference"}),
    },
    row_provenance={
        # WorldPop publishes modelled estimates only, so ``measured`` is not a
        # legal status for this source and a derived value cannot forge a row.
        "worldpop": RowProvenance(
            required=(
                "release",
                "retrieved_at_utc",
                "endpoint",
                "response_sha256",
                "geometry_sha256",
                "boundary_vintage",
                "population_status",
            ),
            enums={"population_status": frozenset({"estimated"})},
            validators=(
                "retrieved_at_utc",
                "response_sha256",
                "geometry_sha256",
                "endpoint",
                "release",
                "boundary_vintage",
            ),
        ),
    },
)

HOUSEHOLDS = DatasetSpec(
    name="fact_households",
    description=(
        "Registered household (KK) counts from Dukcapil aggregate publications. "
        "KK is not population; this dataset never carries people."
    ),
    primary_key=("admin_code", "period", "semester", "source"),
    geo_levels=("adm4", "adm3", "adm2"),
    required_text=("source", "period", "semester"),
    numeric={"value": ("int", 0)},
    normalizers={
        "source": _norm_lower,
        "period": _norm_period,
        "semester": _norm_semester,
        "unit": _norm_unit,
    },
    allowed_values={"source": frozenset({"dukcapil"})},
    expected_unit="kk",
    provenance_enums={"source": frozenset({"dukcapil"})},
)

#: Coordinate-reference space of every calculator feature value. Item units are
#: declared per item (``services.itemized_logistics.CALC_ITEMS``); this dataset's
#: ``unit`` names the *space* so a reader cannot mistake a need for a measurement.
CALC_UNIT = "calc_unit"

NEEDS = DatasetSpec(
    name="fact_needs",
    description=(
        "Disaster-scoped requirement estimate (demand), never warehouse "
        "inventory and never confirmed assistance. Two calculation engines may "
        "contribute rows, kept apart by ``source``: ``inalogpal_sadd`` (the "
        "publisher's estimator, operator-exported) and ``sdss_calculator`` (the "
        "17-item SDSS model/fallback run over published village measurements)."
    ),
    # ``section`` keeps the calculator's derived estimate (``estimasi``) and the
    # operator's Data Real entry (``bencana``) apart even when they share a
    # horizon; ``subgroup_code`` keeps the demographic split of one item (the
    # SADD estimator returns a row per affected group) from colliding.
    primary_key=(
        "admin_code",
        "disaster_type",
        "category_code",
        "subgroup_code",
        "section",
        "source",
        "fetched_at",
    ),
    geo_levels=NEEDS_GEO_LEVELS,
    required_text=(
        "disaster_type",
        "category_code",
        "subgroup_code",
        "section",
        "source",
        "fetched_at",
    ),
    numeric={"value": ("number", 0.0)},
    normalizers={
        "source": _norm_lower,
        "unit": _norm_unit,
        "category_code": _norm_text,
        "subgroup_code": _norm_text,
        "section": _norm_lower,
    },
    allowed_values={"source": frozenset({"inalogpal_sadd", "sdss_calculator"})},
    provenance_enums={"source": frozenset({"inalogpal_sadd", "sdss_calculator"})},
    row_provenance={
        # A calculated row must name the scenario and code that produced it, so
        # an assumption can never look like an observation.
        "sdss_calculator": RowProvenance(
            required=(
                "scenario_id",
                "calculator_version",
                "measure_kind",
                "label_source",
            ),
            enums={
                "section": frozenset({"komputasi"}),
                "measure_kind": frozenset({"calculated"}),
                "label_source": frozenset({"model", "fallback"}),
            },
        ),
        # An operator-exported SADD row must declare which of the two response
        # sections it came from and carry a full SHA-256 of the saved payload, so
        # a computed estimate can never pose as an operator Data Real entry and
        # every row can be re-derived from the preserved original file. It must
        # also carry the proof that ties its ``admin_code`` to the Kemendagri
        # region it was published for; the proof names as many levels as the row
        # is published at (a village still names all four), because the two
        # numbering systems diverge below the province segment.
        "inalogpal_sadd": RowProvenance(
            required=(
                "section",
                "measure_kind",
                "source_payload_sha256",
                "horizon",
                "item_label",
                "identity_evidence",
            ),
            enums={
                "section": frozenset({"estimasi", "bencana"}),
                "measure_kind": frozenset({"calculator_estimate", "reported_need"}),
            },
            validators=("source_payload_sha256", "identity_evidence"),
        ),
    },
)

#: ``measure_kind`` values an impact row may carry. These are the evidence
#: vocabulary's measures (``integration.evidence.IMPACT_MEASURES``); the class
#: token ``affected_impact`` lives in ``evidence_class``, not here, because
#: ``ImpactLedger`` reads the measure from ``measure_kind``.
IMPACT_MEASURES: tuple[str, ...] = ("affected_households", "affected_people")
IMPACT_CLASS = "affected_impact"

IMPACT = DatasetSpec(
    name="fact_impact",
    description=(
        "Adopted per-village disaster-impact observations (affected KK or "
        "affected people) from an authoritative reporting source. Never the "
        "Dukcapil administrative KK total, never a CNN prediction, never an "
        "SADD estimate: those live in other datasets/columns."
    ),
    # One village, one event, one measure, one reporting record. Two records for
    # the same (village, event, measure) are two observations and stay separate
    # rows; ``ImpactLedger.select`` decides whether they agree.
    primary_key=(
        "admin_code",
        "disaster_event_id",
        "measure_kind",
        "reporting_date",
        "record_id",
        "source",
    ),
    geo_levels=("adm4",),
    required_text=(
        "disaster_event_id",
        "reporting_date",
        "measure_kind",
        "evidence_class",
        "source",
        "record_id",
        "source_record_sha256",
    ),
    numeric={"value": ("number", 0.0)},
    normalizers={"source": _norm_lower, "measure_kind": _norm_lower},
    unit_by_field="measure_kind",
    unit_map={"affected_households": "kk", "affected_people": "people"},
    provenance_required=("source", "dataset_version", "importer", "publisher"),
    provenance_enums={"source": frozenset({"bnpb_dibi", "field_survey", "verified_record"})},
    row_provenance={
        # The row must classify as adopted impact, name its measure and the unit
        # that measure is published in, and keep the full record identity
        # (event, date, observation window, record id) plus the SHA-256 of the
        # record it was transcribed from.
        source: RowProvenance(
            required=(
                "measure_kind",
                "unit",
                "disaster_event_id",
                "reporting_date",
                "observation_period",
                "record_id",
                "source_record_sha256",
            ),
            enums={
                "evidence_class": frozenset({IMPACT_CLASS}),
                "measure_kind": frozenset(IMPACT_MEASURES),
            },
            validators=("source_record_sha256", "reporting_date", "observation_period"),
        )
        for source in ("bnpb_dibi", "field_survey", "verified_record")
    },
)

IMPACT_KABUPATEN = DatasetSpec(
    name="fact_impact_kabupaten",
    description=(
        "Adopted kabupaten-level (adm2) disaster-impact aggregates from an "
        "authoritative reporting source. One row is one (kabupaten, event, "
        "measure) figure as the source published it; it is never a village "
        "figure and must never be split down to desa rows. Village-level "
        "impact lives in ``fact_impact``."
    ),
    # Same record identity as ``fact_impact``; only the geography level of
    # ``admin_code`` differs, so the two datasets occupy separate key spaces.
    primary_key=(
        "admin_code",
        "disaster_event_id",
        "measure_kind",
        "reporting_date",
        "record_id",
        "source",
    ),
    geo_levels=("adm2",),
    required_text=(
        "disaster_event_id",
        "reporting_date",
        "measure_kind",
        "evidence_class",
        "source",
        "record_id",
        "source_record_sha256",
    ),
    numeric={"value": ("number", 0.0)},
    normalizers={"source": _norm_lower, "measure_kind": _norm_lower},
    unit_by_field="measure_kind",
    unit_map={"affected_households": "kk", "affected_people": "people"},
    provenance_required=("source", "dataset_version", "importer", "publisher"),
    provenance_enums={"source": frozenset({"bnpb_dibi", "field_survey", "verified_record"})},
    row_provenance={
        source: RowProvenance(
            required=(
                "measure_kind",
                "unit",
                "disaster_event_id",
                "reporting_date",
                "observation_period",
                "record_id",
                "source_record_sha256",
            ),
            enums={
                "evidence_class": frozenset({IMPACT_CLASS}),
                "measure_kind": frozenset(IMPACT_MEASURES),
            },
            validators=("source_record_sha256", "reporting_date", "observation_period"),
        )
        for source in ("bnpb_dibi", "field_survey", "verified_record")
    },
)


DATASETS: dict[str, DatasetSpec] = {
    POPULATION.name: POPULATION,
    HOUSEHOLDS.name: HOUSEHOLDS,
    IMPACT.name: IMPACT,
    NEEDS.name: NEEDS,
    IMPACT_KABUPATEN.name: IMPACT_KABUPATEN,
}
# Access status carried into audit headers so a reader never assumes a source
# is available just because a spec exists.
SOURCE_ACCESS: dict[str, str] = {
    "worldpop": "VERIFIED",
    "dukcapil": "REQUIRES AUTHORIZATION",
    "inalogpal_sadd": "REQUIRES AUTHORIZATION",
    "sadd_reference": "REQUIRES AUTHORIZATION",
    # Derived from the store, not acquired: reproducible from published inputs.
    "sdss_calculator": "DERIVED",
    # Per-village impact is published by the agency that recorded the event;
    # nothing here fetches it.
    "bnpb_dibi": "REQUIRES AUTHORIZATION",
    "field_survey": "OPERATOR-RECORDED",
    "verified_record": "OPERATOR-RECORDED",
}


def get_spec(name: str) -> DatasetSpec:
    try:
        return DATASETS[name]
    except KeyError as exc:
        raise ValueError(f"unknown dataset {name!r}; known: {sorted(DATASETS)}") from exc


def check_provenance(spec: DatasetSpec, provenance: Mapping[str, Any]) -> list[str]:
    """Return human-readable provenance problems (empty means acceptable)."""
    problems: list[str] = []
    for key in spec.provenance_required:
        value = provenance.get(key)
        if value is None or str(value).strip() == "":
            problems.append(f"provenance field '{key}' is required")
    for key, allowed in spec.provenance_enums.items():
        value = provenance.get(key)
        if value is not None and str(value).strip():
            if str(value).strip().lower() not in allowed:
                problems.append(
                    f"provenance '{key}'={value!r} not in {sorted(allowed)}"
                )
    if spec.expected_unit:
        unit = provenance.get("unit")
        if unit is not None and str(unit).strip().lower() != spec.expected_unit:
            problems.append(
                f"unit {unit!r} does not match dataset unit {spec.expected_unit!r}"
            )
    return problems


def normalize_row(spec: DatasetSpec, row: Mapping[str, Any]) -> dict:
    """Best-effort normalization without validation; used for key extraction."""
    out = dict(row)
    if "admin_code" in row:
        out["admin_code"] = normalize_admin_code(row.get("admin_code"))
    for key, func in spec.normalizers.items():
        out[key] = func(row.get(key))
    return out


def primary_key_of(spec: DatasetSpec, row: Mapping[str, Any]) -> tuple:
    normalized = normalize_row(spec, row)
    return tuple(normalized.get(k) for k in spec.primary_key)

def row_provenance_for(spec: DatasetSpec, row: Mapping[str, Any]) -> RowProvenance | None:
    """Return the row contract for ``row``'s source, or ``None`` when unenforced."""
    if not spec.row_provenance:
        return None
    return spec.row_provenance.get(normalize_source(row.get("source")))
