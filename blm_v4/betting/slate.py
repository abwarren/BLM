"""THE LIVE SLATE — every live game, its distance to the auto-bet gate.

One deep call — ``build_slate()`` — returns, for every game captured in the
last ``lookback_s``, the numbers the fast lane's own gate reads and the
verdict each leg gives. Nothing here decides or places anything: it is the
engine's evaluation, exposed.

Every leg is computed by ``blm_v4.betting.fast_lane.legs`` — the SAME
function the served ``under_alert_exec_armed`` flag composes — so the table
can never drift from what auto-bet actually enforces.

READ-ONLY: both connections are opened ``mode=ro``.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Optional

from blm_v4 import trade_window as TW
from blm_v4.betting.fast_lane import legs, first_refusal
from blm_v4.betting import market_heat
from blm_v4.pace_projector import trajectory_projection

#: rows older than this are not "the slate" any more
DEFAULT_LOOKBACK_S = 120.0
#: how long one built slate is reused (the page polls faster than this)
CACHE_S = 3.0
#: the collector's tick-time slate (operator directive 2026-11-30).  Written
#: by blm_v4.collector from the rows IT just captured, so the board is as
#: fresh as the DOM/feed cadence instead of the clean DB's write order.  A
#: file younger than this is served INSTEAD of a DB rebuild; older means the
#: collector is not publishing, and the DB path takes over.
LIVE_SLATE_MAX_AGE_S = 60.0
LIVE_SLATE_REL = Path("blm_v4") / "state" / "live_slate.json"


def _live_slate_rows(prod_db: Path) -> Optional[dict]:
    """The collector's published slate rows, or None when untrustworthy.

    The file is next to the database it belongs to (both live under the data
    root), so a server pointed at another root -- a test fixture -- never
    picks up the production snapshot by accident.
    """
    path = Path(prod_db).parent / LIVE_SLATE_REL
    try:
        age = time.time() - path.stat().st_mtime
    except OSError:
        return None
    if age > LIVE_SLATE_MAX_AGE_S:
        return None
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    games = data.get("games") if isinstance(data, dict) else None
    if not isinstance(games, list):
        return None
    rows: list[dict] = []
    for g in games:
        if not isinstance(g, dict):
            continue
        gid = str(g.get("source_game_id") or "")
        if not gid:
            continue
        line = g.get("live_total_line")
        rows.append({
            # same key shape as _live_rows(), so the gate maths below is shared
            "obs_id": None,
            "source_game_id": gid,
            "captured_at": g.get("captured_at"),
            "total_points": g.get("total_points"),
            "progress_pct": g.get("progress_pct"),
            "required_pts_per_min": g.get("required_pts_per_min"),
            "actual_pts_per_min": g.get("actual_pts_per_min"),
            "live_total_line": line,
            "under_price": g.get("under_price"),
            "remaining_game_minutes": g.get("remaining_game_minutes"),
            "classification": g.get("classification"),
            "status": "VALID",
            "market_captured_at": g.get("market_captured_at"),
            "terminal": 0,
            "home_team": g.get("home"),
            "away_team": g.get("away"),
            "game_status": "live",
            # the collector hands over the projection it just computed, so z
            # = line - projected_final is available without the clean DB
            "proj_line": line,
            "proj_final": g.get("projected_final_total"),
            "period_label": g.get("period_label"),
            "_competition_slug": (g.get("competition_slug") or None),
            "_source_url": (g.get("source_url") or None),
        })
    return {"generated_at": data.get("generated_at"),
            "age_s": round(age, 1), "rows": rows}

_cache: dict = {}
_cache_lock = threading.Lock()
#: One build per key at a time.  A TTL cache alone does not protect the cold
#: window: a 2 s poll against a multi-minute build stacked 40 concurrent full
#: scans in blm-server (2026-11-26), starving /api/v4/status past its 8 s
#: client abort.  Waiters take the leader's result rather than rebuilding.
_inflight: dict = {}
_inflight_lock = threading.Lock()


def _ro(path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout=5000")
    return con


def _pace_reference(prod_db: Path) -> dict:
    from blm_v4.live_analytics.competition_pace import competition_pace_reference
    con = _ro(prod_db)
    try:
        return competition_pace_reference(con) or {}
    finally:
        con.close()


def _slugs(prod_db: Path, game_ids: list[str]) -> dict:
    """source_game_id -> competition_slug (the traded/universe key)."""
    if not game_ids:
        return {}
    out: dict = {}
    con = _ro(prod_db)
    try:
        marks = ",".join("?" * len(game_ids))
        for r in con.execute(
                f"""SELECT source_game_id, competition_slug FROM games
                     WHERE source_game_id IN ({marks})""", game_ids):
            out[str(r["source_game_id"])] = r["competition_slug"]
    except sqlite3.Error:
        pass
    finally:
        con.close()
    return out


def _val(row, key):
    """Read a column from either a dict row or a sqlite3.Row (absent -> None)."""
    try:
        return row[key]
    except (KeyError, IndexError):
        return None


def _live_rows(clean_db: Path, lookback_s: float) -> list:
    """The newest row per game captured within the lookback.

    Bounded by id (append-only) like the fast lane's own query, so this stays
    cheap on a 6 GB table while the collector writes into it.
    """
    since = time.strftime("%Y-%m-%dT%H:%M:%S",
                          time.gmtime(time.time() - lookback_s))
    con = _ro(clean_db)
    try:
        max_id = con.execute("SELECT MAX(id) FROM clean_observations").fetchone()[0] or 0
        window = 20000          # ~10 min of capture; the lookback filters below
        rows = list(con.execute(
            """SELECT o.id AS obs_id, o.source_game_id, o.captured_at, o.total_points,
                      o.progress_pct, o.required_pts_per_min,
                      o.actual_pts_per_min, o.live_total_line, o.under_price,
                      o.remaining_game_minutes, o.classification, o.status,
                      o.market_captured_at, o.terminal,
                      g.home_team, g.away_team, g.status AS game_status,
                      p.live_total_line AS proj_line,
                      p.projected_final_total AS proj_final,
                      p.period_label
                 FROM clean_observations o
                 LEFT JOIN clean_games g ON g.source_game_id = o.source_game_id
                 LEFT JOIN clean_projections p
                        ON p.source_game_id = o.source_game_id
                       AND p.captured_at = o.captured_at
                       AND p.observation_id = o.id
                WHERE o.id >= ?
                  AND o.captured_at >= ?
                  AND o.status = 'VALID'
                  AND (o.terminal IS NULL OR o.terminal = 0)
                ORDER BY o.captured_at DESC
                LIMIT 3000""", (max_id - window, since)))
    finally:
        con.close()
    newest: dict = {}
    for r in rows:                       # newest first -> first wins
        newest.setdefault(r["source_game_id"], r)
    return list(newest.values())


def _band(progress: Optional[float]) -> str:
    if progress is None:
        return "unknown"
    if progress < TW.TRADE_MIN_PROGRESS_PCT:
        return "below"
    if progress > TW.TRADE_MAX_PROGRESS_PCT:
        return "above"
    return "in"


def _eta_to_band_min(progress: Optional[float], left_min: Optional[float]) -> Optional[float]:
    """Minutes until the game REACHES the band, at its own observed rate.

    Progress is elapsed/total, so the remaining fraction of the game * the
    clock still to play is the time to 75 %; only meaningful below the band.
    """
    if progress is None or left_min is None or left_min <= 0:
        return None
    if progress >= TW.TRADE_MIN_PROGRESS_PCT:
        return 0.0
    total = left_min / (1.0 - progress / 100.0) if progress < 100 else left_min
    return round(max(0.0, total) * (TW.TRADE_MIN_PROGRESS_PCT - progress) / 100.0, 1)


def _source_urls(prod_db: Path, ids: list) -> dict:
    """game_id -> the collector's own PokerBet URL (the only guaranteed-correct link)."""
    if not ids:
        return {}
    out: dict = {}
    con = _ro(prod_db)
    try:
        marks = ",".join("?" * len(ids))
        for row in con.execute(
                f"SELECT source_game_id, source_url FROM games "
                f"WHERE source_game_id IN ({marks})", list(ids)):
            if row["source_url"]:
                out[str(row["source_game_id"]).split("#")[0]] = row["source_url"]
    except Exception:
        return {}
    finally:
        con.close()
    return out


