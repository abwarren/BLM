"""One parameterized background worker for the league reference payloads.

``/api/v4/live`` needs two precomputed references that each require a
whole-table scan:

  * the competition PACE + Q3 pace references over ``snapshots``
    (``PaceReferenceWorker``), and
  * the league AVERAGE LINE + per-game FIRST line over
    ``clean_observations`` (``LineReferenceWorker``).

The two workers were written as near-identical copies — the same daemon
lifecycle, the same ``should_scan`` change-detector, the same fail-closed
scan wrapper, the same publish/consumer handshake — differing only in which
databases they read, which SQL forms the change key, and which builder turns
the connections into a payload.  This module keeps that machinery ONCE and
lets each reference supply a :class:`ReferenceSpec` describing those three
differences.

Nothing about WHAT is computed moves here: the builders are the same
``competition_pace_reference`` / ``q3_pace_reference`` and
``build_reference`` calls as before, all connections are ``mode=ro``, and a
failed or empty scan still publishes nothing (fail closed).
"""
from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Tuple

from blm_v4.workers import PeriodicWorker


@dataclass(frozen=True)
class ReferenceDatabase:
    """One read-only database the reference is computed from.

    ``key_sql`` holds the cheap ``MAX(rowid)`` statements (one scalar each)
    that form this database's slice of the change key.  Each must be O(1) on
    SQLite — rowid is the b-tree key — so the detector never touches the
    data pages the scan reads.
    """

    path: Path
    key_sql: Tuple[str, ...] = ()
    timeout_s: float = 30.0


@dataclass(frozen=True)
class ReferenceSpec:
    """Everything that differs between two reference payloads."""

    #: log-event prefix, e.g. ``pace_ref`` → ``pace_ref_scan``
    name: str
    #: OS thread name (py-spy / faulthandler readable)
    thread_name: str
    databases: Tuple[ReferenceDatabase, ...]
    #: builder taking the open read-only connections, in ``databases`` order
    build: Callable[[Tuple[sqlite3.Connection, ...]], dict]
    #: keys of the built payload, in the order the consumer receives them
    payload_keys: Tuple[str, ...]
    #: extra payload keys to report in the scan log (derived from lengths)
    log_fields: Tuple[str, ...] = ()


class ReferenceWorker(PeriodicWorker):
    """Recompute one reference payload on a daemon thread and publish it.

    ``consumer`` (optional) is called with the payload's values, in
    ``spec.payload_keys`` order, each time a scan publishes a new payload.
    """

    def __init__(self, *, spec: ReferenceSpec, interval_s: float,
                 max_age_s: float,
                 log: Optional[Callable[..., None]] = None,
                 consumer: Optional[Callable] = None) -> None:
        super().__init__(interval_s=interval_s, log=log)
        self.spec = spec
        self.thread_name = spec.thread_name
        self._max_age_s = float(max_age_s)
        self._consumer = consumer
        self._lock = threading.Lock()
        self._latest: Optional[dict] = None
        self._latest_at: float = 0.0
        self._last_key: Optional[tuple] = None
        self._last_error: Optional[str] = None
        self._runs = 0
        self._skips = 0

    # ── change detection (cheap, indexed, rowid-bounded) ─────────────
    def _change_key(self) -> Optional[tuple]:
        key: list = []
        try:
            for db in self.spec.databases:
                conn = self._ro(db)
                try:
                    for sql in db.key_sql:
                        key.append(conn.execute(sql).fetchone()[0])
                finally:
                    conn.close()
        except sqlite3.Error as exc:
            if self._log is not None:
                self._log.warning(f"{self.spec.name}_key_failed",
                                  error=f"{type(exc).__name__}: {exc}")
            return None
        return tuple(key)

    def should_scan(self) -> tuple[bool, str]:
        """(scan?, why).  Cheap: the spec's MAX(rowid) reads (~sub-ms)."""
        with self._lock:
            have = self._latest is not None
            age = time.monotonic() - self._latest_at if have else None
            prev = self._last_key
        if not have:
            return True, "first_run"
        if age is not None and age >= self._max_age_s:
            return True, "max_age"
        key = self._change_key()
        if key is None:
            # unreadable key → rescan rather than serve a possibly-stale
            # reference silently forever
            return True, "key_unavailable"
        if key != prev:
            return True, "data_changed"
        return False, "unchanged"

    # ── the scan ─────────────────────────────────────────────────────
    def _run_once(self, force: bool = False) -> bool:
        if not force:
            scan, why = self.should_scan()
            if not scan:
                with self._lock:
                    self._skips += 1
                return False
        else:
            why = "forced"
        t0 = time.monotonic()
        try:
            payload = self._scan()
        except Exception as exc:                      # noqa: BLE001
            self._last_error = f"{type(exc).__name__}: {exc}"
            if self._log is not None:
                self._log.warning(f"{self.spec.name}_scan_failed",
                                  error=self._last_error)
            return False
        with self._lock:
            self._latest = payload
            self._latest_at = time.monotonic()
            self._last_error = None
            self._last_key = self._change_key()
            self._runs += 1
            latest = dict(payload)
        if self._consumer is not None:
            try:
                self._consumer(*(latest[k] for k in self.spec.payload_keys))
            except Exception:                         # noqa: BLE001
                # consumer failures must never kill the worker loop
                pass
        if self._log is not None:
            self._log.info(
                f"{self.spec.name}_scan",
                elapsed_s=round(time.monotonic() - t0, 1),
                reason=why,
                **{k: len(latest[k]) for k in self.spec.log_fields})
        return True

    def _scan(self) -> dict:
        """Open every database read-only, probe it, build, always close."""
        conns: list[sqlite3.Connection] = []
        try:
            for db in self.spec.databases:
                conn = self._ro(db)
                # A mode=ro connect itself validates the file is a database;
                # a corrupt/garbage path must FAIL the scan, never publish an
                # empty-looking success.
                conn.execute("SELECT 1").fetchone()
                conns.append(conn)
            payload = self.spec.build(tuple(conns))
            # An empty payload means the engines could not read the
            # population: fail closed, never publish success.
            if not any(payload.get(k) for k in self.spec.payload_keys):
                raise RuntimeError(
                    f"{self.spec.name} scan returned no data")
            return payload
        finally:
            for conn in conns:
                conn.close()

    @staticmethod
    def _ro(db: ReferenceDatabase) -> sqlite3.Connection:
        return sqlite3.connect(f"file:{db.path}?mode=ro", uri=True,
                               timeout=db.timeout_s)

    def run_once(self) -> bool:
        return self._run_once()

    # ── introspection (status route / tests) ─────────────────────────
    def snapshot(self) -> dict:
        with self._lock:
            return {
                "available": self._latest is not None,
                "runs": self._runs,
                "skips": self._skips,
                "last_error": self._last_error,
                "age_s": (round(time.monotonic() - self._latest_at, 1)
                          if self._latest_at else None),
            }

