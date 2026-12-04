"""Authorized, incremental, idempotent SADD ingestion interface.

The SADD estimator may only enter the store through an operator-saved payload
(:mod:`integration.inalogpal_sadd.access`). This module adds the *bookkeeping*
a recurring per-event import needs:

* **Incremental.** The same payload saved twice is recognised by its SHA-256 and
  skipped; freshness is decided by the announced ``payload_sha256`` and
  ``fetched_at``, not by re-running the parse and comparing text.
* **Idempotent.** Rows are keyed by the dataset's own primary key
  (``admin_code + disaster_type + category_code + source + fetched_at``), so a
  re-delivery of one event cannot duplicate rows, and a new ``fetched_at`` is a
  new observation rather than an overwrite of the old one.
* **Authorized.** No URL is ever fetched. :func:`plan` reports the gate and the
  evidence file that authorises a manual export.

Freshness is deliberately **caller-decided**. There is no clock comparison
inside :func:`status` that could make two runs disagree; the caller passes the
list of already-known payload hashes, and the layer tells it what is new.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from . import access, export
from .sadd_rows import bound_rows

SOURCE = export.SOURCE


class IncrementalError(ValueError):
    """A re-delivery cannot be classified without guessing."""


@dataclass
class IngestPlan:
    """What an incremental run would do with each candidate payload."""

    candidates: list[dict] = field(default_factory=list)
    new: list[dict] = field(default_factory=list)
    duplicate: list[dict] = field(default_factory=list)
    authorization_gate: str = "E1"
    evidence: str = access.EVIDENCE_FILE

    def as_dict(self) -> dict[str, Any]:
        return {
            "authorization_gate": self.authorization_gate,
            "evidence": self.evidence,
            "policy": access.POLICY.reason,
            "candidates": self.candidates,
            "new": self.new,
            "duplicate": self.duplicate,
            "ready": bool(self.new),
        }


def known_payloads(store: Any) -> set[str]:
    """Every ``payload_sha256`` the published ``fact_needs`` document records.

    The published payload hash is the *document* hash, so per-row hashes are
    also collected: the adapter writes ``payload_sha256`` into the batch
    provenance, and :func:`plan` accepts any set the caller supplies.
    """
    document = store.read_published("fact_needs") or {}
    hashes: set[str] = set()
    meta = document.get("meta", {})
    for key in ("payload_sha256", "response_sha256"):
        value = str(meta.get(key, "")).strip()
        if value:
            hashes.add(value)
    provenance = meta.get("provenance", {})
    for key in ("payload_sha256", "source_payload_sha256"):
        value = str(provenance.get(key, "")).strip()
        if value:
            hashes.add(value)
    for row in document.get("rows", []):
        value = str(row.get("source_payload_sha256", "")).strip()
        if value:
            hashes.add(value)
    return hashes


def plan(
    candidates: Sequence[Mapping[str, Any]],
    *,
    already_ingested: Iterable[str] = (),
) -> IngestPlan:
    """Classify candidate payloads as ``new`` or ``duplicate``.

    A candidate is a mapping with at least ``path``, ``horizon``, ``fetched_at``
    and — once parsed — ``payload_sha256``. The caller owns the clock: nothing
    here reads the wall clock, so a plan is deterministic for its inputs.
    """
    known = {str(h).strip() for h in already_ingested if str(h).strip()}
    result = IngestPlan()
    for index, candidate in enumerate(candidates):
        entry = dict(candidate)
        digest = str(entry.get("payload_sha256", "")).strip()
        if not digest:
            raise IncrementalError(
                f"candidate[{index}] has no payload_sha256; hash the saved file first"
            )
        for required in ("path", "horizon", "fetched_at"):
            if not str(entry.get(required, "")).strip():
                raise IncrementalError(f"candidate[{index}] is missing {required!r}")
        if entry["horizon"] not in export.HORIZONS:
            raise IncrementalError(
                f"candidate[{index}] horizon {entry['horizon']!r} not in {export.HORIZONS}"
            )
        if digest in known:
            result.duplicate.append(entry)
        else:
            result.new.append(entry)
        result.candidates.append(entry)
    return result


def stage_payload(
    store: Any,
    path: object,
    *,
    horizon: str,
    fetched_at: str,
    disaster_type: str = "unspecified",
    kode_wilayah: str | None = None,
    sheet: str | None = None,
    cadence: str | None = None,
) -> dict[str, Any]:
    """Parse one saved payload and stage it as a ``fact_needs`` batch.

    Returns the staged batch id, its payload hash and the parse ledger. Nothing
    is published here: the caller validates and publishes through the store, so
    the same authorization and spec checks apply as any other dataset.

    ``kode_wilayah``/``sheet``/``cadence`` are the Excel export's extra inputs;
    a JSON payload ignores them (the body already carries its village code).
    """
    access.require_manual_export(path)
    parsed = export.load_file(
        path,
        horizon=horizon,
        fetched_at=fetched_at,
        disaster_type=disaster_type,
        kode_wilayah=kode_wilayah,
        sheet=sheet,
        cadence=cadence,
    )
    if not parsed.rows:
        raise IncrementalError(
            f"{path}: no row carries horizon {horizon!r}; nothing to stage"
        )
    digest = parsed.payload_sha256
    rows = [{**row, "source_payload_sha256": digest} for row in parsed.rows]
    # The parser only guesses ``"ID" + kode_wilayah``; the staged rows get the
    # crosswalk-proven village and its ``identity_evidence`` instead, so a
    # validator run straight off this batch sees a provable row or none.
    rows = bound_rows(store, rows)
    provenance = {
        "dataset_version": f"SADD-{horizon}-{digest[:12]}",
        "importer": "inalogpal_sadd",
        "unit": export.UNIT,
        "payload_sha256": digest,
        "horizon": horizon,
        "fetched_at": fetched_at,
        "access_mode": "manual_export",
        "authorization_gate": "E1",
    }
    batch = store.stage_rows("fact_needs", rows, source=SOURCE, provenance=provenance)
    return {
        "batch_id": batch.batch_id,
        "payload_sha256": digest,
        "rows_staged": len(rows),
        "horizon": horizon,
        "horizon_days": export.HORIZON_DAYS.get(horizon),
        "fetched_at": fetched_at,
        "disaster_type": disaster_type,
        "categories": [c.category_code for c in parsed.categories],
        "skipped": parsed.skipped,
        "provenance": provenance,
    }


def status(store: Any) -> dict[str, Any]:
    """Authorization gate plus what the store already holds for ``fact_needs``."""
    document = store.read_published("fact_needs") or {}
    rows = document.get("rows", [])
    return {
        "published": bool(document),
        "rows": len(rows),
        "disasters": sorted({str(r.get("disaster_type", "")) for r in rows if r.get("disaster_type")}),
        "horizons": sorted({str(r.get("horizon", "")) for r in rows if r.get("horizon")}),
        "fetched_at": sorted({str(r.get("fetched_at", "")) for r in rows if r.get("fetched_at")}),
        "payload_hashes": sorted(known_payloads(store)),
        "authorization_gate": "E1",
        "requires_authorization": True,
        "publisher": access.PUBLISHER,
        "evidence": access.EVIDENCE_FILE,
        "policy": access.POLICY.reason,
        "automated_fetch": False,
    }
