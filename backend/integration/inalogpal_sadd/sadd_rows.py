"""Bind parsed SADD rows to the BPS region the crosswalk proves.

Every way a SADD export enters the store must stamp the same identity: for a
village, the proven ``adm4`` and the registry hierarchy of that village; for a
coarser observation, the level-appropriate ``adm1``/``adm2``/``adm3`` code and
the coarse proof. Doing that in one place is what stops the batch importer, the
ingest layer and the CLI from disagreeing about which region a number belongs to.

A Kemendagri ``kode_wilayah`` never becomes ``"ID" + kode``: those two strings
name different places below the province, so an unproven code leaves every level
empty for the caller to refuse. A coarse row always keeps ``adm4`` empty, so its
derived ``granularity`` is a coarser level and allocation guards never treat it
as a village.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from ..store import IntegrationStore
from .crosswalk import KemendagriCrosswalk

#: Coarse level -> the row field the validator picks that level from.
_COARSE_FIELD: dict[str, str] = {
    "provinsi": "adm1",
    "kabupaten": "adm2",
    "kecamatan": "adm3",
}


def bound_rows(
    store: IntegrationStore,
    rows: Sequence[Mapping[str, Any]],
    crosswalk: KemendagriCrosswalk | None = None,
) -> list[dict]:
    """Return every row, bound to its crosswalk-proven region where possible.

    A village code resolves to a ``VERIFIED`` village link and is stamped with
    ``adm4`` plus the registry hierarchy. A coarser code resolves to a coarse
    link and is stamped with the matching ``adm{1,2,3}`` code and proof, leaving
    ``adm4`` empty. A code that resolves to neither
    keeps every level empty and gains no proof, so the caller decides how to
    refuse it: the batch importer quarantines the file, the CLI drops the row and
    the ingest layer leaves it for the validator.
    """
    table = crosswalk
    if table is None:
        paths = getattr(store, "paths", None)
        if paths is not None:
            table = KemendagriCrosswalk.load(paths)
        else:
            # No crosswalk and no place to load one: bind nothing. The caller
            # must prove identity another way, never by guessing ``"ID"+code``.
            table = KemendagriCrosswalk(())
    out: list[dict] = []
    for row in rows:
        code = str(row.get("kode_wilayah") or "").strip()
        link, _ = table.explain(code) if code else (None, "")
        enriched = dict(row)
        enriched["adm4"] = link.adm4 if link is not None else ""
        if link is not None:
            enriched["identity_evidence"] = link.evidence
        else:
            # A coarse row keeps ``adm4`` empty: ``granularity`` is derived from
            # the finest bound level, so the allocation guard (:func:`_pick_level`
            # re-checks it) never joins an ancestor to a village.
            region = table.resolve_region(code) if code else None
            if region is not None:
                enriched[_COARSE_FIELD[region.level]] = region.admin_code
                enriched["identity_evidence"] = region.evidence
        # The registry only *enriches* the row with human names; a store without
        # one must still produce a bound row, so a missing registry is not fatal.
        registry = getattr(store, "registry", None)
        record = registry.get(enriched["adm4"]) if registry is not None and enriched["adm4"] else None
        if record is not None:
            enriched.update(
                adm3=record.adm3,
                adm2=record.adm2,
                adm1=record.adm1,
                adm0=record.adm0,
                desa=record.desa,
                kecamatan=record.kecamatan,
                kabupaten=record.kabupaten,
                provinsi=record.provinsi,
            )
        out.append(enriched)
    return out
