"""COHORT PERFORMANCE — the measured input the bet-class brackets read.

Rebuilds ``cohort_perf`` from the decision ledger (``bet_candidates``) settled against
the pokerbet finals, so the bracket a cohort earns is derived from what actually
happened, not from what the cohort was designed to do.

Two bases, both stored:

* ``marginal``  — each game is credited to the STRICTEST cohort it clears (the same
  rule ``trade_cohorts.resolve_cohort`` names).  This is the honest per-cohort view:
  a rung only owns the games it uniquely adds, so it cannot inherit a stricter rung's
  wins.  The live bracket reads this one by default.
* ``cumulative`` — every cohort a game clears is credited.  Kept because it matches
  the historical cohort pulls and answers "how did the rung look as a filter".

READ-ONLY on ``blm_pokerbet.db``; writes only ``cohort_perf`` in the betting DB.
One row per (cohort, basis, window).  Never raises into the caller: a broken refresh
leaves the previous window in place.
"""
from __future__ import annotations

import datetime as _dt
import math
import os
import sqlite3
from typing import Any, Optional

from . import classes as _classes
from .. import trade_cohorts as _tc


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _f(v) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _legs_ok(leg: dict, *, progress, points, pace, shortfall, price,
             z=None) -> bool:
    lo, hi = leg["progress_min"], leg["progress_max"]
    if progress is None or not (lo <= progress <= hi):
        return False
    if points is None or points < leg["total_points_min"]:
        return False
    if pace is None or pace <= leg["pace_ratio"]:
        return False
    if shortfall is not None and shortfall < leg["shortfall"]:
        return False
    if price is None or price < leg["under_price"]:
        return False
    z_min = leg.get("z_min")
    if z_min is not None and (z is None or z < z_min):
        return False
    return True


def cohort_of(row: dict) -> Optional[str]:
    """The MAXIMUM (strictest) cohort this row clears, or None."""
    for code in _tc.COHORT_ORDER:
        if _legs_ok(_tc.cohort_legs(code), progress=_f(row.get("progress_pct")),
                    points=_f(row.get("total_points")),
                    pace=_f(row.get("pace_ratio")),
                    shortfall=_f(row.get("shortfall")),
                    price=_f(row.get("price")),
                    z=_f(row.get("z_score"))):
            return code
    return None


