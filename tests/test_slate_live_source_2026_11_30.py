"""The slate is served from the collector's own capture when it is fresh.

Operator directive 2026-11-30: the SLATE tab must be near-real-time, straight
from the DOM/WS capture, not rebuilt from the clean DB (whose newest row per
game trailed capture by 25–355 s in the audit).  These tests pin:

  * a fresh ``live_slate.json`` is used verbatim — no clean DB scan;
  * the z metric is computed from THAT row (line − projected final), so the
    important number moves at capture cadence;
  * a stale/absent snapshot falls back to the DB build rather than serving
    yesterday's board;
  * the payload tells the client which source it got.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from datetime import datetime, timezone

import pytest

from blm_v4.betting import slate


@pytest.fixture
def data_root(tmp_path):
    """An isolated data root: the DBs the slate opens plus its snapshot."""
    prod = tmp_path / "blm_pokerbet.db"
    clean = tmp_path / "blm_metrics_clean.db"
    con = sqlite3.connect(clean)
    con.executescript("""
        CREATE TABLE clean_observations (
            id INTEGER PRIMARY KEY, source_game_id TEXT, captured_at TEXT,
            total_points REAL, progress_pct REAL, required_pts_per_min REAL,
            actual_pts_per_min REAL, live_total_line REAL, under_price REAL,
            remaining_game_minutes REAL, classification TEXT, status TEXT,
            market_captured_at TEXT, terminal INTEGER);
        CREATE TABLE clean_games (
            source_game_id TEXT, home_team TEXT, away_team TEXT, status TEXT);
        CREATE TABLE clean_projections (
            source_game_id TEXT, captured_at TEXT, live_total_line REAL,
            projected_final_total REAL, period_label TEXT,
            observation_id INTEGER);
    """)
    con.commit()
    con.close()
    con = sqlite3.connect(prod)
    con.executescript("""
        CREATE TABLE games (source_game_id TEXT, competition_slug TEXT,
                            source_url TEXT);
    """)
    con.commit()
    con.close()
    slate_dir = tmp_path / "blm_v4" / "state"
    slate_dir.mkdir(parents=True)
    return tmp_path, prod, clean, slate_dir / "live_slate.json"


def _write_live(path, *, age_s: float = 0.0, games=None):
    games = games if games is not None else [{
        "source_game_id": "31747332",
        "home": "Raptors Virtual",
        "away": "Magic Virtual",
        "classification": "BETUAL_NBA",
        "competition_slug": "betual-nba",
        "source_url": "https://www.pokerbet.co.za/en/sports/live/event-view/x",
        "captured_at": datetime.now(timezone.utc)
        .strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "period_label": "4th Quarter",
        "clock": "02:10",
        "home_score": 80,
        "away_score": 75,
        "total_points": 155,
        "progress_pct": 80.0,
        "remaining_game_minutes": 8.0,
        "required_pts_per_min": 12.5,
        "actual_pts_per_min": 14.0,
        "live_total_line": 210.0,
        "over_price": 1.9,
        "under_price": 1.9,
        "market_captured_at": "2026-11-30T17:20:00.000000Z",
        "projected_final_total": 203.5,
    }]
    path.write_text(json.dumps({"generated_at": "2026-11-30T17:20:01Z",
                                "tick": 3, "games": games}))
    if age_s:
        ts = time.time() - age_s
        os.utime(path, (ts, ts))


def test_fresh_snapshot_is_served_and_z_comes_from_that_row(
        data_root, monkeypatch):
    root, prod, clean, live_path = data_root
    _write_live(live_path)
    seen: dict = {}

    def fake_z(db_path, **kw):
        seen.update(kw)
        return {"z": 2.34}

    monkeypatch.setattr("blm_v4.betting.live_z.z_for", fake_z)
    monkeypatch.setattr(slate.market_heat, "state",
                        lambda *a, **k: {"enabled": False, "tripped": False})

    out = slate.build_slate(prod, clean, lookback_s=120)

    assert out["source"] == "live"
    assert out["live_slate"]["generated_at"] == "2026-11-30T17:20:01Z"
    assert out["counts"]["games"] == 1
    g = out["games"][0]
    assert g["game_id"] == "31747332"
    assert g["z"] == 2.34
    assert g["line"] == 210.0
    assert g["competition"] == "betual-nba"
    assert g["url"] == "https://www.pokerbet.co.za/en/sports/live/event-view/x"
    # z was fed the collector's own line and the TRAJECTORY projection the
    # bucket standardises (operator decision 2026-12-01), NOT the fair total
    # 203.5 the collector also carries
    assert seen["live_total_line"] == 210.0
    assert seen["projected_final_total"] == 267.0
    assert seen["classification"] == "BETUAL_NBA"
    assert not seen.get("fair"), "the slate z must use the trajectory bucket"


def test_z_uses_the_trajectory_projection_not_the_fair_total(
        data_root, monkeypatch):
    """Operator decision 2026-12-01: the slate z is market vs TRAJECTORY.

    The bucket is standardised on line - trajectory_projection, so the slate
    must feed the trajectory projection (267.0 = 155 + 14.0 * 8.0), not the
    fair total (203.5) the collector also carries.
    """
    root, prod, clean, live_path = data_root
    _write_live(live_path)
    seen: dict = {}

    def fake_z(db_path, **kw):
        seen.update(kw)
        return {"z": 0.1}

    monkeypatch.setattr("blm_v4.betting.live_z.z_for", fake_z)
    monkeypatch.setattr(slate.market_heat, "state",
                        lambda *a, **k: {"enabled": False, "tripped": False})

    slate.build_slate(prod, clean, lookback_s=120)

    assert seen["projected_final_total"] == 267.0    # the trajectory projection
    assert seen["projected_final_total"] != 203.5    # not the fair total


def test_z_is_absent_when_the_trajectory_is_undefined(data_root, monkeypatch):
    """No remaining time -> no trajectory -> no z (never a fair-total stand-in)."""
    root, prod, clean, live_path = data_root
    _write_live(live_path)
    data = json.loads(live_path.read_text())
    data["games"][0]["remaining_game_minutes"] = 0.0
    live_path.write_text(json.dumps(data))
    seen: dict = {}

    def fake_z(db_path, **kw):
        seen.update(kw)
        return {"z": None}

    monkeypatch.setattr("blm_v4.betting.live_z.z_for", fake_z)
    monkeypatch.setattr(slate.market_heat, "state",
                        lambda *a, **k: {"enabled": False, "tripped": False})

    out = slate.build_slate(prod, clean, lookback_s=120)

    assert seen["projected_final_total"] is None
    assert out["games"][0]["z"] is None


def test_stale_snapshot_falls_back_to_the_db_build(data_root, monkeypatch):
    root, prod, clean, live_path = data_root
    _write_live(live_path, age_s=slate.LIVE_SLATE_MAX_AGE_S + 30)
    monkeypatch.setattr(slate.market_heat, "state",
                        lambda *a, **k: {"enabled": False, "tripped": False})

    out = slate.build_slate(prod, clean, lookback_s=120)

    assert out["source"] == "db"
    assert out["live_slate"] is None
    assert out["games"] == []


def test_absent_snapshot_falls_back(data_root, monkeypatch):
    root, prod, clean, live_path = data_root
    monkeypatch.setattr(slate.market_heat, "state",
                        lambda *a, **k: {"enabled": False, "tripped": False})

    out = slate.build_slate(prod, clean, lookback_s=120)

    assert out["source"] == "db"
    assert out["games"] == []