def build_slate(prod_db, clean_db, lookback_s: float = DEFAULT_LOOKBACK_S) -> dict:
    prod_db, clean_db = Path(prod_db), Path(clean_db)
    live = _live_slate_rows(prod_db)
    if live is not None:
        rows = live["rows"]
        source = "live"
    else:
        rows = _live_rows(clean_db, lookback_s)
        source = "db"
    # Market vs TRAJECTORY model (operator decision 2026-12-01, superseding the
    # morning's market-vs-fair switch): the slate's z standardises
    # line - trajectory_projection(total, observed pace, remaining) against the
    # trajectory bucket in deviation_residuals -- the same residual the batch
    # records.  The clean row's stored projected_final_total is the FAIR total,
    # a DIFFERENT model; feeding it to this bucket read about +2.5 on every game
    # (2026-11-30 audit).  Undefined trajectory (no remaining time / no pace) ->
    # z is None, exactly as the batch leaves it -- never a fair-total stand-in.
    rows = [dict(r) for r in rows]
    for r in rows:
        r["proj_final"] = trajectory_projection(
            r["total_points"], r["actual_pts_per_min"],
            r["remaining_game_minutes"])
    ids = [r["source_game_id"] for r in rows]
    slugs = {r["source_game_id"]: _val(r, "_competition_slug") for r in rows
             if _val(r, "_competition_slug")}
    missing = [i for i in ids if i not in slugs]
    if missing:
        slugs.update(_slugs(prod_db, missing))
    urls = {r["source_game_id"]: _val(r, "_source_url") for r in rows
            if _val(r, "_source_url")}
    missing_urls = [i for i in ids if i not in urls]
    if missing_urls:
        urls.update(_source_urls(prod_db, missing_urls))
    pace = _pace_reference(prod_db)
    now = time.time()
    # the global guardrail: one verdict for the whole market this pass
    # (copy: the module caches this dict, so the history must not be written
    # into the object every other caller reads)
    heat = dict(market_heat.state(prod_db, clean_db, now))
    heat_tripped = bool(heat.get("tripped"))
    heat_reason = (f"market_heat:{heat.get('reason') or 'unders_beaten'}"
                   if heat_tripped else None)
    # the strip beside the banner: the same OVER share, one row per UTC day.
    # Only the slate pays for it — the lane reads state() alone, every 3 s.
    # The live path skips it: it is a daily display strip, and the operator's
    # 2026-11-30 directive is that presentation may be traded for a lighter,
    # faster board (the banner verdict itself still comes from state()).
    if heat.get("enabled") and source == "db":
        heat["history"] = market_heat.history(prod_db, clean_db, now=now)

    games = []
    for r in rows:
        gid = r["source_game_id"]
        slug = slugs.get(gid)
        avg = (pace.get(slug or "") or {}).get("avg_pace")
        req, act = r["required_pts_per_min"], r["actual_pts_per_min"]
        price = r["under_price"]
        # the gate's OWN ratio (trade_pace_ratio), never a second formula:
        # required pace / competition league-average pace
        ratio = TW.trade_pace_ratio(req, avg)
        leg = legs(required_pace=req, avg_pace=avg, actual_pace=act,
                   progress_pct=r["progress_pct"], total_points=r["total_points"],
                   under_odds=price, competition_slug=slug,
                   entry_line=r["live_total_line"], open_line=None,
                   league_avg_line=None,
                   captured_at=r["captured_at"],
                   market_captured_at=r["market_captured_at"])
        refusal = first_refusal(leg)
        if heat_tripped:
            leg = dict(leg)
            leg["market_heat"] = heat.get("reason") or "unders_beaten"
            refusal = heat_reason
        band = _band(r["progress_pct"])
        # "on track" = the pace/price legs it CAN be judged on already pass, so
        # entering the band is the only thing left.  This is the number the
        # operator watches: a below-band game at ratio 1.09 is a candidate in
        # waiting, not a refusal.
        # "on track" must mean WILL FIRE on band entry, so every leg that does
        # not depend on being in the band has to pass — including shortfall,
        # which a pace-only test let through (a 1.13/0.35 game read as on track
        # and would have been refused the moment it entered).
        on_track = bool(
            ratio is not None and ratio > TW.TRADE_MIN_PACE_RATIO
            and price is not None and float(price) >= TW.TRADE_EXEC_MIN_PRICE
            and not leg.get("competition") and not leg.get("shortfall")
            and not leg.get("price") and not leg.get("score"))
        on_track = on_track and not heat_tripped
        games.append({
            "game_id": gid,
            "home": r["home_team"], "away": r["away_team"],
            "competition": slug, "classification": r["classification"],
            "captured_at": r["captured_at"],
            "age_s": round(now - time.mktime(time.strptime(
                r["captured_at"][:19], "%Y-%m-%dT%H:%M:%S")) + time.timezone, 1),
            "progress_pct": r["progress_pct"],
            "total_points": r["total_points"],
            "required_pace": req, "actual_pace": act,
            "avg_pace": avg,
            "ratio": round(ratio, 4) if ratio is not None else None,
            "need": round(TW.TRADE_MIN_PACE_RATIO - ratio, 4) if ratio is not None else None,
            "shortfall": (round(float(req) - float(act), 3)
                          if (req is not None and act is not None) else None),
            **_z_block(clean_db, r),
            "source_url": urls.get(gid),
            "url": urls.get(gid),
            "price": price,
            "line": r["live_total_line"],
            "line_age_s": TW.line_age_seconds(r["captured_at"],
                                              r["market_captured_at"]),
            "left_min": r["remaining_game_minutes"],
            "band": band,
            "eta_band_min": _eta_to_band_min(r["progress_pct"], r["remaining_game_minutes"]),
            "armed": refusal is None,
            "on_track": on_track,
            "refusal": refusal,
            "legs": leg,
        })

    # closest-to-arming first: in band (by pace ratio), then below band (the
    # games that can still enter it, nearest first), then everything else
    def _key(g):
        rank = 0 if g["band"] == "in" else (1 if g["band"] == "below" else 2)
        if rank == 0:
            return (rank, -(g["ratio"] if g["ratio"] is not None else -1))
        if rank == 1:
            return (rank, -(g["progress_pct"] or 0))
        return (rank, -(g["progress_pct"] or 0))

    games.sort(key=_key)
    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "lookback_s": lookback_s,
        # where these rows came from: the collector's own tick (live, no DB
        # read) or a rebuild from blm_metrics_clean.db (fallback)
        "source": source,
        "live_slate": ({"generated_at": live.get("generated_at"),
                        "age_s": live.get("age_s")} if live is not None else None),
        "gate": {
            "band": [TW.TRADE_MIN_PROGRESS_PCT, TW.TRADE_MAX_PROGRESS_PCT],
            "min_points": TW.TRADE_MIN_SCORED_POINTS,
            "pace_ratio": TW.TRADE_MIN_PACE_RATIO,
            "shortfall_margin": TW.SHORTFALL_MARGIN,
            "shortfall_enabled": bool(TW.TRADE_SHORTFALL_ENABLED),
            "max_line_age_s": TW.TRADE_MAX_LINE_AGE_S,
            "market_heat": heat,
            "price_floor": TW.TRADE_EXEC_MIN_PRICE,
            "signal_price_floor": TW.TRADE_MIN_UNDER_PRICE,
            "excluded_competitions": list(TW.TRADE_EXCLUDED_COMPETITIONS or []),
        },
        "counts": {
            "games": len(games),
            "in_band": sum(1 for g in games if g["band"] == "in"),
            "below": sum(1 for g in games if g["band"] == "below"),
            "above": sum(1 for g in games if g["band"] == "above"),
            "armed": sum(1 for g in games if g["armed"]),
        },
        "games": games,
    }


