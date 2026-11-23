"""Shared lifecycle for the repo's background daemon workers.

Nine workers (settlement, WAL hygiene, result reconciliation, results
verification, the betting worker and fast lane, and the three live-analytics
workers) had grown the same four methods by copy-paste: an event, a thread
handle, a ``start`` that builds the daemon thread, a ``stop`` that joins it,
and a ``while not self._stop`` loop.  The copies had already drifted — three
different ``stop`` timeouts, three different return types, and two loop shapes
(wait-first vs run-first) — which is exactly the kind of divergence a shared
base exists to prevent.

``PeriodicWorker`` owns the thread, the shutdown event, the cadence and the
fail-soft rule: a pass that raises is logged and retried on the next tick, and
the thread never dies.  Subclasses supply ``run_once`` plus a few class
attributes, and nothing else:

  * ``thread_name``   — the OS thread name (py-spy / faulthandler readable)
  * ``failure_event`` — the log event emitted when a pass raises
  * ``run_immediately`` — run a first pass before the first cadence wait
  * ``stop_timeout``  — seconds ``stop()`` waits for the current pass

``on_stop`` is a hook for teardown that must happen after the thread is gone
(``ResultVerifierWorker`` closes its source there), and ``_before_loop`` runs
inside the new thread before the first pass (``FastLaneWorker`` wires its
thread-affine provider there).

Deliberately NOT here: any knowledge of SQLite, logging frameworks or the
worker's payload.  Logging is duck-typed (``.exception`` / ``.warning`` /
callable) because these workers use three different loggers.
"""
from __future__ import annotations

import threading
from typing import Any, Optional


class PeriodicWorker:
    """A daemon thread that runs ``run_once`` on a fixed cadence, forever."""

    #: OS thread name — override per worker.
    thread_name: str = "blm-worker"
    #: Log event used when a pass raises, logged at exception level.
    failure_event: str = "worker_pass_failed"
    #: True: run a pass immediately, then wait.  False: wait first.
    run_immediately: bool = True
    #: Seconds ``stop()`` waits for the loop to leave its current pass.
    stop_timeout: float = 2.0

    def __init__(self, *, interval_s: float, log: Any = None) -> None:
        self._interval_s = float(interval_s)
        self._log = log
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # ── lifecycle ────────────────────────────────────────────────────
    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> "PeriodicWorker":
        """Start the loop; a second call on a live thread is a no-op."""
        if self.running:
            return self
        self._thread = threading.Thread(
            target=self._loop, name=self.thread_name, daemon=True)
        self._thread.start()
        return self

    def stop(self, timeout: Optional[float] = None) -> None:
        """Signal shutdown, join the loop, then run the ``on_stop`` hook."""
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=self.stop_timeout if timeout is None
                        else float(timeout))
        self.on_stop()

    def _loop(self) -> None:
        try:
            self._before_loop()
        except Exception as exc:                      # noqa: BLE001
            self._pass_failed(exc)
        if self.run_immediately:
            while not self._stop.is_set():
                self._run_pass()
                self._stop.wait(self._interval_s)
        else:
            while not self._stop.wait(self._interval_s):
                self._run_pass()

    def _run_pass(self) -> None:
        try:
            self.run_once()
        except Exception as exc:                      # noqa: BLE001
            self._pass_failed(exc)

    # ── subclass surface ─────────────────────────────────────────────
    def run_once(self) -> Any:
        """One unit of work.  Subclasses must override."""
        raise NotImplementedError

    def _before_loop(self) -> None:
        """Runs inside the worker thread before the first pass."""

    def on_stop(self) -> None:
        """Runs after the thread has been joined (teardown hook)."""

    def _pass_failed(self, exc: BaseException) -> None:
        """Report a failed pass without killing the loop.

        Duck-typed so each worker keeps its own logger: ``Logger.exception``
        when available, else ``.warning(event, error=...)``, else the callable
        logger, else silence.  Workers that surface errors on the instance
        (betting / fast lane) override this.
        """
        log = self._log
        if log is None:
            return
        exception = getattr(log, "exception", None)
        if callable(exception):
            exception(self.failure_event)
            return
        warning = getattr(log, "warning", None)
        if callable(warning):
            warning(self.failure_event,
                    error=f"{type(exc).__name__}: {exc}")
            return
        if callable(log):
            log(self.failure_event)
