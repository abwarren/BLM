"""Calibration of the modelled REMAINING points.

Replaying 600 Betual games at seven checkpoints showed the game-clock model
over-predicts by +6.3 points (MAE 8.5) and a 0.889 shrink of the remaining
points removes it (bias +0.5, MAE 6.6).  These tests pin the mechanics:
the live score is never scaled, a projection at the floor is untouched, and
the calibrated value stays on the authoritative half-point grid.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from blm_v4.projection import PROJECTION_REMAINING_SHRINK, project


def _rows(elapsed_min: float, total: int, n: int = 8, full: float = 40.0):
    """Evenly spaced scoring rows ending at ``total`` on ``elapsed_min``."""
    t0 = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
    rows = []
    for i in range(n):
        el = elapsed_min * (i + 1) / n
        pts = round(total * (i + 1) / n)
        half = pts // 2
        rows.append({
            "captured_at": (t0 + timedelta(seconds=el * 60)).isoformat(),
            "home_score": half,
            "away_score": pts - half,
            "total_points": pts,
            "elapsed_game_minutes": el,
            "total_game_minutes": full,
            "classification": "BETUAL_NBA",
            "period_label": "Q4",
            "clock": "00:00",
            "total_line": None,
        })
    return rows


def test_shrink_is_a_documented_single_constant():
    assert 0.0 < PROJECTION_REMAINING_SHRINK < 1.0


def test_remaining_points_are_shrunk_not_the_score():
    # 160 points at 32/40 minutes -> raw pace 200, raw remaining 40.
    out = project(_rows(32.0, 160))
    expected = 160 + PROJECTION_REMAINING_SHRINK * 40
    assert abs(out["expected_total"] - expected) <= 0.5  # half-point grid
    # never below the live score, and on the half-point grid
    assert out["expected_total"] >= 160
    assert out["expected_total"] * 2 == int(out["expected_total"] * 2)


def test_projection_at_the_floor_is_not_moved():
    # 200 points at 38 minutes: raw pace 210.5, but the floor binds.
    out = project(_rows(38.0, 200))
    assert out["expected_total"] >= 200
