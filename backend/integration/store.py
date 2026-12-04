"""Staging, validation-driven publication, backup and restore.

Lifecycle of one import (Phase 2a requirement 4D):

1. :meth:`IntegrationStore.stage_rows` writes incoming rows into an isolated
   batch directory under ``staging/<dataset>/<batch_id>/``. Staging is never
   served to the application.
2. :meth:`validate_batch` applies :mod:`integration.validation` plus the
   provenance contract. A batch with any rejection is not publishable.
3. :meth:`publish_batch` writes the dataset to a temporary file in the same
   directory as the published file, fsyncs, then ``os.replace``-s it into
   place. Readers see either the old file or the new file, never a partial one.
4. The previously published document is copied to
   ``backups/<dataset>/<batch_id>.json`` before the swap so
   :meth:`restore` can return to it.
5. Every attempt appends a :class:`~integration.audit.SyncRun` line.

A failure at any step leaves the previously published dataset untouched.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from . import audit as audit_mod
from .audit import AuditLog, RunLock, SyncRun
from .paths import StorePaths, atomic_replace, iso_now
from .registry import DesaRegistry
from .sources import (
    DatasetSpec,
    check_provenance,
    normalize_source,
    primary_key_of,
)
from .validation import ValidationResult, validate_rows

FORMAT_VERSION = "2b.1"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_hash(rows: Iterable[Mapping[str, Any]]) -> str:
    """Stable content hash independent of input ordering and formatting."""
    normalized = sorted(
        json.dumps(row, sort_keys=True, ensure_ascii=False, default=str) for row in rows
    )
    return _sha256_bytes("\n".join(normalized).encode("utf-8"))


#: Header of a published document whose own hash field must be excluded.
_DOCUMENT_HASH_FIELD = "document_sha256"


def canonical_document_bytes(document: Mapping[str, Any]) -> bytes:
    """The exact published serialization, minus ``meta.document_sha256``.

    ``document_sha256`` is the hash of this byte string, so a reader can
    recompute it from the published file alone by deleting that one field and
    re-serializing with the same canonical options.
    """
    clone = {key: value for key, value in document.items()}
    meta = dict(clone.get("meta") or {})
    meta.pop(_DOCUMENT_HASH_FIELD, None)
    clone["meta"] = meta
    return json.dumps(clone, ensure_ascii=False, indent=1, sort_keys=True).encode("utf-8")
#: Ledger statuses that are not a resolved value (never a published row).
UNRESOLVED_STATUSES: tuple[str, ...] = (
    "unrecorded",
    "planned",
    "failed",
    "missing_response",
    "invalid_response",
    "geometry_failure",
)
#: Row fields that describe *how* a value was acquired, not the value itself.
#: A re-acquisition of the same value legitimately changes them, so they never
#: make a re-published key a conflict; every other field must agree.
_ACQUISITION_METADATA: frozenset[str] = frozenset(
    {"retrieved_at_utc", "request_id", "response_sha256", "deduplication_counts"}
)

#: Fields a validated row may carry that are annotations, not values.
_ROW_ANNOTATIONS: frozenset[str] = frozenset({"duplicate_of_batch"})

#: Row fields that identify *which delivery* produced a value. A re-delivery
#: under a new release or a redrawn boundary legitimately changes the value:
#: the incoming row **supersedes** the published one instead of contradicting
#: it (Phase 2m). Only a differing value under the *same* release and the
#: *same* geometry is a genuine conflict.
_SUPERSESSION_FIELDS: tuple[str, ...] = ("release", "geometry_sha256")


def comparable_row(row: Mapping[str, Any]) -> dict:
    """The value-bearing part of a row (acquisition metadata stripped)."""
    return {
        key: value
        for key, value in row.items()
        if key not in _ACQUISITION_METADATA and key not in _ROW_ANNOTATIONS
    }


def row_sort_key(spec: DatasetSpec, row: Mapping[str, Any]) -> tuple:
    """Deterministic, order-free sort key for a published row."""
    return tuple(str(part) for part in primary_key_of(spec, row))


def _merge_with_published(
    spec: DatasetSpec,
    current: Mapping[str, Any] | None,
    result: ValidationResult,
    *,
    replace: bool = True,
) -> tuple[list[dict], dict[str, Any]]:
    """Reconcile the published rows with the validated batch rows.

    Returns ``(rows, report)``. ``report`` records, per key, whether the
    incoming row was new, identical, superseding or conflicting, plus the
    exact old and new rows for every conflict so an auditor can reconcile
    without guessing. Rows are ordered by primary key, so the result is a
    pure function of its inputs.

    Two documented policies share this reconciliation:

    * ``replace=False`` (``publish_union``) — the document becomes the union:
      the incoming row wins, every other published key is retained.
    * ``replace=True`` (``publish_batch``) — the document becomes exactly the
      batch's rows; a genuine contradiction is refused unless ``force``.

    A *conflict* is the same key, the same release **and** the same geometry,
    but a different value: two irreconcilable deliveries of one fact. A
    differing value under a different release, a redrawn boundary, or a row
    set that cannot name its delivery at all (e.g. Dukcapil households) is a
    **supersession** — the incoming row is authoritative (see
    :func:`_is_supersession`). Either way the event is reported, never silent.
    """
    retained: dict[tuple, dict] = {}
    for row in (current or {}).get("rows", []):
        retained[primary_key_of(spec, row)] = dict(row)
    incoming = {primary_key_of(spec, row): dict(row) for row in result.valid_rows}
    added: list[str] = []
    identical: list[str] = []
    superseded: list[dict] = []
    replaced: list[dict] = []
    conflicts: list[dict] = []
    for key, new_row in incoming.items():
        label = "/".join(str(part) for part in key)
        old_row = retained.get(key)
        if old_row is None:
            added.append(label)
        elif comparable_row(old_row) == comparable_row(new_row):
            identical.append(label)
        elif replace:
            # Replacement is a whole-document swap: every published key is
            # dropped. Only the caller's ``force`` makes that publishable.
            replaced.append(
                {
                    "key": label,
                    "previous": old_row,
                    "incoming": new_row,
                    "reasons": _supersession_reasons(old_row, new_row),
                }
            )
        elif _is_supersession(old_row, new_row):
            # A union supersedes only when the delivery itself changed (new
            # release or redrawn boundary); a row that cannot name either
            # (Dukcapil households) also supersedes rather than clash.
            superseded.append(
                {
                    "key": label,
                    "previous": old_row,
                    "incoming": new_row,
                    "reasons": _supersession_reasons(old_row, new_row),
                }
            )
        else:
            conflicts.append({"key": label, "previous": old_row, "incoming": new_row})
        if not replace:
            retained[key] = new_row
    if replace:
        # Keys the swap drops entirely: published but not re-delivered.
        for key, old_row in retained.items():
            if key not in incoming:
                replaced.append(
                    {
                        "key": "/".join(str(part) for part in key),
                        "previous": old_row,
                        "incoming": None,
                        "reasons": ["dropped"],
                    }
                )
        merged = sorted(incoming.values(), key=lambda row: row_sort_key(spec, row))
    else:
        merged = sorted(retained.values(), key=lambda row: row_sort_key(spec, row))
    report = {
        "mode": "replace" if replace else "union",
        "policy": (
            "whole-document swap; superseded keys are backed up"
            if replace
            else "incoming-wins per key; a changed value under the same "
            "release and geometry requires explicit overwrite"
        ),
        "previous_rows": len((current or {}).get("rows", [])),
        "incoming_rows": len(result.valid_rows),
        "merged_rows": len(merged),
        "retained_rows": len(retained) - len(incoming),
        "added": len(added),
        "identical": len(identical),
        "superseded": len(superseded),
        "replaced": len(replaced),
        "conflicts": len(conflicts),
        "added_keys": added,
        "identical_keys": identical,
        "superseded_keys": sorted(item["key"] for item in superseded),
        "superseded_detail": superseded,
        "replaced_keys": sorted(item["key"] for item in replaced),
        "replaced_detail": replaced,
        "conflict_keys": sorted(c["key"] for c in conflicts),
        "conflict_detail": conflicts,
    }
    return merged, report


def document_hash(document: Mapping[str, Any]) -> str:
    """Hash of :func:`canonical_document_bytes` (recomputable from the file)."""
    return _sha256_bytes(canonical_document_bytes(document))

def _atomic_write(path: Path, payload: bytes) -> None:
    """Write ``payload`` to ``path`` atomically (same-dir temp + replace)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with open(tmp, "wb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    atomic_replace(tmp, path)
    try:  # directory fsync is best-effort; not supported on every host
        dir_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except (OSError, ValueError):
        pass

def _spec_meta(spec: DatasetSpec) -> dict:
    """Self-describing spec block for a published document's ``meta.spec``."""
    meta = {
        "primary_key": list(spec.primary_key),
        "unit": spec.expected_unit,
        "geo_levels": list(spec.geo_levels),
    }
    if spec.row_provenance:
        meta["row_provenance"] = {
            source: profile.as_meta()
            for source, profile in sorted(spec.row_provenance.items())
        }
    return meta


def _spec_from_meta(meta: Mapping[str, Any]) -> DatasetSpec | None:
    """Rebuild the minimal spec a retraction needs from ``meta.spec``.

    Only the primary key and geometry are read, which is all a retraction uses
    (uniqueness of the surviving rows). Missing or malformed blocks yield
    ``None`` rather than a guessed spec.
    """
    block = meta.get("spec")
    if not isinstance(block, Mapping):
        return None
    primary_key = block.get("primary_key")
    geo_levels = block.get("geo_levels")
    if not primary_key or not geo_levels:
        return None
    # The reconstructed spec only extracts primary keys, so every non-admin
    # key is declared as text to satisfy the shape contract; no row is
    # re-validated against it.
    key = tuple(primary_key)
    return DatasetSpec(
        name=str(meta.get("dataset", "")),
        description="reconstructed for retraction",
        primary_key=key,
        geo_levels=tuple(geo_levels),
        required_text=tuple(k for k in key if k != "admin_code"),
    )


@dataclass
class Batch:
    """Reference to a staged batch on disk."""

    dataset: str
    batch_id: str
    directory: Path
    rows_path: Path
    meta_path: Path
    rows: list[dict]
    meta: dict

    @property
    def file_hash(self) -> str:
        return self.meta.get("payload_sha256", "")


class IntegrationStore:
    """Facade over :class:`StorePaths` that owns the import lifecycle."""

    def __init__(
        self,
        paths: StorePaths | None = None,
        *,
        registry: DesaRegistry | None = None,
    ) -> None:
        self.paths = (paths or StorePaths.at()).ensure()
        self.audit = AuditLog(self.paths)
        self._registry = registry

    # -- registry ---------------------------------------------------------
    @property
    def registry(self) -> DesaRegistry:
        if self._registry is None:
            self._registry = DesaRegistry.load(self.paths)
        return self._registry

    # -- staging ----------------------------------------------------------
    def stage_rows(
        self,
        dataset: str,
        rows: Iterable[Mapping[str, Any]],
        *,
        source: str,
        provenance: Mapping[str, Any] | None = None,
        batch_id: str | None = None,
    ) -> Batch:
        # Normalize through JSON so ``payload_sha256`` is computed over exactly
        # the rows a reader gets back from the published file.
        rows = [
            json.loads(json.dumps(dict(r), ensure_ascii=False, default=str)) for r in rows
        ]
        batch_id = batch_id or audit_mod.new_batch_id()
        directory = self.paths.dataset_staging(dataset) / batch_id
        if directory.exists():
            raise FileExistsError(f"batch directory already exists: {directory}")
        directory.mkdir(parents=True)

        rows_path = directory / "rows.jsonl"
        with open(rows_path, "w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")

        meta = {
            "format_version": FORMAT_VERSION,
            "dataset": dataset,
            "batch_id": batch_id,
            "source": source,
            "staged_at": iso_now(),
            "rows_staged": len(rows),
            "payload_sha256": _canonical_hash(rows),
            "provenance": dict(provenance or {}),
        }
        meta_path = directory / "batch.json"
        _atomic_write(meta_path, json.dumps(meta, indent=2, ensure_ascii=False).encode("utf-8"))
        return Batch(dataset, batch_id, directory, rows_path, meta_path, rows, meta)

    @staticmethod
    def load_batch(dataset: str, batch_id: str, paths: StorePaths) -> Batch:
        directory = paths.dataset_staging(dataset) / batch_id
        meta_path = directory / "batch.json"
        rows_path = directory / "rows.jsonl"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        rows: list[dict] = []
        with open(rows_path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
        return Batch(dataset, batch_id, directory, rows_path, meta_path, rows, meta)

    # -- validation -------------------------------------------------------
    def validate_batch(self, batch: Batch, spec: DatasetSpec) -> ValidationResult:
        """Validate a staged batch.

        Rows must all carry the batch's declared source; a mismatch is a row
        error. Document-level provenance gaps are ``provenance_errors``.

        ``ok`` is the Phase 2a row-level contract: no ``errors``.
        ``publishable`` is the publication gate: ``not errors and not
        provenance_errors`` (row-level *and* document-level provenance). Only
        ``publishable`` may authorize publication.
        """
        source = normalize_source(batch.meta.get("source", ""))
        provenance = {**batch.meta.get("provenance", {}), "source": source}
        result = validate_rows(
            batch.dataset,
            batch.rows,
            spec=spec,
            registry=self.registry,
            published_index=self.published_index(spec),
            expected_source=source,
        )
        result.provenance_errors.extend(check_provenance(spec, provenance))
        return result

    def published_index(self, spec: DatasetSpec) -> dict[tuple, str]:
        """Map primary key -> batch id for rows currently published."""
        document = self.read_published(spec.name)
        if not document:
            return {}
        batch_id = document.get("meta", {}).get("batch_id", "")
        return {primary_key_of(spec, row): batch_id for row in document.get("rows", [])}

    def read_published(self, dataset: str) -> dict | None:
        """The published document, read once per dataset per process.

        A document is a few thousand rows and was being re-read and re-parsed
        for every row a caller inspected. :meth:`invalidate_published` drops the
        memo after a write, so a reader never sees a stale document.
        """
        cache = getattr(self, "_published_documents", None)
        if cache is None:
            cache = self._published_documents = {}
        if dataset in cache:
            return cache[dataset]
        path = self.paths.published_file(dataset)
        document = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        cache[dataset] = document
        return document

    def invalidate_published(self, dataset: str) -> None:
        """Drop the memo for ``dataset`` after its file changed."""
        cache = getattr(self, "_published_documents", None)
        if cache is not None:
            cache.pop(dataset, None)

    def published_batch_id(self, dataset: str) -> str | None:
        document = self.read_published(dataset)
        return document.get("meta", {}).get("batch_id") if document else None

    def retract(
        self,
        dataset: str,
        *,
        reason: str,
        select: Any = None,
        admin_codes: Iterable[str] = (),
        replacement_batch_id: str = "",
        actor: str = "",
        label: str = "",
    ) -> SyncRun:
        """Retract a set of published rows, keeping bytes and history as evidence.

        Rows to drop are chosen by an explicit ``select(row) -> bool`` predicate
        and/or the ``admin_codes`` they are bound to. The published document is
        rewritten **without** those rows and gains a ``meta.retraction``
        tombstone naming why, who and which batch replaced them. The retracted
        document is backed up (with a verified ``.sha256`` sidecar) before the
        swap, so its exact bytes remain recoverable; nothing is deleted.
        ``payload_sha256`` and ``document_sha256`` are recomputed over the
        surviving rows and the write is read back; any mismatch restores the
        previous document.

        Refused when the selection matches no published row, since retracting
        data that was never published would be a fictitious event.
        """
        codes = {str(code).upper() for code in admin_codes}

        def matches(row: Mapping[str, Any]) -> bool:
            if codes and str(row.get("admin_code", "")).upper() not in codes:
                return False
            return bool(select(row)) if select is not None else bool(codes)

        started = iso_now()

        def finish(status: str, *, error: str = "", rows: int = 0,
                   details: Mapping[str, Any] | None = None) -> SyncRun:
            run = audit_mod.record(
                batch_id=label,
                dataset=dataset,
                source="retract",
                status=status,
                started_at=started,
                rows_valid=rows,
                error=error,
                actor=actor,
                details={
                    "replacement_batch_id": replacement_batch_id,
                    "reason": reason,
                    "admin_codes": sorted(codes),
                    **dict(details or {}),
                },
            )
            self.audit.append(run)
            return run

        if not reason.strip():
            return finish("rejected", error="retraction requires a reason")
        if select is None and not codes:
            return finish("rejected", error="retraction requires a row selection")
        with RunLock(self.paths, dataset, audit=self.audit):
            current = self.read_published(dataset)
            if current is None:
                return finish("rejected", error=f"{dataset} has no published document")
            meta = current.get("meta", {})
            spec = _spec_from_meta(meta)
            document_rows = list(current.get("rows", []))
            kept = [row for row in document_rows if not matches(row)]
            removed = len(document_rows) - len(kept)
            if removed == 0:
                return finish(
                    "rejected",
                    error="the retraction selection matches no published row",
                )
            coverage = dict(meta.get("coverage", {}))
            coverage["previous_present"] = coverage.get("present")
            coverage["present"] = sum(1 for row in kept if row.get("value") is not None)
            backup_path = self._backup_document(dataset, current, label or "retraction")
            failure = self._backup_integrity(backup_path)
            if failure:
                return finish("failed", error=f"aborted before retraction: {failure}")
            document = json.loads(json.dumps(current, ensure_ascii=False))
            document["rows"] = kept
            document_meta = document["meta"]
            document_meta["rows"] = len(kept)
            document_meta["payload_sha256"] = _canonical_hash(kept)
            document_meta["published_at"] = iso_now()
            document_meta["coverage"] = coverage
            history = list(meta.get("retractions", []))
            history.append(
                {
                    "label": label,
                    "reason": reason,
                    "replacement_batch_id": replacement_batch_id,
                    "rows_retracted": removed,
                    "rows_remaining": len(kept),
                    "retracted_at": iso_now(),
                    "actor": actor,
                    "admin_codes": sorted(codes),
                    "backup": backup_path.name,
                }
            )
            document_meta["retractions"] = history
            document_meta[_DOCUMENT_HASH_FIELD] = document_hash(document)
            payload = json.dumps(
                document, ensure_ascii=False, indent=1, sort_keys=True
            ).encode("utf-8")
            try:
                _atomic_write(self.paths.published_file(dataset), payload)
                self.invalidate_published(dataset)
                readback = json.loads(self.paths.published_file(dataset).read_text("utf-8"))
            except (OSError, ValueError) as exc:
                self._restore_previous(dataset, current, backup_path)
                return finish("failed", error=f"retraction write failed: {exc}")
            defects: list[str] = []
            if readback.get("meta", {}).get("rows") != len(kept):
                defects.append("meta.rows does not round-trip")
            if readback.get("meta", {}).get("payload_sha256") != _canonical_hash(
                readback.get("rows", [])
            ):
                defects.append("payload_sha256 does not match the surviving rows")
            if readback.get("meta", {}).get(_DOCUMENT_HASH_FIELD) != document_hash(readback):
                defects.append("document_sha256 does not match the canonical document")
            if spec is not None:
                keys = [primary_key_of(spec, row) for row in readback.get("rows", [])]
                if len(set(keys)) != len(keys):
                    defects.append("surviving rows contain duplicate primary keys")
            if defects:
                self._restore_previous(dataset, current, backup_path)
                return finish("failed", error="read-back: " + "; ".join(defects))
            return finish("success", rows=len(kept), details={
                "rows_retracted": removed,
                "backup": backup_path.name,
            })


    def publish_union(
        self,
        batch: Batch,
        spec: DatasetSpec,
        result: ValidationResult,
        *,
        actor: str = "",
        allow_empty: bool = False,
        expected_keys: int | None = None,
        nodata_keys: Iterable[Sequence[Any]] | None = None,
        ledger_report: Mapping[str, Any] | None = None,
        ledger_ref: Mapping[str, Any] | None = None,
        allow_partial: bool = False,
        allow_conflict_overwrite: bool = False,
    ) -> SyncRun:
        """Publish a batch as a **union** with the already-published document.

        This is the staged-publication path (Phase 2m F1). A staged batch is a
        *slice* — one request-packed group of desa, one year, or both — so the
        published document must accumulate rows across batches rather than be
        replaced by the newest slice. The merge is keyed by the dataset's own
        primary key (for ``fact_population`` that is ``admin_code`` + ``year``
        plus ``source``), which is what makes "publish 2020 then 2021", or "two
        villages of one year", preserve everything before it.

        Conflict policy (explicit and audited, never silent):

        * the same key with the same *value-bearing* fields is **identical** —
          the incoming row replaces the old one (fresh acquisition metadata),
          counted as ``identical``;
        * the same key with different value-bearing fields is a **conflict**:
          the incoming row wins, the old and new rows are both recorded, and —
          because past experience can only be reconciled by an operator — the
          publication is refused unless ``allow_conflict_overwrite`` is set;
        * every other published key is retained untouched.

        Values are compared with acquisition metadata
        (:data:`_ACQUISITION_METADATA`) removed, so re-acquiring ``3231.9``
        with a new ``request_id``/``retrieved_at_utc`` is not a conflict while
        ``3231.9`` -> ``3250.0`` is.

        All three hashes are recomputed over the *merged* row set; the atomic
        write, pre-publish backup, read-back verification and restore-before-
        failure are exactly those of :meth:`publish_batch`. A refused or failed
        publication leaves the previous document bytes untouched.
        """
        return self._publish(
            batch,
            spec,
            result,
            union=True,
            actor=actor,
            allow_empty=allow_empty,
            force=False,
            expected_keys=expected_keys,
            nodata_keys=nodata_keys,
            ledger_report=ledger_report,
            ledger_ref=ledger_ref,
            allow_partial=allow_partial,
            allow_conflict_overwrite=allow_conflict_overwrite,
        )


    def _write_document(
        self,
        batch: Batch,
        spec: DatasetSpec,
        rows: Sequence[Mapping[str, Any]],
        provenance: Mapping[str, Any],
        coverage: Mapping[str, Any],
        *,
        union: Mapping[str, Any] | None = None,
        previous_coverage: Mapping[str, Any] | None = None,
        ledger_ref: Mapping[str, Any] | None = None,
        retractions: Sequence[Mapping[str, Any]] | None = None,
    ) -> tuple[bytes, dict[str, str]]:
        """Atomically write a published document from an explicit row set."""
        document: dict[str, Any] = {
            "meta": {
                "format_version": FORMAT_VERSION,
                "dataset": batch.dataset,
                "spec": _spec_meta(spec),
                "batch_id": batch.batch_id,
                "source": batch.meta.get("source", ""),
                "provenance": dict(provenance),
                "staged_at": batch.meta.get("staged_at", ""),
                "published_at": iso_now(),
                "rows": len(rows),
                # Canonical hash of the published rows; recomputable from the
                # file alone. The exact staged-batch digest is kept separately.
                "payload_sha256": _canonical_hash(rows),
                "staged_payload_sha256": batch.file_hash,
                "coverage": dict(coverage),
                "warnings": [],
                "provenance_errors": [],
            },
            "rows": list(rows),
        }
        if union is not None:
            document["meta"]["union"] = dict(union)
        if previous_coverage is not None:
            document["meta"]["previous_coverage"] = dict(previous_coverage)
        if ledger_ref:
            document["meta"]["ledger"] = dict(ledger_ref)
        if retractions:
            document["meta"]["retractions"] = [dict(item) for item in retractions]
        # ``document_sha256`` covers the canonical document with only this one
        # field omitted, so the published file recomputes it exactly.
        document["meta"][_DOCUMENT_HASH_FIELD] = document_hash(document)
        payload = json.dumps(document, ensure_ascii=False, indent=1, sort_keys=True).encode("utf-8")
        _atomic_write(self.paths.published_file(batch.dataset), payload)
        self.invalidate_published(batch.dataset)
        # Measures the bytes actually on disk, so the audit trail names the
        # published artifact rather than an assumed serialization.
        hashes = {
            "payload_sha256": document["meta"]["payload_sha256"],
            "staged_payload_sha256": document["meta"]["staged_payload_sha256"],
            "document_sha256": document["meta"][_DOCUMENT_HASH_FIELD],
            "file_sha256": _sha256_bytes(self.paths.published_file(batch.dataset).read_bytes()),
        }
        return payload, hashes

    # -- publication ------------------------------------------------------
    def publish_batch(
        self,
        batch: Batch,
        spec: DatasetSpec,
        result: ValidationResult,
        *,
        actor: str = "",
        allow_empty: bool = False,
        force: bool = False,
        expected_keys: int | None = None,
        nodata_keys: Iterable[Sequence[Any]] | None = None,
        ledger_report: Mapping[str, Any] | None = None,
        ledger_ref: Mapping[str, Any] | None = None,
        allow_partial: bool = False,
    ) -> SyncRun:
        """Publish a fully validated batch as the **whole** document.

        Publication integrity (Phase 2j):

        * Three independent hashes, each recomputable from the published file:
          ``payload_sha256`` hashes the canonicalized rows; ``document_sha256``
          hashes the canonical document with only its own field omitted (see
          :func:`canonical_document_bytes`); ``staged_payload_sha256`` records
          the exact staged batch digest published from.
        * The replaced document is backed up **and its SHA-256 sidecar verified**
          before the atomic replace; a corrupt backup aborts the swap and leaves
          the previous file untouched.
        * After the replace the document is read back and checked for schema,
          all three hashes, row count, primary-key uniqueness, coverage and
          provenance; any mismatch restores the previous document.
        * ``expected_keys`` (int) and the ledger report are the coverage gate. A
          document is labelled ``coverage.status == "complete"`` only when every
          planned key is present and accounted for. ``nodata_keys`` are NoData
          keys (never rows): they count as *resolved*, are never converted to
          zero, and never satisfy the row count. A shortfall is refused unless
          ``allow_partial`` is set, in which case the status is ``partial`` and
          the unresolved counts are preserved verbatim.

        This is a *whole-dataset* publication: the document holds exactly the
        batch's rows. A staged slice must use :meth:`publish_union` instead, or
        it would drop every row it does not carry (Phase 2m F1).
        """
        return self._publish(
            batch,
            spec,
            result,
            union=False,
            actor=actor,
            allow_empty=allow_empty,
            force=force,
            expected_keys=expected_keys,
            nodata_keys=nodata_keys,
            ledger_report=ledger_report,
            ledger_ref=ledger_ref,
            allow_partial=allow_partial,
            allow_conflict_overwrite=False,
        )

    def _publish(
        self,
        batch: Batch,
        spec: DatasetSpec,
        result: ValidationResult,
        *,
        union: bool,
        actor: str,
        allow_empty: bool,
        force: bool,
        expected_keys: int | None,
        nodata_keys: Iterable[Sequence[Any]] | None,
        ledger_report: Mapping[str, Any] | None,
        ledger_ref: Mapping[str, Any] | None,
        allow_partial: bool,
        allow_conflict_overwrite: bool,
    ) -> SyncRun:
        """The single publication routine behind both public entry points."""
        started = iso_now()
        provenance = dict(batch.meta.get("provenance", {}))
        source = batch.meta.get("source", "")

        def finish(status: str, *, error: str = "", details: Mapping[str, Any] | None = None) -> SyncRun:
            run = audit_mod.record(
                batch_id=batch.batch_id,
                dataset=batch.dataset,
                source=source,
                status=status,
                started_at=started,
                rows_read=result.rows_read,
                rows_valid=result.rows_valid,
                rows_rejected=result.rows_rejected,
                dataset_version=str(provenance.get("dataset_version", "")),
                file_hash=batch.file_hash,
                error=error,
                actor=actor,
                details={
                    "warnings": result.warnings,
                    "provenance_errors": result.provenance_errors,
                    **dict(details or {}),
                },
            )
            self.audit.append(run)
            return run

        # ``publishable`` is the authoritative gate (rows + document
        # provenance). Keep the two rejection reasons distinguishable.
        if not result.publishable:
            if result.errors:
                # Name the failing rows: "1 row error(s)" alone tells an
                # operator nothing about what to fix.
                return finish(
                    "rejected",
                    error=f"{len(result.errors)} row error(s); nothing published",
                    details={"row_errors": result.errors[:20]},
                )
            return finish(
                "rejected",
                error="provenance: " + "; ".join(result.provenance_errors),
            )
        if result.rows_valid == 0 and not allow_empty:
            return finish("rejected", error="batch has zero valid rows")
        # Defense in depth: re-derive document provenance from the staged
        # metadata even though ``publishable`` already accounted for it.
        problems = check_provenance(spec, {**provenance, "source": source})
        if problems:
            return finish("rejected", error="provenance: " + "; ".join(problems))

        if result.provenance_errors:
            return finish("rejected", error="provenance: " + "; ".join(result.provenance_errors))

        # Coverage gate: primary-key uniqueness first, then exactness against
        # the caller's planned scope. Neither is ever softened.
        unique_keys = {primary_key_of(spec, row) for row in result.valid_rows}
        if len(unique_keys) != len(result.valid_rows):
            return finish(
                "rejected",
                error=(
                    f"uniqueness: {len(result.valid_rows)} row(s) carry "
                    f"{len(unique_keys)} unique primary key(s)"
                ),
            )
        coverage = self._coverage_verdict(
            spec,
            unique_keys,
            expected_keys=expected_keys,
            nodata_keys=nodata_keys,
            ledger_report=ledger_report,
        )
        if coverage["status"] == "failed":
            return finish("rejected", error=coverage["reason"], details={"coverage": coverage})
        if coverage["status"] == "partial" and not allow_partial:
            return finish("rejected", error=coverage["reason"], details={"coverage": coverage})

        with RunLock(self.paths, batch.dataset, audit=self.audit):
            current = self.read_published(batch.dataset)
            previous_batch = current.get("meta", {}).get("batch_id") if current else None
            if previous_batch and not force and not union and _same_payload(current, batch):
                return finish(
                    "skipped_duplicate",
                    error=f"identical payload already published as batch {previous_batch}",
                    details={"previous_batch": previous_batch},
                )
            rows: list[dict] = list(result.valid_rows)
            union_report: dict[str, Any] | None = None
            previous_coverage: dict[str, Any] | None = None
            # One reconciliation decides both the rows to write and which
            # overlapping keys changed. A genuine conflict (same release *and*
            # geometry, different value) is refused; everything else — a new
            # key, an identical key, or a superseded key — is publishable.
            rows, merge = _merge_with_published(spec, current, result, replace=not union)
            if merge["conflicts"] and not allow_conflict_overwrite:
                return finish(
                    "rejected",
                    error=(
                        f"{'union' if union else 'replace'} conflict: "
                        f"{merge['conflicts']} published key(s) would change value "
                        "under the same release and geometry ("
                        + ", ".join(merge["conflict_keys"][:5])
                        + "); the previous document is untouched"
                    ),
                    details={"union": merge, "previous_batch": previous_batch},
                )
            overwritten = merge["conflicts"] if allow_conflict_overwrite else 0
            if union and not (merge["added"] or merge["superseded"] or overwritten):
                # Every incoming key is already published with the same value,
                # or (with ``allow_conflict_overwrite``) nothing at all: a
                # re-run changes nothing, so the document is not rewritten
                # (and no backup of an unchanged document is manufactured).
                return finish(
                    "skipped_duplicate",
                    error=(
                        f"all {merge['identical']} incoming key(s) already "
                        f"published as batch {previous_batch}; nothing to merge"
                    ),
                    details={"union": merge, "previous_batch": previous_batch},
                )
            union_report = merge if union else None
            previous_coverage = (current or {}).get("meta", {}).get("coverage")
            # Every key the whole-document swap drops is recorded, and the
            # replaced document is backed up (below): never silent.
            replaced, replaced_keys = merge["replaced"], merge["replaced_keys"]
            backup_path: Path | None = None
            published_hashes: dict[str, str] = {}
            try:
                if current is not None:
                    backup_path = self._backup_document(
                        batch.dataset, current, previous_batch or "legacy"
                    )
                    failure = self._backup_integrity(backup_path)
                    if failure:
                        return finish(
                            "failed",
                            error=f"aborted before replace: {failure}",
                            details={"previous_batch": previous_batch},
                        )

                payload_bytes, published_hashes = self._write_document(
                    batch,
                    spec,
                    rows,
                    provenance,
                    coverage,
                    union=union_report,
                    previous_coverage=previous_coverage,
                    ledger_ref=ledger_ref,
                    retractions=(current or {}).get("meta", {}).get("retractions"),
                )
                defects = self._verify_published(
                    batch,
                    spec,
                    result,
                    source,
                    coverage,
                    payload_bytes,
                    rows=rows,
                    union=union_report,
                )
                if defects:
                    restored = self._restore_previous(batch.dataset, current, backup_path)
                    return finish(
                        "failed",
                        error="read-back: " + "; ".join(defects)
                        + ("" if restored else " (previous document could not be restored)"),
                        details={"previous_batch": previous_batch, "restored_previous": restored},
                    )
            except Exception as exc:  # report explicitly; previous file restored
                self._restore_previous(batch.dataset, current, backup_path)
                return finish("failed", error=f"publication error: {exc}")

        details: dict[str, Any] = {
            "previous_batch": previous_batch,
            "published_rows": len(rows),
            "unit": provenance.get("unit", ""),
            # keys whose published value was superseded. A replace names every
            # dropped or superseded key; a union names only its supersessions.
            "replaced_conflicts": replaced,
            "conflicting_keys": merge["conflict_keys"],
            "superseded_keys": (
                merge["superseded_keys"] if union else merge["replaced_keys"]
            ),
            # The audit trail names the published artifact, not the staged
            # bytes it was derived from (``file_hash`` is already the audit
            # record's own ``file_hash`` column).
            "payload_sha256": published_hashes.get("payload_sha256", ""),
            "staged_payload_sha256": published_hashes.get("staged_payload_sha256", ""),
            "document_sha256": published_hashes.get("document_sha256", ""),
            "published_file_sha256": published_hashes.get("file_sha256", ""),
            "backup": backup_path.name if backup_path else "",
            "coverage": dict(coverage),
            "mode": "union" if union else "replace",
        }
        if union_report is not None:
            details["union"] = union_report
        return finish("success", details=details)

    def _coverage_verdict(
        self,
        spec: DatasetSpec,
        unique_keys: set[tuple],
        *,
        expected_keys: int | None,
        nodata_keys: Iterable[Sequence[Any]] | None,
        ledger_report: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        """Decide whether a publication may claim COMPLETE coverage.

        ``status`` is one of:

        * ``complete`` — every planned key is present as a row or accounted for
          as NoData, and no key is unrecorded, planned, failed, duplicated or
          contradicted by the ledger.
        * ``partial`` — coverage is short of the plan; allowed only when the
          caller opts in via ``allow_partial``.
        * ``failed`` — provably wrong (ledger contradicts the rows or itself);
          always refused.
        """
        nodata = {tuple(key) for key in (nodata_keys or ())}
        overlap = unique_keys & nodata
        if overlap:
            sample = sorted("/".join(str(p) for p in key) for key in overlap)[:3]
            return {
                "status": "failed",
                "reason": (
                    f"coverage gate: {len(overlap)} key(s) are both a NoData key and "
                    f"a published row ({sample}) — a NoData key is never a zero row"
                ),
                "present": len(unique_keys),
                "nodata": len(nodata),
            }
        resolved = unique_keys | nodata
        report = dict(ledger_report or {})
        verdict: dict[str, Any] = {
            "expected": expected_keys,
            "present": len(unique_keys),
            "nodata": len(nodata),
            "resolved": len(resolved),
        }
        # What the caller asserts is published is authoritative. A key that is
        # both a row and NoData, or whose claimed count exceeds the ledger
        # span, is provably wrong and refused — even before the ledger arrives.
        if expected_keys is not None and len(resolved) > expected_keys:
            verdict["status"] = "failed"
            verdict["reason"] = (
                f"coverage gate: {len(unique_keys)} row(s) + {len(nodata)} NoData "
                f"key(s) = {len(resolved)} resolved exceeds the {expected_keys} "
                "planned key(s)"
            )
            return verdict
        if not report:
            if expected_keys is None:
                verdict.update(status="complete", unresolved={})
                return verdict
            verdict["status"] = "complete" if len(resolved) >= expected_keys else "partial"
            verdict["reason"] = (
                f"coverage gate: {len(unique_keys)} row(s) + {len(nodata)} NoData "
                f"key(s) of {expected_keys} expected — partial coverage is never "
                "published as complete"
            )
            return verdict
        counts = dict(report.get("counts") or {})
        total = int(report.get("total", 0) or 0)
        unresolved = {
            status: int(counts.get(status, 0) or 0)
            for status in UNRESOLVED_STATUSES
        }
        unresolved = {status: n for status, n in unresolved.items() if n}
        pending = sum(unresolved.values())
        verdict.update(unresolved=unresolved, ledger_total=total)
        # Every planned key is either a published row, an accounted NoData key,
        # or an unresolved ledger key. Anything else means the document lies.
        if len(resolved) + pending != total:
            verdict["status"] = "failed"
            verdict["reason"] = (
                f"coverage gate: published {len(unique_keys)} row(s) + {len(nodata)} "
                f"NoData key(s) + {pending} unresolved = {len(resolved) + pending}, "
                f"but the ledger spans {total} key(s) — the document contradicts its "
                "own ledger"
            )
            return verdict
        if expected_keys is not None and expected_keys != total:
            verdict["status"] = "failed"
            verdict["reason"] = (
                f"coverage gate: expected {expected_keys} key(s) but the ledger spans "
                f"{total} — the planned scope is inconsistent"
            )
            return verdict
        if unresolved:
            verdict["status"] = "partial"
            verdict["reason"] = (
                "coverage gate: ledger still holds unresolved keys "
                + ", ".join(f"{k}={v}" for k, v in sorted(unresolved.items()))
                + " — never published as complete"
            )
            return verdict
        verdict["status"] = "complete"
        return verdict


    def _verify_published(
        self,
        batch: Batch,
        spec: DatasetSpec,
        result: ValidationResult,
        source: str,
        coverage: Mapping[str, Any],
        payload_bytes: bytes,
        *,
        rows: Sequence[Mapping[str, Any]] | None = None,
        union: Mapping[str, Any] | None = None,
    ) -> list[str]:
        """Read the published file back and prove it is exactly what we meant.

        ``rows`` is the row set that *should* be in the document: the validated
        batch rows for a replacement publication, or the merged union for a
        staged one. Every check that does not depend on the merge (schema,
        dataset, spec, hashes, staged digest, uniqueness, coverage, provenance)
        runs identically for both modes.
        """
        expected_rows = result.valid_rows if rows is None else list(rows)
        path = self.paths.published_file(batch.dataset)
        try:
            raw = path.read_bytes()
            document = json.loads(raw)
        except (OSError, ValueError) as exc:
            return [f"published document is unreadable: {exc}"]
        defects: list[str] = []
        meta = document.get("meta", {})
        document_rows = document.get("rows", [])
        if document.get("meta") is None or not isinstance(document_rows, list):
            return ["published document has no meta/rows"]
        if meta.get("dataset") != batch.dataset:
            defects.append(f"dataset {meta.get('dataset')!r} != {batch.dataset!r}")
        if list(meta.get("spec", {}).get("primary_key", [])) != list(spec.primary_key):
            defects.append("spec.primary_key does not round-trip")
        if int(meta.get("rows", -1)) != len(document_rows):
            defects.append(f"meta.rows {meta.get('rows')} != len(rows) {len(document_rows)}")
        if int(meta.get("rows", -1)) != len(expected_rows):
            defects.append(
                f"meta.rows {meta.get('rows')} != expected {len(expected_rows)}"
            )
        # All three hashes must be independently recomputable from the file.
        recomputed_rows = _canonical_hash(document_rows)
        if meta.get("payload_sha256") != recomputed_rows:
            defects.append("payload_sha256 does not match the published rows")
        if meta.get("payload_sha256") != _canonical_hash(expected_rows):
            defects.append("payload_sha256 does not match the expected rows")
        if meta.get("document_sha256") != document_hash(document):
            defects.append("document_sha256 does not match the canonical document")
        if meta.get("staged_payload_sha256") != batch.file_hash:
            defects.append("staged_payload_sha256 does not match the staged batch")
        if payload_bytes and raw != payload_bytes:
            defects.append("published bytes differ from the bytes written")
        keys = [primary_key_of(spec, row) for row in document_rows]
        if len(set(keys)) != len(keys):
            defects.append("published rows contain duplicate primary keys")
        if any(None in key for key in keys):
            defects.append("published rows contain a null primary-key component")
        if meta.get("coverage") != dict(coverage):
            defects.append("coverage block does not round-trip")
        if coverage.get("status") == "complete":
            if len(set(keys)) != len(document_rows):
                defects.append("complete coverage over duplicate keys")
        if union is not None:
            # The union report is the audit evidence for the merge: it must be
            # in the document verbatim (so a reader can reconcile a conflict)
            # and its counts must describe the rows actually written.
            if meta.get("union") != dict(union):
                defects.append("union report does not round-trip")
            elif int(meta["union"].get("merged_rows", -1)) != len(document_rows):
                defects.append("union report row count contradicts the document")
            if int(meta["union"].get("merged_rows", -1)) != len(expected_rows):
                defects.append("union report row count contradicts the expected union")
            expected_keys = {primary_key_of(spec, row) for row in expected_rows}
            if expected_keys != set(keys):
                defects.append("published keys differ from the expected union")
        provenance_problems = check_provenance(
            spec, {**meta.get("provenance", {}), "source": source}
        )
        defects.extend(f"provenance: {p}" for p in provenance_problems)
        return defects



    def _restore_previous(
        self, dataset: str, current: Mapping[str, Any] | None, backup_path: Path | None
    ) -> bool:
        """Put the previous document (or absence) back after a failed swap."""
        target = self.paths.published_file(dataset)
        try:
            if current is None:
                if target.exists():
                    target.unlink()
                return True
            if backup_path is None or self._backup_integrity(backup_path):
                return False
            _atomic_write(
                target,
                json.dumps(current, ensure_ascii=False, indent=1, sort_keys=True).encode("utf-8"),
            )
            self.invalidate_published(dataset)
            return True
        except OSError:
            return False

    def _backup_document(
        self, dataset: str, document: Mapping[str, Any], label: str
    ) -> Path:
        target = self.paths.backup_dir(dataset) / f"{label}.json"
        payload = json.dumps(document, ensure_ascii=False, indent=1, sort_keys=True).encode(
            "utf-8"
        )
        _atomic_write(target, payload)
        # Sidecar records the byte identity of the backup, so restore can prove
        # the file it reads is exactly the file it wrote.
        sidecar = target.with_name(f"{target.name}.sha256")
        _atomic_write(sidecar, _sha256_bytes(payload).encode("ascii"))
        return target

    def _backup_integrity(self, path: Path) -> str | None:
        """Return ``None`` when the backup is intact, else the failure reason.

        A backup is intact iff it parses as JSON *and*, when a ``.sha256``
        sidecar exists, its bytes match the recorded digest. Backup files
        written before sidecars existed have no digest and are accepted on
        parse alone; a corrupt file is never restored.
        """
        try:
            payload = path.read_bytes()
            json.loads(payload)
        except (OSError, ValueError) as exc:
            return f"backup {path.name!r} is unreadable or not valid JSON: {exc}"
        sidecar = path.with_name(f"{path.name}.sha256")
        if sidecar.exists():
            expected = sidecar.read_text(encoding="ascii").strip()
            actual = _sha256_bytes(payload)
            if expected != actual:
                return (
                    f"backup {path.name!r} failed its integrity check "
                    f"(expected {expected[:12]}…, got {actual[:12]}…)"
                )
        return None

    # -- recovery ---------------------------------------------------------
    def list_backups(self, dataset: str) -> list[Path]:
        directory = self.paths.backup_dir(dataset)
        if not directory.exists():
            return []
        return sorted(directory.glob("*.json"))

    def restore(self, dataset: str, label: str | None = None, *, actor: str = "") -> SyncRun:
        """Restore a backup as the published dataset; the replaced one is backed up."""
        started = iso_now()


        def finish(status: str, *, error: str = "", chosen: str = "", rows: int = 0) -> SyncRun:
            run = audit_mod.record(
                batch_id="",
                dataset=dataset,
                source="restore",
                status=status,
                started_at=started,
                rows_valid=rows,
                error=error,
                actor=actor,
                details={"restored_from": chosen},
            )
            self.audit.append(run)
            return run

        backups = self.list_backups(dataset)
        if not backups:
            return finish("failed", error="no backups available")
        if label is None:
            chosen = backups[-1]
        else:
            # ``label`` is an operator-supplied file stem; it must stay inside
            # this dataset's backup directory (no separators, no ``..``, no
            # absolute path), lowering the dataset id is enforced by ``_check_name``.
            if "/" in label or "\\" in label or label in (".", ".."):
                return finish("failed", error=f"backup label {label!r} is not a plain file name")
            try:
                chosen = self.paths.backup_dir(dataset) / f"{label}.json"
            except ValueError as exc:
                return finish("failed", error=str(exc))
        if not chosen.exists():
            return finish("failed", error=f"backup {label!r} not found")
        failure = self._backup_integrity(chosen)
        if failure:
            return finish("failed", error=failure, chosen=chosen.name)

        with RunLock(self.paths, dataset, audit=self.audit):
            restored = json.loads(chosen.read_text(encoding="utf-8"))
            current = self.read_published(dataset)
            previous_batch = current.get("meta", {}).get("batch_id") if current else None
            if current is not None:
                self._backup_document(
                    dataset, current, f"pre_restore_{previous_batch or 'legacy'}"
                )
            _atomic_write(
                self.paths.published_file(dataset),
                json.dumps(restored, ensure_ascii=False, indent=1, sort_keys=True).encode("utf-8"),
            )
            self.invalidate_published(dataset)

        run = audit_mod.record(
            batch_id=str(restored.get("meta", {}).get("batch_id", "")),
            dataset=dataset,
            source="restore",
            status="restored",
            started_at=started,
            rows_valid=int(restored.get("meta", {}).get("rows", 0)),
            file_hash=str(restored.get("meta", {}).get("payload_sha256", "")),
            actor=actor,
            details={"restored_from": chosen.name, "previous_batch": previous_batch},
        )
        self.audit.append(run)
        return run

    # -- housekeeping -----------------------------------------------------
    def clear_staging(self, dataset: str, keep: str | None = None) -> int:
        """Remove staged batches except ``keep``. Never touches published data."""
        directory = self.paths.dataset_staging(dataset)
        if not directory.exists():
            return 0
        removed = 0
        for child in directory.iterdir():
            if child.is_dir() and child.name != keep:
                shutil.rmtree(child)
                removed += 1
        return removed


def _acquisition_identity(row: Mapping[str, Any]) -> tuple | None:
    """The delivery a row came from, or ``None`` when the row cannot say.

    ``fact_population`` rows carry a ``release`` and ``geometry_sha256``. When
    both sides carry them, a changed value under a *different* delivery is a
    supersession; a dataset without per-row delivery provenance (e.g.
    ``fact_households``) has no supersession path at all.
    """
    missing = [field for field in _SUPERSESSION_FIELDS if not row.get(field)]
    if missing:
        return None
    return tuple(str(row[field]) for field in _SUPERSESSION_FIELDS)


def _supersession_reasons(
    old_row: Mapping[str, Any], new_row: Mapping[str, Any]
) -> list[str]:
    """Which delivery identifiers differ between the published and incoming row."""
    return [
        field
        for field in _SUPERSESSION_FIELDS
        if old_row.get(field) != new_row.get(field)
    ]


def _is_supersession(old_row: Mapping[str, Any], new_row: Mapping[str, Any]) -> bool:
    """True when a value change comes from a new release or a redrawn boundary.

    A re-delivery of the same fact under the same release and geometry is a
    contradiction to be refused; a delivery under a different release or a
    different geometry legitimately supersedes the published value — but only
    when *both* rows name their delivery. A row without delivery provenance
    (a Dukcapil household row) can never supersede.
    """
    old_identity = _acquisition_identity(old_row)
    if old_identity is None:
        return False
    return old_identity != _acquisition_identity(new_row)


def _same_payload(current: Mapping[str, Any], batch: Batch) -> bool:
    """True when the incoming batch carries the same staged payload as published.

    ``meta.payload_sha256`` is the *validated/normalized* hash, which differs
    from the staged hash when validation renames or adds fields; the staged hash
    is preserved separately in ``meta.staged_payload_sha256`` for exactly this
    idempotency check.
    """
    meta = current.get("meta", {})
    staged = meta.get("staged_payload_sha256") or meta.get("payload_sha256", "")
    return bool(staged) and staged == batch.file_hash
