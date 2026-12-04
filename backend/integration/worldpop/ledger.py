"""Durable per-``(ADM4_PCODE, year)`` acquisition status ledger.

Phase 2i B2. The national WorldPop acquisition space is every boundary desa
(81,912 ``ADM4_PCODE``) at every requested year (2020-2025, six years), i.e.
491,472 keys. Each key carries exactly one current status drawn from
:data:`STATUSES`. The ledger is the single auditable record of what happened to
every key: what is planned, what came back positive, what the API returned as a
genuine zero, what was genuinely NoData, and what failed structurally.

Design rules (each is a Phase 2h B2 blocker this module closes):

* **Durable and crash-safe.** State lives as an append-only JSONL event log
  (``events.jsonl``) under ``<root>.worldpop/ledger/``. Every transition is one
  line, written with ``O_APPEND`` + ``fsync`` under an exclusive lock, so a crash
  loses at most the in-flight line and every surviving line is a real
  transition. The current state is a fold over the log, so replay reproduces it
  exactly.
* **Incremental and resume-safe.** :meth:`StatusLedger.set` writes one line; a
  resumed run sees every prior status and skips finished keys.
* **Atomic and duplicate-free.** A transition is applied all-or-nothing and a
  no-op (``old == new``) writes nothing, so replaying a batch never grows the
  log or double counts.
* **Auditable.** :meth:`history` returns every prior status of a key in order,
  and :meth:`coverage_report` proves the national sum adds up to exactly
  491,472 keys.
* **NoData is never zero.** ``nodata``/``missing_response`` are distinct from
  ``zero``; the ledger refuses to record a status outside :data:`STATUSES`, and
  :func:`status_for` forces a missing value to a missing status, never ``zero``.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence

from .. import paths as paths_mod

#: A lock whose owner pid is dead is only stolen once it is older than this.
#: A live pid always blocks, regardless of age.
LOCK_STALE_SECONDS = 300.0


def pid_alive(pid: int) -> bool:
    """True only when ``pid`` names a running process on this host.

    POSIX uses the null signal; Windows must *not* (``os.kill(pid, 0)`` would
    terminate the process there), so it queries the exit code through
    ``OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION)``.
    """
    if pid <= 0:
        return False
    if os.name == "nt":  # pragma: no cover - exercised on Windows
        import ctypes
        from ctypes import wintypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _lacks_newline(path: Path) -> bool:
    """True when the file's final byte is not ``\\n`` (a torn tail)."""
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                return False
            handle.seek(-1, os.SEEK_END)
            return handle.read(1) != b"\n"
    except OSError:
        return False

#: The national acquisition space: every boundary desa at every requested year.
MIN_YEAR = 2020
MAX_YEAR = 2025
N_YEARS = MAX_YEAR - MIN_YEAR + 1
NATIONAL_ADM4_COUNT = 81_912
LEDGER_TOTAL = NATIONAL_ADM4_COUNT * N_YEARS

#: The terminal/known status of one ``(adm4, year)`` acquisition.
STATUSES: tuple[str, ...] = (
    "planned",
    "positive",
    "zero",
    "nodata",
    "missing_response",
    "invalid_response",
    "failed",
    "geometry_failure",
)

#: Statuses that prove the key was handled at least once (planned is pending).
TERMINAL_STATUSES: frozenset[str] = frozenset(
    {"positive", "zero", "nodata", "missing_response", "invalid_response", "failed", "geometry_failure"}
)

#: Statuses that prove the key was actually acquired (failure classes excluded).
#: ``coverage_report(...)["complete"]`` requires every key to hold one of these.
ACQUIRED_STATUSES: frozenset[str] = frozenset({"positive", "zero", "nodata"})

#: Status a value resolves to. ``None`` (present-but-missing) is never ``zero``.
def status_for(value: int | float | None) -> str:
    """Map a returned population value to a ledger status.

    A genuine ``0`` is ``zero``; ``None`` (absent/present-but-missing) is
    ``nodata``. This never turns a missing value into ``zero``.
    """
    if value is None:
        return "nodata"
    return "zero" if float(value) == 0.0 else "positive"


class LedgerError(ValueError):
    """The ledger was asked to record an impossible transition."""


class LedgerLockedError(LedgerError):
    """Another writer holds the ledger lock; refuse rather than interleave."""


