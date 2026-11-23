"""BLM V4 — Projection Accuracy Scorecard.

Continuously measures how accurate BLM's projections are, persisted in
SQLite so history survives server/collector restarts and dashboard
refreshes.

Tables
------
predictions        — one projection observation per game per checkpoint.
                     Checkpoints: first snapshot of Q1..Q4, plus the first
                     Q4 snapshot with clock <= 2:00 ("final").  At most one
                     prediction per checkpoint per model version, so a game
                     yields at most 5 predictions (never hundreds).
game_results       — final result per finished game with
                     final_result_status = OK | UNKNOWN.  UNKNOWN results
                     are never scored (data-quality rule).
prediction_scores  — error metrics per prediction vs the actual result.

Methodology
-----------
- A prediction is ``projection.project(snapshots_up_to_checkpoint)`` — the
  exact function the live dashboard displays.  No final-result data is
  ever used while computing a projection (no look-ahead / no leakage).
- A final result is accepted (OK) only when the game is marked ended AND
  the last snapshot shows a completed event (4th Quarter clock 00:00 or
  a Full Time / End / Finished label) AND the game has >= 5 snapshots.
  Anything else (ended at half-time, disappeared mid-game, stub-only) is
  UNKNOWN and never scored.
- Over/Under and market-error comparisons are computed only where a valid
  market total existed at prediction time.  No market -> no edge.
- All aggregates are split by model_version (see projection.MODEL_VERSION);
  different versions are never combined.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import statistics
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

from blm_v4.api import _detect_signals, _momentum
from blm_v4.clean_boundary import (CLEAN_DATA_EPOCH, clean_games_where,
                                   clean_games_subq)
from blm_v4.event_parser import select_total_market
from blm_v4.result_policy import (
    flag_conflict,
    history_disagrees,
    history_endpoint_total,
    is_results_page_verdict,
)
from blm_v4.projection import (MODEL_VERSION, clock_minutes, duration_for,
                               project)
from blm_v4.terminal_eligibility import (TERMINAL_EXCLUSION_REASON,
                                         eligibility_state,
                                         is_terminal_checkpoint)
from blm_v4.trends import analytics_tz

# ── Clean-data boundary (frontend isolation) ──────────────────────────
# Statistical/metrics views aggregate ONLY the CLEAN population (games
# whose first observation is at/after the clean epoch).  Pre-epoch rows
# remain in the operational DB for audit/reference through explicit
# legacy paths only.  These are READ-side filters — the writer logic,
# quality gates and formulas are untouched.
_CLEAN_SCORES_WHERE = clean_games_where("prediction_scores")
_CLEAN_S_WHERE = clean_games_where("s")  # prediction_scores aliased as s
_CLEAN_PREDS_WHERE = clean_games_where("predictions")
_CLEAN_GAMES_SUBQ = clean_games_subq()

# ── Terminal predicate fragments (legacy-schema aware) ────────────────
# Directive §5: a MISSING terminal column is NOT evidence of zero terminal
# rows.  When the stamp column exists, the explicit stamp decides
# (COALESCE backfills pre-stamp rows); when it does not, terminal status
# is DERIVED from the authoritative game-time/progress fields that exist
# on every schema generation — never silently treated as eligible.


def _derived_terminal_scores(conn, alias: str = "") -> str:
    """DERIVED terminal predicate for prediction_scores rows.

    A scored row is terminal when its source prediction was taken at the
    game's final state.  Derivation (best available evidence first):
      1. the source prediction's own progress/elapsed (progress >= 1.0
         or elapsed >= full classification duration),
      2. the source snapshot's game-time evidence (Q4 period-over
         sentinel / finished label / ended status) — when the snapshots
         table exists in this database,
      3. the row's own denormalized final-total identity is NOT evidence
         of terminality (every scored row carries the final total).
    """
    c = f"{alias}." if alias else ""
    has_preds = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='predictions'"
    ).fetchone() is not None
    if not has_preds:
        # No predictions table in this database: derivation is impossible
        # (no underlying fields to classify from) — the row's own stamp
        # remains the only terminal evidence.  This only occurs in
        # degenerate/minimal schemas; real databases always have it.
        return "0"
    snap_clause = ""
    has_snaps = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='snapshots'"
    ).fetchone() is not None
    if has_snaps:
        snap_clause = """
               OR EXISTS (
                   SELECT 1 FROM snapshots ds
                   WHERE ds.captured_at = dp.source_snapshot_at
                     AND (LOWER(COALESCE(ds.game_status, '')) IN
                          ('ended', 'finished', 'full time', 'ft',
                           'complete', 'completed')
                          OR LOWER(COALESCE(ds.period_label, '')) LIKE '%full time%'
                          OR LOWER(COALESCE(ds.period_label, '')) LIKE '%finished%'
                          OR LOWER(COALESCE(ds.period_label, '')) LIKE '%end of match%'
                          OR LOWER(COALESCE(ds.period_label, '')) LIKE '%match ended%'
                          OR (COALESCE(ds.quarter, 0) >= 4
                              AND TRIM(COALESCE(ds.clock, ''))
                                  IN ('00:00', '0:00', '21:00'))))"""
    return f"""EXISTS (
        SELECT 1 FROM predictions dp
        WHERE dp.id = {c}prediction_id
          AND (COALESCE(dp.progress, 0) >= 1.0
               OR (dp.elapsed_minutes IS NOT NULL
                   AND dp.elapsed_minutes >= CASE COALESCE(dp.classification, '')
                       WHEN 'CYBER_2K26' THEN 48.0 ELSE 40.0 END){snap_clause}))"""


def _scores_terminal_expr(conn, alias: str = "") -> str:
    """Full terminal classifier for prediction_scores: the EXPLICIT stamp
    when present (legacy rows NULL -> derived), otherwise DERIVED from
    game-time evidence.  Use inside COALESCE(...) = 1 / = 0 tests."""
    c = f"{alias}." if alias else ""
    scol = {r["name"] for r in conn.execute(
        "PRAGMA table_info(prediction_scores)")}
    stamp = (f"{c}terminal" if "terminal" in scol else "NULL")
    derived = _derived_terminal_scores(conn, alias)
    return f"COALESCE({stamp}, CASE WHEN {derived} THEN 1 ELSE 0 END)"


def _preds_terminal_expr(conn, alias: str = "p") -> str:
    """Full terminal classifier for predictions: the EXPLICIT stamp when
    the column exists (NULL -> derived from the row's own game-time
    fields), otherwise DERIVED only (progress/elapsed).  Column-aware so
    legacy databases (and read-only connections to them) work unchanged."""
    c = f"{alias}." if alias else ""
    pcols = {r["name"] for r in conn.execute("PRAGMA table_info(predictions)")}
    stamp = (f"{c}terminal" if "terminal" in pcols
             else "CASE WHEN COALESCE("
                  f"{c}progress, 0) >= 1.0 OR ({c}elapsed_minutes IS NOT NULL "
                  f"AND {c}elapsed_minutes >= CASE "
                  f"COALESCE({c}classification, '') "
                  "WHEN 'CYBER_2K26' THEN 48.0 ELSE 40.0 END) "
                  "THEN 1 ELSE 0 END")
    return (f"COALESCE({stamp}, "
            f"CASE WHEN COALESCE({c}progress, 0) >= 1.0 "
            f"OR ({c}elapsed_minutes IS NOT NULL "
            f"AND {c}elapsed_minutes >= CASE COALESCE({c}classification, '') "
            f"WHEN 'CYBER_2K26' THEN 48.0 ELSE 40.0 END) "
            f"THEN 1 ELSE 0 END)")


# ── Prediction-generation freeze (clean-data accumulation) ────────────
# HARD FREEZE ON PREDICTION GENERATION: while clean data accumulates the
# live pipeline must NOT create, rebase, or score classic prediction
# records (predictions / prediction_scores — checkpoint + fixed-% rows,
# O/U selections, accuracy scoring).  Historical rows already stored are
# left untouched (never rewritten, never backfilled, never recalculated).
# Descriptive data collection, settlement (game_results), market-history
# and checkpoint market-vs-fair observation rows all continue.  Frozen by
# default; only a SEPARATE directive that authorizes
# statistical/predictive modelling may re-enable it (BLM_PREDICTION_FREEZE=0
# + service restart).
FREEZE_REASON = ("prediction generation frozen — clean-data accumulation "
                 "phase (no new/rebased/scored predictions until a separate "
                 "directive authorizes statistical modelling)")


def _prediction_freeze_active() -> bool:
    """True when classic prediction generation is frozen (default)."""
    return os.environ.get("BLM_PREDICTION_FREEZE", "1") != "0"

SCORECARD_SCHEMA = """
CREATE TABLE IF NOT EXISTS predictions (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    source_game_id    TEXT NOT NULL,
    classification    TEXT NOT NULL,
    model_version     TEXT NOT NULL,
    checkpoint        TEXT NOT NULL,          -- q1|q2|q3|q4|final|pct10..pct90
    checkpoint_percent REAL,                  -- fixed-checkpoint target (0.10..0.90)
    distance_pct      REAL,                   -- |selected progress - target| in pp
    quarter           INTEGER,
    predicted_at      TEXT NOT NULL,          -- when the record was written
    source_snapshot_at TEXT NOT NULL,         -- captured_at of the snapshot used
    elapsed_minutes   REAL,
    progress          REAL,                   -- 0..1 game completed
    home_score        INTEGER,
    away_score        INTEGER,
    combined          INTEGER,
    projected_home    REAL,
    projected_away    REAL,
    projected_total   REAL,
    market_total      REAL,
    valid             INTEGER NOT NULL DEFAULT 1,  -- 0 = malformed, never scored
    -- Terminal-checkpoint eligibility: a prediction taken from the game's
    -- final snapshot (progress 1.0 / full classification duration) is
    -- SETTLEMENT/AUDIT ONLY — predictive_eligible=0, never scored into
    -- research statistics.
    terminal          INTEGER,
    predictive_eligible INTEGER,
    exclusion_reason  TEXT,
    UNIQUE(source_game_id, checkpoint, model_version)
);

