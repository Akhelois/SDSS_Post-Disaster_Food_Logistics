"""Read-only HTTP view of the Detail Alokasi payload.

Mounted by ``backend.main`` under ``/api``. Each call answers for exactly one
ADM4 village and returns its published SADD catalog in three categories that are
never merged: Estimasi SADD, Data Real SADD and Prediksi Model SDSS. A village
without published rows is ``no_records``; a missing model input is
``prediction_unavailable`` with the reason — the route never falls back to
arithmetic and never borrows a neighbouring village's numbers.
"""

from __future__ import annotations

from fastapi import APIRouter

from integration.store import IntegrationStore
from services.region_allocation import allocation_summary, build_allocation

router = APIRouter(prefix="/allocation", tags=["allocation"])


_CACHED_STORE: IntegrationStore | None = None
_CACHED_MTIMES: dict[str, int] = {}
_WATCHED_DATASETS = (
    "fact_needs",
    "fact_households",
    "fact_population",
    "fact_impact",
)
_INDEX_ATTRS = {
    "fact_needs": ("_nv_region_index", "_nv_level_index"),
}


def _store() -> IntegrationStore:
    global _CACHED_STORE
    if _CACHED_STORE is None:
        _CACHED_STORE = IntegrationStore(paths=None)
    changed = []
    for dataset in _WATCHED_DATASETS:
        path = _CACHED_STORE.paths.published_file(dataset)
        mtime = path.stat().st_mtime_ns if path.exists() else -1
        if mtime != _CACHED_MTIMES.get(dataset):
            _CACHED_MTIMES[dataset] = mtime
            changed.append(dataset)
    for dataset in changed:
        _CACHED_STORE.invalidate_published(dataset)
        for attr in _INDEX_ATTRS.get(dataset, ()):
            if hasattr(_CACHED_STORE, attr):
                delattr(_CACHED_STORE, attr)
    return _CACHED_STORE


@router.get("")
def allocation_index() -> dict:
    """Coverage of the dynamic catalog across every published village."""
    try:
        return allocation_summary(_store())
    except Exception as exc:  # never serve a guessed document
        return {"status": "error", "reason": str(exc), "villages": []}


@router.get("/{admin_code}")
def allocation_for_village(admin_code: str) -> dict:
    """One village's Detail Alokasi: catalog + three kept-apart categories."""
    try:
        return build_allocation(_store(), admin_code)
    except Exception as exc:
        return {
            "admin_code": admin_code.upper(),
            "status": "error",
            "reason": str(exc),
            "items": [],
        }
