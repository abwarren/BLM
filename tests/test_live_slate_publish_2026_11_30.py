"""The collector publishes its live slate straight from the tick (2026-11-30).

Operator directive: the SLATE tab must show what the collector is seeing NOW.
Rebuilding it from ``blm_metrics_clean.db`` made every row as old as that
game's newest persisted observation, so the board trailed capture by minutes.
These tests pin the publishing contract:

  * only a VALID clean row is remembered (an INVALID_MARKET row never becomes
    a slate row);
  * the file carries exactly the fields the gate/z maths needs;
  * games the collector no longer tracks, ended games and rows older than the
    window are excluded, and stale rows are pruned from memory;
  * the write is atomic (no partially-written file is ever readable).
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace


import pytest

from blm_v4 import collector as C
from blm_v4.models import PokerBetGame


def _stub(*, tracked: bool = True, status: str = "live"):
    """A collector shell carrying only what the slate writer touches."""
    c = object.__new__(C.PokerBetCollector)
    c._live_rows = {}
    c._live_rows_lock = threading.RLock()
    c.stats = {"ticks": 7}
    game = PokerBetGame(
        source_game_id="31747332",
        classification="BETUAL_NBA",
        home_team="Raptors Virtual",
        away_team="Magic Virtual",
        competition_slug="betual-nba",
        source_url="https://www.pokerbet.co.za/en/sports/live/event-view/"
                   "Basketball/Virtual%20Matches/18296756-betual-nba/31747332",
        status=status,
    )
    c._tracked = {"BETUAL_NBA": {"k": game}} if tracked else {}
    c._track_lock = threading.RLock()
    return c, game


def _row(*, status: str = "VALID", captured_at: str | None = None,
         market_captured_at: str | None = None, **over):
    row = {
        "source_game_id": "31747332",
        "status": status,
        "classification": "BETUAL_NBA",
        "captured_at": captured_at or datetime.now(timezone.utc)
        .strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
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
        # a FRESH market read (the slate only publishes a young line — see
        # test_stale_line_is_never_republished_as_current)
        "market_captured_at": market_captured_at or datetime.now(timezone.utc)
        .strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "projected_final_total": 203.5,
    }
    row.update(over)
    return row


def _obs(period="4th Quarter", clock="02:10"):
    return SimpleNamespace(period_label=period, clock=clock)


def test_projection_below_current_score_is_never_published():
    """A projected FINAL below points already scored is impossible under
    the model's floor; it must become NULL, never a false UNDER row."""
    c, game = _stub()
    c._remember_live_row(game, _obs(),
                         _row(total_points=155, projected_final_total=100.0))
    assert c._live_rows["31747332"]["projected_final_total"] is None

    # a projection at/above the current total is kept unchanged
    c._remember_live_row(game, _obs(),
                         _row(total_points=155, projected_final_total=203.5))
    assert c._live_rows["31747332"]["projected_final_total"] == 203.5


def test_only_a_valid_row_is_remembered():
    c, game = _stub()
    c._remember_live_row(game, _obs(), _row(status="INVALID_MARKET"))
    assert c._live_rows == {}

    c._remember_live_row(game, _obs(), _row())
    live = c._live_rows["31747332"]
    assert live["live_total_line"] == 210.0
    assert live["projected_final_total"] == 203.5
    assert live["period_label"] == "4th Quarter"
    assert live["clock"] == "02:10"
    assert live["competition_slug"] == "betual-nba"
    assert live["home"] == "Raptors Virtual"


