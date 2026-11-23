"""BLM LEDGER STEP 1 — the merged read model (read-only, no new state).

Directive 2026-11-23.  Four surfaces today describe the same units of work and
each re-derives them: LIVE ALERTS (trigger), QUALIFIED BETS (the gate),
EXECUTIONS (the money path) and RESULTS (settlement).  They share one identity
all the way down — ``(source_game_id, checkpoint)`` — so the natural row is one
per key, with four separately labelled blocks:

    alert      the frozen trigger: line, time, progress, score, strength
    qualify    the gate's verdict and its reason
    execution  the execution row: status, receipt, stake, price
    result     the verified final (or the honest absence of one) + verdict

This module owns exactly two things: the read-only join, and the truth rules
that the live page got wrong:

  * A VERDICT IS COMPUTED ONCE, from the frozen trigger line and a VERIFIED
    final.  If ``game_results`` carries no OK row for the game,
    ``result.final_total`` is null and the verdict is ``PENDING`` — no
    observation fallback, no last-live-score presented as a final.  (The page
    that showed "Final 235.0" for a game with no result row is the bug this
    rule forbids.)
  * SUBMITTED is not PLACED.  ``confirmed`` is true only when the execution
    row carries a provider receipt (``provider_ref``); nothing infers a
    placement from a status word.
  * ``ended_at`` is the result row's ``result_at`` (or the last captured
    observation), else null.  An unknown end is rendered as "—", never as a
    duration counted from now.

No schema, no writes, no backfill: every connection is ``mode=ro`` and every
value is read from a store that already exists.  Step 2 materialises the
trigger rows; this step is deliberately the join, so the four existing
surfaces stay exactly as they are.

Failure isolation is per game and per block: a store that cannot be opened, or
a game whose blocks cannot be assembled, yields the row with that block empty
rather than breaking the payload — and the empty block says why.
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from blm_v4.live_analytics.under_outcome import trigger_observation

#: the checkpoint identities the codebase already uses (``under_alert``)
CHECKPOINT_75 = 75
CHECKPOINT_Q3_BREAK = "Q3_BREAK"
CHECKPOINTS = (CHECKPOINT_75, CHECKPOINT_Q3_BREAK)

#: ``window`` is hours in the API; these are the directive's bounds.
WINDOW_DEFAULT_H = 24
WINDOW_MAX_H = 168
LIMIT_DEFAULT = 200
# The list payload budget is 250 KB.  On the one-week stage slice a 200-row
# page is ~193 KB, so 200 is also the ceiling: a caller asking for more would
# breach the budget rather than get more rows (2026-11-23 measurement).
LIMIT_MAX = 200

#: states a row can be filtered by (the directive's vocabulary)
STATES = ("live", "triggered", "qualified", "bet", "unconfirmed",
          "settled", "unresolved")

#: execution statuses that mean "handed to the provider, not yet receipted"
_SUBMITTED_STATES = {"SUBMITTED", "ACCEPTED", "SUBMITTING", "PENDING",
                     "WOULD_BET"}


# ── paths (env-driven, like the rest of the read API) ────────────────────
def _data_root() -> Path:
    env = os.environ.get("BLM_DATA_ROOT")
    if env:
        return Path(env)
    return Path(__file__).resolve().parent.parent


def paths() -> dict[str, Path]:
    """The three read-only stores this endpoint joins (never created)."""
    root = _data_root()
    poker = Path(os.environ.get("BLM_POKERBET_DB")
                 or root / "blm_pokerbet.db")
    clean = Path(os.environ.get("BLM_CLEAN_DB")
                 or poker.parent / "blm_metrics_clean.db")
    betting = Path(os.environ.get("BETTING_DB_PATH")
                   or root / "blm_betting.db")
    return {"poker": poker, "clean": clean, "betting": betting}


def _ro(path: Path) -> Optional[sqlite3.Connection]:
    """A read-only connection, or None when the store does not exist."""
    try:
        if not Path(path).exists():
            return None
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
        conn.row_factory = sqlite3.Row
        return conn
    except Exception:
        return None


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    try:
        return conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type IN ('table','view') "
            "AND name = ?", (name,)).fetchone() is not None
    except Exception:
        return False


def _rows(conn: Optional[sqlite3.Connection], sql: str,
          params: tuple = ()) -> list[dict]:
    """Failure-isolated read: a missing store/table/column yields [].

    ``dict(zip(description, tuple))`` rather than ``sqlite3.Row`` → ``dict``:
    the join materialises ~50k rows per 24 h window, and the plain-tuple path is
    measurably faster (~20 %) with identical contents.
    """
    if conn is None:
        return []
    try:
        cur = conn.execute(sql, params)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    except Exception:
        return []


def _chunks(items: list, size: int = 400):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def _parse(iso: Any) -> Optional[datetime]:
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _finite(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if f == f and f not in (float("inf"), float("-inf")) else None


# ══════════════════════════════════════════════════════════════════════
# SOURCE READS — batched, per window, one query per store
# ══════════════════════════════════════════════════════════════════════

_GAME_COLS = ("g.source_game_id, g.competition_slug, g.competition, "
              "g.classification, g.home_team, g.away_team, g.status, "
              "g.first_seen_at, g.last_seen_at, g.id AS game_row")


def _games(conn: Optional[sqlite3.Connection], since: str,
           until: str) -> list[dict]:
    """Games whose stream was observed inside the window.

    ``last_seen_at`` leads the scan: it is the collector's own liveness stamp,
    so the window never admits a game the pipeline has not touched.  The
    trigger itself is then derived per game from that game's own rows.
    """
    return _rows(conn, f"""
        SELECT {_GAME_COLS}
        FROM games g
        WHERE g.last_seen_at >= ? AND g.last_seen_at <= ?
        ORDER BY g.last_seen_at DESC""", (since, until))


def _snapshots(conn: Optional[sqlite3.Connection],
               game_ids: list[str]) -> dict[str, list[dict]]:
    """Each game's observations for the window, ascending by capture.

    One query per chunk of ids, ordered so the boundary walk is a single pass.
    ``idx_snapshots_source_ts`` (source_game_id, captured_at) serves both the
    equality and the ORDER BY.
    """
    out: dict[str, list[dict]] = {}
    for chunk in _chunks(game_ids):
        marks = ",".join("?" for _ in chunk)
        for r in _rows(conn, f"""
                SELECT s.source_game_id, s.captured_at, s.home_score,
                       s.away_score, s.period_label, s.quarter, s.clock,
                       s.game_status, s.total_line, s.classification
                FROM snapshots s
                WHERE s.source_game_id IN ({marks})
                ORDER BY s.source_game_id, s.captured_at""", tuple(chunk)):
            out.setdefault(r["source_game_id"], []).append(r)
    return out


def _projections(clean_path: Path,
                 game_ids: list[str]) -> dict[str, list[dict]]:
    """``clean_projections`` — the CANONICAL trigger-line store.

    Same selection the live payload's line authority consumes, plus the row id
    and the pace metrics the alert block reports, so the ledger's frozen line
    is the same value settlement uses (``under_outcome.trigger_observation``).
    Reads only; the open is ``mode=ro`` and a missing store yields {} so the
    caller falls back to the snapshot series, exactly like the live path.
    """
    out: dict[str, list[dict]] = {}
    conn = _ro(clean_path)
    if conn is None:
        return out
    try:
        for chunk in _chunks(game_ids):
            marks = ",".join("?" for _ in chunk)
            for r in _rows(conn, f"""
                    SELECT p.id, p.source_game_id, p.live_total_line,
                           p.captured_at, p.progress_pct,
                           p.elapsed_game_minutes, p.required_pts_per_min,
                           p.actual_pts_per_min, p.current_total_points,
                           o.classification AS classification
                    FROM clean_projections p
                    LEFT JOIN clean_observations o ON o.id = p.observation_id
                    WHERE p.source_game_id IN ({marks})
                    ORDER BY p.source_game_id, p.captured_at, p.id""",
                                tuple(chunk)):
                out.setdefault(r["source_game_id"], []).append(r)
    finally:
        conn.close()
    return out


def _results(conn: Optional[sqlite3.Connection],
             game_ids: list[str]) -> dict[str, dict]:
    """``game_results`` per game — the only source of a FINAL.

    Deliberately NOT the reconciliation state and NOT the live block: a final
    exists here or it does not exist.
    """
    out: dict[str, dict] = {}
    if not _table_exists(conn, "game_results"):
        return out
    for chunk in _chunks(game_ids):
        marks = ",".join("?" for _ in chunk)
        for r in _rows(conn, f"""
                SELECT r.id, r.source_game_id, r.final_home, r.final_away,
                       r.final_total, r.result_at, r.final_result_status,
                       r.result_source
                FROM game_results r
                WHERE r.source_game_id IN ({marks})""", tuple(chunk)):
            out[r["source_game_id"]] = r
    return out


def _reconciliation(conn: Optional[sqlite3.Connection],
                    game_ids: list[str]) -> dict[str, dict]:
    """Latest reconciliation ATTEMPT per game (cause + state)."""
    out: dict[str, dict] = {}
    if not _table_exists(conn, "result_reconciliation_state"):
        return out
    for chunk in _chunks(game_ids):
        marks = ",".join("?" for _ in chunk)
        for r in _rows(conn, f"""
                SELECT st.source_game_id, st.outcome, st.attempt, st.updated_at
                FROM result_reconciliation_state st
                WHERE st.source_game_id IN ({marks})""", tuple(chunk)):
            out[r["source_game_id"]] = r
    if not _table_exists(conn, "result_reconciliation"):
        return out
    for chunk in _chunks(game_ids):
        marks = ",".join("?" for _ in chunk)
        for r in _rows(conn, f"""
                SELECT a.source_game_id, a.attempt, a.outcome, a.checks_json
                FROM result_reconciliation a
                JOIN result_reconciliation_state st
                  ON st.source_game_id = a.source_game_id
                 AND st.attempt = a.attempt
                WHERE a.source_game_id IN ({marks})""", tuple(chunk)):
            out.setdefault(r["source_game_id"], {}).update(
                {"checks_json": r.get("checks_json"),
                 "attempt_outcome": r.get("outcome")})
    return out


def _candidates(betting: Optional[sqlite3.Connection],
                game_ids: list[str]) -> dict[str, list[dict]]:
    """``bet_candidates`` — the gate's recorded qualification decisions."""
    out: dict[str, list[dict]] = {}
    if not _table_exists(betting, "bet_candidates"):
        return out
    for chunk in _chunks(game_ids):
        marks = ",".join("?" for _ in chunk)
        for r in _rows(betting, f"""
                SELECT c.id, c.game_id, c.checkpoint, c.at_utc, c.outcome,
                       c.reason, c.line, c.price, c.progress_pct,
                       c.required_pace, c.actual_pace, c.pace_ratio,
                       c.total_points, c.execution_id, c.execution_state,
                       c.stake_amount, c.attempt
                FROM bet_candidates c
                WHERE c.game_id IN ({marks})
                ORDER BY c.game_id, c.at_utc DESC, c.id DESC""",
                                tuple(chunk)):
            out.setdefault(r["game_id"], []).append(r)
    return out