def measure(db_path: str, pokerbet_db: str, *, window_days: int = 30,
            basis: str = "marginal", cfg: Optional[dict] = None,
            now: Optional[_dt.datetime] = None) -> list[dict]:
    """Measure every cohort over the trailing window and return the verdict rows."""
    now = now or _dt.datetime.now(_dt.timezone.utc)
    cut = (now - _dt.timedelta(days=int(window_days))).strftime("%Y-%m-%dT%H:%M:%S")
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA query_only=1")
        rows = conn.execute(
            """SELECT game_id, at_utc, progress_pct, total_points, pace_ratio,
                      shortfall, line, price, z_score
                 FROM bet_candidates
                WHERE replace(at_utc,'T',' ') >= replace(?,'T',' ')
                ORDER BY at_utc""", (cut,)).fetchall()
    finally:
        conn.close()

    # one row per game: the FIRST qualifying decision of that game
    first: dict[str, dict] = {}
    for gid, at, prog, pts, pace, sf, line, price, z in rows:
        g = str(gid)
        if g in first:
            continue
        first[g] = dict(game_id=g, at_utc=at, progress_pct=prog, total_points=pts,
                        pace_ratio=pace, shortfall=sf, line=line, price=price,
                        z_score=z)
    if not first:
        return []

    finals: dict[str, float] = {}
    if os.path.exists(pokerbet_db):
        pb = sqlite3.connect(f"file:{pokerbet_db}?mode=ro", uri=True)
        try:
            pb.execute("PRAGMA query_only=1")
            for gid, ft in pb.execute(
                    "SELECT source_game_id, MAX(final_total) FROM game_results "
                    "WHERE final_result_status='OK' GROUP BY source_game_id"):
                finals[str(gid).split("#")[0]] = ft
        finally:
            pb.close()

    tally: dict[str, list[int]] = {c: [0, 0] for c in _tc.COHORTS}  # wins, n
    priced: dict[str, list[float]] = {c: [] for c in _tc.COHORTS}
    for g, r in first.items():
        ft = finals.get(g)
        if ft is None or r["line"] is None or r["price"] is None:
            continue
        under = ft < r["line"]
        for code in _tc.COHORT_ORDER:
            if not _legs_ok(_tc.cohort_legs(code), progress=_f(r["progress_pct"]),
                            points=_f(r["total_points"]),
                            pace=_f(r["pace_ratio"]),
                            shortfall=_f(r["shortfall"]), price=_f(r["price"]),
                            z=_f(r.get("z_score"))):
                continue
            tally[code][1] += 1
            tally[code][0] += int(under)
            priced[code].append((r["price"] - 1.0) if under else -1.0)
            if basis == "marginal":
                break

    cfg = cfg or _classes.config_from(lambda k: None)
    out: list[dict] = []
    for code in _tc.COHORT_ORDER:
        wins, n = tally[code]
        wr = (100.0 * wins / n) if n else None
        roi = (100.0 * sum(priced[code]) / n) if n else None
        # the bracket is decided on win rate + sample, at the cohort's own floor price
        floor_price = _tc.COHORTS[code]["price"]
        verdict = ({"bet_class": _classes.BASE, "units": 1.0, "refusal": _classes.R_NO_PERF}
                   if wr is None else
                   _classes.classify(cohort=code, wins=wins, n=n, price=floor_price,
                                     cfg={**cfg, "bet_class_floor_enabled": 0}))
        out.append(dict(cohort_code=code, basis=basis,
                        window_start=cut, window_end=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        n=n, wins=wins, wr=wr,
                        wr_lb=_classes.wilson_lb(wins, n), roi=roi,
                        bracket=verdict["bet_class"], units=verdict["units"],
                        computed_at=_now_iso()))
    return out


