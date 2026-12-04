"""Operator CLI for the Phase 2a integration store.

Examples (run from ``backend/``)::

    python -m integration.cli init
    python -m integration.cli inventory --json
    python -m integration.cli list-datasets
    python -m integration.cli stage --dataset fact_households --source dukcapil \\
        --version DUKCAPIL-2024-S2 --from-file rows.json
    python -m integration.cli validate --dataset fact_households --batch <id>
    python -m integration.cli publish  --dataset fact_households --batch <id>
    python -m integration.cli backups  --dataset fact_households
    python -m integration.cli restore  --dataset fact_households [--label X]
    python -m integration.cli audit    [--limit 20]
    python -m integration.cli schedule

Every command is offline: no network request is made and no model is
imported. The store root comes from ``--store`` or ``SDSS_INTEGRATION_STORE``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from . import inspect as inspect_mod
from . import scheduler as sched_mod
from .paths import StorePaths
from .registry import DesaRegistry
from .sources import DATASETS, get_spec
from .store import IntegrationStore


def _emit(payload: Any) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))


def _make_store(args: argparse.Namespace) -> IntegrationStore:
    return IntegrationStore(StorePaths.at(args.store))


def cmd_init(args: argparse.Namespace) -> int:
    store = _make_store(args)
    registry = DesaRegistry.load(store.paths)
    _emit(
        {
            "store": str(store.paths.root),
            "desa_registry": {"source": registry.source, "count": len(registry)},
            "datasets": sorted(DATASETS),
        }
    )
    return 0


def cmd_inventory(args: argparse.Namespace) -> int:
    _emit(inspect_mod.inventory(hash_models=args.hash_models))
    return 0


def cmd_list_datasets(args: argparse.Namespace) -> int:
    _emit(
        {
            name: {
                "description": spec.description,
                "primary_key": list(spec.primary_key),
                "geo_levels": list(spec.geo_levels),
                "unit": spec.expected_unit,
            }
            for name, spec in DATASETS.items()
        }
    )
    return 0


def cmd_stage(args: argparse.Namespace) -> int:
    store = _make_store(args)
    source_path = Path(args.from_file)
    if not source_path.exists():
        print(f"error: {source_path} not found", file=sys.stderr)
        return 2
    text = source_path.read_text(encoding="utf-8")
    try:
        rows = json.loads(text)
    except ValueError:
        rows = [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(rows, dict):
        rows = [rows]

    provenance = {
        "dataset_version": args.version,
        "importer": args.importer,
        "source_url": args.source_url,
        "file_hash": inspect_mod.sha256_of(source_path),
        "unit": args.unit or (get_spec(args.dataset).expected_unit or ""),
        "note": args.note,
    }
    batch = store.stage_rows(
        args.dataset, rows, source=args.source, provenance=provenance
    )
    _emit({"batch_id": batch.batch_id, "directory": str(batch.directory), "rows": len(rows)})
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    store = _make_store(args)
    spec = get_spec(args.dataset)
    batch = IntegrationStore.load_batch(args.dataset, args.batch, store.paths)
    result = store.validate_batch(batch, spec)
    _emit(result.summary())
    # Row errors or a missing document-level provenance gap both block success.
    return 0 if result.publishable else 1


def cmd_publish(args: argparse.Namespace) -> int:
    store = _make_store(args)
    spec = get_spec(args.dataset)
    batch = IntegrationStore.load_batch(args.dataset, args.batch, store.paths)
    result = store.validate_batch(batch, spec)
    run = store.publish_batch(
        batch, spec, result, actor=args.actor, allow_empty=args.allow_empty, force=args.force
    )
    payload = run.as_dict()
    if run.status not in ("success", "skipped_duplicate"):
        payload["validation"] = result.summary()
    _emit(payload)
    return 0 if run.status in ("success", "skipped_duplicate") else 1


def cmd_backups(args: argparse.Namespace) -> int:
    store = _make_store(args)
    _emit(
        {
            "dataset": args.dataset,
            "published_batch": store.published_batch_id(args.dataset),
            "backups": [p.name for p in store.list_backups(args.dataset)],
        }
    )
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    store = _make_store(args)
    run = store.restore(args.dataset, args.label, actor=args.actor)
    _emit(run.as_dict())
    return 0 if run.status == "restored" else 1


def cmd_audit(args: argparse.Namespace) -> int:
    store = _make_store(args)
    records = store.audit.read()
    if args.dataset:
        records = [r for r in records if r.get("dataset") == args.dataset]
    _emit(records[-args.limit :])
    return 0


def cmd_schedule(args: argparse.Namespace) -> int:
    _emit(sched_mod.describe())
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m integration.cli", description=__doc__)
    parser.add_argument(
        "--store",
        default=None,
        help="integration store root (default: env SDSS_INTEGRATION_STORE or backend/integration_store)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="create the store and the desa index cache")
    p_inv = sub.add_parser("inventory", help="read-only inventory of existing storage")
    p_inv.add_argument("--hash-models", action="store_true")
    sub.add_parser("list-datasets", help="show dataset specs")
    sub.add_parser("schedule", help="show the disabled schedule skeleton")

    p_stage = sub.add_parser("stage", help="copy rows into an isolated staging batch")
    p_stage.add_argument("--dataset", required=True, choices=sorted(DATASETS))
    p_stage.add_argument("--source", required=True)
    p_stage.add_argument("--version", default="", help="dataset version label, e.g. DUKCAPIL-2024-S2")
    p_stage.add_argument("--importer", default="cli")
    p_stage.add_argument("--source-url", default="")
    p_stage.add_argument("--unit", default="")
    p_stage.add_argument("--note", default="")
    p_stage.add_argument("--from-file", required=True, help="JSON array or JSONL rows")

    p_val = sub.add_parser("validate", help="validate a staged batch")
    p_val.add_argument("--dataset", required=True, choices=sorted(DATASETS))
    p_val.add_argument("--batch", required=True)

    p_pub = sub.add_parser("publish", help="publish a validated batch atomically")
    p_pub.add_argument("--dataset", required=True, choices=sorted(DATASETS))
    p_pub.add_argument("--batch", required=True)
    p_pub.add_argument("--actor", default="cli")
    p_pub.add_argument("--allow-empty", action="store_true")
    p_pub.add_argument("--force", action="store_true", help="publish even if identical to current")

    p_bak = sub.add_parser("backups", help="list backups for a dataset")
    p_bak.add_argument("--dataset", required=True, choices=sorted(DATASETS))

    p_res = sub.add_parser("restore", help="restore a backup as the published dataset")
    p_res.add_argument("--dataset", required=True, choices=sorted(DATASETS))
    p_res.add_argument("--label", default=None)
    p_res.add_argument("--actor", default="cli")

    p_aud = sub.add_parser("audit", help="show the audit log")
    p_aud.add_argument("--limit", type=int, default=20)
    p_aud.add_argument("--dataset", default=None)

    return parser


COMMANDS = {
    "init": cmd_init,
    "inventory": cmd_inventory,
    "list-datasets": cmd_list_datasets,
    "stage": cmd_stage,
    "validate": cmd_validate,
    "publish": cmd_publish,
    "backups": cmd_backups,
    "restore": cmd_restore,
    "audit": cmd_audit,
    "schedule": cmd_schedule,
}


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return COMMANDS[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
