"""The first-line seek must be paid ONCE PER GAME, not once per scan.

Measured on production 2026-11-27: the 14-day population is 12 792 games and a
full pass of ``first_lines()`` index seeks costs 78 s against a 60 s worker
interval — a read snapshot held longer than the gap between scans, which pins
the WAL and starves the collector's writes.  The first line per game is
immutable (observations are append-only), so ``build_reference()`` accepts the
worker's cache and seeks only games that newly entered the window.

These tests pin the three properties that make the cache safe:

  * the FIRST pass still seeks the whole population;
  * a cached pass seeks NOTHING already known and returns the identical
    payload (same games, same average — caching changes WHEN, never WHAT);
  * the cache is pruned to the games the caller can currently serve.
"""
from __future__ import annotations

import sqlite3

import pytest

from blm_v4.live_analytics import line_reference as lr
from blm_v4.live_analytics.line_reference import build_reference
from blm_v4.live_analytics.line_reference_worker import LineReferenceWorker


# ── fixtures ────────────────────────────────────────────────────────
def _clean_db(tmp_path):
    m = tmp_path / "blm_metrics_clean.db"
    con = sqlite3.connect(m)
    con.executescript(
        "CREATE TABLE clean_observations ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT, source_game_id TEXT,"
        " captured_at TEXT, live_total_line REAL);"
        "CREATE INDEX idx_clean_obs_game_ts"
        " ON clean_observations(source_game_id, captured_at);")
    con.executemany(
        "INSERT INTO clean_observations (source_game_id, captured_at,"
        " live_total_line) VALUES (?,?,?)",
        [("G1", "2026-11-27T10:00:00.000Z", None),
         ("G1", "2026-11-27T10:00:05.000Z", 210.0),   # G1's first line
         ("G1", "2026-11-27T10:05:00.000Z", 200.0),   # later move
         ("G2", "2026-11-27T09:00:00.000Z", 190.0),   # G2's first line
         ("G3", "2026-11-27T10:00:00.000Z", None)])   # never a line
    con.commit()
    con.close()
    return m


def _games_db(tmp_path):
    g = tmp_path / "blm_pokerbet.db"
    con = sqlite3.connect(g)
    con.executescript("CREATE TABLE games (id INTEGER PRIMARY KEY,"
                      " source_game_id TEXT, competition_slug TEXT);")
    con.executemany(
        "INSERT INTO games (source_game_id, competition_slug) VALUES (?,?)",
        [("G1", "betual-nba"), ("G2", "betual-nba"), ("G3", "betual-nba")])
    con.commit()
    con.close()
    return g


def _connect(path):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.execute("PRAGMA query_only=ON")
    return con


@pytest.fixture()
def seeks(monkeypatch):
    """Every game id set ``build_reference`` asked ``first_lines`` for."""
    seen: list[list[str]] = []
    real = lr.first_lines

    def spy(conn, game_ids=None):
        seen.append(list(game_ids) if game_ids is not None else [])
        return real(conn, game_ids)

    monkeypatch.setattr(lr, "first_lines", spy)
    return seen


# ── the cache ───────────────────────────────────────────────────────
def test_first_pass_seeks_the_population_and_later_passes_seek_nothing(
        tmp_path, seeks):
    m = _clean_db(tmp_path)
    con = _connect(m)
    cache: dict = {}
    try:
        first = build_reference(
            con, {"G1": "betual-nba", "G2": "betual-nba"}, cache)
        assert seeks == [["G1", "G2"]]
        second = build_reference(
            con, {"G1": "betual-nba", "G2": "betual-nba"}, cache)
        # nothing new to seek -> no query at all
        assert len(seeks) == 1
    finally:
        con.close()
    assert first == second
    assert second["avg"]["betual-nba"] == {"avg_line": 200.0, "games": 2}


def test_cached_payload_is_identical_to_the_uncached_one(tmp_path):
    m = _clean_db(tmp_path)
    con = _connect(m)
    try:
        uncached = build_reference(con, {"G1": "betual-nba",
                                         "G2": "betual-nba",
                                         "G3": "betual-nba"})
        cache: dict = {}
        build_reference(con, {"G1": "betual-nba", "G2": "betual-nba",
                              "G3": "betual-nba"}, cache)
        cached = build_reference(con, {"G1": "betual-nba", "G2": "betual-nba",
                                       "G3": "betual-nba"}, cache)
    finally:
        con.close()
    assert cached == uncached
    assert "G3" not in cached["open"]          # no line ever -> no open


def test_a_cached_first_line_is_never_re_seeked(tmp_path):
    """Immutability assumption: once cached, the number is final — even if a
    later (impossible) edit removed the source rows, no seek is issued."""
    m = _clean_db(tmp_path)
    con = _connect(m)
    cache: dict = {}
    try:
        build_reference(con, {"G1": "betual-nba"}, cache)
        con.close()
        con = sqlite3.connect(m)
        con.execute("DELETE FROM clean_observations WHERE source_game_id='G1'")
        con.commit()
        con.close()
        ro = _connect(m)
        try:
            cached = build_reference(ro, {"G1": "betual-nba"}, cache)
            uncached = build_reference(ro, {"G1": "betual-nba"})
        finally:
            ro.close()
    finally:
        pass
    assert cached["open"]["G1"]["line"] == 210.0
    assert uncached == {"avg": {}, "open": {}}


def test_the_cache_is_pruned_to_the_servable_population(tmp_path, seeks):
    m = _clean_db(tmp_path)
    con = _connect(m)
    cache: dict = {}
    try:
        build_reference(con, {"G1": "betual-nba", "G2": "betual-nba"}, cache)
        assert set(cache) == {"G1", "G2"}
        build_reference(con, {"G2": "betual-nba"}, cache)
    finally:
        con.close()
    assert set(cache) == {"G2"}
    assert seeks == [["G1", "G2"]]


def test_a_newly_seen_game_is_seeked_and_joins_the_average(tmp_path, seeks):
    m = _clean_db(tmp_path)
    con = _connect(m)
    cache: dict = {}
    try:
        build_reference(con, {"G1": "betual-nba"}, cache)
        ref = build_reference(con, {"G1": "betual-nba", "G2": "betual-nba"},
                              cache)
    finally:
        con.close()
    assert seeks == [["G1"], ["G2"]]
    assert ref["avg"]["betual-nba"] == {"avg_line": 200.0, "games": 2}


# ── the worker keeps the cache across scans ─────────────────────────
def test_worker_rescan_only_seeks_games_it_has_never_resolved(
        tmp_path, seeks):
    m, g = _clean_db(tmp_path), _games_db(tmp_path)
    worker = LineReferenceWorker(m, g)
    assert worker._run_once(force=True) is True
    assert seeks == [["G1", "G2", "G3"]]
    assert worker.snapshot()["first_lines_cached"] == 2   # G3 has no line

    assert worker._run_once(force=True) is True
    # only the unresolved game is re-sought; the resolved lines are free
    assert seeks[-1] == ["G3"]
    assert worker.snapshot()["first_lines_cached"] == 2