def _live_z_for(clean_db: Path, r) -> float | None:
    """The live deviation z for one slate row (display statistic)."""
    return _z_block(clean_db, r).get("z")


def _z_block(clean_db: Path, r) -> dict:
    """``z`` + provenance for one slate row.

    The board must show the number the RUNTIME grades, not a cousin of it:
    same model (trajectory, ``fair=False``), same period key (``proj_period``,
    which is the projection row's period — ``period_label`` is the snapshot's
    and lands in a different bucket), and the same repeated-value guard.  A
    value the lane would refuse is shown as unavailable WITH a reason instead
    of as a number, because a blank is what hid the 4.988 defect for four
    weeks.
    """
    out = {"z": None, "z_source": None, "z_band": None, "z_reason": None}

    def _get(name, dflt=None):
        try:
            return r[name]
        except (KeyError, IndexError, TypeError):
            return dflt

    try:
        from blm_v4.betting import live_z as _lz
        res = _lz.z_for(str(clean_db),
                        live_total_line=(r["proj_line"]
                                         if r["proj_line"] is not None
                                         else r["live_total_line"]),
                        projected_final_total=r["proj_final"],
                        classification=r["classification"],
                        fair=False,
                        progress_pct=r["progress_pct"],
                        period_label=_get("proj_period", _get("period_label")),
                        captured_at=r["captured_at"])
        if not res or res.get("z") is None:
            out["z_reason"] = "NO_BENCHMARK" if res else "NO_PROJECTION"
            return out
        z = res.get("z")
        gid = str(_get("source_game_id") or "")
        if _lz.is_degenerate(z, gid):
            out.update(z_reason="DEGENERATE_Z")
            return out
        out.update(z=z, z_source="live_trajectory",
                   z_band=_band_for(z))
        return out
    except Exception:
        out["z_reason"] = "Z_UNAVAILABLE"
        return out


