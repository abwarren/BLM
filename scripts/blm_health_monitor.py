#!/usr/bin/env python3
"""BLM health monitor — the loop that turns probes into health.json + alerts.

Deliberately boring and cheap: one JSON read, one HTTP HEAD-ish GET per service,
one `select 1`, /proc for the host. No browser, no writes to any BLM database,
no imports of the FastAPI app. A cycle is expected to cost single-digit
milliseconds, so it cannot interfere with collector polling.

    python3 scripts/blm_health_monitor.py --once            # one cycle, print it
    python3 scripts/blm_health_monitor.py --interval 15     # run forever
    python3 scripts/blm_health_monitor.py --fixtures DIR    # test environment

Panel: serve the directory holding health.json (see scripts/blm_health_panel.sh)
or open blm_v4/monitoring/static/health.html next to it.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from blm_v4.monitoring.alerts import AlertTracker          # noqa: E402
from blm_v4.monitoring.health import (                     # noqa: E402
    Thresholds, collect, dumps)

DEFAULT_STATE = "/home/ubuntu/BLM/blm_v4/state/collector_state.json"
DEFAULT_DB = "/home/ubuntu/BLM/blm_pokerbet.db"
#: the betting ledger — read-only, and only for the Z-guard component (does the
#: ledger still record a per-game z, or is something writing a copied value?)
DEFAULT_BETTING_DB = os.environ.get("BLM_BETTING_DB", "/home/ubuntu/BLM/blm_betting.db")
DEFAULT_FRONTEND = "https://blm.haaats.xyz/static/index.html"
DEFAULT_BACKEND = "http://127.0.0.1:2262"
DEFAULT_OUT_DIR = os.path.join(os.path.dirname(__file__), "..", ".monitor")


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def load_history(path: str, keep_s: float) -> list[list[float]]:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            pts = [json.loads(line) for line in fh if line.strip()]
    except (OSError, ValueError):
        return []
    now = time.time()
    return [[p[0], p[1]] for p in pts if now - p[0] <= keep_s][-240:]


def append_history(path: str, pt: list[float]) -> None:
    tmp = f"{path}.tmp"
    pts = load_history(path, 3600) + [pt]
    with open(tmp, "w", encoding="utf-8") as fh:
        for p in pts[-240:]:
            fh.write(json.dumps(p) + "\n")
    os.replace(tmp, path)


def write_atomic(path: str, payload: str) -> None:
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(payload)
    os.replace(tmp, path)


#: Default remediation: the probe that failed.  ``--restart-cmd`` takes a
#: ``{unit}`` placeholder so the action can be tested without touching systemd.
RESTART_CMD = "systemctl --user restart {unit}"


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")


def restart_unit(cmd: str, unit: str, timeout_s: float = 90.0) -> tuple[bool, str]:
    """Run the remediation command.  Returns (ok, detail).

    ``systemctl --user restart`` returns only after the job finishes, so it is
    the whole fix; a hung unit first gets SIGTERM and then, past its own
    ``TimeoutStopSec``, SIGKILL — the 2026-11-29 wedge came from a process that
    never exited, which is exactly the case a restart handles.
    """
    argv = shlex.split(cmd.format(unit=unit))
    try:
        proc = subprocess.run(argv, capture_output=True, text=True,
                              timeout=timeout_s, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"{type(exc).__name__}: {exc}"
    detail = (proc.stdout or proc.stderr or "").strip().splitlines()
    return proc.returncode == 0, (
        f"exit {proc.returncode}" + (f": {detail[-1]}" if detail else ""))


class AutoRestart:
    """Restart the backend when its probes keep timing out (2026-11-29).

    WHY.  ``blm-server`` wedged at its cgroup's ``MemoryHigh`` with the main
    thread in ``D`` and every request timing out for ~2 h while the unit still
    reported ``active``.  ``Restart=always`` cannot help a process that never
    exits, and the health monitor could only colour the panel red — it watched
    the outage without ending it.  This closes that loop.

    WHY SEVERAL CYCLES, NOT ONE.  A single failed probe is a blip (a restart in
    progress, a slow response under load); restarting on it would turn a 10 s
    hiccup into a service outage.  ``--restart-after`` consecutive OFFLINE
    cycles is the confirmation, the same shape as the alert tracker's
    ``confirm_cycles``.

    WHY A COOLDOWN.  A restart takes seconds to begin serving again, and the
    next few cycles can still probe before the socket is up.  Without the
    cooldown that would restart-storm the box — the 2026-09-29 failure mode.
    After a restart the counter resets and no further restart happens inside
    ``cooldown_s``, so the worst case is one restart per cooldown window.
    """

    def __init__(self, unit: str, after: int = 4, cooldown_s: float = 900.0,
                 cmd: str = RESTART_CMD, timeout_s: float = 90.0) -> None:
        self.unit = unit
        self.after = max(1, int(after))
        self.cooldown_s = float(cooldown_s)
        self.cmd = cmd
        self.timeout_s = timeout_s
        self.consecutive = 0
        self.restarts = 0
        self.last_restart_at: float | None = None
        self.last_action: dict | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.unit)

    def observe(self, report: dict, now: float) -> dict | None:
        """Called once per cycle.  Returns the action if a restart was issued."""
        if not self.enabled:
            return None
        comps = {c.get("key"): c for c in report.get("components", [])}
        backend = comps.get("backend") or {}
        if backend.get("state") != "OFFLINE":
            self.consecutive = 0
            return None
        self.consecutive += 1
        if self.consecutive < self.after:
            return None
        if (self.last_restart_at is not None
                and now - self.last_restart_at < self.cooldown_s):
            return None              # cooling down: one restart per window
        tried_after = self.consecutive
        ok, detail = restart_unit(self.cmd, self.unit, self.timeout_s)
        self.consecutive = 0
        self.restarts += 1
        self.last_restart_at = now
        self.last_action = {
            "event": "AUTO_RESTART", "key": "backend:red",
            "label": "BLM Backend", "severity": "critical",
            "action": "restart", "unit": self.unit, "ok": bool(ok),
            "detail": detail, "at": _iso(now),
            "consecutive_offline_cycles": tried_after,
            "detected_at": backend.get("detail"),
        }
        return self.last_action

    def summary(self) -> dict:
        return {"unit": self.unit, "enabled": self.enabled,
                "consecutive_offline": self.consecutive,
                "restart_after": self.after,
                "cooldown_s": self.cooldown_s,
                "restarts": self.restarts,
                "last_restart_at": (self.last_action or {}).get("at")}


def one_cycle(args, th: Thresholds, tracker: AlertTracker,
              watchdog: "AutoRestart | None" = None) -> dict:
    history = load_history(args.history, th.flat_line_window_s * 2)
    started = time.monotonic()
    report = collect(
        unit=args.unit, state_path=args.state, db_path=args.db,
        backend_url=args.backend, frontend_url=args.frontend,
        frontend_marker=args.frontend_marker,
        snapshot_history=[(t, v) for t, v in history], th=th,
        betting_db=os.environ.get("BLM_BETTING_DB", DEFAULT_BETTING_DB))
    elapsed_ms = (time.monotonic() - started) * 1000.0
    report["cycle_ms"] = round(elapsed_ms, 2)

    snap = report.get("signals", {}).get("snapshots_total")
    if snap is not None:
        append_history(args.history, [time.time(), snap])

    events = tracker.observe(report, time.time())
    tracker.save()
    report["alerts"] = tracker.summary()
    report["events"] = events

    # ── remediation: a backend that keeps timing out gets restarted ─────
    # Runs AFTER the probes and alerts, so the incident is recorded (and
    # health.json already reflects what was found) before anything is acted
    # on.  The action is journalled beside the alerts, never instead of them.
    if watchdog is not None:
        action = watchdog.observe(report, time.time())
        report["watchdog"] = watchdog.summary()
        if action is not None:
            events.append(action)
            report["remediation"] = action
            if args.journal:
                with open(args.journal, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(action, default=str) + "\n")

    write_atomic(args.out, dumps(report))
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="BLM health monitor")
    ap.add_argument("--state", default=DEFAULT_STATE)
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--backend", default=DEFAULT_BACKEND)
    ap.add_argument("--frontend", default=DEFAULT_FRONTEND)
    ap.add_argument("--frontend-marker", default="BLM")
    ap.add_argument("--unit", default="blm-collector",
                    help="systemd --user unit for the collector ('' to disable)")
    ap.add_argument("--out", default=os.path.join(DEFAULT_OUT_DIR, "health.json"))
    ap.add_argument("--alerts", default=os.path.join(DEFAULT_OUT_DIR, "alerts.json"))
    ap.add_argument("--journal", default=os.path.join(DEFAULT_OUT_DIR, "incidents.jsonl"))
    ap.add_argument("--history", default=os.path.join(DEFAULT_OUT_DIR, "history.jsonl"))
    ap.add_argument("--interval", type=float, default=15.0)
    ap.add_argument("--restart-unit", default="blm-server",
                    help="systemd --user unit restarted when its backend probes "
                         "keep timing out ('' disables remediation)")
    ap.add_argument("--restart-after", type=int, default=4,
                    help="consecutive OFFLINE backend cycles before restarting")
    ap.add_argument("--restart-cooldown-s", type=float, default=900.0,
                    help="minimum seconds between restarts (never a storm)")
    ap.add_argument("--restart-cmd", default=RESTART_CMD,
                    help="remediation command, {unit} substituted")
    ap.add_argument("--restart-timeout-s", type=float, default=90.0)
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--cycles", type=int, default=0, help="stop after N cycles")
    ap.add_argument("--fixtures", default=None,
                    help="test environment: state/db/out all live under this dir")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    if args.fixtures:
        fx = os.path.abspath(args.fixtures)
        args.state = args.state if args.state != DEFAULT_STATE else os.path.join(fx, "state.json")
        args.db = args.db if args.db != DEFAULT_DB else os.path.join(fx, "metrics.db")
        args.out = os.path.join(fx, "health.json")
        args.alerts = os.path.join(fx, "alerts.json")
        args.journal = os.path.join(fx, "incidents.jsonl")
        args.history = os.path.join(fx, "history.jsonl")
        args.unit = ""                                   # no systemd in fixtures
        args.restart_unit = ""                           # ... and no remediation
        args.frontend = args.frontend if args.frontend != DEFAULT_FRONTEND else os.path.join(fx, "no-frontend")
        args.backend = args.backend if args.backend != DEFAULT_BACKEND else "http://127.0.0.1:9"

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    th = Thresholds()
    tracker = AlertTracker(path=args.alerts, journal_path=args.journal,
                           confirm_cycles=th.confirm_cycles).load()

    watchdog = AutoRestart(args.restart_unit, after=args.restart_after,
                           cooldown_s=args.restart_cooldown_s,
                           cmd=args.restart_cmd,
                           timeout_s=args.restart_timeout_s) if args.restart_unit else None

    n = 0
    while True:
        report = one_cycle(args, th, tracker, watchdog)
        n += 1
        if not args.quiet:
            line = " ".join(f"{c['key']}={c['color']}" for c in report["components"])
            print(f"[{_utcnow()}] {report['overall']:<8} {line} cycle={report['cycle_ms']}ms",
                  flush=True)
            for ev in report["events"]:
                if ev.get("event") == "AUTO_RESTART":
                    print(f"    AUTO_RESTART: {ev['unit']} -> {ev['detail']} "
                          f"(after {ev['consecutive_offline_cycles']} offline cycles)",
                          flush=True)
                    continue
                print(f"    {ev['event']}: {ev['label']} ({ev['severity']}) "
                      f"started={ev['started_at']} detected={ev['detected_at']}"
                      + (f" recovered={ev['recovered_at']}" if ev.get("recovered_at") else ""),
                      flush=True)
        if args.once or (args.cycles and n >= args.cycles):
            return 0
        time.sleep(max(1.0, args.interval))


if __name__ == "__main__":
    raise SystemExit(main())