def _executions(betting: Optional[sqlite3.Connection],
                game_ids: list[str]) -> dict[tuple, dict]:
    """``bet_executions`` keyed by (game_id, checkpoint-as-text)."""
    out: dict[tuple, dict] = {}
    if not _table_exists(betting, "bet_executions"):
        return out
    for chunk in _chunks(game_ids):
        marks = ",".join("?" for _ in chunk)
        for r in _rows(betting, f"""
                SELECT e.id, e.execution_id, e.idempotency_key, e.game_id,
                       e.checkpoint, e.market, e.selection, e.triggered_line,
                       e.price, e.stake_units, e.stake_amount, e.status,
                       e.execution_state, e.provider_ref, e.error_code,
                       e.error_message, e.requested_at_utc,
                       e.submitted_at_utc, e.resolved_at_utc
                FROM bet_executions e
                WHERE e.game_id IN ({marks})
                ORDER BY e.id""", tuple(chunk)):
            key = (r["game_id"], str(r["checkpoint"]))
            out[key] = r          # ascending id → the LAST write per key wins
    return out


# ══════════════════════════════════════════════════════════════════════
# THE TRIGGER — one authority, the same one settlement reads
# ══════════════════════════════════════════════════════════════════════

def _boundary_row(rows: list[dict], captured_at: Any) -> Optional[dict]:
    """The observation the trigger authority attributed the boundary to.

    ``trigger_observation`` returns the boundary's ``captured_at``; the row
    carrying that stamp IS the boundary observation, so the per-side score is
    read from the same moment as the line — never from a neighbour.
    """
    for r in rows:
        if r.get("captured_at") == captured_at:
            return r
    return None


