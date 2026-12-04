"""Betual team names render WITH the source's "Virtual" marker (2026-12-04).

Operator request: the slate and dashboard must show the marker.  Betual
virtuals borrow real club names, so a stripped board reads as a real NBA
slate and id ``31745141`` was mistaken for one.  Identity stays canonical
(``normalize_betual_team``); only the published/display copy carries the
marker.  Cyber 2K26 and every other classification are untouched.

Pinned here:

  * ``display_betual_team`` is normalize-then-append (idempotent), and a
    no-op for an explicit non-Betual classification;
  * the collector's published live slate decorates ``home``/``away`` while
    the in-memory row keeps the canonical name;
  * the API presentation boundary decorates Betual games only.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from blm_v4 import collector as C
from blm_v4.api import _canonical_display
from blm_v4.classifications import display_betual_team, normalize_betual_team
from blm_v4.models import PokerBetGame


# ── the pure helper ─────────────────────────────────────────────────

@pytest.mark.parametrize("raw,expected", [
    ("Los Angeles Lakers", "Los Angeles Lakers Virtual"),
    ("Los Angeles Lakers Virtual", "Los Angeles Lakers Virtual"),
    ("Virtual Lakers", "Lakers Virtual"),
    ("  Lakers   Virtual ", "Lakers Virtual"),
    ("Petkim Spor KB", "Petkim Spor KB Virtual"),
])
def test_display_appends_the_marker_once(raw, expected):
    assert display_betual_team(raw, "BETUAL_NBA") == expected


def test_display_is_idempotent_and_round_trips_through_normalize():
    shown = display_betual_team("Raptors", "BETUAL_NBA")
    assert shown == "Raptors Virtual"
    assert normalize_betual_team(shown) == "Raptors"


def test_non_betual_display_is_untouched():
    assert display_betual_team("Oklahoma City Thunder Cyber",
                               "CYBER_2K26") == "Oklahoma City Thunder Cyber"
    assert display_betual_team("", "BETUAL_NBA") == ""


# ── the published slate ─────────────────────────────────────────────

def _stub_slate(monkeypatch, tmp_path, *, classification="BETUAL_NBA",
                home="Raptors", away="Magic"):
    target = tmp_path / "live_slate.json"
    monkeypatch.setattr(C, "LIVE_SLATE_FILE", target)
    c = object.__new__(C.PokerBetCollector)
    c._live_rows = {}
    c._live_rows_lock = threading.RLock()
    c.stats = {"ticks": 1}
    game = PokerBetGame(
        source_game_id="31747332",
        classification=classification,
        home_team=home,
        away_team=away,
        competition_slug="betual-nba" if classification == "BETUAL_NBA" else "cyber-2k26",
        source_url="https://example.invalid/event",
        status="live",
    )
    c._tracked = {classification: {"k": game}}
    c._track_lock = threading.RLock()
    row = {
        "source_game_id": "31747332",
        "status": "VALID",
        "classification": classification,
        "captured_at": datetime.now(timezone.utc)
        .strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "home_score": 80,
        "away_score": 75,
        "total_points": 155,
        "progress_pct": 80.0,
        "remaining_game_minutes": 8.0,
        "required_pts_per_min": 12.5,
        "actual_pts_per_min": 14.0,
        "live_total_line": 210.0,
        "under_price": 1.9,
    }
    c._remember_live_row(game, SimpleNamespace(period_label="4th Quarter",
                                               clock="02:10"), row)
    c._write_live_slate()
    return c, game, json.loads(target.read_text())["games"][0]


def test_slate_publishes_the_marker_but_remembers_the_canonical_name(
        monkeypatch, tmp_path):
    c, game, published = _stub_slate(monkeypatch, tmp_path)
    assert published["home"] == "Raptors Virtual"
    assert published["away"] == "Magic Virtual"
    # the in-memory row and the tracked identity stay canonical
    assert c._live_rows["31747332"]["home"] == "Raptors"
    assert game.home_team == "Raptors"


def test_slate_leaves_non_betual_names_alone(monkeypatch, tmp_path):
    _c, _game, published = _stub_slate(
        monkeypatch, tmp_path, classification="CYBER_2K26",
        home="Oklahoma City Thunder Cyber", away="Chicago Bulls Cyber")
    assert published["home"] == "Oklahoma City Thunder Cyber"
    assert published["away"] == "Chicago Bulls Cyber"


# ── the API presentation boundary ───────────────────────────────────

def test_api_display_marks_betual_games():
    game = {"classification": "BETUAL_NBA", "home_team": "Lakers",
            "away_team": "Celtics Virtual"}
    _canonical_display(game)
    assert game["home_team"] == "Lakers Virtual"      # not doubled
    assert game["away_team"] == "Celtics Virtual"


def test_api_display_skips_cyber_games():
    game = {"classification": "CYBER_2K26",
            "home_team": "Oklahoma City Thunder Cyber",
            "away_team": "Chicago Bulls Cyber"}
    _canonical_display(game)
    assert game["home_team"] == "Oklahoma City Thunder Cyber"
    assert game["away_team"] == "Chicago Bulls Cyber"
