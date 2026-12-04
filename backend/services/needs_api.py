"""Read-only HTTP view of published ``fact_needs`` for the operator API.

Mounted by ``backend.main`` under ``/api``. Every response is produced by
:mod:`integration.needs_view`, which reads only the published store and keeps
each village's dynamic item records separate. Two engines may contribute rows;
``source`` tells them apart. An unpublished dataset is reported as
unavailable, never as an empty list of zeros.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter

from integration.needs_view import (
    NeedsViewError,
    export_needs_csv,
    needs_overview,
    village_needs,
)
from integration.region_catalog import coverage as coverage_report
from integration.store import IntegrationStore

router = APIRouter(prefix="/needs", tags=["needs"])

#: Rewrite the CSV edge only when the environment names an explicit store; the
#: default store path is resolved the same way the CLI resolves it.
EXPORT_NAME = "needs_dynamic.csv"


def _store() -> IntegrationStore:
    return IntegrationStore(paths=None)


@router.get("")
def needs_index() -> dict:
    """Per-village needs with the items actually published for each village."""
    try:
        return needs_overview(_store())
    except Exception as exc:  # never serve a guessed document
        return {"status": "error", "reason": str(exc), "regions": []}


@router.get("/coverage")
def needs_coverage() -> dict:
    """Per-level SADD coverage; a level with no rows is ``unavailable``, not 0.

    ``local`` counts villages with their own rows; ``geographic`` counts the
    villages reachable through their own or an ancestor's rows, computed over
    the real boundary hierarchy (never over code prefixes).
    """
    store = _store()
    try:
        from integration.needs_view import _hierarchy_index

        return coverage_report(
            store.read_published("fact_needs"),
            registry=store.registry,
            hierarchy=_hierarchy_index(store),
        )
    except Exception as exc:  # never serve a guessed coverage map
        return {"status": "error", "reason": str(exc), "levels": {}}


@router.get("/{admin_code}")
def needs_for_village(admin_code: str) -> dict:
    """One region's records, kept apart from any coarser fallback.

    ``local`` holds the region's own published rows. When it has none,
    ``fallback`` names the nearest coarser region that does — labelled with its
    own level and origin code, never merged into ``local`` and never attributed
    to the requested region. Absent everywhere is ``no_records``, never zeros.
    """
    try:
        return village_needs(_store(), admin_code)
    except Exception as exc:
        return {
            "admin_code": admin_code.upper(),
            "status": "error",
            "reason": str(exc),
            "local": {"items": []},
            "fallback": None,
        }


@router.post("/export")
def needs_export() -> dict:
    """Write the dynamic needs CSV and its sidecar; return both hashes."""
    store = _store()
    destination = Path(store.paths.root) / "exports" / EXPORT_NAME
    try:
        return export_needs_csv(store, destination)
    except NeedsViewError as exc:
        return {"status": "unavailable", "reason": str(exc)}