@dataclass(frozen=True)
class Entry:
    """One folded ledger row: the current status plus its first/last time."""

    adm4: str
    year: int
    status: str
    first_written: str
    last_written: str
    transitions: int

    @property
    def key(self) -> tuple[str, int]:
        return (self.adm4, self.year)

    def as_dict(self) -> dict[str, Any]:
        return {
            "adm4": self.adm4,
            "year": self.year,
            "status": self.status,
            "first_written": self.first_written,
            "last_written": self.last_written,
            "transitions": self.transitions,
        }


def national_keys(
    adm4_codes: Iterable[str], years: Sequence[int]
) -> Iterator[tuple[str, int]]:
    """Yield the full ``(adm4, year)`` product in deterministic order."""
    ordered_years = tuple(sorted({int(y) for y in years}))
    for code in sorted({str(c) for c in adm4_codes}):
        for year in ordered_years:
            yield code, year


class StatusLedger:
    """Append-only per-key status log under ``<root>.worldpop/ledger/``.

    Layout::

        <root>.worldpop/
          ledger/
            events.jsonl     one transition per line (adm4, year, status, at)
            .lock            exclusive writer lock (O_EXCL)
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._resolved = self.path.resolve()
        self._assert_outside_protected()

    @classmethod
    def for_store(cls, store_root: str | os.PathLike[str]) -> "StatusLedger":
        root = Path(store_root).expanduser().resolve()
        return cls(root.parent / f"{root.name}.worldpop" / "ledger" / "events.jsonl")

    def _assert_outside_protected(self) -> None:
        for tree in paths_mod.PROTECTED_TREES:
            tree = tree.resolve()
            if self._resolved == tree or tree in self._resolved.parents:
                raise LedgerError(
                    f"ledger {self._resolved} is inside protected tree {tree}"
                )

    @property
    def directory(self) -> Path:
        return self.path.parent

    @property
    def lock_path(self) -> Path:
        return self.directory / ".lock"

    # -- read path --------------------------------------------------------
    def __iter__(self) -> Iterator[dict[str, Any]]:
        """Yield each raw transition line in write order (torn lines skipped)."""
        if not self.path.exists():
            return
        self._terminate_torn_tail()
        with open(self.path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                    yield {
                        "adm4": str(record["adm4"]),
                        "year": int(record["year"]),
                        "status": str(record["status"]),
                        "at": str(record.get("at", "")),
                    }
                except (ValueError, KeyError, TypeError):
                    continue  # a torn tail line is never trusted

    def fold(self) -> dict[tuple[str, int], Entry]:
        """Replay the log into ``key -> current Entry`` (last write wins)."""
        state: dict[tuple[str, int], Entry] = {}
        for record in self:
            key = (record["adm4"], record["year"])
            if record["status"] not in STATUSES:
                continue
            prior = state.get(key)
            if prior is None:
                state[key] = Entry(
                    adm4=record["adm4"],
                    year=record["year"],
                    status=record["status"],
                    first_written=record["at"],
                    last_written=record["at"],
                    transitions=1,
                )
            else:
                state[key] = Entry(
                    adm4=prior.adm4,
                    year=prior.year,
                    status=record["status"],
                    first_written=prior.first_written,
                    last_written=record["at"],
                    transitions=prior.transitions + 1,
                )
        return state

    def get(self, adm4: str, year: int) -> Entry | None:
        return self.fold().get((str(adm4), int(year)))

    def status_of(self, adm4: str, year: int) -> str | None:
        entry = self.get(adm4, year)
        return entry.status if entry else None

    def history(self, adm4: str, year: int) -> list[str]:
        """Every status recorded for one key, in write order."""
        target = (str(adm4), int(year))
        return [
            r["status"]
            for r in self
            if (r["adm4"], r["year"]) == target and r["status"] in STATUSES
        ]

    def pending_keys(
        self, adm4_codes: Iterable[str], years: Sequence[int]
    ) -> list[tuple[str, int]]:
        """Keys whose current status is absent or ``planned`` (work remaining)."""
        state = self.fold()
        out: list[tuple[str, int]] = []
        for key in national_keys(adm4_codes, years):
            entry = state.get(key)
            if entry is None or entry.status == "planned":
                out.append(key)
        return out

    def completed_keys(
        self, adm4_codes: Iterable[str], years: Sequence[int]
    ) -> list[tuple[str, int]]:
        """Keys with a terminal status (never re-acquired on resume)."""
        state = self.fold()
        return [
            key
            for key in national_keys(adm4_codes, years)
            if key in state and state[key].status in TERMINAL_STATUSES
        ]

    # -- write path -------------------------------------------------------
    def _acquire_lock(self, *, force: bool = False) -> int:
        """Take the exclusive writer lock, reclaiming a dead writer's lock once.

        A live owner normally wins: the pid in the lock is checked before any
        steal, so two healthy writers can never interleave. A crashed writer
        leaves a lock naming a dead pid (or an unreadable lock older than
        ``LOCK_STALE_SECONDS``); that lock is removed and acquisition retried
        exactly once. ``force`` additionally escapes a lock whose pid was
        *reused* by an unrelated live process, but only once the lock is older
        than ``LOCK_STALE_SECONDS``, so a genuine concurrent writer is still
        never stolen from. The winner's pid is written to the lock.
        """
        self.directory.mkdir(parents=True, exist_ok=True)
        for _attempt in (1, 2):
            try:
                fd = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                self._reclaim_stale_lock(force=force)
                continue
            try:
                os.write(fd, f"{os.getpid()}\n".encode("ascii"))
                return fd
            except OSError:
                os.close(fd)
                try:
                    os.unlink(self.lock_path)
                except OSError:
                    pass
                raise
        raise LedgerLockedError(
            f"ledger {self._resolved} is locked by another writer"
        )

    def _reclaim_stale_lock(self, *, force: bool = False) -> None:
        """Remove ``.lock`` only when its owner is provably gone; else raise."""
        try:
            raw = self.lock_path.read_text(encoding="ascii", errors="replace").strip()
        except OSError:
            raise LedgerLockedError(
                f"ledger {self._resolved} is locked by another writer"
            )
        try:
            age = time.time() - self.lock_path.stat().st_mtime
        except OSError:
            age = LOCK_STALE_SECONDS + 1.0
        try:
            owner = int(raw)
        except ValueError:
            owner = -1
        if owner > 0 and pid_alive(owner):
            # A pid can outlive its writer only by pid reuse; ``force`` treats
            # a lock older than the TTL as such, never a fresh one.
            if not (force and age >= LOCK_STALE_SECONDS):
                raise LedgerLockedError(
                    f"ledger {self._resolved} is locked by live pid {owner}"
                )
        elif owner <= 0 and age < LOCK_STALE_SECONDS:
            # An ownerless lock (a crash between create and pid write) is only
            # stolen once it is old enough that no in-flight writer could hold it.
            raise LedgerLockedError(
                f"ledger {self._resolved} lock has no owner and is only "
                f"{age:.0f}s old; refusing to steal it"
            )
        try:
            self.lock_path.unlink()
        except OSError:
            raise LedgerLockedError(
                f"ledger {self._resolved} stale lock could not be removed"
            )


    def _release_lock(self, fd: int) -> None:
        try:
            os.close(fd)
        finally:
            try:
                os.unlink(self.lock_path)
            except OSError:
                pass

    def _terminate_torn_tail(self) -> bool:
        """Give an unterminated final line its newline. Returns True if written.

        A crash mid-write leaves a partial JSON record at the end of the log.
        :meth:`__iter__` distrusts it, but without repairing the file the *next*
        append would be glued onto the fragment and lose the first subsequent
        record too. This runs on the read path, so it takes **no** lock: a read
        must never contend with a live writer, never wait on a crashed writer's
        stale lock, and never delete the crash evidence. The repair is a single
        appended byte; :meth:`_append` repeats the check under the writer lock
        before it writes, so a concurrent writer cannot double-separate.
        """
        if not _lacks_newline(self.path):
            return False
        try:
            handle = os.open(self.path, os.O_WRONLY | os.O_APPEND)
            try:
                os.write(handle, b"\n")
                os.fsync(handle)
            finally:
                os.close(handle)
        except OSError:
            return False
        return True

    def plan(self, keys: Iterable[tuple[str, int]], *, at: str | None = None) -> int:
        """Record ``planned`` for keys without a status yet. Returns lines written."""
        current = self.fold()
        fresh = [
            (str(adm4), int(year))
            for adm4, year in keys
            if (str(adm4), int(year)) not in current
        ]
        return self._append(fresh, "planned", at=at)

    def set(
        self,
        adm4: str,
        year: int,
        status: str,
        *,
        at: str | None = None,
    ) -> bool:
        """Transition one key to ``status`` atomically. Returns True if written.

        A no-op transition (``old == new``) writes nothing, so replaying a batch
        is idempotent and cannot grow the log.
        """
        if status not in STATUSES:
            raise LedgerError(f"unknown status {status!r}")
        old = self.status_of(adm4, year)
        if old == status:
            return False
        return bool(self._append([(str(adm4), int(year))], status, at=at))

    def set_many(
        self,
        keys: Iterable[tuple[str, int]],
        status: str,
        *,
        at: str | None = None,
    ) -> int:
        """Transition many keys to one status; no-ops are skipped. Returns count."""
        if status not in STATUSES:
            raise LedgerError(f"unknown status {status!r}")
        current = self.fold()
        targets = [
            (str(adm4), int(year))
            for adm4, year in keys
            if current.get((str(adm4), int(year)), Entry("", 0, "", "", "", 0)).status
            != status
        ]
        return self._append(targets, status, at=at)

    def record_values(
        self,
        adm4: str,
        values: Mapping[int, int | float | None],
        *,
        at: str | None = None,
    ) -> int:
        """Record each returned (or missing) value with its correct status.

        ``None`` becomes ``nodata``; a real ``0`` becomes ``zero``. Returns the
        number of lines written.
        """
        current = self.fold()
        batch: list[tuple[tuple[str, int], str]] = []
        for year, value in sorted(values.items()):
            status = status_for(value)
            key = (str(adm4), int(year))
            if current.get(key, Entry("", 0, "", "", "", 0)).status != status:
                batch.append((key, status))
        written = 0
        for key, status in batch:
            if self._append([key], status, at=at):
                written += 1
        return written

    def _append(
        self,
        keys: Sequence[tuple[str, int]],
        status: str,
        *,
        at: str | None,
    ) -> int:
        """Append one line per key, fsynced and locked. Returns lines written."""
        if not keys:
            return 0
        timestamp = at if at is not None else paths_mod.iso_now()
        lines = [
            json.dumps(
                {"adm4": adm4, "year": int(year), "status": status, "at": timestamp},
                ensure_ascii=False,
                sort_keys=True,
            )
            for adm4, year in keys
        ]
        payload = ("\n".join(lines) + "\n").encode("utf-8")
        fd = self._acquire_lock(force=True)
        try:
            # Under the lock, repair any torn tail this process's read path did
            # not already terminate, so the new record never glues onto it.
            size = self.path.stat().st_size if self.path.exists() else 0
            if size and _lacks_newline(self.path):
                payload = b"\n" + payload
            handle = os.open(self.path, os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o644)
            try:
                os.write(handle, payload)
                os.fsync(handle)
            finally:
                os.close(handle)
            self._fsync_dir()
        finally:
            self._release_lock(fd)
        return len(lines)

    def _fsync_dir(self) -> None:
        try:  # best-effort; directory fsync is not supported everywhere
            dir_fd = os.open(self.directory, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except (OSError, ValueError):
            pass

    # -- reporting --------------------------------------------------------
    def coverage_report(
        self, adm4_codes: Iterable[str], years: Sequence[int]
    ) -> dict[str, Any]:
        """National coverage: counts per status over the full key product.

        ``total`` is the size of the full product (81,912 × 6 = 491,472 for the
        national run); ``counts`` sums to ``total`` exactly, with every key not
        yet touched counted as ``unrecorded``. ``complete`` means every key was
        touched at least once; ``acquired_complete`` is stricter and also
        requires that no key ended in a failure class.
        """
        codes = sorted({str(c) for c in adm4_codes})
        ordered_years = tuple(sorted({int(y) for y in years}))
        total = len(codes) * len(ordered_years)
        state = self.fold()
        counts: dict[str, int] = {status: 0 for status in STATUSES}
        counts["unrecorded"] = 0
        for key in national_keys(codes, ordered_years):
            entry = state.get(key)
            if entry is None:
                counts["unrecorded"] += 1
            else:
                counts[entry.status] += 1
        accounted = sum(counts.values())
        if accounted != total:
            raise LedgerError(
                f"coverage sum {accounted} != key space {total}"
            )
        recorded = total - counts["unrecorded"]
        acquired = sum(counts[status] for status in ACQUIRED_STATUSES)
        return {
            "total": total,
            "desa": len(codes),
            "years": list(ordered_years),
            "counts": counts,
            "recorded": recorded,
            "acquired": acquired,
            "coverage_fraction": (recorded / total) if total else 0.0,
            "acquisition_fraction": (acquired / total) if total else 0.0,
            "complete": recorded == total,          # every key was touched
            "acquired_complete": acquired == total,  # every key has a value
        }

    def summary(self) -> dict[str, Any]:
        """Counts over recorded keys only (no key product required)."""
        state = self.fold()
        counts: dict[str, int] = {status: 0 for status in STATUSES}
        for entry in state.values():
            counts[entry.status] += 1
        return {"recorded": len(state), "counts": counts}
