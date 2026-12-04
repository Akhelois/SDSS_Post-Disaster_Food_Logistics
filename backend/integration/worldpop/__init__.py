"""Isolated WorldPop API v3 integration (Phase 2b C3 + C4).

Nothing in this package writes to ``backend/output/`` or ``backend/model/``,
touches the application services, calls a model, or creates a store outside
the integration side-store. It is *offline by construction*: :mod:`client`
never issues a request unless a caller supplies an ``HttpTransport``.

Modules
-------
``identity``    release identity, provenance values, canonical hashing
``planner``     pre-flight validation, deterministic batch planning, resume
``client``      v3 ``/batch`` client: concurrency, retry, re-split, coverage
``population``  v3 ``/population`` adapter for the one isolated over-vertex
                desa (disjoint-part chunking; exact union totals)
``ingest``      response -> ``fact_population`` rows with per-row provenance
``plan_cli``    operator entry point (``python -m integration.worldpop.plan_cli``)

The planner index lives **beside** the store root (``<root>.worldpop/``), never
inside ``backend/output/`` or ``backend/model/`` and never inside the store's
published tree.
"""

__all__ = ["identity", "planner", "client", "population", "ingest", "plan_cli"]
__version__ = "2c.0"
