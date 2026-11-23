"""PROACTIVE PROVIDER WATCHDOG — find blindness before a bet does.

Every other guard in this package is reactive: the account identity is
checked at the submission boundary, so a dead browser, a drifted tab or a
logged-out session is only discovered when a qualifying bet is already
blocked — and by then the game's checkpoint is burned and the operator
learns about it from a ledger row, minutes later.

This worker is the missing proactive half.  It probes the two things a bet
actually needs — a readable ACCOUNT IDENTITY and a readable BALANCE — on a
short cadence (10 s by default), and raises an alarm after
``failures_before_alert`` CONSECUTIVE failures.  Nothing is at stake while
it probes, which is the entire point: a blind window is closed before a
bet falls into it.

Design notes:

  * Probe failures are quiet events, not errors: a single slow DOM read is
    normal (see ``PokerBetBrowserProvider.ACCOUNT_READ_ATTEMPTS``), so only
    a sustained streak alerts, and a recovery clears it.
  * A provider that carries neither capability (``DryRunProvider``) is
    never probed and never alerts — a watchdog that cries wolf in dry run
    would be silenced by the operator, which is worse than none.
  * ``on_alert`` is the extension point for the launcher: restarting the
    browser is an out-of-process action, so it is injected, never done
    here.  The default is a structured log line.

Built on :class:`blm_v4.workers.PeriodicWorker`, so a failing pass can never
kill the thread — a watchdog that dies is a watchdog that stops watching.
"""
from __future__ import annotations

import time
from typing import Any, Callable, Optional

from blm_v4.workers import PeriodicWorker

#: consecutive failed probes before the alarm is raised
FAILURES_BEFORE_ALERT = 2


def _iso(ts: Optional[float]) -> Optional[str]:
    if ts is None:
        return None
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


class ProviderWatchdog(PeriodicWorker):
    """Probes provider identity + balance and alarms on a blind streak."""

    thread_name = "blm-provider-watchdog"
    failure_event = "provider_watchdog_pass_failed"
    run_immediately = True
    stop_timeout = 2.0

    def __init__(self, provider, *, interval_s: float = 10.0,
                 failures_before_alert: int = FAILURES_BEFORE_ALERT,
                 on_alert: Optional[Callable[[dict], Any]] = None,
                 on_recover: Optional[Callable[[dict], Any]] = None,
                 log: Any = None,
                 clock: Callable[[], float] = time.time) -> None:
        super().__init__(interval_s=float(interval_s), log=log)
        self._provider = provider
        self._log = log
        self._clock = clock
        self._threshold = max(1, int(failures_before_alert))
        self._on_alert = on_alert
        self._on_recover = on_recover
        self._failures = 0
        self._alerted = False
        self._blind_since: Optional[float] = None
        self._last_ok: Optional[float] = None
        self._last_account: Optional[str] = None
        self._last_balance: Optional[float] = None
        self._last_problems: tuple = ()

    # ── the probe ────────────────────────────────────────────────────
    def probe(self) -> dict:
        """One side-effect-free observation.  NEVER raises."""
        account: Optional[str] = None
        balance: Optional[float] = None
        problems: list = []
        if getattr(self._provider, "requires_account_identity", False):
            try:
                account = self._provider.authenticated_account_id
            except Exception:                     # noqa: BLE001
                account = None
            account = str(account or "").strip() or None
            if account is None:
                problems.append("account_unreadable")
        read_balance = getattr(self._provider, "account_balance", None)
        if callable(read_balance):
            try:
                raw = read_balance()
            except Exception:                     # noqa: BLE001
                raw = None
            if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                balance = float(raw)
            else:
                problems.append("balance_unreadable")
        return {"account": account, "balance": balance,
                "problems": tuple(problems)}

    # ── one pass ─────────────────────────────────────────────────────
    def run_once(self) -> bool:
        """Probe once.  True when the provider is usable, False when blind."""
        obs = self.probe()
        now = self._clock()
        self._last_account = obs["account"]
        self._last_balance = obs["balance"]
        self._last_problems = obs["problems"]
        if not obs["problems"]:
            was_blind = self._failures > 0
            blind_s = (now - self._blind_since) if self._blind_since else 0.0
            self._failures = 0
            self._alerted = False
            self._blind_since = None
            self._last_ok = now
            if was_blind:
                self._notify(self._on_recover, "provider_watchdog_recovered",
                             {"blind_s": round(blind_s, 1),
                              "account": self._last_account,
                              "balance": self._last_balance}, level="info")
            return True
        self._failures += 1
        if self._blind_since is None:
            self._blind_since = now
        self._notify(None, "provider_watchdog_blind",
                     {"attempt": self._failures,
                      "problems": list(obs["problems"]),
                      "account": obs["account"]}, level="warning")
        if self._failures >= self._threshold and not self._alerted:
            self._alerted = True
            self._notify(self._on_alert, "provider_watchdog_alert",
                         {"failures": self._failures,
                          "problems": list(obs["problems"]),
                          "blind_s": round(now - self._blind_since, 1),
                          "account": obs["account"],
                          "balance": obs["balance"]}, level="error")
        return False

    # ── reporting ────────────────────────────────────────────────────
    def _notify(self, hook, event: str, payload: dict, *, level: str) -> None:
        """Log the event, then hand it to the injected hook (never raising)."""
        payload = dict(payload, event=event)
        try:
            log = self._log
            fn = getattr(log, level, None) or getattr(log, "warning", None)
            if callable(fn):
                fn(event, **{k: v for k, v in payload.items() if k != "event"})
            elif callable(log):
                log(event)
        except Exception:                         # noqa: BLE001
            pass
        if hook is None:
            return
        try:
            hook(payload)
        except Exception as exc:                  # noqa: BLE001
            warning = getattr(self._log, "warning", None)
            if callable(warning):
                warning("provider_watchdog_hook_failed",
                        error=f"{type(exc).__name__}: {exc}"[:200])

    def status(self) -> dict:
        """The dashboard-facing view: is the provider observable right now?"""
        return {
            "healthy": self._failures == 0,
            "consecutive_failures": self._failures,
            "alerting": self._alerted,
            "problems": list(self._last_problems),
            "account": self._last_account,
            "balance": self._last_balance,
            "blind_since": _iso(self._blind_since),
            "last_ok": _iso(self._last_ok),
            "interval_s": self._interval_s,
        }