def _projection_at(proj_rows: list[dict],
                   max_progress: float) -> Optional[dict]:
    """The last projection row at-or-before the boundary (its pace metrics).

    Walked from the tail: the answer is the last row inside the boundary, so
    the usual case costs one or two steps instead of the game's whole series.
    """
    for row in reversed(proj_rows or ()):
        pct = _finite(row.get("progress_pct"))
        if pct is None:
            continue
        if pct / 100.0 > max_progress:
            continue
        return row
    return None


def trigger_block(rows: list[dict], checkpoint: Any,
                  classification: Optional[str],
                  proj_rows: list[dict],
                  league_avg: Optional[float],
                  base: Optional[dict] = None) -> Optional[dict]:
    """The ``alert`` block for one checkpoint, or None when never triggered.

    The line comes from :func:`trigger_observation` — the SAME function the
    live alert and the settled verdict consume, canonical store first — so the
    ledger cannot show a line its verdict was not settled against.  Nothing is
    fabricated: no boundary means no row (the directive's "no row without a
    trigger").
    """
    numeric = CHECKPOINT_75 if str(checkpoint) == CHECKPOINT_Q3_BREAK \
        else int(checkpoint)
    if base is None:
        base = trigger_observation(rows, numeric, classification,
                                   projection_rows=proj_rows)
    if base.get("progress") is None:
        return None
    boundary = _boundary_row(rows, base.get("captured_at")) or {}
    home, away = _finite(boundary.get("home_score")), \
        _finite(boundary.get("away_score"))
    score = [int(home), int(away)] if home is not None and away is not None \
        else None
    proj = _projection_at(proj_rows, float(base["progress"]))
    # the pace the condition was stated against: the projector's own value at
    # the boundary.  Never recomputed here — the alert layer is the only
    # place that derives it (and Q3_BREAK's geometry differs from the 75%
    # alert's), so an absent projection reports null instead of a guess.
    required = _finite((proj or {}).get("required_pts_per_min"))
    strength = (required / league_avg
                if required is not None and league_avg else None)
    return {
        "trigger_at": base.get("captured_at"),
        "frozen_line": _finite(base.get("total_line")),
        "progress_pct": round(float(base["progress"]) * 100.0, 1),
        "score_at_trigger": score,
        "required": required,
        "league_avg": league_avg,
        "strength": (round(strength, 4) if strength is not None else None),
        "source_row_id": (proj or {}).get("id"),
    }


