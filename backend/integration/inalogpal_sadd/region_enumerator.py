"""Dynamic region, category and hazard discovery from the calculator's JSON API.

Every list the calculator itself uses is fetched, never hardcoded (verified live
2026-12-03; see ``docs/PHASE2AJ_HTTP_DYNAMIC_SADD_REPORT.md``)::

    GET /api-sadd/api/provinsi          -> [{id, kode_wilayah, nama_wilayah}]
    GET /api-sadd/api/kabupaten/{kode}  -> [{..., kode_provinsi}]
    GET /api-sadd/api/kecamatan/{kode}  -> [{..., kode_kabupaten}]
    GET /api-sadd/api/kelurahan/{kode}  -> [{..., kode_kecamatan}]
    GET /api-sadd/api/get-kategori      -> [{id, nama, nama_en, catatan, ...}]
    GET /api-sadd/api/get-bencana       -> ["Kekeringan", "Banjir", ...]

There is no ``/desa/{kode}`` route (404): villages are ``kelurahan``. There is
no HTTP export endpoint either (``/export-excel`` and ``/export`` both 404) —
the page builds the workbook client-side from the same ``get-data`` rows.

Nothing here is scoped to one province: the walk starts at whatever ``/provinsi``
returns and only narrows when the caller passes ``scope``.

Each level is cached on disk keyed by the parent code, so a re-run costs zero
requests for a subtree it already enumerated. A level answering ``[]`` is
recorded as empty and is not re-requested until the caller clears the cache.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .http_client import (
    BENCANA_QUERY,
    CATEGORY_QUERY,
    KABUPATEN_QUERY,
    KECAMATAN_QUERY,
    KELURAHAN_QUERY,
    PROVINCE_QUERY,
    ClientConfig,
    HttpClient,
    AccessDenied,
    TransportError,
)
from . import access

#: Level name -> endpoint template. ``{id}`` is the parent's ``kode_wilayah``.
LEVEL_ENDPOINTS: tuple[tuple[str, str], ...] = (
    ("provinsi", PROVINCE_QUERY),
    ("kabupaten", KABUPATEN_QUERY),
    ("kecamatan", KECAMATAN_QUERY),
    ("desa", KELURAHAN_QUERY),
)

#: Field each level's rows carry to name their parent.
PARENT_FIELD: dict[str, str] = {
    "kabupaten": "kode_provinsi",
    "kecamatan": "kode_kabupaten",
    "desa": "kode_kecamatan",
}


def parse_categories(payload: Any) -> list[dict[str, Any]]:
    """``GET /get-kategori`` -> ``[{id, slug, name, name_en}]``.

    The slug comes from the same slugger the needs parser uses, so a category
    discovered here is the key the published rows carry.
    """
    from .export import slug

    if not isinstance(payload, list):
        raise TransportError(
            f"get-kategori returned {type(payload).__name__}, expected a list"
        )
    out: list[dict[str, Any]] = []
    for index, row in enumerate(payload):
        if not isinstance(row, Mapping):
            raise TransportError(f"get-kategori[{index}] is not an object")
        name = str(row.get("nama") or "").strip()
        if not name or row.get("id") is None:
            raise TransportError(f"get-kategori[{index}] lacks id or nama")
        out.append(
            {
                "id": int(row["id"]),
                "slug": slug(name, field_name="category label"),
                "name": name,
                "name_en": str(row.get("nama_en") or "").strip(),
            }
        )
    return out


def parse_disasters(payload: Any) -> list[str]:
    """``GET /get-bencana`` -> the hazard names, in the order the API gives."""
    if not isinstance(payload, list) or not all(isinstance(x, str) for x in payload):
        raise TransportError(
            f"get-bencana returned {type(payload).__name__}, expected a list of names"
        )
    return [name.strip() for name in payload if name.strip()]


@dataclass(frozen=True)
class Region:
    """One region the API returned, exactly as the API named it."""

    level: str
    code: str
    name: str
    parent_code: str = ""
    api_id: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "code": self.code,
            "name": self.name,
            "parent_code": self.parent_code,
            "api_id": self.api_id,
        }



class _LevelFailed(Exception):
    """One parent's list could not be retrieved; the walk continues."""


