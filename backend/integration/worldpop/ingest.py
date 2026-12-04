"""Map accepted API responses to ``fact_population`` rows.

Rules (Phase 2b C3):

* one row per ``(ADM4_PCODE, year)`` with ``source="worldpop"``;
* ``value`` keeps the API float exactly — decimals and genuine ``0.0`` survive;
* a missing / skipped feature yields **no row** and is reported in a missing
  ledger. It is never written as ``0`` and never derived from households;
* every row carries per-row provenance built only from what was observed:
  the catalogue release, the response bytes, the submitted geometry hash, the
  boundary vintage, a real retrieval timestamp, and a real request id if the
  API supplied one.

The assembled rows are published once, after the whole planned dataset has
been validated (see :mod:`integration.worldpop.publish`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from . import identity
from .client import BatchResponse


@dataclass
class MissingValue:
    adm4: str
    year: int
    reason: str

    def as_dict(self) -> dict:
        return {"adm4": self.adm4, "year": self.year, "reason": self.reason}


@dataclass
class IngestResult:
    rows: list[dict] = field(default_factory=list)
    missing: list[MissingValue] = field(default_factory=list)
    isolated: list[dict] = field(default_factory=list)
    failed: list[dict] = field(default_factory=list)
    skipped_feature: list[dict] = field(default_factory=list)
    completed_batch_ids: list[str] = field(default_factory=list)

    def summary(self) -> dict:
        return {
            "rows": len(self.rows),
            "missing": len(self.missing),
            "isolated": len(self.isolated),
            "failed": len(self.failed),
            "skipped_feature": len(self.skipped_feature),
            "completed_batches": len(self.completed_batch_ids),
        }


def rows_for_response(
    response: BatchResponse,
    release: identity.Release,
    *,
    valid_on: str,
    result: IngestResult,
) -> None:
    """Append rows (and missing entries) for one accepted batch response.

    Release provenance is *not* confirmed by the response: the v3 ``/batch``
    schema carries no release identity, so ``response.response_release`` is
    normally ``None`` and the release used for every row is the catalogue
    snapshot the request was built from. When a response *does* carry a release
    it must match the catalogue; a mismatch is a hard error, not a relabel.
    """
    if response.response_release is not None:
        if response.response_release != release.identity:
            raise identity.IdentityError(
                f"response release {response.response_release!r} != catalogue {release.identity!r}"
            )
    skipped = set(response.skipped)
    for adm4 in sorted(response.features):
        per_year = response.features[adm4]
        if adm4 in skipped:
            for year in sorted(per_year):
                result.missing.append(MissingValue(adm4, year, "feature skipped by API"))
                result.skipped_feature.append({"adm4": adm4, "year": year})
            continue
        geometry_sha = _geometry_sha_for(response, adm4)
        for year in sorted(per_year):
            value = per_year[year]
            if value is None:
                # A returned year whose population is null: a *value* miss,
                # distinct from an omitted year (which never reaches here
                # because the client refuses year-coverage mismatches).
                result.missing.append(MissingValue(adm4, year, "null value in response"))
                continue
            provenance = identity.row_provenance(
                release,
                retrieved_at=response.retrieved_at,
                response_sha=response.response_sha256,
                geometry_sha=geometry_sha,
                valid_on=valid_on,
                request_id=response.request_id,
            )
            result.rows.append(
                {
                    "adm4": adm4,
                    "year": int(year),
                    "value": float(value),
                    "source": "worldpop",
                    "unit": "people",
                    **provenance,
                }
            )


def _geometry_sha_for(response: BatchResponse, adm4: str) -> str:
    sha = response.geometry_sha256.get(adm4) if hasattr(response, "geometry_sha256") else None
    if not sha:
        # The client attaches geometry hashes to the batch; if absent, this is a
        # programming error, not something to paper over with a bogus digest.
        raise identity.IdentityError(
            f"no submitted geometry hash for {adm4!r}; cannot prove provenance"
        )
    return sha


def assemble(
    execution: Any,
    *,
    facts_by_code: Mapping[str, Any],
    release: identity.Release,
    valid_on: str,
    skip_roots: frozenset[str] = frozenset(),
) -> IngestResult:
    """Turn a whole execution into rows plus an explicit failure ledger.

    Rows come from accepted responses; every non-row outcome (isolated feature,
    failed batch) is carried into the ledger so nothing requested is dropped.
    ``skip_roots`` names plan batches whose rows the completion index already
    holds, so they are never merged twice.
    """
    result = IngestResult()
    origins = getattr(execution, "origins", {}) or {}
    for response in execution.responses:
        root_batch_id = origins.get(response.batch_id, response.batch_id)
        if root_batch_id in skip_roots:
            continue
        if not response.geometry_sha256:
            raise identity.IdentityError(
                f"batch {response.batch_id!r} carries no geometry hashes; provenance unprovable"
            )
        rows_for_response(response, release, valid_on=valid_on, result=result)
        # ``completed_batch_ids`` is expressed in *root plan batch* ids: a
        # subdivided response maps back to the plan batch that owns it, so a
        # plan-level count is never inflated by child responses.
        if root_batch_id not in result.completed_batch_ids:
            result.completed_batch_ids.append(root_batch_id)

    for item in getattr(execution, "isolated", []):
        result.isolated.append(
            {"adm4": item.adm4, "status": item.status, "error": item.error}
        )
    for item in getattr(execution, "failed", []):
        result.failed.append(_as_failure(item))
    return result


def _as_failure(item: Any) -> dict:
    return {
        "batch_id": getattr(item, "batch_id", ""),
        "status": getattr(item, "status", 0),
        "error": getattr(item, "error", ""),
        "codes": list(getattr(item, "codes", ())),
    }


def assert_exact_coverage(
    result: IngestResult,
    requested_codes: Sequence[str],
    years: Sequence[int],
) -> None:
    """Every requested ``(adm4, year)`` is a row or an explicit missing/failure.

    Raises :class:`identity.IdentityError` if anything requested vanished without
    a recorded reason — a silently dropped village is never acceptable.
    """
    accounted: set[tuple[str, int]] = {(r["adm4"], int(r["year"])) for r in result.rows}
    accounted |= {(m.adm4, m.year) for m in result.missing}
    isolated_codes = {i["adm4"] for i in result.isolated}
    failed_codes = {c for f in result.failed for c in f.get("codes", ())}

    unaccounted: list[tuple[str, int]] = []
    for code in requested_codes:
        if code in isolated_codes or code in failed_codes:
            continue
        for year in years:
            if (code, int(year)) not in accounted:
                unaccounted.append((code, int(year)))
    if unaccounted:
        sample = unaccounted[:5]
        raise identity.IdentityError(
            f"{len(unaccounted)} requested (adm4, year) value(s) have no recorded outcome: {sample}"
        )