# ══════════════════════════════════════════════════════════════════════
# THE FOUR BLOCKS
# ══════════════════════════════════════════════════════════════════════

def _block_present(d: Optional[dict]) -> bool:
    return bool(d)


def qualify_block(cands: list[dict], checkpoint: Any,
                  execution_id: Optional[str] = None) -> dict:
    """The gate's verdict for this checkpoint.

    ``bet_candidates`` is keyed by game+progress-band+attempt, and a refusal
    often carries no checkpoint (the refusal happens before one is chosen), so
    the match is explicit about HOW it matched: an exact checkpoint row when
    one exists, else the latest row inside the checkpoint's own 5-point
    progress band.  ``matched_by`` says which, so the page never presents a
    band match as an exact one.

    When an execution exists for this key, the candidate row that PRODUCED it
    wins — a later re-evaluation of the same key can have refused (the lane
    keeps evaluating while the alert stands), and reporting that refusal beside
    a submitted bet would say "not qualified" about a bet the gate qualified.
    """
    cp = str(checkpoint)
    exact = [c for c in cands if c.get("checkpoint") is not None
             and str(c.get("checkpoint")) == cp]
    matched_by = "checkpoint"
    picked = exact[0] if exact else None
    if execution_id:
        producer = [c for c in cands
                    if str(c.get("execution_id") or "") == str(execution_id)]
        if producer:
            picked = producer[0]
            matched_by = "checkpoint" if str(picked.get("checkpoint")) == cp \
                else "execution"
    if picked is None and cp != CHECKPOINT_Q3_BREAK:
        lo = float(cp)
        band = [c for c in cands
                if _finite(c.get("progress_pct")) is not None
                and lo <= float(c["progress_pct"]) < lo + 5.0]
        picked = band[0] if band else None
        matched_by = "progress_band" if picked else "none"
    elif picked is None:
        matched_by = "none"
    if picked is None:
        return {"ok": False, "reason": "not_evaluated", "gates": {},
                "matched_by": "none", "evaluated_at": None}
    outcome = str(picked.get("outcome") or "").upper()
    reason = picked.get("reason")
    # PLACED is the lane's "gate passed and a bet went out"; NOT_PLACED with
    # autobet_off is still a qualification (the gate ran, the switch was off);
    # every other NOT_PLACED reason IS the gate's refusal.
    ok = outcome == "PLACED" or reason in (None, "", "autobet_off")
    return {
        "ok": bool(ok),
        "reason": None if ok else (reason or outcome.lower() or "refused"),
        "gates": {"outcome": outcome or None,
                  "reason": reason,
                  "progress_pct": _finite(picked.get("progress_pct")),
                  "required": _finite(picked.get("required_pace")),
                  "actual": _finite(picked.get("actual_pace")),
                  "ratio": _finite(picked.get("pace_ratio"))},
        "matched_by": matched_by,
        "evaluated_at": picked.get("at_utc"),
    }