@dataclass
class EnumerationResult:
    """What one enumeration walk actually retrieved."""

    regions: dict[str, dict[str, Region]] = field(default_factory=dict)
    requests: int = 0
    cache_hits: int = 0
    empty_levels: list[str] = field(default_factory=list)
    #: ``level:parent`` pairs the API failed on; retried on the next walk.
    failures: list[str] = field(default_factory=list)

    def codes(self, level: str) -> list[str]:
        return sorted(self.regions.get(level, {}))

    def get(self, level: str, code: str) -> Region | None:
        return self.regions.get(level, {}).get(str(code))

    def counts(self) -> dict[str, int]:
        return {level: len(rows) for level, rows in self.regions.items()}

    def as_dict(self) -> dict[str, Any]:
        return {
            "counts": self.counts(),
            "requests": self.requests,
            "cache_hits": self.cache_hits,
            "empty_levels": list(self.empty_levels),
            "failures": list(self.failures),
        }


def _cache_path(root: Path, level: str, parent: str) -> Path:
    return Path(root) / "regions" / level / f"{parent or 'root'}.json"


def _read_cache(path: Path) -> list[Region] | None:
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, list):
        return None
    out: list[Region] = []
    for row in payload:
        if not isinstance(row, Mapping):
            return None
        out.append(
            Region(
                level=str(row.get("level") or ""),
                code=str(row.get("code") or ""),
                name=str(row.get("name") or ""),
                parent_code=str(row.get("parent_code") or ""),
                api_id=row.get("api_id"),
            )
        )
    return out


