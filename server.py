#!/usr/bin/env python3
"""BLM V2 — Server Entry Point

Starts the full pipeline:
  V1 Playwright collector → V2 BLM Engine → SQLite TS → WebSocket push

Usage:  python server.py
"""

from __future__ import annotations

import asyncio
import os
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

_project_root = os.path.dirname(os.path.abspath(__file__))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

# Data root — where runtime databases/state live.  Defaults to the code
# location (prior behaviour); set BLM_DATA_ROOT to run THIS checkout against a
# production data directory without shipping the code tree's working files.
_data_root_env = os.environ.get("BLM_DATA_ROOT")
_DATA_ROOT = os.path.abspath(_data_root_env) if _data_root_env else _project_root

HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "262"))
RELOAD = os.environ.get("RELOAD", "false").lower() in ("true", "1", "yes")
ENVIRONMENT = os.environ.get("BLM_ENV", "development")

# ── TEMPORAL-FRESHNESS FIX (audit 2026-09-16) ──────────────────────────
#: gap between scorecard runs.  The scorecard is a minutes-long CPU-bound
#: workload (observed 6,446s); back-to-back runs starved the API event
#: loop and stretched dashboard polls past the 15s freshness window.
#: A full poll-cycle gap between runs is the documented, configurable
#: separation — the workload itself is untouched (no thresholds, no
#: model math).
SCORECARD_INTER_RUN_GAP_S = float(
    os.environ.get("BLM_SCORECARD_INTER_RUN_GAP_S", "300"))
#: game_finished reconciler cadence — reconciliation runs on its OWN
#: thread so a slow scorecard can never delay it (audit §7).  Small,
#: read-mostly, bounded; never a second collector.
RECONCILER_INTERVAL_S = float(
    os.environ.get("BLM_GAME_FINISHED_RECONCILE_S", "30"))
#: DEDICATED SETTLE WORKER cadence (directive 2026-09-19) — settles newly
#: ended games into game_results every 30–60 s, in its OWN thread, so a
#: final never waits on the scorecard gap.  The 4-hour full-history sweep
#: itself is UNTOUCHED: this worker reuses the sweep's settlement rule
#: (blm_v4/settle_worker.py) and changes no thresholds, gates or logic.
SETTLE_INTERVAL_S = float(
    os.environ.get("BLM_SETTLE_INTERVAL_S", "45"))
#: WAL HYGIENE cadence (incident 2026-09-29, open item 1) — periodic
#: PRAGMA wal_checkpoint(PASSIVE) so the collector's high-churn WAL can
#: never balloon again (it reached 7.1 GB and turned every server restart
#: into lost "database is locked" races).  PASSIVE never blocks readers
#: or writers, so this cannot reintroduce the startup lock races; the
#: checkpoint runs only when the WAL exceeds WAL_HYGIENE_THRESHOLD_MB.
#: 0 disables the worker.
WAL_HYGIENE_INTERVAL_S = float(
    os.environ.get("BLM_WAL_HYGIENE_INTERVAL_S", "300"))
#: run a hygiene checkpoint only when the WAL file is at least this big —
#: below it the default wal_autocheckpoint is managing fine alone.
WAL_HYGIENE_THRESHOLD_MB = float(
    os.environ.get("BLM_WAL_HYGIENE_THRESHOLD_MB", "256"))
#: above this the hygiene pass ESCALATES from PASSIVE to TRUNCATE — PASSIVE
#: folds frames but NEVER gives the file back, so a PASSIVE-only janitor cannot
#: bound the WAL by construction (2026-10-02: 30.8 GB; 2026-11-01: 157 MB was
#: already enough to make a persistence burst cost 140 s and trip the collector
#: watchdog).  2026-11-02: this wiring was LOST when the trunk's server.py won
#: the merge and the janitor went back to PASSIVE-only — the WAL reached 233 MB
#: with zero hygiene events in the journal.
WAL_HYGIENE_HARD_CAP_MB = float(
    os.environ.get("BLM_WAL_HYGIENE_HARD_CAP_MB", "2048"))
#: HARD ALERT bound: a WAL past this logs ``wal_hygiene_alert`` with its size,
#: far below the escalation cap, so growth is visible in the journal early.
WAL_HYGIENE_ALERT_MB = float(
    os.environ.get("BLM_WAL_HYGIENE_ALERT_MB", "256"))
#: How long the janitor's TRUNCATE pass may wait for a gap between writes.
#: The collector commits every few seconds, so a 5 s wait loses the exclusive
#: lock routinely (measured: copy complete, busy_flag=1, file unchanged).
WAL_HYGIENE_BUSY_TIMEOUT_MS = int(
    os.environ.get("BLM_WAL_HYGIENE_BUSY_TIMEOUT_MS", "15000"))
#: a live-flagged game with NO snapshot AND NO WS observation for this
#: long has left the source's live board — its authoritative final state
#: exists upstream, so reconcile it to ended.
GAME_SOURCE_EXPIRY_S = float(
    os.environ.get("BLM_GAME_SOURCE_EXPIRY_S", "180"))
#: RESULT RECONCILIATION worker cadence (directive 2026-09-23) — a game
#: that leaves the live market without a verified final is stamped
#: NEEDS_RECONCILIATION and its result is recovered from the PokerBet
#: results page (never treated as 'no result').  0 disables the worker.
RESULT_RECONCILE_INTERVAL_S = float(
    os.environ.get("BLM_RESULT_RECONCILE_INTERVAL_S", "300"))
#: games attempted per reconciliation pass (bounded Playwright work).
RESULT_RECONCILE_BATCH = int(
    os.environ.get("BLM_RESULT_RECONCILE_BATCH", "25"))
