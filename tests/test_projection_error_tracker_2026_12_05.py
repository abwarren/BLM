"""Per-game projection error tracker.

Pins the contract the dashboard panel depends on: a live game keeps the
projection the board showed, an ended game settles at
``final_total - projected_final``, a game that merely drops out of one
capture is not treated as settled, and the summary (MAE / bias / RMSE)
matches the per-game numbers.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from blm_v4.projection_tracker import observe, state_path


def _clean_db(root: Path, games: dict) -> Path:
    """games: {gid: (status, final_total, last_snapshot_total)}"""
    path = root / "blm_metrics_clean.db"
    con = sqlite3.connect(path)
    con.executescript(
        "CREATE TABLE clean_games (source_game_id TEXT PRIMARY KEY,"
        "  status TEXT, final_total REAL);"
        "CREATE TABLE clean_snapshots (id INTEGER PRIMARY KEY,"
        "  source_game_id TEXT, captured_at TEXT, total_points INTEGER);")
    for gid, (status, final, last) in games.items():
        con.execute("INSERT INTO clean_games VALUES (?,?,?)", (gid, status, final))
        if last is not None:
            con.execute(
                "INSERT INTO clean_snapshots (source_game_id,captured_at,total_points)"
                " VALUES (?,?,?)", (gid, "2026-12-05T12:00:00Z", last))
    con.commit()
    con.close()
    return path


def _slate(root: Path, games: list[dict]) -> Path:
    path = root / "blm_v4" / "state" / "live_slate.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"generated_at": "2026-12-05T12:00:00Z",
                                "games": games}))
    return path


def _g(gid: str, proj, total=100, progress=75.0, line=200.0) -> dict:
    return {"source_game_id": gid, "home": "Home", "away": "Away",
            "competition_slug": "NBA", "classification": "BETUAL_NBA",
            "projected_final_total": proj, "total_points": total,
            "progress_pct": progress, "live_total_line": line,
            "captured_at": "2026-12-05T11:59:59Z"}


def test_live_game_is_tracked_with_the_projection_shown(tmp_path):
    clean = _clean_db(tmp_path, {"g1": ("live", None, 100)})
    _slate(tmp_path, [_g("g1", 205.5)])
    out = observe(tmp_path / "blm_pokerbet.db", clean, now=time.time())
    assert out["ok"] is True and out["source"] == "live"
    assert out["summary"]["live"] == 1
    assert out["games"][0]["state"] == "LIVE"
    assert out["games"][0]["projected_final"] == 205.5
    assert state_path(tmp_path / "blm_pokerbet.db").exists()


def test_ended_game_settles_error_and_summary(tmp_path):
    clean = _clean_db(tmp_path, {
        "g1": ("ended", None, 190),   # projection 200 -> error -10
        "g2": ("ended", None, 215),   # projection 205 -> error +10
    })
    _slate(tmp_path, [])              # nothing live
    now = time.time()
    # seed the tracker with a live capture first
    _slate(tmp_path, [_g("g1", 200.0), _g("g2", 205.0)])
    observe(tmp_path / "blm_pokerbet.db", clean, now=now)
    # next poll: both dropped out, clean DB says ended
    _slate(tmp_path, [])
    out = observe(tmp_path / "blm_pokerbet.db", clean, now=now + 10)
    by = {g["game_id"]: g for g in out["games"]}
    assert by["g1"]["state"] == "SETTLED"
    assert by["g1"]["final_total"] == 190
    assert by["g1"]["error"] == -10
    assert by["g2"]["error"] == 10
    s = out["summary"]
    assert s["settled"] == 2
    assert s["bias"] == 0
    assert s["mae"] == 10
    assert s["rmse"] == 10


def test_game_missing_from_one_capture_is_not_settled_while_live(tmp_path):
    clean = _clean_db(tmp_path, {"g1": ("live", None, 100)})
    _slate(tmp_path, [_g("g1", 200.0)])
    now = time.time()
    observe(tmp_path / "blm_pokerbet.db", clean, now=now)
    _slate(tmp_path, [])
    out = observe(tmp_path / "blm_pokerbet.db", clean, now=now + 10)
    assert out["games"][0]["state"] == "PENDING"
    assert out["games"][0].get("error") is None
    assert out["summary"]["settled"] == 0


def test_final_total_prefers_clean_games_over_last_snapshot(tmp_path):
    clean = _clean_db(tmp_path, {"g1": ("ended", 188.0, 190)})
    _slate(tmp_path, [_g("g1", 200.0)])
    now = time.time()
    observe(tmp_path / "blm_pokerbet.db", clean, now=now)
    _slate(tmp_path, [])
    out = observe(tmp_path / "blm_pokerbet.db", clean, now=now + 10)
    assert out["games"][0]["final_total"] == 188
    assert out["games"][0]["error"] == -12


def test_no_projection_means_not_tracked(tmp_path):
    clean = _clean_db(tmp_path, {"g1": ("live", None, 100)})
    _slate(tmp_path, [_g("g1", None)])
    out = observe(tmp_path / "blm_pokerbet.db", clean, now=time.time())
    assert out["ok"] is True
    assert out["summary"]["tracked"] == 0
    assert out["games"] == []


def test_summary_buckets_split_by_progress(tmp_path):
    clean = _clean_db(tmp_path, {
        "a": ("ended", None, 190), "b": ("ended", None, 220),
        "c": ("ended", None, 230),
    })
    _slate(tmp_path, [_g("a", 200.0, progress=72.0),
                      _g("b", 200.0, progress=85.0),
                      _g("c", 200.0, progress=95.0)])
    now = time.time()
    observe(tmp_path / "blm_pokerbet.db", clean, now=now)
    _slate(tmp_path, [])
    out = observe(tmp_path / "blm_pokerbet.db", clean, now=now + 5)
    buckets = out["summary"]["buckets"]
    assert buckets["70-80%"]["n"] == 1 and buckets["70-80%"]["bias"] == -10
    assert buckets["80-90%"]["bias"] == 20
    assert buckets["90%+"]["bias"] == 30


def test_corrupt_state_file_is_ignored(tmp_path):
    clean = _clean_db(tmp_path, {"g1": ("live", None, 100)})
    _slate(tmp_path, [_g("g1", 200.0)])
    path = state_path(tmp_path / "blm_pokerbet.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json")
    out = observe(tmp_path / "blm_pokerbet.db", clean, now=time.time())
    assert out["ok"] is True and out["summary"]["live"] == 1


def test_settled_game_is_not_reopened_by_late_capture(tmp_path):
    clean = _clean_db(tmp_path, {"g1": ("ended", None, 190)})
    _slate(tmp_path, [_g("g1", 200.0)])
    now = time.time()
    observe(tmp_path / "blm_pokerbet.db", clean, now=now)
    _slate(tmp_path, [])
    observe(tmp_path / "blm_pokerbet.db", clean, now=now + 5)
    # a late capture for the same game must not erase the settled result
    _slate(tmp_path, [_g("g1", 201.0)])
    out = observe(tmp_path / "blm_pokerbet.db", clean, now=now + 10)
    g = {x["game_id"]: x for x in out["games"]}["g1"]
    assert g["state"] == "SETTLED"
    assert g["error"] == -10
