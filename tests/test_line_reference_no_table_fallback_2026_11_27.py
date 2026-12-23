"""``first_lines(conn)`` must never scan the whole observation table for its id list.

The unbounded fallback was ``SELECT DISTINCT source_game_id FROM clean_observations``.
Measured on production 2026-11-27: 48.9 s for 8.6M rows, i.e. a read snapshot long
enough to block WAL checkpointing — the same pin the bounded population removed.

``clean_games`` is one row per game (~68k rows, 0.24 s), so the no-``game_ids`` caller
takes its population from there; the observation DISTINCT survives only for fixtures
that have no ``clean_games`` table at all.
"""
from __future__ import annotations

import sqlite3

import pytest

from blm_v4.live_analytics.line_reference import first_lines


def _obs_db(tmp_path, games=("G1", "G2", "G3")):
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
        [(g, "2026-11-27T10:00:00.000Z", 200.0 + i)
         for i, g in enumerate(games)])
    con.commit()
    con.close()
    return m


def _connect(path):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.execute("PRAGMA query_only=ON")
    return con


def test_the_id_list_comes_from_clean_games_not_the_observations(tmp_path):
    m = _obs_db(tmp_path, games=("G1", "G2", "G3"))
    con = sqlite3.connect(m)
    con.executescript(
        "CREATE TABLE clean_games (source_game_id TEXT PRIMARY KEY,"
        " last_seen_at TEXT);")
    # G3 is in the observations but NOT in clean_games -> must not be listed
    con.executemany(
        "INSERT INTO clean_games (source_game_id, last_seen_at) VALUES (?,?)",
        [("G1", "2026-11-27T10:00:00.000Z"), ("G2", "2026-11-27T10:00:00.000Z")])
    con.commit()
    con.close()
    ro = _connect(m)
    try:
        out = first_lines(ro)
    finally:
        ro.close()
    assert set(out) == {"G1", "G2"}


def test_clean_games_without_last_seen_at_still_lists_every_game(tmp_path):
    m = _obs_db(tmp_path)
    con = sqlite3.connect(m)
    con.executescript("CREATE TABLE clean_games (source_game_id TEXT PRIMARY KEY);")
    con.executemany("INSERT INTO clean_games (source_game_id) VALUES (?)",
                    [("G2",)])
    con.commit()
    con.close()
    ro = _connect(m)
    try:
        out = first_lines(ro)
    finally:
        ro.close()
    assert set(out) == {"G2"}


def test_a_fixture_without_clean_games_falls_back_to_the_observation_ids(tmp_path):
    m = _obs_db(tmp_path)
    ro = _connect(m)
    try:
        out = first_lines(ro)
    finally:
        ro.close()
    assert set(out) == {"G1", "G2", "G3"}


def test_no_tables_at_all_yields_an_empty_reference():
    con = sqlite3.connect(":memory:")
    try:
        assert first_lines(con) == {}
    finally:
        con.close()


def test_explicit_game_ids_are_still_the_only_games_queried(tmp_path):
    m = _obs_db(tmp_path)
    ro = _connect(m)
    try:
        out = first_lines(ro, ["G1"])
    finally:
        ro.close()
    assert set(out) == {"G1"}