#: LIVE ALERT STATS recompute cadence (operator stats tab).  The stats
#: payload is a full-history scan (~10 s cold, dominated by the ~1.76M-row
#: snapshots group-by behind fingerprint_c5.q3_pace_reference), so it runs
#: on its OWN daemon thread and the /api/v4/stats route only ever reads the
#: last completed payload — a poll can never block on the scan.  0 disables
#: the worker (the route then reports 'unconfigured').  Read-only: it opens
#: both databases mode=ro and touches no gate, threshold or model input.
#:
#: The cadence is CHEAP: each tick first runs a ~6 ms change-detector
#: (settled count + last settled timestamp) and skips the scan entirely
#: unless a new game has settled.  The cohort can only move when one does,
#: so on a quiet box this costs ~6 ms/minute instead of ~10 s/minute.
STATS_INTERVAL_S = float(os.environ.get("BLM_STATS_INTERVAL_S", "60"))
#: Backstop age for the stats payload: rescan regardless at least this
#: often, so a change-detector miss can never leave the tab on a frozen
#: payload.  Applies even when no game has settled.
STATS_MAX_AGE_S = float(os.environ.get("BLM_STATS_MAX_AGE_S", "900"))
#: PAGE-CACHE TRIMMER cadence (2026-11-29 memory-cap incident).  The unit's
#: cgroup charges the page cache of every database page it reads, so scanning
#: a 35 GB pokerbet.db made it look like a ~250 MB/h leak: memory.current
#: climbed to the 5 GiB MemoryHigh and the process then wedged in
#: mem_cgroup_handle_over_high (D state, no OOM kill, Restart=always silent).
#: Measured decomposition at the wedge: anon 0.69 GB flat, file cache 3.03 GB.
#: The trimmer fadvise(DONTNEED)s the database files once memory.current
#: reaches CACHE_TRIM_RATIO of MemoryHigh, which returns the clean, reclaimable
#: pages without touching the heap (measured 3.76 GB -> 0.79 GB live).
#: 0 disables it.  See blm_v4/memory_hygiene.py.
CACHE_TRIM_INTERVAL_S = float(os.environ.get("BLM_CACHE_TRIM_INTERVAL_S", "180"))
#: Fraction of the unit's MemoryHigh at which the cache is released.  Below it
#: nothing happens, so the hot working set stays cached during normal running.
CACHE_TRIM_RATIO = float(os.environ.get("BLM_CACHE_TRIM_RATIO", "0.6"))
#: PACE REFERENCE worker cadence (empty-live-data fix, diagnostic
#: 2026-09-25).  Precomputes the competition pace + Q3 pace references on
#: its own thread so /api/v4/live never runs the minutes-long whole-table
#: GROUP BY on the request path.  A cheap MAX(rowid) change-detector
#: skips the scan unless a game/snapshot landed; a backstop age re-scans
#: regardless.  Read-only; no model input is touched.  0 disables the
#: worker (the API then computes inline — the pre-fix behavior).
PACE_REF_INTERVAL_S = float(os.environ.get("BLM_PACE_REF_INTERVAL_S", "60"))
#: Backstop age for the pace-reference payload (same rationale as
#: STATS_MAX_AGE_S).
PACE_REF_MAX_AGE_S = float(os.environ.get("BLM_PACE_REF_MAX_AGE_S", "900"))
#: LEAGUE AVERAGE LINE + per-game FIRST LINE (the trade's open_line).
#: Same shape as the pace references and for the same reason, measured
#: 2026-11-02: the inline computation is a ROW_NUMBER() window over every
#: row of ``clean_observations`` (5,227,704 rows on prod, 93.5 s measured),
#: and v4_live ran it on EVERY cache-miss build.  That payload is the
#: betting worker's ONLY input, so after a restart — cold cache — every
#: fast-lane pass timed out with ``rows: 0`` and auto-bet was blind for as
#: long as the cache could not warm (25 min observed).  Precomputing it off
#: the request path is the fix; 0 disables the worker (inline fallback).
LINE_REF_INTERVAL_S = float(os.environ.get("BLM_LINE_REF_INTERVAL_S", "60"))
#: Backstop age for the line-reference payload (same rationale as above).
LINE_REF_MAX_AGE_S = float(os.environ.get("BLM_LINE_REF_MAX_AGE_S", "900"))
#: Use the swarm feed that BACKS the PokerBet results page as the
#: authoritative result source (directive 2026-09-24).  The page renders a
#: list of games and carries no game id at all, so a DOM read can only guess
#: which game a score belongs to; the feed answers get_result_games{game_id}
#: exactly and returns a structured four-quarter score line.  Wired here, at
#: the composition root, so library defaults never open a network socket.
#: Set to 0 to fall back to the results-page DOM path.
RESULT_RECONCILE_SWARM = os.environ.get(
    "BLM_RESULT_RECONCILE_SWARM", "1") not in ("0", "false", "no", "")


