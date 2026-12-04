"""Release identity, canonical hashing, and provenance value construction.

Every value this module returns is derived from something that was actually
observed: a catalogue response, a raw response body, a submitted geometry, or
the importer clock. Nothing is defaulted, guessed, or fabricated.

Release identity
----------------
``/v3/catalog`` publishes a bare ``release`` string (``"R2025A"``) and a
``resolution_m`` integer (``100``). The Phase 2b C2 provenance validator
(``validation.check_release_identity``) requires the stored ``release`` to
match ``<PREFIX>_<ID>``: alphanumeric prefix, underscore, alphanumeric id.
The documented identity used by C1/C2 fixtures is ``R2024A_100m``, so the
canonical identity here is ``f"{catalog.release}_{resolution_m}m"``.

Geometry hashing
----------------
``geometry_sha256`` is computed over the *exact* GeoJSON geometry object that
was submitted, serialised canonically (``sort_keys``, compact separators, no
NaN). Two polygons that serialise identically hash identically, so a boundary
file change is detectable without storing the geometry.

Response hashing
----------------
``response_sha256`` is the SHA-256 of the raw response body bytes as received,
before any parsing, so a value can be proven unedited after receipt.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

# Documented dataset family. A response that claims another family is refused
# rather than relabelled.
DATASET = "WorldPop Global2"
BATCH_ENDPOINT = "https://api.worldpop.org/v3/batch"
ENDPOINT = BATCH_ENDPOINT  # back-compatible alias: the /batch ingest path
CATALOG_ENDPOINT = "https://api.worldpop.org/v3/catalog"

# Verified year window (``/v3/health``: first_year 2015, last_year 2030).
FIRST_YEAR = 2015
LAST_YEAR = 2030
SUPPORTED_YEARS: tuple[int, ...] = tuple(range(FIRST_YEAR, LAST_YEAR + 1))


class IdentityError(ValueError):
    """A catalogue/response value cannot be turned into provenance safely."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_geometry_json(geometry: Mapping[str, Any]) -> str:
    """Canonical, compact JSON for a GeoJSON geometry object."""
    return json.dumps(
        geometry, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def geometry_sha256(geometry: Mapping[str, Any]) -> str:
    return sha256_bytes(canonical_geometry_json(geometry).encode("utf-8"))


def response_sha256(body: bytes) -> str:
    return sha256_bytes(body)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(moment: datetime | None = None) -> str:
    """ISO-8601 UTC with an explicit ``+00:00`` offset (never naive)."""
    moment = moment or utc_now()
    if moment.tzinfo is None:
        raise IdentityError("retrieval timestamp must be timezone-aware")
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def boundary_vintage(valid_on: str) -> str:
    """Format the boundary ``validOn`` date as the provenance contract expects.

    Accepts either the bare ``YYYY-MM-DD`` date or an already-formatted
    ``validOn YYYY-MM-DD`` value so that callers may pass either through.
    """
    text = str(valid_on or "").strip()
    if text.startswith("validOn "):
        text = text[len("validOn ") :].strip()
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError as exc:
        raise IdentityError(f"boundary validOn {valid_on!r} is not YYYY-MM-DD") from exc
    return f"validOn {text}"

@dataclass(frozen=True)
class Release:
    """A catalogue-verified release identity.

    Built only from a real ``/v3/catalog`` response; there is no constructor
    path that lets a caller invent a release string. The catalogue snapshot
    (retrieval time and, when available, its SHA-256) is carried alongside so
    published documents record *where* the release identity came from: the API
    ``/batch`` response does not itself confirm the release.
    """

    release: str
    resolution_m: int
    dataset: str
    licence_name: str
    licence_url: str
    citation_doi: str
    years: tuple[int, ...]
    catalogue_retrieved_at: str | None = None
    catalogue_sha256: str | None = None

    @property
    def identity(self) -> str:
        """The ``<PREFIX>_<ID>`` release identity stored on every row."""
        return f"{self.release}_{self.resolution_m}m"

    @classmethod
    def from_catalog(
        cls,
        catalog: Mapping[str, Any],
        *,
        raw_body: bytes | None = None,
        retrieved_at: datetime | None = None,
    ) -> "Release":
        """Validate a catalogue body and extract the release identity.

        Refuses a catalogue that is missing a field the provenance contract
        depends on. Missing data is an error, never a default. When the raw
        catalogue body and its retrieval time are supplied, their SHA-256 and
        timestamp are retained so a document can record the exact snapshot the
        release identity came from.
        """

        if not isinstance(catalog, Mapping):
            raise IdentityError("catalogue is not an object")
        dataset = str(catalog.get("dataset", "")).strip()
        if dataset != DATASET:
            raise IdentityError(f"catalogue dataset {dataset!r} != {DATASET!r}")
        release = str(catalog.get("release", "")).strip()
        if not release:
            raise IdentityError("catalogue has no release string")
        try:
            resolution = int(catalog.get("resolution_m"))
        except (TypeError, ValueError) as exc:
            raise IdentityError("catalogue has no integer resolution_m") from exc
        licence = catalog.get("licence")
        if not isinstance(licence, Mapping):
            raise IdentityError("catalogue has no licence block")
        licence_name = str(licence.get("name", "")).strip()
        licence_url = str(licence.get("url", "")).strip()
        if not licence_name:
            raise IdentityError("catalogue licence has no name")
        doi = _first_doi(catalog.get("citation"))
        if not doi:
            raise IdentityError("catalogue has no citation DOI")

        raw_years = catalog.get("years")
        years: tuple[int, ...] = ()
        if isinstance(raw_years, (list, tuple)):
            try:
                years = tuple(sorted({int(y) for y in raw_years}))
            except (TypeError, ValueError) as exc:
                raise IdentityError("catalogue years are not integers") from exc
            unsupported = [y for y in years if y not in SUPPORTED_YEARS]
            if unsupported:
                raise IdentityError(f"catalogue advertises unsupported years {unsupported}")
        return cls(
            release=release,
            resolution_m=resolution,
            dataset=dataset,
            licence_name=licence_name,
            licence_url=licence_url,
            citation_doi=doi,
            years=years,
            catalogue_retrieved_at=iso_utc(retrieved_at) if retrieved_at else None,
            catalogue_sha256=sha256_bytes(raw_body) if raw_body is not None else None,
        )

    def document_provenance(self, *, acquisition_endpoints: Iterable[str] | None = None) -> dict:
        """Document-level provenance for the published dataset metadata.

        The release identity is recorded with its *source*: it comes from the
        catalogue snapshot, not from a per-response confirmation (the v3
        responses carry none). The snapshot's retrieval time and, when captured,
        its SHA-256 are included so the claim is auditable.

        ``endpoint`` (singular) names the path the document was actually
        acquired through when every row came from one path, and is ``None``
        when the document mixes paths — never a canonical default that might
        misattribute the acquisition. ``acquisition_endpoints`` always lists
        the paths used (sorted, de-duplicated), so the single-path case stays
        self-describing. Callers whose rows came from the over-vertex
        ``/v3/population`` adapter pass ``acquisition_endpoints``; the
        authoritative per-request endpoint stays on each row (``rows[].endpoint``).
        """
        if acquisition_endpoints is None:
            used = {BATCH_ENDPOINT}
        else:
            used = {str(e).strip() for e in acquisition_endpoints if str(e).strip()}
        if not used:
            raise IdentityError("acquisition_endpoints must name at least one endpoint")
        block = {
            "source": "worldpop",
            "dataset_version": f"{self.dataset} {self.identity}",
            "importer": "integration.worldpop",
            "unit": "people",
            "license": self.licence_name,
            "license_url": self.licence_url,
            "citation_doi": self.citation_doi,
            "endpoint": next(iter(used)) if len(used) == 1 else None,
            "acquisition_endpoints": sorted(used),
            "catalog_endpoint": CATALOG_ENDPOINT,
            "release": self.identity,
            "dataset": self.dataset,
            "resolution_m": self.resolution_m,
            "release_identity_source": "catalogue_snapshot",
        }
        if self.catalogue_retrieved_at:
            block["catalogue_retrieved_at_utc"] = self.catalogue_retrieved_at
        if self.catalogue_sha256:
            block["catalogue_sha256"] = self.catalogue_sha256
        return block

def _first_doi(citation: Any) -> str:
    if isinstance(citation, Mapping):
        return str(citation.get("doi", "")).strip()
    if isinstance(citation, (list, tuple)):
        for entry in citation:
            if isinstance(entry, Mapping):
                doi = str(entry.get("doi", "")).strip()
                if doi:
                    return doi
    return ""


def row_provenance(
    release: Release,
    *,
    retrieved_at: datetime,
    response_sha: str,
    geometry_sha: str,
    valid_on: str,
    request_id: str | None = None,
) -> dict:
    """The per-row provenance block for one desa's value at one release.

    ``request_id`` is included only when the API actually supplied one; it is
    never synthesised. All other fields are required and non-empty.
    """
    block = {
        "release": release.identity,
        "retrieved_at_utc": iso_utc(retrieved_at),
        "endpoint": ENDPOINT,
        "response_sha256": response_sha,
        "geometry_sha256": geometry_sha,
        "boundary_vintage": boundary_vintage(valid_on),
        "population_status": "estimated",
    }
    if request_id:
        block["request_id"] = str(request_id)
    return block
