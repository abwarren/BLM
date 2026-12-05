"""Read-only fixture context for ledger rows: teams, tip-off, final score.

The DB EXPLORER renders up to 200 execution rows per pull.  Resolving the
fixture for each row individually would be 400 round trips across two
databases, so this module answers the whole page with one batched query
per database and hands back a plain ``{game_id: {...}}`` map.

Everything here is READ-ONLY and fail-soft: a missing file, a missing
table or a locked database yields ``{}`` — a context lookup must never
hide the ledger itself.  Fields that do not exist are ``None``, never a
fabricated value.
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

#: The join is deliberately shallow: only what a ledger row needs to be
#: readable by a human (who played, when, and how it finished) plus the
#: canonical PokerBet event URL the board itself supplied for the fixture.
CONTEXT_FIELDS = (
    "home_team", "away_team", "competition",
    "fixture_start_utc", "fixture_start_source",
    "final_home", "final_away", "final_total", "final_result_status",
    "final_result_at", "source_url",
)

_CHUNK = 400          # stay well below SQLite's bound-parameter limit

#: A market line older than this is NOT the line the bet was placed at —
#: the scorecard's own LIVE/STALE boundary (contract 15).  Beyond it the
#: ledger's frozen trigger line is reported instead, labelled as such.
MARKET_LINE_LIVE_S = 300.0


def base_game_id(game_id) -> str:
    """``31412351#i2`` is the second instance of game 31412351 on the board;
    the fixture record is keyed by the base id."""
    return str(game_id or "").split("#", 1)[0]


def _iso_from_epoch(value) -> Optional[str]:
    try:
        return (datetime.fromtimestamp(float(value), tz=timezone.utc)
                .isoformat().replace("+00:00", "Z"))
    except (TypeError, ValueError, OSError):
        return None


def _connect(path: Path) -> Optional[sqlite3.Connection]:
    if not Path(path).exists():
        return None
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn
    except sqlite3.Error:
        return None


def _chunks(items: list[str]) -> Iterable[list[str]]:
    for i in range(0, len(items), _CHUNK):
        yield items[i:i + _CHUNK]


def _placeholders(n: int) -> str:
    return ",".join("?" * n)


def _load_games(clean_db: Path, ids: list[str]) -> dict[str, dict]:
    """Teams + recorded final, keyed by source_game_id (base ids only)."""
    conn = _connect(clean_db)
    if conn is None:
        return {}
    out: dict[str, dict] = {}
    try:
        for chunk in _chunks(ids):
            rows = conn.execute(
                "SELECT source_game_id, home_team, away_team, classification, "
                "       first_seen_at, final_home, final_away, final_total, "
                "       final_result_status "
                f"FROM clean_games WHERE source_game_id IN ({_placeholders(len(chunk))})",
                chunk).fetchall()
            for r in rows:
                out[r["source_game_id"]] = {
                    "home_team": r["home_team"],
                    "away_team": r["away_team"],
                    "competition": r["classification"],
                    "first_seen_at": r["first_seen_at"],
                    "final_home": r["final_home"],
                    "final_away": r["final_away"],
                    "final_total": r["final_total"],
                    "final_result_status": r["final_result_status"],
                }
    except sqlite3.Error:
        return out
    finally:
        conn.close()
    return out


def _load_results(pokerbet_db: Path, ids: list[str]) -> dict[str, dict]:
    """Authoritative recorded final per game (``game_results``, latest row).

    This is the table the result reconciler maintains — 927 of the 935
    games in the ledger carry a result here, against 77 rows anywhere in
    ``clean_games``, so it is the primary stop for a final score.
    """
    conn = _connect(pokerbet_db)
    if conn is None:
        return {}
    out: dict[str, dict] = {}
    try:
        for chunk in _chunks(ids):
            rows = conn.execute(
                "SELECT source_game_id, final_home, final_away, final_total, "
                "       final_result_status, result_at, result_source "
                "FROM game_results "
                f"WHERE source_game_id IN ({_placeholders(len(chunk))}) "
                "ORDER BY id ASC",
                chunk).fetchall()
            for r in rows:                     # later rows win (latest result)
                out[r["source_game_id"]] = {
                    "final_home": r["final_home"],
                    "final_away": r["final_away"],
                    "final_total": r["final_total"],
                    "final_result_status": r["final_result_status"],
                    "result_at": r["result_at"],
                    "result_source": r["result_source"],
                }
    except sqlite3.Error:
        return out
    finally:
        conn.close()
    return out


#: Proven finals recovered from the authoritative eu-swarm results feed by
#: ``scripts/backfill_candidate_finals.py``.  Used ONLY when ``game_results``
#: carries no final for the game (the 2026-11-22 torn tail left the settle
#: workers unable to write, so the qualifying-bet games have no stored final).
#: This is a sidecar of PROVEN results, never a guess from the last snapshot.
FINALS_SIDECAR_NAME = "candidate_finals.json"

_sidecar_cache: dict[tuple, dict] = {}


def _load_sidecar_finals(root: Path) -> dict[str, dict]:
    """``{game_id: final}`` from the results-feed sidecar, or ``{}``.

    Fail-soft and cached by file mtime: a missing or unreadable sidecar must
    never break a ledger read, and the panel polls this every 5 s.
    """
    path = Path(os.environ.get("BLM_CANDIDATE_FINALS_JSON")
                or (Path(root) / FINALS_SIDECAR_NAME))
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {}
    key = (str(path), mtime)
    hit = _sidecar_cache.get(key)
    if hit is not None:
        return hit
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    finals: dict[str, dict] = {}
    for gid, row in (data.get("finals") or {}).items():
        try:
            total = float(row.get("final_total"))
        except (TypeError, ValueError):
            continue
        finals[str(gid)] = {
            "final_home": row.get("final_home"),
            "final_away": row.get("final_away"),
            "final_total": total,
            "final_result_status": "OK",
            "result_at": data.get("generated_at"),
            "result_source": "results_feed_sidecar",
        }
    _sidecar_cache.clear()
    _sidecar_cache[key] = finals
    return finals


def recorded_finals(root, game_ids: Iterable[Optional[str]]) -> dict[str, dict]:
    """Proven final per requested game: ``game_results`` first, sidecar second.

    ``game_results`` is the authoritative store.  A game with no final there
    (the torn-tail window) falls back to the results-feed sidecar, which is
    the same eu-swarm authority the results page uses — not a snapshot-derived
    estimate.  Games with neither are absent rather than invented.
    """
    requested = [str(g) for g in game_ids if g]
    if not requested:
        return {}
    root = Path(root)
    ids = sorted({base_game_id(g) for g in requested})
    pokerbet_db = Path(os.environ.get("BLM_POKERBET_DB")
                       or (root / "blm_pokerbet.db"))
    results = _load_results(pokerbet_db, ids)
    sidecar = _load_sidecar_finals(root)
    by_id: dict[str, dict] = {}
    for gid in ids:
        row = dict(results.get(gid) or {})
        if row.get("final_total") is None:
            fallback = sidecar.get(gid)
            if fallback:
                row = dict(fallback)
        if row.get("final_total") is None:
            continue
        by_id[gid] = row
    return {g: by_id[base_game_id(g)] for g in requested
            if base_game_id(g) in by_id}


def _load_source_urls(pokerbet_db: Path, ids: list[str]) -> dict[str, str]:
    """Canonical PokerBet event URL per game (``games.source_url``).

    Only the URL the board itself published is ever returned.  It is NOT
    derivable from the numeric id: the competition path is part of the URL,
    so a constructed link can silently open a different fixture.
    """
    conn = _connect(pokerbet_db)
    if conn is None:
        return {}
    out: dict[str, str] = {}
    try:
        for chunk in _chunks(ids):
            rows = conn.execute(
                "SELECT source_game_id, source_url FROM games "
                f"WHERE source_game_id IN ({_placeholders(len(chunk))})",
                chunk).fetchall()
            for r in rows:
                url = (r["source_url"] or "").strip()
                if url:
                    out[str(r["source_game_id"])] = url
    except sqlite3.Error:
        return out
    finally:
        conn.close()
    return out


def source_urls(root, game_ids: Iterable[Optional[str]]) -> dict[str, str]:
    """Batched ``{game_id: canonical event URL}`` for ledger rows.

    Same read-only, fail-soft contract as :func:`fixture_context`, but it
    touches ONE table: the betting panels refresh every poll and only need
    the link, not the score join.  Games with no recorded URL are absent —
    the caller renders a plain id rather than guessing a link.
    """
    requested = [str(g) for g in game_ids if g]
    if not requested:
        return {}
    root = Path(root)
    pokerbet_db = Path(os.environ.get("BLM_POKERBET_DB") or (root / "blm_pokerbet.db"))
    ids = sorted({base_game_id(g) for g in requested})
    by_base = _load_source_urls(pokerbet_db, ids)
    out: dict[str, str] = {}
    for gid in requested:
        url = by_base.get(base_game_id(gid))
        if url:
            out[gid] = url
    return out


def _load_start_times(pokerbet_db: Path, ids: list[str]) -> dict[str, float]:
    """Board tip-off per game (BETUAL timer model, epoch seconds)."""
    conn = _connect(pokerbet_db)
    if conn is None:
        return {}
    out: dict[str, float] = {}
    try:
        for chunk in _chunks(ids):
            rows = conn.execute(
                "SELECT source_game_id, game_start_wall FROM betual_game_timers "
                f"WHERE source_game_id IN ({_placeholders(len(chunk))})",
                chunk).fetchall()
            for r in rows:
                if r["game_start_wall"] is not None:
                    out[r["source_game_id"]] = r["game_start_wall"]
    except sqlite3.Error:
        return out
    finally:
        conn.close()
    return out


def fixture_context(root, game_ids: Iterable[Optional[str]]) -> dict[str, dict]:
    """Map every requested ``game_id`` to its fixture fields (see CONTEXT_FIELDS).

    ``root`` is the deployment directory holding ``blm_metrics_clean.db`` and
    ``blm_pokerbet.db`` (``BLM_POKERBET_DB`` still wins for the latter, as the
    rest of the API does).  Keys of the result are the ids as requested, so a
    caller can index with the raw ledger value.
    """
    requested = [str(g) for g in game_ids if g]
    if not requested:
        return {}
    root = Path(root)
    ids = sorted({base_game_id(g) for g in requested})
    clean_db = root / "blm_metrics_clean.db"
    pokerbet_db = Path(os.environ.get("BLM_POKERBET_DB") or (root / "blm_pokerbet.db"))

    games = _load_games(clean_db, ids)
    results = _load_results(pokerbet_db, ids)
    starts = _load_start_times(pokerbet_db, ids)
    urls = _load_source_urls(pokerbet_db, ids)

    base_ctx: dict[str, dict] = {}
    for gid in ids:
        g = games.get(gid) or {}
        res = results.get(gid) or {}
        start_epoch = starts.get(gid)
        start_iso, source = (None, None)
        if start_epoch is not None:
            start_iso, source = _iso_from_epoch(start_epoch), "betual_timer"
        if start_iso is None and g.get("first_seen_at"):
            # Fallback only: first observation, i.e. the collector's first
            # sight of the board — NOT a scheduled tip-off.
            start_iso, source = g["first_seen_at"], "first_seen"
        # game_results is authoritative; clean_games still holds a final for
        # the two games finalized before the reconciler owned that column.
        final_home = res.get("final_home", g.get("final_home"))
        final_away = res.get("final_away", g.get("final_away"))
        final_total = res.get("final_total", g.get("final_total"))
        if final_total is None and final_home is not None and final_away is not None:
            final_total = int(final_home) + int(final_away)
        base_ctx[gid] = {
            "source_url": urls.get(gid),
            "home_team": g.get("home_team"),
            "away_team": g.get("away_team"),
            "competition": g.get("competition"),
            "fixture_start_utc": start_iso,
            "fixture_start_source": source,
            "final_home": final_home,
            "final_away": final_away,
            "final_total": final_total,
            "final_result_status": (res.get("final_result_status")
                                    or g.get("final_result_status")),
            "final_result_at": res.get("result_at"),
        }
    return {gid: base_ctx.get(base_game_id(gid), dict.fromkeys(CONTEXT_FIELDS))
            for gid in requested}


def bet_line_context(root, pairs: Iterable[tuple[Optional[str], Optional[str]]]) -> dict:
    """The MARKET total line in force at each bet, and whether it was live.

    ``pairs`` is ``(game_id, requested_at_utc)`` per ledger row.  Result maps
    that pair to ``{"line_at_bet", "line_age_s", "line_status"}`` where status
    is LIVE (observation at most ``MARKET_LINE_LIVE_S`` old), STALE (older)
    or MISSING (no observation at/before the bet).

    The ledger's own ``triggered_line`` is the FROZEN alert line — a different
    value by contract, and the one that can sit unchanged while the board
    moves.  This function answers the other question: what did the market
    actually have on the board when the bet was submitted.
    """
    root = Path(root)
    clean_db = root / "blm_metrics_clean.db"
    conn = _connect(clean_db)
    out: dict = {}
    if conn is None:
        return out
    try:
        for gid, ts in pairs:
            base = base_game_id(gid)
            key = (str(gid), str(ts))
            row = None
            if base and ts:
                row = conn.execute(
                    "SELECT line_value, captured_at FROM clean_market_observations "
                    "WHERE source_game_id = ? AND line_value IS NOT NULL "
                    "AND captured_at <= ? ORDER BY captured_at DESC LIMIT 1",
                    (base, str(ts))).fetchone()
            if row is None:
                out[key] = {"line_at_bet": None, "line_age_s": None,
                            "line_status": "MISSING"}
                continue
            age = None
            try:
                age = (datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
                       - datetime.fromisoformat(
                           str(row["captured_at"]).replace("Z", "+00:00"))
                       ).total_seconds()
            except (TypeError, ValueError):
                age = None
            out[key] = {
                "line_at_bet": row["line_value"],
                "line_age_s": None if age is None else round(age, 1),
                "line_status": ("LIVE" if age is not None
                                and age <= MARKET_LINE_LIVE_S else "STALE"),
            }
    except sqlite3.Error:
        return out
    finally:
        conn.close()
    return out