def main() -> None:
    from pathlib import Path
    root = Path(_DATA_ROOT)          # runtime data (DBs/state)
    code_root = Path(_project_root)  # this checkout (code assets only)

    from blm_v2.telemetry.logging import setup_logging, get_logger
    setup_logging(environment=ENVIRONMENT)
    logger = get_logger("server")
    logger.info("blm_v2_initializing", environment=ENVIRONMENT, host=HOST, port=PORT)

    # ── TEMPORARY WAL PROBE (2026-11-26) ────────────────────
    # `kill -USR1 <pid>` dumps every live sqlite3 connection with an open
    # transaction plus the owning frame/thread, to name the reader that pins
    # the WAL checkpoint.  Probe only: delete blm_v4/wal_probe.py and this
    # block once identified.  BLM_WAL_PROBE=0 disables it.
    try:
        _probe_path = __import__("blm_v4.wal_probe", fromlist=["install"]).install(root)
        if _probe_path:
            logger.info("wal_probe_installed", path=str(_probe_path))
    except Exception:  # never let a diagnostic stop the server
        logger.warning("wal_probe_install_failed", exc_info=True)

    # ── Dependencies ─────────────────────────────────────────
    from blm_v2.timeseries.sqlite_fallback import SQLiteTimeSeries
    from blm_v2.storage.sqlite import SQLiteStorage
    from blm_v2.events.bus import EventBus
    from blm_v2.engine.blm_engine import BLMEngine as CoreEngine
    from blm_v2.engine.adapter import BlmEngineAdapter
    from blm_v2.collector.v1_adapter import V1CollectorAdapter
    from blm_v2.collector.scheduler import SnapshotScheduler
    from blm_v2.alerts.manager import AlertManager, Alert
    from blm_v2.analytics.line_tracker import LineTracker
    from blm_v2.analytics.historical import HistoricalEngine
    from blm_v2.analytics.under_timing import UnderTimingEngine

    ts = SQLiteTimeSeries(db_path=root / "blm_ts.db")
    storage = SQLiteStorage(db_path=root / "blm_v2.db")
    event_bus = EventBus()
    alerts = AlertManager()

    core_engine = CoreEngine()
    engine_adapter = BlmEngineAdapter(core_engine)
    collector = V1CollectorAdapter(headless=True)

    # ── LEGACY IN-SERVER COLLECTOR: honour the deployment switch ───────
    # 60-v1-collector-off.conf sets BLM_V1_COLLECTOR=0 because the standalone
    # blm-collector.service owns capture.  Nothing READ that variable, so the
    # legacy Playwright collector started anyway: its restart loop
    # ("Collector session ended unexpectedly — restarting in 5.0s") and its
    # browser teardown are what blocked every shutdown past TimeoutStopSec and
    # got the process SIGKILLed — which orphaned a claimed 220 R bet on
    # 2026-11-02.  The adapter object is still constructed (the scheduler
    # holds it) but it is neither started nor stopped when the switch is off.
    V1_COLLECTOR_ENABLED = (os.environ.get("BLM_V1_COLLECTOR", "1")
                            .strip().lower() not in ("0", "false", "no", "off"))

    class _NoLegacyCollector:
        """Stand-in used when the legacy collector is switched off.

        The scheduler's tick calls ``collector.start()`` whenever
        ``is_running`` is False, so skipping the server-side start() is not
        enough — the first tick launches the browser anyway, its session loop
        then restarts itself every 5 s, and the shutdown joins can never
        finish inside TimeoutStopSec.  Reporting running-with-no-snapshot is
        the switch's intent: capture belongs to blm-collector.service.
        """

        is_running = True
        latest_snapshot = None

        def start(self) -> None:
            return None

        def stop(self, timeout=None) -> bool:
            return True

    # ── OLV/CLV + Historical + UNDER timing ──────────────────────
    line_tracker = LineTracker()
    historical_engine = HistoricalEngine(db_path=root / "blm_ts.db")
    under_timing_engine = UnderTimingEngine(historical_engine)

    # Adapter: scheduler calls emit(type_str, dict), EventBus expects BlmEvent
    class _SchedulerEventBus:
        async def emit(self, event_type: str, data: dict) -> None:
            logger.debug("scheduler_event", type=event_type)

    scheduler = SnapshotScheduler(
        collector=(collector if V1_COLLECTOR_ENABLED else _NoLegacyCollector()),
        ts_db=ts,
        engine=engine_adapter,
        event_bus=_SchedulerEventBus(),
        tick_s=20.0,
        line_tracker=line_tracker,
        under_timing_engine=under_timing_engine,
    )

    # ── Register event handlers ──────────────────────────────
    from blm_v2.models.events import BlmEvent

    # ── Create FastAPI app ───────────────────────────────────
    from blm_v2.api.v2_fastapi import create_v2_app
    app = create_v2_app()

    # ── Mount dashboard sub-app ─────────────────────────────
    from blm_v2.dashboard.server import create_dashboard_app
    app.mount("/dashboard", create_dashboard_app())

    # ── BLM V4 PokerBet pipeline API (classification-aware) ──
    from blm_v4.api import router as v4_router
    from blm_v4.api import (configure_stats, configure_pace_reference_worker,
                            configure_line_reference_worker)
    app.include_router(v4_router)

    # ── PACE REFERENCE worker (empty-live-data fix, diagnostic
    # 2026-09-25) ─────────────────────────────────────────────
    # v4_live consumed the competition pace + Q3 pace references INLINE
    # per request; the Q3 reference is a whole-table GROUP BY over the
    # ~2M-row snapshots table (minutes on the production DB), so every
    # cache-miss poll hung the sync worker pool and the dashboard froze
    # on its placeholders.  Mirroring StatsWorker, this daemon thread
    # precomputes BOTH references off the request path and publishes
    # them to blm_v4.api; v4_live reads the last completed payload and
    # never computes one.  Read-only over blm_pokerbet.db; no gate,
    # threshold, alert or model input is touched — only WHERE the same
    # numbers are computed moves.  0 disables it (the API wrappers then
    # fall back to inline computation — the pre-fix behavior).
    pace_ref_worker = None
    if PACE_REF_INTERVAL_S > 0:
        from blm_v4.api import _publish_pace_references
        from blm_v4.live_analytics.pace_reference_worker import (
            PaceReferenceWorker)
        pace_ref_worker = PaceReferenceWorker(
            root / "blm_pokerbet.db",
            interval_s=PACE_REF_INTERVAL_S,
            max_age_s=PACE_REF_MAX_AGE_S,
            log=logger,
            consumer=_publish_pace_references)
        configure_pace_reference_worker(pace_ref_worker)
        app.state._pace_ref_worker = pace_ref_worker

    # ── LEAGUE AVERAGE LINE + FIRST-LINE worker ─────────────────────
    # v4_live also needs, per served game, its FIRST-captured live total line
    # and the competition's mean of those (the trade's open_line /
    # league_avg_line).  That inline computation is a ROW_NUMBER() window
    # over all 5.2M clean_observations — 93.5 s measured 2026-11-02 — and it
    # ran on EVERY payload build.  Because that payload is the betting
    # worker's ONLY input, a cold cache left the fast lane timing out
    # (``rows: 0``) indefinitely.  Same fix as the pace references: compute
    # off the request path, publish the last completed pair, fail CLOSED
    # (empty) while warming.  Read-only; 0 disables it.
    line_ref_worker = None
    if LINE_REF_INTERVAL_S > 0:
        from blm_v4.api import _publish_line_reference
        from blm_v4.live_analytics.line_reference_worker import (
            LineReferenceWorker)
        line_ref_worker = LineReferenceWorker(
            root / "blm_metrics_clean.db",
            root / "blm_pokerbet.db",
            interval_s=LINE_REF_INTERVAL_S,
            max_age_s=LINE_REF_MAX_AGE_S,
            log=logger,
            consumer=_publish_line_reference).start()
        configure_line_reference_worker(line_ref_worker)
        app.state._line_ref_worker = line_ref_worker

    # ── CGROUP PAGE-CACHE TRIMMER (memory-cap incident 2026-11-29) ──
    # The two production databases are 35 GB and 9.9 GB; every page the
    # workers read for their scans is charged to THIS unit's cgroup as clean
    # ``inactive_file``.  Unchecked, memory.current climbs to MemoryHigh and
    # the process thrashes there instead of finishing its scan — the wedge
    # that took the API down for 2 h on 2026-11-29 while the unit still said
    # ``active``.  The trimmer releases that cache (fadvise DONTNEED) only
    # once the cgroup is at CACHE_TRIM_RATIO of its ceiling.  Read-only and
    # unprivileged; it touches no database, gate or model input.
    cache_trimmer = None
    if CACHE_TRIM_INTERVAL_S > 0:
        from blm_v4.memory_hygiene import CacheTrimmer
        cache_trimmer = CacheTrimmer(
            [root / "blm_pokerbet.db", root / "blm_metrics_clean.db"],
            interval_s=CACHE_TRIM_INTERVAL_S,
            threshold_ratio=CACHE_TRIM_RATIO,
            log=logger)
        app.state._cache_trimmer = cache_trimmer

    # ── LIVE ALERT STATS worker (operator stats tab) ─────────
    # Recomputes the stats payload on its own daemon thread so the
    # /api/v4/stats route never scans on the request path.  READ-ONLY over
    # both databases; no gate, threshold, trigger or model input is touched
    # (fingerprints stay RECORDED context, the alert window is REPORTED not
    # enforced).  0 disables it.
    stats_worker = None
    if STATS_INTERVAL_S > 0 and os.environ.get("BLM_STATS_WORKER","1").strip().lower() not in ("0","false","no","off"):
        from blm_v4.live_analytics.fingerprint_stats import StatsWorker
        stats_worker = StatsWorker(
            root / "blm_pokerbet.db",
            root / "blm_metrics_clean.db",
            interval_s=STATS_INTERVAL_S,
            max_age_s=STATS_MAX_AGE_S,
            log=logger)
        configure_stats(stats_worker)
        app.state._stats_worker = stats_worker

    # ── AUTO-BETTING execution layer (directive 2026-09-21) ──
    # DRY_RUN by default; the kill switch persists OFF; credentials
    # are read from the environment at runtime only and are never
    # logged, served or stored.  The worker evaluates the SAME live
    # payload the dashboard consumes and can only ADD an execution
    # ledger — the alert logic itself is untouched.
    from blm_v4.betting.api import configure_betting, router as betting_router
    from blm_v4.betting.config import BettingConfig
    from blm_v4.betting.store import BettingStore
    from blm_v4.betting.worker import BettingWorker
    betting_cfg = BettingConfig.from_env(root)
    betting_store = BettingStore(betting_cfg.db_path)
    # ── STARTUP HYGIENE (2026-11-02) ─────────────────────────────────
    # A claim row is written BEFORE the provider call, so a process killed
    # between claim and result leaves SUBMITTING/PENDING/RECONCILING forever.
    # Measured: systemd's 15 s TimeoutStopSec SIGKILLed a restart 10 s after a
    # 220 R claim (tick error in the legacy in-server collector blocked the
    # shutdown joins), and the row sat in SUBMITTING with no result.  Nothing
    # owns those rows now, so reap them at startup — before any worker can
    # read them as "money in play".
    try:
        _started_utc = datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        _reaped = betting_store.reap_orphans(started_at_utc=_started_utc)
        if _reaped:
            logger.warning(
                "bet_orphans_reaped count=%d executions=%s",
                len(_reaped), [r["execution_id"] for r in _reaped])
    except Exception:
        logger.exception("bet_orphan_reap_failed")
    configure_betting(betting_store, betting_cfg)
    app.include_router(betting_router)

    # ── BLM ASSISTANT — read-only Q&A over the platform ───────────────
    # Mounted under the same global auth middleware as everything else in
    # /api/v4, so only signed-in dashboard users reach it.  The tools it
    # exposes are read-only by construction (mode=ro SQLite connections).
    from blm_v4.assistant.api import router as assistant_router
    app.include_router(assistant_router)

    # ── LIVE SLATE + stake view (operator directive 2026-11-02) ───────
    # The dashboard's SLATE tab renders /static/candidates.html, which reads
    # these two routes.  Both are read-only and both report the ENGINE's own
    # numbers: every leg comes from blm_v4.betting.fast_lane.legs, the same
    # function the served under_alert_exec_armed flag composes, so the board
    # cannot drift from what the executor enforces.
    from blm_v4.betting.slate import cached_slate

    @app.get("/api/slate", include_in_schema=False)
    def api_slate(lookback_s: float = 120.0):
        # JSONResponse, not dict: FastAPI serialises a returned dict ON THE EVENT
        # LOOP, and a slow serialisation there freezes every other request —
        # measured 2026-11-02, a 20 s stall with /healthz timing out.  Encoding
        # here runs in the threadpool instead.
        from fastapi.responses import JSONResponse as _JSON
        try:
            payload = cached_slate(root / "blm_pokerbet.db",
                                   root / "blm_metrics_clean.db",
                                   lookback_s=lookback_s)
        except Exception as exc:                  # never 500 the poll loop
            payload = {"error": f"{type(exc).__name__}: {exc}"[:300]}
        return _JSON(payload)

    @app.get("/api/projection_errors", include_in_schema=False)
    def api_projection_errors():
        """Per-game projection vs final — the board's live accuracy tracker.

        Reads the same live slate the SLATE tab renders, keeps the last
        projection shown per game, and settles it against the clean DB's
        final total.  JSONResponse for the same reason as /api/slate: keep
        the encode off the event loop.  Never raises — a tracker failure
        returns ``ok: False`` rather than 500ing the poll.
        """
        from fastapi.responses import JSONResponse as _JSON
        from blm_v4.projection_tracker import observe
        return _JSON(observe(root / "blm_pokerbet.db",
                             root / "blm_metrics_clean.db"))

    @app.get("/api/betting", include_in_schema=False)
    def api_betting():
        """Unit, ladder rung and the stake it implies, plus the last ledger row."""
        import sqlite3 as _sqlite3
        from blm_v4.betting import ladder as _ladder
        from blm_v4.betting import settlement as _settle
        out: dict = {"ok": False}
        try:
            unit = betting_store.get_unit_price()
            depth = _ladder.depth(betting_store.get_config("ladder_wins", "0"))
            rung = _settle.current_rung(betting_store.db_path, depth,
                                        unit_price=unit) if depth else 1
            units = _ladder.stake_units(rung, 1.0)
            pending = _settle.pending_bets(betting_store.db_path,
                                           unit_price=unit) if depth else []
            in_flight = [p for p in pending if p["reason"] == "no_result_row"]
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]}
        last = None
        today = {"bets": 0, "staked": 0.0}
        try:
            c = _sqlite3.connect(f"file:{root / 'blm_betting.db'}?mode=ro",
                                 uri=True, timeout=10)
            c.row_factory = _sqlite3.Row
            try:
                row = c.execute(
                    "SELECT id, game_id, status, stake_amount, price, created_at,"
                    "       provider_ref, error_code FROM bet_executions"
                    " ORDER BY id DESC LIMIT 1").fetchone()
                last = dict(row) if row is not None else None
                t = c.execute(
                    "SELECT COUNT(*) n, COALESCE(SUM(stake_amount),0) amt"
                    "  FROM bet_executions WHERE day_utc = date('now')").fetchone()
                today = {"bets": int(t["n"]), "staked": round(float(t["amt"]), 2)}
            finally:
                c.close()
        except _sqlite3.Error:
            pass
        from fastapi.responses import JSONResponse as _JSON
        return _JSON({
            "ok": True,
            "auto_bet": betting_store.is_enabled(),
            "unit_price": unit,
            "ladder_depth": depth,
            "ladder_mode": _ladder.mode(),
            "ladder_factor": _ladder.factor(),
            "rung": rung,
            "stake_units": units,
            "next_stake": round(units * unit, 2) if (units and unit) else None,
            "ladder_pending": bool(in_flight),
            "ladder_pending_bets": len(in_flight),
            "ladder_pending_oldest_at_utc":
                in_flight[0]["submitted_at_utc"] if in_flight else None,
            "ladder_unprovable_bets": len(pending) - len(in_flight),
            "max_stake_per_bet": betting_cfg.max_stake_per_bet,
            "today": today,
            "last": last,
        })
        # same reason as /api/slate: keep the encode off the event loop


    # ── Operator dashboard at the root ───────────────────────
    # http://<host>:2262/ is the live analytics terminal;
    # /api/v2/live and /api/v4/* remain the API/debug endpoints.
    from fastapi.staticfiles import StaticFiles
    from fastapi.responses import FileResponse
    from blm_v4.dashboard.asset_cache import NoCacheStaticFiles, NO_CACHE
    _dashboard_static = code_root / "blm_v4" / "dashboard" / "static"
    if _dashboard_static.is_dir():
        # no-cache (with the ETag) so a deploy can never be masked by a
        # browser reusing a stale bundle — see blm_v4/dashboard/asset_cache.py
        app.mount(
            "/static",
            NoCacheStaticFiles(directory=str(_dashboard_static)),
            name="blm_operator_dashboard",
        )

        @app.get("/", include_in_schema=False)
        async def operator_dashboard():
            return FileResponse(str(_dashboard_static / "index.html"),
                                headers={"Cache-Control": NO_CACHE})
    else:
        logger.warning("operator dashboard static dir missing: %s", _dashboard_static)

    # ── AUTHENTICATION (BLM login + session layer) ───────────
    # ADDITIVE: adds an ASGI guard + the /login page + /api/auth/*.
    # The guard is the single gate for every non-public route (pages, API
    # and the /ws handshake), so protection cannot be bypassed by calling a
    # URL directly.  Sessions live in their own SQLite database
    # (blm_auth.db); no table in any analytics/betting database is touched.
    from blm_v4.auth import install as install_auth
    _auth_state = install_auth(app, root, logger=logger)

    @app.get("/healthz", include_in_schema=False)
    async def healthz():
        """Public liveness probe (no data, no internals)."""
        return {"status": "ok",
                "service": "blm",
                "auth": bool(_auth_state.get("enabled")),
                "users": _auth_state.get("users", 0)}

    # ── Wire deps into global state for API endpoints ────────
    from blm_v2.api.dependencies import wire_dependencies
    wire_dependencies(
        ts_interface=ts,
        storage_interface=storage,
        event_bus=event_bus,
        blm_engine=engine_adapter,
    )

    # ── Lifespan handlers ────────────────────────────────────
    @app.on_event("startup")
    async def start_pipeline():
        if V1_COLLECTOR_ENABLED:
            logger.info("collector_starting")
            collector.start()
        else:
            logger.info("collector_skipped_legacy_v1 "
                        "(BLM_V1_COLLECTOR=0 — blm-collector.service owns capture)")
        logger.info("scheduler_starting")
        # The scheduler's ticks are LONG SYNCHRONOUS work (SQLite reads,
        # json_extract scans in the historical layer).  Running that
        # coroutine on the uvicorn event loop blocked every HTTP request
        # for seconds per tick (dashboard polls never completing — the
        # page froze on its initial state).  Give it its own loop/thread:
        # the API event loop stays responsive.
        def _run_scheduler():
            asyncio.run(scheduler.run())
        thread = threading.Thread(target=_run_scheduler,
                                  name="blm-scheduler", daemon=True)
        thread.start()
        app.state._scheduler_thread = thread

        # ── Projection accuracy scorecard (persisted, quality-gated) ──
        # The scorecard run is a long synchronous SQLite workload (1-3 min
        # over blm_pokerbet.db, per-section write transactions).  Running
        # it inline on the event loop starved /api/v2/* responses (16-40s+
        # timeouts), the 20s snapshot scheduler (missed ticks), and the V1
        # Playwright thread (GIL), while its long write-lock windows locked
        # the V4 collector out of the same DB ("database is locked" storms
        # that made the collector relaunch healthy browsers).  Run it in a
        # worker thread: the event loop stays responsive and the V4
        # collector's busy-timeout can wait out the lock windows.
        async def _scorecard_loop():
            from blm_v4.scorecard import Scorecard
            sc = Scorecard(root / "blm_pokerbet.db")
            while True:
                try:
                    t0 = time.monotonic()
                    logger.info("scorecard_run_start")
                    stats = await asyncio.to_thread(sc.run)
                    logger.info(
                        "scorecard_run",
                        elapsed_s=round(time.monotonic() - t0, 1),
                        **stats,
                    )
                except Exception:
                    logger.exception("scorecard_run_failed")
                # TEMPORAL-FRESHNESS FIX (audit 2026-09-16 §7): the scorecard
                # is a MINUTES-long synchronous workload (observed 6,446s —
                # 1h47m).  The old 60s sleep made runs back-to-back, holding
                # CPU at load ~17 on 8 cores and stretching /api/v4/live
                # polls past the dashboard's 15s freshness window — the
                # exact mechanism that showed STALE while the collector
                # heartbeat stayed green, and that delayed game_finished
                # reconciliation past game end.  A full poll-cycle gap
                # between runs lets the event loop drain; it does NOT gate
                # reconciliation (that has its own thread below) and it
                # never touches alert thresholds or model inputs.
                await asyncio.sleep(SCORECARD_INTER_RUN_GAP_S)

        app.state._scorecard_task = asyncio.create_task(_scorecard_loop())

        # ── game_finished reconciliation (audit 2026-09-16 §7) ───────────
        # A small, dedicated worker that reconciles the games-table status
        # against the authoritative source evidence INDEPENDENT of the
        # scorecard workload: a game whose WS/DOM stream has gone quiet
        # past the source-expiry bound has left the provider's live board —
        # mark it ended so under_alert_eligibility flips game_finished and
        # ACTIVE alerts close promptly, without waiting minutes for a
        # scorecard gap.  Read-mostly: one small UPDATE per detection, no
        # second collector, no snapshot writes, no re-derivation of any
        # model input.
        def _game_finished_reconciler():
            import sqlite3 as _sq
            import time as _t
            while True:
                try:
                    dbp = root / "blm_pokerbet.db"
                    conn = _sq.connect(f"file:{dbp}", uri=True, timeout=30)
                    conn.row_factory = _sq.Row
                    try:
                        cutoff = (datetime.now(timezone.utc)
                                  - timedelta(seconds=GAME_SOURCE_EXPIRY_S))
                        cut = cutoff.strftime("%Y-%m-%dT%H:%M:%S")
                        rows = conn.execute(
                            """SELECT g.id, g.source_game_id FROM games g
                               WHERE g.status = 'live'
                                 AND g.last_seen_at < ?
                                 AND NOT EXISTS (
                                     SELECT 1 FROM snapshots s
                                     WHERE s.source_game_id = g.source_game_id
                                       AND s.captured_at >= ?)
                                 AND NOT EXISTS (
                                     SELECT 1 FROM market_observations mo
                                     WHERE mo.source_game_id =
                                           g.source_game_id
                                       AND mo.captured_at >= ?)""",
                            (cut, cut, cut)).fetchall()
                        for r in rows:
                            conn.execute(
                                "UPDATE games SET status='ended' WHERE id=?",
                                (r["id"],))
                            logger.info("game_finished_reconciled",
                                        game_id=r["source_game_id"])
                        if rows:
                            conn.commit()
                    finally:
                        conn.close()
                except Exception:
                    logger.exception("game_finished_reconcile_failed")
                _t.sleep(RECONCILER_INTERVAL_S)

        reconciler = threading.Thread(
            target=_game_finished_reconciler,
            name="blm-game-finished-reconciler", daemon=True)
        reconciler.start()
        app.state._reconciler_thread = reconciler

        # ── DEDICATED SETTLE WORKER (directive 2026-09-19) ────────────
        # A small dedicated settlement thread, the sibling of the
        # game_finished reconciler above: its ONLY responsibility is to
        # detect newly-ended games and compute/update game_results every
        # 30–60 s, so the resulting UNDER/OVER/PUSH verdict reaches the
        # frontend promptly instead of waiting for the scorecard gap.
        # Settlement semantics are REUSED verbatim from the scorecard
        # (same quality gate, same OK/UNKNOWN rule, same upsert) — no
        # alert threshold, gate, trigger or classification logic is
        # touched, and the 4-hour full-history sweep is UNTOUCHED.
        from blm_v4.settle_worker import SettleWorker
        settle_worker = SettleWorker(
            root / "blm_pokerbet.db", interval_s=SETTLE_INTERVAL_S,
            betting_db_path=betting_cfg.db_path)
        settle_worker.start()
        app.state._settle_worker = settle_worker
        logger.info("settle_worker_started", interval_s=SETTLE_INTERVAL_S)

        # ── WAL HYGIENE worker (incident 2026-09-29, open item 1) ────
        # The sibling janitor: stat-gates the WAL file and, when it has
        # grown past WAL_HYGIENE_THRESHOLD_MB, runs one
        # wal_checkpoint(PASSIVE) — the only mode that never waits on
        # readers/writers, so a pass can never add lock pressure to the
        # pipeline it is protecting.  No table is read or written; the
        # scorecard is not imported; failure is logged and retried on
        # the next tick.  0 disables the worker.
        if WAL_HYGIENE_INTERVAL_S > 0:
            from blm_v4.wal_hygiene import WalHygieneWorker
            wal_hygiene_worker = WalHygieneWorker(
                root / "blm_pokerbet.db",
                interval_s=WAL_HYGIENE_INTERVAL_S,
                threshold_mb=WAL_HYGIENE_THRESHOLD_MB,
                hard_cap_mb=WAL_HYGIENE_HARD_CAP_MB,
                alert_mb=WAL_HYGIENE_ALERT_MB,
                busy_timeout_ms=WAL_HYGIENE_BUSY_TIMEOUT_MS)
            wal_hygiene_worker.start()
            app.state._wal_hygiene_worker = wal_hygiene_worker
            logger.info("wal_hygiene_worker_started",
                        interval_s=WAL_HYGIENE_INTERVAL_S,
                        threshold_mb=WAL_HYGIENE_THRESHOLD_MB,
                        hard_cap_mb=WAL_HYGIENE_HARD_CAP_MB,
                        alert_mb=WAL_HYGIENE_ALERT_MB)

        # ── PACE REFERENCE worker (empty-live-data fix) ───────────────
        # Started early: its FIRST scan is the expensive one (the Q3
        # whole-table GROUP BY), and until it lands /live serves empty
        # references (warmup).  Read-only; publishing is a dict swap.
        if pace_ref_worker is not None:
            pace_ref_worker.start()
            logger.info("pace_ref_worker_started",
                        interval_s=PACE_REF_INTERVAL_S)

        # ── RESULT RECONCILIATION WORKER (directive 2026-09-23) ──────
        # A disappearing live market is NOT evidence that a game has no
        # result: ended games without a verified final are stamped
        # NEEDS_RECONCILIATION and their result is recovered from the
        # PokerBet results page (verified against the canonical game
        # record before it is ever written).  Bounded, idempotent, and
        # forbidden from overwriting an OK verdict; conflicts are
        # flagged, never silently overwritten.  0 disables the worker.
        if RESULT_RECONCILE_INTERVAL_S > 0:
            from blm_v4.result_reconciler import ResultReconcilerWorker
            swarm = None
            if RESULT_RECONCILE_SWARM:
                try:
                    from blm_v4.swarm_results import SwarmResultsClient
                    swarm = SwarmResultsClient(log=logger)
                    logger.info("result_reconciler_source",
                                source="swarm_feed")
                except Exception:
                    logger.exception("swarm_client_unavailable")
            result_reconciler = ResultReconcilerWorker(
                root / "blm_pokerbet.db",
                interval_s=RESULT_RECONCILE_INTERVAL_S,
                batch_limit=RESULT_RECONCILE_BATCH,
                betting_db_path=betting_cfg.db_path,
                swarm=swarm)
            result_reconciler.start()
            app.state._result_reconciler = result_reconciler
            logger.info("result_reconciler_started",
                        interval_s=RESULT_RECONCILE_INTERVAL_S,
                        batch=RESULT_RECONCILE_BATCH,
                        swarm=bool(swarm))

        # ── AUTO-BETTING WORKER (directive 2026-09-21) ─────────────
        # DRY_RUN by default; the persisted kill switch defaults OFF.
        # The worker evaluates the SAME /api/v4/live payload the dashboard
        # consumes and can only ADD execution-ledger rows — the alert
        # logic is untouched.  Credentials are read from the environment
        # at runtime only; nothing is logged or stored.
        _betting_payload_cache = {"at": 0.0, "games": []}
        _betting_payload_lock = threading.Lock()

        def _live_games_for_betting() -> list:
            """The current /api/v4/live games list, computed in-process
            (the same authority the dashboard renders).  Failure-isolated:
            an error yields [] and the worker simply finds no candidates —
            never a stale evaluation. The bounded four-second shared cache
            prevents the UI state endpoint from multiplying full live scans."""
            now = time.monotonic()
            with _betting_payload_lock:
                if now - _betting_payload_cache["at"] < 4.0:
                    return _betting_payload_cache["games"]
            from blm_v4.api import v4_live as _v4_live
            _err = None
            try:
                games = (_v4_live(classification=None).get("games") or [])
            except Exception as _e:
                _err = f"{type(_e).__name__}: {_e}"[:200]
                games = []
            if _err is not None or not games:
                # VISIBILITY (2026-10-08): this list is the betting worker's
                # ONLY input, so a swallowed error or an empty payload here is
                # indistinguishable downstream from "no candidates" — that
                # ambiguity hid a stale/empty feed for hours.  Throttled to
                # once a minute so the 4-second cache cannot spam the journal.
                if now - getattr(_live_games_for_betting, "_last_warn", 0.0) > 60.0:
                    _live_games_for_betting._last_warn = now
                    logger.warning("betting_payload_unusable",
                                   games=len(games), error=_err)
            with _betting_payload_lock:
                _betting_payload_cache.update(at=time.monotonic(), games=games)
            return games

        # Expose the same authoritative in-process game view to the
        # read-only eligibility endpoint and the manual Total validator.
        configure_betting(betting_store, betting_cfg,
                          live_payload_fn=_live_games_for_betting)

        betting_worker = BettingWorker(
            betting_cfg, betting_store, _live_games_for_betting,
            poll_interval_s=5.0)
        betting_worker.start()
        app.state._betting_worker = betting_worker
        logger.info("betting_worker_started",
                    dry_run=betting_cfg.dry_run,
                    enabled=betting_store.is_enabled())

        # ── FAST LANE: decide on FRESH rows, not the 90-190 s payload ──
        # The poll worker above reads _live_games_for_betting(), whose build is
        # cached (BLM_LIVE_CACHE_TTL_S), so a qualifying state that lasts a few
        # seconds is invisible to it.  This lane re-applies the SAME trade legs
        # to the newest clean_observations rows and hands the result to the
        # SAME executor/store, so the gates, limits and one-bet-per-game rule
        # are unchanged.  It builds its OWN provider on its own thread because
        # Playwright sync objects are thread-affine.  FAST_LANE_ENABLED=0 off.
        # Restored 2026-11-02: the trunk merge 6a52c1c took server.py from the
        # production side and silently dropped this wiring; the worker module
        # stayed on disk and never started.
        if str(os.environ.get("FAST_LANE_ENABLED", "1")).strip().lower() \
                not in ("0", "false", "no", "off", ""):
            try:
                from blm_v4.betting.fast_lane import FastLaneWorker
                fast_lane = FastLaneWorker(
                    prod_db_path=root / "blm_pokerbet.db",
                    clean_db_path=root / "blm_metrics_clean.db",
                    cfg=betting_cfg, store=betting_store,
                    interval_s=float(
                        os.environ.get("FAST_LANE_INTERVAL_S", "3")),
                    lookback_s=float(
                        os.environ.get("FAST_LANE_LOOKBACK_S", "120")),
                    stale_attempts=int(
                        os.environ.get("FAST_LANE_STALE_ATTEMPTS", "3")),
                    log=logger.info)
                fast_lane.start()
                app.state._fast_lane = fast_lane
                # the SIGNED-IN balance lives on the lane's provider (Playwright
                # is thread-affine) — hand the API a read-only accessor so the
                # status surface reports the real number instead of null.
                # LOCAL import: configure_betting is imported further up in a
                # DIFFERENT function scope, so relying on it here would raise
                # NameError and take the fast lane down with it.
                from blm_v4.betting.api import configure_betting as _cfg_bet
                _cfg_bet(betting_store, betting_cfg,
                         balance_fn=fast_lane.balance)
                logger.info("fast_lane_started",
                            interval_s=fast_lane.interval_s,
                            lookback_s=fast_lane.lookback_s,
                            stale_attempts=fast_lane.stale_attempts,
                            dry_run=betting_cfg.dry_run)
            except Exception:
                logger.exception("fast_lane_start_failed")

        # ── LIVE ALERT STATS worker ───────────────────────────────────
        # Started LAST of the workers: it is read-only and its first scan is
        # a ~10 s full-history read, so it must never delay the pipeline
        # (collector, scheduler, settlement, reconciliation, betting) coming
        # up.  It computes on its own thread and /api/v4/stats serves the
        # last completed payload, reporting 'warming' until the first lands.
        if stats_worker is not None:
            stats_worker.start()
            logger.info("stats_worker_started", interval_s=STATS_INTERVAL_S)
        if cache_trimmer is not None:
            cache_trimmer.start()
            logger.info("cache_trimmer_started",
                        interval_s=CACHE_TRIM_INTERVAL_S,
                        threshold_ratio=CACHE_TRIM_RATIO)

        # ── PROJECTION ERROR tracker sampler ─────────────────────────
        # One cheap read of the live slate every 20 s keeps a per-game
        # record of the projection the board showed, and settles it against
        # the final once the game ends.  Without a sampler the history would
        # only cover the minutes someone had the SLATE tab open, so a game
        # that finished overnight would never be graded.  Read-only on both
        # databases; writes only its own state JSON.
        _pt_interval_s = float(
            os.environ.get("PROJECTION_TRACKER_INTERVAL_S", "20"))
        if _pt_interval_s > 0:
            def _projection_tracker_loop():
                from blm_v4.projection_tracker import observe
                while True:
                    try:
                        observe(root / "blm_pokerbet.db",
                                root / "blm_metrics_clean.db")
                    except Exception:
                        logger.exception("projection_tracker_pass_failed")
                    time.sleep(_pt_interval_s)
            threading.Thread(target=_projection_tracker_loop,
                             name="blm-projection-tracker",
                             daemon=True).start()
            logger.info("projection_tracker_started",
                        interval_s=_pt_interval_s)
        logger.info("pipeline_started")

    @app.on_event("shutdown")
    async def stop_pipeline():
        await scheduler.stop()
        thread = getattr(app.state, "_scheduler_thread", None)
        if thread and thread.is_alive():
            thread.join(timeout=25)
        # the reconciler is daemon=True and its loop sleeps — the join is a
        # formality that keeps shutdown ordering explicit
        recthread = getattr(app.state, "_reconciler_thread", None)
        if recthread and recthread.is_alive():
            recthread.join(timeout=2)
        settle_worker = getattr(app.state, "_settle_worker", None)
        if settle_worker is not None:
            settle_worker.stop(timeout=2)
        wal_hygiene_worker = getattr(app.state, "_wal_hygiene_worker", None)
        if wal_hygiene_worker is not None:
            wal_hygiene_worker.stop(timeout=2)
        result_reconciler = getattr(app.state, "_result_reconciler", None)
        if result_reconciler is not None:
            result_reconciler.stop(timeout=2)
            try:
                result_reconciler.reconciler._fetcher.close()
            except Exception:
                pass
        fast_lane = getattr(app.state, "_fast_lane", None)
        if fast_lane is not None:
            fast_lane.stop(timeout=2)
        betting_worker = getattr(app.state, "_betting_worker", None)
        if betting_worker is not None:
            betting_worker.stop(timeout=2)
        stats_worker_obj = getattr(app.state, "_stats_worker", None)
        if stats_worker_obj is not None:
            stats_worker_obj.stop(timeout=2)
        cache_trimmer_obj = getattr(app.state, "_cache_trimmer", None)
        if cache_trimmer_obj is not None:
            cache_trimmer_obj.stop(timeout=2)
        pace_ref_worker = getattr(app.state, "_pace_ref_worker", None)
        if pace_ref_worker is not None:
            pace_ref_worker.stop(timeout=2)
        line_ref_worker_obj = getattr(app.state, "_line_ref_worker", None)
        if line_ref_worker_obj is not None:
            line_ref_worker_obj.stop(timeout=2)
        sct = getattr(app.state, "_scorecard_task", None)
        if sct and not sct.done():
            sct.cancel()
            try: await sct
            except asyncio.CancelledError: pass
        if V1_COLLECTOR_ENABLED:
            collector.stop()
        logger.info("pipeline_stopped")
    # ── Start uvicorn ────────────────────────────────────────
    import uvicorn
    uvicorn.run(
        app,
        host=HOST,
        port=PORT,
        reload=RELOAD,
        log_level="info" if ENVIRONMENT == "development" else "warning",
        access_log=False,
    )


if __name__ == "__main__":
    main()
