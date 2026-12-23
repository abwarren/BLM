"""QUALIFYING BETS — proven finals for every listed game (2026-12-05).

Operator report: the panel's result column showed "—" for the listed games.
The cause was data, not rendering: the 2026-11-22 torn tail in
``blm_pokerbet.db`` left the settle workers unable to write, so the
qualifying games had no ``game_results`` row and the panel correctly refused
to imply a result.

``/candidate-finals`` serves the WHOLE ledger from ``game_results``, falling
back to a sidecar of results PROVEN by the authoritative eu-swarm results
feed (``scripts/backfill_candidate_finals.py``).  Pinned here:

  * the sidecar only fills games whose ``game_results`` final is absent,
  * ``game_results`` always wins (the sidecar never overrides the store),
  * a requested instance id (``123#i2``) resolves to its base game, and
  * the route answers with every candidate game it can prove.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from blm_v4.betting import api as betting_api
from blm_v4.betting.config import BettingConfig
from blm_v4.betting.fixture_context import recorded_finals
from blm_v4.betting.store import BettingStore


def _write_sidecar(root, finals: dict) -> None:
    (root / "candidate_finals.json").write_text(json.dumps({
        "generated_at": "2026-12-05T21:00:00Z",
        "source": "eu-swarm results feed",
        "finals": finals,
    }))


def _pokerbet(tmp_path, rows: list[tuple]) -> str:
    path = tmp_path / "blm_pokerbet.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE game_results (id INTEGER PRIMARY KEY, source_game_id TEXT,"
        " final_home INTEGER, final_away INTEGER, final_total INTEGER,"
        " final_result_status TEXT, result_at TEXT, result_source TEXT)")
    conn.executemany(
        "INSERT INTO game_results (source_game_id, final_home, final_away,"
        " final_total, final_result_status, result_at, result_source)"
        " VALUES (?,?,?,?,?,?,?)", rows)
    conn.commit()
    conn.close()
    return str(path)


def test_sidecar_fills_games_missing_from_game_results(tmp_path, monkeypatch):
    db = _pokerbet(tmp_path, [("111", 100, 90, 190, "OK",
                               "2026-11-20T00:00:00Z", "results_feed")])
    monkeypatch.setenv("BLM_POKERBET_DB", db)
    _write_sidecar(tmp_path, {
        "111": {"final_total": 999, "final_home": 500, "final_away": 499},
        "222": {"final_total": 205, "final_home": 110, "final_away": 95},
    })

    got = recorded_finals(tmp_path, ["111", "222", "333"])

    assert got["111"]["final_total"] == 190, "game_results always wins"
    assert got["111"]["result_source"] == "results_feed"
    assert got["222"]["final_total"] == 205, "sidecar fills the torn-tail gap"
    assert got["222"]["result_source"] == "results_feed_sidecar"
    assert "333" not in got, "no proven final is never invented"


def test_instance_ids_resolve_to_their_base_game(tmp_path, monkeypatch):
    monkeypatch.setenv("BLM_POKERBET_DB", str(tmp_path / "absent.db"))
    _write_sidecar(tmp_path, {"444": {"final_total": 180}})

    got = recorded_finals(tmp_path, ["444", "444#i2"])

    assert got["444"]["final_total"] == 180
    assert got["444#i2"]["final_total"] == 180


def test_missing_sidecar_is_fail_soft(tmp_path, monkeypatch):
    monkeypatch.setenv("BLM_POKERBET_DB", str(tmp_path / "absent.db"))
    assert recorded_finals(tmp_path, ["555"]) == {}


def test_route_serves_every_provable_candidate_final(tmp_path, monkeypatch):
    monkeypatch.setenv("BLM_POKERBET_DB", str(tmp_path / "absent.db"))
    store = BettingStore(str(tmp_path / "blm_betting.db"))
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    for game in ("111", "222", "333"):
        store.record_candidate({
            "dedupe_key": f"{game}|60", "at_utc": now, "day_utc": now[:10],
            "game_id": game, "checkpoint": "60", "line": 190.5, "price": 1.9,
            "progress_pct": 60.0, "outcome": "NOT_PLACED",
        })
    _write_sidecar(tmp_path, {
        "111": {"final_total": 180}, "222": {"final_total": 201},
    })
    cfg = BettingConfig(dry_run=True, max_stake_per_bet=100.0,
                        max_bets_per_day=5, max_daily_exposure=None,
                        stake_units=1.0, min_unit_price=1.0,
                        max_unit_price=1000.0, alert_max_age_s=90.0,
                        db_path=str(tmp_path / "blm_betting.db"))
    betting_api.configure_betting(store, cfg)

    body = betting_api.betting_candidate_finals()

    assert body["total_games"] == 3
    assert body["settled"] == 2, "a game with no proven final is not counted"
    assert body["finals"]["111"]["final_total"] == 180
    assert "333" not in body["finals"]