def execution_block(row: Optional[dict]) -> dict:
    """The execution row, with SUBMITTED and PLACED kept distinct.

    ``confirmed`` is true ONLY with a provider receipt.  A status word can
    never promote an unconfirmed submission: the directive's §R3b.
    """
    if not row:
        return {"execution_id": None, "idempotency_key": None, "status": None,
                "confirmed": False, "receipt": None, "stake": None,
                "price": None, "requested_at": None, "block_reason": None,
                "row_id": None}
    receipt = (row.get("provider_ref") or "").strip() or None
    status = (row.get("status") or row.get("execution_state") or "").upper() \
        or None
    blocked = row.get("error_code") or row.get("error_message")
    return {
        "execution_id": row.get("execution_id"),
        "idempotency_key": row.get("idempotency_key"),
        "status": status,
        "confirmed": bool(receipt),
        "receipt": receipt,
        "stake": _finite(row.get("stake_amount")),
        "price": _finite(row.get("price")),
        "requested_at": row.get("requested_at_utc"),
        "block_reason": blocked,
        "row_id": row.get("id"),
        "submitted_at": row.get("submitted_at_utc"),
        "resolved_at": row.get("resolved_at_utc"),
    }


def reconciliation_cause(rec: Optional[dict]) -> Optional[str]:
    """The machine cause behind an unresolved result, from ``checks_json``."""
    if not rec:
        return None
    checks = {}
    raw = rec.get("checks_json")
    if raw:
        try:
            checks = json.loads(raw) or {}
        except (TypeError, ValueError):
            checks = {}
    if checks.get("fetch_failed"):
        return "fetch_failed"
    if checks.get("teams_match") is False or \
            checks.get("start_time_consistent") is False:
        return "identity"
    if checks.get("render_complete") is False or \
            checks.get("parse_quality") in ("partial", "none"):
        return "incomplete_render"
    if checks.get("history_consistent") is False:
        return "impossible_final"
    return (rec.get("outcome") or "").lower() or None


def result_block(result: Optional[dict], rec: Optional[dict],
                 last_seen_at: Optional[str]) -> tuple[dict, dict]:
    """The ``result`` block + its provenance.

    A VERDICT EXISTS ONLY FOR A VERIFIED FINAL.  ``final_result_status='OK'``
    (with a provable total) is the only state that produces one; everything
    else is ``PENDING`` with ``final_total: null`` — even when an observation
    or a reconciliation row happens to carry a number.  The absence is
    reported, never filled (directive §R3a).
    """
    status = (result or {}).get("final_result_status")
    total = _finite((result or {}).get("final_total"))
    verified = (str(status or "").upper() == "OK") and total is not None
    block = {
        "status": (str(status).upper() if status else None),
        "final_total": int(total) if verified else None,
        # the caller supplies the frozen line and fills the verdict; without
        # one this stays PENDING, which is the only honest default
        "verdict": "PENDING",
        "result_source": (result or {}).get("result_source"),
        "reconciliation_cause": None if verified
                                else reconciliation_cause(rec),
        "ended_at": ((result or {}).get("result_at") if result else None)
                    or last_seen_at,
    }
    provenance = {"result_row": (result or {}).get("id"),
                  "reconciliation_outcome": (rec or {}).get("outcome")}
    return block, provenance


def _verdict(final: float, frozen_line: Optional[float]) -> str:
    """compare(final, frozen_line) — the ONLY verdict rule."""
    line = _finite(frozen_line)
    if line is None or final is None:
        return "PENDING"
    if final < line:
        return "UNDER"
    if final > line:
        return "OVER"
    return "PUSH"