def _write_cache(path: Path, rows: Sequence[Region]) -> None:
    import tempfile

    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps([row.as_dict() for row in rows], ensure_ascii=False, indent=1)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with open(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        Path(tmp).replace(path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def parse_level(level: str, payload: Any, parent_code: str = "") -> list[Region]:
    """Turn one endpoint's JSON body into :class:`Region` rows.

    Raises :class:`TransportError` when the body is not the list-of-objects the
    endpoint is documented to return, so an error page can never be mistaken for
    "no regions here".
    """
    if not isinstance(payload, list):
        raise TransportError(
            f"{level} endpoint returned {type(payload).__name__}, expected a list"
        )
    parent_field = PARENT_FIELD.get(level, "")
    out: list[Region] = []
    for index, row in enumerate(payload):
        if not isinstance(row, Mapping):
            raise TransportError(f"{level}[{index}] is not an object")
        code = str(row.get("kode_wilayah") or "").strip()
        if not code:
            raise TransportError(f"{level}[{index}] has no kode_wilayah")
        api_id = row.get("id")
        out.append(
            Region(
                level=level,
                code=code,
                name=str(row.get("nama_wilayah") or "").strip(),
                parent_code=str(row.get(parent_field) or parent_code or "").strip(),
                api_id=int(api_id) if isinstance(api_id, (int, float)) else None,
            )
        )
    return out


class RegionEnumerator:
    """Walks provinsi -> kabupaten -> kecamatan -> desa through the JSON API.

    ``scope`` limits the walk to the given province codes. The verified crosswalk
    is province-scoped, so enumerating all 38 provinces would produce rows
    nothing can bind; an empty scope means "every province the API lists".
    """

    def __init__(
        self,
        *,
        root: Path,
        config: ClientConfig | None = None,
        client: HttpClient | None = None,
        scope: Iterable[str] = (),
    ) -> None:
        self.root = Path(root)
        # The gate is the environment's decision, exactly as the acquisition
        # path reads it: an enumerator built without an explicit client must
        # not be able to reach the network on its own.
        self.cfg = config or ClientConfig(enabled=access.enabled_from_env())
        # Built on first request: constructing it eagerly reads the site's
        # robots.txt, which made merely *loading* this module a network call.
        self.client = client
        self.scope = {str(code).strip() for code in scope if str(code).strip()}
        self._requests = 0
        self._cache_hits = 0
        self.failures: list[str] = []

    def _http(self) -> HttpClient:
        """The lazily built HTTP client (see ``__init__``)."""
        client = self.client
        if client is None:
            client = self.client = HttpClient(self.cfg)
        return client

    def _level(self, level: str, parent_code: str) -> list[Region]:
        path = _cache_path(self.root, level, parent_code)
        # Every ``*.json`` under ``regions/<level>/`` is read once per walk:
        # thousands of small files parsed again on each cron run is what made
        # an unchanged walk cost minutes before the first request.
        cached = self._cached_levels(level).get(parent_code or "root")
        if cached is not None:
            self._cache_hits += 1
            return cached
        template = dict(LEVEL_ENDPOINTS)[level]
        url_path = template.format(id=parent_code) if "{id}" in template else template
        try:
            response = self._http().fetch(
                url_path, cache_key=f"region:{level}:{parent_code}"
            )
            self._requests += 1
            rows = parse_level(level, response.json, parent_code)
        except (TransportError, AccessDenied) as exc:
            # One unreachable kecamatan says nothing about the other 199: record
            # it so the next walk retries it, and keep the walk going.
            self.failures.append(f"{level}:{parent_code}")
            raise _LevelFailed(f"{level}:{parent_code}: {exc}") from exc
        _write_cache(path, rows)
        self._cached_levels(level)[parent_code or "root"] = rows
        return rows

    def _cached_levels(self, level: str) -> dict[str, list[Region]]:
        """``parent_code -> rows`` for every cached ``regions/<level>/*.json``.

        One directory listing per level per walk replaces one ``stat`` + ``read``
        + ``parse`` per parent; on a full walk that is tens of thousands of file
        operations saved.
        """
        memo = getattr(self, "_level_memo", None)
        if memo is None:
            memo = self._level_memo = {}
        if level in memo:
            return memo[level]
        rows: dict[str, list[Region]] = {}
        directory = Path(self.root) / "regions" / level
        if directory.is_dir():
            for path in directory.glob("*.json"):
                parsed = _read_cache(path)
                if parsed is not None:
                    rows[path.stem] = parsed
        memo[level] = rows
        return rows

    def categories(self) -> list[dict[str, Any]]:
        """The calculator's own category list, cached by the client."""
        response = self._http().fetch(CATEGORY_QUERY, cache_key="kategori")
        self._requests += 1
        return parse_categories(response.json)

    def disasters(self) -> list[str]:
        """The hazard names the calculator accepts in ``bencana``."""
        response = self._http().fetch(BENCANA_QUERY, cache_key="bencana")
        self._requests += 1
        return parse_disasters(response.json)

    def run(
        self,
        levels: Sequence[str] = ("provinsi", "kabupaten", "kecamatan", "desa"),
    ) -> EnumerationResult:
        """Enumerate the whole tree, stopping at ``levels``' last entry."""
        result = EnumerationResult()
        provinces = self._level_or_empty(result, "provinsi", "")
        result.regions["provinsi"] = {row.code: row for row in provinces}
        if "kabupaten" not in levels:
            return self._finish(result)
        wanted = [p for p in provinces if not self.scope or p.code in self.scope]
        for province in wanted:
            kabupaten = self._level_or_empty(result, "kabupaten", province.code)
            result.regions.setdefault("kabupaten", {}).update(
                {row.code: row for row in kabupaten}
            )
            if not kabupaten:
                result.empty_levels.append(f"kabupaten:{province.code}")
            if "kecamatan" not in levels:
                continue
            for kab in kabupaten:
                kecamatan = self._level_or_empty(result, "kecamatan", kab.code)
                result.regions.setdefault("kecamatan", {}).update(
                    {row.code: row for row in kecamatan}
                )
                if not kecamatan:
                    result.empty_levels.append(f"kecamatan:{kab.code}")
                if "desa" not in levels:
                    continue
                for kec in kecamatan:
                    desa = self._level_or_empty(result, "desa", kec.code)
                    result.regions.setdefault("desa", {}).update(
                        {row.code: row for row in desa}
                    )
                    if not desa:
                        result.empty_levels.append(f"desa:{kec.code}")
        return self._finish(result)

    def _finish(self, result: EnumerationResult) -> EnumerationResult:
        result.requests = self._requests
        result.cache_hits = self._cache_hits
        return result

    def _level_or_empty(
        self, result: EnumerationResult, level: str, parent_code: str
    ) -> list[Region]:
        """``_level`` that records a failed parent and yields no rows."""
        try:
            return self._level(level, parent_code)
        except _LevelFailed:
            return []


def clear_cache(root: Path, level: str | None = None) -> int:
    """Drop cached enumerations so the next walk re-requests them."""
    base = Path(root) / "regions"
    if not base.exists():
        return 0
    targets = [base / level] if level else [base]
    removed = 0
    for target in targets:
        for path in (target.rglob("*.json") if target.exists() else []):
            path.unlink(missing_ok=True)
            removed += 1
    return removed