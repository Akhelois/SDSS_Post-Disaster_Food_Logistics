"""Kemendagri ``kode_wilayah`` -> BPS ``adm4`` crosswalk, built from code lists.

Why this exists
---------------

InaLogPal SADD is served from Kemendagri-registered region codes; the boundary
registry (:mod:`integration.registry`) holds BPS/batas-desa codes. The two
numbering systems agree on the province segment but diverge below it, so the
same 10-digit string names two different villages:

    1101022001  Kemendagri  Fajar Harapan, Kluet Utara, Aceh Selatan
    1101022001  BPS         Kahat,          Teupah Tengah, Simeulue

Concatenating ``"ID" + kode_wilayah`` (the retired ``export._adm4_from_code``)
binds a Kemendagri row to an unrelated BPS village. This module is the only
place that translation may happen, and it refuses unless a link is proven.

How a link is proven
--------------------

The Kemendagri hierarchy is read from the code-list payloads the InaLogPal page
itself loads (province -> kabupaten -> kecamatan -> desa). The parent level
(province / kabupaten / kecamatan name) must equal the registry's own name for
some BPS village. Inside that set the village must be the **exact name match**,
after upper-casing, dropping apostrophes, and collapsing every other punctuation
run to one space. Aliases are never resolved: ``RUAK`` vs ``Kampung Ruak`` and
``KOTAFAJAR`` vs ``Kota Fajar`` are refused, not guessed, and so is a name that
matches no candidate or more than one.

If a village cannot be proven, the whole nearest parent kecamatan is still
listed with the villages that did map, so the operator sees exactly which code
gaps block a link instead of a single opaque error.

Evidence, not trust
-------------------

The lists carry only ``kode_wilayah`` + ``nama_wilayah``. Their provenance is
recorded (filename + SHA-256) in the cached crosswalk document so an auditor can
re-derive every link from the exact bytes. The crosswalk is cached under
``integration_store/registry/kemendagri_crosswalk.json``.

Mapping is derived from official code-list names only; no third-party KK file is
used as evidence, because such a file carries the same Kemendagri code and name
the list already has and cannot corroborate the BPS code.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, Mapping

from ..paths import BACKEND_DIR, StorePaths, atomic_replace
from ..registry import DesaRecord, DesaRegistry

CACHE_VERSION = "1"
SCRATCH_DIR = BACKEND_DIR / "scratch"

#: The code-list files, by level. Names are the ones the page requests.
PROVINSI_FILE = "sadd_provinsi.json"
KABUPATEN_FILES = ("sadd_kabupaten_11.json",)
KECAMATAN_FILES = ("sadd_kecamatan_1101.json",)
DESA_FILES = ("sadd_kel_1101022.json",)

#: Every list this module was built from; part of the cached document.
SOURCE_FILES: tuple[str, ...] = (
    PROVINSI_FILE,
    *KABUPATEN_FILES,
    *KECAMATAN_FILES,
    *DESA_FILES,
)

VERIFIED = "verified"
#: Kemendagri ``kode_wilayah`` and BPS ``adm4`` digits agree only on the leading
#: 2-digit province segment. Below it they are different codes for different
#: places, at every level (kabupaten, kecamatan, desa), so a string prefix is
#: never proof of identity.
SHARED_PROVINCE = 2

#: A proven link is only meaningful inside the code namespace it was built from.
PROVEN_PROVINCE = "11"

_SPLIT = re.compile(r"[^0-9A-Z]+")


def normalize_name(value: object) -> str:
    """Exact-match form: drop apostrophes, fold other punctuation to one space.

    ``"PASI KUALA BA`U"`` -> ``"PASI KUALA BAU"`` so a stray apostrophe in one
    publisher does not create a false gap. Everything else is compared verbatim:
    no prefix stripping, no plural folding, no abbreviation expansion.
    """
    text = "" if value is None else str(value).upper()
    for mark in ("'", "`", "\u2019"):
        text = text.replace(mark, "")
    return " ".join(_SPLIT.sub(" ", text).split())


@dataclass(frozen=True)
class Link:
    """One proven Kemendagri -> BPS link with the evidence that proves it."""

    kode_wilayah: str
    adm4: str
    desa: str
    kecamatan: str
    kabupaten: str
    provinsi: str
    evidence: str
    status: str = VERIFIED

    @property
    def kode_kecamatan(self) -> str:
        return self.kode_wilayah[:7]

    @property
    def kode_kabupaten(self) -> str:
        return self.kode_wilayah[:4]

#: Digit count of a bare Kemendagri code at each coarse level. A village is 10
#: digits (handled by ``Link``); the three coarser levels are proven here.
DIGITS_BY_LEVEL: dict[str, int] = {
    "provinsi": 2,
    "kabupaten": 4,
    "kecamatan": 7,
}


def level_of(kode: Any) -> str:
    """Admin level a bare Kemendagri ``kode_wilayah`` names, or ``""``."""
    code = "" if kode is None else str(kode).strip()
    if not code.isdigit():
        return ""
    for level, digits in DIGITS_BY_LEVEL.items():
        if len(code) == digits:
            return level
    return "desa" if len(code) == 10 else ""


@dataclass(frozen=True)
class RegionLink:
    """A proven Kemendagri *coarse* code -> BPS ancestor code, with its proof.

    ``admin_code`` is the BPS code of the same region at the same level
    (``ID`` + digits). ``evidence`` proves that identity by names only, so an
    auditor can re-derive it; it has the same ``kemendagri ... == bps ...`` shape
    an ``identity_evidence`` field requires, truncated to this row's level.
    """

    kode_wilayah: str
    admin_code: str
    level: str
    desa: str
    kecamatan: str
    kabupaten: str
    provinsi: str
    evidence: str
    status: str = VERIFIED

    @property
    def name(self) -> str:
        return {
            "provinsi": self.provinsi,
            "kabupaten": self.kabupaten,
            "kecamatan": self.kecamatan,
        }.get(self.level, "")


def _coarse_evidence(level: str, chain: Mapping[str, str], bps: Mapping[str, str]) -> str:
    """``kemendagri <name>/... == bps <name>/...`` down to ``level``.

    The chain ends where the row is published, so the proof names exactly as many
    levels as the ``admin_code`` does and can never claim a finer place it is not.
    """
    order = ("provinsi", "kabupaten", "kecamatan")
    depth = order.index(level) + 1
    left = [normalize_name(chain[level_name]) for level_name in order[:depth]]
    right = [normalize_name(bps[level_name]) for level_name in order[:depth]]
    return f"kemendagri {'/'.join(left)} == bps {'/'.join(right)}"


class RegionResolver:
    """The coarse Kemendagri code -> BPS ancestor links the code lists prove.

    Unlike the village :class:`Link`, a coarse link binds a code to the *region*
    it names, never to a village: matching is scoped to the already-resolved
    parent and the province segment must agree, so a province cannot answer for
    a kabupaten of a different island chain.
    """

    def __init__(self, links: Iterable[RegionLink]) -> None:
        self._by_kode: dict[str, RegionLink] = {}
        for link in links:
            if link.kode_wilayah in self._by_kode:
                raise CrosswalkError(f"duplicate coarse kode_wilayah {link.kode_wilayah}")
            self._by_kode[link.kode_wilayah] = link

    def __len__(self) -> int:
        return len(self._by_kode)

    def codes(self) -> list[str]:
        return sorted(self._by_kode)

    def links(self) -> dict[str, RegionLink]:
        return dict(self._by_kode)

    def get(self, kode_wilayah: Any) -> RegionLink | None:
        return self._by_kode.get(str(kode_wilayah).strip())

    def resolve(self, kode_wilayah: Any) -> RegionLink | None:
        """The VERIFIED link for a coarse code, else ``None`` (never guessed)."""
        link = self.get(kode_wilayah)
        return link if link is not None and link.status == VERIFIED else None

    def to_document(self) -> list[dict]:
        return [asdict(link) for link in (self._by_kode[c] for c in self.codes())]

    @classmethod
    def from_document(cls, rows: Iterable[Mapping]) -> "RegionResolver":
        return cls(RegionLink(**dict(row)) for row in rows)


class CrosswalkError(ValueError):
    """The crosswalk cannot be built or read without guessing."""


class KemendagriCrosswalk:
    """Provable Kemendagri ``kode_wilayah`` -> BPS ``adm4`` links.

    ``gaps`` names every village code that could not be proven, with the reason
    and the BPS candidates that were rejected, so a refused row is explainable.
    """

    def __init__(
        self,
        links: Iterable[Link],
        *,
        sources: Iterable[Mapping] = (),
        gaps: Iterable[Mapping] = (),
        coarse: "RegionResolver | None" = None,
    ) -> None:
        self._by_kode: dict[str, Link] = {}
        for link in links:
            if link.kode_wilayah in self._by_kode:
                raise CrosswalkError(f"duplicate kode_wilayah {link.kode_wilayah}")
            self._by_kode[link.kode_wilayah] = link
        self.sources = [dict(item) for item in sources]
        self.gaps = [dict(item) for item in gaps]
        self.coarse = coarse if coarse is not None else RegionResolver(())

    def __len__(self) -> int:
        return len(self._by_kode)

    def get(self, kode_wilayah: str) -> Link | None:
        return self._by_kode.get(str(kode_wilayah).strip())

    def codes(self) -> list[str]:
        return sorted(self._by_kode)

    def links(self) -> dict[str, Link]:
        """Read-only view of the proven links, keyed by Kemendagri code."""
        return dict(self._by_kode)

    def resolve_region(self, kode_wilayah: Any) -> RegionLink | None:
        """The proven coarse link (province/kabupaten/kecamatan) for ``kode``."""
        return self.coarse.resolve(kode_wilayah)

    def explain(self, kode_wilayah: str) -> tuple[Link | None, str]:
        """The link for ``kode_wilayah`` and why it is (not) usable.

        Returns ``(link, "")`` for a ``VERIFIED`` link, else ``(None, reason)``
        where the reason names the exact gap the official code lists leave.
        """
        code = str(kode_wilayah).strip()
        if not (len(code) == 10 and code.isdigit()):
            return None, f"village code {code!r} is not a 10-digit Kemendagri code"
        if not code.startswith(PROVEN_PROVINCE) and code not in self._by_kode:
            # The cached links are authoritative wherever they reach: a village
            # in a province added to the crosswalk is proven by its own link,
            # not refused by the province the cache happened to be built from.
            return None, (
                f"village code {code} is outside the province the Kemendagri "
                f"code lists were verified for (province {PROVEN_PROVINCE}) and "
                "has no proven link; rebuild the crosswalk from that province's "
                "official lists"
            )
        link = self._by_kode.get(code)
        if link is not None:
            if link.status == VERIFIED:
                return link, ""
            return None, f"village code {code} has crosswalk status {link.status!r}"
        for gap in self.gaps:
            if str(gap.get("kode_wilayah", "")).strip() == code:
                return None, (
                    f"village code {code} is an unproven crosswalk gap: "
                    f"{gap.get('reason', 'no reason recorded')}"
                )
        return None, (
            f"village code {code} is not covered by the Kemendagri code lists "
            "the crosswalk was built from; fetch that kecamatan's official desa list"
        )

    def to_document(self) -> dict:
        return {
            "cache_version": CACHE_VERSION,
            "basis": (
                "official Kemendagri code lists x batas_desa registry; link "
                "requires identical parent names and an exact unique village name"
            ),
            "count": len(self._by_kode),
            "gap_count": len(self.gaps),
            "sources": self.sources,
            "links": [
                asdict(link)
                for link in sorted(self._by_kode.values(), key=lambda x: x.kode_wilayah)
            ],
            "gaps": sorted(self.gaps, key=lambda g: str(g.get("kode_wilayah"))),
            "coarse": self.coarse.to_document(),
        }

    @classmethod
    def from_document(cls, doc: Mapping) -> "KemendagriCrosswalk":
        if doc.get("cache_version") != CACHE_VERSION:
            raise CrosswalkError("crosswalk cache version mismatch")
        return cls(
            (Link(**row) for row in doc["links"]),
            sources=doc.get("sources", []),
            gaps=doc.get("gaps", []),
            coarse=RegionResolver.from_document(doc.get("coarse", [])),
        )

    # -- persistence ------------------------------------------------------
    def save(self, paths: StorePaths) -> Path:
        paths.ensure()
        target = paths.kemendagri_crosswalk
        tmp = target.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(self.to_document(), indent=1, ensure_ascii=False),
            encoding="utf-8",
        )
        atomic_replace(tmp, target)
        return target

    @classmethod
    def load(
        cls,
        paths: StorePaths | None = None,
        *,
        rebuild: bool = False,
    ) -> "KemendagriCrosswalk":
        """Read the cached crosswalk; an empty crosswalk when none exists."""
        paths = paths or StorePaths.at()
        if not rebuild and paths.kemendagri_crosswalk.exists():
            try:
                doc = json.loads(paths.kemendagri_crosswalk.read_text(encoding="utf-8"))
                return cls.from_document(doc)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                raise CrosswalkError(f"unreadable crosswalk cache: {exc}") from exc
        return cls(())


# ---------------------------------------------------------------------------
# building
# ---------------------------------------------------------------------------
def _read_list(path: Path) -> list[dict]:
    if not path.exists():
        raise CrosswalkError(f"code list {path.name} is absent; cannot prove a link")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CrosswalkError(f"code list {path.name} is unreadable: {exc}") from exc
    if not isinstance(payload, list) or not payload:
        raise CrosswalkError(f"code list {path.name} has no rows")
    return payload


def _by_code(rows: Iterable[Mapping]) -> dict[str, str]:
    out: dict[str, str] = {}
    for row in rows:
        code = str(row.get("kode_wilayah") or "").strip()
        name = row.get("nama_wilayah")
        if code:
            out[code] = normalize_name(name)
    return out


def _registry_index(registry: DesaRegistry) -> list[DesaRecord]:
    return [record for record in (registry.get(code) for code in registry.codes()) if record is not None]


def _match_village(
    candidates: list[DesaRecord], desa_name: str
) -> tuple[DesaRecord | None, str]:
    """Exact-name match inside one parent kecamatan; ``(record, refusal)``."""
    exact = [r for r in candidates if normalize_name(r.desa) == desa_name]
    if not exact:
        names = ", ".join(sorted(r.desa for r in candidates)) or "none"
        return None, f"no BPS village in the parent kecamatan is named exactly {desa_name!r} (have: {names})"
    if len(exact) > 1:
        names = ", ".join(sorted(r.adm4 for r in exact))
        return None, f"{len(exact)} BPS villages are named {desa_name!r}: {names}"
    return exact[0], ""


def _build_from_maps(
    registry: DesaRegistry,
    *,
    provinsi: Mapping[str, str],
    kabupaten: Mapping[str, str],
    kecamatan: Mapping[str, str],
    desa: Mapping[str, str],
    evidence: Sequence[Mapping] = (),
) -> KemendagriCrosswalk:
    """Prove every village and coarse link from normalized code -> name maps."""
    records = _registry_index(registry)
    by_kec: dict[tuple[str, str, str], list[DesaRecord]] = {}
    by_kab: dict[tuple[str, str], list[DesaRecord]] = {}
    by_prov: dict[str, list[DesaRecord]] = {}
    for record in records:
        p = normalize_name(record.provinsi)
        k = normalize_name(record.kabupaten)
        kc = normalize_name(record.kecamatan)
        by_prov.setdefault(p, []).append(record)
        by_kab.setdefault((p, k), []).append(record)
        by_kec.setdefault((p, k, kc), []).append(record)

    links: list[Link] = []
    gaps: list[dict] = []
    for kode, desa_name in sorted(desa.items()):
        if len(kode) != 10 or not kode.isdigit():
            raise CrosswalkError(f"village code {kode!r} is not a 10-digit code")
        kec_code, kab_code, prov_code = kode[:7], kode[:4], kode[:2]
        kec_name = kecamatan.get(kec_code)
        kab_name = kabupaten.get(kab_code)
        prov_name = provinsi.get(prov_code)
        if not (kec_name and kab_name and prov_name):
            gaps.append(
                {
                    "kode_wilayah": kode,
                    "nama_wilayah": desa_name,
                    "kecamatan": kec_name or "",
                    "kabupaten": kab_name or "",
                    "provinsi": prov_name or "",
                    "reason": (
                        f"parent list missing for kec={kec_code!r} "
                        f"kab={kab_code!r} prov={prov_code!r}"
                    ),
                }
            )
            continue
        same_kec = by_kec.get((prov_name, kab_name, kec_name), [])
        if not same_kec:
            gaps.append(
                {
                    "kode_wilayah": kode,
                    "nama_wilayah": desa_name,
                    "kecamatan": kec_name,
                    "kabupaten": kab_name,
                    "provinsi": prov_name,
                    "reason": (
                        f"registry has no village in {kec_name}/{kab_name}/{prov_name}"
                    ),
                }
            )
            continue
        record, refusal = _match_village(same_kec, desa_name)
        if record is None:
            gaps.append(
                {
                    "kode_wilayah": kode,
                    "nama_wilayah": desa_name,
                    "kecamatan": kec_name,
                    "kabupaten": kab_name,
                    "provinsi": prov_name,
                    "reason": refusal,
                }
            )
            continue
        links.append(
            Link(
                kode_wilayah=kode,
                adm4=record.adm4,
                desa=record.desa,
                kecamatan=record.kecamatan,
                kabupaten=record.kabupaten,
                provinsi=record.provinsi,
                evidence=(
                    f"kemendagri {desa_name}/{kec_name}/{kab_name}/{prov_name} "
                    f"== bps {normalize_name(record.desa)}/{normalize_name(record.kecamatan)}/"
                    f"{normalize_name(record.kabupaten)}/{normalize_name(record.provinsi)}"
                ),
            )
        )
    coarse = RegionResolver(
        _build_coarse_links(
            records,
            provinsi,
            kabupaten,
            kecamatan,
            by_prov=by_prov,
            by_kab=by_kab,
            by_kec=by_kec,
        )
    )
    return KemendagriCrosswalk(links, sources=evidence, gaps=gaps, coarse=coarse)


def build_from_regions(
    registry: DesaRegistry,
    regions_dir: Path,
) -> KemendagriCrosswalk:
    """Build the verified Kemendagri -> BPS crosswalk from RegionEnumerator cache."""
    regions_dir = Path(regions_dir)
    provinsi: dict[str, str] = {}
    kabupaten: dict[str, str] = {}
    kecamatan: dict[str, str] = {}
    desa: dict[str, str] = {}
    targets = (
        ("provinsi", provinsi),
        ("kabupaten", kabupaten),
        ("kecamatan", kecamatan),
        ("desa", desa),
    )
    file_count = 0
    for level, bucket in targets:
        level_dir = regions_dir / level
        if not level_dir.is_dir():
            continue
        for path in sorted(level_dir.glob("*.json")):
            file_count += 1
            try:
                rows = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, Mapping):
                    continue
                code = str(row.get("code") or row.get("kode_wilayah") or "").strip()
                name = row.get("name") or row.get("nama_wilayah")
                if code:
                    bucket[code] = normalize_name(name)
    return _build_from_maps(
        registry,
        provinsi=provinsi,
        kabupaten=kabupaten,
        kecamatan=kecamatan,
        desa=desa,
        evidence=[{"source": "region_enumerator_cache", "dir": str(regions_dir), "files": file_count}],
    )


def build(
    registry: DesaRegistry,
    *,
    scratch_dir: Path | None = None,
    sources: tuple[str, ...] = SOURCE_FILES,
) -> KemendagriCrosswalk:
    """Prove every village link the official code lists allow; record the rest."""
    scratch_dir = Path(scratch_dir or SCRATCH_DIR)
    files = {name: scratch_dir / name for name in sources}
    evidence: list[dict] = []
    for name, path in files.items():
        if not path.exists():
            raise CrosswalkError(f"code list {name} is absent from {scratch_dir}")
        evidence.append(
            {
                "file": name,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "bytes": path.stat().st_size,
            }
        )

    # Every ``sadd_<level>_<parent>.json`` present is a list the API served for
    # a province that was actually enumerated, so the crosswalk covers exactly
    # the provinces the walk reached rather than the one hardcoded at import.
    provinsi = _by_code(_read_list(files[PROVINSI_FILE])) if PROVINSI_FILE in files else {}
    kabupaten: dict[str, str] = {}
    kecamatan: dict[str, str] = {}
    desa: dict[str, str] = {}
    for name in sorted(set(sources) | {p.name for p in scratch_dir.glob("sadd_*.json")}):
        path = scratch_dir / name
        # A list the API answered with no rows proves nothing; skip it rather
        # than aborting the whole build over one empty province.
        if path.exists() and path.stat().st_size <= 2:
            continue
        if name in KABUPATEN_FILES or name.startswith("sadd_kabupaten_"):
            kabupaten.update(_by_code(_read_list(path)))
        elif name in KECAMATAN_FILES or name.startswith("sadd_kecamatan_"):
            kecamatan.update(_by_code(_read_list(path)))
        elif name in DESA_FILES or name.startswith("sadd_kel_"):
            desa.update(_by_code(_read_list(path)))

    return _build_from_maps(
        registry,
        provinsi=provinsi,
        kabupaten=kabupaten,
        kecamatan=kecamatan,
        desa=desa,
        evidence=evidence,
    )


def _unique_admin_code(records: list[DesaRecord], attr: str) -> str:
    """The one BPS ``attr`` code shared by ``records``, or ``""`` if ambiguous."""
    codes = {getattr(record, attr) for record in records}
    return next(iter(codes)) if len(codes) == 1 else ""


def _build_coarse_links(
    records: list[DesaRecord],
    provinsi: Mapping[str, str],
    kabupaten: Mapping[str, str],
    kecamatan: Mapping[str, str],
    *,
    by_prov: Mapping[str, list[DesaRecord]] | None = None,
    by_kab: Mapping[tuple[str, str], list[DesaRecord]] | None = None,
    by_kec: Mapping[tuple[str, str, str], list[DesaRecord]] | None = None,
) -> list[RegionLink]:
    """Prove province/kabupaten/kecamatan codes by exact normalized names.

    A level is bound only against BPS records whose *already-resolved parent*
    name agrees, so a code cannot borrow a same-named region from another
    province or kabupaten. An ambiguous name (two BPS ancestors share it) is
    left unlinked rather than guessed.
    """
    links: list[RegionLink] = []

    def bind(
        kode: str,
        level: str,
        chain: Mapping[str, str],
        matches: list[DesaRecord],
        attr: str,
    ) -> None:
        admin_code = _unique_admin_code(matches, attr)
        if not admin_code:
            return
        record = matches[0]
        bps = {
            "provinsi": record.provinsi,
            "kabupaten": record.kabupaten,
            "kecamatan": record.kecamatan,
        }
        links.append(
            RegionLink(
                kode_wilayah=kode,
                admin_code=admin_code,
                level=level,
                desa="",
                kecamatan=record.kecamatan,
                kabupaten=record.kabupaten,
                provinsi=record.provinsi,
                evidence=_coarse_evidence(level, chain, bps),
            )
        )

    for prov_code, prov_name in sorted(provinsi.items()):
        matches = (
            list(by_prov.get(prov_name, ()))
            if by_prov is not None
            else [r for r in records if normalize_name(r.provinsi) == prov_name]
        )
        bind(
            prov_code,
            "provinsi",
            {"provinsi": prov_name},
            matches,
            "adm1",
        )

    for kab_code, kab_name in sorted(kabupaten.items()):
        prov_name = provinsi.get(kab_code[:2])
        if not prov_name:
            continue
        matches = (
            list(by_kab.get((prov_name, kab_name), ()))
            if by_kab is not None
            else [
                r
                for r in records
                if normalize_name(r.kabupaten) == kab_name
                and normalize_name(r.provinsi) == prov_name
            ]
        )
        bind(
            kab_code,
            "kabupaten",
            {"provinsi": prov_name, "kabupaten": kab_name},
            matches,
            "adm2",
        )

    for kec_code, kec_name in sorted(kecamatan.items()):
        kab_name = kabupaten.get(kec_code[:4])
        prov_name = provinsi.get(kec_code[:2])
        if not (kab_name and prov_name):
            continue
        matches = (
            list(by_kec.get((prov_name, kab_name, kec_name), ()))
            if by_kec is not None
            else [
                r
                for r in records
                if normalize_name(r.kecamatan) == kec_name
                and normalize_name(r.kabupaten) == kab_name
                and normalize_name(r.provinsi) == prov_name
            ]
        )
        bind(
            kec_code,
            "kecamatan",
            {"provinsi": prov_name, "kabupaten": kab_name, "kecamatan": kec_name},
            matches,
            "adm3",
        )

    return links