CREATE TABLE IF NOT EXISTS game_quality (
    source_game_id   TEXT PRIMARY KEY,
    classification   TEXT NOT NULL,
    status           TEXT NOT NULL,          -- OK | INVALID
    reason           TEXT NOT NULL DEFAULT '',
    checked_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS game_results (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    source_game_id      TEXT NOT NULL,
    classification      TEXT NOT NULL,
    final_home          INTEGER,
    final_away          INTEGER,
    final_total         INTEGER,
    result_at           TEXT NOT NULL,
    -- OK | UNKNOWN | NEEDS_RECONCILIATION | INVALID (UNKNOWN = the game
    -- ended and no final was derivable; NEEDS_RECONCILIATION = no result
    -- row could be established at all; only OK is a verdict)
    final_result_status TEXT NOT NULL DEFAULT 'UNKNOWN',
    UNIQUE(source_game_id)
);

CREATE TABLE IF NOT EXISTS prediction_scores (
    prediction_id     INTEGER PRIMARY KEY REFERENCES predictions(id),
    source_game_id    TEXT NOT NULL,
    classification    TEXT NOT NULL,
    model_version     TEXT NOT NULL,
    home_error        REAL,   -- projected_home - actual_home
    away_error        REAL,
    total_error       REAL,   -- projected_total - actual_total
    abs_home_error    REAL,
    abs_away_error    REAL,
    abs_total_error   REAL,
    total_pct_error   REAL,   -- abs_total_error / actual_total * 100
    model_total       REAL,
    market_total      REAL,
    actual_total      REAL,
    market_error      REAL,   -- market_total - actual_total
    model_beat_market INTEGER,  -- 1 = |model err| < |market err|, 0 = no, NULL = no market
    ou_prediction     INTEGER,  -- model vs market: 1 OVER, -1 UNDER, 0 push
    ou_result         INTEGER,  -- actual vs market:  1 OVER, -1 UNDER, 0 push
    ou_correct        INTEGER,  -- 1/0, NULL when no valid market
    scored_at         TEXT NOT NULL,
    fragment          INTEGER NOT NULL DEFAULT 0,  -- 1 = incomplete history (diagnostics only)
    -- Denormalized from predictions at scoring time: terminal rows are
    -- settlement/audit only and are excluded from every research read.
    terminal          INTEGER,
    predictive_eligible INTEGER,
    exclusion_reason  TEXT,
    UNIQUE(prediction_id)
);

CREATE INDEX IF NOT EXISTS idx_pred_games   ON predictions(source_game_id);
CREATE INDEX IF NOT EXISTS idx_scores_ver   ON prediction_scores(model_version);
CREATE INDEX IF NOT EXISTS idx_scores_game  ON prediction_scores(source_game_id);

-- Historical market-outcome record: ONE row per CLEAN (OK, non-fragment)
-- completed game.  Opening and closing lines are preserved SEPARATELY
-- (OLVC is never overwritten by CLV); every outcome classifies against
-- both.  The analytical timezone is stored with the derived hour/day so
-- the bucketing basis is explicit and never silently re-interpreted.
CREATE TABLE IF NOT EXISTS market_history (
    source_game_id      TEXT PRIMARY KEY,
    classification      TEXT NOT NULL,
    competition         TEXT,
    home_team           TEXT,
    away_team           TEXT,
    started_at          TEXT NOT NULL,       -- UTC (first snapshot)
    analytics_tz        TEXT NOT NULL,       -- timezone basis for the local fields
    started_hour        INTEGER,             -- local hour 0..23
    started_dow         INTEGER,             -- local day of week (0=Mon .. 6=Sun)
    started_date        TEXT,                -- local YYYY-MM-DD
    duration_min        REAL,                -- wall clock first -> last snapshot
    opening_total       REAL,                -- OLVC: first observed total line
    closing_total       REAL,                -- CLV:  last observed total line
    opening_spread      REAL,
    closing_spread      REAL,
    total_line_move     REAL,                -- CLV - OLVC
    spread_line_move    REAL,
    market_move         TEXT,                -- UP | DOWN | UNCHANGED (total line)
    final_home          INTEGER,
    final_away          INTEGER,
    final_total         INTEGER,
    outcome_olvc        TEXT,                -- OVER | UNDER | PUSH
    outcome_clv         TEXT,
    opening_total_edge  REAL,                -- actual_total - OLVC (unrounded)
    closing_total_edge  REAL,                -- actual_total - CLV (unrounded)
    model_versions      TEXT,                -- comma-joined distinct versions seen
    recorded_at         TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_mh_hour    ON market_history(started_hour);
CREATE INDEX IF NOT EXISTS idx_mh_clv     ON market_history(closing_total);

-- M009: immutable per-checkpoint Market-vs-Fair history.  ONE row per
-- (clean completed game, checkpoint 10..100%).  FROZEN at first write —
-- never rebased (unlike predictions, which are current-code-wins): a
-- later model build or later market observation NEVER rewrites a
-- recorded checkpoint.  market_vs_fair = live_market_line - blm_fair_value
-- (signed, retained); negative = OVER value, positive = UNDER value.
CREATE TABLE IF NOT EXISTS checkpoint_market (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    source_game_id        TEXT NOT NULL,
    classification        TEXT NOT NULL,
    checkpoint_pct        INTEGER NOT NULL,   -- 10..100 (100 = terminal state)
    checkpoint_timestamp  TEXT NOT NULL,      -- source snapshot captured_at
    quarter               INTEGER,
    progress              REAL,               -- 0..1 game completed at checkpoint
    elapsed_minutes       REAL,
    opening_line          REAL,               -- OLV: first verified line (snap or WS)
    live_market_line      REAL,               -- frozen at-or-before checkpoint
    market_timestamp      TEXT,               -- when the frozen line was observed
                                              -- (snapshot captured_at or WS captured_at);
                                              -- M009-M3 freshness: NULL = never observed
    blm_fair_value        REAL,               -- project() recompute, frozen at first write
    closing_line          REAL,               -- CLV: last verified line (snap or WS)
    actual_final_total    INTEGER,
    market_vs_fair        REAL,               -- live - fair, signed, never discarded
    signal                TEXT,               -- UNDER_VALUE | OVER_VALUE | NO_EDGE (NO_EDGE=market==fair, never PUSH)
    blm_vs_olv            REAL,               -- fair - OLV
    blm_vs_clv            REAL,               -- fair - CLV
    olv_to_clv            REAL,               -- CLV - OLV
    market_move_toward_blm TEXT,              -- TOWARD | AWAY | UNCHANGED
    outcome               TEXT,               -- UNDER_WIN|OVER_WIN|UNDER_LOSS|OVER_LOSS|NO_EDGE|PUSH (NO_EDGE=position no-bet; PUSH=actual==line only)
    momentum_state        TEXT,               -- RISING | FALLING | FLAT (M009-M4)
    momentum_strength     REAL,               -- 0..3 strength (weak..extreme)
    false_momentum        INTEGER,            -- 0/1 — burst with no line response
    false_momentum_confidence REAL,           -- 0..1 signal confidence
    -- Terminal-checkpoint eligibility (directive: TERMINAL = SETTLEMENT /
    -- AUDIT ONLY).  terminal=1 rows are RETAINED for settlement/audit/
    -- reconstruction but are predictive_eligible=0: they contribute 0 to
    -- every research statistic (accuracy, win rate, calibration,
    -- reliability bins, directional performance, interaction,
    -- chronological blocks, game-weighted performance).
    terminal              INTEGER,            -- 1 = end-of-game observation
    predictive_eligible   INTEGER,            -- 0 when terminal (never research)
    exclusion_reason      TEXT,               -- 'TERMINAL CHECKPOINT' when terminal
    model_version         TEXT NOT NULL,
    recorded_at           TEXT NOT NULL,
    frozen                INTEGER NOT NULL DEFAULT 1,
    UNIQUE(source_game_id, checkpoint_pct)
);
CREATE INDEX IF NOT EXISTS idx_cm_game_pct ON checkpoint_market(source_game_id, checkpoint_pct);
CREATE INDEX IF NOT EXISTS idx_cm_pct      ON checkpoint_market(checkpoint_pct);

-- Small key/value store for scorecard RUN STATE (not game data).  Today it
-- holds one key: 'logic_revision' — the revision of the writer logic whose
-- FULL pass last completed end-to-end.  See SCORECARD_LOGIC_REVISION.
CREATE TABLE IF NOT EXISTS scorecard_state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

_CHECKPOINTS = ("q1", "q2", "q3", "q4", "final")


_ensure_cm_COLS = (
    ("market_timestamp", "TEXT"),
    ("momentum_state", "TEXT"),
    ("momentum_strength", "REAL"),
    ("false_momentum", "INTEGER"),
    ("false_momentum_confidence", "REAL"),
)

# Terminal-checkpoint eligibility columns (directive): stamp + backfill,
# idempotent.  Existing rows keep their recorded values (never rewritten
# by a later model build) — the stamp adds eligibility state only.
_CM_ELIGIBILITY_COLS = (
    ("terminal", "INTEGER"),
    ("predictive_eligible", "INTEGER"),
    ("exclusion_reason", "TEXT"),
)
_PRED_ELIGIBILITY_COLS = (
    ("terminal", "INTEGER"),
    ("predictive_eligible", "INTEGER"),
    ("exclusion_reason", "TEXT"),
)

# Terminal rows whose SOURCE snapshot itself was the end of the game
# (finished label / ended status / Q4 period-over sentinel) — catches a
# pct10..pct90 checkpoint that selected the terminal snapshot.
_SNAPSHOT_TERMINAL_EXISTS_SQL = """EXISTS (
    SELECT 1 FROM snapshots s JOIN games g ON g.id = s.game_id
    WHERE g.source_game_id = {alias}.source_game_id
      AND s.captured_at = {alias}.{ts_col}
      AND (LOWER(COALESCE(s.game_status, '')) IN
           ('ended', 'finished', 'full time', 'ft', 'complete', 'completed')
           OR LOWER(COALESCE(s.period_label, '')) LIKE '%full time%'
           OR LOWER(COALESCE(s.period_label, '')) LIKE '%finished%'
           OR LOWER(COALESCE(s.period_label, '')) LIKE '%end of match%'
           OR LOWER(COALESCE(s.period_label, '')) LIKE '%match ended%'
           OR (COALESCE(s.quarter, 0) >= 4
               AND TRIM(COALESCE(s.clock, '')) IN ('00:00', '0:00', '21:00'))))"""


def _ensure_eligibility_columns(conn) -> None:
    """Idempotent terminal-eligibility migration: add the stamp columns to
    checkpoint_market / predictions / prediction_scores and backfill
    existing rows from their recorded game-time evidence (deterministic —
    repeated execution classifies identically).  Rows are NEVER deleted.
    """
    full_expr = ("CASE COALESCE({c}.classification, '') "
                 "WHEN 'CYBER_2K26' THEN 48.0 ELSE 40.0 END")
    # ── checkpoint_market ──────────────────────────────────────────
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(checkpoint_market)")}
    for name, decl in _CM_ELIGIBILITY_COLS:
        if name not in cols:
            conn.execute(
                f"ALTER TABLE checkpoint_market ADD COLUMN {name} {decl}")
    if "terminal" in cols:
        pass  # legacy table already migrated
    if True:  # backfill runs unconditionally; only NULL rows are touched
        snap_term = _SNAPSHOT_TERMINAL_EXISTS_SQL.format(
            alias="checkpoint_market", ts_col="checkpoint_timestamp")
        # Per-frame contradiction guard — identical semantics to
        # terminal_eligibility.terminal_basis: recorded game-time evidence
        # (elapsed/progress) beats a status flag, so a row whose own game
        # time proves it is NOT the end of the game is never stamped
        # terminal, whatever the snapshot's status says.
        guard_exprs = []
        if "elapsed_minutes" in cols:
            guard_exprs.append(
                "(checkpoint_market.elapsed_minutes IS NOT NULL AND "
                "checkpoint_market.elapsed_minutes < "
                + full_expr.format(c="checkpoint_market") + ")")
        if "progress" in cols:
            guard_exprs.append(
                "(checkpoint_market.progress IS NOT NULL AND "
                "checkpoint_market.progress < 1.0)")
        not_ended = " OR ".join(guard_exprs) if guard_exprs else "0"
        elapsed_full = (
            "(checkpoint_market.elapsed_minutes IS NOT NULL AND "
            "checkpoint_market.elapsed_minutes >= "
            + full_expr.format(c="checkpoint_market") + ")"
            if "elapsed_minutes" in cols else "0")
        # BUCKET-INDEPENDENCE (directive): the pct100 bucket name is NOT
        # terminal evidence — a 39.25/40.00 (98.1%) snapshot frozen into
        # the pct100 bucket is NON-TERMINAL.  Terminality for pre-stamp
        # rows is derived ONLY from the row's own game-time evidence
        # (elapsed >= full duration, progress >= 1.0, or the source
        # snapshot's finished label / Q4 period-over sentinel / ended
        # state with no contradicting game-time field).
        conn.execute(
            f"""UPDATE checkpoint_market
                SET terminal = 1, predictive_eligible = 0,
                    exclusion_reason = '{TERMINAL_EXCLUSION_REASON}'
                WHERE terminal IS NULL AND (
                    ({snap_term} AND NOT ({not_ended}))
                    OR {elapsed_full})""")
        conn.execute(
            """UPDATE checkpoint_market
               SET terminal = 0, predictive_eligible = 1
               WHERE terminal IS NULL""")
        # ── STALE-STAMP REPAIR (label-semantics directive) ──────────
        # Rows stamped terminal=1 by the superseded bucket rule (a game's
        # final snapshot was forced into the pct100 bucket and stamped
        # terminal by the BUCKET, not by its game time — e.g. 39.25/40.00
        # = 98.1%) are reconciled with the authoritative derivation: the
        # row's own recorded game time, contradicted by no per-frame end
        # evidence in its source snapshot (finished label / Q4 period-over
        # sentinel), proves the observation is NOT the end of the game.
        # A status flag never outranks contradicting game-time evidence.
        # Idempotent: re-running reconciles the same rows identically.
        conn.execute(
            f"""UPDATE checkpoint_market
                SET terminal = 0, predictive_eligible = 1,
                    exclusion_reason = NULL
                WHERE terminal = 1
                  AND ((checkpoint_market.elapsed_minutes IS NOT NULL
                        AND checkpoint_market.elapsed_minutes <
                            {full_expr.format(c='checkpoint_market')})
                       OR (checkpoint_market.progress IS NOT NULL
                           AND checkpoint_market.progress < 1.0))
                  AND NOT EXISTS (
                      SELECT 1 FROM snapshots s
                      JOIN games g ON g.id = s.game_id
                      WHERE g.source_game_id =
                                checkpoint_market.source_game_id
                        AND s.captured_at =
                                checkpoint_market.checkpoint_timestamp
                        AND (LOWER(COALESCE(s.period_label, ''))
                                 LIKE '%full time%'
                             OR LOWER(COALESCE(s.period_label, ''))
                                 LIKE '%finished%'
                             OR LOWER(COALESCE(s.period_label, ''))
                                 LIKE '%end of match%'
                             OR LOWER(COALESCE(s.period_label, ''))
                                 LIKE '%match ended%'
                             OR (COALESCE(s.quarter, 0) >= 4
                                 AND TRIM(COALESCE(s.clock, '')) IN
                                     ('00:00', '0:00', '21:00'))))""")
    # ── predictions ────────────────────────────────────────────────
    pcols = {r["name"] for r in conn.execute("PRAGMA table_info(predictions)")}
    for name, decl in _PRED_ELIGIBILITY_COLS:
        if name not in pcols:
            conn.execute(f"ALTER TABLE predictions ADD COLUMN {name} {decl}")
    psnap = _SNAPSHOT_TERMINAL_EXISTS_SQL.format(
        alias="predictions", ts_col="source_snapshot_at")
    pguard = ("(predictions.progress IS NOT NULL AND predictions.progress < 1.0)"
              if "progress" in pcols else "0")
    conn.execute(
        f"""UPDATE predictions
            SET terminal = 1, predictive_eligible = 0,
                exclusion_reason = '{TERMINAL_EXCLUSION_REASON}'
            WHERE terminal IS NULL AND (
                COALESCE(progress, 0) >= 1.0
                OR ({psnap} AND NOT ({pguard})))""")
    conn.execute(
        """UPDATE predictions
           SET terminal = 0, predictive_eligible = 1
           WHERE terminal IS NULL""")
    # ── prediction_scores (denormalized from predictions) ──────────
    scolcols = {r["name"] for r in conn.execute(
        "PRAGMA table_info(prediction_scores)")}
    for name, decl in _PRED_ELIGIBILITY_COLS:
        if name not in scolcols:
            conn.execute(
                f"ALTER TABLE prediction_scores ADD COLUMN {name} {decl}")
    conn.execute(
        f"""UPDATE prediction_scores
            SET terminal = 1, predictive_eligible = 0,
                exclusion_reason = '{TERMINAL_EXCLUSION_REASON}'
            WHERE terminal IS NULL AND prediction_id IN (
                SELECT p.id FROM predictions p
                WHERE COALESCE(p.terminal,
                               CASE WHEN COALESCE(p.progress, 0) >= 1.0
                                    THEN 1 ELSE 0 END) = 1)""")
    conn.execute(
        """UPDATE prediction_scores
           SET terminal = COALESCE(terminal, 0),
               predictive_eligible = COALESCE(predictive_eligible, 1)
           WHERE terminal IS NULL OR predictive_eligible IS NULL""")


def _ensure_cm_columns(conn) -> None:
    """Idempotent migration for checkpoint_market (M009-M3/M4): existing
    tables lack the freshness + momentum columns.  ALTER once; old rows
    keep NULL (honest missing), new recordings populate them."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(checkpoint_market)")}
    for name, decl in _ensure_cm_COLS:
        if name not in cols:
            conn.execute(f"ALTER TABLE checkpoint_market ADD COLUMN {name} {decl}")

# A game is a FRAGMENT (diagnostics only, never headline) unless captured
# with >= 15 snapshots starting in its 1st quarter — a short or mid-game
# capture's errors are capture artifacts, not model accuracy (a 96-second
# Q4-only window can't pace a full game).  `starts_q1` uses the quarter
# column when present (list/event rows sometimes carry quarter=NULL).
_STARTS_Q1_SQL = """(
    SELECT CASE WHEN s.quarter IS NOT NULL THEN (s.quarter <= 1)
                ELSE LOWER(COALESCE(s.period_label, '')) LIKE '1st%' END
    FROM snapshots s WHERE s.game_id = g.id
    ORDER BY s.captured_at ASC LIMIT 1)"""

# Fixed game-completion checkpoints (percent of the 40-minute game).
# The snapshot closest to each target (within tolerance) is selected and
# the prediction computed from snapshots up to and including it — the
# prediction that was actually available at that point (no look-ahead).
FIXED_CHECKPOINT_PCTS = [10, 20, 30, 40, 50, 60, 70, 80, 90]
MAX_DISTANCE_PCT = 5.0  # tolerance: closest snapshot must be within ±5pp


def _utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


# ── Incremental pass gate (2026-09-20) ────────────────────────────────
# The scorecard is a MINUTES-long monolithic pass (observed 6,446s ≈ 1h47m)
# that re-derives the WHOLE history on every loop iteration.  Its writes are
# idempotent and derived only from stored inputs, so a game whose inputs have
# not moved since it was last written cannot produce a different row —
# re-deriving it is pure cost.  The gate skips exactly those games and
# reprocesses everything else.  Measured on the live population:
#
#   stage 3 capture_results     18,615 ended games re-verified
#                               → 12,907 settled OK + 4,946 settled UNKNOWN
#                                 skipped; 674 INVALID already skipped
#   stage 5 market_history      11,570 settled rows re-upserted (1,182,449 of
#                               1,611,678 snapshots re-read) → skipped
#   stage 6 checkpoint_market   11,178 complete games re-derived → skipped
#   genuine work per pass       ~1,346 new games + 395 incomplete ones
#
# Measured end-to-end on a copy of the production DB (prediction freeze on,
# as in production): GATED pass 21.8s, second consecutive pass 12.7s — vs the
# ungated 6,446s.  Stage 6 on the settled population alone cost 220.6s and
# wrote ZERO rows; stage 5 re-read 1.18M snapshots to upsert 11,570 rows that
# were already correct.
#
# The ungated sweep is not only slow — it is a continuous, backward-looking
# repair pass: it re-verifies every OK/UNKNOWN verdict against the CURRENT
# quality gate.  The gate trades that for speed, and the revision interlock
# below is what re-triggers it.  Both residuals were measured on a copy of
# the production DB before shipping: 0 of the 4,946 settled UNKNOWN games
# would be promoted to OK by the current predicates, and the full domain
# criterion in _gate_checkpoints keeps every game that could still gain a
# row in the work set.
#
# SCORECARD_LOGIC_REVISION is the safety interlock.  BUMP IT whenever the
# writer logic of any gated stage changes — _snapshot_history_quality (shared
# with settle_worker), _final_result, the projection / fair-value definition,
# checkpoint selection or FIXED_CHECKPOINT_PCTS, OLV/CLV selection, the
# momentum freeze, or the analytics timezone basis.  While the revision
# stored in scorecard_state differs from this constant every pass is FULL,
# preserving the documented rule that "an OK recorded under an older, laxer
# gate must not survive a now-failing history".  Only a pass that completes
# end-to-end stores it.
SCORECARD_LOGIC_REVISION = "1"

# Grace margin: a game is never settled while its newest input is younger
# than this.  The collector stamps captured_at at insert time, but the WS
# market and event-view paths can insert a row a moment after the gate's
# read; the margin makes that race unable to hide an input.  The collector
# polls every 10s, so 120s is an order of magnitude above observed latency.
# 0 disables the margin (sound only if every writer stamps at insert time).
_SETTLE_GRACE_DEFAULT_S = 120.0


def _settle_grace_s() -> float:
    try:
        return float(os.environ.get("BLM_SCORECARD_SETTLE_GRACE_S",
                                    _SETTLE_GRACE_DEFAULT_S))
    except (TypeError, ValueError):
        return _SETTLE_GRACE_DEFAULT_S


def _incremental_enabled() -> bool:
    """Kill switch: BLM_SCORECARD_INCREMENTAL=0 restores the full sweep."""
    return os.environ.get("BLM_SCORECARD_INCREMENTAL", "1").strip().lower() \
        not in ("0", "false", "no", "off")


def _ago(seconds: float) -> str:
    """ISO stamp `seconds` in the past, same shape as _utcnow()."""
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ")


def _max_ts_by_game(conn, table: str, column: str = "captured_at") -> dict:
    """{source_game_id: MAX(column)} in ONE scan.  {} when the table is
    absent (minimal / degenerate schemas) — the gate then settles nothing."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                    "AND name = ?", (table,)).fetchone() is None:
        return {}
    return {r[0]: r[1] for r in conn.execute(
        f"SELECT source_game_id, MAX({column}) FROM {table} "
        f"GROUP BY source_game_id") if r[1]}


def _max_scored_ts_by_game(conn) -> dict:
    """{source_game_id: MAX(captured_at) over FULLY-SCORED rows} in ONE
    scan; {} when the snapshots table is absent.

    The capture_results settle gate's exact-input basis (NO FINAL defect,
    2026-09-22): grading reads the LAST FULLY-SCORED row — trailing
    degenerate (NULL-score) rows cannot change the verdict — so only a
    NEW SCORED row is new input.  A stored verdict whose history merely
    grew blank rows stays settled; a game with no scored row at all is
    never settled (its verdict can still improve)."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                    "AND name = 'snapshots'").fetchone() is None:
        return {}
    try:
        return {r[0]: r[1] for r in conn.execute(
            """SELECT source_game_id, MAX(captured_at) FROM snapshots
               WHERE home_score IS NOT NULL AND away_score IS NOT NULL
               GROUP BY source_game_id""")}
    except sqlite3.OperationalError:      # pre-migration schema
        return {}


def _is_final_label(period_label: Optional[str]) -> bool:
    p = (period_label or "").lower()
    return any(k in p for k in ("full time", "finished", "end of match", "match ended"))


def _checkpoint_for(quarter: Optional[int], clock: Optional[str],
                    period_label: Optional[str] = None,
                    classification: Optional[str] = None) -> Optional[str]:
    q = quarter
    if q is None:
        q = _period_quarter(period_label)
    if q is None or q < 1:
        return None
    q_min, full = duration_for(classification)
    if q >= 4:
        el = clock_minutes(q, clock, q_min)
        if el is not None and el >= full - 2.0:  # Q4 with <= 2:00 left
            return "final"
        return "q4"
    return f"q{q}"


def _frozen_market_line(conn, source_game_id: str, rows: list[dict],
                        idx: int) -> Optional[float]:
    """Latest verified market total AT-OR-BEFORE rows[idx] (inclusive).

    Snapshot (event-view) lines are primary: the last line observed on ANY
    snapshot up to and including the checkpoint — line moves recorded on
    non-checkpoint snapshots count.  When NO snapshot line was ever
    observed (event-view route down), the eu-swarm WS MatchTotal
    observation at-or-before the checkpoint is the frozen line.

    Never a later observation, never the closing line, never reconstructed
    from later data, never model-derived.  The WS fallback mirrors
    storage.market_observations_before: the PRICE-SELECTED line of the
    latest batch at-or-before (event-view parity — chosen by
    event_parser.select_total_market over every line of the batch:
    1.80–1.95 band, closest to 1.85, tie-break lower line then Over;
    never positional, never "the last line").
    """
    return _frozen_market_obs(conn, source_game_id, rows, idx)[0]


def _frozen_market_obs(conn, source_game_id: str, rows: list[dict],
                       idx: int) -> tuple[Optional[float], Optional[str]]:
    """(line, observation_timestamp) of the frozen market line at-or-
    before rows[idx] — same selection as _frozen_market_line, plus the
    timestamp needed for freshness (M009-M3).  Snapshot-carried lines
    get the LAST carrying snapshot's captured_at (the line can move
    between snapshots); WS fallback gets the observation's captured_at.
    (None, None) when no line exists at-or-before."""
    line: Optional[float] = None
    ts: Optional[str] = None
    for rr in rows[: idx + 1]:
        if rr.get("total_line") is not None:
            line = float(rr["total_line"])
            ts = rr.get("captured_at")
    if line is not None:
        return line, ts
    # WS fallback: price-selected line of the latest batch AT-OR-BEFORE
    # the checkpoint (same selection policy as the live pipeline —
    # select_total_market; frozen semantics unchanged: never a later
    # observation, never the closing line).
    ws_rows = conn.execute(
        """SELECT line_value, over_price, under_price, captured_at
           FROM market_observations
           WHERE source_game_id=? AND market_type='MatchTotal'
             AND captured_at = (
                 SELECT MAX(captured_at) FROM market_observations
                 WHERE source_game_id=? AND market_type='MatchTotal'
                   AND captured_at <= ?)
           ORDER BY line_value ASC""",
        (source_game_id, source_game_id, rows[idx]["captured_at"]),
    ).fetchall()
    sel = select_total_market([
        {"line": r["line_value"], "over": r["over_price"],
         "under": r["under_price"]} for r in ws_rows
    ])
    if sel["line"] is not None:
        return float(sel["line"]), ws_rows[0]["captured_at"]
    return None, None


# M009-M3: market freshness (directive sections 3, 5).  The stale
# threshold is the EXISTING system definition — the dashboard treats a
# market as fresh when its age <= 300s (dashboard.js `age <= 300`) —
# made configurable via env rather than hard-coded.
MARKET_STALE_SECONDS = int(os.environ.get("BLM_MARKET_STALE_SECONDS", "300"))

# Model-output invariant: authoritative BLM predictions (blm_fair_value /
# model_total / projected_total) must lie on the half-point grid {n/2}.
# Rows recorded/scored BEFORE the cutover are HISTORICAL model outputs
# (report-only in the integrity scan — immutable checkpoint rows keep
# their 1dp fairs by design); rows AT/AFTER the cutover must be x.0/x.5
# and the scan FAILS on any that are not.  The cutover is the UTC instant
# the quantizing code first went live (systemd collector/server restart
# that loaded projection.quantize_half) — an earlier cutover would
# permanently FAIL immutable rows written by the pre-quantization code.
MODEL_OUTPUT_INVARIANT_SINCE = "2026-09-03T17:46:59Z"


def _parse_ts(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    # ALWAYS tz-aware: legacy rows may carry naive timestamps; comparing a
    # naive datetime against an aware one raises TypeError.  Naive is
    # interpreted as UTC (the store writes Z-suffixed UTC).
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _market_age_seconds(market_ts: Optional[str],
                        checkpoint_ts: Optional[str]) -> Optional[float]:
    """snapshot_timestamp - market_timestamp (directive section 3).  A
    negative age (clock skew) clamps to 0 — a line is never fresher
    than the checkpoint that froze it."""
    mt, ct = _parse_ts(market_ts), _parse_ts(checkpoint_ts)
    if mt is None or ct is None:
        return None
    return max(0.0, (ct - mt).total_seconds())


def _market_status(market_ts: Optional[str], checkpoint_ts: Optional[str],
                   stale_seconds: int = MARKET_STALE_SECONDS) -> Optional[str]:
    """LIVE | STALE | MISSING.  LIVE when a fresh market line exists at
    the checkpoint; STALE when the frozen line is older than the
    threshold; MISSING when no line was ever observed."""
    if market_ts is None:
        return "MISSING"
    age = _market_age_seconds(market_ts, checkpoint_ts)
    if age is None:
        return None
    return "LIVE" if age <= stale_seconds else "STALE"


def _freshness_bucket(age: Optional[float]) -> Optional[str]:
    """Freshness buckets (directive section 3): 0-10s / 10-30s / 30-60s /
    60-120s / 120-300s / 300s+.  Boundary values fall into the named
    range (age 10 -> \"10-30s\", age 300 -> \"300s+\" — matching the
    bucket NAMES; the LIVE/STALE status boundary stays at 300 exactly)."""
    if age is None:
        return None
    if age < 10:
        return "0-10s"
    if age < 30:
        return "10-30s"
    if age < 60:
        return "30-60s"
    if age < 120:
        return "60-120s"
    if age < 300:
        return "120-300s"
    return "300s+"


def _edge_class(status: Optional[str],
                blm_market_diff: Optional[float]) -> Optional[str]:
    """LIVE_EDGE only for a FRESH market (directive section 5).  A stale
    differential is retained for research but is NEVER a live edge."""
    if status is None or blm_market_diff is None:
        return None
    if status == "LIVE":
        return "LIVE_EDGE"
    if status == "STALE":
        return "STALE_DIFFERENTIAL"
    return None


def _period_quarter(period_label: Optional[str]) -> Optional[int]:
    """Derive quarter number from a period label ("3rd Quarter" -> 3)."""
    p = (period_label or "").lower()
    m = re.search(r"(\d)(?:st|nd|rd|th)?\s*quarter", p)
    if m:
        return int(m.group(1))
    if p.startswith("half"):
        return 2
    return None


def _progress_of(r: dict) -> Optional[float]:
    """Game-completion fraction (0..1) for a snapshot row, or None.

    Uses quarter + clock; falls back to the period label when the
    structured quarter is missing (event-view snapshots often store
    only the label).
    """
    q = r.get("quarter")
    if q is None:
        q = _period_quarter(r.get("period_label"))
    # "Half End"/"Half Time" snapshots sit at the half-time boundary:
    # half the game regardless of the clock display (the virtual clock
    # shows the period-length sentinel there too).
    label = (r.get("period_label") or "").lower()
    q_min, full = duration_for(r.get("classification"))
    if q == 2 and label.startswith("half"):
        return round(full / 2.0 / full, 4)
    el = clock_minutes(q, r.get("clock"), q_min)
    if el is None:
        return None
    return round(min(1.0, max(0.0, el / full)), 4)


def _outcome_vs_line(final_total: Optional[int], line: Optional[float]) -> Optional[str]:
    """OVER | UNDER | PUSH against a market line — exact comparison, no
    rounding of the underlying values before classification."""
    if final_total is None or line is None:
        return None
    return "OVER" if final_total > line else "UNDER" if final_total < line else "PUSH"


def _edge_vs_line(final_total: Optional[int], line: Optional[float]) -> Optional[float]:
    """actual_total - line, unrounded edge (rounded only for storage)."""
    if final_total is None or line is None:
        return None
    return round(final_total - line, 2)


def _first_verified_line(conn, source_game_id: str, rows: list[dict]) -> Optional[float]:
    """OLV: the FIRST verified total line of the game — first
    snapshot-carried line; when the event-view route never delivered one,
    the earliest eu-swarm WS MatchTotal observation (lowest line of the
    earliest batch, same convention as the frozen checkpoint fallback)."""
    for r in rows:
        if r.get("total_line") is not None:
            return float(r["total_line"])
    row = conn.execute(
        """SELECT line_value FROM market_observations
           WHERE source_game_id=? AND market_type='MatchTotal'
           ORDER BY captured_at ASC, line_value ASC LIMIT 1""",
        (source_game_id,),
    ).fetchone()
    if row and row["line_value"] is not None:
        return float(row["line_value"])
    return None


def _last_verified_line(conn, source_game_id: str, rows: list[dict]) -> Optional[float]:
    """CLV: the LAST verified total line — last snapshot-carried line;
    when none, the latest eu-swarm WS MatchTotal observation (lowest line
    of the latest batch)."""
    for r in reversed(rows):
        if r.get("total_line") is not None:
            return float(r["total_line"])
    row = conn.execute(
        """SELECT line_value FROM market_observations
           WHERE source_game_id=? AND market_type='MatchTotal'
           ORDER BY captured_at DESC, line_value ASC LIMIT 1""",
        (source_game_id,),
    ).fetchone()
    if row and row["line_value"] is not None:
        return float(row["line_value"])
    return None


def _market_vs_fair_signal(market: Optional[float],
                           fair: Optional[float]) -> Optional[str]:
    """Value-direction label (M009 terminology, RM-3 alignment):
    MARKET > FAIR = UNDER_VALUE, MARKET < FAIR = OVER_VALUE,
    MARKET == FAIR = NO_EDGE (position no-bet — no measurable edge;
    NEVER 'PUSH'.  'PUSH' is reserved for the settlement outcome
    actual==market; the old 'PUSH (equal)' signal label conflated
    'no value position' with 'line landed')."""
    if market is None or fair is None:
        return None
    if market > fair:
        return "UNDER_VALUE"
    if market < fair:
        return "OVER_VALUE"
    return "NO_EDGE"


def _checkpoint_outcome(fair: Optional[float], market: Optional[float],
                        actual: Optional[float]) -> Optional[str]:
    """BLM checkpoint position vs market, resolved against the actual
    (M009 section 5, settlement-forensic fix).

    MODEL POSITION (fair vs market):
        fair > market -> OVER       fair < market -> UNDER
        fair == market -> NO_EDGE   (no bet — no direction; NEVER 'PUSH')
    MARKET OUTCOME (actual vs market):
        actual > market -> OVER     actual < market -> UNDER
        actual == market -> PUSH    (the ONLY genuine settlement push)
    BET RESULT:
        OVER/UNDER + side wins -> *_WIN; side loses -> *_LOSS;
        NO_EDGE -> NO_BET (contributes nothing to win/loss/denominator).

    A position exactly on the line is NOT a push — it is a no-bet.
    Only the actual landing exactly on the line is a PUSH.  With x.5
    markets and integer actuals the outcome-push branch is
    arithmetically unreachable (true PUSH count = 0)."""
    if fair is None or market is None or actual is None:
        return None
    if fair == market:
        return "NO_EDGE"        # position no-bet — no value direction
    if actual == market:
        return "PUSH"           # genuine market push — line landed exactly
    if fair < market:           # BLM positioned UNDER the market
        return "UNDER_WIN" if actual < market else "UNDER_LOSS"
    return "OVER_WIN" if actual > market else "OVER_LOSS"


def _market_move_toward_blm(olv: Optional[float], clv: Optional[float],
                            fair: Optional[float]) -> Optional[str]:
    """Did the market subsequently move TOWARD / AWAY from BLM fair value
    (M009 section 10)?  Compare the CLOSING line's distance to fair vs the
    OPENING line's distance: |CLV - fair| < |OLV - fair| => TOWARD."""
    if olv is None or clv is None or fair is None:
        return None
    dist_opening = abs(olv - fair)
    dist_closing = abs(clv - fair)
    if dist_closing < dist_opening:
        return "TOWARD"
    if dist_closing > dist_opening:
        return "AWAY"
    return "UNCHANGED"


# A score dip at or below this many points on one snapshot is treated as a
# transient event-view/render glitch (the slow event page can display a
# stale scoreboard 1-4 pts behind the live state).  Above this -> INVALID.
TRANSIENT_REGRESSION_MAX = 4
# Valid rows allowed to recover to >= the pre-glitch level before a small
# dip is treated as a sustained regression -> INVALID.
GLITCH_RECOVERY_ROWS = 5


def _snapshot_history_quality(rows: list[dict]) -> tuple[str, str]:
    """Validate a game's snapshot history for scoreability.

    Returns (status, reason):
      status = OK | INVALID
      reason = short human string describing the first failure.

    Checks (in order): ordering, identity, score monotonicity, no
    impossible transitions, classification consistency.  A single bad
    snapshot poisons the whole game — it must not inflate accuracy.

    Transient-regression tolerance: a score dip of <= TRANSIENT_REGRESSION_MAX
    points (a stale event-view render) is skipped and the scan continues
    from the last valid pre-glitch state, provided the scores recover to
    >= the pre-glitch level within GLITCH_RECOVERY_ROWS valid rows.
    """
    if not rows:
        return "INVALID", "no snapshots"
    # 1. timestamp ordering (captured_at must be strictly non-decreasing)
    ts_prev = None
    for r in rows:
        ts = r.get("captured_at")
        if ts is None:
            return "INVALID", "missing captured_at"
        if ts_prev is not None and ts < ts_prev:
            return "INVALID", "timestamp out of order"
        ts_prev = ts
    # 2. event identity: every snapshot must match the game's identity
    gid = rows[0].get("source_game_id")
    for r in rows:
        if r.get("source_game_id") != gid:
            return "INVALID", "cross-event contamination"
        if r.get("classification") != rows[0].get("classification"):
            return "INVALID", "classification changed mid-game"
    # 3. score monotonicity (basketball scores only increase) + no
    #    impossible transitions (a big regression = wrong event/instance).
    #    A >50pt hop is only impossible when the wall-clock gap between
    #    the two captures is short: virtual games run ~7x real speed
    #    (~33 pts/real-min), so a big hop across a multi-minute capture
    #    gap is a legitimate fast game, while 50+ pts in under 90s is
    #    physically impossible = foreign/contaminated state (observed:
    #    the lobby-attribution jumps of 55-108 pts in 9-12s ticks).
    #    A regression of <= TRANSIENT_REGRESSION_MAX points on one
    #    snapshot is a transient event-view/render glitch (the slow event
    #    page can display a stale scoreboard 1-4 pts behind the live state
    #    for a row or two — every one of the 64 poisoning dips observed
    #    across the 62 INVALID games was an event-view row of 1-4 pts,
    #    never identity contamination).  The offending snapshot is SKIPPED
    #    and the monotonic scan continues from the last valid pre-glitch
    #    state; the game stays VALID only if the scores recover to >= the
    #    pre-glitch level within GLITCH_RECOVERY_ROWS valid rows, otherwise
    #    the regression is sustained and the game is INVALID (unchanged).
    last = None
    last_ts = None
    baseline = None         # pre-glitch (home, away) that must be re-attained
    recovery_budget = 0     # valid rows left to recover before INVALID
    for r in rows:
        hs, as_ = r.get("home_score"), r.get("away_score")
        if hs is None or as_ is None:
            continue
        if last is not None:
            lh, la = last
            down_h = lh - hs   # > 0  => home score went DOWN
            down_a = la - as_  # > 0  => away score went DOWN
            if down_h > 0 or down_a > 0:
                # any side dropping beyond tolerance = genuine regression
                if (down_h > TRANSIENT_REGRESSION_MAX
                        or down_a > TRANSIENT_REGRESSION_MAX):
                    return "INVALID", "score regression (contamination?)"
                # small dip: transient-glitch candidate — skip this snapshot
                if baseline is None:
                    baseline = last
                    recovery_budget = GLITCH_RECOVERY_ROWS
                recovery_budget -= 1
                if recovery_budget <= 0:
                    return "INVALID", "sustained score regression"
                last_ts = r.get("captured_at")   # time passes; state does not
                continue
            if baseline is not None:
                if hs >= baseline[0] and as_ >= baseline[1]:
                    baseline = None               # recovered — resume normal
                else:
                    recovery_budget -= 1
                    if recovery_budget <= 0:
                        return "INVALID", "sustained score regression"
            if hs - lh > 50 or as_ - la > 50:
                gap_sec = None
                if last_ts:
                    try:
                        gap_sec = (datetime.fromisoformat(
                            r["captured_at"].replace("Z", "+00:00"))
                            - datetime.fromisoformat(
                                last_ts.replace("Z", "+00:00"))).total_seconds()
                    except Exception:
                        pass
                if gap_sec is None or gap_sec < 90.0:
                    return "INVALID", "impossible score jump"
        last = (hs, as_)
        last_ts = r.get("captured_at")
    # A dip still awaiting recovery when the history ends is unresolved:
    # the terminal state cannot be trusted (a stale final read) — INVALID.
    if baseline is not None:
        return "INVALID", "unrecovered score regression"
    return "OK", ""


class Scorecard:
    """Persistent projection-accuracy scorer (thread-safe)."""

    def __init__(self, db_path: Path | str):
        self._db_path = Path(db_path)
        self._lock = threading.Lock()
        self._force_full = False          # set by run(incremental=False)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    # ── Incremental pass gate (2026-09-20) ────────────────────────────
    # A game is SETTLED when the stored derivation is provably a no-op to
    # repeat: every input the derivation reads is unchanged since it was
    # written, and each input is old enough that no writer can still be
    # holding it.  Gated stages then skip settled games and reprocess
    # everything else (new games, grown histories, chained verdicts).
    # Full rationale + the revision interlock: SCORECARD_LOGIC_REVISION.

    def _gate_active(self, conn) -> bool:
        """True when this pass may skip settled games: the env kill switch
        is on AND the stored logic revision matches the code's."""
        if self._force_full or not _incremental_enabled():
            return False
        try:
            row = conn.execute("SELECT value FROM scorecard_state "
                               "WHERE key = 'logic_revision'").fetchone()
        except sqlite3.OperationalError:      # pre-migration database
            return False
        return bool(row) and row[0] == SCORECARD_LOGIC_REVISION

    def _store_revision(self) -> None:
        """Stamp the revision a completed FULL pass just validated.  Only
        called after every stage returned, so a failed pass leaves the
        interlock open and the next pass is FULL again."""
        conn = self._connect()
        try:
            conn.execute(
                """INSERT INTO scorecard_state (key, value)
                   VALUES ('logic_revision', ?)
                   ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
                (SCORECARD_LOGIC_REVISION,))
            conn.commit()
        finally:
            conn.close()

    def _gate_results(self, conn) -> set[str]:
        """capture_results gate — settled game_ids, or an empty set when
        the gate is off.

        THE EXACT INPUT TEST: capture_results derives a result from the
        snapshots of ONE game row (`WHERE game_id = ?`).  It stores
        result_at = the last of those snapshots, so `result_at ==
        max(captured_at)` proves the stored verdict was derived from
        precisely the snapshot list present now — repeating the identical
        predicate over the identical list cannot change the verdict
        (OK, UNKNOWN or the NULL finals that accompany them).

        Both directions of inequality keep the game UNSETTLED: a newer
        snapshot (history grew — the reason UNKNOWN rows are re-verified
        each run) and an OLDER one (the verdict came from a sibling
        `base#iN` chain, which this stage never reads — preserving the
        sweep's existing treatment of chained verdicts).
        """
        if not self._gate_active(conn):
            return set()
        # Scored-basis exact-input test: the verdict grades the last
        # FULLY-SCORED snapshot row, so trailing degenerate (blank) rows
        # are NOT new input (NO FINAL defect, 2026-09-22 — otherwise a
        # game graded OK would be re-read forever as the collector's
        # blank tail rows arrived).
        max_snap = _max_scored_ts_by_game(conn)
        cut = _ago(_settle_grace_s())
        out: set[str] = set()
        for sid, status, result_at in conn.execute(
                "SELECT source_game_id, final_result_status, result_at "
                "FROM game_results"):
            if status not in ("OK", "UNKNOWN"):
                continue                      # INVALID is final and skipped
            if result_at != max_snap.get(sid):
                continue                      # chained verdict or grown history
            if result_at > cut:
                continue                      # newer than the grace margin
            out.add(sid)
        return out

    def _gate_market(self, conn) -> set[str]:
        """record_market_history gate.

        The row upserts values derived from game_results + games +
        snapshots + market_observations (OLV/CLV fallback) + predictions
        (model_versions).  Any one of them newer than the row's own
        recorded_at means the derivation read a smaller input set than the
        one present now, so the stored row cannot be trusted — reprocess.
        A changed analytics timezone invalidates the local hour/day/date
        fields under the same rule.
        The final result itself is an input: settle_worker can re-settle a
        game from a sibling `base#iN` chain, which rewrites game_results
        WITHOUT adding a snapshot to the base row, so the result's own
        result_at is compared as well.
        """
        if not self._gate_active(conn):
            return set()
        max_snap = _max_ts_by_game(conn, "snapshots")
        max_obs = _max_ts_by_game(conn, "market_observations")
        max_pred = _max_ts_by_game(conn, "predictions", "predicted_at")
        cut = _ago(_settle_grace_s())
        try:
            tz_name = analytics_tz()
        except Exception:
            return set()                      # unknown basis -> full sweep
        out: set[str] = set()
        for sid, rec, tz, result_at in conn.execute(
                """SELECT m.source_game_id, m.recorded_at, m.analytics_tz,
                          r.result_at
                     FROM market_history m
                     JOIN game_results r
                       ON r.source_game_id = m.source_game_id
                    WHERE r.final_result_status = 'OK'"""):
            if tz != tz_name:
                continue
            if result_at > rec:
                continue                      # result re-settled after the write
            if max_snap.get(sid, "") > rec or max_obs.get(sid, "") > rec \
                    or max_pred.get(sid, "") > rec:
                continue                      # an input moved after the write
            if max(max_snap.get(sid) or "", max_obs.get(sid) or "") > cut:
                continue                      # inside the grace margin
            out.add(sid)
        return out

    def _gate_checkpoints(self, conn) -> set[str]:
        """record_checkpoint_market gate.

        PROVABLY SUFFICIENT, by construction rather than by re-derivation
        identity: the checkpoint domain is the FIXED list
        FIXED_CHECKPOINT_PCTS + [100] — 10 values — and
        UNIQUE(source_game_id, checkpoint_pct) forbids duplicates.  A game
        holding all 10 rows therefore has NO row the stage could add, under
        ANY selection logic, and INSERT OR IGNORE means no existing row can
        change.  The write is a no-op; nothing else about these rows is even
        read.

        Deliberately NOT keyed on staleness: a snapshot arriving later (or a
        line observed later) cannot alter or extend a complete set, because
        the stage never updates and never deletes.  That is the same
        immutability contract the table is built on.

        Games with FEWER than the full domain stay in the work set — a pct
        that fell outside the MAX_DISTANCE_PCT tolerance is still addable —
        so the sweep keeps its ability to fill in a checkpoint row the
        current tolerance accepts.  11,178 of 11,573 games are complete;
        395 stay in the work set.

        A future change to FIXED_CHECKPOINT_PCTS (or to any writer that
        could UPDATE these rows) changes what "complete" means and must bump
        SCORECARD_LOGIC_REVISION.
        """
        if not self._gate_active(conn):
            return set()
        expected = len(FIXED_CHECKPOINT_PCTS) + 1        # 10..90 + 100
        out: set[str] = set()
        for sid, n in conn.execute(
                "SELECT source_game_id, COUNT(*) FROM checkpoint_market "
                "GROUP BY source_game_id"):
            if n == expected:
                out.add(sid)
        return out

    def _init(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(SCORECARD_SCHEMA)
                # result reconciliation (directive 2026-09-23): the
                # provenance column the reconciler writes — ensured here
                # so this sweep's guarded reads cannot outrun the
                # migration (idempotent; no-op once present).
                _cols = {r["name"] for r in conn.execute(
                    "PRAGMA table_info(game_results)")}
                if "result_source" not in _cols:
                    conn.execute(
                        "ALTER TABLE game_results "
                        "ADD COLUMN result_source TEXT")
                # migrate pre-fragment DBs (ADD COLUMN is cheap + idempotent)
                cols = {r["name"] for r in conn.execute(
                    "PRAGMA table_info(prediction_scores)")}
                if "fragment" not in cols:
                    conn.execute(
                        "ALTER TABLE prediction_scores "
                        "ADD COLUMN fragment INTEGER NOT NULL DEFAULT 0")
                # backfill existing rows with their TRUE fragment (the ADD
                # COLUMN default of 0 would mislabel every old fragment game)
                conn.execute(
                    f"""UPDATE prediction_scores
                        SET fragment = CASE WHEN EXISTS (
                            SELECT 1 FROM games g
                            WHERE g.source_game_id = prediction_scores.source_game_id
                              AND (SELECT COUNT(*) FROM snapshots s
                                   WHERE s.game_id = g.id) >= 15
                              AND {_STARTS_Q1_SQL}
                              AND NOT EXISTS (SELECT 1 FROM game_quality q
                                              WHERE q.source_game_id = g.source_game_id
                                                AND q.status = 'INVALID'))
                        THEN 0 ELSE 1 END""")
                # Terminal-checkpoint eligibility migration (directive):
                # stamp + backfill terminal / predictive_eligible on the
                # research tables — idempotent, rows never deleted.
                _ensure_eligibility_columns(conn)
                conn.commit()
            finally:
                conn.close()

    # ── Record predictions ─────────────────────────────────────────

    def record_predictions(self) -> dict[str, int]:
        """Record checkpoint predictions for every game — and REBASE any
        existing row onto the CURRENT projection code.

        v4-pace-1 is defined by projection.py as it exists today: a
        prediction stored by an older build (pre live-score-floor, pre
        single-source) is NOT a v4-pace-1 output.  Every run recomputes
        each checkpoint from the same snapshots (deterministic, no
        final-result leakage — snapshots are immutable inputs) and
        upserts, so the stored table always reflects the current model
        version definition and the scorecard never measures a dead build.

        HARD FREEZE: while prediction generation is frozen this phase is
        a no-op — no rows are created and existing rows are never
        rewritten.  Historical prediction records stay byte-identical.
        """
        if _prediction_freeze_active():
            return {"checked": 0, "recorded": 0, "rebased": 0,
                    "skipped_no_checkpoint": 0, "frozen": True,
                    "reason": FREEZE_REASON}
        stats = {"checked": 0, "recorded": 0, "rebased": 0,
                 "skipped_no_checkpoint": 0}
        with self._lock:
            conn = self._connect()
            try:
                games = conn.execute(
                    "SELECT id, source_game_id, classification FROM games"
                ).fetchall()
                for g in games:
                    # Release the SQLite write lock after the previous game:
                    # the write tx opened by _record_game must not stay open
                    # across all ~2,040 games (that continuous 100s+ window
                    # is what starved the V4 collector).  Committing per
                    # game keeps each game's checkpoints atomic together and
                    # is a cheap no-op when the previous game wrote nothing.
                    conn.commit()
                    stats["checked"] += 1
                    rows = conn.execute(
                        "SELECT * FROM snapshots WHERE game_id=? ORDER BY captured_at ASC",
                        (g["id"],),
                    ).fetchall()
                    rows = [dict(r) for r in rows]
                    recorded, rebased = self._record_game(conn, g, rows)
                    stats["recorded"] += recorded
                    stats["rebased"] += rebased
                conn.commit()
            finally:
                conn.close()
        return stats

    def _record_game(self, conn, g, rows: list[dict]) -> tuple[int, int]:
        """Record or REBASE checkpoints for one game.

        Returns (recorded, rebased): newly inserted rows vs existing rows
        whose projection changed (i.e. an older model build had stored it).
        Each checkpoint is defined by the FIRST snapshot that carries it
        (the moment the quarter started) and is written exactly once per
        run — deterministic and idempotent."""
        n = 0
        rb = 0
        seen: set[str] = set()
        for i, r in enumerate(rows):
            cp = _checkpoint_for(r.get("quarter"), r.get("clock"),
                                 r.get("period_label"), r.get("classification"))
            if cp is None or cp in seen:
                continue
            seen.add(cp)
            # FREEZE the market: the last PokerBet-observed total line at
            # or before THIS checkpoint snapshot — never a later line,
            # never model-derived.  Snapshot lines (event-view) are
            # primary and may arrive on any snapshot, not only checkpoint
            # rows; when the event-view route is down, the eu-swarm WS
            # feed's MatchTotal observation at-or-before is the frozen
            # line (re-evaluated per checkpoint, so moves are captured).
            last_line = _frozen_market_line(conn, g["source_game_id"], rows, i)
            # Pin the frozen line into the projection (same value as the
            # snapshot-derived line when both exist — the override only
            # matters when the WS feed supplied the market).
            proj = project(rows[: i + 1], last_line)
            if proj["home_projection"] is None or proj["away_projection"] is None:
                continue
            combined = (proj["home_score"] or 0) + (proj["away_score"] or 0) \
                if proj["home_score"] is not None else None
            # Terminal eligibility: a checkpoint whose snapshot shows the
            # end of the game (full duration reached, Q4 period-over
            # sentinel, finished label) is settlement/audit only.
            terminal, pelig, reason = eligibility_state(
                classification=g["classification"],
                elapsed_minutes=proj["elapsed_minutes"],
                progress=proj["progress"],
                quarter=r.get("quarter"),
                clock=r.get("clock"),
                period_label=r.get("period_label"),
                game_status=r.get("game_status"),
            )
            cur = conn.execute(
                "SELECT projected_total FROM predictions "
                "WHERE source_game_id=? AND checkpoint=? AND model_version=?",
                (g["source_game_id"], cp, MODEL_VERSION),
            ).fetchone()
            conn.execute(
                """INSERT INTO predictions (
                    source_game_id, classification, model_version, checkpoint,
                    quarter, predicted_at, source_snapshot_at, elapsed_minutes,
                    progress, home_score, away_score, combined,
                    projected_home, projected_away, projected_total, market_total, valid,
                    terminal, predictive_eligible, exclusion_reason)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1,
                        ?, ?, ?)
                ON CONFLICT(source_game_id, checkpoint, model_version) DO UPDATE SET
                    classification = excluded.classification,
                    quarter = excluded.quarter,
                    source_snapshot_at = excluded.source_snapshot_at,
                    elapsed_minutes = excluded.elapsed_minutes,
                    progress = excluded.progress,
                    home_score = excluded.home_score,
                    away_score = excluded.away_score,
                    combined = excluded.combined,
                    projected_home = excluded.projected_home,
                    projected_away = excluded.projected_away,
                    projected_total = excluded.projected_total,
                    market_total = excluded.market_total,
                    valid = 1,
                    terminal = excluded.terminal,
                    predictive_eligible = excluded.predictive_eligible,
                    exclusion_reason = excluded.exclusion_reason""",
                (
                    g["source_game_id"], g["classification"], MODEL_VERSION, cp,
                    r.get("quarter"), _utcnow(), r["captured_at"],
                    proj["elapsed_minutes"], proj["progress"],
                    proj["home_score"], proj["away_score"], combined,
                    proj["home_projection"], proj["away_projection"],
                    proj["expected_total"], last_line,
                    1 if terminal else 0, 1 if pelig else 0, reason,
                ),
            )
            if cur is None:
                n += 1
            elif abs((cur["projected_total"] or 0) - (proj["expected_total"] or 0)) > 0.05:
                rb += 1
        return n, rb

    # ── Fixed game-completion checkpoints ─────────────────────────

    def record_fixed_checkpoints(self) -> dict[str, int]:
        """Record predictions at fixed 10%..90% game-completion points.

        For each game and each target, select the snapshot whose elapsed
        game time is closest to the target (within MAX_DISTANCE_PCT) and
        record the projection from snapshots up to and including it —
        exactly the prediction that was available at that moment.

        HARD FREEZE: a no-op while prediction generation is frozen (no
        new rows, no rebase of existing rows).
        """
        if _prediction_freeze_active():
            return {"checked": 0, "recorded": 0,
                    "skipped_no_snapshot": 0, "skipped_tolerance": 0,
                    "frozen": True, "reason": FREEZE_REASON}
        stats = {"checked": 0, "recorded": 0,
                 "skipped_no_snapshot": 0, "skipped_tolerance": 0}
        with self._lock:
            conn = self._connect()
            try:
                games = conn.execute(
                    "SELECT id, source_game_id, classification FROM games"
                ).fetchall()
                for g in games:
                    # Per-game commit — see record_predictions: never hold
                    # the write tx across the whole games table.
                    conn.commit()
                    stats["checked"] += 1
                    rows = [dict(r) for r in conn.execute(
                        "SELECT * FROM snapshots WHERE game_id=? ORDER BY captured_at ASC",
                        (g["id"],),
                    ).fetchall()]
                    stats["recorded"] += self._record_fixed_game(conn, g, rows, stats)
                conn.commit()
            finally:
                conn.close()
        return stats

    def _record_fixed_game(self, conn, g, rows: list[dict], stats: dict) -> int:
        """Record or REBASE fixed % checkpoints for one game (same
        current-code-wins semantics as _record_game)."""
        n = 0
        for pct in FIXED_CHECKPOINT_PCTS:
            target = pct / 100.0
            cp_key = f"pct{pct}"
            # closest snapshot to the target
            best: Optional[tuple[float, int]] = None
            for i, r in enumerate(rows):
                prog = _progress_of(r)
                if prog is None:
                    continue
                d = abs(prog - target)
                if best is None or d < best[0]:
                    best = (d, i)
            if best is None:
                stats["skipped_no_snapshot"] += 1
                continue
            dist_pct = round(best[0] * 100.0, 2)
            if dist_pct > MAX_DISTANCE_PCT:
                stats["skipped_tolerance"] += 1
                continue
            idx = best[1]
            r = rows[idx]
            # FREEZE the market: last PokerBet-observed line at/before this
            # checkpoint snapshot — same at-or-before rule as the quarter
            # checkpoints (snapshot lines primary, eu-swarm WS fallback).
            line = _frozen_market_line(conn, g["source_game_id"], rows, idx)
            proj = project(rows[: idx + 1], line)
            if proj["home_projection"] is None or proj["away_projection"] is None:
                stats["skipped_no_snapshot"] += 1
                continue
            combined = ((proj["home_score"] or 0) + (proj["away_score"] or 0)
                        if proj["home_score"] is not None else None)
            # Terminal eligibility: a fixed checkpoint whose snapshot shows
            # the end of the game is settlement/audit only.
            terminal, pelig, reason = eligibility_state(
                classification=g["classification"],
                elapsed_minutes=proj["elapsed_minutes"],
                progress=proj["progress"],
                quarter=r.get("quarter"),
                clock=r.get("clock"),
                period_label=r.get("period_label"),
                game_status=r.get("game_status"),
            )
            cur = conn.execute(
                "SELECT projected_total FROM predictions "
                "WHERE source_game_id=? AND checkpoint=? AND model_version=?",
                (g["source_game_id"], cp_key, MODEL_VERSION),
            ).fetchone()
            conn.execute(
                """INSERT INTO predictions (
                    source_game_id, classification, model_version, checkpoint,
                    checkpoint_percent, distance_pct, quarter, predicted_at,
                    source_snapshot_at, elapsed_minutes, progress,
                    home_score, away_score, combined,
                    projected_home, projected_away, projected_total, market_total, valid,
                    terminal, predictive_eligible, exclusion_reason)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1,
                        ?, ?, ?)
                ON CONFLICT(source_game_id, checkpoint, model_version) DO UPDATE SET
                    classification = excluded.classification,
                    checkpoint_percent = excluded.checkpoint_percent,
                    distance_pct = excluded.distance_pct,
                    quarter = excluded.quarter,
                    source_snapshot_at = excluded.source_snapshot_at,
                    elapsed_minutes = excluded.elapsed_minutes,
                    progress = excluded.progress,
                    home_score = excluded.home_score,
                    away_score = excluded.away_score,
                    combined = excluded.combined,
                    projected_home = excluded.projected_home,
                    projected_away = excluded.projected_away,
                    projected_total = excluded.projected_total,
                    market_total = excluded.market_total,
                    valid = 1,
                    terminal = excluded.terminal,
                    predictive_eligible = excluded.predictive_eligible,
                    exclusion_reason = excluded.exclusion_reason""",
                (
                    g["source_game_id"], g["classification"], MODEL_VERSION, cp_key,
                    target, dist_pct, r.get("quarter"), _utcnow(), r["captured_at"],
                    proj["elapsed_minutes"], proj["progress"],
                    proj["home_score"], proj["away_score"], combined,
                    proj["home_projection"], proj["away_projection"],
                    proj["expected_total"], line,
                    1 if terminal else 0, 1 if pelig else 0, reason,
                ),
            )
            n += 1
        return n

    # ── Final results ──────────────────────────────────────────────

    def capture_results(self) -> dict[str, int]:
        """Capture final results for ended games (once per game).

        Quality-gated: a game whose snapshot history fails validation
        (ordering, identity, monotonicity) is recorded as UNKNOWN and
        never scored.
        """
        stats = {"checked": 0, "ok": 0, "unknown": 0, "invalid": 0,
                 "skipped_settled": 0, "skipped_protected": 0}
        with self._lock:
            conn = self._connect()
            try:
                settled = self._gate_results(conn)
                games = conn.execute(
                    "SELECT id, source_game_id, classification, status FROM games"
                ).fetchall()
                for g in games:
                    # Per-game commit: release the write lock taken by the
                    # previous ended game's result/quality upserts instead of
                    # holding one tx across every game in the table.
                    conn.commit()
                    if g["status"] != "ended":
                        continue
                    if g["source_game_id"] in settled:
                        stats["skipped_settled"] += 1
                        continue
                    stats["checked"] += 1
                    has = conn.execute(
                        "SELECT final_result_status FROM game_results WHERE source_game_id=?",
                        (g["source_game_id"],),
                    ).fetchone()
                    # M007-M8: re-verify OK + UNKNOWN results against the
                    # CURRENT quality gate every run — an OK recorded under an
                    # older, laxer gate must not survive a now-failing history.
                    # INVALID is final and never rescored (idempotent).
                    if has and has["final_result_status"] == "INVALID":
                        continue
                    # UNKNOWN rows are re-verified: they may have been recorded
                    # under an older, stricter gate (e.g. quarter=NULL list
                    # stubs before the late-Q4 rule).  Games that are UNKNOWN
                    # BY DESIGN (half-time, <5 snaps) fail the re-check and
                    # stay UNKNOWN — idempotent.
                    rows = [dict(r) for r in conn.execute(
                        "SELECT * FROM snapshots WHERE game_id=? ORDER BY captured_at ASC",
                        (g["id"],),
                    ).fetchall()]
                    if not rows:
                        continue  # never captured — nothing to verify
                    qual, reason = _snapshot_history_quality(rows)
                    if qual == "INVALID":
                        stats["invalid"] += 1
                        conn.execute(
                            """INSERT OR IGNORE INTO game_quality
                               (source_game_id, classification, status, reason, checked_at)
                               VALUES (?, ?, 'INVALID', ?, ?)""",
                            (g["source_game_id"], g["classification"], reason, _utcnow()),
                        )
                        # record an INVALID result so it's never rescored and the
                        # dashboard can show VALID vs INVALID/EXCLUDED distinctly
                        conn.execute(
                            """INSERT INTO game_results (
                                source_game_id, classification, final_home, final_away,
                                final_total, result_at, final_result_status)
                            VALUES (?, ?, NULL, NULL, NULL, ?, 'INVALID')
                            ON CONFLICT(source_game_id) DO UPDATE SET
                                final_result_status = excluded.final_result_status,
                                result_at = excluded.result_at,
                                result_source = NULL""",
                            (g["source_game_id"], g["classification"], rows[-1]["captured_at"]),
                        )
                        continue
                    # Grade from the LAST FULLY-SCORED row (NO FINAL
                    # defect, 2026-09-22): the collector's final look at a
                    # game can be a degenerate SPA row — scores and period
                    # all NULL — because the source panel renders blanks
                    # before the row disappears.  Grading rows[-1] alone
                    # sent such games to UNKNOWN with NULL finals forever
                    # (12 of 57 ended games on 2026-09-21/22), and the
                    # dashboard honestly rendered NO FINAL.  A scored row
                    # IS the last authoritative state the game reported;
                    # trailing blank rows add nothing.  The verdict rules
                    # themselves are UNTOUCHED — a mid-quarter scored tail
                    # still stays UNKNOWN (never a guessed final) — and
                    # result_at points at the graded row, the verdict's
                    # exact input.
                    # RESULTS-PAGE AUTHORITY (directives 2026-09-23 §6,
                    # 2026-09-24).  "THE RESULTS PAGE IS AUTHORITATIVE": a
                    # row verified from the PokerBet results page
                    # (result_source='RESULTS_PAGE', status OK) is a
                    # VERIFIED final and is IMMUTABLE here — the
                    # snapshot-derived verdict rules cannot re-derive it,
                    # because the snapshots are the very reason the game
                    # needed reconciliation.  The pre-2026-09-24
                    # "unprotecting case" (a disagreeing endpoint lifted
                    # the protection, and the upsert below then NULLed the
                    # verified scores) is REMOVED: measured live, it
                    # destroyed 2,592 of 2,907 page-verified finals.  A
                    # disagreement is FLAGGED in result_conflicts instead,
                    # never written over.
                    _ext = conn.execute(
                        "SELECT result_source, final_result_status, "
                        "final_home, final_away, final_total "
                        "FROM game_results WHERE source_game_id=?",
                        (g["source_game_id"],)).fetchone()
                    if is_results_page_verdict(_ext):
                        if history_disagrees(rows, _ext["final_home"],
                                             _ext["final_away"]):
                            flag_conflict(
                                conn, g, history_endpoint_total(rows),
                                _ext["final_total"],
                                "captured history disagrees with the stored "
                                "RESULTS_PAGE verdict — verdict KEPT (the "
                                "results page is authoritative)",
                                flagged_at=_utcnow())
                            conn.commit()
                        stats["skipped_protected"] = (
                            stats.get("skipped_protected", 0) + 1)
                        continue
                    last = rows[-1] if rows else None
                    if not last:
                        continue
                    graded = last
                    if (graded.get("home_score") is None
                            or graded.get("away_score") is None):
                        for r in reversed(rows):
                            if (r.get("home_score") is not None
                                    and r.get("away_score") is not None):
                                graded = r
                                break
                    nsnaps = len(rows)
                    status, fh, fa = self._final_result(graded, nsnaps)
                    conn.execute(
                        """INSERT INTO game_results (
                            source_game_id, classification, final_home, final_away,
                            final_total, result_at, final_result_status)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(source_game_id) DO UPDATE SET
                            final_home = excluded.final_home,
                            final_away = excluded.final_away,
                            final_total = excluded.final_total,
                            result_at = excluded.result_at,
                            final_result_status = excluded.final_result_status,
                            -- provenance never lies: a re-derivation that
                            -- leaves the row non-OK clears the source
                            -- column instead of claiming a verified page
                            -- result the row no longer holds.
                            result_source = CASE
                                WHEN excluded.final_result_status = 'OK'
                                THEN game_results.result_source
                                ELSE NULL END""",
                        (
                            g["source_game_id"], g["classification"],
                            fh, fa, (fh + fa) if (fh is not None and fa is not None) else None,
                            graded["captured_at"], status,
                        ),
                    )
                    stats[status.lower()] += 1
                conn.commit()
            finally:
                conn.close()
        return stats

    @staticmethod
    def _final_result(last: dict, nsnaps: int) -> tuple[str, Optional[int], Optional[int]]:
        """(status, final_home, final_away) — OK only for reliably finished games."""
        fh = last.get("home_score")
        fa = last.get("away_score")
        period = (last.get("period_label") or "").lower()
        clock = (last.get("clock") or "").strip()
        quarter = last.get("quarter")
        # Stub-only games (list-level snapshots, no event-view) can't prove a result.
        if nsnaps < 5:
            return "UNKNOWN", None, None
        if fh is None or fa is None:
            return "UNKNOWN", None, None
        if _is_final_label(period):
            return "OK", int(fh), int(fa)
        # 4th-quarter ending.  List-row snapshots carry quarter=NULL (the
        # label is authoritative), so accept the label directly — but only
        # when the clock is within the final 2 game-minutes (or empty),
        # otherwise the game was lost mid-quarter and the score isn't final.
        p4 = period.startswith("4th") or (quarter is not None and quarter >= 4)
        if p4:
            q_min, full = duration_for(last.get("classification"))
            el = clock_minutes(4, clock, q_min) if clock else None
            if el is None:
                el = clock_minutes(quarter if quarter is not None else 4, clock, q_min)
            if clock in ("00:00", "0:00", "") or (
                    el is not None and el >= full - 2.0):
                return "OK", int(fh), int(fa)
            # Unparseable clock (mm > 12) = the panel's "21:00" sentinel for
            # a finished period.  A clean, monotonic history whose last row
            # is a "4th Quarter" label IS a verified finish — the score is
            # the game's endpoint.  (Mid-Q4 parseable clocks like 05:00 fail
            # the el >= 38 check above, so they stay UNKNOWN.)
            if el is None:
                return "OK", int(fh), int(fa)
        # Half-time / mid-game disappearance -> not a reliably finished game.
        return "UNKNOWN", None, None

    # ── Score predictions ──────────────────────────────────────────

    def score_all(self) -> dict[str, int]:
        """Compute error metrics for every unscored prediction of games
        with an OK final result.  Predictions whose source snapshot is at
        or after the result are rejected (never look-ahead).

        TERMINAL ELIGIBILITY (directive): a prediction taken at the game's
        terminal state (terminal=1, e.g. the final snapshot) is
        SETTLEMENT/AUDIT ONLY — it is never scored, so it contributes
        exactly 0 to accuracy / market-compare / any research statistic.
        The terminal row stays stored on predictions (and stays visible in
        the game-detail audit table) with its settlement outcome intact.

        HARD FREEZE: a no-op while prediction generation is frozen — no
        prediction_scores rows are created or re-written (O/U selections
        and accuracy scoring stay frozen with the prediction rows).
        """
        if _prediction_freeze_active():
            return {"scored": 0, "rejected": 0, "terminal_excluded": 0,
                    "frozen": True, "reason": FREEZE_REASON}
        stats = {"scored": 0, "rejected": 0, "terminal_excluded": 0}
        with self._lock:
            conn = self._connect()
            try:
                # per-game history completeness: fragment = < 15 snaps OR the
                # game wasn't captured from its 1st quarter OR its tracking
                # history fails the current quality gate (INVALID).  Fragments
                # are scored for diagnostics but EXCLUDED from headline metrics.
                comp = {}
                for r in conn.execute(
                        f"""SELECT g.source_game_id,
                                  (SELECT COUNT(*) FROM snapshots s
                                   WHERE s.game_id = g.id) AS n,
                                  {_STARTS_Q1_SQL} AS starts_q1,
                                  EXISTS (SELECT 1 FROM game_quality q
                                          WHERE q.source_game_id = g.source_game_id
                                            AND q.status = 'INVALID') AS bad_quality
                           FROM games g"""):
                    comp[r["source_game_id"]] = (r["n"], r["starts_q1"], r["bad_quality"])
                rows = conn.execute(
                    """SELECT p.id AS pid, p.source_game_id, p.classification,
                              p.model_version, p.projected_home, p.projected_away,
                              p.projected_total, p.market_total, p.source_snapshot_at,
                              COALESCE(p.terminal,
                                       CASE WHEN COALESCE(p.progress, 0) >= 1.0
                                            THEN 1 ELSE 0 END) AS p_terminal,
                              r.final_home, r.final_away, r.final_total, r.result_at
                       FROM predictions p
                       JOIN game_results r ON r.source_game_id = p.source_game_id
                       WHERE r.final_result_status = 'OK' AND p.valid = 1"""
                ).fetchall()
                n_scored = 0
                for r in rows:
                    # Batch-commit: score_all re-upserts the full OK-game
                    # prediction history (~24k rows) every run.  Per-row
                    # commits would add thousands of WAL fsyncs; committing
                    # every 100 rows bounds the write-lock window to ~100
                    # single-statement upserts (tens of ms) — far under the
                    # collector's 90s busy_timeout, with negligible overhead.
                    if n_scored and n_scored % 100 == 0:
                        conn.commit()
                    if r["p_terminal"]:
                        # TERMINAL = settlement/audit only: never enters
                        # predictive validation (accuracy/O-U/etc.).
                        stats["terminal_excluded"] += 1
                        continue
                    if r["source_snapshot_at"] >= r["result_at"]:
                        stats["rejected"] += 1
                        continue
                    n, starts_q1, bad_quality = comp.get(r["source_game_id"], (0, 0, 1))
                    fragment = 0 if (n >= 15 and starts_q1 and not bad_quality) else 1
                    conn.execute(
                        """INSERT INTO prediction_scores (
                            prediction_id, source_game_id, classification, model_version,
                            home_error, away_error, total_error,
                            abs_home_error, abs_away_error, abs_total_error, total_pct_error,
                            model_total, market_total, actual_total,
                            market_error, model_beat_market,
                            ou_prediction, ou_result, ou_correct, scored_at, fragment,
                            terminal, predictive_eligible, exclusion_reason)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                                0, 1, NULL)
                        ON CONFLICT(prediction_id) DO UPDATE SET
                            fragment = excluded.fragment""",
                        self._score_row(r) + (fragment,),
                    )
                    stats["scored"] += 1
                    n_scored += 1
                conn.commit()
            finally:
                conn.close()
        return stats

    @staticmethod
    def _score_row(r) -> tuple:
        fh, fa, ft = r["final_home"], r["final_away"], r["final_total"]
        ph, pa, pt = r["projected_home"], r["projected_away"], r["projected_total"]
        mkt = r["market_total"]
        he = round(ph - fh, 2)
        ae = round(pa - fa, 2)
        te = round(pt - ft, 2)
        ahe, aae = abs(he), abs(ae)
        ate = abs(te)
        pct = round(ate / ft * 100, 2) if ft else None
        market_error = round(mkt - ft, 2) if mkt is not None else None
        beat = (1 if ate < abs(market_error) else 0) if market_error is not None else None
        ou_pred = (1 if pt > mkt else -1 if pt < mkt else 0) if mkt is not None else None
        ou_res = (1 if ft > mkt else -1 if ft < mkt else 0) if mkt is not None else None
        ou_correct = (1 if ou_pred == ou_res and ou_pred != 0 else 0) if mkt is not None else None
        return (
            r["pid"], r["source_game_id"], r["classification"], r["model_version"],
            he, ae, te, ahe, aae, ate, pct,
            pt, mkt, ft, market_error, beat,
            ou_pred, ou_res, ou_correct, _utcnow(),
        )

    # ── Historical market-outcome records ──────────────────────────

    def record_market_history(self) -> dict[str, int]:
        """Persist one market_history row per CLEAN completed game (OK +
        non-fragment): OLVC/CLV preserved separately, unrounded edges,
        outcome vs both lines, line movement, and local hour/day/date in
        the configured analytics timezone.  Idempotent upsert — re-runs
        never duplicate.  Fragments/INVALID games never enter the table
        (they would poison the historical base)."""
        stats = {"recorded": 0, "skipped_fragment": 0, "skipped_settled": 0}
        with self._lock:
            conn = self._connect()
            try:
                settled = self._gate_market(conn)
                comp = {}
                for r in conn.execute(
                        f"""SELECT g.source_game_id,
                                  (SELECT COUNT(*) FROM snapshots s
                                   WHERE s.game_id = g.id) AS n,
                                  {_STARTS_Q1_SQL} AS starts_q1
                           FROM games g"""):
                    comp[r["source_game_id"]] = (r["n"], r["starts_q1"])
                tz_name = analytics_tz()
                try:
                    tz = ZoneInfo(tz_name)
                except Exception:
                    tz = timezone.utc
                rows = conn.execute(
                    """SELECT r.source_game_id, r.classification, r.final_home,
                              r.final_away, r.final_total,
                              g.competition, g.home_team, g.away_team
                       FROM game_results r
                       JOIN games g ON g.source_game_id = r.source_game_id
                       WHERE r.final_result_status = 'OK'"""
                ).fetchall()
                for r in rows:
                    # Per-game commit: release the write lock after each
                    # market_history upsert (see record_predictions).
                    conn.commit()
                    if r["source_game_id"] in settled:
                        stats["skipped_settled"] += 1
                        continue
                    n, starts_q1 = comp.get(r["source_game_id"], (0, 0))
                    if not (n >= 15 and starts_q1):
                        stats["skipped_fragment"] += 1
                        continue
                    snaps = [dict(r) for r in conn.execute(
                        """SELECT captured_at, total_line, spread
                           FROM snapshots WHERE source_game_id = ?
                           ORDER BY captured_at""",
                        (r["source_game_id"],),
                    ).fetchall()]
                    if not snaps:
                        continue
                    # OLV/CLV via the SAME authoritative primitives as the
                    # checkpoint layer (_first/_last_verified_line): first
                    # snapshot-carried line, else the earliest/latest WS
                    # MatchTotal observation (snapshots in this population
                    # carry no total_line — the WS feed is the line source).
                    olvc = _first_verified_line(conn, r["source_game_id"], snaps)
                    clv = _last_verified_line(conn, r["source_game_id"], snaps)
                    spreads = [s["spread"] for s in snaps
                               if s["spread"] is not None]
                    osp = spreads[0] if spreads else None
                    csp = spreads[-1] if spreads else None
                    ft = r["final_total"]
                    move = None if olvc is None or clv is None \
                        else round(clv - olvc, 2)
                    mv = None
                    if move is not None:
                        mv = ("UP" if move > 0 else "DOWN" if move < 0
                              else "UNCHANGED")
                    started = snaps[0]["captured_at"]
                    local = datetime.fromisoformat(
                        started.replace("Z", "+00:00")).astimezone(tz)
                    dur = None
                    try:
                        d0 = datetime.fromisoformat(
                            started.replace("Z", "+00:00"))
                        d1 = datetime.fromisoformat(
                            snaps[-1]["captured_at"].replace("Z", "+00:00"))
                        dur = round((d1 - d0).total_seconds() / 60.0, 1)
                    except Exception:
                        pass
                    versions = [v[0] for v in conn.execute(
                        "SELECT DISTINCT model_version FROM predictions "
                        "WHERE source_game_id = ?", (r["source_game_id"],))]
                    conn.execute(
                        """INSERT INTO market_history (
                            source_game_id, classification, competition,
                            home_team, away_team, started_at, analytics_tz,
                            started_hour, started_dow, started_date,
                            duration_min, opening_total, closing_total,
                            opening_spread, closing_spread, total_line_move,
                            spread_line_move, market_move, final_home,
                            final_away, final_total, outcome_olvc,
                            outcome_clv, opening_total_edge,
                            closing_total_edge, model_versions, recorded_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(source_game_id) DO UPDATE SET
                            classification = excluded.classification,
                            opening_total = excluded.opening_total,
                            closing_total = excluded.closing_total,
                            opening_spread = excluded.opening_spread,
                            closing_spread = excluded.closing_spread,
                            total_line_move = excluded.total_line_move,
                            spread_line_move = excluded.spread_line_move,
                            market_move = excluded.market_move,
                            final_home = excluded.final_home,
                            final_away = excluded.final_away,
                            final_total = excluded.final_total,
                            outcome_olvc = excluded.outcome_olvc,
                            outcome_clv = excluded.outcome_clv,
                            opening_total_edge = excluded.opening_total_edge,
                            closing_total_edge = excluded.closing_total_edge,
                            model_versions = excluded.model_versions,
                            recorded_at = excluded.recorded_at""",
                        (
                            r["source_game_id"], r["classification"],
                            r["competition"], r["home_team"], r["away_team"],
                            started, tz_name, local.hour, local.weekday(),
                            local.strftime("%Y-%m-%d"), dur,
                            olvc, clv, osp, csp, move,
                            None if osp is None or csp is None
                            else round(csp - osp, 2), mv,
                            r["final_home"], r["final_away"], ft,
                            _outcome_vs_line(ft, olvc),
                            _outcome_vs_line(ft, clv),
                            _edge_vs_line(ft, olvc),
                            _edge_vs_line(ft, clv),
                            ",".join(versions) or None,
                            _utcnow(),
                        ),
                    )
                    stats["recorded"] += 1
                conn.commit()
            finally:
                conn.close()
        return stats

    # ── Immutable per-checkpoint Market-vs-Fair history (M009) ─────

    def record_checkpoint_market(self) -> dict[str, int]:
        """Record the immutable Market-vs-Fair history for clean completed
        games — ONE row per (game, checkpoint 10..100%), M009 section 1.

        Every row freezes what was actually available at that point in
        the game: opening line (OLV), the market line observed at-or-
        before the checkpoint, the BLM fair value computed from snapshots
        up to that checkpoint, and (once known) closing line and actual
        final total.  market_vs_fair = live - fair is SIGNED and retained;
        negative disparity is as valuable as positive (OVER vs UNDER).

        IMMUTABLE: INSERT OR IGNORE + UNIQUE(source_game_id,
        checkpoint_pct) — a row written once is never rebased, never
        rewritten by a later model build or later market observation
        (the M009 section 3 rule; unlike predictions, which are
        current-code-wins).

        Eligibility mirrors the historical base: OK result, >= 15
        snapshots, captured from Q1, not quality-INVALID.  Fragments and
        contaminated games never enter (they would poison the edge
        statistics).
        """
        stats = {"checked": 0, "recorded": 0, "skipped_ineligible": 0,
                 "skipped_settled": 0}
        with self._lock:
            conn = self._connect()
            try:
                _ensure_cm_columns(conn)
                settled = self._gate_checkpoints(conn)
                games = conn.execute(
                    f"""SELECT g.id, g.source_game_id, g.classification,
                               (SELECT COUNT(*) FROM snapshots s
                                WHERE s.game_id = g.id) AS n,
                               {_STARTS_Q1_SQL} AS starts_q1,
                               EXISTS (SELECT 1 FROM game_quality q
                                       WHERE q.source_game_id = g.source_game_id
                                         AND q.status = 'INVALID') AS bad_quality,
                               r.final_total
                        FROM games g
                        JOIN game_results r ON r.source_game_id = g.source_game_id
                        WHERE r.final_result_status = 'OK'"""
                ).fetchall()
                for g in games:
                    # Per-game commit: release the write lock after each
                    # game's checkpoint_market rows (see record_predictions).
                    conn.commit()
                    if g["source_game_id"] in settled:
                        stats["skipped_settled"] += 1
                        continue
                    stats["checked"] += 1
                    if not (g["n"] >= 15 and g["starts_q1"] and not g["bad_quality"]):
                        stats["skipped_ineligible"] += 1
                        continue
                    rows = [dict(r) for r in conn.execute(
                        "SELECT * FROM snapshots WHERE game_id=? "
                        "ORDER BY captured_at ASC", (g["id"],)).fetchall()]
                    if not rows:
                        stats["skipped_ineligible"] += 1
                        continue
                    olv = _first_verified_line(conn, g["source_game_id"], rows)
                    clv = _last_verified_line(conn, g["source_game_id"], rows)
                    stats["recorded"] += self._record_checkpoint_rows(
                        conn, g, rows, olv, clv)
                conn.commit()
            finally:
                conn.close()
        return stats

    def _record_checkpoint_rows(self, conn, g, rows: list[dict],
                                olv: Optional[float], clv: Optional[float]) -> int:
        """Record all checkpoints for one game: pct10..pct90 (closest
        snapshot within ±5pp, same selection as the fixed checkpoints)
        plus the pct100 checkpoint (the game's final snapshot)."""
        n = 0
        actual = g["final_total"]
        for pct in FIXED_CHECKPOINT_PCTS:
            target = pct / 100.0
            best: Optional[tuple[float, int]] = None
            for i, r in enumerate(rows):
                prog = _progress_of(r)
                if prog is None:
                    continue
                d = abs(prog - target)
                if best is None or d < best[0]:
                    best = (d, i)
            if best is None:
                continue
            if round(best[0] * 100.0, 2) > MAX_DISTANCE_PCT:
                continue
            n += self._write_checkpoint_row(conn, g, rows, best[1], pct,
                                            olv, clv, actual)
        n += self._write_checkpoint_row(conn, g, rows, len(rows) - 1, 100,
                                        olv, clv, actual)
        return n

    def _write_checkpoint_row(self, conn, g, rows: list[dict], idx: int,
                              pct: int, olv: Optional[float],
                              clv: Optional[float], actual: Optional[int]) -> int:
        """Compute and freeze ONE checkpoint row (insert-once semantics).

        Terminal eligibility (directive): the row is TERMINAL when the
        checkpoint observation represents the end of the game — decided
        ONLY from the snapshot's authoritative game-time evidence
        (finished label, full classification duration, progress 1.0, Q4
        period-over sentinels, ended state with no contradicting
        game-time field).  The pct100 checkpoint BUCKET is a grouping
        label only: it names the game's final captured snapshot but can
        never determine terminal status — a 39.25/40.00 (98.1%) final
        snapshot is NON-TERMINAL.  Terminal rows stay STORED
        (settlement/audit) with predictive_eligible=0 + exclusion_reason;
        they are excluded from every research aggregation by the readers.
        """
        r = rows[idx]
        live, market_ts = _frozen_market_obs(conn, g["source_game_id"], rows, idx)
        proj = project(rows[: idx + 1], live)
        fair = proj["expected_total"]
        if fair is None:
            return 0
        # ── terminal eligibility state (authoritative predicate) ────
        # Per-SNAPSHOT game-time evidence ONLY, for every checkpoint
        # including pct100 (directive: a checkpoint bucket/rounding
        # operation can NEVER determine terminal status).  The pct100
        # bucket names the game's final captured snapshot, but that
        # snapshot's own elapsed/total decides: 39.25/40.00 (98.1%) is
        # NON-TERMINAL; 40.00/40.00 (100.0%), a finished label, a Q4
        # period-over sentinel, or an ended state with no contradicting
        # game-time evidence is TERMINAL.
        terminal, pelig, reason = eligibility_state(
            classification=g["classification"],
            elapsed_minutes=proj["elapsed_minutes"],
            progress=proj["progress"],
            quarter=r.get("quarter"),
            clock=r.get("clock"),
            period_label=r.get("period_label"),
            game_status=r.get("game_status"),
        )
        mvf = round(live - fair, 2) if live is not None else None
        # M009-M4: momentum state at the checkpoint — computed from the
        # snapshots AT-OR-BEFORE it (no look-ahead), sharing the API's
        # single signal definition.
        prefix = rows[: idx + 1]
        mom = _momentum(prefix)
        mom_state = {"up": "RISING", "down": "FALLING", "flat": "FLAT"}.get(
            mom["direction"], "FLAT")
        fm = _detect_signals(prefix)["false_momentum"]
        cur = conn.execute(
            """INSERT OR IGNORE INTO checkpoint_market (
                source_game_id, classification, checkpoint_pct,
                checkpoint_timestamp, quarter, progress, elapsed_minutes,
                opening_line, live_market_line, market_timestamp, blm_fair_value,
                closing_line,
                actual_final_total, market_vs_fair, signal,
                blm_vs_olv, blm_vs_clv, olv_to_clv, market_move_toward_blm,
                outcome, momentum_state, momentum_strength, false_momentum,
                false_momentum_confidence,
                terminal, predictive_eligible, exclusion_reason,
                model_version, recorded_at, frozen)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)""",
            (
                g["source_game_id"], g["classification"], pct,
                r["captured_at"], r.get("quarter"), proj["progress"],
                proj["elapsed_minutes"],
                olv, live, market_ts, fair, clv, actual, mvf,
                _market_vs_fair_signal(live, fair),
                round(fair - olv, 2) if fair is not None and olv is not None else None,
                round(fair - clv, 2) if fair is not None and clv is not None else None,
                round(clv - olv, 2) if clv is not None and olv is not None else None,
                _market_move_toward_blm(olv, clv, fair),
                _checkpoint_outcome(fair, live, actual),
                mom_state, mom["strength"],
                1 if fm["active"] else 0, fm["confidence"],
                1 if terminal else 0, 1 if pelig else 0, reason,
                MODEL_VERSION, _utcnow(),
            ),
        )
        return cur.rowcount if cur.rowcount == 1 else 0

    # ── Run all phases ─────────────────────────────────────────────

    def run(self, *, incremental: Optional[bool] = None) -> dict[str, Any]:
        """One full accounting pass.

        ``incremental`` selects the gate policy for THIS pass:
          None (default)  use the gate when the revision interlock allows
          True            same as None (the interlock always wins)
          False           FORCE a full sweep — every game re-derived

        The gate only ever skips games whose stored rows are provably a
        no-op to re-derive (see _gate_results / _gate_market /
        _gate_checkpoints).  The revision is stamped only after every
        stage returns, so an interrupted or failed pass leaves the next
        pass FULL.
        """
        frozen = _prediction_freeze_active()
        prev_force = self._force_full
        self._force_full = (incremental is False)
        try:
            probe = self._connect()
            try:
                gated = self._gate_active(probe)
            finally:
                probe.close()
            rec = self.record_predictions()
            fx = self.record_fixed_checkpoints()
            res = self.capture_results()
            sco = self.score_all()
            mkt = self.record_market_history()
            cm = self.record_checkpoint_market()
            self._store_revision()
        finally:
            self._force_full = prev_force
        return {"recorded": rec, "fixed": fx, "results": res,
                "scored": sco, "market": mkt, "checkpoint_market": cm,
                "incremental": gated,
                "revision": SCORECARD_LOGIC_REVISION,
                "prediction_freeze": frozen,
                "prediction_freeze_reason": FREEZE_REASON if frozen else None}

    # ── Read API (used by /api/v4/scorecard) ───────────────────────

    def summary(self) -> dict[str, Any]:
        conn = self._connect()
        try:
            out = _summary_sql(conn)
            out["eligible_games"] = self._eligible_games_sql(conn)
            return out
        finally:
            conn.close()

    def fixed_checkpoints(self) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            return _fixed_checkpoints_sql(conn)
        finally:
            conn.close()

    def by_progress(self) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            return _by_progress_sql(conn)
        finally:
            conn.close()

    def market_compare(self) -> dict[str, Any]:
        conn = self._connect()
        try:
            return _market_compare_sql(conn)
        finally:
            conn.close()

    def market_vs_fair(self) -> dict[str, Any]:
        """M009-M2 (REFINED): the PRIMARY scorecard section — MARKET VS
        FAIR aggregation over the immutable checkpoint_market rows."""
        conn = self._connect()
        try:
            return _market_vs_fair_sql(conn)
        finally:
            conn.close()

    def recent(self, limit: int = 25) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""SELECT s.source_game_id, s.classification, s.model_version,
                          s.model_total, s.market_total, s.actual_total,
                          s.total_error, s.abs_total_error, s.ou_prediction,
                          s.ou_result, s.ou_correct, s.scored_at, s.fragment,
                          g.home_team, g.away_team,
                          p.checkpoint, p.checkpoint_percent, p.distance_pct,
                          p.progress, p.source_snapshot_at
                   FROM prediction_scores s
                   JOIN predictions p ON p.id = s.prediction_id
                   JOIN games g ON g.source_game_id = s.source_game_id
                   WHERE g.first_seen_at >= '{CLEAN_DATA_EPOCH}'
                   ORDER BY s.scored_at DESC LIMIT ?""",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def eligible_games(self, limit: int = 200) -> list[dict[str, Any]]:
        """M007-M8 auditability: per-game eligibility trace.

        For every completed-or-flagged game:
          game_id -> quality status -> result status -> final score ->
          eligible/ineligible -> predictions used (headline) -> contribution.
        """
        conn = self._connect()
        try:
            return self._eligible_games_sql(conn, limit)
        finally:
            conn.close()

    @staticmethod
    def _eligible_games_sql(conn, limit: int = 200) -> list[dict[str, Any]]:
        rows = conn.execute(
            f"""SELECT g.source_game_id, g.home_team, g.away_team,
                      COALESCE(q.status, '-') AS quality_status,
                      r.final_result_status AS result_status,
                      r.final_home, r.final_away, r.final_total,
                      (SELECT COUNT(*) FROM snapshots s
                       WHERE s.game_id = g.id) AS snapshots,
                      (SELECT COUNT(*) FROM prediction_scores s
                       WHERE s.source_game_id = g.source_game_id) AS scored_predictions,
                      (SELECT COUNT(*) FROM prediction_scores s
                       WHERE s.source_game_id = g.source_game_id AND s.fragment = 0) AS predictions_used,
                      (SELECT ROUND(AVG(abs_total_error), 2) FROM prediction_scores s
                       WHERE s.source_game_id = g.source_game_id AND s.fragment = 0) AS contribution_mae,
                      CASE WHEN r.final_result_status = 'OK'
                            AND NOT EXISTS (SELECT 1 FROM game_quality q2
                                            WHERE q2.source_game_id = g.source_game_id
                                              AND q2.status = 'INVALID')
                      THEN 1 ELSE 0 END AS eligible
               FROM games g
               LEFT JOIN game_results r ON r.source_game_id = g.source_game_id
               LEFT JOIN game_quality q ON q.source_game_id = g.source_game_id
               WHERE (r.source_game_id IS NOT NULL OR q.source_game_id IS NOT NULL)
                 AND g.first_seen_at >= '{CLEAN_DATA_EPOCH}'
               ORDER BY g.source_game_id DESC LIMIT ?""",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


# ── SQL aggregations (shared by Scorecard + /api/v4/scorecard) ─────

def _per_version_metrics(conn, where: str = "1=1", params: tuple = ()) -> dict:
    rows = conn.execute(
        f"""SELECT model_version, COUNT(*) n, COUNT(DISTINCT source_game_id) games,
                   AVG(abs_total_error) mae, AVG(total_error) bias,
                   AVG(total_pct_error) mape
            FROM prediction_scores WHERE {where} GROUP BY model_version""",
        params,
    ).fetchall()
    out = {}
    for r in rows:
        errs = [x["abs_total_error"] for x in conn.execute(
            f"SELECT abs_total_error FROM prediction_scores WHERE model_version=? AND {where}",
            (r["model_version"],) + params,
        ).fetchall()]
        # RMSE = sqrt(mean(err^2)) — the true root-mean-square error.
        # NOTE: NOT pstdev (std dev ignores the mean/bias component and can
        # come out below MAE, which is mathematically impossible for RMSE).
        rmse = None
        if errs:
            rmse = round((sum(e * e for e in errs) / len(errs)) ** 0.5, 2)
        out[r["model_version"]] = {
            "model_version": r["model_version"],
            "predictions": r["n"],
            "games": r["games"],
            "mae": round(r["mae"], 2) if r["mae"] is not None else None,
            "rmse": rmse,
            "bias": round(r["bias"], 2) if r["bias"] is not None else None,
            "median_abs_error": round(statistics.median(errs), 2) if errs else None,
            "mape": round(r["mape"], 2) if r["mape"] is not None else None,
        }
    return out


def _market_history_sql(conn) -> list[dict]:
    """M008-SCORE-M1: per-game OLV/CLV record (distinct fields; missing
    values stay NULL — never substituted).  Used by OLV/CLV accounting."""
    rows = conn.execute(
        """SELECT source_game_id, classification,
                  started_at,
                  opening_total,
                  closing_total,
                  final_home, final_away, final_total,
                  outcome_olvc, outcome_clv,
                  opening_total_edge, closing_total_edge
           FROM market_history
           ORDER BY source_game_id"""
    ).fetchall()
    return [dict(r) for r in rows]


def _local_hour(iso: Optional[str]) -> Optional[int]:
    """Hour of day (analytics tz) for a stored ISO timestamp — used for
    time-of-day segmentation (M009-M4)."""
    dt = _parse_ts(iso)
    if dt is None:
        return None
    return dt.astimezone(ZoneInfo(analytics_tz())).hour


# Configurable time bands for time-of-day segmentation (M009-M4): the
# default is a hypothesis-neutral 6-hour split; conclusions about which
# hours are Over/Under are MEASURED from data, never hard-coded.
TOD_BANDS_DEF = os.environ.get("BLM_TOD_BANDS", "0-6,6-12,12-18,18-24")


def _tod_bands() -> list[tuple[int, int, str]]:
    out = []
    for seg in TOD_BANDS_DEF.split(","):
        lo, hi = (int(x) for x in seg.split("-"))
        out.append((lo, hi, seg))
    return out


# M009 contamination integrity: headline readers of checkpoint_market
# must apply the SAME eligibility rule as the writer
# (record_checkpoint_market).  A game re-verified INVALID (game_quality)
# or whose result is no longer OK (game_results) is EXCLUDED from
# headline analytics while its historical rows stay intact for audit —
# logical exclusion, never row destruction.  Freshness classification
# (LIVE/STALE/MISSING) is untouched: game quality is a separate
# dimension from market-observation freshness.
_CM_ELIGIBLE_SQL = """JOIN game_results r ON r.source_game_id = cm.source_game_id
WHERE r.final_result_status = 'OK'
  AND NOT EXISTS (SELECT 1 FROM game_quality q
                  WHERE q.source_game_id = cm.source_game_id
                    AND q.status = 'INVALID')"""

# Clean-data boundary: headline analytics use the CLEAN partition only
# (games started at/after the clean epoch).  The LEGACY variant is the
# audit path (explicit quality=legacy request), never a default.
_CM_ELIGIBLE_SQL_CLEAN = _CM_ELIGIBLE_SQL + \
    f" AND g.first_seen_at >= '{CLEAN_DATA_EPOCH}'"
_CM_ELIGIBLE_SQL_LEGACY = _CM_ELIGIBLE_SQL + \
    f" AND g.first_seen_at < '{CLEAN_DATA_EPOCH}'"


def _market_vs_fair_sql(conn) -> dict[str, Any]:
    """M009-M2 (REFINED) — MARKET VS FAIR: the PRIMARY scorecard section.

    Aggregates the immutable checkpoint_market rows (clean completed
    games only, by table construction) per checkpoint 10..100%.

    Per checkpoint:
      n, avg_market, avg_fair, avg_mf (SIGNED mean of market-fair),
      median_mf (signed), abs_mf (mean |M-F|), over/under/push value
      counts + pct (of market-bearing rows), over_win/over_loss/
      under_win/under_loss/push_outcome, position_win_rate (pushes
      excluded from the denominator), avg_olv_to_clv, move_toward/
      move_away/move_unchanged.

    Game-level scorecard (games[]): per game — id, teams, OLV, CLV,
    final total, outcome vs OLV and vs CLV, and the progressive
    table rows[] (checkpoint_pct, market, fair, mf, signal, actual,
    outcome).

    Honest N: a row with NULL market is excluded from every
    market-linked stat (n, avg_market, avg_mf, signals, outcomes,
    movement) but still counts toward avg_fair.  Never fabricated.
    """
    has = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='checkpoint_market'"
    ).fetchone()
    if not has:
        return {"checkpoints": [], "games": []}
    _ensure_cm_columns(conn)
    rows = [dict(r) for r in conn.execute(
        f"""SELECT cm.*, g.home_team, g.away_team, g.first_seen_at,
                   (SELECT MIN(s.captured_at) FROM snapshots s
                    WHERE s.game_id = g.id) AS game_start
            FROM checkpoint_market cm
            JOIN games g ON g.source_game_id = cm.source_game_id
            {_CM_ELIGIBLE_SQL_CLEAN}
            ORDER BY cm.source_game_id, cm.checkpoint_pct""")]
    # NOTE: no early return on an empty `rows` — when the table has rows
    # but NONE are eligible (logical exclusion), the per-checkpoint
    # skeleton (10..100%) must still be returned with honest N=0 rather
    # than vanish.  The missing-table case is handled by `has` above.

    # ── terminal-eligibility partition (directive) ─────────────────
    # research = non-terminal rows only; audit/display = all eligible
    # rows (terminal rows keep their settlement outcome in games[]).
    research_rows = [r for r in rows if int(r.get("terminal") or 0) == 0]

    def _round2(x):
        return round(x, 2) if x is not None else None

    # ── per-checkpoint aggregation ────────────────────────────────
    # TERMINAL EXCLUSION (directive): the research aggregates below are
    # computed ONLY over non-terminal rows — terminal rows are absent
    # from every numerator AND denominator (accuracy, win rates,
    # signal/OUTCOME counts, freshness/reliability bins).  They remain
    # visible in games[] (settlement/audit display) with their explicit
    # exclusion state.
    checkpoints: list[dict[str, Any]] = []
    for pct in range(10, 101, 10):
        all_crows = [r for r in rows if r["checkpoint_pct"] == pct]
        # research population: non-terminal rows only (TERMINAL =
        # SETTLEMENT/AUDIT ONLY — absent from every numerator AND
        # denominator; they remain visible in games[] with their
        # settlement outcome + exclusion state)
        crows = [r for r in all_crows
                 if int(r.get("terminal") or 0) == 0]
        n_terminal = len(all_crows) - len(crows)
        mrows = [r for r in crows if r["live_market_line"] is not None]
        n = len(mrows)
        mfs = [r["market_vs_fair"] for r in mrows]
        sigs = [r["signal"] for r in mrows if r["signal"] is not None]
        outs = [r["outcome"] for r in mrows if r["outcome"] is not None]
        owin = outs.count("OVER_WIN")
        oloss = outs.count("OVER_LOSS")
        uwin = outs.count("UNDER_WIN")
        uloss = outs.count("UNDER_LOSS")
        push = outs.count("PUSH")       # genuine market push only (actual==line)
        no_edge = outs.count("NO_EDGE")  # position no-bet (fair==line)
        pos_denom = owin + oloss + uwin + uloss
        moves = [r["market_move_toward_blm"] for r in mrows
                 if r["market_move_toward_blm"] is not None]
        olvclv = [r["olv_to_clv"] for r in crows if r["olv_to_clv"] is not None]
        statuses = [_market_status(r.get("market_timestamp"),
                                   r.get("checkpoint_timestamp")) for r in crows]
        ages = [a for a in (_market_age_seconds(r.get("market_timestamp"),
                                                r.get("checkpoint_timestamp"))
                            for r in crows) if a is not None]
        n_live = statuses.count("LIVE")
        n_stale = statuses.count("STALE")
        checkpoints.append({
            "checkpoint_pct": pct,
            "n": n,
            "n_fair": len(crows),
            "n_terminal": n_terminal,            # excluded (audit-only rows)
            "predictive_eligible": len(crows),
            "n_live": n_live,                    # M009-M3: freshness split
            "n_stale": n_stale,
            "n_missing": len(crows) - n_live - n_stale,
            "avg_market_age": _round2(sum(ages) / len(ages)) if ages else None,
            "live_under_win": sum(1 for r in mrows
                                  if _market_status(r.get("market_timestamp"),
                                                    r.get("checkpoint_timestamp")) == "LIVE"
                                  and r["outcome"] == "UNDER_WIN"),
            "live_under_loss": sum(1 for r in mrows
                                   if _market_status(r.get("market_timestamp"),
                                                     r.get("checkpoint_timestamp")) == "LIVE"
                                   and r["outcome"] == "UNDER_LOSS"),
            "live_over_win": sum(1 for r in mrows
                                 if _market_status(r.get("market_timestamp"),
                                                   r.get("checkpoint_timestamp")) == "LIVE"
                                 and r["outcome"] == "OVER_WIN"),
            "live_over_loss": sum(1 for r in mrows
                                  if _market_status(r.get("market_timestamp"),
                                                    r.get("checkpoint_timestamp")) == "LIVE"
                                  and r["outcome"] == "OVER_LOSS"),
            "stale_under_win": sum(1 for r in mrows
                                   if _market_status(r.get("market_timestamp"),
                                                     r.get("checkpoint_timestamp")) == "STALE"
                                   and r["outcome"] == "UNDER_WIN"),
            "stale_under_loss": sum(1 for r in mrows
                                    if _market_status(r.get("market_timestamp"),
                                                      r.get("checkpoint_timestamp")) == "STALE"
                                    and r["outcome"] == "UNDER_LOSS"),
            "avg_market": _round2(sum(r["live_market_line"] for r in mrows) / n)
                          if n else None,
            "avg_fair": _round2(sum(r["blm_fair_value"] for r in crows) / len(crows))
                        if crows else None,
            "avg_mf": _round2(sum(mfs) / n) if n else None,     # SIGNED
            "median_mf": _round2(statistics.median(mfs)) if mfs else None,
            "abs_mf": _round2(sum(abs(m) for m in mfs) / n) if n else None,
            "over_value_n": sigs.count("OVER_VALUE"),
            "under_value_n": sigs.count("UNDER_VALUE"),
            "signal_no_edge": sigs.count("NO_EDGE"),   # market==fair (never PUSH)
            "over_value_pct": _round2(sigs.count("OVER_VALUE") / len(sigs))
                              if sigs else None,
            "under_value_pct": _round2(sigs.count("UNDER_VALUE") / len(sigs))
                               if sigs else None,
            "signal_no_edge_pct": _round2(sigs.count("NO_EDGE") / len(sigs))
                                  if sigs else None,
            "over_win": owin,
            "over_loss": oloss,
            "under_win": uwin,
            "under_loss": uloss,
            "push_outcome": push,
            "no_edge": no_edge,
            "position_win_rate": _round2((owin + uwin) / pos_denom)
                                 if pos_denom else None,
            "avg_olv_to_clv": _round2(sum(olvclv) / len(olvclv)) if olvclv else None,
            "move_toward": moves.count("TOWARD"),
            "move_away": moves.count("AWAY"),
            "move_unchanged": moves.count("UNCHANGED"),
        })

    # ── game-level scorecard ───────────────────────────────────────
    games: dict[str, dict[str, Any]] = {}
    for r in rows:
        g = games.setdefault(r["source_game_id"], {
            "source_game_id": r["source_game_id"],
            "classification": r["classification"],
            "home_team": r["home_team"],
            "away_team": r["away_team"],
            "olv": None, "clv": None, "final_total": None,
            "outcome_olv": None, "outcome_clv": None,
            "rows": [],
        })
        if r["opening_line"] is not None:
            g["olv"] = r["opening_line"]
        if r["closing_line"] is not None:
            g["clv"] = r["closing_line"]
        if r["actual_final_total"] is not None:
            g["final_total"] = r["actual_final_total"]
        g["rows"].append({
            "checkpoint_pct": r["checkpoint_pct"],
            "market": r["live_market_line"],
            "fair": r["blm_fair_value"],
            "mf": r["market_vs_fair"],
            "signal": r["signal"],
            "actual": r["actual_final_total"],
            "outcome": r["outcome"],
            # recorded game-state basis (NULL for pre-fix rows — never
            # backfilled); the reader recomputes live state separately
            "progress": r["progress"],
            "elapsed_minutes": r["elapsed_minutes"],
            # Terminal eligibility state (directive section 3): a terminal
            # row keeps its settlement outcome (e.g. U WIN) while carrying
            # PREDICTIVE VALIDATION: EXCLUDED / REASON: TERMINAL CHECKPOINT.
            "terminal": 1 if int(r.get("terminal") or 0) else 0,
            "predictive_eligible": 0 if int(r.get("terminal") or 0) else 1,
            "exclusion_reason": (TERMINAL_EXCLUSION_REASON
                                 if int(r.get("terminal") or 0) else None),
        })
    for g in games.values():
        g["outcome_olv"] = _outcome_vs_line(g["final_total"], g["olv"])
        g["outcome_clv"] = _outcome_vs_line(g["final_total"], g["clv"])

    # ── market freshness x outcome (M009-M3, directive section 10) ──
    buckets = ["0-10s", "10-30s", "30-60s", "60-120s", "120-300s", "300s+"]
    fresh: dict[str, dict[str, Any]] = {
        b: {"bucket": b, "n": 0, "n_live": 0, "n_stale": 0,
            "under_win": 0, "over_win": 0, "avg_abs_mf": [], "avg_age": []}
        for b in buckets}
    for r in research_rows:   # terminal rows excluded (reliability bins)
        st = _market_status(r.get("market_timestamp"),
                            r.get("checkpoint_timestamp"))
        if st is None or st == "MISSING":
            continue
        age = _market_age_seconds(r.get("market_timestamp"),
                                  r.get("checkpoint_timestamp"))
        f = fresh[_freshness_bucket(age) or "300s+"]
        f["n"] += 1
        f["n_live" if st == "LIVE" else "n_stale"] += 1
        if r["outcome"] == "UNDER_WIN":
            f["under_win"] += 1
        elif r["outcome"] == "OVER_WIN":
            f["over_win"] += 1
        if r["market_vs_fair"] is not None:
            f["avg_abs_mf"].append(abs(r["market_vs_fair"]))
        if age is not None:
            f["avg_age"].append(age)
    market_freshness = []
    for f in fresh.values():
        f["avg_abs_mf"] = _round2(sum(f["avg_abs_mf"]) / len(f["avg_abs_mf"])) \
                          if f["avg_abs_mf"] else None
        f["avg_age"] = _round2(sum(f["avg_age"]) / len(f["avg_age"])) \
                       if f["avg_age"] else None
        market_freshness.append(f)

    # ── time-of-day x outcome (M009-M4) ───────────────────────────
    # Segment by game start (first_seen_at, analytics tz).  BLM win rate
    # = BLM's side of the line won; market win rate = the market's side
    # won (BLM's side lost).  Hypotheses measured, never hard-coded.
    hours: dict[int, dict[str, Any]] = {
        h: {"hour": h, "n": 0, "over_n": 0, "under_n": 0, "push_n": 0,
            "blm_win": 0, "blm_loss": 0, "diffs": []} for h in range(24)}
    for r in research_rows:   # terminal rows excluded (win-rate numerator+denominator)
        hour = _local_hour(r.get("game_start") or r.get("first_seen_at"))
        if hour is None:
            continue
        h = hours[hour]
        h["n"] += 1
        line, actual = r.get("live_market_line"), r.get("actual_final_total")
        if line is not None and actual is not None:
            if actual > line:
                h["over_n"] += 1
            elif actual < line:
                h["under_n"] += 1
            else:
                h["push_n"] += 1
        oc = r.get("outcome")
        if oc in ("OVER_WIN", "UNDER_WIN"):
            h["blm_win"] += 1
        elif oc in ("OVER_LOSS", "UNDER_LOSS"):
            h["blm_loss"] += 1
        if r.get("blm_fair_value") is not None and line is not None:
            h["diffs"].append(r["blm_fair_value"] - line)
    hours_out = []
    for h in hours.values():
        denom = h["blm_win"] + h["blm_loss"]
        h["blm_win_rate"] = _round2(h["blm_win"] / denom) if denom else None
        h["market_win_rate"] = _round2(h["blm_loss"] / denom) if denom else None
        h["avg_diff"] = _round2(sum(h["diffs"]) / len(h["diffs"])) if h["diffs"] else None
        del h["diffs"]
        hours_out.append(h)
    bands = []
    for lo, hi, label in _tod_bands():
        sel = [h for hour, h in enumerate(hours_out) if lo <= hour < hi]
        agg = {"band": label, "n": sum(h["n"] for h in sel),
               "over_n": sum(h["over_n"] for h in sel),
               "under_n": sum(h["under_n"] for h in sel),
               "push_n": sum(h["push_n"] for h in sel),
               "blm_win": sum(h["blm_win"] for h in sel),
               "blm_loss": sum(h["blm_loss"] for h in sel)}
        denom = agg["blm_win"] + agg["blm_loss"]
        agg["blm_win_rate"] = _round2(agg["blm_win"] / denom) if denom else None
        agg["market_win_rate"] = _round2(agg["blm_loss"] / denom) if denom else None
        diffs = [d for h in sel for d in ([h["avg_diff"]] if h["avg_diff"] is not None else [])]
        agg["avg_diff"] = _round2(sum(diffs) / len(diffs)) if diffs else None
        bands.append(agg)

    # ── edge buckets x direction (M009-M4/M5, large-edge investigation) ─
    # |BLM - market| magnitude buckets, split by direction (BLM_OVER =
    # fair > market, BLM_UNDER = fair < market).  M5 adds the actual-vs-
    # line O/U counts, market win rate, fresh/stale split, and a small-
    # sample reliability flag (n < min_sample -> reliable=False; the
    # rate is shown but never treated as a conclusion).  avg_age keeps
    # large apparent edges attributable to freshness (a big STALE
    # differential is visible as such, never presented as a live edge).
    EB = [("0-2", 0, 2), ("2-5", 2, 5), ("5-10", 5, 10),
          ("10-15", 10, 15), ("15-20", 15, 20), ("20+", 20, None)]
    MIN_BAND_SAMPLE = int(os.environ.get("BLM_MIN_BAND_SAMPLE", "30"))
    edges: dict[tuple[str, str], dict[str, Any]] = {}
    for r in research_rows:   # terminal rows excluded (directional performance)
        line, fair = r.get("live_market_line"), r.get("blm_fair_value")
        if line is None or fair is None:
            continue
        diff = fair - line
        direction = "BLM_OVER" if diff > 0 else ("BLM_UNDER" if diff < 0 else None)
        if direction is None:
            continue
        ad = abs(diff)
        label = next(b for b, lo, hi in EB
                     if (hi is None and ad >= lo) or (hi is not None and lo <= ad < hi))
        e = edges.setdefault((label, direction), {
            "bucket": label, "direction": direction, "n": 0,
            "win": 0, "loss": 0, "push": 0,
            "over_n": 0, "under_n": 0, "push_n": 0,
            "fresh_n": 0, "stale_n": 0, "missing_n": 0,
            "fresh_win": 0, "stale_win": 0, "fresh_denom": 0, "stale_denom": 0,
            "ages": [], "diffs": []})
        e["n"] += 1
        e["diffs"].append(diff)
        oc = r.get("outcome")
        if oc == "PUSH":
            e["push"] += 1
        elif oc in ("OVER_WIN", "UNDER_WIN"):
            e["win"] += 1
        elif oc in ("OVER_LOSS", "UNDER_LOSS"):
            e["loss"] += 1
        actual = r.get("actual_final_total")
        if actual is not None:
            if actual > line:
                e["over_n"] += 1
            elif actual < line:
                e["under_n"] += 1
            else:
                e["push_n"] += 1
        status = _market_status(r.get("market_timestamp"),
                                r.get("checkpoint_timestamp"))
        if status == "LIVE":
            e["fresh_n"] += 1
            e["fresh_denom"] += 1
            e["fresh_win"] += 1 if oc in ("OVER_WIN", "UNDER_WIN") else 0
        elif status == "STALE":
            e["stale_n"] += 1
            e["stale_denom"] += 1
            e["stale_win"] += 1 if oc in ("OVER_WIN", "UNDER_WIN") else 0
        else:
            e["missing_n"] += 1
        age = _market_age_seconds(r.get("market_timestamp"),
                                  r.get("checkpoint_timestamp"))
        if age is not None:
            e["ages"].append(age)
    edge_buckets = []
    for e in sorted(edges.values(), key=lambda x: (x["bucket"], x["direction"])):
        denom = e["win"] + e["loss"]
        e["win_rate"] = _round2(e["win"] / denom) if denom else None
        e["market_win_rate"] = _round2(e["loss"] / denom) if denom else None
        e["fresh_win_rate"] = _round2(e["fresh_win"] / e["fresh_denom"]) \
                              if e["fresh_denom"] else None
        e["stale_win_rate"] = _round2(e["stale_win"] / e["stale_denom"]) \
                              if e["stale_denom"] else None
        e["avg_age"] = _round2(sum(e["ages"]) / len(e["ages"])) if e["ages"] else None
        e["avg_diff"] = _round2(sum(e["diffs"]) / len(e["diffs"])) if e["diffs"] else None
        e["reliable"] = e["n"] >= MIN_BAND_SAMPLE
        for k in ("fresh_win", "stale_win", "fresh_denom", "stale_denom",
                  "ages", "diffs"):
            del e[k]
        edge_buckets.append(e)

    return {
        "checkpoints": checkpoints,
        "games": sorted(games.values(), key=lambda x: x["source_game_id"]),
        "market_freshness": market_freshness,
        "time_of_day": {"hours": hours_out, "bands": bands,
                        "band_def": TOD_BANDS_DEF},
        "edge_buckets": edge_buckets,
        "edge_bucket_min_sample": MIN_BAND_SAMPLE,
        # Terminal exclusion accounting (directive section 6): the research
        # aggregates above demonstrably exclude the terminal rows.
        "terminal_exclusion": {
            "rule": ("TERMINAL = SETTLEMENT/AUDIT ONLY; NON-TERMINAL = "
                     "PREDICTIVE RESEARCH ELIGIBLE"),
            "all_rows": len(rows),
            "terminal_rows": len(rows) - len(research_rows),
            "predictive_eligible_rows": len(research_rows),
        },
    }


def _summary_sql(conn) -> dict[str, Any]:
    # Headline metrics: FULL histories only (fragment = 0).  Fragment games
    # (short or mid-game capture) are scored for diagnostics but excluded —
    # their errors are capture artifacts, not model accuracy.  Clean-data
    # boundary: CLEAN games only (pre-epoch rows are audit data).
    # Terminal eligibility (directive): terminal rows contribute 0 to every
    # research metric — excluded from numerator AND denominator.  The
    # classifier is stamp+derived: an explicit terminal stamp decides, and
    # legacy rows without the stamp are DERIVED from game-time evidence
    # (a missing column is never treated as eligible-by-default).
    s_term = f"{_scores_terminal_expr(conn)} = 0"
    clean = f" AND {_CLEAN_SCORES_WHERE} AND {s_term}"
    total = _per_version_metrics(conn, f"fragment = 0{clean}", ())
    home = _per_version_metrics(conn, f"home_error IS NOT NULL AND fragment = 0{clean}", ())
    away = _per_version_metrics(conn, f"away_error IS NOT NULL AND fragment = 0{clean}", ())
    # home/away MAE + bias per version
    for ver in total:
        if not isinstance(ver, str):
            continue
        hs = [x["abs_home_error"] for x in conn.execute(
            "SELECT abs_home_error FROM prediction_scores "
            f"WHERE model_version=? AND home_error IS NOT NULL AND fragment = 0{clean}",
            (ver,),
        ).fetchall()]
        hb = [x["home_error"] for x in conn.execute(
            "SELECT home_error FROM prediction_scores "
            f"WHERE model_version=? AND home_error IS NOT NULL AND fragment = 0{clean}",
            (ver,),
        ).fetchall()]
        as_ = [x["abs_away_error"] for x in conn.execute(
            "SELECT abs_away_error FROM prediction_scores "
            f"WHERE model_version=? AND away_error IS NOT NULL AND fragment = 0{clean}",
            (ver,),
        ).fetchall()]
        ab = [x["away_error"] for x in conn.execute(
            "SELECT away_error FROM prediction_scores "
            f"WHERE model_version=? AND away_error IS NOT NULL AND fragment = 0{clean}",
            (ver,),
        ).fetchall()]
        total[ver]["home_mae"] = round(statistics.mean(hs), 2) if hs else None
        total[ver]["home_bias"] = round(statistics.mean(hb), 2) if hb else None
        total[ver]["away_mae"] = round(statistics.mean(as_), 2) if as_ else None
        total[ver]["away_bias"] = round(statistics.mean(ab), 2) if ab else None
        ok = conn.execute(
            f"SELECT COUNT(*) c FROM game_results "
            f"WHERE final_result_status='OK' AND source_game_id IN {_CLEAN_GAMES_SUBQ}"
        ).fetchone()["c"]
        unk = conn.execute(
            f"SELECT COUNT(*) c FROM game_results "
            f"WHERE final_result_status='UNKNOWN' AND source_game_id IN {_CLEAN_GAMES_SUBQ}"
        ).fetchone()["c"]
        total[ver]["completed_games"] = ok
        total[ver]["unscored_ended_games"] = unk
    # ── terminal-eligibility populations (directive section 6) ───────
    # Exposed on every summary so the headline can never silently re-admit
    # terminal rows: ALL vs TERMINAL vs NON-TERMINAL vs PREDICTIVE-ELIGIBLE
    # (non-terminal == predictive-eligible by definition).
    def _pop(sql: str) -> int:
        try:
            return conn.execute(sql).fetchone()["c"]
        except Exception:
            return -1
    # The clean-games WHERE fragments hardcode an unaliased table name
    # (e.g. "predictions.source_game_id IN (...)"), so these counters use
    # the bare table (no alias) — alias-free queries stay valid.
    # p_term USE (directive §4): the predictions-sourced population counters
    # below classify rows with the full stamp+derived terminal predicate.
    p_term = _preds_terminal_expr(conn, "")
    total["_terminal_eligibility"] = {
        "rule": ("TERMINAL = SETTLEMENT/AUDIT ONLY; NON-TERMINAL = "
                 "PREDICTIVE RESEARCH ELIGIBLE"),
        "all_checkpoints": _pop(
            f"SELECT COUNT(*) c FROM predictions WHERE {_CLEAN_PREDS_WHERE}"),
        "terminal_checkpoints": _pop(
            f"""SELECT COUNT(*) c FROM predictions
                WHERE {_CLEAN_PREDS_WHERE} AND {p_term} = 1"""),
        "non_terminal_checkpoints": _pop(
            f"""SELECT COUNT(*) c FROM predictions
                WHERE {_CLEAN_PREDS_WHERE} AND {p_term} = 0"""),
        "predictive_eligible_checkpoints": _pop(
            f"""SELECT COUNT(*) c FROM predictions
                WHERE {_CLEAN_PREDS_WHERE} AND {p_term} = 0"""),
        "explicit_terminal_stamped": _pop(
            f"""SELECT COUNT(*) c FROM predictions
                WHERE {_CLEAN_PREDS_WHERE} AND terminal = 1"""),
        "derived_terminal_unstamped": _pop(
            f"""SELECT COUNT(*) c FROM predictions
                WHERE {_CLEAN_PREDS_WHERE} AND terminal IS NULL
                AND {p_term} = 1"""),
        "all_scored_rows": _pop(
            "SELECT COUNT(*) c FROM prediction_scores"),
        "terminal_scored_rows": _pop(
            f"""SELECT COUNT(*) c FROM prediction_scores
                WHERE {_scores_terminal_expr(conn)} = 1"""),
        "terminal_in_headline": _pop(
            f"""SELECT COUNT(*) c FROM prediction_scores
                WHERE fragment = 0 AND {_CLEAN_SCORES_WHERE}
                AND {_scores_terminal_expr(conn)} = 1"""),
        "all_cm_rows": _pop(
            "SELECT COUNT(*) c FROM checkpoint_market"),
        "terminal_cm_rows": _pop(
            """SELECT COUNT(*) c FROM checkpoint_market
               WHERE COALESCE(terminal, 0) = 1"""),
        "predictive_eligible_cm_rows": _pop(
            """SELECT COUNT(*) c FROM checkpoint_market
               WHERE COALESCE(terminal, 0) = 0"""),
    }
    # data-quality: four DISTINCT concepts — recorded predictions vs
    # completed games vs valid scored games vs invalid/excluded.  These
    # must never be conflated (an INVALID game's predictions exist and
    # are recorded, but the game is excluded; fragment games are scored
    # for diagnostics only).  Clean-data boundary: CLEAN games only.
    total["_quality"] = {
        "recorded_predictions": conn.execute(
            f"SELECT COUNT(*) c FROM predictions WHERE {_CLEAN_PREDS_WHERE}"
        ).fetchone()["c"],
        "headline_predictions": conn.execute(
            f"SELECT COUNT(*) c FROM prediction_scores "
            f"WHERE fragment = 0{clean}").fetchone()["c"],
        "completed_games": conn.execute(
            f"SELECT COUNT(*) c FROM game_results "
            f"WHERE final_result_status='OK' AND source_game_id IN {_CLEAN_GAMES_SUBQ}"
        ).fetchone()["c"],
        "valid_scored_games": conn.execute(
            f"SELECT COUNT(DISTINCT source_game_id) c FROM prediction_scores "
            f"WHERE fragment = 0{clean}").fetchone()["c"],
        "valid": conn.execute(
            f"SELECT COUNT(*) c FROM game_results r "
            f"WHERE r.final_result_status='OK' AND r.source_game_id IN {_CLEAN_GAMES_SUBQ} "
            "AND NOT EXISTS ("
            "  SELECT 1 FROM game_quality q "
            "  WHERE q.source_game_id = r.source_game_id AND q.status='INVALID')"
        ).fetchone()["c"],
        "invalid": conn.execute(
            f"SELECT COUNT(*) c FROM game_quality WHERE status='INVALID' "
            f"AND source_game_id IN {_CLEAN_GAMES_SUBQ}").fetchone()["c"],
        "excluded_games": conn.execute(
            f"SELECT COUNT(*) c FROM game_results WHERE final_result_status!='OK' "
            f"AND source_game_id IN {_CLEAN_GAMES_SUBQ}").fetchone()["c"],
        "excluded_reasons": {r["reason"]: r["c"] for r in conn.execute(
            f"SELECT reason, COUNT(*) c FROM game_quality WHERE status='INVALID' "
            f"AND source_game_id IN {_CLEAN_GAMES_SUBQ} GROUP BY reason")},
    }
    # fragment diagnostics — NEVER headline accuracy (clean games only)
    frag = conn.execute(
        f"""SELECT COUNT(DISTINCT source_game_id) games, COUNT(*) n,
                  AVG(abs_total_error) mae, AVG(total_pct_error) mape
           FROM prediction_scores WHERE fragment = 1{clean}"""
    ).fetchone()
    total["_fragments"] = {
        "excluded_from_headline": True,
        "games": frag["games"],
        "predictions": frag["n"],
        "mae": round(frag["mae"], 2) if frag["mae"] is not None else None,
        "mape": round(frag["mape"], 2) if frag["mape"] is not None else None,
    }
    return {"versions": total}


def _fixed_checkpoints_sql(conn) -> list[dict[str, Any]]:
    """MAE + count per fixed game-completion checkpoint (10%..90%).

    Terminal eligibility: terminal predictions (source snapshot = the
    game's final state) contribute 0 — excluded from n and MAE.  The
    classifier is stamp+derived (legacy unstamped rows are derived from
    their source prediction's game-time fields).
    """
    p_term = f"{_preds_terminal_expr(conn, 'p')} = 0"
    out = []
    for pct in FIXED_CHECKPOINT_PCTS:
        cp = f"pct{pct}"
        rows = conn.execute(
            f"""SELECT s.abs_total_error FROM prediction_scores s
               JOIN predictions p ON p.id = s.prediction_id
               WHERE p.checkpoint = ? AND s.fragment = 0
                 AND {p_term}
                 AND {_CLEAN_S_WHERE}""",
            (cp,),
        ).fetchall()
        errs = [r["abs_total_error"] for r in rows]
        out.append({
            "checkpoint": cp,
            "percent": pct,
            "n": len(errs),
            "mae": round(statistics.mean(errs), 2) if errs else None,
            "median": round(statistics.median(errs), 2) if errs else None,
        })
    return out


def _by_progress_sql(conn) -> list[dict[str, Any]]:
    """Banded accuracy by game progress: 0-10, 10-25, 25-50, 50-75, 75-90, 90-100%.

    Terminal eligibility: rows whose source snapshot is the game's final
    state are settlement/audit only — excluded from every band (the
    90-100% band keeps genuinely non-terminal late-game rows).  Stamp+
    derived classification (legacy unstamped rows included in the gate).
    """
    p_term = f"{_preds_terminal_expr(conn, 'p')} = 0"
    bands = [(0.0, 0.10), (0.10, 0.25), (0.25, 0.50), (0.50, 0.75), (0.75, 0.90), (0.90, 1.01)]
    out = []
    for lo, hi in bands:
        rows = conn.execute(
            f"""SELECT s.abs_total_error FROM prediction_scores s
               JOIN predictions p ON p.id = s.prediction_id
               WHERE p.progress IS NOT NULL AND p.progress >= ? AND p.progress < ?
                 AND s.fragment = 0
                 AND {p_term}
                 AND {_CLEAN_S_WHERE}""",
            (lo, hi),
        ).fetchall()
        errs = [r["abs_total_error"] for r in rows]
        out.append({
            "band": f"{int(lo*100)}-{min(int(hi*100),100)}%",
            "min": round(lo, 2), "max": round(hi, 2),
            "n": len(errs),
            "mae": round(statistics.mean(errs), 2) if errs else None,
        })
    return out


def _market_compare_sql(conn) -> dict[str, Any]:
    """M008-SCORE-M1 forensic market comparison (checkpoint-market line).

    Line type used: the market total frozen at the prediction's checkpoint
    (prediction_scores.market_total — the line that existed AT that
    checkpoint, never the closing line).  BLM error = abs(BLM - actual);
    Market error = abs(market - actual).  Every rate carries explicit
    numerator + denominator; O/U accounting names the line type.

    Terminal eligibility: terminal rows contribute 0 (excluded from
    every numerator and denominator).  Stamp+derived classification:
    legacy unstamped scored rows are derived terminal from their source
    prediction's game-time fields — never eligible-by-default.
    """
    s_term = f"{_scores_terminal_expr(conn)} = 0"
    rows = conn.execute(
        f"""SELECT model_total, market_total, actual_total, total_error,
                  market_error, model_beat_market, ou_prediction, ou_result, ou_correct
           FROM prediction_scores WHERE market_total IS NOT NULL AND fragment = 0
             AND {s_term}
             AND {_CLEAN_SCORES_WHERE}""",
    ).fetchall()
    rows = [dict(r) for r in rows]
    n = len(rows)
    if not n:
        return {"n": 0, "line_type": "checkpoint_market"}
    # BLM abs errors (real MAE — never negative) + signed bias
    blm_abs = [abs(r["total_error"]) for r in rows if r["total_error"] is not None]
    blm_sgn = [r["total_error"] for r in rows if r["total_error"] is not None]
    mkt_errs = [r["market_error"] for r in rows if r["market_error"] is not None]
    model_mae = round(statistics.mean(blm_abs), 2) if blm_abs else None
    model_bias = round(statistics.mean(blm_sgn), 2) if blm_sgn else None
    market_mae = round(statistics.mean([abs(e) for e in mkt_errs]), 2) if mkt_errs else None
    market_bias = round(statistics.mean(mkt_errs), 2) if mkt_errs else None
    beat = [r["model_beat_market"] for r in rows if r["model_beat_market"] is not None]
    model_beat_n = sum(1 for b in beat if b == 1)
    market_beat_n = sum(1 for b in beat if b == 0)
    ties_n = sum(1 for b in beat if b is not None and b not in (0, 1))  # 0==0 case: equal abs
    # explicit win/loss/tie via abs errors (recompute — model_beat_market is 1/0 only)
    w_ = [1 if abs(r["total_error"]) < abs(r["market_error"]) else 0
          for r in rows if r["total_error"] is not None and r["market_error"] is not None]
    t_ = [1 if abs(r["total_error"]) == abs(r["market_error"]) else 0
          for r in rows if r["total_error"] is not None and r["market_error"] is not None]
    model_beat_n = sum(w_)
    market_beat_n = len(w_) - model_beat_n - sum(t_)
    ties_n = sum(t_)
    ou = [r["ou_correct"] for r in rows if r["ou_correct"] is not None]
    # M008-SCORE-M1 item 6: hit rate = hits / (hits + misses).  Pushes
    # (ou_result == 0) are NOT misses — excluded from the denominator.
    ou_hits = sum(1 for r in rows if r["ou_correct"] == 1)
    ou_decided = [r for r in rows if r["ou_correct"] is not None and r["ou_result"] != 0]
    # Label-defect fix (settlement-audit follow-up): BLM SELECTION counts
    # come from ou_prediction (BLM prediction vs market line), NOT from
    # ou_result (actual final vs market line).  ou_over/ou_under/ou_push
    # partition ou_predictions: every market-bearing row has exactly one
    # BLM selection (OVER=1 / UNDER=-1 / NO_EDGE=0).
    ou_over = sum(1 for r in rows if r["ou_prediction"] == 1)
    ou_under = sum(1 for r in rows if r["ou_prediction"] == -1)
    ou_push = sum(1 for r in rows if r["ou_prediction"] == 0)  # BLM == market
    # Actual market-side outcome (settlement: ou_result) — exposed under
    # explicit names so the two distributions can never be conflated.
    actual_over = sum(1 for r in rows if r["ou_result"] == 1)
    actual_under = sum(1 for r in rows if r["ou_result"] == -1)
    actual_push = sum(1 for r in rows if r["ou_result"] == 0)
    # signed disparity = BLM prediction - market line (both directions kept)
    disp = [(r["model_total"] or 0) - (r["market_total"] or 0) for r in rows
            if r["model_total"] is not None and r["market_total"] is not None]
    return {
        "n": n,
        "line_type": "checkpoint_market",
        "model_mae": model_mae,
        "model_bias": model_bias,
        "market_mae": market_mae,
        "market_bias": market_bias,
        "model_beat_market_rate": round(model_beat_n / n, 3) if n else None,
        "model_beat_market_n": model_beat_n,
        "model_beat_market_d": n,
        "market_beat_blm_n": market_beat_n,
        "ties_n": ties_n,
        "ou_predictions": len(ou),
        "ou_hit_rate": round(ou_hits / len(ou_decided), 3) if ou_decided else None,
        "ou_hit_n": ou_hits,
        "ou_hit_d": len(ou_decided),
        "ou_over": ou_over,
        "ou_under": ou_under,
        "ou_push": ou_push,
        "actual_over": actual_over,
        "actual_under": actual_under,
        "actual_push": actual_push,
        "ou_line_type": "checkpoint_market",
        "disparity_min": round(min(disp), 2) if disp else None,
        "disparity_max": round(max(disp), 2) if disp else None,
        "disparity_abs_max": round(max(abs(d) for d in disp), 2) if disp else None,
    }


# ── Settlement integrity scan (directive §26/§33) ────────────────

def settlement_integrity_violations(conn) -> dict[str, Any]:
    """Scan every persisted settlement layer for impossible states.

    Recomputes ou_prediction/ou_result/ou_correct, checkpoint outcomes and
    market-history outcomes FROM PRIMITIVES and diffs against stored
    values.  Zero violations among rows with valid data is the invariant
    (BLM side vs market; actual vs market; never actual vs BLM).  Also
    reports missing critical fields, duplicates, timestamp anomalies and
    classification contamination.  Read-only; used by tests and the live
    verification script.
    """
    out: dict[str, Any] = {
        "prediction_scores_total": 0,
        "ps_side_mismatch": [], "ps_result_mismatch": [],
        "ps_correct_mismatch": [], "ps_missing_market": [],
        "ps_missing_actual": [], "ps_stored_ou_without_market": [],
        "checkpoint_total": 0, "cm_outcome_mismatch": [],
        "cm_signal_mismatch": [],
        "mh_total": 0, "mh_outcome_mismatch": [],
        "dup_checkpoint_market": [], "dup_predictions": [],
        "scored_after_result": [], "contaminated_cm": [],
        "contaminated_ps": [],
        "model_output_invariant": None,
    }
    if conn.row_factory is not sqlite3.Row:
        conn.row_factory = sqlite3.Row
    sgn = lambda v: None if v is None else (1 if v > 0 else (-1 if v < 0 else 0))

    rows = conn.execute("""
        SELECT ps.prediction_id, ps.source_game_id, ps.classification,
               ps.model_total, ps.market_total, ps.actual_total,
               ps.ou_prediction, ps.ou_result, ps.ou_correct,
               p.source_snapshot_at, r.result_at
        FROM prediction_scores ps
        JOIN predictions p ON p.id = ps.prediction_id
        LEFT JOIN game_results r ON r.source_game_id = ps.source_game_id
        WHERE ps.actual_total IS NOT NULL OR ps.market_total IS NOT NULL
    """).fetchall()
    for r in rows:
        d = dict(r)
        out["prediction_scores_total"] += 1
        mkt, ft, pt = d["market_total"], d["actual_total"], d["model_total"]
        if mkt is None:
            out["ps_missing_market"].append(d["prediction_id"])
            if d["ou_prediction"] is not None or d["ou_result"] is not None \
                    or d["ou_correct"] is not None:
                out["ps_stored_ou_without_market"].append(d["prediction_id"])
            continue
        if ft is None:
            out["ps_missing_actual"].append(d["prediction_id"])
            continue
        exp_pred = sgn(pt - mkt) if pt is not None else None
        exp_res = sgn(ft - mkt)
        exp_corr = (1 if (exp_pred == exp_res and exp_pred != 0) else 0) \
            if exp_pred is not None else None
        if d["ou_prediction"] != exp_pred:
            out["ps_side_mismatch"].append(d["prediction_id"])
        if d["ou_result"] != exp_res:
            out["ps_result_mismatch"].append(d["prediction_id"])
        if d["ou_correct"] != exp_corr:
            out["ps_correct_mismatch"].append(d["prediction_id"])

    for r in conn.execute("""
        SELECT source_game_id, classification, checkpoint_pct, blm_fair_value,
               live_market_line, actual_final_total, outcome
        FROM checkpoint_market"""):
        d = dict(r)
        out["checkpoint_total"] += 1
        fair, mkt, act = d["blm_fair_value"], d["live_market_line"], \
            d["actual_final_total"]
        if mkt is None or fair is None or act is None:
            continue
        if fair == mkt:
            exp = "NO_EDGE"     # position no-bet (never PUSH)
        elif act == mkt:
            exp = "PUSH"        # genuine market push
        elif fair < mkt:
            exp = "UNDER_WIN" if act < mkt else "UNDER_LOSS"
        else:
            exp = "OVER_WIN" if act > mkt else "OVER_LOSS"
        if exp != d["outcome"]:
            out["cm_outcome_mismatch"].append(
                (d["source_game_id"], d["checkpoint_pct"]))

    for r in conn.execute("""
        SELECT source_game_id, checkpoint_pct, live_market_line,
               blm_fair_value, signal
        FROM checkpoint_market"""):
        d = dict(r)
        mkt, fair = d["live_market_line"], d["blm_fair_value"]
        if mkt is None or fair is None:
            continue                       # NULL signal is honest (no market/fair)
        exp_sig = _market_vs_fair_signal(mkt, fair)
        if d["signal"] != exp_sig:
            out["cm_signal_mismatch"].append(
                (d["source_game_id"], d["checkpoint_pct"],
                 d["signal"], exp_sig))

    for r in conn.execute("""
        SELECT source_game_id, opening_total, closing_total, final_total,
               outcome_olvc, outcome_clv
        FROM market_history"""):
        d = dict(r)
        out["mh_total"] += 1
        ft = d["final_total"]
        if d["opening_total"] is not None and ft is not None:
            exp = _outcome_vs_line(ft, d["opening_total"])
            if exp != d["outcome_olvc"]:
                out["mh_outcome_mismatch"].append(
                    (d["source_game_id"], "olvc", d["outcome_olvc"], exp))
        if d["closing_total"] is not None and ft is not None:
            exp = _outcome_vs_line(ft, d["closing_total"])
            if exp != d["outcome_clv"]:
                out["mh_outcome_mismatch"].append(
                    (d["source_game_id"], "clv", d["outcome_clv"], exp))

    out["dup_checkpoint_market"] = [dict(r) for r in conn.execute("""
        SELECT source_game_id, checkpoint_pct, COUNT(*) c
        FROM checkpoint_market GROUP BY source_game_id, checkpoint_pct
        HAVING c > 1""")]
    out["dup_predictions"] = [dict(r) for r in conn.execute("""
        SELECT source_game_id, checkpoint, model_version, COUNT(*) c
        FROM predictions GROUP BY source_game_id, checkpoint, model_version
        HAVING c > 1""")]
    out["scored_after_result"] = [dict(r) for r in conn.execute("""
        SELECT ps.prediction_id FROM prediction_scores ps
        JOIN predictions p ON p.id = ps.prediction_id
        JOIN game_results r ON r.source_game_id = ps.source_game_id
        WHERE p.source_snapshot_at >= r.result_at""")]
    out["contaminated_cm"] = [dict(r) for r in conn.execute("""
        SELECT cm.source_game_id, cm.checkpoint_pct FROM checkpoint_market cm
        JOIN game_quality q ON q.source_game_id = cm.source_game_id
        WHERE q.status = 'INVALID'""")]
    out["contaminated_ps"] = [dict(r) for r in conn.execute("""
        SELECT ps.prediction_id FROM prediction_scores ps
        JOIN game_quality q ON q.source_game_id = ps.source_game_id
        WHERE q.status = 'INVALID'""")]

    # Model-output invariant: authoritative predictions must be x.0/x.5.
    # Rows at/after the adoption cutover must comply (violations FAIL);
    # earlier rows are historical 1dp outputs, report-only (immutable
    # checkpoint rows keep them by design).
    def _non_half(v: Optional[float]) -> bool:
        return v is not None and abs(v * 2.0 - round(v * 2.0)) > 1e-9

    cut = _parse_ts(MODEL_OUTPUT_INVARIANT_SINCE)
    buckets: dict[str, list] = {"cm": [[], []], "ps": [[], []],
                                "predictions": [[], []]}
    for r in conn.execute("""
        SELECT source_game_id, checkpoint_pct, recorded_at, blm_fair_value f
        FROM checkpoint_market WHERE blm_fair_value IS NOT NULL"""):
        if _non_half(r["f"]):
            ts = _parse_ts(r["recorded_at"])
            buckets["cm"][0 if (ts and cut and ts >= cut) else 1].append(
                (r["source_game_id"], r["checkpoint_pct"], r["f"]))
    for r in conn.execute("""
        SELECT prediction_id, scored_at, model_total v
        FROM prediction_scores WHERE model_total IS NOT NULL"""):
        if _non_half(r["v"]):
            ts = _parse_ts(r["scored_at"])
            buckets["ps"][0 if (ts and cut and ts >= cut) else 1].append(
                (r["prediction_id"], r["v"]))
    for r in conn.execute("""
        SELECT source_game_id, checkpoint, predicted_at, projected_total v
        FROM predictions WHERE projected_total IS NOT NULL"""):
        if _non_half(r["v"]):
            # bucket by PREDICTED_AT (row-write time) — the scan's own
            # definition is "rows recorded/scored before the cutover are
            # historical"; a game played pre-cutover but settled (written)
            # post-cutover was produced by the quantizing code and must be
            # enforced.  source_snapshot_at (mid-game capture) would
            # misclassify it as report-only.
            ts = _parse_ts(r["predicted_at"])
            buckets["predictions"][0 if (ts and cut and ts >= cut) else 1].append(
                (r["source_game_id"], r["checkpoint"], r["v"]))
    out["model_output_invariant"] = {
        "cutoff": MODEL_OUTPUT_INVARIANT_SINCE,
        "cm_new_non_half": len(buckets["cm"][0]),
        "cm_new": buckets["cm"][0],
        "cm_historical_non_half": len(buckets["cm"][1]),
        "ps_new_non_half": len(buckets["ps"][0]),
        "ps_new": buckets["ps"][0],
        "ps_historical_non_half": len(buckets["ps"][1]),
        "predictions_new_non_half": len(buckets["predictions"][0]),
        "predictions_new": buckets["predictions"][0],
        "predictions_historical_non_half": len(buckets["predictions"][1]),
    }
    return out


# ── CLI ───────────────────────────────────────────────────────────

def main() -> None:
    import argparse
    import os
    ap = argparse.ArgumentParser(description="BLM v4 projection scorecard")
    ap.add_argument("--db", default=os.environ.get(
        "BLM_POKERBET_DB", str(Path(__file__).resolve().parent.parent / "blm_pokerbet.db")))
    ap.add_argument("--once", action="store_true", help="run all phases once and exit")
    args = ap.parse_args()

    sc = Scorecard(args.db)
    if args.once:
        print(json.dumps(sc.run(), indent=2, default=str))
        print(json.dumps(sc.summary(), indent=2, default=str))
        return
    # loop until Ctrl-C
    import time
    while True:
        stats = sc.run()
        print(_utcnow(), json.dumps(stats, default=str))
        time.sleep(30)


if __name__ == "__main__":
    main()
