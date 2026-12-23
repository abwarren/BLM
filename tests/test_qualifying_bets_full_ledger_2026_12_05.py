"""QUALIFYING BETS — every gate-cleared game stays listed (2026-12-05).

The panel is fed by ``GET /api/v4/betting/candidates``.  That route used to
read only the newest 500 decision rows, so once a busy day pushed older
fixtures out of the window they disappeared from the UI even though they had
cleared the gate.  Operator directive 2026-11-02: a game the gate qualified
must be listed whether a slip was placed or not.

Pinned here:

  * ``candidates_latest_per_game`` returns ONE newest row per game across
    the whole ledger, and
  * the route merges that index with its recent window, so a small ``limit``
    no longer hides older games (while recent games keep their extra
    per-attempt rows for the panel's dropdown).
"""

from __future__ import annotations

from datetime import datetime, timezone

from blm_v4.betting import api as betting_api
from blm_v4.betting.config import BettingConfig
from blm_v4.betting.store import BettingStore


def _day() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _rec(store: BettingStore, game: str, *, band: str, line: float) -> None:
    store.record_candidate({
        "dedupe_key": f"{game}|{band}",
        "at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "day_utc": _day(),
        "game_id": game,
        "checkpoint": band,
        "line": line,
        "price": 1.9,
        "progress_pct": float(band),
        "outcome": "NOT_PLACED",
        "reason": "autobet_off",
    })


def _cfg(tmp_path) -> BettingConfig:
    return BettingConfig(dry_run=True, max_stake_per_bet=100.0,
                         max_bets_per_day=5, max_daily_exposure=None,
                         stake_units=1.0, min_unit_price=1.0,
                         max_unit_price=1000.0, alert_max_age_s=90.0,
                         db_path=str(tmp_path / "blm_betting.db"))


def test_latest_per_game_returns_one_row_per_game(tmp_path):
    store = BettingStore(str(tmp_path / "blm_betting.db"))
    _rec(store, "111", band="60", line=190.5)
    _rec(store, "111", band="70", line=191.5)   # newer decision, same game
    _rec(store, "222", band="60", line=180.5)
    _rec(store, "333", band="60", line=170.5)

    rows = store.candidates_latest_per_game(limit=5000)
    assert len(rows) == 3, "one row per gate-cleared game, not per decision"
    assert {r["game_id"] for r in rows} == {"111", "222", "333"}
    game_111 = [r for r in rows if r["game_id"] == "111"][0]
    assert game_111["line"] == 191.5, "the NEWEST decision wins per game"


def test_route_keeps_every_game_when_the_recent_window_is_small(tmp_path):
    store = BettingStore(str(tmp_path / "blm_betting.db"))
    _rec(store, "111", band="60", line=190.5)
    _rec(store, "111", band="70", line=191.5)
    _rec(store, "222", band="60", line=180.5)
    _rec(store, "333", band="60", line=170.5)
    betting_api.configure_betting(store, _cfg(tmp_path))

    # A limit of 2 used to mean 2 DECISION rows = one or two games.
    body = betting_api.betting_candidates(limit=2)
    games = {str(r["game_id"]) for r in body["candidates"]}

    assert games == {"111", "222", "333"}, "all gate-cleared games stay listed"
    assert body["total_games"] == 3

    # With a window wide enough to include both of game 111's decisions, the
    # older row is kept alongside the newest so the fixture dropdown stays
    # useful; the merge never dedupes the window away.
    body = betting_api.betting_candidates(limit=10)
    assert len([r for r in body["candidates"] if r["game_id"] == "111"]) == 2