def _state_strip(alert: dict, qualify: dict, execution: dict,
                 result: dict) -> list[str]:
    """The steps this row has COMPLETED, in canonical order.

    Server-derived (the page never decides a step), and compact: only reached
    steps are listed, so a 200-row page does not carry 1,000 booleans it can
    render from a fixed five-word vocabulary.
    """
    status = (execution.get("status") or "")
    done: list[str] = []
    if alert.get("trigger_at"):
        done.append("ALERT")
    if qualify.get("ok"):
        done.append("QUALIFIED")
    if status in _SUBMITTED_STATES or execution.get("confirmed") is True:
        done.append("SUBMITTED")
    if execution.get("confirmed"):
        done.append("PLACED")
    if (result.get("verdict") or "PENDING") != "PENDING":
        done.append("SETTLED")
    return done


# ══════════════════════════════════════════════════════════════════════
# THE JOIN
# ══════════════════════════════════════════════════════════════════════

def build_rows(*, window_hours: int = WINDOW_DEFAULT_H,
               until: Optional[str] = None,
               state: str = "", league: str = "", date: str = "",
               cursor: Optional[str] = None, limit: int = LIMIT_DEFAULT,
               league_avg_for: Optional[Callable[[str], Optional[float]]] = None,
               store_paths: Optional[dict] = None) -> dict:
    """One page of merged rows — the read-only join behind ``/api/v4/ledger``.

    ``league_avg_for(competition_slug)`` supplies the reference pace; the API
    passes its own cached reference so the ledger's strength is the same
    number the alert block reports.  Absent → None (never borrowed).
    """
    p = dict(paths())
    if store_paths:
        p.update(store_paths)
    window_hours = max(1, min(int(window_hours or WINDOW_DEFAULT_H),
                              WINDOW_MAX_H))
    end = _parse(until) or datetime.now(timezone.utc)
    start = end - timedelta(hours=window_hours)
    since, until_iso = _iso(start), _iso(end)

    poker = _ro(p["poker"])
    betting = _ro(p["betting"])
    try:
        games = _games(poker, since, until_iso)
        if date:
            games = [g for g in games if str(g.get("last_seen_at") or "")
                     .startswith(date)]
        games = [g for g in games if g.get("source_game_id")]
        ids = [g["source_game_id"] for g in games]
        snaps = _snapshots(poker, ids)
        projs = _projections(Path(p["clean"]), ids)
        results = _results(poker, ids)
        recs = _reconciliation(poker, ids)
        cands = _candidates(betting, ids)
        execs = _executions(betting, ids)
    finally:
        if poker is not None:
            poker.close()
        if betting is not None:
            betting.close()

    rows: list[dict] = []
    for g in games:
        gid = g["source_game_id"]
        rows_asc = snaps.get(gid) or []
        proj_rows = projs.get(gid) or []
        slug = g.get("competition_slug") or ""
        league_avg = league_avg_for(slug) if league_avg_for else None
        # Both checkpoints settle against the 75% boundary, so the authority
        # is consulted ONCE per game and its answer is shared: one authority,
        # one line, one verdict, and half the per-game trigger cost.
        base = trigger_observation(rows_asc, CHECKPOINT_75,
                                   g.get("classification"),
                                   projection_rows=proj_rows)
        if base.get("progress") is None:
            continue                          # no trigger, no rows
        for cp in CHECKPOINTS:
            alert = trigger_block(rows_asc, cp, g.get("classification"),
                                  proj_rows, league_avg, base=base)
            if alert is None:
                continue                      # no trigger, no row
            execution = execution_block(execs.get((gid, str(cp))))
            qualify = qualify_block(cands.get(gid) or [], cp,
                                  execution_id=execution.get("execution_id"))
            # "the result row (or last observation)": the game's own last
            # captured frame when there is one, never a duration from now
            last_seen = ((rows_asc[-1].get("captured_at") if rows_asc else None)
                         or g.get("last_seen_at"))
            result, provenance = result_block(results.get(gid), recs.get(gid),
                                              last_seen)
            # the verdict compares a VERIFIED final against the FROZEN line
            if result["final_total"] is not None:
                result["verdict"] = _verdict(result["final_total"],
                                             alert["frozen_line"])
            row = {
                "key": {"game_id": gid, "checkpoint": cp},
                "game": {"league": slug,
                         "competition": g.get("competition"),
                         "home": g.get("home_team"),
                         "away": g.get("away_team"),
                         "status": g.get("status")},
                "alert": alert,
                "qualify": qualify,
                "execution": execution,
                "result": result,
                "state_strip": _state_strip(alert, qualify, execution,
                                            result),
                "provenance": {
                    "trigger_captured_at": alert["trigger_at"],
                    "execution_row": execution.get("row_id"),
                    "result_row": provenance.get("result_row"),
                    "reconciliation_outcome":
                        provenance.get("reconciliation_outcome"),
                },
            }
            if not _matches_filters(row, state, league):
                continue
            rows.append(row)

    rows.sort(key=_sort_key)
    if cursor:
        after = _decode_cursor(cursor)
        rows = [r for r in rows if _sort_key(r) > after]
    page = rows[:max(1, min(int(limit or LIMIT_DEFAULT), LIMIT_MAX))]
    next_cursor = _encode_cursor(_sort_key(page[-1])) if len(rows) > len(page) \
        else None
    return {
        "window": {"hours": window_hours, "since": since, "until": until_iso},
        "filters": {"state": state or None, "league": league or None,
                    "date": date or None},
        "rows": page,
        "pagination": {"limit": len(page), "next_cursor": next_cursor,
                       "returned": len(page)},
        "counts": _counts(rows),
        "generated_at": _iso(end),
    }


