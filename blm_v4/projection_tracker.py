"""PER-GAME PROJECTION ERROR TRACKER.

The slate shows a projection for every live game.  This module keeps the
projection that was last shown for each game and, once the game settles,
records ``final_total - projected_final``.  That turns "the projection is
calibrated" from a claim into a per-game number the operator can watch:
which games it missed, by how much, and whether the misses are biased in
one direction.

Design constraints (same as the slate):

* READ-ONLY databases.  Both connections are opened ``mode=ro``.
* The tracker itself is a JSON state file next to the collector's
  ``live_slate.json`` — never a new table in a production database.
* A tracker failure must never break the slate: every public call is
  defensive and returns an ``ok: False`` payload instead of raising.
* The projection tracked is the one the board showed: the collector's
  ``projected_final_total`` when the live snapshot is being served, else the
  stored ``clean_projections.projected_final_total``, else the trajectory
  projection (the same fallback the slate uses for z).
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from blm_v4.betting.slate import _live_rows, _live_slate_rows

#: A game that has not been seen for this long and is still live upstream is
#: no longer worth holding in the pending set.
PENDING_MAX_AGE_S = 6 * 3600
#: Settled games retained in the state file (oldest dropped first).
MAX_SETTLED = 300
#: The tracker file, relative to the data root (the directory holding
#: blm_pokerbet.db / blm_metrics_clean.db).
TRACKER_REL = Path("blm_v4") / "state" / "projection_error_tracker.json"

_lock = threading.Lock()


def state_path(prod_db) -> Path:
    return Path(prod_db).parent / TRACKER_REL


def _ro(path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout=5000")
    return con


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {"games": {}}
    if not isinstance(data, dict) or not isinstance(data.get("games"), dict):
        return {"games": {}}
    return data


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, default=str))
    tmp.replace(path)


def _final_total(clean_db: Path, game_id: str) -> Optional[dict]:
    """(final_total, status) for a game, from the clean metrics DB.

    Prefers ``clean_games.final_total``; falls back to the last non-null
    observation total.  ``status`` is the clean_games status so a game that
    is merely between captures is never mistaken for settled.
    """
    con = _ro(clean_db)
    try:
        meta = con.execute(
            "SELECT status, final_total FROM clean_games "
            "WHERE source_game_id = ?", (game_id,)).fetchone()
        status = (meta["status"] if meta else None)
        if meta and meta["final_total"] is not None:
            return {"final_total": float(meta["final_total"]),
                    "status": status}
        row = con.execute(
            "SELECT total_points FROM clean_snapshots "
            "WHERE source_game_id = ? AND total_points IS NOT NULL "
            "ORDER BY captured_at DESC LIMIT 1", (game_id,)).fetchone()
        return {"final_total": (float(row["total_points"]) if row else None),
                "status": status}
    finally:
        con.close()


def _projection(row) -> Optional[float]:
    """The number the board showed for this row."""
    p = row.get("proj_final")
    if p is not None:
        try:
            return float(p)
        except (TypeError, ValueError):
            pass
    # Never invent a projection: no stored value means this game is not
    # tracked for accuracy yet.
    return None


def _progress_bucket(p) -> str:
    if p is None:
        return "unknown"
    if p < 70:
        return "<70%"
    if p < 80:
        return "70-80%"
    if p < 90:
        return "80-90%"
    return "90%+"


def _summary(games: dict) -> dict:
    settled = [g for g in games.values() if g.get("state") == "SETTLED"]
    errs = [g["error"] for g in settled if g.get("error") is not None]
    buckets: dict = {}
    for g in settled:
        if g.get("error") is None:
            continue
        b = g.get("progress_bucket") or "unknown"
        row = buckets.setdefault(b, {"n": 0, "sum_error": 0.0,
                                     "sum_abs": 0.0})
        row["n"] += 1
        row["sum_error"] += g["error"]
        row["sum_abs"] += abs(g["error"])
    for b in buckets.values():
        n = b["n"] or 1
        b["bias"] = round(b["sum_error"] / n, 2)
        b["mae"] = round(b["sum_abs"] / n, 2)
        del b["sum_error"], b["sum_abs"]
    n = len(errs) or 1
    return {
        "tracked": len(games),
        "live": sum(1 for g in games.values() if g.get("state") == "LIVE"),
        "pending_settlement": sum(1 for g in games.values()
                                  if g.get("state") == "PENDING"),
        "settled": len(settled),
        "bias": round(sum(errs) / n, 2) if errs else None,
        "mae": round(sum(abs(e) for e in errs) / n, 2) if errs else None,
        "rmse": (round((sum(e * e for e in errs) / n) ** 0.5, 2)
                 if errs else None),
        "buckets": buckets,
    }


def observe(prod_db, clean_db, now: Optional[float] = None) -> dict:
    """Merge the current live slate into the tracker and settle ended games.

    Returns the same shape the dashboard panel reads:
    ``{ok, generated_at, summary, games: [...]}``.  Newest activity first.
    """
    prod_db, clean_db = Path(prod_db), Path(clean_db)
    now = time.time() if now is None else now
    path = state_path(prod_db)
    with _lock:
        try:
            data = _load(path)
            games: dict = data.setdefault("games", {})
            live = _live_slate_rows(prod_db)
            if live is not None:
                rows = live["rows"]
                source = "live"
            else:
                rows = _live_rows(clean_db, 600.0)
                source = "db"
            seen: set = set()
            for r in rows:
                gid = str(r.get("source_game_id") or "")
                if not gid:
                    continue
                proj = _projection(r)
                if proj is None:
                    continue
                seen.add(gid)
                prev = games.get(gid) or {}
                # A settled game that reappears (id reuse / late capture) is
                # moved back to LIVE only if its projection changed; a final
                # result is immutable otherwise.
                if prev.get("state") == "SETTLED":
                    continue
                games[gid] = {
                    "game_id": gid,
                    "home": r.get("home_team"),
                    "away": r.get("away_team"),
                    "competition": r.get("competition_slug")
                    or r.get("_competition_slug")
                    or prev.get("competition"),
                    "classification": r.get("classification"),
                    "state": "LIVE",
                    "projected_final": round(proj, 2),
                    "total_points": r.get("total_points"),
                    "progress_pct": r.get("progress_pct"),
                    "progress_bucket": _progress_bucket(r.get("progress_pct")),
                    "line": r.get("live_total_line"),
                    "captured_at": r.get("captured_at"),
                    "observed_at": datetime.fromtimestamp(
                        now, timezone.utc).isoformat(),
                }
            # Anything tracked but absent from this snapshot: settle it only
            # when the clean DB says the game has ended, otherwise hold it as
            # PENDING (the collector rotates views and a row can be missing
            # from one tick without the game being over).
            for gid, rec in list(games.items()):
                if gid in seen or rec.get("state") == "SETTLED":
                    continue
                try:
                    fin = _final_total(clean_db, gid)
                except Exception:
                    fin = {"final_total": None, "status": None}
                if (fin.get("status") == "ended"
                        and fin.get("final_total") is not None):
                    err = float(fin["final_total"]) - float(
                        rec["projected_final"])
                    rec.update(
                        state="SETTLED",
                        final_total=round(float(fin["final_total"]), 2),
                        error=round(err, 2),
                        abs_error=round(abs(err), 2),
                        settled_at=datetime.fromtimestamp(
                            now, timezone.utc).isoformat(),
                    )
                else:
                    rec["state"] = "PENDING"
                    age = _age_s(rec.get("observed_at"), now)
                    if age is not None and age > PENDING_MAX_AGE_S:
                        games.pop(gid, None)
            # Bound the file: keep every LIVE/PENDING row, newest settled.
            settled = sorted(
                (g for g in games.values() if g.get("state") == "SETTLED"),
                key=lambda g: g.get("settled_at") or "", reverse=True)
            for old in settled[MAX_SETTLED:]:
                games.pop(old["game_id"], None)
            _write(path, {"generated_at": datetime.fromtimestamp(
                now, timezone.utc).isoformat(), "games": games})
            order = {"LIVE": 0, "PENDING": 1, "SETTLED": 2}
            out_games = sorted(
                games.values(),
                key=lambda g: (order.get(g.get("state"), 9),
                               _neg_key(g.get("captured_at") or "")),
            )
            return {
                "ok": True,
                "source": source,
                "generated_at": datetime.fromtimestamp(
                    now, timezone.utc).isoformat(),
                "summary": _summary(games),
                "games": out_games[:120],
            }
        except Exception as exc:            # never break the dashboard poll
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300],
                    "summary": {}, "games": []}


def _age_s(iso_ts, now: float) -> Optional[float]:
    try:
        dt = datetime.fromisoformat(str(iso_ts).replace("Z", "+00:00"))
        return now - dt.timestamp()
    except (TypeError, ValueError):
        return None


def _neg_key(ts: str):
    """Sort ISO timestamps newest-first without parsing twice."""
    return tuple(-ord(c) for c in ts) if ts else ()
