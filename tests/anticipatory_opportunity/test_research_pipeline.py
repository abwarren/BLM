"""Tests for the read-only chronological OE research pipeline."""

from __future__ import annotations

import sqlite3

from blm_v4.anticipatory_opportunity.research_pipeline import (
    build_examples_from_rows,
    iter_eligible_games,
    list_window_games,
    pipeline_stats,
    split_for_ts,
)


def _make_db(path):
    con = sqlite3.connect(str(path))
    con.executescript(
        """
        CREATE TABLE clean_games (
            source_game_id TEXT PRIMARY KEY,
            classification TEXT,
            first_seen_at TEXT
        );
        CREATE TABLE clean_observations (
            id INTEGER PRIMARY KEY,
            source_game_id TEXT,
            captured_at TEXT,
            status TEXT,
            home_score INTEGER,
            away_score INTEGER,
            total_points INTEGER
        );
        CREATE TABLE clean_projections (
            id INTEGER PRIMARY KEY,
            observation_id INTEGER,
            source_game_id TEXT,
            classification TEXT,
            captured_at TEXT,
            period_label TEXT,
            clock TEXT,
            elapsed_game_minutes REAL,
            progress_pct REAL,
            current_total_points INTEGER,
            live_total_line REAL,
            market_captured_at TEXT,
            market_age_seconds REAL,
            market_status TEXT,
            pace_gap REAL,
            projected_final_total REAL,
            fair_total REAL,
            recent_pace_1m REAL,
            pace_acceleration REAL,
            terminal INTEGER,
            predictive_eligible INTEGER
        );
        """
    )
    ts = [
        "2026-12-01T10:00:00Z", "2026-12-01T10:10:00Z",
        "2026-12-01T10:20:00Z", "2026-12-01T10:30:00Z",
        "2026-12-01T10:40:00Z",
    ]
    lines = [210.0, 214.0, 218.0, 215.0, 216.0]
    progs = [20.0, 40.0, 60.0, 80.0, 90.0]
    market_status = ["LIVE", "LIVE", "LIVE", "LIVE", "STALE"]
    market_age = [10.0, 10.0, 10.0, 10.0, 450.0]
    for i in range(5):
        gid = "g1"
        oid = i + 1
        cap = ts[i]
        total = 40 + i * 10
        con.execute(
            "INSERT INTO clean_observations VALUES (?,?,?,?,?,?,?)",
            (oid, gid, cap, "VALID", total // 2, total - total // 2, total),
        )
        con.execute(
            "INSERT INTO clean_projections VALUES "
            "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                oid, oid, gid, "CYBER_2K26", cap, "Q1", "07:00",
                12.0, progs[i], total, lines[i], cap, market_age[i],
                market_status[i], 1.0, lines[i] + 2.0, lines[i] + 1.0,
                2.0, 0.1, 0, 1,
            ),
        )
    # A second game after the cutoff must not be listed.
    con.execute("INSERT INTO clean_games VALUES (?,?,?)",
                ("g_post", "CYBER_2K26", "2026-12-20T00:00:00Z"))
    con.execute("INSERT INTO clean_games VALUES (?,?,?)",
                ("g1", "CYBER_2K26", "2026-12-01T09:00:00Z"))
    con.commit()
    con.close()


def test_list_window_games_excludes_post_cutoff(tmp_path):
    db = tmp_path / "clean.db"
    _make_db(db)
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    games = list_window_games(con, classification="CYBER_2K26")
    con.close()
    assert [g[0] for g in games] == ["g1"]


def test_pipeline_stats_keeps_only_eligible_rows(tmp_path):
    db = tmp_path / "clean.db"
    _make_db(db)
    stats = pipeline_stats(
        "CYBER_2K26", min_rows=1, min_future=1, min_movement=0.0, db_path=str(db),
        include_examples=True,
    )
    assert stats["games_scanned"] == 1
    assert stats["games_with_min_eligible_rows"] == 1
    assert stats["raw_rows"] == 5
    assert stats["eligible_rows"] == 4
    assert stats["rejected_rows"] == 1
    assert stats["rejection_reasons"]["MARKET_STALE"] == 1
    assert stats["examples"] == 3


def test_iter_eligible_games_returns_gated_rows(tmp_path):
    db = tmp_path / "clean.db"
    _make_db(db)
    games = list(iter_eligible_games(
        "CYBER_2K26", min_rows=1, db_path=str(db),
    ))
    assert len(games) == 1
    assert games[0]["game_id"] == "g1"
    assert len(games[0]["rows"]) == 4
    assert len(games[0]["rejected"]) == 1
    assert "MARKET_STALE" in games[0]["rejected"][0]["reasons"]


def test_pipeline_refuses_stale_db_row(tmp_path):
    db = tmp_path / "clean.db"
    _make_db(db)
    games = list(iter_eligible_games(
        "CYBER_2K26", min_rows=1, db_path=str(db),
    ))
    accepted_lines = [r["live_total_line"] for r in games[0]["rows"]]
    assert 216.0 not in accepted_lines
    # stale row must not reset the sequence baseline either
    assert games[0]["rows"][-1]["live_total_line"] == 215.0


def test_split_for_ts_is_chronological_and_stable():
    assert split_for_ts("2026-09-26T00:00:00Z") == "train"
    assert split_for_ts("2026-12-04T00:00:00Z") == "val"
    assert split_for_ts("2026-12-13T00:00:00Z") == "test"
    assert split_for_ts("2026-12-19T00:00:00Z") is None


def test_build_examples_uses_only_rows_up_to_checkpoint():
    rows = [
        {"captured_at": "t0", "live_total_line": 200.0, "progress_pct": 10.0,
         "elapsed_game_minutes": 5.0, "total_points": 10},
        {"captured_at": "t1", "live_total_line": 205.0, "progress_pct": 30.0,
         "elapsed_game_minutes": 12.0, "total_points": 30},
        {"captured_at": "t2", "live_total_line": 212.0, "progress_pct": 60.0,
         "elapsed_game_minutes": 20.0, "total_points": 60},
        {"captured_at": "t3", "live_total_line": 208.0, "progress_pct": 80.0,
         "elapsed_game_minutes": 28.0, "total_points": 80},
    ]
    ex = build_examples_from_rows(
        rows, game_id="g", start_ts="t0", classification="CYBER_2K26",
        min_future=1, min_movement=0.0,
    )
    assert len(ex) == 3
    # first example's labels look only at rows after index 0
    assert ex[0]["current_total"] == 200.0
    assert ex[0]["future_peak"] == 212.0
    assert ex[0]["peak_event"] == 1
