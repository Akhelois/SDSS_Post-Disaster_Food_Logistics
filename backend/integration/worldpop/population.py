"""WorldPop API v3 ``/population`` adapter for a desa the ``/batch`` path isolates.

Phase 2c addition. ``planner.plan_batches`` isolates any desa whose geometry
exceeds ``max_vertices`` (50,000). Exactly one desa in the national boundary
file exceeds it: ``ID6403120001`` (Sepatin, Kutai Kartanegara) — 68,824
vertices across 28 **disjoint** parts (0 overlaps, verified geometrically).

**Processing path, not a new measurement.** Every row this module yields is an
ordinary ``fact_population`` row with ``source="worldpop"`` at catalogue release
``R2025A v1.0``. Provenance carries ``endpoint=/population`` and a
``derivation`` label so the processing path stays identifiable against
``/batch``. Nothing here invents, interpolates, extrapolates, or relabels a
value; a year the API does not return stays missing.

Contract (live ``/v3/openapi.json`` and ``/v3/health``, read 2026-11-26):

* ``geojson``: Polygon, MultiPolygon, Feature, or FeatureCollection (EPSG:4326).
* Exactly one of ``year`` (int) and ``years`` (list of 1-16 distinct years).
* ``total_population`` is the people in the polygon *union*. Per-part
  ``polygons[]`` numbers overlap-count when parts overlap, so a per-part sum is
  only exact for **disjoint** parts — which is why :func:`plan_part_chunks`
  refuses to combine unless the caller asserts disjointness.
* A ``skipped`` part is a degenerate ring with no area, reported as 0; it is an
  empty part, never a "missing population".
* ``limits.max_vertices = 50000`` is a global request limit, not a ``/batch``
  one, so Sepatin's 68,824 vertices cannot be sent in a single call either.
  The workable path is therefore **chunked**: split the 28 parts into groups
  that each stay under the limit, request each group, and sum the union totals
  — exact precisely because the parts are disjoint.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping, Sequence

from . import identity
from .client import HttpTransport, RateLimited, _short, classify_quota
from .planner import (
    CLIENT_PIXEL_BUDGET,
    MAX_BODY_BYTES,
    MIN_PART_SIZE,
    PIXELS_PER_KM2,
    SERVER_PIXEL_CAP,
    estimated_body_bytes,
    pixels_for,
)

ENDPOINT = "https://api.worldpop.org/v3/population"
DERIVATION_SINGLE = "multipart-geometry"
DERIVATION_CHUNKED = "disjoint-part-chunks"

# Documented request shape (``/v3/health`` + ``/v3/openapi.json``), plus the
# client-side cost model the planner already packs ``/batch`` requests with
# (``CLIENT_PIXEL_BUDGET`` = 200 M against the documented 250 M server cap).
MAX_VERTICES = 50_000
MAX_PARTS = 1_000
MAX_YEARS = 16
MIN_YEAR = 2015
MAX_YEAR = 2030


class PopulationError(ValueError):
    """A ``/population`` request or response breaks the contract."""


class CoverageError(PopulationError):
    """The response is missing, extra, or misaligned relative to the request."""


class DisjointnessError(PopulationError):
    """Per-part totals were combined without a verified-disjoint assertion."""


class GeometryError(PopulationError):
    """A stored geometry cannot be submitted as-is (unparseable/empty/invalid)."""


class InvalidResponseError(PopulationError):
    """A 200 body is not a ``/population`` response at all."""


class RequestBudgetError(PopulationError):
    """One request cannot be made under the client's own limits.

    Raised before the request is built, so an oversized body is never sent. A
    single year that alone exceeds a limit has no supported request shape left;
    failing here keeps the reason on the record instead of hiding it behind a
    server 413.
    """

    def __init__(self, year: int, pixels: int, body_bytes: int, *, reasons: Mapping[str, Any]):
        self.year = int(year)
        self.pixels = int(pixels)
        self.body_bytes = int(body_bytes)
        self.reasons = dict(reasons)
        detail = ", ".join(f"{k}={v}" for k, v in sorted(self.reasons.items())) or "no detail"
        super().__init__(
            f"year {self.year} cannot be requested within the client limits "
            f"({self.pixels} pixels, {self.body_bytes} body bytes; {detail})"
        )


class PartialFailureError(PopulationError):
    """Some requests for one desa resolved while others failed.

    The resolved observations travel with the failure (:attr:`outcomes`) so the
    runner can record per-year statuses instead of discarding a part's work.
    """

    outcomes: tuple[Observation, ...] = ()
    failures: tuple[tuple[int, tuple[int, ...], PopulationError], ...] = ()


@dataclass(frozen=True)
class RequestMetrics:
    """The client-side cost of one would-be ``/population`` request."""

    years: tuple[int, ...]
    vertices: int
    pixels: int
    estimated_body_bytes: int
    body_bytes: int

    @property
    def body_upper_bound(self) -> int:
        return max(self.estimated_body_bytes, self.body_bytes)


@dataclass(frozen=True)
class _RequestCost:
    """Minimal :class:`~.planner.FeatureFact` surface the cost model reads.

    ``pixels_for`` and ``estimated_body_bytes`` (the planner's own cost model)
    accept anything carrying these two attributes, so the fallback is costed by
    exactly the arithmetic that decides ``/batch`` packing.
    """

    vertex_count: int
    pixel_cost: float


@dataclass(frozen=True)
class Feature:
    """One desa submission: code, GeoJSON geometry, its provenance hash, parts."""

    adm4: str
    geometry: Mapping[str, Any]
    geometry_sha256: str
    parts: tuple[Mapping[str, Any], ...] = ()

@dataclass(frozen=True)
class GeometryEvidence:
    """Offline geometric facts about one desa submission, without any API call.

    Every value is measured from the stored boundary geometry, so a chunk plan
    is auditable before it is ever sent: the part count, the vertex total, the
    pairwise overlap area (which must be exactly zero for a per-part sum to be
    exact), and the planned chunks.
    """

    adm4: str
    geometry_sha256: str
    type: str
    vertex_count: int
    part_count: int
    overlap_area: float
    is_valid: bool
    chunks: tuple[Mapping[str, Any], ...] = ()

    @property
    def disjoint(self) -> bool:
        return self.overlap_area == 0.0

    @property
    def chunk_count(self) -> int:
        return len(self.chunks) if self.chunks else 1

    @property
    def chunkable(self) -> bool:
        """True when the geometry can be sent (whole or chunked) without loss."""
        if self.vertex_count <= MAX_VERTICES:
            return True
        return bool(self.chunks) and sum(
            len(c["coordinates"]) for c in self.chunks
        ) == self.part_count



@dataclass(frozen=True)
class Observation:
    """One accepted 200 response body for one request geometry at ``years``."""

    values: Mapping[int, float | None]
    data_source: str
    area_km2: float
    response_sha256: str
    retrieved_at: datetime
    request_id: str | None = None
    skipped_parts: int = 0


@dataclass(frozen=True)
class DesaPopulation:
    """The desa-level result: per-year totals plus all contributing responses."""

    adm4: str
    geometry_sha256: str
    derivation: str
    values: Mapping[int, float | None]
    observations: tuple[Observation, ...] = field(default_factory=tuple)

    @property
    def response_sha256(self) -> str:
        """Deterministic digest over the contributing response bodies."""
        blob = "\n".join(o.response_sha256 for o in self.observations)
        return identity.sha256_bytes(blob.encode("utf-8"))

    @property
    def skipped_parts(self) -> int:
        return sum(o.skipped_parts for o in self.observations)

    def provenance(self, release: identity.Release, *, valid_on: str) -> dict[str, Any]:
        """Per-year provenance block; identifies this processing path."""
        first = self.observations[0]
        block = identity.row_provenance(
            release,
            retrieved_at=first.retrieved_at,
            response_sha=self.response_sha256,
            geometry_sha=self.geometry_sha256,
            valid_on=valid_on,
            request_id=first.request_id,
        )
        block["endpoint"] = ENDPOINT
        block["derivation"] = self.derivation
        return block

    def document_provenance(self, release: identity.Release) -> dict:
        """Dataset metadata for a batch built from the ``/population`` path.

        Delegates the release/licence/catalogue fields to
        :meth:`identity.Release.document_provenance`, declaring this module's
        endpoint as the acquisition path so the document never misattributes
        ``/batch`` to a ``/population``-sourced row.
        """
        return release.document_provenance(acquisition_endpoints=[ENDPOINT])

    def rows(self, release: identity.Release, *, valid_on: str) -> list[dict]:
        """``fact_population`` rows for every year with a number (mains non-null)."""
        provenance = self.provenance(release, valid_on=valid_on)
        out: list[dict] = []
        for year in sorted(self.values):
            value = self.values[year]
            if value is None:
                continue
            out.append(
                {
                    "adm4": self.adm4,
                    "year": int(year),
                    "value": float(value),
                    "source": "worldpop",
                    "unit": "people",
                    **provenance,
                }
            )
        return out


# --------------------------------------------------------------------------
# request building
# --------------------------------------------------------------------------
def validate_years(years: Sequence[int]) -> tuple[int, ...]:
    distinct = tuple(sorted({int(y) for y in years}))
    if not distinct:
        raise PopulationError("at least one year is required")
    if len(distinct) > MAX_YEARS:
        raise PopulationError(f"{len(distinct)} years exceeds the {MAX_YEARS} limit")
    for year in distinct:
        if year < MIN_YEAR or year > MAX_YEAR:
            raise PopulationError(f"year {year} outside {MIN_YEAR}-{MAX_YEAR}")
    return distinct


def build_request_body(geometry: Mapping[str, Any], years: Sequence[int]) -> bytes:
    """Deterministic JSON body for ``/population``; validates before serialising."""
    years = validate_years(years)
    if not isinstance(geometry, Mapping):
        raise PopulationError("geometry is not an object")
    payload = {"geojson": dict(geometry), "years": list(years)}
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def vertex_count(geometry: Mapping[str, Any]) -> int:
    """Vertices in a Polygon/MultiPolygon/Feature/FeatureCollection geometry."""
    kind = geometry.get("type")
    if kind == "Feature":
        return vertex_count(geometry.get("geometry") or {})
    if kind == "FeatureCollection":
        return sum(vertex_count(f) for f in geometry.get("features", []) if isinstance(f, Mapping))
    if kind == "MultiPolygon":
        return sum(_ring_vertices(poly) for poly in geometry.get("coordinates", []))
    if kind == "Polygon":
        return _ring_vertices(geometry.get("coordinates", []))
    raise PopulationError(f"unsupported GeoJSON type {kind!r}")


def _ring_vertices(polygon: Any) -> int:
    if not isinstance(polygon, (list, tuple)):
        return 0
    return sum(len(ring) for ring in polygon if isinstance(ring, (list, tuple)))


def part_count(geometry: Mapping[str, Any]) -> int:
    kind = geometry.get("type")
    if kind == "Feature":
        return part_count(geometry.get("geometry") or {})
    if kind == "FeatureCollection":
        return sum(part_count(f) for f in geometry.get("features", []) if isinstance(f, Mapping))
    if kind == "MultiPolygon":
        return len(geometry.get("coordinates", []))
    if kind == "Polygon":
        return 1
    raise PopulationError(f"unsupported GeoJSON type {kind!r}")


# --------------------------------------------------------------------------
# chunk planning for the single over-limit desa
# --------------------------------------------------------------------------
def plan_part_chunks(
    geometry: Mapping[str, Any],
    *,
    max_vertices: int = MAX_VERTICES,
    max_pixels: int | None = None,
    adm4: str = "",
) -> list[dict]:
    """Split a MultiPolygon into deterministic MultiPolygon chunks under the caps.

    Each part is placed whole, in original order, into the current chunk while
    the chunk stays within ``max_vertices`` and — when given — within
    ``max_pixels`` for the years the caller intends to request in one call. The
    pixel cap matters because ``MIN_PART_SIZE`` floors the cost of *every* part:
    a desa with many tiny parts is over budget on part count alone, which the
    vertex cap cannot see. A single part larger than either cap is a hard error:
    this adapter never simplifies a boundary, because simplification would
    change area and therefore the modelled count.
    """
    if geometry.get("type") != "MultiPolygon":
        raise PopulationError("chunk planning is only defined for a MultiPolygon")
    parts = geometry.get("coordinates", [])
    if len(parts) > MAX_PARTS:
        raise PopulationError(f"{len(parts)} parts exceeds the {MAX_PARTS} limit")

    chunks: list[list[Any]] = []
    current: list[Any] = []
    current_verts = 0
    current_pixels = 0
    for index, part in enumerate(parts):
        verts = _ring_vertices(part)
        if verts > max_vertices:
            raise PopulationError(
                f"part {index} has {verts} vertices, over the {max_vertices} cap; "
                "refusing to simplify the boundary"
            )
        part_pixels = 0
        if max_pixels is not None:
            single = {"type": "MultiPolygon", "coordinates": [part]}
            part_pixels = int(math.ceil(_geo_part_cost(single, adm4)))
            if part_pixels > max_pixels:
                raise RequestBudgetError(
                    0,
                    part_pixels,
                    0,
                    reasons={"pixels": max_pixels},
                )
        if current and (
            current_verts + verts > max_vertices
            or (max_pixels is not None and current_pixels + part_pixels > max_pixels)
        ):
            chunks.append(current)
            current, current_verts, current_pixels = [], 0, 0
        current.append(part)
        current_verts += verts
        current_pixels += part_pixels
    if current:
        chunks.append(current)
    return [
        {"type": "MultiPolygon", "coordinates": chunk} for chunk in chunks
    ]


def _split_for_body(chunk: Mapping[str, Any], years: Sequence[int]) -> list[dict]:
    """Split ``chunk`` by parts until one year's body fits ``MAX_BODY_BYTES``.

    The planner's byte estimate is deliberately cheap; the exact serialised
    body of a many-part MultiPolygon can exceed it, so each chunk is measured
    on its real body. Parts are never merged here and never simplified, so the
    split stays disjoint and lossless.
    """
    parts = list(chunk.get("coordinates", []))
    # Cost the split at a single year: year packing is ``plan_requests``' job,
    # so this recursion must not depend on how many years were requested.
    probe = request_metrics(chunk, years[:1])
    if len(parts) <= 1 or probe.body_upper_bound <= MAX_BODY_BYTES:
        return [dict(chunk)]
    middle = len(parts) // 2
    out: list[dict] = []
    for half in (parts[:middle], parts[middle:]):
        out.extend(
            _split_for_body({"type": "MultiPolygon", "coordinates": half}, years)
        )
    return out


def plan_budget_chunks(
    geometry: Mapping[str, Any], years: Sequence[int], *, adm4: str = ""
) -> list[dict]:
    """Parts of ``geometry`` that each fit one request for **one** year.

    The pixel budget is applied per request, and every request this function
    sizes carries exactly one year: the year count is *not* divided out here,
    because the body limit does not scale with years — a chunk that is legal
    for the whole pixel budget at one year can still be too large a body at
    six. Each chunk is therefore measured against ``CLIENT_PIXEL_BUDGET`` for a
    single year, and the year dimension is split afterwards by
    :func:`plan_requests`, which costs every emitted request against both
    limits before it is sent.

    The vertex cap and the exact body size are enforced per chunk too. A part
    that alone exceeds the pixel budget has no request shape left and raises
    :class:`RequestBudgetError` rather than being simplified.
    """
    validate_years(years)
    chunks = plan_part_chunks(
        geometry, max_vertices=MAX_VERTICES, max_pixels=CLIENT_PIXEL_BUDGET, adm4=adm4
    )
    fitted: list[dict] = []
    for chunk in chunks:
        fitted.extend(_split_for_body(chunk, years))
    return fitted

# --------------------------------------------------------------------------
# request planning: every request is costed and re-checked before it is sent
# --------------------------------------------------------------------------
def _geo_part_cost(geometry: Mapping[str, Any], adm4: str) -> float:
    """Geodesic pixel cost of one submitted geometry, by the planner's model.

    WorldPop bills the raster covering the union of the submitted polygons; an
    outer ring's bounding box bounds that union from above, so summing it per
    *disjoint* part is never below the real charge. A degenerate part (no
    area) costs one ``MIN_PART_SIZE`` grid, matching ``FeatureFact.pixel_cost``.
    This is the one geometry measurement the adapter takes from the stored
    boundary rather than from the API: it sizes a request before it is sent.
    """
    from pyproj import Geod
    from shapely.geometry import shape

    try:
        geom = shape(geometry)
    except (AttributeError, TypeError, ValueError) as exc:
        raise GeometryError(f"{adm4}: submitted geometry cannot be parsed") from exc
    if geom.is_empty:
        raise GeometryError(f"{adm4}: submitted geometry is empty")
    geod = Geod(ellps="WGS84")
    bounds = geom.bounds
    if geom.geom_type in ("Polygon", "MultiPolygon") and len(bounds) == 4:
        lon0, lat0, lon1, lat1 = bounds
        if lon1 > lon0 and lat1 > lat0:
            area, _perimeter = geod.polygon_area_perimeter(
                [lon0, lon1, lon1, lon0], [lat0, lat0, lat1, lat1]
            )
            area_km2 = abs(float(area)) / 1_000_000.0
            return max(float(MIN_PART_SIZE), area_km2 * PIXELS_PER_KM2)
    if not geom.is_valid:
        raise GeometryError(f"{adm4}: submitted geometry is invalid")
    area_km2 = abs(geod.geometry_area_perimeter(geom)[0]) / 1_000_000.0
    return max(float(MIN_PART_SIZE), area_km2 * PIXELS_PER_KM2)


def request_metrics(
    geometry: Mapping[str, Any], years: Sequence[int], *, adm4: str = ""
) -> RequestMetrics:
    """Exact client-side cost of ``geometry`` at ``years`` as one request.

    ``body_bytes`` is measured on the real serialised body, so the body check
    is exact rather than an estimate; ``pixels`` uses the planner's own cost
    model (box-bounded, hence never under-reported).
    """
    subset = validate_years(years)
    cost = _RequestCost(
        vertex_count=vertex_count(geometry), pixel_cost=_geo_part_cost(geometry, adm4)
    )
    return RequestMetrics(
        years=subset,
        vertices=cost.vertex_count,
        pixels=pixels_for([cost], subset),
        estimated_body_bytes=estimated_body_bytes([cost], subset),
        body_bytes=len(build_request_body(geometry, subset)),
    )


def budget_reasons(metrics: RequestMetrics) -> dict[str, int]:
    """Which client limits ``metrics`` breaks (empty means it may be sent)."""
    reasons: dict[str, int] = {}
    if metrics.pixels > CLIENT_PIXEL_BUDGET:
        reasons["pixels"] = CLIENT_PIXEL_BUDGET
    if metrics.pixels > SERVER_PIXEL_CAP:
        reasons["server_pixels"] = SERVER_PIXEL_CAP
    if metrics.body_upper_bound > MAX_BODY_BYTES:
        reasons["body_bytes"] = MAX_BODY_BYTES
    return reasons


def plan_requests(
    geometry: Mapping[str, Any],
    years: Sequence[int],
    *,
    adm4: str = "",
) -> list[tuple[int, ...]]:
    """Deterministic year chunks that each fit the client's own request limits.

    Years are tried in ascending order and packed greedily: a year joins the
    current chunk only when the exact cost of that chunk (pixels and the real
    serialised body) still fits. Every emitted chunk is re-checked on its own,
    so no oversized request is ever built. A single year that cannot fit is a
    :class:`RequestBudgetError` carrying the measured reason — never a silent
    server 413, and never a simplification of the boundary.
    """
    ordered = validate_years(years)
    chunks: list[tuple[int, ...]] = []
    current: list[int] = []
    for year in ordered:
        candidate = (*current, year)
        metrics = request_metrics(geometry, candidate, adm4=adm4)
        if not budget_reasons(metrics):
            current = list(candidate)
            continue
        if current:
            chunks.append(tuple(current))
            current = [year]
            single = request_metrics(geometry, current, adm4=adm4)
            reasons = budget_reasons(single)
            if reasons:
                raise RequestBudgetError(year, single.pixels, single.body_upper_bound, reasons=reasons)
            continue
        raise RequestBudgetError(
            year, metrics.pixels, metrics.body_upper_bound, reasons=budget_reasons(metrics)
        )
    if current:
        chunks.append(tuple(current))
    return chunks


# --------------------------------------------------------------------------
# response interpretation
# --------------------------------------------------------------------------
def interpret(
    body: bytes,
    years: Sequence[int],
    *,
    retrieved_at: datetime | None = None,
    request_id: str | None = None,
) -> Observation:
    """Turn one 200 response body into an :class:`Observation`."""
    if not isinstance(body, (bytes, bytearray)):
        raise PopulationError("response body is not bytes")
    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise InvalidResponseError("response is not JSON") from exc
    if not isinstance(payload, Mapping):
        raise InvalidResponseError("response is not an object")

    requested_set = set(validate_years(years))

    data_source = payload.get("data_source")
    if data_source is None or not str(data_source).strip():
        raise PopulationError("response has no data_source")
    try:
        area = float(payload.get("area_km2"))
    except (TypeError, ValueError) as exc:
        raise PopulationError("response has no numeric area_km2") from exc

    if payload.get("years") is not None:
        raw_years = payload["years"]
        if not isinstance(raw_years, list):
            raise CoverageError("response.years is not a list")
        values: dict[int, float | None] = {}
        for entry in raw_years:
            if not isinstance(entry, Mapping):
                raise CoverageError("year entry is not an object")
            year = _int_or_none(entry.get("data_year"))
            if year is None:
                raise CoverageError("year entry has no integer data_year")
            if year not in requested_set:
                raise CoverageError(f"unexpected year {year} in response")
            if year in values:
                raise CoverageError(f"duplicate year {year} in response")
            values[year] = _number(entry.get("total_population"))
    else:
        year = _int_or_none(payload.get("data_year"))
        if year is None:
            raise CoverageError("response has no integer data_year")
        if year not in requested_set:
            raise CoverageError(f"unexpected year {year} in response")
        values = {year: _number(payload.get("total_population"))}

    missing = requested_set - set(values)
    if missing:
        raise CoverageError(f"response is missing year(s) {sorted(missing)}")

    skipped_parts = 0
    polygons = payload.get("polygons")
    if isinstance(polygons, list):
        skipped_parts = sum(
            1 for p in polygons if isinstance(p, Mapping) and p.get("skipped") is True
        )

    return Observation(
        values=values,
        data_source=str(data_source),
        area_km2=area,
        response_sha256=identity.response_sha256(bytes(body)),
        retrieved_at=retrieved_at or identity.utc_now(),
        request_id=request_id,
        skipped_parts=skipped_parts,
    )


def combine(
    feature: Feature,
    observations: Sequence[Observation],
    *,
    derivation: str,
    parts_disjoint: bool,
) -> DesaPopulation:
    """Combine per-request observations into one desa total.

    Summing is exact only for disjoint parts (WorldPop's own per-part rule:
    overlapping parts each count the people there). The caller must assert
    disjointness from the boundary geometry; otherwise this refuses rather than
    risk a double count. A ``None`` in any observation makes that year ``None``
    (missing stays missing — a chunk without a value cannot become zero).
    """
    if not observations:
        raise PopulationError("no observations to combine")
    if len(observations) > 1 and not parts_disjoint:
        raise DisjointnessError(
            "multiple part-chunks can only be summed when the parts are disjoint"
        )
    years = set()
    for obs in observations:
        years |= set(obs.values)
    values: dict[int, float | None] = {}
    for year in sorted(years):
        covered = False
        total: float | None = 0.0
        for obs in observations:
            # A year absent from this observation was not requested there; skip
            # it. A year *present* with ``None`` is a real value miss: it stays
            # in the result as ``None`` (missing, never zero).
            if year not in obs.values:
                continue
            covered = True
            value = obs.values[year]
            if value is None:
                total = None
            elif total is not None:
                total += float(value)
        if covered:
            values[year] = total
    return DesaPopulation(
        adm4=feature.adm4,
        geometry_sha256=feature.geometry_sha256,
        derivation=derivation,
        values=values,
        observations=tuple(observations),
    )


def assert_single_coverage(
    observations: Sequence[Observation],
    years: Sequence[int],
    *,
    parts: int = 1,
) -> None:
    """Prove each requested year was requested exactly once per submitted part.

    A chunked desa is submitted as ``parts`` disjoint part requests, so a year
    legitimately appears once in every part's observation and ``combine`` sums
    them. Any other multiplicity is a planning bug: a year seen twice inside one
    part means a duplicated request, and a year the plan never issued means an
    omitted one. Both raise rather than silently double-count or drop a year.
    """
    requested = set(validate_years(years))
    seen: dict[int, int] = {}
    for obs in observations:
        for year in obs.values:
            seen[year] = seen.get(year, 0) + 1
    if parts < 1:
        raise CoverageError("a submission has at least one part")
    for year in sorted(requested):
        count = seen.get(year, 0)
        if count != parts:
            raise CoverageError(
                f"year {year} requested {count} time(s), expected {parts}"
            )
    extra = set(seen) - requested
    if extra:
        raise CoverageError(f"year(s) {sorted(extra)} were never requested")


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _number(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------
# offline geometry examination (no request is ever issued here)
# --------------------------------------------------------------------------
def examine(
    adm4: str, geometry: Mapping[str, Any], geometry_sha256: str
) -> GeometryEvidence:
    """Measure the geometric facts a fallback decision needs, offline.

    The pairwise overlap area is computed from the actual stored geometry, not
    assumed: a per-part sum of ``/population`` totals is exact only when this
    area is exactly zero. Chunks are planned only for a MultiPolygon over the
    vertex cap; a single over-cap part raises out of :func:`plan_part_chunks`
    and is reported as not chunkable rather than simplified.
    """
    from shapely.geometry import shape

    geom = shape(geometry)
    parts = list(getattr(geom, "geoms", [geom]))
    overlap = 0.0
    for i in range(len(parts)):
        for j in range(i + 1, len(parts)):
            overlap += parts[i].intersection(parts[j]).area

    verts = vertex_count(geometry)
    chunks: tuple[Mapping[str, Any], ...] = ()
    # ``MIN_PART_SIZE`` floors every part's cost, so a many-tiny-part desa can
    # exceed the pixel budget with a comfortable vertex count. Both caps decide
    # chunking, and each request is still re-costed before it is sent.
    if geometry.get("type") == "MultiPolygon" and (
        verts > MAX_VERTICES
        or _geo_part_cost(geometry, adm4) > CLIENT_PIXEL_BUDGET
    ):
        chunks = tuple(plan_part_chunks(geometry, max_vertices=MAX_VERTICES))
    return GeometryEvidence(
        adm4=adm4,
        geometry_sha256=geometry_sha256,
        type=str(geometry.get("type", "")),
        vertex_count=verts,
        part_count=part_count(geometry),
        overlap_area=overlap,
        is_valid=bool(geom.is_valid),
        chunks=chunks,
    )



# --------------------------------------------------------------------------
# client
# --------------------------------------------------------------------------
class PopulationClient:
    """Submit a desa polygon (or chunks of it) to ``/population``.

    Offline by construction: no request is issued unless the caller passes an
    ``HttpTransport``. A live call is an operator-authorisation decision.
    """

    def __init__(
        self,
        transport: HttpTransport,
        *,
        clock: Any = identity.utc_now,
        api_key: str | None = None,
    ) -> None:
        self.transport = transport
        self._clock = clock
        self._api_key = api_key

    def _post_planned(
        self,
        geometry: Mapping[str, Any],
        years: Sequence[int],
        *,
        max_attempts: int = 3,
    ) -> Observation:
        """Cost a request against every client limit, then send it.

        The check runs immediately before the first POST, on the exact body that
        will be sent, so an oversized or over-budget request fails locally with
        :class:`RequestBudgetError` instead of consuming quota to earn a 413.
        """
        metrics = request_metrics(geometry, years)
        reasons = budget_reasons(metrics)
        if reasons:
            raise RequestBudgetError(
                metrics.years[0], metrics.pixels, metrics.body_upper_bound, reasons=reasons
            )
        return self._post(geometry, metrics.years, max_attempts=max_attempts)

    def _post(
        self, geometry: Mapping[str, Any], years: Sequence[int], *, max_attempts: int = 3
    ) -> Observation:
        """POST one geometry; retry transient 429/5xx, never swallow a quota stop.

        A 429 whose headers prove the daily bucket is spent raises
        :class:`~integration.worldpop.client.RateLimited` so the whole run stops
        and resumes; a minute-level throttle is retried in place. A 413/422 is a
        permanent structural failure and raises :class:`PopulationError`.
        """
        body = build_request_body(geometry, years)
        attempt = 0
        while True:
            attempt += 1
            response = self.transport.post(ENDPOINT, body, self._headers())
            status = response.status
            if status == 200:
                return interpret(
                    response.body,
                    years,
                    retrieved_at=self._clock(),
                    request_id=_header(response.headers, "x-request-id"),
                )
            if status == 429:
                kind, retry_after = classify_quota(response, clock=self._clock)
                if kind == "daily" or attempt >= max_attempts:
                    raise RateLimited(
                        retry_after,
                        kind=kind,
                        detail=f"/population degraded to 429 after {attempt} attempt(s)",
                    )
                continue
            if status in (502, 503, 504) and attempt < max_attempts:
                continue
            raise PopulationError(
                f"/population failed: HTTP {status}: {_short(response.body)}"
            )

    def fetch(self, feature: Feature, years: Sequence[int]) -> DesaPopulation:
        """Submit every ``(part, year-chunk)`` request each limit allows.

        The requested years are kept whole: :func:`plan_requests` splits them
        deterministically per submitted geometry, and each resulting request is
        re-checked on its own before it is sent. Chunked parts are summed
        **only** after :func:`examine` proves them disjoint from the stored
        geometry, so a double count cannot occur silently. Missing values stay
        ``None``; a failure separating several chunks raises
        :class:`PopulationError` carrying the neighbouring outcomes, so a
        partial result can never be presented as a whole desa.
        """
        geometry = feature.geometry
        requested = validate_years(years)

        evidence = examine(feature.adm4, geometry, feature.geometry_sha256)
        if evidence.chunks:
            if not evidence.is_valid:
                raise GeometryError(f"{feature.adm4}: geometry is invalid")
            chunks = plan_budget_chunks(
                geometry, requested, adm4=feature.adm4
            )
            derivation = DERIVATION_CHUNKED
            parts_disjoint = evidence.disjoint
        else:
            chunks = [dict(geometry)]
            derivation = DERIVATION_SINGLE
            parts_disjoint = True

        observations: list[Observation] = []
        failures: list[tuple[int, tuple[int, ...], PopulationError]] = []
        for index, chunk in enumerate(chunks):
            for subset in plan_requests(chunk, requested, adm4=feature.adm4):
                try:
                    observations.append(self._post_planned(chunk, subset))
                except RateLimited:
                    raise
                except PopulationError as exc:
                    failures.append((index, subset, exc))
        if failures:
            detail = "; ".join(
                f"part {index} years {','.join(map(str, subset))}: {exc}"
                for index, subset, exc in failures
            )
            error = PartialFailureError(
                f"{feature.adm4}: {len(failures)} request(s) failed: {detail}"
            )
            error.outcomes = tuple(observations)
            error.failures = tuple(failures)
            raise error
        result = combine(
            feature,
            observations,
            derivation=derivation,
            parts_disjoint=parts_disjoint,
        )
        assert_single_coverage(observations, requested, parts=len(chunks))
        return result

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json", "User-Agent": "sdss-integration/2c"}
        if self._api_key:
            headers["X-API-Key"] = self._api_key
        return headers


def _header(headers: Mapping[str, str], name: str) -> str | None:
    value = headers.get(name) or headers.get(name.title())
    return str(value) if value else None
