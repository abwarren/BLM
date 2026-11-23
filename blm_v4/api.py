"""
BLM V4 — PokerBet Pipeline API (dashboard data source).

Serves the classification-aware live view the operator dashboard renders:

    GET /api/v4/status   — collector heartbeat + DB freshness (per class)
    GET /api/v4/live     — every live/recent CLEAN game with latest market
                            state, observed scoring-rate analytics and the
                            snapshot history needed for charts
    GET /api/v4/games    — all known games (summary)
    GET /api/v4/history/{game_id} — full snapshot history for one game
    GET /api/v4/game/{game_id}    — single-game detail (live + history +
                            timeline events)

Everything is read from the SAME ``blm_pokerbet.db`` the collector writes
(read-only URI connection, WAL-safe).  No new pipeline, no duplicated
storage — classification, identity and snapshots are the collector's own.

Live-state objects are DESCRIPTIVE ONLY (prediction generation frozen
during the clean-data accumulation phase): observed score/clock/period,
market total line + freshness, Pts/min + required Pts/min + pace gap,
recent pace and acceleration from the clean trajectory layer, and the
momentum scoring-rate index.  No model expected-total / edge /
probability / confidence / signal / trap fields are emitted from the
live view; historical prediction and market-vs-fair records remain
reachable only through the explicit audit sections.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query

from blm_v4.clean_store import clean_store_for
from blm_v4.classifications import normalize_betual_team
from blm_v4.clean_boundary import (CLEAN, CLEAN_DATA_EPOCH, LEGACY,
                                   game_data_quality, is_clean_ts)
from blm_v4.event_parser import select_total_market
from blm_v4.live_analytics.league import PROVIDERS
from blm_v4.live_analytics.historical_context import (
    ANALYTICAL_MIN_REMAINING_MINUTES)
from blm_v4.live_analytics.score_provability import (
    alert_eligibility_with_score,
)
from blm_v4.live_analytics.under_alert import (
    checkpoint_for,
    q3_break_snapshot,
    under_alert_eligibility,
    under_alert_state,
)
from blm_v4.trade_window import (PACE_BELOW, TRADE_EXEC_MIN_PRICE,
                                 TRADE_MAX_PROGRESS_PCT,
                                 TRADE_MIN_PACE_RATIO,
                                 TRADE_MIN_PROGRESS_PCT,
                                 TRADE_MIN_SCORED_POINTS,
                                 TRADE_MIN_UNDER_PRICE,
                                 exec_alert_reason,
                                 exec_shortfall_reason,
                                 execution_window_reason,
                                 line_age_reason,
                                 score_reason, trade_competition_reason,
                                 trade_move_reason, exec_price_reason)

# ── NAMED TRADE COHORTS (TC-*), operator directive 2026-10-23: an alert must
# carry the NAME of the cohort it belongs to.  Thin resolver over the same
# constants; never a second gate (see blm_v4/trade_cohorts.py).
from blm_v4.trade_cohorts import resolve_cohort

from blm_v4.live_analytics.fingerprint_c5 import q3_pace_reference

# MARKET-HEAT GUARDRAIL (2026-11-15): a GLOBAL pause, not a per-game leg —
# while unders are being beaten market-wide, no game is armed however clean
# its own legs look.  Same definition the fast lane and the slate read.
from blm_v4.betting import market_heat

# ── PRECOMPUTED LEAGUE REFERENCES (empty-live-data diagnostic 2026-09-25) ──
# v4_live consumed competition_pace_reference + q3_pace_reference INLINE per
# request.  On the production database the Q3 reference's whole-table
# GROUP BY over ~2M snapshot rows takes minutes, so every cache-miss poll
# hung the sync worker pool and the dashboard froze on its initial
# placeholders.  Mirroring the StatsWorker pattern, a background
# PaceReferenceWorker (server.py, the composition root) precomputes BOTH
# references off the request path and publishes them here; v4_live reads
# the last completed payload and never computes one.  The wrappers below
# remain the single seam tests stub (monkeypatch v4api._pace_reference /
# v4api._q3_pace_reference); when NO worker is wired — a bare router in
# tests, or BLM_PACE_REF_WORKER=0 — they fall back to the inline scan so
# nothing that stubs them can break.
_PACE_REF_WORKER = None
_PACE_REF_LATEST = {"pace": None, "q3": None}
_PACE_REF_LOCK = threading.Lock()


def _publish_pace_references(pace: dict, q3: dict) -> None:
    """PaceReferenceWorker's consumer: store the last completed pair."""
    with _PACE_REF_LOCK:
        _PACE_REF_LATEST["pace"] = pace
        _PACE_REF_LATEST["q3"] = q3


def configure_pace_reference_worker(worker) -> None:
    """Wire the process's PaceReferenceWorker in (composition root)."""
    global _PACE_REF_WORKER
    _PACE_REF_WORKER = worker


def pace_reference_status() -> dict:
    """Diagnostics for the reference worker (status route / tests)."""
    with _PACE_REF_LOCK:
        latest = dict(_PACE_REF_LATEST)
    snap = _PACE_REF_WORKER.snapshot() if _PACE_REF_WORKER else None
    return {"worker_configured": _PACE_REF_WORKER is not None,
            "worker": snap,
            "pace_available": latest["pace"] is not None,
            "q3_available": latest["q3"] is not None}


# ── PRECOMPUTED LEAGUE AVERAGE LINE + per-game first line (new trade leg,
# docs/rag/15_EDGE_FINDINGS.md §15.8, diagnostic-2026-09-25 pattern) ──
# The LINE-MOVEMENT VOLATILITY trade leg needs, per served game, the game's
# FIRST-captured live total line (open_line) and its competition's average of
# those (league_avg_line).  The average is a whole-table scan of
# clean_observations (blm_metrics_clean.db, ≈4 GB), so it is precomputed off
# the request path by a LineReferenceWorker (server.py, the composition root)
# that publishes here; v4_live reads the last completed payload and never
# computes one.  The wrapper below is the single seam tests stub (monkeypatch
# v4api._line_reference); with NO worker wired — a bare router in tests — it
# falls back to the inline scan so nothing that stubs it can break.
_LINE_REF_WORKER = None
_LINE_REF_LATEST = {"avg": None, "open": None}
_LINE_REF_LOCK = threading.Lock()


def _publish_line_reference(avg: dict, open_map: dict) -> None:
    """LineReferenceWorker's consumer: store the last completed payload."""
    with _LINE_REF_LOCK:
        _LINE_REF_LATEST["avg"] = avg
        _LINE_REF_LATEST["open"] = open_map


def configure_line_reference_worker(worker) -> None:
    """Wire the process's LineReferenceWorker in (composition root)."""
    global _LINE_REF_WORKER
    _LINE_REF_WORKER = worker


def line_reference_status() -> dict:
    """Diagnostics for the line-reference worker (status route / tests)."""
    with _LINE_REF_LOCK:
        latest = dict(_LINE_REF_LATEST)
    snap = _LINE_REF_WORKER.snapshot() if _LINE_REF_WORKER else None
    return {"worker_configured": _LINE_REF_WORKER is not None,
            "worker": snap,
            "avg_available": latest["avg"] is not None,
            "open_available": latest["open"] is not None}


def _line_reference(conn: Optional[sqlite3.Connection] = None) -> dict:
    """League average line + per-game first lines for the WHOLE payload.

    Served from the background LineReferenceWorker's last completed scan when
    one is wired (the production path — the scan never runs on the request
    path).  Falls back to the inline scan ONLY when no worker is configured
    (bare router in tests, BLM_LINE_REF_WORKER=0).  Failure-isolated: an
    unreadable population yields ``{"avg": {}, "open": {}}`` and the trade leg
    fails CLOSED (no reference ⇒ no flat proof ⇒ no trade)."""
    if _LINE_REF_WORKER is not None:
        with _LINE_REF_LOCK:
            avg = _LINE_REF_LATEST.get("avg")
            open_map = _LINE_REF_LATEST.get("open")
        if avg is not None and open_map is not None:
            return {"avg": avg, "open": open_map}
        return {"avg": {}, "open": {}}     # warming up: fail closed
    try:
        from blm_v4.live_analytics.line_reference import (build_reference,
                                                          game_slug_map)
        own = None
        gconn = conn
        if gconn is None:
            own = _connect()
            gconn = own
        try:
            mconn = sqlite3.connect(
                f"file:{_db_path().parent / 'blm_metrics_clean.db'}?mode=ro",
                uri=True, timeout=30)
            try:
                return build_reference(mconn, game_slug_map(gconn))
            finally:
                mconn.close()
        finally:
            if own is not None:
                own.close()
    except Exception:
        return {"avg": {}, "open": {}}
from blm_v4.live_analytics.under_fingerprints import evaluate_fingerprints
from blm_v4.live_analytics.under_outcome import (outcome_status,
                                                 score_at_observation,
                                                 trigger_observation,
                                                 under_alert_outcome)
from blm_v4.projection import (clock_minutes, closing_snapshot, duration_for,
                               opening_snapshot, period_quarter, project)
from blm_v4.terminal_eligibility import (ENDED_STATUSES,
                                         is_terminal_checkpoint,
                                         predictive_validation_label,
                                         terminal_basis,
                                         TERMINAL_EXCLUSION_REASON)

# ────────────────────────────────────────────────────────────────────────
# Helpers
# ────────────────────────────────────────────────────────────────────────

# Data root — where runtime DB/state live.  Defaults to the code location
# (prior behaviour); BLM_DATA_ROOT redirects it to a production data directory
# so a clean code worktree never resolves runtime state into its own tree.
_DATA_ROOT = (Path(os.environ["BLM_DATA_ROOT"])
              if os.environ.get("BLM_DATA_ROOT")
              else Path(__file__).resolve().parent.parent)
DEFAULT_DB = _DATA_ROOT / "blm_pokerbet.db"
STATE_FILE = _DATA_ROOT / "blm_v4" / "state" / "collector_state.json"

# A game is considered LIVE if its latest snapshot is fresher than this.
# Freshness is NECESSARY but NEVER SUFFICIENT — see _live_state.
LIVE_AGE_S = 15 * 60

# ── AUTHORITATIVE LIVE GAME STATE (temporal-state audit 2026-09-16) ─────
# The DOM-harvest leg of the collector can stop hydrating (the known
# BetConstruct SPA degradation): it then writes snapshots with NULL
# score/quarter/clock and event-view verification fails.  The eu-swarm
# WebSocket MatchTotal feed is the INDEPENDENT, fresh, validated source of
# score / quarter / clock during exactly those windows (read in
# _ws_game_state below from market_observations).  Selection rules:
#
#   1. A complete DOM frame (score+quarter present) is preferred while it
#      is fresh — the panel is the primary surface the collector models.
#   2. A DOM frame whose state fields are NULL (degraded hydration) is
#      NEVER a state candidate: it must not replace, roll back or freeze
#      the live state (NULL-snapshot protection).
#   3. When the newest complete DOM frame is older than
#      WS_STATE_FALLBACK_S, the freshest validated WS frame (one carrying
#      quarter AND clock AND both scores — never a line-only WS row)
#      becomes the displayed game state.  WS lines already flow into the
#      market block independently; this adds WS score/quarter/clock.
#   4. TEMPORAL MONOTONICITY: an accepted state can never move backwards.
#      A candidate older than the currently displayed state, or a quarter/
#      clock regression within the same quarter (Q4→Q3, 03:00→05:00), is
#      rejected — the accepted state holds until a GENUINELY newer one
#      arrives.  Clock sentinels (00:00) are boundaries, not regressions.
#      No clock value is ever invented: rejection keeps the prior state.
#
# The freshness window is deliberately LOOSE (the audit's observed DOM
# gaps reached 454s; a tighter bound would flap between sources) and only
# decides WHICH validated observation describes the game — never whether
# the game is live (that stays _live_state) or alertable (that stays
# _alert_gate + its own stricter age bound).
WS_STATE_FALLBACK_S = 300.0
#: metadata source labels for the accepted game state
STATE_SOURCE_DOM = "dom"
STATE_SOURCE_WS = "ws"
#: alert observability bound: an alert evaluated against a game state
#: older than this is a stale-state alert, period (documented limit —
#: the 300s market-freshness boundary; ALERT_MAX_OBS_AGE_S stays the
#: projector-observation bound).  Eligibility records ``stale_state``.
ALERT_MAX_STATE_AGE_S = 300.0

# ── LIVE-state (display) vocabulary ─────────────────────────────────────
# The ONLY statuses the platform treats as in-progress.  The collector's
# authoritative vocabulary is live | halftime | ended (see
# PokerBetCollector._infer_status), plus the provider's in-play variants.
# The test is an ALLOW-LIST so it stays total over the provider
# vocabulary: a scheduled / not-started / postponed / cancelled / finished
# game carries a status that is not listed here and can therefore never be
# presented as live, whatever an old observation of it happens to look
# like.  Half-time is deliberately included: the collector models it as a
# distinct in-progress state, and terminal_basis does not treat it as an
# end-of-game condition.
LIVE_STATUSES = ("live", "halftime", "in_progress", "in-play", "inplay")

# ── Operational ALERT gate ──────────────────────────────────────────────
# The display's LIVE window (LIVE_AGE_S) is deliberately loose — it keeps a
# just-finished game visible while its last observation is still useful.
# ALERTING must be far stricter: a game may raise an UNDER alert ONLY when
# its latest authoritative observation is concurrently
#
#   1. non-terminal      (authoritative game-time evidence, never a label)
#   2. not a finished game (status)
#   3. CURRENT           (observation age <= ALERT_MAX_OBS_AGE_S)
#   4. remaining_game_minutes >= 2.5  (the analytical floor, inclusive)
#
# The gate is evaluated HERE and consumed verbatim by the dashboard: the
# browser must never re-derive it, so a stale stored observation or a
# finished game can never alert merely because its old state still
# satisfies the condition.  The freshness bound reuses the project's
# existing LIVE/STALE 300s market boundary (pace_projector.
# FRESH_LINE_SECONDS == calibration.MARKET_STALE_SECONDS) rather than
# inventing a second notion of freshness.
ALERT_MAX_OBS_AGE_S = 300.0
ALERT_MIN_REMAINING_MINUTES = ANALYTICAL_MIN_REMAINING_MINUTES  # 2.5, inclusive


def _execution_window_block(progress_pct, price=None, points=None,
                            pace_armed=None) -> dict:
    """The UNDER trade execution window, pace bar, score floor and price floor
    for one game — what the dashboard's BETTABLE badge consumes.

    All verdicts come from the ONE definition in ``blm_v4.trade_window``, the
    same one the executor gate uses, so the badge can never claim BETTABLE for
    a game the engine will refuse.  ``min_price`` is the FLAT trade price floor
    (``TRADE_MIN_UNDER_PRICE``, 1.60), ``min_points`` the scored-total floor and
    ``min_pace_ratio`` the trade pace bar (all from the TRADE combo — see that
    module).

    ``pace_armed`` is the verdict for the relaxed bar, computed by the caller
    (it holds the league average pace).  Anything other than True fails the
    trade, so an absent verdict can never read BETTABLE.
    Fail closed: an unprovable progress reports ``in_window`` False.
    """
    reason = execution_window_reason(progress_pct)
    if reason is None and pace_armed is not True:
        reason = PACE_BELOW
    if reason is None:
        reason = score_reason(points)
    if reason is None:
        reason = exec_price_reason(price)
    return {
        "min": TRADE_MIN_PROGRESS_PCT,
        "max": TRADE_MAX_PROGRESS_PCT,
        "min_price": TRADE_MIN_UNDER_PRICE,
        "min_points": TRADE_MIN_SCORED_POINTS,
        "min_pace_ratio": TRADE_MIN_PACE_RATIO,
        "pace_armed": pace_armed is True,
        "in_window": reason is None,
        "reason": reason,
    }


def _db_path() -> Path:
    return Path(os.environ.get("BLM_POKERBET_DB") or DEFAULT_DB)