def _band_for(z):
    """Which bracket a z lands in, from the default floors (display only)."""
    try:
        from blm_v4.betting import classes as _classes
        return _classes.z_band(z, (), dict(_classes.DEFAULTS))
    except Exception:
        return None


def cached_slate(prod_db, clean_db, lookback_s: float = DEFAULT_LOOKBACK_S) -> dict:
    """``build_slate`` with a short TTL and single-flight (one build per key)."""
    key = (str(prod_db), str(clean_db), lookback_s)
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < CACHE_S:
            return hit[1]

    # Only one thread may build a given key.  Everyone else waits on that
    # thread's Event and reads its result/error instead of starting a scan.
    with _inflight_lock:
        leader = _inflight.get(key)
        if leader is not None:
            done, box = leader
        else:
            done, box = threading.Event(), {}
            _inflight[key] = (done, box)
            leader = None

    if leader is not None:
        if not done.wait(timeout=600) or "error" in box:
            # A stuck leader must not freeze waiters forever; fall back to a
            # build of our own rather than hanging the poll indefinitely.
            return build_slate(prod_db, clean_db, lookback_s)
        return box["value"]

    data = None
    try:
        data = build_slate(prod_db, clean_db, lookback_s)
    except BaseException as exc:
        with _inflight_lock:
            box["error"] = exc
        raise
    else:
        with _cache_lock:
            _cache[key] = (time.time(), data)
        return data
    finally:
        box["value"] = data if "error" not in box else None
        done.set()
        with _inflight_lock:
            if _inflight.get(key) is not None:
                del _inflight[key]