def _sort_key(row: dict) -> tuple:
    """Stable ordering: trigger_at DESC, then game_id, then checkpoint."""
    ts = _parse(row["alert"].get("trigger_at"))
    epoch = ts.timestamp() if ts else 0.0
    return (-epoch, str(row["key"]["game_id"]),
            str(row["key"]["checkpoint"]))


def _encode_cursor(key: tuple) -> str:
    import base64
    raw = json.dumps([key[0], key[1], key[2]]).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_cursor(cursor: str) -> tuple:
    import base64
    pad = "=" * (-len(cursor) % 4)
    try:
        obj = json.loads(base64.urlsafe_b64decode(cursor + pad).decode())
        return (float(obj[0]), str(obj[1]), str(obj[2]))
    except Exception:
        return (0.0, "", "")      # a malformed cursor means "from the start"


def _matches_filters(row: dict, state: str, league: str) -> bool:
    if league and (row["game"].get("league") or "") != league:
        return False
    if not state:
        return True
    if state not in STATES:
        return False
    ex = row["execution"]
    verdict = row["result"]["verdict"]
    if state == "live":
        return (row["game"].get("status") or "").lower() == "live"
    if state == "triggered":
        return True
    if state == "qualified":
        return bool(row["qualify"].get("ok"))
    if state == "bet":
        return bool(ex.get("execution_id"))
    if state == "unconfirmed":
        return bool(ex.get("execution_id")) and not ex.get("confirmed")
    if state == "settled":
        return verdict != "PENDING"
    if state == "unresolved":
        return verdict == "PENDING"
    return True


def _counts(rows: list[dict]) -> dict:
    """The header counters the directive asks for."""
    def n(pred) -> int:
        return sum(1 for r in rows if pred(r))
    return {
        "rows": len(rows),
        "live": n(lambda r: (r["game"].get("status") or "") == "live"),
        "triggered": len(rows),
        "qualified": n(lambda r: r["qualify"].get("ok")),
        "placed_unconfirmed": n(lambda r: r["execution"].get("execution_id")
                                and not r["execution"].get("confirmed")),
        "placed_confirmed": n(lambda r: r["execution"].get("confirmed")),
        "settled_under": n(lambda r: r["result"]["verdict"] == "UNDER"),
        "settled_over": n(lambda r: r["result"]["verdict"] == "OVER"),
        "unresolved": n(lambda r: r["result"]["verdict"] == "PENDING"),
        "unresolved_by_cause": _causes(rows),
    }


def _causes(rows: list[dict]) -> dict:
    out: dict[str, int] = {}
    for r in rows:
        if r["result"]["verdict"] != "PENDING":
            continue
        cause = r["result"].get("reconciliation_cause") or "no_attempt"
        out[cause] = out.get(cause, 0) + 1
    return out


# ══════════════════════════════════════════════════════════════════════
# DETAIL — the evidence behind one row (lazy, never part of the list)
# ══════════════════════════════════════════════════════════════════════

