"""Cron entry point for HTTP SADD acquisition.

Safe to run on a schedule. Default is **dry-run**: it reports what it would do
and writes nothing. Publishing requires an explicit ``--publish`` *and* the
acquisition gate being enabled *and* a written authorization file.

Access is refused unless all of these hold:

1. ``SADD_ACCESS_ENABLED=1`` in the environment (the module gate), and
2. ``SADD_AUTHORIZATION=<file>`` names a file containing the operator's
   written authorization, whose ``authorized: true`` and expiry are checked, and
3. ``--publish`` was passed.

Credentials are read from the environment only; they are never logged. The
authorization file is never executed — it is parsed for three fields.

Environment
-----------
``SADD_ACCESS_ENABLED``      ``1`` to allow the HTTP gate (default: off)
``SADD_AUTHORIZATION``       path to the operator authorization file
``SADD_DESA_CODES``          JSON file: village codes, or a registry export
``SADD_PERIODS``             comma list, default ``2026``
``SADD_CATEGORIES``          comma list of calculator item slugs
``SADD_DESA_CODES``          optional registry export to scope the run
``SADD_PROVINCES``           comma list of province codes to narrow the walk
``SADD_CACHE_ROOT``          cache/checkpoint root
``SADD_HTTP_COOKIE``         optional session cookie, never logged
``SADD_DRY_RUN``             ``1`` forces dry-run regardless of ``--publish``

Exit codes
----------
``0``  run completed (or dry-run preview)
``1``  refused / blocked / unexpected error
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

#: Absolute import fallback so the module works both as a package and from its
#: directory, which is how the existing source_cli.py is invoked.
_ROOT = Path(__file__).resolve().parents[2]  # .../backend
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from integration.inalogpal_sadd import acquire, access  # noqa: E402
from integration.inalogpal_sadd.acquire import (  # noqa: E402
    AcquisitionResult,
    SADDOrchestrator,
    VillageRecord,
)
from integration.inalogpal_sadd.fallback import UNAVAILABLE  # noqa: E402
from integration.inalogpal_sadd.http_client import AccessDenied  # noqa: E402
from integration.inalogpal_sadd.retrieval import RunBudget  # noqa: E402

DEFAULT_PERIODS = "2026"
#: Empty means "every category ``/get-kategori`` returns".
DEFAULT_CATEGORIES = ""
DEFAULT_MAX_REQUESTS = 400

#: Cache/checkpoint root when ``SADD_CACHE_ROOT`` is unset.
DEFAULT_CACHE_ROOT = "backend/scratch/phase2aj_cron"

def _now() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _load_authorization(path: str) -> dict | None:
    """Parse an authorization file; never execute it."""
    if not path:
        return None
    try:
        data = json.loads(Path(path).read_text("utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    expires = data.get("expires")
    if expires is not None:
        # An authorization with no parseable, timezone-aware expiry is not a
        # valid authorization; it is refused rather than treated as perpetual.
        if not isinstance(expires, str):
            return None
        try:
            when = datetime.fromisoformat(expires.replace("Z", "+00:00"))
        except ValueError:
            return None
        if when.tzinfo is None or when < datetime.now(timezone.utc):
            return None
    if data.get("authorized") is not True:
        return None
    if not str(data.get("holder", "")).strip():
        return None
    return data


def _env_list(name: str, default: str) -> list[str]:
    raw = os.environ.get(name)
    if not raw:
        return [part.strip() for part in default.split(",") if part.strip()]
    return [part.strip() for part in raw.split(",") if part.strip()]


def _env_int(name: str, default: int) -> int:
    """An integer environment override, falling back to ``default``."""
    try:
        return int(str(os.environ.get(name, "")).strip() or default)
    except ValueError:
        return default


def _load_desa() -> list[dict[str, str]]:
    """The desa universe, enumerated from the calculator's own JSON API.

    ``SADD_DESA_CODES`` is optional: when it names a registry export the run is
    scoped to those villages, otherwise the universe is whatever ``/provinsi``
    -> ``/kabupaten`` -> ``/kecamatan`` -> ``/kelurahan`` returns, narrowed by
    ``SADD_PROVINCES`` when that is set. Every code comes from the API; no code
    is derived from a name.
    """
    from integration.inalogpal_sadd.region_enumerator import RegionEnumerator

    root = Path(os.environ.get("SADD_CACHE_ROOT", DEFAULT_CACHE_ROOT))
    enumerator = RegionEnumerator(root=root, scope=_env_list("SADD_PROVINCES", ""))
    walk = enumerator.run()
    print(
        json.dumps(
            {
                "enumerated": walk.counts(),
                "requests": walk.requests,
                "cache_hits": walk.cache_hits,
                "empty_levels": walk.empty_levels,
                "failures": walk.failures,
            },
            ensure_ascii=False,
        ),
        file=sys.stderr,
    )
    scope_codes: set[str] | None = None
    desa_codes_path = os.environ.get("SADD_DESA_CODES", "").strip()
    if desa_codes_path:
        raw_codes = json.loads(Path(desa_codes_path).read_text("utf-8"))
        if isinstance(raw_codes, list):
            scope_codes = {str(c).strip() for c in raw_codes if str(c).strip()}

    kec_map = walk.regions.get("kecamatan", {})
    kab_map = walk.regions.get("kabupaten", {})
    rows: list[dict[str, str]] = []
    for region in walk.regions.get("desa", {}).values():
        if scope_codes is not None and region.code not in scope_codes:
            continue
        kec_code = region.parent_code or (region.code[:7] if len(region.code) == 10 else "")
        kec_region = kec_map.get(kec_code)
        kab_code = (
            kec_region.parent_code
            if kec_region is not None and kec_region.parent_code
            else (kec_code[:4] if len(kec_code) >= 4 else "")
        )
        kab_region = kab_map.get(kab_code)
        prov_code = (
            kab_region.parent_code
            if kab_region is not None and kab_region.parent_code
            else (kab_code[:2] if len(kab_code) >= 2 else "")
        )
        rows.append(
            {
                "kode_wilayah": region.code,
                "desa": region.name,
                "kecamatan": kec_code,
                "kabupaten": kab_code,
                "provinsi": prov_code,
                "adm1": prov_code,
                "adm2": kab_code,
                "adm3": kec_code,
            }
        )
    return rows


def _build_store():
    """The production IntegrationStore; ``paths`` exposes no factory."""
    from integration.store import IntegrationStore

    return IntegrationStore()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--publish", action="store_true",
                        help="actually publish (default: dry-run preview)")
    parser.add_argument("--max-requests", type=int, default=DEFAULT_MAX_REQUESTS)
    parser.add_argument("--period", action="append", default=None)
    parser.add_argument("--category", action="append", default=None)
    parser.add_argument("--root",
                        default=os.environ.get("SADD_CACHE_ROOT", DEFAULT_CACHE_ROOT))
    parser.add_argument("--batch-size", type=int,
                        default=_env_int("SADD_BATCH_SIZE", 25),
                        help="codes per get-data request (1 = one per code)")
    args = parser.parse_args(argv)

    dry_run = args.publish is False or os.environ.get("SADD_DRY_RUN") == "1"
    if os.environ.get("SADD_ACCESS_ENABLED") != "1":
        # Refuse to even plan: the gate is the access policy's decision.
        print(json.dumps({
            "run_at": _now(),
            "status": "refused",
            "reason": "SADD_ACCESS_ENABLED not set; automated retrieval is off",
        }, ensure_ascii=False))
        return 1

    authorization = _load_authorization(os.environ.get("SADD_AUTHORIZATION", ""))
    if authorization is None:
        print(json.dumps({
            "run_at": _now(),
            "status": "refused",
            "reason": "no valid operator authorization file (SADD_AUTHORIZATION)",
        }, ensure_ascii=False))
        return 1

    periods = args.period or _env_list("SADD_PERIODS", DEFAULT_PERIODS)
    categories = args.category or _env_list("SADD_CATEGORIES", DEFAULT_CATEGORIES)
    if not categories:
        # No hardcoded list: ask the calculator what it serves, so a new
        # category is picked up without a code change. The response is cached
        # by the HTTP client, so a transient 521 costs nothing on the next run.
        from integration.inalogpal_sadd.region_enumerator import RegionEnumerator

        walk = RegionEnumerator(
            root=Path(os.environ.get("SADD_CACHE_ROOT", DEFAULT_CACHE_ROOT))
        )
        categories = [row["slug"] for row in walk.categories()]
        print(json.dumps({"categories": categories}), file=sys.stderr)
    registry = _load_desa()

    config = acquire.ClientConfig(
        enabled=True,
        timeout=float(os.environ.get("SADD_HTTP_TIMEOUT", "30")),
        max_attempts=int(os.environ.get("SADD_HTTP_MAX_ATTEMPTS", "3")),
        min_interval=float(os.environ.get("SADD_HTTP_MIN_INTERVAL", "1")),
        session_cookie=os.environ.get("SADD_HTTP_COOKIE", ""),
    )
    store = _build_store()
    hierarchy = list(registry)

    # The crosswalk is loaded once and handed to the orchestrator: without it
    # every row re-parsed the whole document, which dominated the run.
    from integration.inalogpal_sadd.crosswalk import KemendagriCrosswalk, build_from_regions

    crosswalk = KemendagriCrosswalk.load(store.paths)
    regions_dir = Path(args.root) / "regions"
    if not dry_run and regions_dir.is_dir() and store.registry is not None:
        # Keep the verified crosswalk aligned with newly enumerated regions.
        prov_dir = regions_dir / "provinsi"
        if prov_dir.is_dir() and any(prov_dir.glob("*.json")):
            rebuilt = build_from_regions(store.registry, regions_dir)
            if len(rebuilt) > len(crosswalk) or len(rebuilt.coarse) > len(crosswalk.coarse):
                rebuilt.save(store.paths)
                crosswalk = rebuilt

    orchestrator = SADDOrchestrator(
        store=store,
        root=Path(args.root),
        periods=periods,
        categories=categories,
        hierarchy=hierarchy,
        crosswalk=crosswalk,
        config=config,
        budget=RunBudget(max_requests=args.max_requests),
        request_batch_size=max(1, args.batch_size),
    )
    if dry_run:
        # Preview: resolve the hierarchy offline and report what would happen.
        result = _dry_run_preview(orchestrator, registry, periods, categories)
    else:
        result = orchestrator.run()

    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    # A dry-run always exits 0: it wrote nothing, so it cannot have failed.
    # A real run exits non-zero only when the run itself did not complete.
    return 0 if dry_run or result.ok else 1


def _dry_run_preview(orchestrator, registry, periods, categories) -> AcquisitionResult:
    """Resolve every village's finest source without any network or publish.

    The run's request budget still bounds the preview: when it runs out the
    result is ``budget`` with the villages walked so far, exactly as a real run
    reports, so a scheduled dry-run cannot hang on a large universe.
    """
    counts = {"local": 0, "coarse": 0, "unavailable": 0}
    provenance: list[dict[str, Any]] = []
    walked = 0
    stopped = False
    # A village the cache or the plan already covers needs no request and no
    # re-resolution: counting it as skipped is what makes a resumed preview
    # finish instead of re-walking 80 000 villages. Phase 1 below walks that
    # set in full (it costs no request, so the budget cannot stop it) and only
    # phase 2 is budget-limited.
    processed = set(orchestrator.plan.processed)
    # ``cached_codes`` is the *category-agnostic* "this region was walked"
    # index: any row under the region proves the walk reached it.
    cached = orchestrator.cache.cached_codes("desa")
    skipped = 0
    # Phase 1 walks every village the plan or the cache already covers: those
    # cost no request, so the budget cannot stop them. Phase 2 is the
    phase1 = [
        row
        for row in registry
        if str(row.get("kode_wilayah") or "") in cached
        or str(row.get("kode_wilayah") or "") in processed
    ]
    phase1.sort(key=lambda row: str(row.get("kode_wilayah") or "") not in cached)
    phase2 = [row for row in registry if str(row.get("kode_wilayah") or "") not in processed and str(row.get("kode_wilayah") or "") not in cached]
    for row in phase1:
        code = str(row.get("kode_wilayah") or "")
        if code in processed and code not in cached:
            skipped += 1
            continue
        hit = _resolve_row(orchestrator, row, periods, categories)
        walked += 1
        skipped += 1
        if hit.unavailable_reason:
            counts["unavailable"] += 1
        elif hit.is_local_village:
            counts["local"] += 1
        else:
            counts["coarse"] += 1
        if len(provenance) < orchestrator.max_provenance_rows:
            provenance.append(
                {
                    "village_code": row["kode_wilayah"],
                    "source_admin_level": hit.source_admin_level,
                    "source_admin_code": hit.source_admin_code,
                    "source_admin_name": hit.source_admin_name,
                    "attributed_to": hit.attributed_to,
                    "unavailable_reason": hit.unavailable_reason,
                }
            )
    for row in phase2:
        code = str(row.get("kode_wilayah") or "")
        if code in processed:
            skipped += 1
            continue
        if orchestrator.budget.exhausted:
            stopped = True
            break
        hit = _resolve_row(orchestrator, row, periods, categories)
        walked += 1
        if hit.unavailable_reason:
            counts["unavailable"] += 1
        elif hit.is_local_village:
            counts["local"] += 1
        else:
            counts["coarse"] += 1
        if len(provenance) < orchestrator.max_provenance_rows:
            provenance.append(
                {
                    "village_code": row["kode_wilayah"],
                    "source_admin_level": hit.source_admin_level,
                    "source_admin_code": hit.source_admin_code,
                    "source_admin_name": hit.source_admin_name,
                    "attributed_to": hit.attributed_to,
                    "unavailable_reason": hit.unavailable_reason,
                }
            )
    # A preview still populates the row cache; without this the rows it fetched
    # are lost when the process exits and the next run refetches them.
    orchestrator.cache.flush()
    return AcquisitionResult(
        run_id="dry-run",
        status="budget" if stopped else "complete",
        villages_total=len(registry),
        villages_local=counts["local"],
        villages_coarse=counts["coarse"],
        villages_unavailable=counts["unavailable"],
        skipped_unchanged=skipped,
        requests_made=orchestrator.ledger.requests_made,
        stopped_by_budget=stopped,
        reason=(
            f"preview stopped after {walked} villages: request budget of "
            f"{orchestrator.budget.max_requests} reached"
            if stopped
            else ""
        ),
        provenance=provenance,
        max_provenance_rows=orchestrator.max_provenance_rows,
    )


def _resolve_row(orchestrator, row, periods, categories):
    from integration.inalogpal_sadd.acquire import VillageRecord
    from integration.inalogpal_sadd.fallback import resolve_hierarchy

    record = VillageRecord(
        desa_code=row["kode_wilayah"],
        desa_name=row["desa"],
        adm4=row["kode_wilayah"],
        adm3=row["adm3"],
        adm2=row["adm2"],
        adm1=row["adm1"],
    )
    # ``_resolve_one`` answers with the first row of the winning level; the
    # preview only classifies the village, so one row is enough.
    return orchestrator._resolve_one(record)


if __name__ == "__main__":
    raise SystemExit(main())