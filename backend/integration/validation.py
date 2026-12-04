"""Record-level validation and normalization for staged datasets.

Three layers, applied in order by :func:`validate_rows`:

1. **Geography**: exactly one administrative level declared by the dataset
   spec must be present; it is normalized to ``admin_code`` (``ID`` + digits)
   and checked against the desa registry at that granularity.
2. **Fields**: required text present, numeric ranges honoured.
3. **Keys**: primary-key uniqueness inside the batch.

Nothing here mutates caller data: failures are collected per row while good
rows are returned separately, so a batch can be decided on as a whole.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any, Callable, Iterable, Mapping
from urllib.parse import urlparse

if TYPE_CHECKING:  # pragma: no cover
    from .registry import DesaRegistry
    from .sources import DatasetSpec

# Administrative prefixes are 'ID' + kode wilayah. Level = digits of the code.
LEVEL_BY_DIGITS = {2: "adm1", 4: "adm2", 7: "adm3", 10: "adm4"}
DIGITS_BY_LEVEL = {level: digits for digits, level in LEVEL_BY_DIGITS.items()}


class FieldError(ValueError):
    """A value that cannot exist in the schema (wrong type/shape/range)."""


@dataclass(frozen=True)
class RowError:
    row_index: int
    field: str
    message: str
    row: Mapping[str, Any] = field(default_factory=dict, compare=False)

    def as_dict(self) -> dict:
        return {"row_index": self.row_index, "field": self.field, "message": self.message}

@dataclass
class ValidationResult:
    dataset: str
    rows_read: int
    valid_rows: list[dict]
    errors: list[RowError]
    warnings: list[str] = field(default_factory=list)
    duplicates: int = 0
    # Document-level provenance that must block publication. Kept apart from
    # ``warnings`` so a caller cannot treat a required-gap as advisory.
    provenance_errors: list[str] = field(default_factory=list)

    @property
    def rows_valid(self) -> int:
        return len(self.valid_rows)

    @property
    def rows_rejected(self) -> int:
        return len({e.row_index for e in self.errors})

    @property
    def ok(self) -> bool:
        """True when every *row* passed (Phase 2a row-level contract)."""
        return not self.errors

    @property
    def publishable(self) -> bool:
        """True when rows and document-level provenance both allow publication."""
        return not self.errors and not self.provenance_errors

    def summary(self) -> dict:
        return {
            "dataset": self.dataset,
            "rows_read": self.rows_read,
            "rows_valid": self.rows_valid,
            "rows_rejected": self.rows_rejected,
            "errors": [e.as_dict() for e in self.errors[:50]],
            "error_count": len(self.errors),
            "warnings": self.warnings,
            "provenance_errors": self.provenance_errors,
            "duplicates_in_batch": self.duplicates,
        }

# --------------------------------------------------------------------------
# geographic identifiers
# --------------------------------------------------------------------------
def normalize_admin_code(value: Any) -> str:
    """Normalize a ``kode_wilayah``/``ADM*_PCODE`` to ``ID + digits``.

    Accepts ``'1101022001'`` and ``'ID1101022001'`` (any case), with
    whitespace. Returns ``''`` for unusable input; never invents digits and
    never pads a short code to a level it does not have.
    """
    if value is None:
        return ""
    text = str(value).strip().upper().replace(" ", "")
    if text.startswith("ID"):
        text = text[2:]
    if not text.isdigit() or len(text) not in LEVEL_BY_DIGITS:
        return ""
    return "ID" + text


def admin_level(adm_pcode: str) -> str | None:
    """Return ``adm1``..``adm4`` for an ``ID``-prefixed code, else ``None``."""
    if not adm_pcode.startswith("ID"):
        return None
    return LEVEL_BY_DIGITS.get(len(adm_pcode) - 2)


def check_geography(
    code: str, level: str, registry: "DesaRegistry | None"
) -> str | None:
    """Return an error message when ``code`` is not a valid ``level`` identifier."""
    if not code:
        return f"no usable administrative code at level {level}"
    if admin_level(code) != level:
        return f"code {code} is not a {level} identifier"
    if registry is None:
        return None
    if level == "adm4":
        if not registry.contains(code):
            return f"code {code} is not in the desa registry"
        return None
    if not any(c.startswith(code) for c in registry.codes()):
        return f"code {code} matches no registered desa"
    return None


def _pick_level(spec: "DatasetSpec", row: Mapping[str, Any]) -> tuple[str, str]:
    """Return ``(level, normalized_code)`` for the finest declared level present."""
    for level in spec.geo_levels:  # ordered finest -> coarsest
        raw = row.get(level)
        if raw is None or str(raw).strip() == "":
            continue
        return level, normalize_admin_code(raw)
    return spec.geo_levels[0], ""


# --------------------------------------------------------------------------
# provenance value checks (WorldPop row fields)
# --------------------------------------------------------------------------
_SHA256_RE = re.compile(r"\A[0-9a-fA-F]{64}\Z")


def _is_utc_timestamp(value: Any) -> bool:
    """True for an ISO 8601 timestamp carrying an explicit UTC offset."""
    text = str(value).strip()
    if not text:
        return False
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return False
    offset = parsed.utcoffset()
    return offset is not None and offset.total_seconds() == 0


def check_timestamp_utc(value: Any) -> str | None:
    text = str(value).strip()
    if not text:
        return "missing"
    if not _is_utc_timestamp(text):
        return f"invalid UTC timestamp {text!r} (need ISO 8601 with +00:00/Z)"
    return None


def check_sha256(value: Any) -> str | None:
    """Return a problem message unless ``value`` is exactly 64 hexadecimal chars."""
    text = str(value).strip()
    if not text:
        return "missing"
    if not _SHA256_RE.match(text):
        return f"not a 64-hex SHA-256 digest {text!r}"
    return None


def check_https_url(value: Any) -> str | None:
    """Return a problem message unless ``value`` is an absolute HTTPS URL."""
    text = str(value).strip()
    if not text:
        return "missing"
    parsed = urlparse(text)
    if parsed.scheme != "https":
        return f"not an HTTPS URL {text!r}"
    if not parsed.netloc:
        return f"HTTPS URL has no host {text!r}"
    return None


def check_release_identity(value: Any) -> str | None:
    """Return a problem message unless ``value`` matches ``PREFIX_ID`` shape.

    Release identity is ``<PREFIX>_<ID>`` (e.g. ``R2024A_100m``): a non-empty
    alphanumeric prefix, an underscore, and a non-empty alphanumeric id with no
    internal whitespace. No value is manufactured here.
    """
    text = str(value).strip()
    if not text:
        return "missing"
    prefix, sep, ident = text.partition("_")
    if not sep or not prefix.isalnum() or not ident.isalnum():
        return f"release identity {text!r} must match '<PREFIX>_<ID>'"
    return None


def check_boundary_vintage(value: Any) -> str | None:
    """Return a problem message unless ``value`` matches ``validOn YYYY-MM-DD``."""
    text = str(value).strip()
    if not text:
        return "missing"
    prefix, sep, date_text = text.partition(" ")
    if not sep or prefix != "validOn":
        return f"boundary vintage {text!r} must match 'validOn YYYY-MM-DD'"
    try:
        datetime.strptime(date_text, "%Y-%m-%d")
    except ValueError:
        return f"boundary vintage {text!r} must match 'validOn YYYY-MM-DD'"
    return None


#: Slash-separated name segments an ``identity_evidence`` proof must name on each
#: side, per admin level it is published for. A village is proven only by its
#: full desa/kecamatan/kabupaten/provinsi chain; a coarser region is proven by
#: the chain that ends at its own level, so the row can never claim more levels
#: than its ``admin_code`` actually names.
_EVIDENCE_DEPTH_BY_LEVEL: dict[str, int] = {
    "adm1": 1,
    "adm2": 2,
    "adm3": 3,
    "adm4": 4,
}


def check_identity_evidence(value: Any, level: str = "adm4") -> str | None:
    """Return a problem message unless ``value`` states the crosswalk proof.

    A verified SADD row must carry both halves of the link it was published
    under: the Kemendagri name and the BPS name, each naming every level down to
    the row's own ``admin_code``. A village row therefore still carries all four
    levels (a shallow proof cannot distinguish "verified" from "assumed"), while
    a province/kabupaten/kecamatan row carries exactly the chain that ends where
    it is published. Prose without both halves is refused rather than accepted
    as free text.
    """
    text = str(value).strip()
    if not text:
        return "missing"
    depth = _EVIDENCE_DEPTH_BY_LEVEL.get(level, 4)
    head, sep, tail = text.partition("== bps ")
    if not sep or not head.startswith("kemendagri ") or not tail.strip():
        return f"identity evidence {text!r} must read 'kemendagri ... == bps ...'"
    if head[len("kemendagri "):].count("/") != depth - 1 or tail.count("/") != depth - 1:
        return f"identity evidence {text!r} must name all {depth} levels on each side"
    return None


PROVENANCE_CHECKS: dict[str, Callable[..., str | None]] = {
    "identity_evidence": check_identity_evidence,
    "retrieved_at_utc": check_timestamp_utc,
    "response_sha256": check_sha256,
    "source_payload_sha256": check_sha256,
    "geometry_sha256": check_sha256,
    "source_record_sha256": check_sha256,
    "endpoint": check_https_url,
    "release": check_release_identity,
    "boundary_vintage": check_boundary_vintage,
}

# --------------------------------------------------------------------------
# value checks
# --------------------------------------------------------------------------
def _require_text(row: Mapping[str, Any], key: str) -> str:
    value = row.get(key)
    if value is None or str(value).strip() == "":
        raise FieldError(f"missing required field '{key}'")
    return str(value).strip()


def _require_int(row: Mapping[str, Any], key: str, minimum: float = 0) -> int:
    value = row.get(key)
    if value is None or (isinstance(value, str) and value.strip() == ""):
        raise FieldError(f"missing required field '{key}'")
    if isinstance(value, bool):
        raise FieldError(f"'{key}' must be an integer, got boolean")
    if isinstance(value, float):
        if not math.isfinite(value) or value != int(value):
            raise FieldError(f"'{key}' must be a whole number, got {value!r}")
        number = int(value)
    else:
        try:
            number = int(str(value).strip())
        except (TypeError, ValueError) as exc:
            raise FieldError(f"'{key}' must be an integer, got {value!r}") from exc
    if number < minimum:
        raise FieldError(f"'{key}' must be >= {minimum:g}, got {number}")
    return number


def _require_number(row: Mapping[str, Any], key: str, minimum: float = 0.0) -> float:
    value = row.get(key)
    if value is None or (isinstance(value, str) and value.strip() == ""):
        raise FieldError(f"missing required field '{key}'")
    if isinstance(value, bool):
        raise FieldError(f"'{key}' must be a number, got boolean")
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise FieldError(f"'{key}' must be a number, got {value!r}") from exc
    if not math.isfinite(number):
        raise FieldError(f"'{key}' must be finite, got {value!r}")
    if number < minimum:
        raise FieldError(f"'{key}' must be >= {minimum:g}, got {number}")
    return number


NUMERIC_CHECKS: dict[str, Callable[[Mapping[str, Any], str, float], Any]] = {
    "int": _require_int,
    "number": _require_number,
}


# --------------------------------------------------------------------------
# observed-value checks (impact / verified-damage rows)

#: ``YYYY-MM-DD``; the calendar check below rejects impossible dates.
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# --------------------------------------------------------------------------


def check_reporting_date(value: Any) -> str | None:
    """Return a problem message unless ``value`` is an ISO calendar date."""
    text = str(value).strip()
    if not text:
        return "missing"
    if not _ISO_DATE_RE.match(text):
        return f"reporting date {text!r} must be YYYY-MM-DD"
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return f"reporting date {text!r} is not a real calendar date"
    return None


def _iso_date(text: str) -> bool:
    return bool(_ISO_DATE_RE.match(text)) and _is_real_date(text)


def _is_real_date(text: str) -> bool:
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def check_observation_period(value: Any) -> str | None:
    """Return a problem message unless ``value`` is one date or ``start/end``."""
    text = str(value).strip()
    if not text:
        return "missing"
    start, sep, end = text.partition("/")
    if not _iso_date(start):
        return f"observation period {text!r} must start with a YYYY-MM-DD date"
    if sep:
        if not _iso_date(end):
            return f"observation period {text!r} must end with a YYYY-MM-DD date"
        if end < start:
            return f"observation period {text!r} ends before it starts"
    return None


PROVENANCE_CHECKS.update(
    {
        "reporting_date": check_reporting_date,
        "observation_period": check_observation_period,
    }
)


# --------------------------------------------------------------------------
# batch validation
# --------------------------------------------------------------------------

def validate_rows(
    dataset: str,
    rows: Iterable[Mapping[str, Any]],
    *,
    spec: "DatasetSpec",
    registry: "DesaRegistry | None" = None,
    published_index: Mapping[tuple, str] | None = None,
    expected_source: str | None = None,
) -> ValidationResult:
    """Apply the dataset spec to every row and split valid from rejected."""
    # Local import: ``sources`` imports this module at load time.
    from .sources import normalize_source, row_provenance_for

    rows = list(rows)
    valid: list[dict] = []
    errors: list[RowError] = []
    seen_keys: dict[tuple, int] = {}
    duplicates = 0

    # The batch declares one source; a row that differs must not slip through
    # under another source's (weaker or absent) provenance profile.
    expected_source = normalize_source(expected_source) if expected_source else ""
    consistency_errors: list[RowError] = []
    if expected_source:
        for index, raw in enumerate(rows):
            if normalize_source(raw.get("source")) != expected_source:
                consistency_errors.append(
                    RowError(
                        index,
                        "source",
                        (
                            f"source {raw.get('source')!r} does not match batch "
                            f"source {expected_source!r}; mixed-source batches are "
                            "not allowed"
                        ),
                        row=dict(raw),
                    )
                )
    seen_keys: dict[tuple, int] = {}
    duplicates = 0

    for index, raw in enumerate(rows):
        try:
            normalized = dict(raw)
            level, code = _pick_level(spec, raw)
            geo_error = check_geography(code, level, registry)
            if geo_error:
                raise FieldError(geo_error)

            normalized["admin_code"] = code
            normalized["granularity"] = level
            # Keep declared, present parent-level codes alongside the validated
            # ``admin_code`` rather than only the finest one, so a village row
            # retains its adm0–adm4 chain instead of losing the hierarchy.
            for other in spec.geo_levels:
                kept = normalize_admin_code(raw.get(other))
                if kept and admin_level(kept) == other:
                    normalized[other] = kept

            for key in spec.required_text:
                normalized[key] = _require_text(raw, key)
            for key, (kind, minimum) in spec.numeric.items():
                normalized[key] = NUMERIC_CHECKS[kind](raw, key, minimum)
            for key, func in spec.normalizers.items():
                normalized[key] = func(raw.get(key))
            for key, allowed in spec.allowed_values.items():
                if normalized.get(key) not in allowed:
                    raise FieldError(
                        f"'{key}'={normalized.get(key)!r} not in {sorted(allowed)}"
                    )
            if spec.expected_unit:
                unit = normalized.get("unit")
                if not unit:
                    raise FieldError("missing required field 'unit'")
                if unit != spec.expected_unit:
                    raise FieldError(
                        f"'unit'={unit!r} does not match {spec.expected_unit!r}"
                    )
            elif spec.unit_by_field:
                # The unit is a property of the measured quantity, not of the
                # row: affected KK is ``kk``, affected people is ``people``. A
                # row can neither choose its own unit nor keep a measure that
                # contradicts it.
                field = spec.unit_by_field
                key = normalized.get(field)
                expected = spec.unit_map.get(str(key))
                if expected is None:
                    raise FieldError(f"'{field}'={key!r} has no declared unit")
                unit = normalized.get("unit")
                if not unit:
                    raise FieldError("missing required field 'unit'")
                if unit != expected:
                    raise FieldError(
                        f"'unit'={unit!r} does not match {expected!r} for {field}={key!r}"
                    )
            if spec.row_provenance:
                contract = row_provenance_for(spec, normalized)
                if contract is not None:
                    problems = contract.problems_for(normalized)
                    if problems:
                        raise FieldError(problems[0])
        except FieldError as exc:
            message = str(exc)
            field_name = "admin_code"
            if "'" in message:
                field_name = message.split("'")[1]
            errors.append(RowError(index, field_name, message, row=dict(raw)))
            continue

        key = tuple(normalized[k] for k in spec.primary_key)
        if key in seen_keys:
            duplicates += 1
            errors.append(
                RowError(
                    index,
                    "primary_key",
                    f"duplicate primary key {key} (first seen at row {seen_keys[key]})",
                    row=dict(raw),
                )
            )
            continue
        seen_keys[key] = index

        if published_index is not None and key in published_index:
            normalized["duplicate_of_batch"] = published_index[key]

        valid.append(normalized)

    errors.extend(consistency_errors)
    return ValidationResult(
        dataset=dataset,
        rows_read=len(rows),
        valid_rows=valid,
        errors=errors,
        duplicates=duplicates,
    )