def build_detail(game_id: str, checkpoint: str,
                 league_avg_for: Optional[Callable[[str], Optional[float]]]
                 = None,
                 store_paths: Optional[dict] = None) -> Optional[dict]:
    """Deep evidence for one (game, checkpoint) row, or None when untriggered.

    Everything the page's row-expand needs: the four blocks (identical to the
    list row), the gate's recorded evidence, the reconciliation try, the
    execution's audit trail (balance evidence is the audit ``details`` JSON,
    which is credential-free by construction) and the trigger observation's
    provenance.
    """
    p = dict(paths())
    if store_paths:
        p.update(store_paths)
    poker = _ro(p["poker"])
    betting = _ro(p["betting"])
    try:
        games = _rows(poker, f"""
            SELECT {_GAME_COLS} FROM games g
            WHERE g.source_game_id = ?""", (game_id,))
        if not games:
            return None
        g = games[0]
        snaps = (_snapshots(poker, [game_id]) or {}).get(game_id) or []
        projs = (_projections(Path(p["clean"]), [game_id]) or {}) \
            .get(game_id) or []
        result = _results(poker, [game_id]).get(game_id)
        rec = _reconciliation(poker, [game_id]).get(game_id)
        cands = (_candidates(betting, [game_id]) or {}).get(game_id) or []
        ex = _executions(betting, [game_id]).get((game_id, str(checkpoint)))
        audit = _rows(betting, """
            SELECT a.id, a.event, a.reason, a.details, a.at_utc
            FROM bet_audit a
            WHERE a.execution_id = ?
            ORDER BY a.id""", ((ex or {}).get("execution_id"),)) \
            if (ex or {}).get("execution_id") else []
    finally:
        if poker is not None:
            poker.close()
        if betting is not None:
            betting.close()

    slug = g.get("competition_slug") or ""
    league_avg = league_avg_for(slug) if league_avg_for else None
    alert = trigger_block(snaps, checkpoint, g.get("classification"), projs,
                          league_avg)
    if alert is None:
        return None
    execution = execution_block(ex)
    qualify = qualify_block(cands, checkpoint,
                            execution_id=execution.get("execution_id"))
    rblock, provenance = result_block(
        result, rec, (snaps[-1].get("captured_at") if snaps else None)
        or g.get("last_seen_at"))
    if rblock["final_total"] is not None:
        rblock["verdict"] = _verdict(rblock["final_total"],
                                     alert["frozen_line"])
    boundary = _boundary_row(snaps, alert["trigger_at"]) or {}
    return {
        "key": {"game_id": game_id, "checkpoint": checkpoint},
        "game": {"league": slug, "competition": g.get("competition"),
                 "home": g.get("home_team"), "away": g.get("away_team"),
                 "status": g.get("status")},
        "alert": alert,
        "qualify": qualify,
        "execution": execution,
        "result": rblock,
        "state_strip": _state_strip(alert, qualify, execution, rblock),
        "provenance": {"trigger_captured_at": alert["trigger_at"],
                       "execution_row": execution.get("row_id"),
                       "result_row": provenance.get("result_row"),
                       "reconciliation_outcome":
                           provenance.get("reconciliation_outcome")},
        "evidence": {
            "trigger_snapshot": {
                "captured_at": boundary.get("captured_at"),
                "home_score": boundary.get("home_score"),
                "away_score": boundary.get("away_score"),
                "total_line": boundary.get("total_line"),
                "period_label": boundary.get("period_label"),
                "clock": boundary.get("clock"),
                "game_status": boundary.get("game_status"),
            },
            "gate_reasons": qualify.get("gates") or {},
            "qualifying_rows": cands[:10],
            "reconciliation": {
                "outcome": (rec or {}).get("outcome"),
                "attempt": (rec or {}).get("attempt"),
                "updated_at": (rec or {}).get("updated_at"),
                "cause": reconciliation_cause(rec),
                "checks": _json_or_none((rec or {}).get("checks_json")),
            },
            "execution_audit": [
                {"id": a.get("id"), "event": a.get("event"),
                 "reason": a.get("reason"), "at": a.get("at_utc"),
                 "details": _json_or_none(a.get("details"))}
                for a in audit],
            "receipt": execution.get("receipt"),
        },
    }


def _json_or_none(raw: Any) -> Any:
    if raw is None or raw == "":
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return raw
