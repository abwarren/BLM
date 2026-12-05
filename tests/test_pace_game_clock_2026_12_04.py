"""Pace must follow the GAME clock, not the wall-clock capture span.

Wall-clock deltas between captures include collection gaps and late first
rows, so they understate the scoring rate.  Measured on 250 Betual games
(2026-12-02..03): the wall-clock rate was below the game-clock rate in
95.6% of games, by 18.4 points/full game on average.  That biased every
``project()`` fair total low; the live-score floor then pinned the
projection to the current score, so the board read UNDER on games that
kept scoring (operator report 2026-12-04).

``elapsed_game_minutes`` on the last scored row is authoritative when
present; the wall-clock and period/clock fallbacks stay for callers whose
rows do not carry it.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from blm_v4.projection import pace_from_snapshots, project


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _row(*, minutes_ago: float, home: int, away: int, elapsed: float | None,
         cls: str = "BETUAL_NBA",
         period: str = "2nd Quarter", clock: str = "05:00") -> dict:
    return {
        "classification": cls,
        "captured_at": _iso(datetime.now(timezone.utc)
                            - timedelta(minutes=minutes_ago)),
        "period_label": period,
        "clock": clock,
        "home_score": home,
        "away_score": away,
        "elapsed_game_minutes": elapsed,
    }


def test_game_clock_wins_over_wall_clock():
    # 100 points in 20 GAME minutes = 200 per 40-minute game; the 40-minute
    # wall span would claim 100 per game if it were trusted.
    rows = [_row(minutes_ago=40, home=10, away=10, elapsed=4.0),
            _row(minutes_ago=0, home=50, away=50, elapsed=20.0,
                 period="3rd Quarter", clock="00:00")]
    assert pace_from_snapshots(rows) == 200.0


def test_wall_clock_still_used_without_the_game_clock():
    rows = [_row(minutes_ago=20, home=10, away=10, elapsed=None),
            _row(minutes_ago=0, home=50, away=50, elapsed=None)]
    # 80 points over a 20-minute capture span = 160 per 40-minute game
    assert pace_from_snapshots(rows) == 160.0


def test_degenerate_game_clock_falls_back():
    # elapsed 0 cannot produce a rate; the wall path must still answer
    rows = [_row(minutes_ago=10, home=5, away=5, elapsed=None),
            _row(minutes_ago=0, home=35, away=35, elapsed=0.0)]
    assert pace_from_snapshots(rows) == (60 / 10 * 40)


def test_project_does_not_pin_a_fast_game_to_its_current_score():
    # 120 points at half-time (20 game minutes) = 240 pace.  Before the fix
    # the wall span (60 minutes) gave 80 pace, the floor pinned the total to
    # 120, and the projection said "no more scoring".
    rows = [_row(minutes_ago=60, home=5, away=5, elapsed=2.0),
            _row(minutes_ago=0, home=60, away=60, elapsed=20.0,
                 period="2nd Quarter", clock="00:00")]
    p = project(rows)
    assert p["pace"] == 240.0
    # Calibration (2026-12-05) shrinks only the modelled remaining points:
    # 120 live + 0.89 * 120 remaining = 227.0.  The projection must still
    # say the game keeps scoring, never pin to the 120 already on the board.
    assert p["expected_total"] == 227.0   # 226.8 on the half-point grid
    assert p["expected_total"] > 120