def persist(db_path: str, rows: list[dict]) -> int:
    """Replace the rollup for the basis/window and return the row count written."""
    if not rows:
        return 0
    basis = rows[0]["basis"]
    conn = sqlite3.connect(db_path)
    try:
        with conn:
            # one live window per basis: a refresh REPLACES the rollup, it does not
            # accumulate a row set per second of window_start
            conn.execute("DELETE FROM cohort_perf WHERE basis=?", (basis,))
            conn.executemany(
                """INSERT OR REPLACE INTO cohort_perf
                   (cohort_code, basis, window_start, window_end, n, wins, wr, wr_lb,
                    roi, bracket, units, computed_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                [(r["cohort_code"], r["basis"], r["window_start"], r["window_end"],
                  r["n"], r["wins"], r["wr"], r["wr_lb"], r["roi"], r["bracket"],
                  r["units"], r["computed_at"]) for r in rows])
    finally:
        conn.close()
    return len(rows)


def measure_z_archive(metrics_db: str, pokerbet_db: str, *,
                      window_days: int = 30, basis: str = "marginal",
                      cfg: Optional[dict] = None,
                      now: Optional[_dt.datetime] = None) -> Optional[dict]:
    """TC-Z measured from the ARCHIVE, because the ledger never captured z.

    ``clean_observations.z_score`` is NULL throughout; the stored fair-vs-market z
    lives only in ``deviation_residuals``.  This reproduces the rule exactly as it
    was measured: first observation per game with z >= 2.0 in the 75-92 band, a
    price at or above the cohort floor, at least 70 points on the board, and a
    market snapshot no older than 120 s.  Settlement uses the same OK finals.
    Returns None when the archive is unavailable, so the cohort simply stays
    unmeasured rather than inventing a number.
    """
    if not (os.path.exists(metrics_db) and os.path.exists(pokerbet_db)):
        return None
    now = now or _dt.datetime.now(_dt.timezone.utc)
    cut = (now - _dt.timedelta(days=int(window_days))).strftime("%Y-%m-%dT%H:%M:%S")
    mc = sqlite3.connect(f"file:{metrics_db}?mode=ro", uri=True)
    try:
        mc.execute("PRAGMA query_only=1")
        rows = mc.execute(
            """SELECT d.source_game_id, d.captured_at, d.z_score, d.live_total_line,
                      d.progress_pct, o.under_price, o.market_captured_at, o.total_points
                 FROM deviation_residuals d
                 JOIN clean_observations o ON o.id = d.observation_id
                WHERE d.z_score >= 2.0 AND d.progress_pct >= 75.0
                  AND d.progress_pct <= 92.0 AND o.under_price >= 1.60
                  AND o.total_points >= 70
                  AND replace(d.captured_at,'T',' ') >= replace(?,'T',' ')
                ORDER BY d.captured_at""", (cut,)).fetchall()
    except sqlite3.Error:
        return None
    finally:
        mc.close()
    first: dict[str, tuple] = {}
    for gid, ts, z, line, prog, price, mts, pts in rows:
        g = str(gid).split("#")[0]
        if g not in first or ts < first[g][0]:
            first[g] = (ts, z, line, prog, price, mts)
    if not first:
        return None
    finals: dict[str, float] = {}
    pb = sqlite3.connect(f"file:{pokerbet_db}?mode=ro", uri=True)
    try:
        pb.execute("PRAGMA query_only=1")
        # A malformed page raises MID-SCAN (2026-12-01: `database disk image is
        # malformed` on game_results).  The docstring promises None when the
        # archive is unavailable, and a partially-read finals map would settle
        # only the games whose pages happened to be intact -- an under-settled
        # measurement that looks authoritative.  Refuse the whole thing.
        scanned = []
        for gid, ft in pb.execute(
                "SELECT source_game_id, MAX(final_total) FROM game_results "
                "WHERE final_result_status='OK' GROUP BY source_game_id"):
            scanned.append((gid, ft))
        for gid, ft in scanned:
            finals[str(gid).split("#")[0]] = ft
    except sqlite3.Error:
        return None
    finally:
        pb.close()
    wins = n = 0
    for g, (ts, z, line, prog, price, mts) in first.items():
        ft = finals.get(g)
        if ft is None or line is None:
            continue
        if mts:
            try:
                lag = (_dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
                       - _dt.datetime.fromisoformat(mts.replace("Z", "+00:00")))
                if lag.total_seconds() > 120.0:
                    continue
            except ValueError:
                continue
        n += 1
        wins += int(ft < line)
    if not n:
        return None
    wr = 100.0 * wins / n
    # the SAME rules every other cohort gets: sample floor, then the brackets
    verdict_cfg = cfg or _classes.config_from(lambda k: None)
    klass, units, _capped = _classes.bracket_for(wr, n, verdict_cfg)
    return dict(cohort_code="TC-Z", basis=basis, window_start=cut,
                window_end=now.strftime("%Y-%m-%dT%H:%M:%SZ"), n=n, wins=wins,
                wr=wr, wr_lb=_classes.wilson_lb(wins, n), roi=None,
                bracket=klass, units=float(units), computed_at=_now_iso())


def refresh(db_path: str, pokerbet_db: str, *, window_days: int = 30,
            cfg: Optional[dict] = None, metrics_db: str = "") -> int:
    """Measure BOTH bases and persist them.  Fail-soft: returns 0 on any error.

    The z cohort has no ledger history (the ledger never captured z), so as long as
    its ledger sample is thinner than the configured floor it is measured from the
    archive instead — same games, same settlement, different source column.
    """
    written = 0
    floor_n = int((cfg or _classes.config_from(lambda k: None))["bet_class_min_n"])
    for basis in ("marginal", "cumulative"):
        try:
            rows = measure(db_path, pokerbet_db, window_days=window_days,
                           basis=basis, cfg=cfg)
            written += persist(db_path, rows)
            # the ARCHIVE measurement is its own basis: it must never overwrite the
            # live ledger's TC-Z row, or the forward measurement disappears
            if metrics_db:
                z_row = measure_z_archive(metrics_db, pokerbet_db,
                                          window_days=window_days, basis="archive",
                                          cfg=cfg)
                if z_row is not None:
                    written += persist(db_path, [z_row])
        except Exception:
            continue
    return written