def _connect() -> sqlite3.Connection:
    """Read-only connection — the API never writes to the pipeline DB."""
    conn = sqlite3.connect(f"file:{_db_path()}?mode=ro", uri=True, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def _parse_ts(iso: Optional[str]) -> Optional[datetime]:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None


def _age_s(iso: Optional[str], now: Optional[datetime] = None) -> Optional[float]:
    dt = _parse_ts(iso)
    if dt is None:
        return None
    now = now or datetime.now(timezone.utc)
    return (now - dt).total_seconds()


def _f(v: Any) -> Optional[float]:
    """SQLite NULL-safe float coercion."""
    return None if v is None else float(v)


# ────────────────────────────────────────────────────────────────────────
# Authoritative live game-state selection (audit 2026-09-16 §1–§4)
# ────────────────────────────────────────────────────────────────────────

def _ws_game_state(conn: sqlite3.Connection, source_game_id: str,
                   limit: int = 25) -> Optional[dict]:
    """Freshest VALIDATED WS game-state frame for one game, newest first.

    A WS frame is a STATE candidate only when it carries the complete
    game state: period label (→ quarter), clock AND both scores.  Line-
    only WS rows (period_label IS NULL — the feed emits those between
    game-state pushes) are market data, not game state, and are skipped.
    Nothing is fabricated: rows come back exactly as stored.
    """
    rows = conn.execute(
        """SELECT captured_at, period_label, clock, home_score, away_score
           FROM market_observations
           WHERE source_game_id=? AND market_type='MatchTotal'
             AND captured_at >= ?
             AND period_label IS NOT NULL AND clock IS NOT NULL
             AND home_score IS NOT NULL AND away_score IS NOT NULL
           ORDER BY captured_at DESC LIMIT ?""",
        (source_game_id, CLEAN_DATA_EPOCH, limit)).fetchall()
    for r in rows:
        d = dict(r)
        q = period_quarter(d.get("period_label"))
        if q is None:
            continue                      # unresolvable label → not a state
        d["quarter"] = q
        return d
    return None


def _clock_seconds(clock: Optional[str]) -> Optional[int]:
    """A MM:SS clock as descending seconds (05:00 → 300); None when the
    value is not a parseable clock.  Pure parse — no invention."""
    if not clock:
        return None
    try:
        mm, ss = clock.strip().split(":")
        return int(mm) * 60 + int(ss)
    except (ValueError, AttributeError):
        return None


def _state_is_regression(prev: dict, cand: dict) -> bool:
    """True when ``cand`` would move the accepted state BACKWARDS.

    Monotonicity rules (audit §3), applied only between two COMPLETE
    states (both carry quarter + clock + scores):
      • same quarter, candidate clock strictly greater than the accepted
        clock → regression (03:00 → 05:00 inside Q4).  The 00:00 sentinel
        is a period END boundary, never a regression.
      • quarter is structural progress and cannot decrease (Q4→Q3).
    Older captured_at is handled by the caller (recency comparison), not
    here.  A candidate missing clock/quarter is never called a
    regression — it is simply not eligible to replace a complete state.
    """
    pq = prev.get("quarter")
    cq = cand.get("quarter")
    if pq is None or cq is None:
        return False
    if cq < pq:
        return True
    if cq != pq:
        return False
    pc = _clock_seconds(prev.get("clock"))
    cc = _clock_seconds(cand.get("clock"))
    if pc is None or cc is None:
        return False
    return cc > pc and cc != 0


def _authoritative_game_state(
    rows: list[dict], ws_state: Optional[dict], now: datetime,
) -> tuple[Optional[dict], dict]:
    """The displayed game state + its freshness metadata (audit §1/§2/§5).

    ``rows`` are the game's post-epoch snapshots ASCENDING (as served to
    _analyze_game).  Selection, in order:

      1. newest COMPLETE DOM frame (score AND quarter present) — the
         primary source while fresh (age <= WS_STATE_FALLBACK_S);
      2. otherwise the freshest validated WS frame (_ws_game_state);
      3. otherwise the newest DOM frame of any shape (degraded — preserved
         legacy behaviour for games with no complete frame at all).

    A WS or older-DOM candidate that would REGRESS the accepted state is
    rejected (_state_is_regression) and the accepted state holds.  The
    returned metadata block is the payload's game_state_freshness field
    (audit §5): which source, when it was observed, how old it is.
    """
    def _complete(r: dict) -> bool:
        return (r.get("home_score") is not None
                and r.get("away_score") is not None
                and (r.get("quarter") is not None
                     or period_quarter(r.get("period_label")) is not None))

    dom_complete = [r for r in rows if _complete(r)]
    dom_any = rows[-1] if rows else None
    chosen: Optional[dict] = None
    source = None
    if dom_complete:
        chosen = dom_complete[-1]
        source = STATE_SOURCE_DOM
        chosen_age = _age_s(chosen["captured_at"], now)
        if chosen_age is not None and chosen_age > WS_STATE_FALLBACK_S:
            # stale DOM state — try the WS feed before freezing on it
            if ws_state is not None:
                cand_q = period_quarter(ws_state.get("period_label"))
                prev_q = (chosen.get("quarter")
                          or period_quarter(chosen.get("period_label")))
                prev = {"quarter": prev_q, "clock": chosen.get("clock")}
                cand = {"quarter": cand_q, "clock": ws_state.get("clock")}
                if not _state_is_regression(prev, cand):
                    chosen, source = ws_state, STATE_SOURCE_WS
    elif ws_state is not None:
        chosen, source = ws_state, STATE_SOURCE_WS
    elif dom_any is not None:
        chosen, source = dom_any, STATE_SOURCE_DOM

    observed_at = chosen["captured_at"] if chosen else None
    meta = {
        "source": source,
        "state_observed_at": observed_at,
        "state_age_seconds": (round(_age_s(observed_at, now), 1)
                              if observed_at else None),
        "source_observed_at": (ws_state["captured_at"]
                               if ws_state else None),
    }
    return chosen, meta


def _market_snapshot(rows: list[dict]) -> Optional[dict]:
    """Most recent snapshot carrying a market total (bookmaker O/U line).

    Panel/list snapshots are written every tick without a market payload;
    the line persists between event-view captures, so the last non-null
    line is the current market state — never treat a stub as "no market".
    """
    for r in reversed(list(rows)):
        if r.get("total_line") is not None:
            return r
    return None


def _i(v: Any) -> Optional[int]:
    return None if v is None else int(v)


def _checkpoint_label(cp: Optional[str], pct: Optional[float]) -> str:
    """Human label for a stored checkpoint key (q1..q4, final, pctNN)."""
    if cp and cp.startswith("pct") and cp[3:].isdigit():
        return f"{int(cp[3:])}%"
    if cp == "final":
        return "Final"
    if cp and cp.startswith("q") and cp[1:].isdigit():
        return f"Q{cp[1:]}"
    if pct is not None:
        return f"{round(pct * 100)}%"
    return cp or "–"


def _pred_terminal_sql(conn: sqlite3.Connection) -> str:
    """Terminal classifier for the predictions table at the DB's actual
    schema state (defensive, same semantics as
    ``terminal_eligibility.pred_nonterminal_sql``): prefer the stamped
    ``terminal`` column (written by the scorecard migration); rows
    predating the stamp are classified by their recorded game progress
    (progress >= 1.0 = the terminal snapshot).  Never the bucket label."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(predictions)")}
    if "terminal" in cols:
        return ("COALESCE(terminal, CASE WHEN COALESCE(progress, 0) >= 1.0 "
                "THEN 1 ELSE 0 END)")
    if "progress" in cols:
        return "CASE WHEN COALESCE(progress, 0) >= 1.0 THEN 1 ELSE 0 END"
    return "0"


def _game_checkpoints(conn: sqlite3.Connection,
                      source_game_id: str) -> list[dict]:
    """Historical checkpoint rows for the game-detail table.

    Each row carries the market line FROZEN at capture time (stored
    ``predictions.market_total`` — the last verified observation at-or-before
    the checkpoint's snapshot, never a later line, never the closing line,
    never reconstructed).  Missing markets stay NULL.  The final result and
    the per-checkpoint error are attached only when a verified result
    exists — no result, no error.

    PREDICTIVE SET (directive): only NON-TERMINAL observations —
    ``COALESCE(terminal, progress>=1.0) = 0`` (the shared
    ``pred_nonterminal_sql`` predicate; the COALESCE keeps pre-stamp rows
    classified by their recorded game progress).  The terminal row (the
    game's end state, e.g. 40.00/40.00 = 100.0%) is SETTLEMENT/AUDIT
    data: it is served separately in ``checkpoints_settlement`` and is
    NEVER deleted from storage.
    """
    # A DB the scorecard has never touched has no checkpoint rows yet.
    has = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='predictions'"
    ).fetchone()
    if not has:
        return []
    tsql = _pred_terminal_sql(conn)
    rows = conn.execute(
        f"""SELECT checkpoint, checkpoint_percent, quarter, predicted_at,
                   source_snapshot_at, projected_total, market_total
            FROM predictions
            WHERE source_game_id = ? AND {tsql} = 0
            ORDER BY source_snapshot_at ASC, checkpoint ASC""",
        (source_game_id,),
    ).fetchall()
    res = conn.execute(
        "SELECT final_total FROM game_results WHERE source_game_id = ?",
        (source_game_id,),
    ).fetchone()
    actual = _f(res["final_total"]) if res else None
    out: list[dict] = []
    for r in rows:
        blm = _f(r["projected_total"])
        mkt = _f(r["market_total"])
        out.append({
            "check": r["checkpoint"],
            "checkpoint_percent": r["checkpoint_percent"],
            "label": _checkpoint_label(r["checkpoint"], r["checkpoint_percent"]),
            "quarter": r["quarter"],
            "predicted_at": r["predicted_at"],
            "source_snapshot_at": r["source_snapshot_at"],
            "blm_prediction": blm,
            "market_at_checkpoint": mkt,
            "edge": (round(blm - mkt, 2)
                     if blm is not None and mkt is not None else None),
            "actual_final": actual,
            "error": (round(blm - actual, 2)
                      if blm is not None and actual is not None else None),
        })
    return out


def _prediction_settlement_rows(conn: sqlite3.Connection,
                                source_game_id: str) -> list[dict]:
    """Terminal prediction rows, SETTLEMENT/AUDIT ONLY (directive).

    Same storage as ``_game_checkpoints`` — the rows are never deleted,
    never rewritten — but served through this separate collection so no
    consumer can mistake the game's end state for a predictive
    checkpoint.  Every row carries its explicit exclusion state
    (terminal=1, predictive_eligible=0, reason).
    """
    has = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='predictions'"
    ).fetchone()
    if not has:
        return []
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(predictions)")}
    stamped = [c for c in ("terminal", "predictive_eligible",
                           "exclusion_reason") if c in cols]
    extra = (", " + ", ".join(stamped)) if stamped else ""
    tsql = _pred_terminal_sql(conn)
    rows = conn.execute(
        f"""SELECT checkpoint, checkpoint_percent, quarter, predicted_at,
                   source_snapshot_at, elapsed_minutes, progress,
                   projected_total, market_total{extra}
            FROM predictions
            WHERE source_game_id = ? AND {tsql} = 1
            ORDER BY source_snapshot_at ASC, checkpoint ASC""",
        (source_game_id,),
    ).fetchall()
    res = conn.execute(
        "SELECT final_total FROM game_results WHERE source_game_id = ?",
        (source_game_id,),
    ).fetchone()
    actual = _f(res["final_total"]) if res else None
    out: list[dict] = []
    for r in rows:
        d = dict(r)
        d["check"] = d["checkpoint"]
        d["label"] = _checkpoint_label(d["checkpoint"], d["checkpoint_percent"])
        d["market_at_checkpoint"] = _f(d.get("market_total"))
        d["actual_final"] = actual
        term = bool(d.get("terminal"))
        d["terminal"] = 1 if term else 0
        d["predictive_eligible"] = 0
        d["predictive_validation"] = predictive_validation_label(True)
        d["exclusion_reason"] = (d.get("exclusion_reason")
                                 or TERMINAL_EXCLUSION_REASON)
        out.append(d)
    return out


# ────────────────────────────────────────────────────────────────────────
# Analytics (pure functions of snapshot lists)
# ────────────────────────────────────────────────────────────────────────

def _implied_win(home_odds: Optional[float], away_odds: Optional[float]) -> float:
    if home_odds and away_odds and home_odds > 1 and away_odds > 1:
        ih, ia = 1.0 / home_odds, 1.0 / away_odds
        return round(ih / (ih + ia), 4)
    return 0.5


def _confidence(snap_count: int, has_line: bool, has_spread: bool,
                has_odds: bool, fresh: bool) -> float:
    c = 0.45
    if snap_count >= 5:
        c += 0.15
    if snap_count >= 15:
        c += 0.10
    if has_line:
        c += 0.10
    if has_spread:
        c += 0.10
    if has_odds:
        c += 0.10
    if fresh:
        c += 0.05
    return round(min(c, 0.95), 4)


def _velocity(rows: list[dict]) -> tuple[Optional[float], Optional[float]]:
    """(velocity pts/min, acceleration pts/min²) over the last 3 snapshots.

    Repeated observations of ONE source state — consecutive rows with the
    SAME home/away score, period label AND clock (the ~10s poll catching a
    1s-tick virtual clock mid-dwell) — collapse to the run's first row, so
    velocity measures change across DISTINCT source states using the
    wall-clock between their first observations.  A legitimate no-basket
    interval where the clock keeps advancing is a distinct state per row
    (clock differs) and its 0-delta stays analytically valid.  Prefix-only:
    reads only the rows it is given (callers pass rows[:idx+1]).
    """
    scored = [r for r in rows if r.get("home_score") is not None
              and r.get("away_score") is not None]
    if len(scored) < 2:
        return None, None
    # Collapse runs of identical source state to their first observation.
    states: list[dict] = []
    for r in scored:
        if (states
                and r.get("home_score") == states[-1].get("home_score")
                and r.get("away_score") == states[-1].get("away_score")
                and (r.get("period_label") or "") == (states[-1].get("period_label") or "")
                and (r.get("clock") or "") == (states[-1].get("clock") or "")):
            continue
        states.append(r)
    times = [_parse_ts(r["captured_at"]) for r in states]
    vals = [r["home_score"] + r["away_score"] for r in states]
    deltas: list[float] = []
    for i in range(1, len(states)):
        if times[i - 1] and times[i]:
            dt = (times[i] - times[i - 1]).total_seconds() / 60.0
            if dt >= 1 / 60:
                deltas.append((vals[i] - vals[i - 1]) / max(dt, 1 / 60))
    if not deltas:
        return None, None
    window = deltas[-3:]
    vel = sum(window) / len(window)
    accel = None
    if len(window) >= 2:
        accel = window[-1] - window[-2]
    return round(vel, 3), (round(accel, 3) if accel is not None else None)


def _momentum(rows: list[dict]) -> dict:
    vel, accel = _velocity(rows)
    if vel is None:
        return {
            "score": 50.0, "direction": "flat", "velocity": 0.0,
            "acceleration": 0.0, "strength": 0.0, "strength_label": "none",
        }
    score = 50.0 + vel * 8.0 + (accel or 0) * 4.0
    score = max(0.0, min(100.0, score))
    direction = "up" if vel > 0.15 else ("down" if vel < -0.15 else "flat")
    dev = abs(score - 50.0)
    if dev < 5:
        strength, label = 0.0, "weak"
    elif dev < 15:
        strength, label = 1.0, "moderate"
    elif dev < 30:
        strength, label = 2.0, "strong"
    else:
        strength, label = 3.0, "extreme"
    return {
        "score": round(score, 1), "direction": direction,
        "velocity": vel, "acceleration": accel or 0.0,
        "strength": strength, "strength_label": label,
    }


def _signal(active: bool, confidence: float) -> dict:
    return {"active": bool(active), "confidence": round(float(confidence), 4)}


def _detect_signals(rows: list[dict]) -> dict:
    """Heuristic trap/signal detection from line-vs-score dynamics.

    Pure function of the snapshot history — honest, data-backed signals:
      dead_market        line static while score keeps moving
      false_momentum     score burst with no line response
      bull_trap          line up while scoring has stalled
      bear_trap          line down while scoring accelerates
      late_trap          line moved in the most recent tick
      sharp_trap         big line move without score movement
      reverse_bull_trap  line down while score surges
    """
    out = {
        "bull_trap": _signal(False, 0.0), "bear_trap": _signal(False, 0.0),
        "reverse_bull_trap": _signal(False, 0.0), "dead_market": _signal(False, 0.0),
        "false_momentum": _signal(False, 0.0), "late_trap": _signal(False, 0.0),
        "sharp_trap": _signal(False, 0.0),
    }
    rows = [r for r in rows if r.get("home_score") is not None
            and r.get("away_score") is not None]
    if len(rows) < 3:
        return out
    lines = [(_f(r["total_line"]), _parse_ts(r["captured_at"])) for r in rows]
    last_ts = _parse_ts(rows[-1]["captured_at"])
    last_age = _age_s(last_ts.isoformat()) if last_ts else None
    fresh = last_age is not None and last_age <= 120
    scores = [r["home_score"] + r["away_score"] for r in rows]
    score_moved = scores[-1] - scores[0]

    def _line_series() -> list[Optional[float]]:
        return [l for l, _ in lines]

    series = _line_series()
    line_moved = any(l is not None and l != series[0] for l in series)
    last_interval_line = (
        series[-1] - series[-2] if series[-1] is not None
        and series[-2] is not None else 0.0
    )
    last_interval_score = scores[-1] - scores[-2]

    # dead market: ≥3 ticks with identical line while score advanced ≥ 4
    static_run = 0
    for i in range(len(series) - 1, 0, -1):
        if series[i] is not None and series[i] == series[i - 1]:
            static_run += 1
        else:
            break
    if static_run >= 2 and score_moved >= 4 and series[-1] is not None:
        out["dead_market"] = _signal(True, min(0.9, 0.45 + 0.08 * static_run))

    vel, accel = _velocity(rows)
    mean_vel = None
    if len(scores) >= 3:
        mean_vel = abs(scores[-1] - scores[0]) / max(len(scores) - 1, 1)

    # false momentum: recent burst, line did not follow
    if vel and vel > 2.5 and abs(last_interval_line) < 0.5:
        out["false_momentum"] = _signal(True, min(0.9, 0.4 + 0.1 * vel))

    # bull trap: line raised while scoring stalled
    if last_interval_line > 0.5 and last_interval_score <= 1:
        out["bull_trap"] = _signal(True, min(0.9, 0.45 + 0.25 * last_interval_line))

    # bear trap: line cut while scoring keeps coming
    if last_interval_line < -0.5 and last_interval_score >= 2:
        out["bear_trap"] = _signal(True, min(0.9, 0.45 + 0.2 * abs(last_interval_line)))

    # reverse bull trap: line cut into a scoring surge
    if last_interval_line < -0.5 and vel and vel > 2.0:
        out["reverse_bull_trap"] = _signal(True, min(0.9, 0.4 + 0.2 * vel))

    # late trap: line moved on the freshest tick after being quiet
    if fresh and abs(last_interval_line) >= 0.5 and static_run >= 2:
        out["late_trap"] = _signal(True, min(0.9, 0.45 + 0.15 * abs(last_interval_line)))

    # sharp trap: abrupt line move without score movement
    if abs(last_interval_line) >= 2.0 and abs(last_interval_score) < 2:
        out["sharp_trap"] = _signal(True, min(0.95, 0.5 + 0.1 * abs(last_interval_line)))

    return out


def _timeline_events(rows: list[dict], classification: str) -> list[dict]:
    """Human-readable event timeline derived from actual snapshots."""
    events: list[dict] = []
    rows = [r for r in rows if r.get("home_score") is not None
            and r.get("away_score") is not None]
    if not rows:
        return events
    first = rows[0]
    events.append({
        "t": first["captured_at"], "type": "detected",
        "label": f"Game detected — {first.get('home_team') or '?'} vs "
                 f"{first.get('away_team') or '?'}",
    })
    prev_line, prev_pace, prev_dir = None, None, None
    for i, r in enumerate(rows):
        ts = r["captured_at"]
        if i > 0:
            p = rows[i - 1]
            if (r["home_score"], r["away_score"]) != (p["home_score"], p["away_score"]):
                events.append({
                    "t": ts, "type": "score",
                    "label": f"Score update — {r['home_score']}-{r['away_score']}"
                             f" ({r.get('period_label') or 'Q' + str(r.get('quarter') or '')})",
                })
        line = _f(r["total_line"])
        if line is not None and line != prev_line:
            if prev_line is not None:
                arrow = "▲" if line > prev_line else "▼"
                events.append({
                    "t": ts, "type": "market",
                    "label": f"Market total {prev_line:g} {arrow} {line:g}",
                })
            prev_line = line
    # momentum / pace changes on the aggregated series
    scored = rows
    if len(scored) >= 4:
        for i in range(2, len(scored)):
            win = scored[max(0, i - 2):i + 1]
            vel, _ = _velocity(win)
            if vel is None:
                continue
            direction = "up" if vel > 0.3 else ("down" if vel < -0.3 else "flat")
            if direction != prev_dir and direction != "flat":
                events.append({
                    "t": scored[i]["captured_at"], "type": "momentum",
                    "label": f"Momentum {'building' if direction == 'up' else 'fading'} "
                             f"({vel:+.1f} pts/min)",
                })
            prev_dir = direction
    events.sort(key=lambda e: e["t"])
    # de-dup adjacent identical labels
    out: list[dict] = []
    for e in events:
        if out and out[-1]["label"] == e["label"]:
            continue
        out.append(e)
    return out[-50:]


def _series(rows: list[dict]) -> list[dict]:
    """Per-snapshot derived series for descriptive charts.

    Additive keys on top of the raw snapshot values: combined,
    momentum_score, momentum_direction, pace (observed scoring rate).
    Pure function of stored snapshots — no fabrication.  Prediction
    generation is frozen: no win_prob / confidence / expected_total
    series are produced (charts describe observations only).
    """
    scored_prev: Optional[tuple] = None  # (ts, combined) of previous scored row
    out: list[dict] = []
    n = len(rows)
    for i, r in enumerate(rows):
        h, a = _i(r["home_score"]), _i(r["away_score"])
        combined = (h + a) if (h is not None and a is not None) else None
        line = _f(r["total_line"])
        w1, w2 = _f(r["w1_odds"]), _f(r["w2_odds"])
        ts = _parse_ts(r["captured_at"])
        entry: dict[str, Any] = {
            "t": r["captured_at"],
            "home": h, "away": a, "combined": combined,
            "total_line": line, "spread": _f(r["spread"]),
            "quarter": _i(r["quarter"]), "period": r.get("period_label") or "",
        }
        window = rows[max(0, i - 2):i + 1]
        mom = _momentum(window)
        entry["momentum_score"] = mom["score"]
        entry["momentum_direction"] = mom["direction"]
        # rolling pace (wall-clock vs previous scored snapshot) — scaled to
        # the classification's regulation duration (40 BETUAL / 48 CYBER).
        # A measurement of the observed scoring rate — not a forecast.
        pace: Optional[float] = None
        if combined is not None and scored_prev and ts:
            t0, c0 = scored_prev
            if t0 and ts > t0:
                dt_min = (ts - t0).total_seconds() / 60.0
                if dt_min >= 0.1:
                    full = duration_for(r.get("classification"))[1]
                    p = (combined - c0) / dt_min * full
                    if 20 <= p <= 400:
                        pace = round(p, 1)
        entry["pace"] = pace
        if combined is not None and ts:
            scored_prev = (ts, combined)
        out.append(entry)
    return out


def _game_checkpoint_market(conn: sqlite3.Connection,
                            source_game_id: str) -> list[dict]:
    """Immutable per-checkpoint Market-vs-Fair rows (M009) for the
    game-detail payload.  Sourced from checkpoint_market (frozen at
    first write, never rebased).  Empty list when the table has no rows
    for this game — never fabricated.  NULLs preserved (missing market
    -> signal/outcome/market_vs_fair NULL).

    Checkpoint game-state fields (home/away score, clock, period,
    elapsed_minutes, progress, remaining/current_pace/required_pace) are
    derived deterministically by joining each checkpoint_timestamp to the
    IMMUTABLE snapshots table — the exact source snapshot the checkpoint
    was frozen from (point-in-time state, never the final state; the
    terminal 100 % row's snapshot IS the final snapshot by definition).
    elapsed_minutes is recomputed from the snapshot's clock/period on the
    classification's regulation duration (40 BETUAL / 48 CYBER); stored
    values are the fallback when the snapshot lacks a parseable clock.
    projected_final = blm_fair_value (the existing Fair — one definition).
    """
    has = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='checkpoint_market'"
    ).fetchone()
    if not has:
        return []
    from blm_v4.scorecard import (_edge_class, _freshness_bucket,
                                  _market_age_seconds, _market_status,
                                  _period_quarter)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(checkpoint_market)")}
    extra = [c for c in ("market_timestamp", "momentum_state",
                         "momentum_strength", "false_momentum",
                         "false_momentum_confidence", "classification",
                         "progress", "elapsed_minutes") if c in cols]
    ts_sel = ", " + ", ".join(extra) if extra else ""
    rows = conn.execute(
        f"""SELECT checkpoint_pct, checkpoint_timestamp, quarter,
                  opening_line, live_market_line, blm_fair_value,
                  closing_line, actual_final_total, market_vs_fair,
                  signal, blm_vs_olv, blm_vs_clv, olv_to_clv,
                  market_move_toward_blm, outcome{ts_sel}
           FROM checkpoint_market
           WHERE source_game_id = ?
           ORDER BY checkpoint_pct ASC""",
        (source_game_id,),
    ).fetchall()
    # One batched lookup of the checkpoint source snapshots (same
    # captured_at the rows were frozen from — snapshots are immutable).
    snaps: dict[str, dict] = {}
    cpts = [r["checkpoint_timestamp"] for r in rows if r["checkpoint_timestamp"]]
    if cpts:
        marks = ",".join("?" * len(cpts))
        for s in conn.execute(
                f"""SELECT captured_at, quarter, clock, period_label,
                           home_score, away_score
                    FROM snapshots WHERE source_game_id = ?
                      AND captured_at IN ({marks})
                    ORDER BY id ASC""",
                (source_game_id, *cpts)).fetchall():
            snaps[s["captured_at"]] = dict(s)  # last row wins (deterministic)
    out = []
    for r in rows:
        d = dict(r)
        d["market_age_seconds"] = _market_age_seconds(
            d.get("market_timestamp"), d.get("checkpoint_timestamp"))
        d["market_status"] = _market_status(
            d.get("market_timestamp"), d.get("checkpoint_timestamp"))
        d["freshness_bucket"] = _freshness_bucket(d["market_age_seconds"])
        fair, live = d.get("blm_fair_value"), d.get("live_market_line")
        d["blm_market_diff"] = round(fair - live, 2) \
            if fair is not None and live is not None else None
        d["edge_class"] = _edge_class(d["market_status"], d["blm_market_diff"])
        # ── Checkpoint point-in-time state (from the source snapshot) ──
        snap = snaps.get(d.get("checkpoint_timestamp") or "") or {}
        hs, aw = snap.get("home_score"), snap.get("away_score")
        d["home_score_at_checkpoint"] = hs
        d["away_score_at_checkpoint"] = aw
        d["clock_at_checkpoint"] = snap.get("clock")
        d["period_label_at_checkpoint"] = snap.get("period_label")
        if d.get("quarter") is None and snap.get("quarter") is not None:
            d["quarter"] = snap["quarter"]
        q_min, full = duration_for(d.get("classification"))
        elapsed: Optional[float] = None
        label = (snap.get("period_label") or "").lower()
        sq = d.get("quarter")
        if sq is None and snap.get("period_label"):
            sq = _period_quarter(snap.get("period_label"))
        if sq == 2 and label.startswith("half"):
            elapsed = round(full / 2.0, 2)  # half-time boundary in any format
        elif sq is not None and snap.get("clock"):
            elapsed = clock_minutes(sq, str(snap["clock"]), q_min)
        d["elapsed_minutes"] = elapsed if elapsed is not None \
            else d.get("elapsed_minutes")  # stored fallback (recorded basis)
        if elapsed is not None:
            d["progress"] = round(min(1.0, max(0.0, elapsed / full)), 4)
        d["remaining_minutes"] = round(full - d["elapsed_minutes"], 2) \
            if d["elapsed_minutes"] is not None else None
        total = (int(hs) + int(aw)) if (hs is not None and aw is not None) else None
        d["current_total"] = total
        d["current_pace"] = round(total / elapsed, 2) \
            if total is not None and elapsed else None
        d["required_pace"] = round((live - total) / (full - elapsed), 2) \
            if (live is not None and total is not None and elapsed is not None
                and full - elapsed > 0) else None
        out.append(d)
    return out


def _analyze_game(game: dict, rows: list[dict], now: datetime,
                  conn: Optional[sqlite3.Connection] = None,
                  with_checkpoints: bool = False,
                  quality: Optional[dict] = None) -> dict:
    """Derive the live analytics view for ONE game.

    Everything comes from stored, timestamped observations — never
    fabricated.  ``with_checkpoints`` additionally attaches the historical
    checkpoint table (M007-M4) AND the immutable Market-vs-Fair history
    (M009); only the single-game detail route requests it so the /live
    and /games lists stay lean.

    GAME STATE (audit 2026-09-16 §1/§2/§3): the displayed score/quarter/
    clock come from the authoritative-state selection
    (_authoritative_game_state) — the freshest COMPLETE DOM frame, with a
    validated WS frame replacing it when the DOM leg has degraded (NULL
    fields / stale complete frame) — never a NULL-bearing snapshot, never
    a backwards move.  The selection also serves the alert gate's
    staleness bound (the projected trajectory row can legitimately lag the
    freshest state in a degraded window).
    """
    scored = [r for r in rows if r.get("home_score") is not None
              and r.get("away_score") is not None]
    latest = scored[-1] if scored else (rows[-1] if rows else None)
    snap_count = len(rows)
    age = _age_s(latest["captured_at"] if latest else game.get("last_seen_at"), now)

    # ── authoritative game-state selection ─────────────────────────────
    # The STATE (score/quarter/clock/last_update) comes from the selected
    # authoritative frame; all OTHER per-row reads (odds, spread, series,
    # momentum, market snapshots) keep reading the snapshot timeline as
    # before.  ``state_row`` is only the state carrier — a WS frame has a
    # different column set than a snapshot row, so never index it with
    # snapshot-only keys.
    ws_state = (_ws_game_state(conn, game["source_game_id"])
                if conn is not None else None)
    state, state_meta = _authoritative_game_state(rows, ws_state, now)
    state_row = latest
    if state is not None:
        state_row = state
        age = _age_s(state["captured_at"], now)   # state age, not row age

    home_score = _i(state_row["home_score"]) if state_row else None
    away_score = _i(state_row["away_score"]) if state_row else None

    # Market state comes from the most recent snapshot that actually
    # carries a market payload.  List-level (panel) snapshots are written
    # every tick without markets; the bookmaker line persists between
    # event-view captures, so the last non-null line is the current state.
    # When the event-view route is down, the eu-swarm WebSocket feed is the
    # independent fallback: its MatchTotal observations carry the same
    # bookmaker O/U line.  The freshest observed line (snapshot OR ws) is
    # what the model sees — never a fabricated value.
    mlatest = _market_snapshot(rows)
    total_line = _f(mlatest["total_line"]) if mlatest else None
    oline = opening_snapshot(rows)
    opening_line = _f(oline["total_line"]) if oline else None
    opening_line_at = oline["captured_at"] if oline else None
    ended = (game.get("status") or "live") == "ended"
    cline = closing_snapshot(rows, ended)
    closing_line = _f(cline["total_line"]) if cline else None
    closing_line_at = cline["captured_at"] if cline else None
    spread = _f(mlatest["spread"]) if mlatest else None
    home_total_line = _f(mlatest["home_total_line"]) if mlatest else None
    away_total_line = _f(mlatest["away_total_line"]) if mlatest else None
    w1 = _f(mlatest["w1_odds"]) if mlatest else None

    mkt_src: Optional[str] = "event-view" if mlatest else None
    ws_obs: Optional[dict] = None
    if conn is not None:
        # clean-data boundary: only post-epoch WS observations may feed
        # the current live market line (legacy lines are audit data only)
        r = conn.execute(
            """SELECT * FROM market_observations
               WHERE source_game_id=? AND market_type='MatchTotal'
                 AND captured_at >= ?
                 AND captured_at = (
                     SELECT MAX(captured_at) FROM market_observations
                     WHERE source_game_id=? AND market_type='MatchTotal'
                       AND captured_at >= ?)
               ORDER BY line_value ASC""",
            (game["source_game_id"], CLEAN_DATA_EPOCH,
             game["source_game_id"], CLEAN_DATA_EPOCH),
        ).fetchall()
        # MARKET-LINE SELECTION FIX (2026-09-16): the displayed WS line is
        # the PRICE-SELECTED line of the latest batch — the same policy as
        # the clean-metrics pipeline and the scorecard frozen line
        # (event_parser.select_total_market: 1.80–1.95 band, closest to
        # 1.85, tie-break lower line then Over), never the positional
        # lowest row.  A degenerate batch with no usable prices keeps the
        # old line-identity fallback (first row) so the line never
        # disappears.
        sel = select_total_market([
            {"line": rr["line_value"], "over": rr["over_price"],
             "under": rr["under_price"]} for rr in r
        ])
        if sel["line"] is not None:
            row = next((rr for rr in r if rr["line_value"] == sel["line"]),
                       None)
        elif r:
            row = r[0]
        else:
            row = None
        ws_obs = dict(row) if row is not None else None
    ws_line = _f(ws_obs["line_value"]) if ws_obs else None
    if ws_line is not None and (total_line is None
                                or (ws_obs and mlatest
                                    and ws_obs["captured_at"] > mlatest["captured_at"])):
        total_line = ws_line
        mkt_src = "ws"
    w2 = _f(mlatest["w2_odds"]) if mlatest else None

    # Projection comes from ONE authoritative implementation
    # (blm_v4.projection.project) — never re-implemented in the API layer.
    # When the WS feed supplied the effective line, pin it as the model's
    # observed market input (same pure function, same blend).
    # The effective observed market total for the live-state block (the
    # line the model WOULD have seen — snapshot-carried or eu-swarm WS;
    # never fabricated).  Descriptive only: prediction generation is
    # frozen, so no model expected-total / margin / projection fields are
    # emitted from this live-state object.
    proj = project(rows, total_line if mkt_src == "ws" else None)
    market_total = proj["market_total"]

    # score_line_gap — the LIVE comparison only (directive 2026-09-09):
    # current combined score minus the observed live O/U line at this
    # moment.  Pure arithmetic on two OBSERVED values ("market_total" is
    # the observed line passthrough from project(), never a model output);
    # no BLM fair / trajectory / residual / z / probability / edge goes
    # into it.  A negative gap = score below the live line.  The separate
    # retrospective question (did the FINAL score beat the checkpoint
    # line?) stays in checkpoint_market / prediction_scores.
    score_line_gap: Optional[float] = None
    combined_now = None
    if home_score is not None and away_score is not None:
        combined_now = home_score + away_score
        if market_total is not None:
            score_line_gap = round(combined_now - market_total, 1)

    momentum = _momentum(rows)

    market_efficiency = None
    if market_total and home_score is not None and away_score is not None:
        combined = home_score + away_score
        market_efficiency = round(
            1 - min(abs(combined - market_total) / market_total, 1), 4)

    market_momentum = 0.0
    mrows = [r for r in rows if r.get("total_line") is not None]
    lines = [_f(r["total_line"]) for r in mrows]
    if len(lines) >= 2 and lines[-1] is not None and lines[-2] is not None:
        market_momentum = round(lines[-1] - lines[-2], 2)

    # chart series (score + market + observed scoring-rate over time) —
    # actual stored data, no model series (prediction generation frozen)
    history = _series(rows)
    step = max(1, len(history) // 80)
    if step > 1:
        history = history[::step]

    # the latest authoritative clean projection — feeds BOTH the descriptive
    # projector block and the alert gate, so both read one observation.
    proj_row = _pace_projector_for(game["source_game_id"])

    # LIVE-state: the SINGLE authoritative determination (status vocabulary
    # + non-terminal per-frame game state + freshness).  Freshness alone
    # used to decide this, which put finished games on the live surface.
    live_state = _live_state(game, latest, proj_row, now, age)

    detail = {
        "game_id": game["source_game_id"],
        "game_db_id": game["id"],
        "source": game["source"],
        "classification": game["classification"],
        # Canonical identity (frozen architecture §8): provider from the
        # frozen family map, competition from the AUTHORITATIVE source
        # metadata (slug + numeric id).  The display name (`competition`)
        # is provenance only — never identity.
        "provider": PROVIDERS.get(game["classification"]),
        "competition_slug": game.get("competition_slug") or None,
        "competition_id": game.get("competition_id") or None,
        "competition": game.get("competition") or "",
        "region": game.get("region") or "",
        "sport": game.get("sport") or "basketball",
        "status": game.get("status") or "live",
        "live": live_state["live"],
        "live_reason": live_state["reason"],
        "quality_status": (quality or {}).get("status") or "OK",
        "quality_reason": (quality or {}).get("reason") or None,
        "home_team": game["home_team"],
        "away_team": game["away_team"],
        "home_score": home_score,
        "away_score": away_score,
        "period_label": (state_row.get("period_label") if state_row else None),
        "quarter": (state_row.get("quarter") if state_row else None),
        "clock": (state_row.get("clock") if state_row else None),
        "last_update": (state_row["captured_at"] if state_row
                        else game.get("last_seen_at")),
        "age_s": round(age, 1) if age is not None else None,
        # game-state freshness metadata (audit §5) — the OBSERVED state's
        # own provenance, never the API generation time
        "game_state_freshness": state_meta,
        "snapshot_count": snap_count,
        "source_url": game.get("source_url"),
        "market": {
            "opening_line": opening_line,
            "opening_line_at": opening_line_at,
            "closing_line": closing_line,
            "closing_line_at": closing_line_at,
            "total_line": market_total,
            # the OBSERVED Total-line series (ascending) — the source the
            # canonical rung rule derives its tick size from
            # (blm_v4/betting/rung.py::infer_rung_size).  Additive passthrough
            # of already-computed observations; never a new derivation, never
            # an alert input, never a re-selection of the frozen trigger line.
            "observed_lines": [l for l in lines if l is not None],
            "score_line_gap": score_line_gap,
            "total_line_at": (
                ws_obs["captured_at"] if mkt_src == "ws" and ws_obs
                else (mlatest["captured_at"] if mlatest else None)),
            "total_line_age_s": (
                _age_s(ws_obs["captured_at"], now) if mkt_src == "ws" and ws_obs
                else (_age_s(mlatest["captured_at"], now) if mlatest else None)),
            "market_source": mkt_src,
            "over_odds": (
                _f(ws_obs["over_price"]) if mkt_src == "ws" and ws_obs
                else _f(latest["total_over_odds"]) if latest else None),
            "under_odds": (
                _f(ws_obs["under_price"]) if mkt_src == "ws" and ws_obs
                else _f(latest["total_under_odds"]) if latest else None),
            "spread": spread,
            "spread_indicator": (latest.get("spread_indicator") if latest else None),
            "home_total_line": home_total_line,
            "away_total_line": away_total_line,
            "w1_odds": w1,
            "w2_odds": w2,
        },
        "momentum": momentum,
        "market_efficiency": market_efficiency,
        "market_momentum": market_momentum,
        "foul_correlation": None,
        "history": history,
        "projector": _projector_live_view(proj_row),
        # Historical context is computed ONLY for live games: it is the
        # only case the dashboard renders (a card badge / detail panel for
        # a live observation).  Each lookup costs one indexed range scan of
        # the clean archive, so evaluating it for the whole (mostly ended)
        # list would multiply the /live latency for output nothing draws.
        # The dedicated /game/{id}/historical-context route serves it for
        # any game on demand.
        "historical_context": (
            _historical_context_for(game["source_game_id"])
            if (age is not None and age <= LIVE_AGE_S) else None),
        # authoritative alert eligibility — computed once, consumed verbatim
        # by every dashboard alert path (badge, panel, pulse, audio).  A
        # finished game or a stale observation/state is ineligible regardless
        # of how well its stored state matches the condition.  The gate gets
        # the authoritative STATE age (audit §6): the freshest validated
        # state's own age, so a degraded DOM window with fresh WS data does
        # not age out alerts that the state selection already refreshed —
        # while a genuinely stale state (no fresh source anywhere) fails
        # closed with reason stale_state.
        "alert": _alert_gate(game, proj_row, now, age, quality,
                             state_age=state_meta.get("state_age_seconds")),
    }
    if with_checkpoints and conn is not None:
        detail["checkpoints"] = _game_checkpoints(conn, game["source_game_id"])
        detail["market_vs_fair"] = _game_checkpoint_market(
            conn, game["source_game_id"])
    return detail


# ────────────────────────────────────────────────────────────────────────
# DB reads
# ────────────────────────────────────────────────────────────────────────

def _pace_projector_for(source_game_id: str) -> Optional[dict]:
    """Latest deterministic trajectory row for a game from the clean
    metrics DB (blm_metrics_clean.db) — failure-isolated, None when the
    clean DB or a projection row does not exist yet.
    """
    try:
        from blm_v4.clean_metrics import CleanMetricsStore
        from blm_v4.pace_projector import PaceProjector
        clean_path = _db_path().parent / "blm_metrics_clean.db"
        if not clean_path.exists():
            return None
        return PaceProjector().latest_for_game(
            clean_store_for(clean_path), source_game_id)
    except Exception:
        return None


def _pace_reference(conn: sqlite3.Connection) -> dict:
    """League-specific pace reference for the WHOLE payload, keyed by
    canonical competition slug — failure-isolated ({} on any gap).

    Served from the background PaceReferenceWorker's last completed scan
    when one is wired (the production path — the scan never runs on the
    request path).  Falls back to the inline grouped scan ONLY when no
    worker is configured (bare router in tests, BLM_PACE_REF_WORKER=0),
    preserving the legacy per-poll cost contract those callers rely on."""
    if _PACE_REF_WORKER is not None:
        with _PACE_REF_LOCK:
            payload = _PACE_REF_LATEST.get("pace")
        if payload is not None:
            return payload
        return {}          # worker warming up: fail closed, {} disables
                           # nothing structurally — the alert layer renders
                           # UNAVAILABLE until the first scan lands
    try:
        from blm_v4.live_analytics.competition_pace import (
            competition_pace_reference,
        )
        return competition_pace_reference(conn)
    except Exception:
        return {}


_HCTX_CACHE: dict[str, tuple[float, dict]] = {}
_HCTX_LOCK = threading.Lock()
_HCTX_TTL_S = 120.0


def _q3_pace_reference(conn: Optional[sqlite3.Connection] = None) -> dict:
    """Per-competition average Q3 pace for the WHOLE payload, keyed by
    canonical competition slug — failure-isolated ({} on any gap).

    Served from the background PaceReferenceWorker's last completed scan
    when one is wired (the production path).  Falls back to the inline
    grouped scan ONLY when no worker is configured (bare router in tests,
    BLM_PACE_REF_WORKER=0).  ``conn`` is optional: the wrapper delegates
    to the fingerprint_c5 engine (which holds its own per-database cache)
    and opens its own read-only connection when none is passed."""
    if _PACE_REF_WORKER is not None:
        with _PACE_REF_LOCK:
            payload = _PACE_REF_LATEST.get("q3")
        if payload is not None:
            return payload
        return {}          # worker warming up: fail closed (see above)
    try:
        if conn is not None:
            return q3_pace_reference(conn)
        own = _connect()
        try:
            return q3_pace_reference(own)
        finally:
            own.close()
    except Exception:
        return {}


def _q3_game_ppm(game: dict, rows_asc: list) -> Optional[float]:
    """The game's OWN third-quarter pace (pts/min) from its observation
    stream — cumulative score at the Q3 end minus cumulative at the Q2
    end, over the classification's quarter minutes (``duration_for``).

    ONLY '2nd Quarter'/'3rd Quarter' rows are read.  The Q3 end is
    at-or-before the 75% boundary by construction, so no observation
    after the trigger can change it: Q4/future rows are excluded by
    label and the cumulative maxima are historical facts at the trigger
    instant (point-in-time guarantee — no post-trigger input).

    None when either segment boundary is unprovable (never guessed) or
    the series is non-monotonic across the Q3 boundary.
    """
    try:
        q2_end = q3_end = None
        for r in rows_asc or []:
            label = (r.get("period_label") or "").strip()
            h, a = r.get("home_score"), r.get("away_score")
            if h is None or a is None:
                continue
            cum = float(h) + float(a)
            if label == "2nd Quarter":
                q2_end = cum if q2_end is None else max(q2_end, cum)
            elif label == "3rd Quarter":
                q3_end = cum if q3_end is None else max(q3_end, cum)
        if q2_end is None or q3_end is None or q3_end < q2_end:
            return None
        qm, _full = duration_for(game.get("classification"))
        if not qm or qm <= 0:
            return None
        return (q3_end - q2_end) / float(qm)
    except Exception:
        return None


def _historical_context_for(source_game_id: str) -> dict:
    """``_historical_context_for_uncached`` behind a short per-process TTL
    cache.

    The uncached path recomputes both state benchmarks from the live
    population at the observation's own cutoff (use_cache=False by
    design, so the displayed mean never reflects a stale archive).
    Correct, but ~2 population scans per live game: with the full Betual
    slate live that made every /api/v4/live poll take ~45s.  The payload
    feeds display badges only (the alert verdict comes from
    pace_reference), so a 120s staleness window is immaterial to what
    the dashboard renders — while collapsing dozens of scans per poll
    into one per game per window.  Failure semantics are unchanged:
    errors are not cached, so a transient DB failure retries next poll."""
    now = time.monotonic()
    with _HCTX_LOCK:
        hit = _HCTX_CACHE.get(source_game_id)
        if hit and now - hit[0] < _HCTX_TTL_S:
            return hit[1]
    ctx = _historical_context_for_uncached(source_game_id)
    if ctx.get("status") == "matched" or ctx.get("error") is None:
        with _HCTX_LOCK:
            _HCTX_CACHE[source_game_id] = (now, ctx)
            if len(_HCTX_CACHE) > 512:
                cutoff = now - _HCTX_TTL_S
                for k in [k for k, (t, _) in _HCTX_CACHE.items()
                          if t < cutoff]:
                    del _HCTX_CACHE[k]
    return ctx


def _historical_context_for_uncached(source_game_id: str) -> dict:
    """League/state-relative historical-context block for a game —
    failure-isolated, explicit no-context state on any gap.  Cheap: a
    benchmark-cache lookup plus two indexed queries (see
    live_analytics/historical_context.py); heavy aggregation is cached
    per canonical key, never per game per poll."""
    try:
        from blm_v4.live_analytics.historical_context import (
            HistoricalContextEngine,
        )
        clean_path = _db_path().parent / "blm_metrics_clean.db"
        if not clean_path.exists():
            return {"status": "no_mature_historical_context",
                    "reason": "no_clean_metrics_database"}
        eng = _historical_engine_for(clean_path)
        conn = sqlite3.connect(f"file:{_db_path()}?mode=ro", uri=True,
                               timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            return eng.context_for(conn, source_game_id)
        finally:
            conn.close()
    except Exception as e:
        return {"status": "no_mature_historical_context",
                "reason": "unavailable", "error": str(e)[:200]}


def _historical_engine_for(clean_path):
    """Per-process engine singleton keyed by clean DB path."""
    global _HIST_ENGINE, _HIST_ENGINE_PATH
    try:
        eng = _HIST_ENGINE
        if eng is not None and _HIST_ENGINE_PATH == clean_path:
            return eng
    except NameError:
        pass
    eng = _hist_engine_factory()(clean_path)
    _HIST_ENGINE = eng
    _HIST_ENGINE_PATH = clean_path
    return eng


def _hist_engine_factory():
    from blm_v4.live_analytics.historical_context import HistoricalContextEngine
    return HistoricalContextEngine


_HIST_ENGINE = None
_HIST_ENGINE_PATH = None


# Projector keys that describe OBSERVED/trajectory state.  The frozen
# (stored-for-research) trajectory forecast fields — projected_final_total,
# projection_vs_live_line, fair_total — are NOT emitted in live-state
# payloads: the pace projector may store a deterministic projected
# trajectory for research, but it must not be presented or consumed as a
# betting prediction in the live view.
_PROJECTOR_LIVE_KEYS = (
    "source_game_id", "classification", "captured_at", "period_label",
    "clock", "elapsed_game_minutes", "remaining_game_minutes",
    "progress_pct", "current_total_points", "live_total_line",
    "market_captured_at", "market_age_seconds", "market_status",
    "actual_pts_per_min", "required_pts_per_min", "pace_gap",
    "required_to_actual_ratio",
    "recent_pace_1m", "recent_span_1m", "recent_pace_2m",
    "recent_span_2m", "recent_pace_3m", "recent_span_3m",
    "recent_pace_5m", "recent_span_5m",
    "pace_acceleration", "acceleration_window", "trajectory_state",
    "subsequent_observation_id", "subsequent_actual_pace",
    "subsequent_pace_change", "subsequent_live_line",
    "subsequent_live_line_change", "final_settled_total",
    "status", "computed_at",
)


def _projector_live_view(row: Optional[dict]) -> Optional[dict]:
    """Live-state projector block: descriptive trajectory fields only
    (no projected-fair / forecast fields — prediction generation is
    frozen; trajectory forecasts are stored for research, never served
    to the live view)."""
    if not row:
        return None
    return {k: row.get(k) for k in _PROJECTOR_LIVE_KEYS if k in row}


def _live_state(game: dict, latest: Optional[dict], proj: Optional[dict],
                now: datetime, age: Optional[float]) -> dict:
    """Authoritative LIVE-state for one game — the SINGLE source of truth
    behind the ``live`` field and every dashboard live-gate.

    A game is LIVE only when ALL THREE hold:

      1. its status is an explicitly supported in-progress state
         (LIVE_STATUSES — an allow-list, so an unrecognised provider
         state fails closed);
      2. its own latest game state is non-terminal, decided by the SAME
         ``terminal_basis`` authority the research boundary and the alert
         gate use (finished label / full regulation duration / progress
         1.0 / Q4 clock sentinel) — never by a bucket or percentage;
      3. its latest observation is fresh (age <= LIVE_AGE_S).

    Observation freshness ALONE is never sufficient.  Before the
    2026-09-12 fix this field was ``age <= LIVE_AGE_S``, so a finished
    virtual game whose last snapshot was still inside the 15-minute
    window was reported as live (observed live: game 30876289,
    status=ended, period "Finished", age 509s -> live=true, and counted
    in ``totals.live``).

    Returns ``{"live": bool, "reason": str | None}``; ``reason`` names the
    FIRST failed condition so a hidden game stays explainable rather than
    merely absent.
    """
    status = (game.get("status") or "").strip().lower()
    if status in ENDED_STATUSES:
        return {"live": False, "reason": "game_finished"}
    if status not in LIVE_STATUSES:
        return {"live": False, "reason": "unsupported_status"}
    # Per-frame game state: the projection row is the latest authoritative
    # frame; when it is absent (clean-metrics gap) the stored snapshot
    # still carries the panel's period/clock, so the terminal check runs
    # on real evidence either way.
    src = proj or {}
    period_label = src.get("period_label") or (
        latest.get("period_label") if latest else None)
    clock = src.get("clock") if src.get("clock") is not None else (
        latest.get("clock") if latest else None)
    pct = src.get("progress_pct")
    basis = terminal_basis(
        classification=game.get("classification"),
        elapsed_minutes=src.get("elapsed_game_minutes"),
        # progress_pct is 0..100; the terminal rule reads a 0..1 fraction
        progress=(pct / 100.0 if pct is not None else None),
        quarter=period_quarter(period_label),
        clock=clock,
        period_label=period_label,
        game_status=game.get("status"),
    )
    if basis:
        return {"live": False, "reason": "terminal_" + basis.lower()}
    if age is None:
        return {"live": False, "reason": "no_live_observation"}
    if age > LIVE_AGE_S:
        return {"live": False, "reason": "stale_observation"}
    return {"live": True, "reason": None}


def _alert_gate(game: dict, proj: Optional[dict], now: datetime,
                age: Optional[float], quality: Optional[dict],
                state_age: Optional[float] = None) -> dict:
    """Authoritative alert eligibility for one game — the SINGLE source of
    truth every dashboard alert path consumes verbatim (see
    ALERT_MAX_OBS_AGE_S for the rule order and thresholds).

    Returns ``{"eligible": bool, "reason": str | None}``.  ``reason`` names
    the FIRST failed condition so an ineligible game is explainable rather
    than merely hidden.  Terminality is decided from authoritative
    per-frame game time (never a bucket/label/percentage) and a
    game-time field overrides a contradicting game-level status flag.

    STALE-STATE BOUND (audit §6): beyond the projector-observation bound
    below, the ACCEPTED GAME STATE itself must be current — a game whose
    every source (DOM and WS) is older than ALERT_MAX_STATE_AGE_S is a
    stale state and fails closed with reason ``stale_state``.  The bound
    is the documented 300s market-freshness limit; it is never worked
    around by manipulating remaining time or pace inputs.
    """
    if (quality or {}).get("status") == "INVALID":
        return {"eligible": False, "reason": "invalid_quality"}
    # The status test reuses the SAME vocabulary as the display live-state
    # gate (_live_state), so a finished game and an unsupported provider
    # state (scheduled / not-started / postponed / cancelled) are both
    # ineligible by ONE definition rather than two drifting ones.
    status = (game.get("status") or "").strip().lower()
    if status in ENDED_STATUSES:
        return {"eligible": False, "reason": "game_finished"}
    if status not in LIVE_STATUSES:
        return {"eligible": False, "reason": "unsupported_status"}
    if not proj:
        return {"eligible": False, "reason": "no_live_observation"}
    # the observation that carries the condition must itself be current —
    # an old stored snapshot may never alert on its own stale state
    obs_age = _age_s(proj.get("captured_at"), now)
    if obs_age is None:
        obs_age = age
    if obs_age is None or obs_age > ALERT_MAX_OBS_AGE_S:
        return {"eligible": False, "reason": "stale_observation"}
    # the accepted GAME STATE must be current too (audit §6): both the
    # projector observation AND the authoritative state (DOM or WS) have
    # to be inside their bounds before anything can alert
    if state_age is None or state_age > ALERT_MAX_STATE_AGE_S:
        return {"eligible": False, "reason": "stale_state"}
    pct = proj.get("progress_pct")
    if is_terminal_checkpoint(
            classification=proj.get("classification") or game.get("classification"),
            elapsed_minutes=proj.get("elapsed_game_minutes"),
            # progress_pct is 0..100; the terminal rule reads a 0..1 fraction
            progress=(pct / 100.0 if pct is not None else None),
            quarter=period_quarter(proj.get("period_label")),
            clock=proj.get("clock"),
            period_label=proj.get("period_label"),
            game_status=game.get("status")):
        return {"eligible": False, "reason": "terminal_observation"}
    remaining = proj.get("remaining_game_minutes")
    if remaining is None or remaining < ALERT_MIN_REMAINING_MINUTES:
        return {"eligible": False, "reason": "below_min_remaining"}
    return {"eligible": True, "reason": None}


def _quality_map(conn: sqlite3.Connection,
                 source_game_ids: list[str]) -> dict[str, dict]:
    """Authoritative game_quality state for a set of games (M009-M5
    frontend integrity).

    game_quality is written ONLY by the scorecard quality gate, and only
    ever with status='INVALID' + reason.  A game absent from the map is
    therefore analytically valid.  Frontend eligibility MUST read this
    map — never re-derive validity from snapshot heuristics in the
    browser (the backend gate is the single source of truth).
    """
    if not source_game_ids:
        return {}
    has = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' "
        "AND name='game_quality'").fetchone()
    if not has:
        # scorecard tables absent (bare pipeline DB) — nothing flagged
        # INVALID, everything eligible.
        return {}
    qmarks = ",".join("?" * len(source_game_ids))
    return {
        r["source_game_id"]: {"status": r["status"], "reason": r["reason"]}
        for r in conn.execute(
            f"SELECT source_game_id, status, reason FROM game_quality "
            f"WHERE source_game_id IN ({qmarks})", source_game_ids)
    }


def _load_games(conn: sqlite3.Connection, classification: Optional[str] = None,
                limit: int = 100) -> list[dict]:
    q = "SELECT * FROM games"
    params: tuple = ()
    if classification:
        q += " WHERE classification=?"
        params = (classification,)
    q += " ORDER BY last_seen_at DESC LIMIT ?"
    return [dict(r) for r in conn.execute(q, params + (limit,))]


def _load_snapshots(conn: sqlite3.Connection, source_game_id: str,
                    limit: int = 400, since: Optional[str] = None) -> list[dict]:
    """Snapshots for a game ascending; ``since`` (clean epoch) restricts to
    post-epoch observations only — analytical views must never consume
    pre-epoch (legacy) observations."""
    q = """
        SELECT s.* FROM snapshots s
        JOIN games g ON g.id = s.game_id
        WHERE g.source_game_id = ?"""
    params: list = [source_game_id]
    if since:
        q += " AND s.captured_at >= ?"
        params.append(since)
    q += " ORDER BY s.captured_at ASC LIMIT ?"
    params.append(limit)
    return [dict(r) for r in conn.execute(q, params)]


def _load_snapshot_tail(conn: sqlite3.Connection, source_game_id: str,
                        limit: int = 25) -> list[dict]:
    """The game's MOST RECENT post-epoch snapshots, newest first.

    Settlement data (final score / terminal state) lives at the END of a
    game's timeline, which the ascending ``_load_snapshots`` window can
    truncate on very long games — the tail guarantees the final rows are
    always visible to the outcome settlement.
    """
    q = """
        SELECT s.* FROM snapshots s
        JOIN games g ON g.id = s.game_id
        WHERE g.source_game_id = ? AND s.captured_at >= ?
        ORDER BY s.captured_at DESC LIMIT ?"""
    return [dict(r) for r in conn.execute(
        q, (source_game_id, CLEAN_DATA_EPOCH, limit))]


# ── OUTCOME BLOCK CACHE (2026-11-22) ────────────────────────────────────
# Every id in ``/api/v4/alert-outcomes`` costs one ``_load_snapshot_tail``
# (500 rows via a JOIN + temp b-tree).  Measured on prod: ~0.85 s per game,
# i.e. ~170 s for the panel's 200 ids — and the panel + the health monitor
# asked again on every poll, so a handful of dashboard tabs filled the anyio
# thread pool (40) and /static/* could not get a thread (the dashboard "could
# not load" while /healthz stayed green).
#
# Caching rule: a SETTLED block is immutable (final + trigger lines come from
# stored rows and a settled ``game_results`` entry) → cached for the process;
# an unsettled block only has to be fresher than the poll interval → short
# TTL.  The key carries the DB path so a test/other deployment can never be
# served another database's block.
_OUTCOME_CACHE: dict[tuple, tuple[float, dict, bool]] = {}
_OUTCOME_CACHE_LOCK = threading.Lock()
_OUTCOME_CACHE_MAX = 4000


def _outcome_cache_ttl_s() -> float:
    try:
        return max(0.0, float(os.environ.get("BLM_OUTCOME_CACHE_TTL_S", "30")))
    except (TypeError, ValueError):
        return 30.0


def _outcome_cache_get(key) -> Optional[dict]:
    with _OUTCOME_CACHE_LOCK:
        hit = _OUTCOME_CACHE.get(key)
    if hit is None:
        return None
    at, block, settled = hit
    if settled:
        return block
    if (time.monotonic() - at) <= _outcome_cache_ttl_s():
        return block
    return None


def _outcome_cache_put(key, block: dict, *, settled: bool) -> None:
    with _OUTCOME_CACHE_LOCK:
        _OUTCOME_CACHE[key] = (time.monotonic(), block, bool(settled))
        if len(_OUTCOME_CACHE) > _OUTCOME_CACHE_MAX:
            drop = [k for k, (_, _, s) in _OUTCOME_CACHE.items() if not s][:1000]
            for k in drop:
                _OUTCOME_CACHE.pop(k, None)


def _load_collector_state() -> Optional[dict]:
    try:
        if STATE_FILE.exists():
            return json.loads(STATE_FILE.read_text())
    except Exception:
        pass
    return None


# The collector persists per-game recovery maps (last_market_at,
# last_market_attempt_at, market_attempt_streaks) inside its state file.  They
# are crash-recovery data, not health data, and they grow with every game ever
# seen — at ~900 games the /status payload measured 3.15 MB.  The dashboard
# polls /status every 10 s with an 8 s hard abort, so a remote/slow client
# timed out and painted "API/DATA UNAVAILABLE — collector state cannot be
# verified".  /status serves the health block only; the maps stay in the state
# file and are exposed as counts so diagnostics can still see their size.
_STATUS_HEAVY_STATE_KEYS = ("last_market_at", "last_market_attempt_at",
                            "market_attempt_streaks")


def _slim_collector_state(state: Optional[dict]) -> Optional[dict]:
    if not isinstance(state, dict):
        return state
    slim = dict(state)
    omitted = {}
    for key in _STATUS_HEAVY_STATE_KEYS:
        value = slim.pop(key, None)
        if isinstance(value, dict):
            omitted[key] = len(value)
    if omitted:
        slim["omitted_map_sizes"] = omitted
    return slim


def _canonical_display(game: dict) -> None:
    """Betual presentation normalization at the API boundary.

    The collector has normalized at ingestion since 2026-09-12; rows
    persisted BEFORE that fix still carry the marker.  Served canonical
    names must never show it, so Betual-origin games are normalized here
    too — the same idempotent, classification-gated transform (raw source
    names stay preserved in snapshots.raw_json provenance).  A no-op for
    every other classification and for already-canonical names.
    """
    if (game.get("classification") or "") != "BETUAL_NBA":
        return
    game["home_team"] = normalize_betual_team(game.get("home_team"))
    game["away_team"] = normalize_betual_team(game.get("away_team"))


def _db_stats(conn: sqlite3.Connection, now: datetime) -> dict:
    # EMPTY-DATA FIX (diagnostic 2026-09-25): /api/v4/status ran exact
    # COUNT(*)/GROUP BY aggregates over the ~2M-row snapshots table on
    # EVERY poll — on the production database those scans alone took
    # minutes and (with the reference scans) starved the sync worker
    # pool, so /status hung exactly like /live.  Snapshot counts are
    # presentation metadata, not model input, so they are served as
    # MAX(rowid) estimates (O(1) on SQLite — rowid is the b-tree key).
    # The games table is small (24k rows) and its exact aggregates stay.
    per_class: dict[str, dict] = {}
    for r in conn.execute(
        "SELECT classification, COUNT(*) AS c FROM games GROUP BY classification"
    ):
        per_class[r["classification"]] = {"games": r["c"], "snapshots": 0}
    snap_total = conn.execute(
        "SELECT COALESCE(MAX(rowid), 0) AS c FROM snapshots"
    ).fetchone()["c"]
    # Last-snapshot freshness — per-classification INDEX SEEK (measured
    # 0.2 ms per class on the production DB).
    # HISTORY (two defects this line replaced):
    #   * pre-2026-09-25: unbounded MAX(captured_at) scanned the whole
    #     ~2M-row snapshots table on every poll (>60 s).
    #   * 2026-09-25 "fix": ORDER BY captured_at DESC LIMIT 1 with no
    #     WHERE — captured_at is the SECOND column of the only usable
    #     index (classification, captured_at), so this scanned the same
    #     2M index entries and /status hung 87 s per poll while /live
    #     (cached) answered instantly.  That hang is what made the
    #     dashboard report COLLECTOR OFFLINE during a fully healthy
    #     collection run (2026-09-26 01:0xZ incident).
    # An equality on the LEADING index column (classification) turns the
    # same ORDER BY into an O(log n) backward index seek.  Classification
    # values come from the tiny games GROUP BY above, so no class is ever
    # missed; the overall last_snapshot_at is the max over classes.
    last = None
    for cls in per_class:
        row = conn.execute(
            "SELECT captured_at FROM snapshots "
            "WHERE classification = ? "
            "ORDER BY captured_at DESC LIMIT 1",
            (cls,),
        ).fetchone()
        if row and row[0] and (last is None or row[0] > last):
            last = row[0]
    # Per-class SNAPSHOT breakdown intentionally NOT scanned here: it is
    # presentation metadata (no model or alert input reads it), and an
    # exact per-class GROUP BY is another whole-table scan on the request
    # path.  Volume monitoring uses total_snapshots below; exact per-class
    # counts remain available from the stats worker's per_classification
    # payload (fingerprint_stats.compute_stats), which scans off-path.
    live = conn.execute("""
        SELECT COUNT(*) AS c FROM games g
        WHERE g.status = 'live'
          AND EXISTS (SELECT 1 FROM snapshots s
                      WHERE s.game_id = g.id
                        AND s.captured_at >= ?)
    """, (now.replace(microsecond=0).isoformat(),)).fetchone()["c"]
    return {
        "total_games": conn.execute("SELECT COUNT(*) AS c FROM games").fetchone()["c"],
        "total_snapshots": snap_total,   # MAX(rowid) estimate — see note above
        "reconciliations": conn.execute(
            "SELECT COUNT(*) AS c FROM reconciliation").fetchone()["c"],
        "reconciled_ok": conn.execute(
            "SELECT COUNT(*) AS c FROM reconciliation WHERE result='matched'"
        ).fetchone()["c"],
        "per_class": per_class,
        "last_snapshot_at": last,
        "last_snapshot_age_s": _age_s(last, now),
        "live_games": live,
    }


# ────────────────────────────────────────────────────────────────────────
# Router
# ────────────────────────────────────────────────────────────────────────

router = APIRouter(prefix="/api/v4", tags=["blm-v4"])

# Fresh-state cache: one shared entry for the /status game_state_freshness
# block (see _freshest_game_state).  The bucketed key re-derives the value
# at most once per _FRESH_STATE_CACHE_S across ALL polls.
_FRESH_STATE_LOCK = threading.Lock()
_FRESH_STATE_CACHE: dict = {"key": None, "value": None}
_FRESH_STATE_CACHE_S = 20
#: Any accepted game state older than this is hours stale by definition —
#: the state-age indicator renders minutes.  Scanning only this window
#: keeps the freshest-state lookup off the months-deep history.
_STATE_LOOKBACK_S = 24 * 3600

# Historical-context routes (league/state-relative UNDER context) —
# registered on the SAME router so the live surface stays unified.
try:
    from blm_v4.api_historical_context import register as _register_hist_ctx
    _register_hist_ctx(router)
except Exception:  # pragma: no cover - context layer is optional at boot
    pass


# Pathological-DB guard for the freshness probes below: the LIMIT can
# only bind when the newest million rows are ALL incomplete, which
# append-only capture never produces (rows are ~99% complete).
_FRESH_STATE_SCAN_CAP = 1_000_000


def _freshest_game_state(conn: sqlite3.Connection,
                         now: datetime) -> dict:
    """Freshest COMPLETE game state across the live collection (score AND
    quarter-bearing), from either source: the DOM snapshots table or the
    WS market_observations feed.  This is the number the dashboard's
    STATE-AGE indicator renders — distinct from response generation time
    and from collector heartbeat (audit 2026-09-16 §8)."""
    # FRESHNESS-SEEK FIX (2026-09-26 incident): BOTH probes below are
    # rowid-desc first-match walks — 0.1 ms measured on the production DB.
    # History: the original unbounded MAX(captured_at) over the
    # completeness predicates read months of rows per poll (minutes); the
    # 2026-09-25 fix restricted to a 24 h window and cached the result,
    # but a windowed MAX is STILL a full scan — no index leads with
    # captured_at for either predicate (idx_snapshots_class_captured
    # leads with classification; idx_market_obs_type leads with
    # source_game_id), so the WS probe alone measured >240 s standalone
    # and /status kept hanging on every cache-missing poll.
    # Capture is append-only (rows written newest-last), so the newest
    # COMPLETE observation is found by walking the rowid b-tree BACKWARD
    # and taking the first row that satisfies the completeness
    # predicates.  The 24 h window is intentionally dropped: a walk that
    # returns an old timestamp is the honest truth (collector down → big
    # state age → dashboard shows stale) where a windowed None would hide
    # the outage.  None ⇒ no complete state at all.
    try:
        dom = conn.execute(
            "SELECT captured_at FROM snapshots "
            "WHERE home_score IS NOT NULL AND away_score IS NOT NULL "
            "AND quarter IS NOT NULL "
            "ORDER BY rowid DESC LIMIT ?",
            (_FRESH_STATE_SCAN_CAP,)).fetchone()
        dom = dom[0] if dom else None
        ws = conn.execute(
            "SELECT captured_at FROM market_observations "
            "WHERE market_type='MatchTotal' AND period_label IS NOT NULL "
            "AND clock IS NOT NULL AND home_score IS NOT NULL "
            "AND away_score IS NOT NULL "
            "ORDER BY rowid DESC LIMIT ?",
            (_FRESH_STATE_SCAN_CAP,)).fetchone()
        ws = ws[0] if ws else None
        candidates = [("dom", dom)] + ([("ws", ws)] if ws else [])
        best_source, best_ts = max(
            ((s, t) for s, t in candidates if t),
            key=lambda st: st[1], default=(None, None))
        return {
            "source": best_source,
            "state_observed_at": best_ts,
            "state_age_seconds": (round(_age_s(best_ts, now), 1)
                                  if best_ts else None),
        }
    except Exception:
        return {"source": None, "state_observed_at": None,
                "state_age_seconds": None}


@router.get("/status")
def v4_status() -> dict:
    now = datetime.now(timezone.utc)
    state = _load_collector_state()
    try:
        conn = _connect()
    except Exception:
        return {"status": "offline", "collector": _slim_collector_state(state),
                "db": None, "server_time": now.isoformat()}
    try:
        db = _db_stats(conn, now)
        # freshest complete game state (DOM or WS) — read on the SAME open
        # connection (audit 2026-09-16 §8)
        db["game_state_freshness"] = _freshest_game_state(conn, now)
    finally:
        conn.close()
    # collector status: running (heartbeat fresh, capture working), idle
    # (heartbeat fresh, cycle completed, board EMPTY upstream — nothing to
    # collect), stalled (heartbeat fresh but a cycle did not complete),
    # offline (heartbeat age > 90 s)
    if state is None:
        col_status = "offline"
    else:
        last_tick_age = _age_s(state.get("last_tick_at"), now)
        if last_tick_age is not None and last_tick_age <= 90:
            raw = state.get("status")
            col_status = raw if raw in ("running", "idle") else "stalled"
        else:
            col_status = "offline"
    # TWO distinct freshness surfaces (audit 2026-09-16 §8):
    #   db.last_snapshot_at     — collector write recency
    #   db.game_state_freshness — freshest COMPLETE game state, DOM or WS
    # The header's STALE pill must read the second (state age), never the
    # response age alone: a freshly-generated JSON can carry a minutes-old
    # game state.
    return {
        "status": col_status,
        "collector": _slim_collector_state(state),
        "db": db,
        "server_time": now.isoformat(),
    }


def _settled_result(source_game_id: str) -> Optional[tuple]:
    """The scorecard's authoritative settled final for one game.

    ``game_results`` rows with ``final_result_status='OK'`` are the
    backend's game-final data of record (the store the whole settlement
    and calibration surface reads).  Returns ``(final_total,
    result_at)`` or None when the game has no provable settled final —
    UNKNOWN/INVALID rows are never treated as a final.
    """
    try:
        conn = _connect()
        try:
            row = conn.execute(
                "SELECT final_total, result_at FROM game_results "
                "WHERE source_game_id = ? AND final_result_status = 'OK'",
                (source_game_id,),
            ).fetchone()
        finally:
            conn.close()
    except Exception:
        return None
    if row is None:
        return None
    ft = _f(row["final_total"])
    if ft is None:
        return None
    return (ft, row["result_at"])


def _settled_result_map(source_game_ids: list) -> dict:
    """Batched ``_settled_result`` for the /live list (one query).

    Only OK rows map to ``(final_total, result_at)``; games without a
    provable settled final are simply absent.
    """
    ids = [i for i in source_game_ids if i]
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    try:
        conn = _connect()
        try:
            rows = conn.execute(
                f"SELECT source_game_id, final_total, result_at "
                f"FROM game_results "
                f"WHERE source_game_id IN ({marks}) "
                f"AND final_result_status = 'OK'",
                ids,
            ).fetchall()
        finally:
            conn.close()
    except Exception:
        return {}
    out = {}
    for r in rows:
        ft = _f(r["final_total"])
        if ft is not None:
            out[r["source_game_id"]] = (ft, r["result_at"])
    return out


# ── CANONICAL TRIGGER-LINE STORE (ruling 2026-09-20) ───────────────────
# The pace projector's clean_projections store is the canonical source of
# the FROZEN trigger line (the 218-flip audit found the snapshots series
# and clean_projections disagreeing at the same boundary instant in 121
# verified cases).  trigger_observation now takes the projector rows as
# the primary line feed with the snapshots as fallback; this loader is the
# ONE place that reads them, batched per poll and TTL-cached like the
# historical-context block (display-adjacent provenance, immaterial
# staleness; errors are never cached).
_PROJ_LINE_CACHE: dict[str, tuple[float, list]] = {}
_PROJ_LINE_LOCK = threading.Lock()
_PROJ_LINE_TTL_S = 60.0


def _projection_lines_map_uncached(source_game_ids: list) -> dict:
    """Batched clean_projections line series per game — READ-ONLY,
    failure-isolated.  Only the fields the line authority consumes are
    selected (live_total_line, captured_at, progress_pct,
    elapsed_game_minutes), ordered ascending by capture.  Games without
    clean_projections rows are simply absent — trigger_observation then
    falls back to the snapshots series."""
    ids = [i for i in source_game_ids if i]
    if not ids:
        return {}
    clean_path = _db_path().parent / "blm_metrics_clean.db"
    if not clean_path.exists():
        return {}
    marks = ",".join("?" for _ in ids)
    try:
        conn = sqlite3.connect(f"file:{clean_path}?mode=ro", uri=True,
                               timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(
                f"SELECT p.source_game_id, p.live_total_line, p.captured_at, "
                f"p.progress_pct, p.elapsed_game_minutes, "
                f"o.classification AS classification "
                f"FROM clean_projections p "
                f"LEFT JOIN clean_observations o ON o.id = p.observation_id "
                f"WHERE p.source_game_id IN ({marks}) "
                f"ORDER BY p.source_game_id, p.captured_at, p.id",
                ids,
            ).fetchall()
        finally:
            conn.close()
    except Exception:
        return {}
    out: dict[str, list] = {}
    for r in rows:
        out.setdefault(r["source_game_id"], []).append({
            "live_total_line": r["live_total_line"],
            "captured_at": r["captured_at"],
            "progress_pct": r["progress_pct"],
            "elapsed_game_minutes": r["elapsed_game_minutes"],
            "classification": r["classification"],
        })
    return out


def _projection_lines_map(source_game_ids: list) -> dict:
    """``_projection_lines_map_uncached`` behind a short per-process TTL
    cache (the historical-context pattern).  Failure semantics unchanged:
    errors are not cached, so a transient clean-DB failure retries on the
    next poll."""
    ids = [i for i in source_game_ids if i]
    if not ids:
        return {}
    now = time.monotonic()
    with _PROJ_LINE_LOCK:
        hit = _PROJ_LINE_CACHE.get(ids[0])
        if hit and now - hit[0] < _PROJ_LINE_TTL_S \
                and set(ids) <= set(hit[1].keys()):
            return {i: hit[1][i] for i in ids if i in hit[1]}
    fresh = _projection_lines_map_uncached(ids)
    if fresh:
        with _PROJ_LINE_LOCK:
            _PROJ_LINE_CACHE[ids[0]] = (now, fresh)
            if len(_PROJ_LINE_CACHE) > 64:
                cutoff = now - _PROJ_LINE_TTL_S
                for k in [k for k, (t, _) in _PROJ_LINE_CACHE.items()
                          if t < cutoff]:
                    del _PROJ_LINE_CACHE[k]
    return {i: fresh[i] for i in ids if i in fresh}


# a module-level sentinel so the in-process betting worker can pass an
# ── /LIVE SINGLE-FLIGHT + SHORT-TTL CACHE (directive 2026-10-01) ─────────
# /api/v4/live is a SYNC route, so FastAPI runs its body on the AnyIO worker
# pool (default CapacityLimiter = 40).  The body is a per-game deep analysis
# (snapshot tails + historical context + pace projector for every served
# game) that costs tens of seconds on the production DB, while the dashboard
# polled it every 5 s with NO overlap guard.  Requests therefore piled up,
# every pool token was consumed by /live, and the framework work that runs
# on that SAME pool starved — FileResponse for /login and StaticFiles for
# the dashboard's JS/CSS — so the page could not even load its assets, and
# the 8 s /status poll timed out and was painted as "COLLECTOR OFFLINE"
# (2026-10-01 incident).
#
# Fix: at most ONE analysis runs at a time (single-flight), its result is
# reused for a short TTL, and concurrent callers are served the last
# completed payload (stale-while-revalidate) instead of each launching
# their own analysis.  This changes WHERE the same numbers come from —
# never the analysis itself: the build body below is the pre-existing
# route body, byte-for-byte.
#
# Every threshold is read from the environment PER CALL so tests (and any
# operator) can retune without a reimport; TTL 0 disables caching entirely
# and makes every call build afresh (the pre-fix semantics the rest of the
# suite relies on — see tests/conftest.py).
def _live_env(name: str, dflt: float) -> float:
    try:
        return float(os.environ.get(name, dflt))
    except (TypeError, ValueError):
        return dflt


_LIVE_LOCK = threading.Lock()
_LIVE_CACHE: dict[str, dict] = {}                 # key -> {value, at}
_LIVE_INFLIGHT: dict[str, threading.Event] = {}   # key -> build-complete event
_LIVE_FAILED_AT: dict[str, float] = {}            # key -> mono of last failure
#: The cache is keyed by `classification`; bound it so an unusual client
#: cannot grow the dict without limit (the _PROJ_LINE_CACHE pattern).
_LIVE_MAX_KEYS = 16


def _live_payload(classification: Optional[str]) -> dict:
    """Single-flight, short-TTL access to the /live analysis.

    Exactly one caller builds; everyone else reuses the fresh payload or
    the last completed one.  A failed build is NEVER cached as a value and
    never poisons a good payload: it clears its in-flight marker, wakes any
    waiter, and arms a short fail-fast cooldown so a burst of concurrent
    callers cannot each re-run the expensive analysis against a broken
    database.
    """
    key = classification or ""
    # TTL bounds how often the analysis may run; the served payload is never
    # older than this under normal cadence.
    ttl = _live_env("BLM_LIVE_CACHE_TTL_S", 5.0)
    # Absolute staleness bound: a concurrent caller is served the last
    # completed payload while it is younger than this.  Bounded (never
    # indefinite) and VISIBLE — the payload carries generated_at, so the
    # dashboard's freshness pill reports the age.  A long build on the
    # production DB means this path is the normal steady state, not an
    # error: serving a knowably-old payload beats erroring out.
    max_stale = _live_env("BLM_LIVE_MAX_STALE_S", 300.0)
    # Bounded wait, used ONLY when there is no payload at all (cold start).
    # Deliberately short so a caller cannot park a pool token for long.
    wait_s = _live_env("BLM_LIVE_SINGLEFLIGHT_WAIT_S", 8.0)
    # After a failed build, concurrent callers fail fast for this long
    # instead of each re-running the expensive analysis.
    cooldown = _live_env("BLM_LIVE_ERROR_COOLDOWN_S", 5.0)

    ev = None
    leader = False
    with _LIVE_LOCK:
        now = time.monotonic()
        entry = _LIVE_CACHE.get(key)
        if entry is not None and ttl > 0 and (now - entry["at"]) < ttl:
            return entry["value"]
        inflight = _LIVE_INFLIGHT.get(key)
        if inflight is None:
            # Nobody is building.  Fail fast when the previous attempt has
            # just failed and there is nothing good to serve: a burst of
            # callers must not each re-run the expensive analysis against a
            # broken database.
            if entry is None and (now - _LIVE_FAILED_AT.get(key, 0.0)) < cooldown:
                raise HTTPException(
                    status_code=503,
                    detail="live payload temporarily unavailable")
            ev = threading.Event()
            _LIVE_INFLIGHT[key] = ev
            leader = True
        else:
            # A build is already running.  Serve the last completed payload
            # so a caller never parks a pool token waiting on it; only fall
            # through to a bounded wait when there is nothing usable.
            if entry is not None and (now - entry["at"]) < max_stale:
                return entry["value"]
            if entry is None and (now - _LIVE_FAILED_AT.get(key, 0.0)) < cooldown:
                raise HTTPException(
                    status_code=503,
                    detail="live payload temporarily unavailable")

    if not leader:
        # Nothing within the staleness bound: wait (bounded) for the
        # in-flight build, then serve whatever it produced.
        waiter = _LIVE_INFLIGHT.get(key)
        if waiter is not None:
            waiter.wait(timeout=max(0.0, wait_s))
        with _LIVE_LOCK:
            entry = _LIVE_CACHE.get(key)
        if entry is not None:
            return entry["value"]
        raise HTTPException(
            status_code=503, detail="live payload temporarily unavailable")

    try:
        value = _v4_live_uncached(classification)
    except BaseException:
        # Never cache a failure, never poison a good payload, never leak the
        # in-flight marker.  If a payload within the staleness bound is still
        # held, serve it: a FAILED REFRESH must degrade to the last known
        # good view rather than take the dashboard down.  Either way, arm the
        # fail-fast cooldown so a burst cannot each re-run the analysis.
        with _LIVE_LOCK:
            _LIVE_INFLIGHT.pop(key, None)
            _LIVE_FAILED_AT[key] = time.monotonic()
            fallback = _LIVE_CACHE.get(key)
            ev.set()
        if fallback is not None and \
                (time.monotonic() - fallback["at"]) < max_stale:
            return fallback["value"]
        raise
    with _LIVE_LOCK:
        _LIVE_CACHE[key] = {"value": value, "at": time.monotonic()}
        _LIVE_FAILED_AT.pop(key, None)
        _LIVE_INFLIGHT.pop(key, None)
        if len(_LIVE_CACHE) > _LIVE_MAX_KEYS:
            for k in sorted(_LIVE_CACHE,
                            key=lambda k: _LIVE_CACHE[k]["at"]
                            )[:len(_LIVE_CACHE) - _LIVE_MAX_KEYS]:
                _LIVE_CACHE.pop(k, None)
        ev.set()
    return value


@router.get("/live")
def v4_live(classification: Optional[str] = Query(None)) -> dict:
    """LIVE view, single-flight + short-TTL cached (see ``_live_payload``).

    The analysis and its fields are unchanged; only the concurrency
    behaviour is: one build at a time, reused for ``BLM_LIVE_CACHE_TTL_S``,
    with concurrent callers served the last completed payload instead of
    each launching their own analysis.
    """
    return _live_payload(classification)


def _v4_live_uncached(classification: Optional[str] = Query(None)) -> dict:
    """LIVE view — CLEAN post-epoch games ONLY (the frontend's current
    analytical surface).  Legacy/pre-clean games never appear here; their
    data is reachable only through explicitly labeled legacy paths.
    Analysis is computed exclusively from post-epoch observations."""
    now = datetime.now(timezone.utc)
    own_conn = True
    conn = _connect()
    try:
        games = _load_games(conn, classification)
        # clean-data boundary: exclude games that started before the epoch
        games = [g for g in games
                 if is_clean_ts(g.get("first_seen_at"))]
        qm = _quality_map(conn, [g["source_game_id"] for g in games])
        # authoritative settled finals (scorecard game_results, OK rows):
        # the backend's game-final data of record for outcome settlement
        settled = _settled_result_map([g["source_game_id"] for g in games])
        # canonical trigger-line store (ruling 2026-09-20): the pace
        # projector's clean_projections series per game — the line feed
        # trigger_observation reads FIRST, snapshots as fallback
        proj_lines = _projection_lines_map(
            [g["source_game_id"] for g in games])
        # full post-epoch timeline per game, newest-first (settlement tail
        # preserved even when the timeline exceeds _load_snapshots' window)
        tails = {g["source_game_id"]:
                 _load_snapshot_tail(conn, g["source_game_id"], limit=500)
                 for g in games}
        out = []
        for g in games:
            _canonical_display(g)
            tail = tails.get(g["source_game_id"]) or []
            rows = list(reversed(tail))[:400]   # ascending window (latest N)
            if not rows:
                # games table entry with no post-epoch snapshots yet —
                # still show it (NULL fields, never legacy fallback)
                out.append(_analyze_game(g, [], now, conn,
                                         quality=qm.get(g["source_game_id"])))
            else:
                out.append(_analyze_game(g, rows, now, conn,
                                         quality=qm.get(g["source_game_id"])))
        # League-specific pace reference (mean settled final total /
        # regulation minutes per canonical competition) and the per-
        # competition average Q3 pace.  Served so the browser compares
        # REQUIRED pace against the game's OWN league without carrying a
        # competition table of its own.  EMPTY-DATA FIX (diagnostic
        # 2026-09-25): both are read from the background
        # PaceReferenceWorker's last completed scan — NEVER computed on
        # this request path (the Q3 scan is a minutes-long whole-table
        # GROUP BY on the production DB and hung every poll behind it).
        # Until the first scan lands the references are {} (warmup): the
        # alert layer's documented fail-closed behavior — no reference,
        # no alert — self-heals within one scan.  Failure isolation is
        # unchanged: an unreadable population yields {} and the alert
        # layer produces nothing rather than borrowing a number.
        pace_reference = _pace_reference(conn)
        q3_reference = _q3_pace_reference(conn)
        line_reference = _line_reference(conn)
    finally:
        if own_conn:
            conn.close()
    out.sort(key=lambda g: (not g["live"], -(g["age_s"] or 0)))
    for g in out:
        g["data_quality"] = CLEAN
        # this game's observation stream, ascending — the SHARED source of
        # both the settled outcome and the frozen trigger line, so the two
        # can never read a different market
        try:
            rows_asc = list(reversed(tails.get(g["game_id"]) or []))
        except Exception:
            rows_asc = []
        # ── FINAL OUTCOME settlement (sibling block, never part of the
        # under_alert contract): per-checkpoint UNDER / OVER / PUSH against
        # the IMMUTABLE trigger market total, computed ONLY when the game
        # has a provable final result — an active alert has no outcome, and
        # no pace relationship is ever read as one.  Built FIRST because it
        # is the authority for the frozen trigger line the live alert below
        # reports.  Failure-isolated like every other per-game block.
        try:
            g["under_alert_outcome"] = under_alert_outcome(
                rows_asc, g.get("classification"),
                settled=settled.get(g.get("game_id")),
                projection_rows=proj_lines.get(g.get("game_id")))
        except Exception:
            g["under_alert_outcome"] = {"status": None}
        # The actionable UNDER verdict, computed HERE and consumed verbatim
        # by every surface — the browser never reconstructs the condition.
        # Failure isolated per game: an unexpected shape yields an inactive
        # block rather than breaking the payload.
        try:
            proj = g.get("projector") or {}
            entry = pace_reference.get(g.get("competition_slug")) or {}
            # The FROZEN trigger line — the market total in force when the
            # alert's checkpoint was reached.  Read from the SAME authority
            # the settlement above uses (trigger_observation), so the live
            # alert and its eventual verdict can never disagree about the
            # line, and it stays fixed when the market moves afterwards.
            # Derived here, OUTSIDE the market gate below: the gate decides
            # liveness and never re-selects a line.
            cp = checkpoint_for(proj.get("progress_pct"))
            trig = (trigger_observation(rows_asc, cp, g.get("classification"),
                                        projection_rows=proj_lines.get(
                                            g.get("game_id")))
                    if cp is not None else {})
            trigger = {"trigger_line": trig.get("total_line"),
                       "trigger_progress": trig.get("progress"),
                       "trigger_captured_at": trig.get("captured_at")}
            # AUTHORITATIVE MARKET GATE (directive LIVE MARKETS ONLY,
            # 2026-09-12): the quantitative condition is necessary but NOT
            # sufficient.  An active alert also requires a genuinely live
            # game AND a live market line, so a market that was live and has
            # since gone stale — or a finished game whose line is still
            # stored — can never keep presenting itself as a current live
            # opportunity.  The genuine-live verdict and its reason are the
            # values this payload ALREADY publishes (g["live"] /
            # g["live_reason"]), so there is one live definition here, not
            # two that could drift.  The reason is EXPOSED in the sibling
            # block: suppression is never silent, and the quantitative
            # numbers are still served.
            # STALE-STATE GATE (audit 2026-09-16 §6): the authoritative
            # game-state age is folded into the eligibility verdict — a
            # game whose accepted state (DOM or WS) is older than the
            # documented ALERT_MAX_STATE_AGE_S bound is never eligible,
            # with the explicit reason stale_state (fail closed, reported).
            # No pace/remaining input is ever adjusted to compensate.
            eligibility = under_alert_eligibility(
                proj.get("market_status"), g.get("live"), g.get("live_reason"))
            state_age = ((g.get("game_state_freshness") or {})
                         .get("state_age_seconds"))
            if eligibility["eligible"] and (
                    state_age is None
                    or state_age > ALERT_MAX_STATE_AGE_S):
                eligibility = {"eligible": False,
                               "reason": "stale_state"}
            # SCORE-PROVABILITY GATE: a PRESENT but impossible score (0-0 at
            # a 75% checkpoint) is not a live opportunity — the required pace
            # would be arithmetic on a missing scoreboard, which is exactly
            # the phantom the executor's own score_reason() refuses.  The
            # same verdict suppresses BOTH alert families here (the Q3 break
            # consumes this eligibility), so the panel never shows a
            # condition the scoreboard cannot support.  An ABSENT score is
            # left to the pace layer, which then has no required pace either.
            eligibility = alert_eligibility_with_score(
                eligibility, proj.get("current_total_points"))
            g["under_alert_eligibility"] = eligibility
            # the LIVE TRADE combo — computed HERE because the league average
            # pace is only available on this side; served so the executor and
            # the badge cannot disagree about it.
            # FIVE legs, ONE served verdict (docs/rag/15_EDGE_FINDINGS.md
            # §15.7, 2026-10-12 third revision): the TRADE pace bar
            # (ratio > 1.04), the SHORTFALL (required - actual >= 0.0), the
            # TRADE band (75-92), the scored-points floor (>= 70) AND the under
            # price (>= 1.60, the flat TRADE floor).  All five are computed on
            # this side (the league average, the projector row and the market
            # row live here), and the executor consumes the boolean so it CANNOT
            # disagree with the engine about any leg.
            # ── LINE-MOVEMENT VOLATILITY leg (new trade leg, operator-
            # approved; docs/rag/15_EDGE_FINDINGS.md §15.8).  A game trades
            # only when its line is provably FLAT: |entry_line - open_line|
            # / league_avg_line < TRADE_MOVE_MAX.  ``open_line`` is the FIRST
            # CAPTURED live line for the game (clean_observations), NOT the
            # true market open (market.opening_line); ``league_avg_line`` is
            # the precomputed per-competition mean (LineReferenceWorker).
            # FAILS CLOSED: an unprovable open line or league average
            # REFUSES — an unprovable move must not license a trade.
            _lineref = line_reference or {}
            _lmavg = (_lineref.get("avg") or {}).get(
                g.get("competition_slug")) or {}
            league_avg_line = _lmavg.get("avg_line")
            _lopen = (_lineref.get("open") or {}).get(g.get("game_id")) or {}
            open_line = _lopen.get("line")
            entry_line = (g.get("market") or {}).get("total_line")
            _entry_at = (g.get("market") or {}).get("total_line_at")
            _open_at = _lopen.get("at")
            history_s = None
            _a, _b = _parse_ts(_open_at), _parse_ts(_entry_at)
            if _a is not None and _b is not None:
                history_s = (_b - _a).total_seconds()
            _move_norm = None
            try:
                if (entry_line is not None and open_line is not None
                        and league_avg_line):
                    _move_norm = round(
                        abs(float(entry_line) - float(open_line))
                        / float(league_avg_line), 6)
            except (TypeError, ValueError):
                _move_norm = None
            g["under_alert_line_move"] = {
                "entry_line": entry_line,
                "open_line": open_line,
                "league_avg_line": league_avg_line,
                "move_norm": _move_norm,
                "reason": trade_move_reason(
                    entry_line, open_line, league_avg_line,
                    history_s=history_s),
            }
            # ── COMPETITION-EXCLUSION leg (new trade leg, operator-approved;
            # docs/rag/15_EDGE_FINDINGS.md §15.9).  A game whose
            # competition_slug is in TRADE_EXCLUDED_COMPETITIONS (DEFAULT
            # 'cyber-basketball-2k26-matches' — the NBA 2K26 SIMULATED feed)
            # is REFUSED.  The slug is ALREADY SERVED in this payload — the
            # game dict's ``competition_slug``, set from the games-table row
            # by the detail builder and the SAME value the pace/line
            # references key by — so no new per-game query is issued here.
            # NOT fail-closed: an absent slug is NOT excluded (it would
            # silently kill all trading if the field ever vanished); it is
            # surfaced in ``under_alert_competition`` (known: False) instead.
            g["under_alert_competition"] = {
                "slug": g.get("competition_slug"),
                "known": bool(g.get("competition_slug")),
                "reason": trade_competition_reason(
                    g.get("competition_slug")),
            }
            g["under_alert_exec_armed"] = (
                not market_heat.tripped(
                    _db_path(),
                    _db_path().parent / "blm_metrics_clean.db")
                and trade_competition_reason(
                    g.get("competition_slug")) is None
                and exec_alert_reason(
                    proj.get("required_pts_per_min"), entry.get("avg_pace"),
                    proj.get("progress_pct")) is None
                and exec_shortfall_reason(
                    proj.get("required_pts_per_min"),
                    proj.get("actual_pts_per_min")) is None
                and execution_window_reason(proj.get("progress_pct")) is None
                and score_reason(proj.get("current_total_points")) is None
                and exec_price_reason(
                    (g.get("market") or {}).get("under_odds")) is None
                and trade_move_reason(
                    entry_line, open_line, league_avg_line,
                    history_s=history_s) is None
                and line_age_reason(
                    proj.get("captured_at"),
                    proj.get("market_captured_at")) is None)
            # ── THE NAMED COHORT (operator directive 2026-10-23): an alert must
            # say WHICH cohort it belongs to.  Same inputs as the gate above, so
            # the name can never disagree with the verdict: `code` is the
            # TIGHTEST cohort whose legs all hold (TC-X ⊂ TC-E ⊂ TC-S ⊂ TC-C ⊂
            # TC-W), `codes` lists every one of them, tightest first.
            # ADDITIVE — it reads the verdict, it never re-decides it.
            g["trade_cohort"] = resolve_cohort(
                progress_pct=proj.get("progress_pct"),
                total_points=proj.get("current_total_points"),
                required_pace=proj.get("required_pts_per_min"),
                avg_pace=entry.get("avg_pace"),
                actual_pace=proj.get("actual_pts_per_min"),
                under_price=(g.get("market") or {}).get("under_odds"),
                competition_slug=g.get("competition_slug"))
            g["under_alert_execution_window"] = _execution_window_block(
                proj.get("progress_pct"),
                (g.get("market") or {}).get("under_odds"),
                proj.get("current_total_points"),
                g["under_alert_exec_armed"])
            g["under_alert"] = under_alert_state(
                proj.get("actual_pts_per_min"), proj.get("required_pts_per_min"),
                entry.get("avg_pace"), proj.get("progress_pct"),
                entry.get("games"), eligible=eligibility["eligible"],
                **trigger)
            # ── HISTORICAL UNDER FINGERPRINT LAYER (authorization
            # 2026-09-21; C2 restored 2026-10-04) — the set C1, C2, C3, C5 + R2
            # evaluated as CONTEXT on every UNDER evaluation, NEVER a second alert
            # source and never a loosening of the condition above (the
            # active verdict was already decided verbatim by
            # under_alert_state).  Evaluated at the SAME checkpoint with
            # the SAME inputs the alert consumed (projector required
            # pace, competition_pace league average, and the game's Q3 pace
            # vs its competition's settled Q3
            # archive) — all available at the trigger instant.  Each
            # fingerprint is TRUE / FALSE / UNAVAILABLE; missing data is
            # reported, never silently treated as a pass.
            # fingerprint_count is RECORDED, never a threshold.
            g["under_alert_fingerprint"] = evaluate_fingerprints(
                proj.get("required_pts_per_min"), entry.get("avg_pace"),
                _q3_game_ppm(g, rows_asc),
                (q3_reference.get(g.get("competition_slug")) or {})
                .get("avg_q3_pace"),
                proj.get("recent_pace_3m"),
                proj.get("actual_pts_per_min"))
            # ── Q3 BREAK checkpoint (directive 2026-09-18) — ADDITIVE, a
            # sibling of the production alert above, never a replacement.
            # The Q3/Q4 break sits at exactly 75.0% progress (3 of 4
            # regulation quarters); the SAME eligibility verdict — genuine-
            # live, LIVE market, stale-state — that governs the production
            # alert governs this one.  The frozen line and the score BOTH
            # come from the boundary observation trigger_observation
            # attributes (score_at_observation reads the SAME row), so line
            # and score can never come from different moments.  The
            # condition is the production rule at the break's own geometry:
            # required = (line - Q3-end score) / one quarter, STRICTLY above
            # the game's OWN competition reference * 1.04.  Fail closed on
            # any missing operand — no boundary, no line, no league
            # reference, no alert.
            _qmin, _full = duration_for(g.get("classification"))
            _tq3 = (trigger_observation(rows_asc, 75, g.get("classification"),
                                        projection_rows=proj_lines.get(
                                            g.get("game_id")))
                    if _full else {})
            g["under_alert_q3_break"] = q3_break_snapshot(
                score_at_observation(rows_asc, 75, g.get("classification")),
                _tq3.get("total_line"),
                entry.get("avg_pace"),
                _qmin,
                eligible=eligibility["eligible"],
                trigger_progress=(
                    _tq3.get("progress") if _tq3 else None),
                trigger_captured_at=(
                    _tq3.get("captured_at") if _tq3 else None))
        except Exception:
            g["under_alert_eligibility"] = under_alert_eligibility(
                None, False, None)
            g["under_alert"] = under_alert_state(
                None, None, None, eligible=False)
            # the execution window fails closed identically — the badge must
            # never read BETTABLE from an absent block
            g["under_alert_execution_window"] = _execution_window_block(
                None, None, None, None)
            g["under_alert_exec_armed"] = False
            # the competition-exclusion leg's served block, present-but-safe
            # on the exception path (armed is already False, so no trade)
            g["under_alert_competition"] = {
                "slug": None, "known": False, "reason": None}
            # the line-movement leg fails closed identically — an absent
            # block must never read as a FLAT (provable) move
            g["under_alert_line_move"] = {
                "entry_line": None, "open_line": None,
                "league_avg_line": None, "move_norm": None,
                "reason": trade_move_reason(None, None, None)}
            # Q3 BREAK fails closed identically — an absent block is never
            # served, a present-but-inactive one is.
            g["under_alert_q3_break"] = q3_break_snapshot(
                None, None, None, None, eligible=False)
        # ── FINAL RESULT STATE (directive EVERY ENDED GAME ONCE RESULTED,
        # 2026-09-13): how an ENDED game is coloured once its authoritative
        # final is known.  Deliberately SEPARATE from the live alert above —
        # the alert decides whether the game currently qualifies for a
        # trading alert; this decides the game's settled result, and the
        # alert state must never gate whether a result colour exists.
        #
        # The final is the SAME authoritative value the settlement used
        # (``under_alert_outcome.final_total`` — the scorecard's
        # ``game_results`` OK row when one exists, else the terminal
        # observation), and the line is the SAME frozen trigger line the
        # alert would have fired against (``under_alert.trigger_line`` — the
        # market total in force at the game's checkpoint).  Only when no
        # trigger line is provable does it fall back to the market's
        # authoritative final line (``market.closing_line``), the line the
        # existing result/outcome system grades a game against.  So no new
        # betting interpretation is introduced: ONE comparison (final vs
        # line), reusing the existing authorities.  ``status`` is None until a
        # final exists, so an unfinished game is never coloured.
        try:
            oc = g.get("under_alert_outcome") or {}
            final = oc.get("final_total")
            line = (g.get("under_alert") or {}).get("trigger_line")
            line_source = "trigger" if line is not None else None
            if line is None:
                line = (g.get("market") or {}).get("closing_line")
                line_source = "closing" if line is not None else None
            g["final_result"] = {
                "status": outcome_status(line, final),
                "final_total": final,
                "line": line,
                "line_source": line_source,
                "final_source": oc.get("final_source"),
                "authoritative": bool(oc.get("authoritative")),
                "resolved_at": oc.get("resolved_at"),
            }
        except Exception:
            g["final_result"] = {
                "status": None, "final_total": None, "line": None,
                "line_source": None, "final_source": None,
                "authoritative": False, "resolved_at": None}

    # payload-level game-state freshness (audit 2026-09-16 §5/§8): the
    # freshest accepted game state across the served games (per-game
    # game_state_freshness is on each game object) — the dashboard's
    # state-age indicator reads this, NEVER the response timestamp above.
    served_state_ages = [
        g["game_state_freshness"]["state_age_seconds"]
        for g in out
        if g.get("game_state_freshness")
        and g["game_state_freshness"].get("state_age_seconds") is not None]
    freshest_state_age = min(served_state_ages) if served_state_ages else None
    return {
        "generated_at": now.isoformat(),
        "data_epoch": CLEAN_DATA_EPOCH,
        "data_quality": CLEAN,
        "source": "clean_post_epoch",
        "collector": _load_collector_state(),
        "pace_reference": pace_reference,
        "games": out,
        "totals": {
            "live": sum(1 for g in out if g["live"]),
            "total": len(out),
        },
        "game_state_freshness": {
            "state_age_seconds": freshest_state_age,
            "state_observed_at": (now - timedelta(seconds=freshest_state_age)
                                  ).isoformat()
            if freshest_state_age is not None else None,
        },
    }


@router.get("/collection/quarters")
def v4_quarter_collection() -> dict:
    """Quarter-specific collection observability (directive 2026-09-22
    §9, DATA COLLECTION ONLY).

    Read-only aggregate over the quarter tables: coverage % per quarter,
    quarter-line discovery, raw-frame retention, parse failures and
    validation anomalies.  Missing data is REPORTED, never hidden; this
    endpoint feeds no decision surface.
    """
    now = datetime.now(timezone.utc)
    try:
        conn = _connect()
    except Exception:
        return {"status": "db_unavailable", "server_time": now.isoformat()}
    try:
        def one(sql: str) -> dict:
            r = conn.execute(sql).fetchone()
            return dict(r) if r else {}

        qso = one("""
            SELECT COUNT(*) AS n,
                   COUNT(DISTINCT source_game_id) AS games,
                   SUM(q1_home_score IS NOT NULL) AS q1,
                   SUM(q2_home_score IS NOT NULL) AS q2,
                   SUM(q3_home_score IS NOT NULL) AS q3,
                   SUM(q4_home_score IS NOT NULL) AS q4,
                   MIN(captured_at) AS first_at,
                   MAX(captured_at) AS last_at
            FROM quarter_score_observations""")
        qmo = one("""
            SELECT COUNT(*) AS n,
                   COUNT(DISTINCT source_game_id) AS games,
                   SUM(market_period IN ('Q1','Q2','Q3','Q4')) AS q_lines,
                   COUNT(DISTINCT market_type) AS market_types,
                   MAX(captured_at) AS last_at
            FROM quarter_market_observations""")
        by_period = [dict(r) for r in conn.execute("""
            SELECT market_period, COUNT(*) AS n,
                   COUNT(DISTINCT market_name) AS names,
                   SUM(line_value IS NOT NULL) AS with_line
            FROM quarter_market_observations
            GROUP BY market_period ORDER BY n DESC""")]
        sample_markets = [dict(r) for r in conn.execute("""
            SELECT market_type, market_name, market_period, line_value,
                   over_price, under_price, MAX(captured_at) AS last_at
            FROM quarter_market_observations
            GROUP BY market_type, market_name
            ORDER BY last_at DESC LIMIT 20""")]
        wf = one("""
            SELECT COUNT(*) AS n,
                   SUM(parse_status='parse_failed') AS parse_failures,
                   MAX(captured_at) AS last_at
            FROM ws_raw_frames""")
        an = one("SELECT COUNT(*) AS n FROM quarter_validation_anomalies")
        recent_anoms = [dict(r) for r in conn.execute("""
            SELECT detected_at, source_game_id, check_name, detail
            FROM quarter_validation_anomalies
            ORDER BY detected_at DESC LIMIT 10""")]
    finally:
        conn.close()

    n_scores = qso.get("n") or 0

    def pct(x):
        return round((x or 0) / n_scores * 100, 2) if n_scores else 0.0

    return {
        "status": "ok",
        "server_time": now.isoformat(),
        "quarter_scores": {
            "observations": n_scores,
            "games": qso.get("games") or 0,
            "first_at": qso.get("first_at"),
            "last_at": qso.get("last_at"),
            "q1_coverage_pct": pct(qso.get("q1")),
            "q2_coverage_pct": pct(qso.get("q2")),
            "q3_coverage_pct": pct(qso.get("q3")),
            "q4_coverage_pct": pct(qso.get("q4")),
        },
        "quarter_lines": {
            "observations": qmo.get("n") or 0,
            "games": qmo.get("games") or 0,
            "quarter_line_observations": qmo.get("q_lines") or 0,
            "distinct_market_types": qmo.get("market_types") or 0,
            "last_at": qmo.get("last_at"),
            "by_market_period": by_period,
            "sample_markets": sample_markets,
        },
        "raw_frames": {
            "retained": wf.get("n") or 0,
            "parse_failures": wf.get("parse_failures") or 0,
            "last_at": wf.get("last_at"),
        },
        "validation_anomalies": {
            "total": an.get("n") or 0,
            "recent": recent_anoms,
        },
    }


@router.get("/alert-outcomes")
def v4_alert_outcomes(
        ids: str = Query("", description="comma-separated game ids")) -> dict:
    """RESULTED-ALERT outcome delivery — the settled verdict for games that
    are no longer inside the ``/live`` window.

    ``/live`` serves the 100 most recent games, so an alert record whose game
    has since dropped out of that window can never be settled from it: the
    RESULTED ALERTS row would keep rendering with no verdict and no verdict
    colour however the game actually finished (338 of the 400 most recent
    finished games are already outside the window).  This route serves the
    SAME ``under_alert_outcome`` block for an explicit set of game ids so the
    frontend can settle those records from the one authority.

    READ-ONLY and settlement-free: it republishes nothing the ``/live`` route
    does not already publish — the same per-game block, built by the same
    function from the same stored observations and the same settled
    ``game_results`` rows.  No verdict is recomputed here that ``/live`` would
    not compute identically; this only delivers it past the live window.
    """
    wanted = list(dict.fromkeys(i.strip() for i in (ids or "").split(",")
                                if i.strip()))
    # bound the fan-out: /live itself serves 100 games, so a request asking
    # for more is clamped rather than allowed to force an unbounded scan
    wanted = wanted[:200]
    if not wanted:
        return {"outcomes": {}}
    conn = _connect()
    try:
        marks = ",".join("?" for _ in wanted)
        meta = {r["source_game_id"]: r["classification"] for r in conn.execute(
            f"SELECT source_game_id, classification FROM games "
            f"WHERE source_game_id IN ({marks})", wanted)}
        settled = _settled_result_map([i for i in wanted if i in meta])
        proj_lines = _projection_lines_map(wanted)
        outcomes: dict = {}
        cache_db = str(_db_path())
        for gid in wanted:
            cls = meta.get(gid)
            if cls is None:
                continue        # unknown game — no block is invented for it
            cache_key = (cache_db, gid)
            hit = _outcome_cache_get(cache_key)
            if hit is not None:
                outcomes[gid] = hit
                continue
            try:
                rows = list(reversed(_load_snapshot_tail(conn, gid, limit=500)))
                block = under_alert_outcome(
                    rows, cls, settled=settled.get(gid),
                    projection_rows=proj_lines.get(gid))
                outcomes[gid] = block
                _outcome_cache_put(cache_key, block,
                                   settled=settled.get(gid) is not None)
            except Exception:
                # failure-isolated exactly like /live: one unreadable game
                # yields no block rather than breaking the batch
                continue
    finally:
        conn.close()
    return {"outcomes": outcomes}


@router.get("/games")
def v4_games(classification: Optional[str] = Query(None), limit: int = Query(200, le=1000)) -> dict:
    """Full game list partitioned by data quality: every item carries
    data_quality (CLEAN = first observation at/after the epoch, LEGACY =
    contains pre-epoch observations).  Latest-state rows are computed
    from post-epoch snapshots only."""
    conn = _connect()
    try:
        games = _load_games(conn, classification, limit)
        items = []
        for g in games:
            rows = _load_snapshots(conn, g["source_game_id"], limit=5,
                                   since=CLEAN_DATA_EPOCH)
            latest = rows[-1] if rows else None
            items.append({
                "game_id": g["source_game_id"],
                "classification": g["classification"],
                "competition": g.get("competition") or "",
                "home_team": g["home_team"],
                "away_team": g["away_team"],
                "status": g.get("status") or "live",
                "first_seen_at": g.get("first_seen_at"),
                "last_seen_at": g.get("last_seen_at"),
                "data_quality": game_data_quality(g.get("first_seen_at")),
                "home_score": _i(latest["home_score"]) if latest else None,
                "away_score": _i(latest["away_score"]) if latest else None,
                "quarter": _i(latest["quarter"]) if latest else None,
                "clock": latest.get("clock") if latest else None,
                "snapshot_count": len(rows),
            })
    finally:
        conn.close()
    clean_n = sum(1 for i in items if i["data_quality"] == CLEAN)
    return {"total": len(items), "data_epoch": CLEAN_DATA_EPOCH,
            "games": items,
            "totals": {"clean": clean_n, "legacy": len(items) - clean_n}}


@router.get("/scorecard/events")
def v4_scorecard_events(
    direction: Optional[str] = Query(None, pattern="^(BLM_OVER|BLM_UNDER)$"),
    freshness: Optional[str] = Query(None, pattern="^(LIVE|STALE|MISSING)$"),
    checkpoint: Optional[int] = Query(None, ge=0, le=100),
    min_diff: Optional[float] = Query(None, ge=0),
    max_diff: Optional[float] = Query(None, ge=0),
    game: Optional[str] = None,
    quality: Optional[str] = Query(None, pattern="^(CLEAN|LEGACY)$"),
    predictive: str = Query("eligible", pattern="^(eligible|excluded|all)$"),
    limit: int = Query(200, ge=1, le=1000),
) -> dict:
    """M009-M5 — the underlying event dataset behind the disparity bands.

    One row per (game, checkpoint): observed market line, BLM fair,
    signed differential, direction (BLM_OVER/BLM_UNDER), market_status
    (LIVE/STALE/MISSING — never substituted), market age, momentum,
    BLM's side, actual, settlement.  Filters are applied in Python;
    min_diff/max_diff are on MAGNITUDE (direction separates sign).
    Contaminated games are excluded at the source (checkpoint_market).

    Clean-data boundary: default (and analytical) view is CLEAN games
    only (started at/after the clean epoch).  quality=LEGACY is the
    explicit audit path for pre-clean rows and is never a default.

    TERMINAL EXCLUSION (directive): the default ``predictive=eligible``
    view serves NON-TERMINAL rows only — terminal checkpoints are
    settlement/audit data and can never be consumed as research evidence
    through this endpoint.  ``predictive=excluded`` serves the terminal
    population alone (audit); ``predictive=all`` serves everything with
    the explicit eligibility state on every row (audit/reconstruction).
    Terminal rows are never deleted — they remain available for final
    settlement, audit and game reconstruction here and in game detail."""
    from blm_v4.clean_boundary import CLEAN, LEGACY
    from blm_v4.scorecard import (_CM_ELIGIBLE_SQL_CLEAN, _CM_ELIGIBLE_SQL_LEGACY,
                                  _market_age_seconds, _market_status,
                                  _period_quarter)
    quality = quality or CLEAN
    elig_sql = (_CM_ELIGIBLE_SQL_CLEAN if quality == CLEAN
                else _CM_ELIGIBLE_SQL_LEGACY)
    conn = _connect()
    try:
        has = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='checkpoint_market'").fetchone()
        if not has:
            return {"total": 0, "rows": []}
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(checkpoint_market)")}
        extra = [c for c in ("market_timestamp", "momentum_state",
                             "momentum_strength", "false_momentum",
                             "false_momentum_confidence", "classification",
                             "progress", "elapsed_minutes", "terminal")
                 if c in cols]
        # qualify with cm. — the games join also carries classification
        sel = ", ".join(f"cm.{c}" for c in extra) + "," if extra else ""
        # Headline dataset: apply the SAME logical-exclusion eligibility as
        # market_vs_fair (single definition — _CM_ELIGIBLE_SQL) so a game
        # re-verified INVALID after its rows were frozen can never reappear
        # through the events dataset.  Frozen rows stay in checkpoint_market
        # for audit (game detail still serves them).
        rows = conn.execute(
            f"""SELECT cm.source_game_id, cm.checkpoint_pct, cm.checkpoint_timestamp,
                      cm.live_market_line, cm.blm_fair_value, cm.actual_final_total,
                      cm.outcome, {sel} g.home_team, g.away_team, g.first_seen_at
               FROM checkpoint_market cm
               JOIN games g ON g.source_game_id = cm.source_game_id
               {elig_sql}
               ORDER BY cm.source_game_id, cm.checkpoint_pct""").fetchall()
        # Point-in-time game state per checkpoint row (same batched
        # snapshot join + calculation as _game_checkpoint_market) so the
        # events table can show the actual clock/elapsed game state next
        # to the checkpoint target % — never the terminal state.
        # Deduped AND chunked.  The events query above has no LIMIT, so cpts
        # can hold tens of thousands of timestamps; one IN(...) with a
        # placeholder per row blew past SQLITE_MAX_VARIABLE_NUMBER and made
        # this endpoint 500 on every call ("too many SQL variables",
        # 2026-11-02).  Batches of 500 stay far inside the limit.
        cpts = sorted({r["checkpoint_timestamp"] for r in rows
                       if r["checkpoint_timestamp"]})
        snaps: dict[str, dict] = {}
        for _i in range(0, len(cpts), 500):
            batch = cpts[_i:_i + 500]
            marks = ",".join("?" * len(batch))
            for s in conn.execute(
                    f"""SELECT captured_at, quarter, clock, period_label,
                               home_score, away_score
                        FROM snapshots WHERE captured_at IN ({marks})
                        ORDER BY id ASC""",
                    (*batch,)).fetchall():
                snaps[s["captured_at"]] = dict(s)
    finally:
        conn.close()

    events = []
    for r in rows:
        d = dict(r)
        # Checkpoint point-in-time game state — identical resolution to
        # _game_checkpoint_market (structured quarter → label fallback →
        # half-time boundary → stored recorded basis).
        snap = snaps.get(d.get("checkpoint_timestamp") or "") or {}
        q_min, full = duration_for(d.get("classification"))
        label = (snap.get("period_label") or "").lower()
        sq = d.get("quarter")
        if sq is None and snap.get("quarter") is not None:
            sq = snap["quarter"]
        if sq is None and snap.get("period_label"):
            sq = _period_quarter(snap.get("period_label"))
        elapsed: Optional[float] = None
        if sq == 2 and label.startswith("half"):
            elapsed = round(full / 2.0, 2)
        elif sq is not None and snap.get("clock"):
            elapsed = clock_minutes(sq, str(snap["clock"]), q_min)
        d["elapsed_minutes"] = elapsed if elapsed is not None \
            else d.get("elapsed_minutes")
        d["progress"] = round(min(1.0, max(0.0, elapsed / full)), 4) \
            if elapsed is not None else d.get("progress")
        d["remaining_minutes"] = round(full - d["elapsed_minutes"], 2) \
            if d["elapsed_minutes"] is not None else None
        d["period_label_at_checkpoint"] = snap.get("period_label")
        d["clock_at_checkpoint"] = snap.get("clock")
        # ── terminal-eligibility state (directive) ──────────────────
        # Prefer the stamped terminal column (writer / startup migration);
        # rows predating the stamp are classified by the authoritative
        # predicate from their own game-time evidence — never 100% alone
        # when better fields exist.
        term = d.get("terminal")
        if term is None:
            # BUCKET-INDEPENDENT (directive): the checkpoint bucket is
            # never terminal evidence — the row's own game-time decides.
            term = is_terminal_checkpoint(
                classification=d.get("classification"),
                elapsed_minutes=d.get("elapsed_minutes"),
                progress=d.get("progress"),
                quarter=snap.get("quarter"),
                clock=snap.get("clock"),
                period_label=snap.get("period_label"),
            )
        d["terminal"] = int(bool(term))
        d["predictive_eligible"] = 0 if term else 1
        d["predictive_validation"] = predictive_validation_label(term)
        d["exclusion_reason"] = TERMINAL_EXCLUSION_REASON if term else None
        line, fair, actual = d["live_market_line"], d["blm_fair_value"], d["actual_final_total"]
        diff = round(fair - line, 2) if fair is not None and line is not None else None
        dirn = ("BLM_OVER" if diff and diff > 0 else
                "BLM_UNDER" if diff and diff < 0 else None)
        status = _market_status(d.get("market_timestamp"), d["checkpoint_timestamp"])
        blm_side = ("OVER" if fair is not None and line is not None and fair > line else
                    "UNDER" if fair is not None and line is not None and fair < line else None)
        oc = d["outcome"]
        blm_won = (True if oc in ("OVER_WIN", "UNDER_WIN") else
                   False if oc in ("OVER_LOSS", "UNDER_LOSS") else None)
        events.append({
            "game": d["source_game_id"],
            "data_quality": game_data_quality(d.get("first_seen_at")),
            "classification": d.get("classification"),
            "home_team": d["home_team"], "away_team": d["away_team"],
            "checkpoint_pct": d["checkpoint_pct"],
            "checkpoint_ts": d["checkpoint_timestamp"],
            "market_line": line, "blm_fair": fair, "diff": diff,
            "direction": dirn,
            "market_status": status,
            "market_age_seconds": _market_age_seconds(
                d.get("market_timestamp"), d["checkpoint_timestamp"]),
            "period_label_at_checkpoint": d["period_label_at_checkpoint"],
            "clock_at_checkpoint": d["clock_at_checkpoint"],
            "elapsed_minutes": d["elapsed_minutes"],
            "progress": d["progress"],
            "remaining_minutes": d["remaining_minutes"],
            "momentum_state": d.get("momentum_state"),
            "momentum_strength": d.get("momentum_strength"),
            "false_momentum": d.get("false_momentum"),
            "blm_side": blm_side,
            "actual": actual, "outcome": oc, "blm_won": blm_won,
            "terminal": d["terminal"],
            "predictive_eligible": d["predictive_eligible"],
            "predictive_validation": d["predictive_validation"],
            "exclusion_reason": d["exclusion_reason"],
        })

    if direction:
        events = [e for e in events if e["direction"] == direction]
    if freshness:
        events = [e for e in events if e["market_status"] == freshness]
    if checkpoint is not None:
        events = [e for e in events if e["checkpoint_pct"] == checkpoint]
    if min_diff is not None:
        events = [e for e in events
                  if e["diff"] is not None and abs(e["diff"]) >= min_diff]
    if max_diff is not None:
        events = [e for e in events
                  if e["diff"] is not None and abs(e["diff"]) <= max_diff]
    if game:
        needle = game.lower()
        events = [e for e in events if needle in e["game"].lower()]
    # TERMINAL EXCLUSION boundary (directive): default view = predictive
    # research population only.  Terminal rows stay stored (settlement/
    # audit) and are reachable via predictive=excluded / predictive=all.
    if predictive == "eligible":
        events = [e for e in events if not e.get("terminal")]
    elif predictive == "excluded":
        events = [e for e in events if e.get("terminal")]
    n_terminal = sum(1 for e in events if e.get("terminal"))
    total = len(events)
    return {"total": total, "rows": events[:limit],
            "data_epoch": CLEAN_DATA_EPOCH, "data_quality": quality,
            "predictive_filter": predictive,
            "n_terminal": n_terminal,
            "n_predictive_eligible": total - n_terminal,
            "source": "clean_post_epoch" if quality == CLEAN else "legacy_audit",
            "data_source": "clean_post_epoch" if quality == CLEAN else "legacy_audit"}


@router.get("/scorecard")
def v4_scorecard() -> dict:
    """Projection-accuracy scorecard (persisted, quality-gated) — CLEAN
    games only (aggregations filter to the post-epoch population)."""
    from blm_v4.projection import MODEL_VERSION
    from blm_v4.scorecard import Scorecard
    db = _db_path()
    sc = Scorecard(db)
    return {
        "model_version": MODEL_VERSION,
        "data_epoch": CLEAN_DATA_EPOCH,
        "data_quality": CLEAN,
        "source": "clean_post_epoch",
        "summary": sc.summary(),
        "fixed_checkpoints": sc.fixed_checkpoints(),
        "by_progress": sc.by_progress(),
        "market_compare": sc.market_compare(),
        "market_vs_fair": sc.market_vs_fair(),
        "recent": sc.recent(25),
    }


# ── BLM LEDGER STEP 1 (directive 2026-11-23) ──────────────────────────
# ONE read-only row per (game, checkpoint) joining the alert, the gate, the
# execution and the result, with each block separately labelled and each
# carrying the row it came from.  Additive: every existing endpoint above is
# untouched, and the old pages keep serving exactly what they served before.
# No schema, no writes: ``blm_v4.ledger`` opens each store ``mode=ro``.

def _pace_by_slug() -> dict:
    """The same cached league reference the /live payload serves, keyed by
    canonical competition slug — the ledger's ``strength`` must be the number
    the alert block reports, not a second computation of it."""
    try:
        conn = _connect()
        try:
            return _pace_reference(conn) or {}
        finally:
            conn.close()
    except Exception:
        return {}


def _league_avg_for(reference: dict):
    def avg_for(slug: str):
        entry = (reference or {}).get(slug) or {}
        value = entry.get("avg_pace")
        return value if isinstance(value, (int, float)) else None
    return avg_for


@router.get("/ledger")
def v4_ledger(window: int = Query(24, ge=1, le=168),
               state: str = Query(""),
               league: str = Query(""),
               date: str = Query(""),
               cursor: str = Query(""),
               until: str = Query(""),
               limit: int = Query(200, ge=1, le=500)) -> dict:
    """The merged ledger — one row per (game_id, checkpoint).

    Window defaults to 24 h, capped at 7 d.  ``until`` pins the window's end
    so a classification is reproducible while the resolver is live.  Ordering
    is (trigger_at DESC, game_id, checkpoint) and ``cursor`` is a keyset over
    that same tuple, so pages cannot overlap or skip.
    """
    from blm_v4 import ledger as ledger_mod
    return ledger_mod.build_rows(
        window_hours=window, until=until or None, state=state, league=league,
        date=date, cursor=cursor or None, limit=limit,
        league_avg_for=_league_avg_for(_pace_by_slug()))


@router.get("/ledger/{game_id}/{checkpoint}")
def v4_ledger_detail(game_id: str, checkpoint: str) -> dict:
    """The deep evidence behind ONE ledger row (loaded on row expand).

    Same four blocks as the list row, plus the trigger snapshot, the gate's
    recorded evidence, the reconciliation cause from ``checks_json``, the
    execution's audit trail (balance evidence) and the receipt.  A key with
    no trigger is a 404 — the ledger never invents a row.
    """
    from blm_v4 import ledger as ledger_mod
    key = int(checkpoint) if str(checkpoint).isdigit() else checkpoint
    detail = ledger_mod.build_detail(
        game_id, str(key),
        league_avg_for=_league_avg_for(_pace_by_slug()))
    if detail is None:
        raise HTTPException(status_code=404,
                            detail="no trigger for this game/checkpoint")
    return detail


@router.get("/trends")
def v4_trends() -> dict:
    """Historical market & time-of-day trends over CLEAN games only.

    Observations, never model rules: every percentage carries its sample
    size, and missing lines exclude the game from that metric only."""
    from blm_v4.trends import (analytics_tz, grouped_periods,
                               market_movement, market_performance,
                               model_vs_market, time_of_day)
    conn = _connect()
    try:
        return {
            "analytics_tz": analytics_tz(),
            "grouped_periods": [
                f"{a:02d}-{b:02d}" for a, b in grouped_periods()],
            "market_performance": market_performance(conn),
            "time_of_day": time_of_day(conn),
            "market_movement": market_movement(conn),
            "model_vs_market": model_vs_market(conn),
            "generated_at": datetime.now(timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"),
        }
    finally:
        conn.close()


@router.get("/history/{game_id}")
def v4_history(game_id: str, limit: int = Query(500, le=2000)) -> dict:
    """Explicit HISTORY / AUDIT path: serves the game's FULL observation
    history (clean + legacy) for audit/reference only — never a current
    analytical view.  data_quality tells the consumer which partition the
    game belongs to."""
    conn = _connect()
    try:
        rows = _load_snapshots(conn, game_id, limit)
        game = conn.execute(
            "SELECT * FROM games WHERE source_game_id=?", (game_id,)
        ).fetchone()
    finally:
        conn.close()
    if not rows and not game:
        raise HTTPException(status_code=404, detail=f"Game {game_id!r} not found")
    return {
        "game_id": game_id,
        "section": "history_audit",
        "data_epoch": CLEAN_DATA_EPOCH,
        "data_quality": game_data_quality(
            game["first_seen_at"] if game else None),
        "classification": game["classification"] if game else None,
        "home_team": game["home_team"] if game else None,
        "away_team": game["away_team"] if game else None,
        "total": len(rows),
        "snapshots": rows[-limit:],
    }


@router.get("/game/{game_id}")
def v4_game_detail(game_id: str) -> dict:
    """Single-game detail — the current analytical view.  Analysis and
    checkpoint tables are computed from post-epoch observations ONLY
    (clean-data boundary); pre-epoch rows for a legacy game are reachable
    through the explicit /api/v4/history/{game_id} audit path."""
    conn = _connect()
    try:
        game = conn.execute(
            "SELECT * FROM games WHERE source_game_id=?", (game_id,)
        ).fetchone()
        if not game:
            raise HTTPException(status_code=404, detail=f"Game {game_id!r} not found")
        rows = _load_snapshots(conn, game_id, 1000, since=CLEAN_DATA_EPOCH)
        qm = _quality_map(conn, [game_id])
        detail = _analyze_game(dict(game), rows, datetime.now(timezone.utc),
                               conn, with_checkpoints=True,
                               quality=qm.get(game_id))
        # checkpoint tables: point-in-time frozen history — keep only rows
        # frozen from post-epoch snapshots (legacy rows are audit data)
        detail["checkpoints"] = [c for c in detail["checkpoints"]
                                  if (c.get("source_snapshot_at") or "")
                                  >= CLEAN_DATA_EPOCH]
        detail["market_vs_fair"] = [c for c in detail["market_vs_fair"]
                                     if (c.get("checkpoint_timestamp") or "")
                                     >= CLEAN_DATA_EPOCH]
        # TERMINAL SEPARATION (directive): PREDICTIVE CHECKPOINTS default
        # to predictive_eligible=1 / terminal=0 — the game's end state
        # (e.g. 40.00/40.00 = 100.0% TERMINAL) is served separately as
        # SETTLEMENT / TERMINAL audit data.  Same storage, same immutable
        # rows, same authoritative game-time predicate (never the bucket
        # label); nothing is deleted.
        all_mvf = detail["market_vs_fair"]
        for c in all_mvf:
            # BUCKET-INDEPENDENT (directive): the checkpoint bucket is
            # never terminal evidence — the row's own game-time decides.
            term = is_terminal_checkpoint(
                classification=c.get("classification")
                or game["classification"],
                elapsed_minutes=c.get("elapsed_minutes"),
                progress=c.get("progress"),
                quarter=c.get("quarter"),
                clock=c.get("clock_at_checkpoint"),
                period_label=c.get("period_label_at_checkpoint"),
            )
            c["terminal"] = int(bool(term))
            c["predictive_eligible"] = 0 if term else 1
            c["predictive_validation"] = predictive_validation_label(term)
            c["exclusion_reason"] = TERMINAL_EXCLUSION_REASON if term else None
        detail["market_vs_fair_settlement"] = [c for c in all_mvf
                                                if c["terminal"]]
        detail["market_vs_fair"] = [c for c in all_mvf if not c["terminal"]]
        detail["checkpoints_settlement"] = _prediction_settlement_rows(
            conn, game["source_game_id"])
        detail["terminal_exclusion"] = {
            "rule": "TERMINAL = SETTLEMENT/AUDIT ONLY; "
                    "NON-TERMINAL = PREDICTIVE RESEARCH ELIGIBLE",
            "n_rows": len(all_mvf),
            "n_terminal": len(detail["market_vs_fair_settlement"]),
            "n_predictive_eligible": len(detail["market_vs_fair"]),
        }
        detail["timeline"] = _timeline_events(rows, game["classification"])
        detail["raw"] = rows[-1] if rows else None
        detail["data_epoch"] = CLEAN_DATA_EPOCH
        detail["data_quality"] = game_data_quality(game["first_seen_at"])
        detail["data_source"] = "clean_post_epoch"
        detail["clean_snapshot_count"] = len(rows)
    finally:
        conn.close()
    return detail


# ────────────────────────────────────────────────────────────────────────
# Deviation / benchmark / z-score — research/calibration reads ONLY.
# The empirical market-vs-trajectory residual benchmark (Phase 2).  These
# endpoints serve the RESEARCH / CALIBRATION surface (never the live
# predictive view): z-scores are descriptive measurements with explicit
# bucket maturity — no O/U, no edge, no probability, no recommendation.
# ────────────────────────────────────────────────────────────────────────

_MATURITY_LIMITS = {
    "exploratory": "N < 100",
    "provisional": "100 <= N < 1000",
    "established": "N >= 1000",
}

_DEVIATION_NOTE = (
    "Empirical market-vs-trajectory deviation instrument (research only). "
    "residual = live total line - pace-projected final total at that "
    "observation. z_score is standardized against the bucket's PRIOR "
    "residuals (no self-contamination, no future leakage). "
    "EXPLORATORY/PROVISIONAL/ESTABLISHED are operational maturity labels "
    "for the bucket size N, NOT claims of statistical significance; N is "
    "the count of eligible observations in this league+period bucket, "
    "never total observations. z is NULL when the bucket std is "
    "unavailable (N<2) or zero. This is not an O/U or betting model."
)


@router.get("/deviation/benchmarks")
def v4_deviation_benchmarks(
    classification: Optional[str] = None,
) -> dict:
    """Current empirical benchmark state per bucket (league + quarter):
    N / mean / std / min / max / status.  Research/calibration only."""
    clean_path = _db_path().parent / "blm_metrics_clean.db"
    if not clean_path.exists():
        return {
            "section": "deviation_benchmarks", "benchmarks": [],
            "maturity": _MATURITY_LIMITS, "note": _DEVIATION_NOTE,
        }
    try:
        from blm_v4.deviation import DeviationStore
        store = DeviationStore(clean_path)
        buckets = store.bucket_summaries(classification=classification)
    except Exception:
        buckets = []
    return {
        "section": "deviation_benchmarks",
        "classification": classification,
        "benchmarks": buckets,
        "maturity": _MATURITY_LIMITS,
        "note": _DEVIATION_NOTE,
    }


@router.get("/deviation/validation")
def v4_deviation_validation() -> dict:
    """Retrospective research: what subsequently happened after each
    measured market-vs-trajectory deviation.  Read-only aggregate over
    the stored deviation dataset + its STORED outcome fields — never a
    predictive model, no O/U / edge / probability / recommendation."""
    clean_path = _db_path().parent / "blm_metrics_clean.db"
    if not clean_path.exists():
        return {"section": "deviation_validation", "n_gated_rows": 0,
                "note": "no clean metrics database yet",
                "sign_buckets": [], "magnitude_buckets": [],
                "correlations": {}, "by_context": [], "by_progress": [],
                "ungated_comparison": {}, "scatter": {}}
    try:
        from blm_v4.deviation_analysis import DeviationAnalysis
        return DeviationAnalysis(clean_path).validation()
    except Exception:
        return {"section": "deviation_validation", "n_gated_rows": 0,
                "note": "validation unavailable (clean DB read failed)",
                "sign_buckets": [], "magnitude_buckets": [],
                "correlations": {}, "by_context": [], "by_progress": [],
                "ungated_comparison": {}, "scatter": {}}


@router.get("/game/{game_id}/pace-z")
def v4_game_pace_z(game_id: str) -> dict:
    """PACE Z-SCORE for one game — the authoritative descriptive Z of the
    new architecture.

    z = (actual_pace − μ) / σ against the strictly-PRIOR historical
    population at the same (provider, competition, period, progress
    bucket) — never a market-vs-trajectory residual, never derived from
    the live line or score_line_gap, never computed in the frontend.
    The game's own observation is excluded; nothing is fabricated when
    the population is ineligible/degenerate/undersized (z = None plus a
    benchmark_status)."""
    try:
        from blm_v4.live_analytics.service import pace_z_payload
        conn = sqlite3.connect(f"file:{_db_path()}?mode=ro", uri=True,
                               timeout=30)
        try:
            return pace_z_payload(conn, _db_path().parent
                                  / "blm_metrics_clean.db", game_id,
                                  history=120)
        finally:
            conn.close()
    except Exception as e:
        return {"game_id": game_id, "z": None, "n": 0,
                "benchmark_status": "unavailable", "error": str(e)[:200],
                "benchmark_key": None, "mean_pace": None, "std_pace": None,
                "actual_pace": None, "period": None, "progress_pct": None,
                "provider": None, "competition": None, "series": []}


@router.get("/game/{game_id}/deviation")
def v4_game_deviation(game_id: str) -> dict:
    """Per-game deviation research payload: the market line vs the
    observational trajectory, the signed residual, and the provisional
    z-score with its stored benchmark snapshot — over game time.  Empty
    series when the clean DB has no residuals for this game yet."""
    clean_path = _db_path().parent / "blm_metrics_clean.db"
    if not clean_path.exists():
        return {
            "game_id": game_id, "section": "deviation_research",
            "classification": None, "total": 0, "series": [],
            "buckets": [], "maturity": _MATURITY_LIMITS,
            "note": _DEVIATION_NOTE,
        }
    try:
        from blm_v4.deviation import DeviationStore
        store = DeviationStore(clean_path)
        rows = store.residuals_for_game(game_id)
        cls = rows[-1].get("classification") if rows else None
        buckets = (store.bucket_summaries(classification=cls)
                   if cls else [])
        # per-observation context from the trajectory rows + snapshots
        # (read-only join; deviation.py itself is untouched): period/clock,
        # home/away score, observed + required pace, pace_gap
        ctx: dict[int, dict] = {}
        if rows:
            conn = sqlite3.connect(f"file:{clean_path}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            try:
                for x in conn.execute(
                        """SELECT p.observation_id, p.period_label, p.clock,
                                  p.actual_pts_per_min, p.required_pts_per_min,
                                  p.pace_gap, o.home_score, o.away_score
                           FROM clean_projections p
                           LEFT JOIN clean_observations o ON o.id = p.observation_id"""):
                    ctx[int(x["observation_id"])] = dict(x)
            finally:
                conn.close()
        keys = (
            "captured_at", "elapsed_game_minutes", "progress_pct",
            "current_total_points", "live_total_line",
            "projected_final_total", "market_trajectory_residual",
            "benchmark_n", "benchmark_mean", "benchmark_std",
            "benchmark_status", "z_score",
        )
        series = []
        for r in rows:
            item = {k: r.get(k) for k in keys}
            c = ctx.get(r.get("observation_id")) or {}
            for k in ("period_label", "clock", "actual_pts_per_min",
                      "required_pts_per_min", "pace_gap",
                      "home_score", "away_score"):
                item[k] = c.get(k)
            series.append(item)
    except Exception:
        cls, buckets, series = None, [], []
    return {
        "game_id": game_id, "section": "deviation_research",
        "classification": cls, "total": len(series), "series": series,
        "buckets": buckets, "maturity": _MATURITY_LIMITS,
        "note": _DEVIATION_NOTE,
    }


@router.get("/game/{game_id}/market-lines")
def v4_game_market_lines(game_id: str) -> dict:
    """Observed live O/U line history for one game — READ-ONLY additive
    exposure for the primary game chart (SCORE vs LIVE LINE — MARKET
    MOVEMENT).  Every stored market_observations row of type MatchTotal
    at its exact capture time; clean-epoch boundary only (pre-epoch rows
    are audit data, reachable via /api/v4/history).  No research
    calculation is touched: this reads the collector's own market
    observations.  Gaps between observations stay gaps — the frontend
    must never interpolate, substitute, or fabricate a line."""
    conn = _connect()
    try:
        has = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='market_observations'").fetchone()
        if not has:
            return {"game_id": game_id, "section": "market_line_history",
                    "data_epoch": CLEAN_DATA_EPOCH, "total": 0,
                    "observations": []}
        rows = conn.execute(
            """SELECT captured_at, line_value, over_price, under_price,
                      home_score, away_score, period_label, clock
               FROM market_observations
               WHERE source_game_id = ? AND market_type = 'MatchTotal'
                 AND captured_at >= ? AND line_value IS NOT NULL
               ORDER BY captured_at ASC, id ASC""",
            (game_id, CLEAN_DATA_EPOCH),
        ).fetchall()
        out = []
        prev = None
        for r in rows:
            t = r["captured_at"]
            adjacent = 0
            if prev is not None:
                try:
                    dt = (_parse_ts(t) - _parse_ts(prev)).total_seconds()
                    adjacent = 1 if dt <= 120 else 0
                except Exception:
                    adjacent = 0
            out.append({
                "captured_at": t,
                "line_value": _f(r["line_value"]),
                "over_price": _f(r["over_price"]),
                "under_price": _f(r["under_price"]),
                "home_score": _i(r["home_score"]),
                "away_score": _i(r["away_score"]),
                "period_label": r["period_label"],
                "clock": r["clock"],
                "adjacent": adjacent,
            })
            prev = t
    finally:
        conn.close()
    return {"game_id": game_id, "section": "market_line_history",
            "data_epoch": CLEAN_DATA_EPOCH, "total": len(out),
            "observations": out}


# ── LIVE ALERT STATS (operator stats tab) ──────────────────────────────
# The fired-alert cohort, its fingerprints, the LEAGUE STANDINGS and the
# alert-timing window.  COMPUTATION-ONLY ROUTE: it never scans on the
# request path.  ``compute_stats`` is a full-history read (~10 s cold,
# dominated by the ~1.76 M-row snapshots group-by behind
# fingerprint_c5.q3_pace_reference), so a StatsWorker recomputes it on its
# own thread and this route only ever reads the last completed payload.
# A poll therefore returns in microseconds however slow the scan is, and
# the numbers move as new games settle — which is the point of the tab.
#
# READ-ONLY: no gate, threshold, trigger or model input is touched or
# exposed for change.  Fingerprints remain RECORDED context; the window is
# REPORTED, not enforced.
_STATS_WORKER = None


def configure_stats(worker) -> None:
    """Wire the process's StatsWorker in (called from the composition root)."""
    global _STATS_WORKER
    _STATS_WORKER = worker


@router.get("/stats")
def v4_stats() -> dict:
    """The live alert-stats payload: cohort, fingerprints, ladder, league
    standings, timing window.  Served from the StatsWorker's last completed
    scan — this route performs NO database work of its own.

    ``status`` is ``ok`` with a payload, ``warming`` on the first scan, or
    ``unconfigured`` when no worker was wired (e.g. a bare router import in
    tests) — in which case an on-demand synchronous compute is offered via
    ``?compute=1`` for CLI/debug use, bounded by the module's own TTL cache.
    """
    if _STATS_WORKER is None:
        return {
            "status": "unconfigured",
            "message": ("no StatsWorker wired — the composition root starts "
                        "one at boot; add ?compute=1 for a one-off blocking "
                        "compute (may take ~10s)"),
        }
    return _STATS_WORKER.latest()


@router.get("/stats/compute")
def v4_stats_compute() -> dict:
    """One-off SYNCHRONOUS compute (CLI/debug).  Bounded by the module's TTL
    cache, so repeated calls within the TTL are free.  Not used by the tab —
    the tab reads /stats, which never blocks."""
    from blm_v4.live_analytics.fingerprint_stats import get_stats
    try:
        stats = get_stats(_db_path(),
                          _db_path().parent / "blm_metrics_clean.db")
    except Exception as e:                     # never 500 the dashboard
        return {"status": "error", "error": f"{type(e).__name__}: {e}"}
    return {"status": "ok", **stats}


# ── RESULT INTEGRITY (directive 2026-09-23 §11) ────────────────────────
# The zero-'NO FINAL' policy, made visible: one read-only report of
# every ended game's result state.  Missing finals are NEVER silent —
# each unresolved game is enumerated with its reason and last audit.
@router.get("/results/integrity")
def v4_result_integrity(
        limit: int = Query(100, le=500)) -> dict:
    try:
        from blm_v4.result_reconciler import ResultReconciler
        reconciler = ResultReconciler(_db_path())
        report = reconciler.audit_report()
        pending = reconciler.audit_missing(limit=limit)
        conflicts_list = reconciler.audit_conflicts(limit=limit)
    except Exception as e:                     # never 500 the dashboard
        return {"section": "result_integrity", "error": str(e),
                "total_ended_games": None, "verified_results": None,
                "missing_results": None, "pending": []}
    return {"section": "result_integrity",
            "data_epoch": CLEAN_DATA_EPOCH,
            "total_ended_games": report.get("expected_to_have_results"),
            "verified_results": report.get("verified_results"),
            "pending_results": report.get("missing_results"),
            "reconciliation_required": (
                report.get("status_breakdown", {}).get("UNKNOWN", 0)
                + report.get("status_breakdown", {}).get("INVALID", 0)),
            "conflicts": report.get("conflicts"),
            "conflict_games": conflicts_list,
            "missing_results": report.get("missing_results"),
            "stale_audits": None,
            "last_audit_timestamp": report.get("generated_at"),
            "result_coverage_pct": report.get("result_coverage_pct"),
            "status_breakdown": report.get("status_breakdown"),
            "recovered_from_results_page": report.get(
                "recovered_from_results_page"),
            "pending": pending,
            "target": "missing final results = 0; unresolved ended games = 0",
            "policy": "a missing result is an outstanding reconciliation "
                      "job, never a completed 'NO FINAL' outcome"}
