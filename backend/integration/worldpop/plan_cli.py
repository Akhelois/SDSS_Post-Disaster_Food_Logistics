"""Operator entry point for the WorldPop sync (Phase 2b C3 + C4).

Examples (run from ``backend/``)::

    # Offline: validate the boundary dataset and print the deterministic plan
    python -m integration.worldpop.plan_cli plan

    # Offline: show the completion index state for a plan
    python -m integration.worldpop.plan_cli status

    # Live: run one sync (explicit opt-in to network access) and publish once
    python -m integration.worldpop.plan_cli run --years 2025 --confirm-network

The default is a *dry plan*: no request is made unless ``--confirm-network`` is
passed. ``--store`` / ``SDSS_INTEGRATION_STORE`` select the store root; the
completion index is ``<store_root>.worldpop/``.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Sequence

from ..paths import StorePaths
from . import boundary
from .client import UrllibTransport
from .identity import Release
from .planner import CompletionIndex, Plan, plan_batches
from .runner import DEFAULT_YEARS, RunError, run_sync


def _emit(payload: Any) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))


def _load_cached_release(paths: StorePaths) -> Release:
    """Read the release identity recorded by the last published sync."""
    from ..store import IntegrationStore

    document = IntegrationStore(paths).read_published("fact_population")
    if not document:
        raise SystemExit("no published fact_population; run a sync first or pass --release")
    provenance = document.get("meta", {}).get("provenance", {})
    recorded_release = str(provenance.get("release", ""))
    if not recorded_release:
        raise SystemExit("published document carries no release identity")
    return _release_from_identity(recorded_release)


def _release_from_identity(identity_text: str) -> Release:
    """Reconstruct the release identity for planning; no other field is invented."""
    release, _, resolution = identity_text.rpartition("_")
    if not release or not resolution.endswith("m") or not resolution[:-1].isdigit():
        raise SystemExit(f"release identity {identity_text!r} is not <PREFIX>_<ID>m")
    return Release(
        release=release,
        resolution_m=int(resolution[:-1]),
        dataset="",
        licence_name="",
        licence_url="",
        citation_doi="",
        years=(),
    )


def _build_plan(args: argparse.Namespace) -> tuple[StorePaths, list, Plan]:
    paths = StorePaths.at(args.store)
    facts = boundary.load_features(args.boundary)
    if args.release:
        release = _release_from_identity(args.release)
    else:
        release = _load_cached_release(paths)
    plan = plan_batches(
        facts, release=release.identity, years=args.years, batch_years=args.batch_years
    )
    return paths, facts, plan


def cmd_plan(args: argparse.Namespace) -> int:
    paths, facts, plan = _build_plan(args)
    index = CompletionIndex.for_store(paths.root)
    done = index.matching(plan)
    pending = [b.batch_id for b in plan.batches + plan.fallbacks if b.batch_id not in done]
    _emit(
        {
            "plan": plan.summary(),
            "isolated": [i.as_dict() for i in plan.isolated],
            "completion_index": str(index.path),
            "completed_batches": len(done),
            "pending_batches": len(pending),
        }
    )
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    paths, _facts, plan = _build_plan(args)
    index = CompletionIndex.for_store(paths.root)
    known = index.load()
    matching = index.matching(plan)
    stale = sorted(set(known) - set(matching))
    _emit(
        {
            "plan": plan.summary(),
            "completion_index": str(index.path),
            "recorded": len(known),
            "matching": len(matching),
            "stale": stale[:50],
            "stale_count": len(stale),
        }
    )
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    if not args.confirm_network:
        # A live sync always hits the API; running without consent is an operator
        # error, not a stack trace. Say what to do and exit 2.
        print(
            "refusing to run: a live sync issues WorldPop API requests and "
            "publishes the dataset.\nRe-run with --confirm-network to proceed, "
            "or use `plan` / `status` for an offline preview.",
            file=sys.stderr,
        )
        return 2
    try:
        outcome = run_sync(
            store_root=args.store,
            transport=UrllibTransport(timeout=args.timeout),
            boundary_path=args.boundary,
            years=args.years,
            batch_years=args.batch_years,
            publish=not args.dry_run,
            actor=args.actor,
        )
    except RunError as exc:
        print(f"run refused: {exc}", file=sys.stderr)
        return 2
    _emit(outcome.as_dict())
    # ``planned`` on a dry run is success (the work was done but not published);
    # ``refused`` / ``failed`` / ``rate_limited`` are not.
    return 0 if outcome.status in ("published", "unchanged", "planned") else 1

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m integration.worldpop.plan_cli", description=__doc__
    )
    parser.add_argument("--store", default=None)
    parser.add_argument("--boundary", default=None, help="override the desa parquet")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_plan_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--years", type=int, nargs="+", default=list(DEFAULT_YEARS))
        p.add_argument("--batch-years", type=int, default=1)

    def add_release_arg(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--release",
            default=None,
            help="offline plan: release identity <PREFIX>_<ID>m; default: the published one",
        )

    p_plan = sub.add_parser("plan", help="offline: print the deterministic plan")
    add_plan_args(p_plan)
    add_release_arg(p_plan)

    p_status = sub.add_parser("status", help="offline: show completion-index state")
    add_plan_args(p_status)
    add_release_arg(p_status)

    # ``run`` deliberately has no ``--release``: a live sync fetches the
    # catalogue for full provenance, and a bare identity string could only
    # produce an incomplete licence/citation block.
    p_run = sub.add_parser("run", help="run one sync (publishes once when complete)")
    add_plan_args(p_run)
    p_run.add_argument(
        "--confirm-network",
        action="store_true",
        help="required: actually issue API requests and publish",
    )
    p_run.add_argument("--dry-run", action="store_true", help="execute but do not publish")
    p_run.add_argument("--actor", default="worldpop-cli")
    p_run.add_argument("--timeout", type=float, default=120.0)
    return parser



COMMANDS = {"plan": cmd_plan, "status": cmd_status, "run": cmd_run}


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return COMMANDS[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
