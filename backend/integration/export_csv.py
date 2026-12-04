"""Reproducible CSV export of the published datasets.

CSV is a *derived* view of the canonical JSON that lives in the store. Every
export writes a sibling ``.meta.json`` recording the batch id, the published
payload hash, the exported row count, the column order and the export time, so
any CSV can be regenerated and compared.

The three measurements are exported separately (``fact_population``,
``fact_households``, ``fact_needs``) and each keeps its own unit column. A
combined file is only legitimate where an ADM4 join is verified; the caller
supplies that join explicitly, and the exporter never invents one.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .paths import iso_now
from .sources import DATASETS


class ExportError(ValueError):
    """The published dataset cannot be exported without lying about it."""


#: Stable prefixes so heterogeneous rows line up; ``extra_*`` keeps unmapped
#: provenance visible instead of silently dropping it.
_BASE_COLUMNS = (
    "admin_code",
    "granularity",
    "source",
    "unit",
    "value",
    "period",
    "semester",
    "year",
    "disaster_type",
    "category_code",
    "fetched_at",
    "join_status",
)


def columns_for(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """Union of base columns present plus every ``extra_*`` field, ordered."""
    seen = {col for row in rows for col in row}
    ordered = [col for col in _BASE_COLUMNS if col in seen]
    extras = sorted(col for col in seen if col not in _BASE_COLUMNS and col != "duplicate_of_batch")
    return ordered + extras


def _write_csv(rows: Sequence[Mapping[str, Any]], columns: list[str]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({col: "" if row.get(col) is None else row.get(col) for col in columns})
    return buffer.getvalue()


def export_dataset(
    store: Any,
    dataset: str,
    destination: Path,
    *,
    include_extra: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Write ``published/<dataset>.json`` rows to ``destination`` as CSV."""
    if dataset not in DATASETS:
        raise ExportError(f"unknown dataset {dataset!r}")
    document = store.read_published(dataset)
    if not document:
        raise ExportError(f"{dataset} has not been published; nothing to export")

    rows = [dict(r) for r in document.get("rows", [])]
    keep_extra = None if include_extra is None else set(include_extra)
    if keep_extra is not None:
        rows = [
            {k: v for k, v in r.items() if k in _BASE_COLUMNS or k in keep_extra}
            for r in rows
        ]
    columns = columns_for(rows)
    text = _write_csv(rows, columns)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(text, encoding="utf-8", newline="")

    meta = document.get("meta", {})
    stamp = {
        "dataset": dataset,
        "csv": destination.name,
        "rows": len(rows),
        "columns": columns,
        "batch_id": meta.get("batch_id", ""),
        "payload_sha256": meta.get("payload_sha256", ""),
        "csv_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "exported_at": iso_now(),
        "unit": meta.get("provenance", {}).get("unit", ""),
    }
    meta_path = destination.with_suffix(destination.suffix + ".meta.json")
    meta_path.write_text(json.dumps(stamp, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return stamp


def export_join(
    store: Any,
    destination: Path,
    *,
    left: str,
    right: str,
    on: str = "admin_code",
) -> dict[str, Any]:
    """Inner-join two published datasets on ``on``; unmatched stay out of the file.

    The caller names both datasets and the key explicitly: no join is inferred.
    Only rows whose key exists in both published sets are written, so the file
    cannot imply coverage one side does not have.
    """
    left_doc = store.read_published(left)
    right_doc = store.read_published(right)
    if not left_doc or not right_doc:
        raise ExportError("both datasets must be published before a join export")

    left_index: dict[Any, dict] = {r.get(on): r for r in left_doc.get("rows", [])}
    joined: list[dict] = []
    for r in right_doc.get("rows", []):
        match = left_index.get(r.get(on))
        if match is None:
            continue
        row: dict[str, Any] = {on: r.get(on)}
        row.update({f"{right}.{k}": v for k, v in r.items() if k != on})
        row.update({f"{left}.{k}": v for k, v in match.items() if k != on})
        joined.append(row)

    columns: list[str] = [on]
    for r in joined:
        for key in r:
            if key not in columns:
                columns.append(key)
    text = _write_csv(joined, columns)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(text, encoding="utf-8", newline="")

    stamp = {
        "join": {"left": left, "right": right, "on": on},
        "rows": len(joined),
        "columns": columns,
        "csv": destination.name,
        "csv_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "exported_at": iso_now(),
    }
    destination.with_suffix(destination.suffix + ".meta.json").write_text(
        json.dumps(stamp, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return stamp