def _ago(seconds: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ")


def test_stale_line_is_never_republished_as_current():
    """Operator report 2026-12-09: the slate showed a line the book was not
    quoting.  A Betual virtual re-quotes its ladder every second, so a line
    carried forward (or delivered stale on an otherwise fresh row) is a number
    the book no longer offers.  Past the bound the line and its prices are
    withdrawn; the market timestamp stays so the age remains explainable."""
    c, game = _stub()
    stale = _ago(C.LIVE_SLATE_LINE_MAX_AGE_S + 30)

    # 1. the row's OWN market read is older than the bound -> not published
    c._remember_live_row(game, _obs(), _row(market_captured_at=stale))
    live = c._live_rows["31747332"]
    assert live["live_total_line"] is None
    assert live["over_price"] is None and live["under_price"] is None
    assert live["market_captured_at"] == stale
    assert live["market_age_seconds"] >= C.LIVE_SLATE_LINE_MAX_AGE_S

    # 2. a fresh row with no line must NOT revive the stale one
    c._remember_live_row(game, _obs(), _row(live_total_line=None,
                                           over_price=None,
                                           under_price=None,
                                           market_captured_at=None))
    live = c._live_rows["31747332"]
    assert live["live_total_line"] is None
    assert live["market_age_seconds"] is None


def test_young_line_is_reused_across_a_no_line_tick():
    """Event-view rotation leaves ticks without a market; a young line is
    still the book's line, so it is re-used (with its own age, not the
    observation's)."""
    c, game = _stub()
    young = _ago(2)
    c._remember_live_row(game, _obs(), _row(market_captured_at=young,
                                            live_total_line=212.5,
                                            over_price=1.87,
                                            under_price=1.95))
    assert c._live_rows["31747332"]["live_total_line"] == 212.5

    c._remember_live_row(game, _obs(), _row(live_total_line=None,
                                           over_price=None,
                                           under_price=None,
                                           market_captured_at=None))
    live = c._live_rows["31747332"]
    assert live["live_total_line"] == 212.5
    assert live["under_price"] == 1.95
    assert live["market_captured_at"] == young
    assert 0 <= live["market_age_seconds"] <= C.LIVE_SLATE_LINE_MAX_AGE_S


def test_a_blank_row_takes_the_books_own_full_game_quote():
    """Operator report 2026-12-09: "why doesn't all my fixtures have a
    line".  The event view only ever shows the one page in rotation, so most
    fixtures arrive with no market — while the book feed
    (`betual_line_observations`, period 'full_game') has every fixture's line
    every second.  A row that would otherwise publish blank takes that quote,
    with ITS timestamp and age, so the number is the book's current one."""
    c, game = _stub()
    book_ts = _ago(1)
    c._book_full_game_quote = lambda gid: {
        "line": 214.5, "over": 1.88, "under": 1.94,
        "captured_at": book_ts, "age": 1.0,
    }
    c._remember_live_row(game, _obs(), _row(live_total_line=None,
                                           over_price=None, under_price=None,
                                           market_captured_at=None))
    live = c._live_rows["31747332"]
    assert live["live_total_line"] == 214.5
    assert live["over_price"] == 1.88 and live["under_price"] == 1.94
    assert live["market_captured_at"] == book_ts
    assert live["market_age_seconds"] == 1.0


def test_the_row_s_own_line_wins_over_the_book_fallback():
    """The fallback is a fallback: a row that HAS a line is never replaced."""
    c, game = _stub()
    c._book_full_game_quote = lambda gid: {
        "line": 999.5, "over": 1.9, "under": 1.9,
        "captured_at": _ago(0), "age": 0.0,
    }
    c._remember_live_row(game, _obs(), _row(live_total_line=210.0))
    assert c._live_rows["31747332"]["live_total_line"] == 210.0


def test_no_book_quote_leaves_the_row_blank():
    """No fresh book quote -> no line.  Never an invented number."""
    c, game = _stub()
    c._book_full_game_quote = lambda gid: None
    c._remember_live_row(game, _obs(), _row(live_total_line=None,
                                           over_price=None, under_price=None,
                                           market_captured_at=None))
    live = c._live_rows["31747332"]
    assert live["live_total_line"] is None
    assert live["market_age_seconds"] is None


def test_book_quote_reader_rejects_a_stale_batch(tmp_path):
    """The reader applies the same freshness bound as any other slate line,
    and selects with the project's single price rule — a rung outside the
    1.80–1.95 band is not picked just because it is newest."""
    import sqlite3

    db = tmp_path / "book.db"
    con = sqlite3.connect(db)
    con.execute("""CREATE TABLE betual_line_observations (
        source_game_id TEXT, market_id TEXT, period TEXT, line REAL,
        over_price REAL, under_price REAL, captured_at TEXT)""")

    def _add(market_id, line, over, under, ts):
        con.execute(
            "INSERT INTO betual_line_observations "
            "(source_game_id, market_id, period, line, over_price, "
            " under_price, captured_at) VALUES (?,?,?,?,?,?,?)",
            ("31747332", market_id, "full_game", line, over, under, ts))
        con.commit()

    stale_ts = _ago(C.LIVE_SLATE_LINE_MAX_AGE_S + 60)
    fresh_ts = _ago(1)
    _add("m1", 210.5, 1.9, 1.9, stale_ts)

    c, _game = _stub()
    c.store = SimpleNamespace(db_path=db)
    assert c._book_full_game_quote("31747332") is None, "a stale quote is no quote"

    _add("m1", 211.5, 1.9, 1.9, fresh_ts)
    c._book_quote_cache = {}
    quote = c._book_full_game_quote("31747332")
    assert quote is not None and quote["line"] == 211.5
    assert quote["captured_at"] == fresh_ts and quote["age"] < 5

    # a SECOND concurrent market (its own ladder) that is further from the
    # preferred price must not win on recency alone
    _add("m2", 219.5, 2.6, 1.35, fresh_ts)
    c._book_quote_cache = {}
    assert c._book_full_game_quote("31747332")["line"] == 211.5

    # a market's ladder is one READING, not a window: the line moves every
    # tick, so only the newest reading of that market is ever selected
    _add("m1", 213.5, 1.9, 1.9, _ago(0))
    c._book_quote_cache = {}
    assert c._book_full_game_quote("31747332")["line"] == 213.5
    con.close()


def test_publish_contract(monkeypatch, tmp_path):
    target = tmp_path / "live_slate.json"
    monkeypatch.setattr(C, "LIVE_SLATE_FILE", target)
    c, game = _stub()
    c._remember_live_row(game, _obs(), _row())
    c._write_live_slate()

    payload = json.loads(target.read_text())
    assert payload["tick"] == 7
    assert payload["window_s"] == C.LIVE_SLATE_WINDOW_S
    assert len(payload["games"]) == 1
    g = payload["games"][0]
    for key in ("source_game_id", "captured_at", "classification",
                "live_total_line", "under_price", "projected_final_total",
                "progress_pct", "required_pts_per_min", "actual_pts_per_min",
                "remaining_game_minutes", "market_captured_at",
                "market_age_seconds", "home", "away"):
        assert key in g, key
    # atomic: the temp name never survives a successful write
    assert not target.with_name(target.name + ".tmp").exists()


def test_untracked_and_ended_games_are_excluded_but_stale_rows_are_pruned(
        monkeypatch, tmp_path):
    monkeypatch.setattr(C, "LIVE_SLATE_FILE", tmp_path / "slate.json")
    c, game = _stub()
    c._remember_live_row(game, _obs(), _row())
    c._write_live_slate()
    assert json.loads((tmp_path / "slate.json").read_text())["games"]

    # the collector stops tracking the game -> it leaves the slate
    c._tracked = {}
    c._write_live_slate()
    assert json.loads((tmp_path / "slate.json").read_text())["games"] == []
    assert c._live_rows, "an untracked game is hidden, not forgotten"

    # ... and once its row is older than the window it is dropped from memory
    c._tracked = {"BETUAL_NBA": {"k": game}}
    old = (datetime.now(timezone.utc)
           - timedelta(seconds=C.LIVE_SLATE_WINDOW_S + 5)).strftime(
               "%Y-%m-%dT%H:%M:%S.%fZ")
    c._remember_live_row(game, _obs(), _row(captured_at=old))
    c._write_live_slate()
    assert json.loads((tmp_path / "slate.json").read_text())["games"] == []
    assert c._live_rows == {}


def test_ended_tracked_game_is_not_published(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "LIVE_SLATE_FILE", tmp_path / "slate.json")
    c, game = _stub(status="ended")
    c._remember_live_row(game, _obs(), _row())
    c._write_live_slate()
    assert json.loads((tmp_path / "slate.json").read_text())["games"] == []


def test_totals_stall_reloads_the_fast_page_once(monkeypatch):
    """Post-boot failure mode (2026-11-30): subscriptions sent, no totals.

    The feed answered NONE of our per-game subscriptions for 50+ minutes after
    a reboot while `sent` kept incrementing, and market capture fell to 10.8
    rows/game/30 min.  A fresh page (fresh document -> fresh authenticated
    swarm socket) restored it, so the collector now heals itself: after
    WS_TOTALS_STALL_S without a MatchTotal reply it reloads the fast page once,
    clears the subscribe stamps so the next ticks re-subscribe, and does not
    reload again inside the cooldown.
    """
    import time as _time

    c, _game = _stub()
    c._market_sub = {"31747332": "2026-11-30T17:00:00Z"}
    c._market_sub_stats = {"passed": 1, "sent": 5, "games": 1, "errors": 0}
    c._ws_heals = 0
    c._last_ws_heal_at = 0.0
    c._last_market_frame_at = _time.monotonic() - C.WS_TOTALS_STALL_S - 1
    c._active_games = lambda *a, **k: []

    calls = []

    class Page:
        def reload(self, **kw):
            calls.append(kw)

    c._sync_market_subscriptions(Page())
    assert len(calls) == 1, "a stalled socket must reload the page once"
    assert c._market_sub == {}, "subscribe stamps must be cleared to re-subscribe"
    assert c._ws_heals == 1

    # inside the cooldown -> no second reload
    c._sync_market_subscriptions(Page())
    assert len(calls) == 1

    # totals flowing again -> never reload
    c._last_market_frame_at = _time.monotonic()
    c._last_ws_heal_at = 0.0
    c._sync_market_subscriptions(Page())
    assert len(calls) == 1
