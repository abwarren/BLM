"""Tests for V3 market-line target definitions (Phase 3)."""
from __future__ import annotations

import math

from ml.best_under_v3.market_line_targets import (
    DECISION_BANDS,
    checkpoint_targets,
    cumulative_score_peak,
    decision_row_index,
    future_peak_line,
    prepare_series,
    scoring_acceleration_peak,
    scoring_velocity_peak,
)


def _row(i, ts, prog, line, status="VALID", terminal=0, points=100, under=1.9, over=1.9):
    return {
        "id": i, "captured_at": ts, "progress_pct": prog, "live_total_line": line,
        "status": status, "terminal": terminal, "total_points": points,
        "elapsed_game_minutes": (prog * 0.4 if prog is not None else None), "under_price": under, "over_price": over,
    }


def _series():
    return [
        _row(1, "2026-01-01T00:00:00Z", 40.0, 210.0, points=90),
        _row(2, "2026-01-01T00:05:00Z", 45.0, 214.0, points=100),
        _row(3, "2026-01-01T00:10:00Z", 55.0, 218.0, points=112),
        _row(4, "2026-01-01T00:15:00Z", 65.0, 224.5, points=126),
        _row(5, "2026-01-01T00:20:00Z", 70.0, 220.0, points=134),
        _row(6, "2026-01-01T00:25:00Z", 80.0, 216.0, points=146),
        _row(7, "2026-01-01T00:30:00Z", 90.0, 212.0, points=158),
        _row(8, "2026-01-01T00:35:00Z", 96.0, 214.0, points=170),
    ]


def test_prepare_series_filters_status_terminal_and_nulls():
    rows = [
        _row(1, "2026-01-01T00:00:00Z", 40.0, 210.0),
        _row(2, "2026-01-01T00:01:00Z", 41.0, 211.0, status="MISSING_CLOCK"),
        _row(3, "2026-01-01T00:02:00Z", 42.0, 212.0, terminal=1),
        _row(4, "2026-01-01T00:03:00Z", None, 213.0),
        _row(5, "2026-01-01T00:04:00Z", 44.0, None),
        _row(6, "2026-01-01T00:05:00Z", 45.0, 214.0),
    ]
    s = prepare_series(rows)
    assert [r["id"] for r in s] == [1, 6]


def test_prepare_series_deduplicates_exact_rows_and_orders():
    rows = [
        _row(2, "2026-01-01T00:05:00Z", 45.0, 214.0),
        _row(1, "2026-01-01T00:00:00Z", 40.0, 210.0),
        _row(2, "2026-01-01T00:05:00Z", 45.0, 214.0),
    ]
    s = prepare_series(rows)
    assert [r["id"] for r in s] == [1, 2]


def test_future_peak_line_targets_exact_values():
    s = prepare_series(_series())
    t = future_peak_line(s, 0, min_future_rows=3)
    assert t["current_line"] == 210.0
    assert t["future_peak_line"] == 224.5
    assert t["future_peak_progress"] == 65.0
    assert t["peak_minus_current"] == 14.5
    assert t["future_min_line"] == 212.0
    assert t["future_min_progress"] == 90.0
    assert t["peak_timing_progress"] == 25.0
    assert t["peak_timing_seconds"] == 15 * 60.0
    # peak at row 4; after-peak min is 212.0 at row 7
    assert t["retracement"] == 12.5
    assert t["is_new_peak"] == 1
    assert t["n_future_rows"] == 7


def test_peak_uses_only_future_rows_not_past():
    s = prepare_series(_series())
    # at row index 3 (65%, line 224.5), the future max is 224.5 itself? no: future rows are below
    t = future_peak_line(s, 3, min_future_rows=3)
    assert t["future_peak_line"] == 220.0
    assert t["peak_minus_current"] == -4.5
    assert t["is_new_peak"] == 0
    assert t["future_min_line"] == 212.0


def test_peak_ties_keep_earliest_row():
    rows = [
        _row(1, "2026-01-01T00:00:00Z", 50.0, 200.0),
        _row(2, "2026-01-01T00:05:00Z", 60.0, 210.0),
        _row(3, "2026-01-01T00:10:00Z", 70.0, 210.0),
        _row(4, "2026-01-01T00:15:00Z", 80.0, 205.0),
    ]
    s = prepare_series(rows)
    t = future_peak_line(s, 0, min_future_rows=3)
    assert t["future_peak_progress"] == 60.0
    assert t["future_peak_line"] == 210.0
    # min after peak is 205.0
    assert t["retracement"] == 5.0


def test_insufficient_future_rows_returns_none():
    s = prepare_series(_series())
    assert future_peak_line(s, len(s) - 1, min_future_rows=1) is None
    assert future_peak_line(s, len(s) - 2, min_future_rows=3) is None


def test_retracement_nan_when_peak_is_last_row():
    rows = [
        _row(1, "2026-01-01T00:00:00Z", 50.0, 200.0),
        _row(2, "2026-01-01T00:05:00Z", 60.0, 210.0),
        _row(3, "2026-01-01T00:10:00Z", 70.0, 220.0),
    ]
    s = prepare_series(rows)
    t = future_peak_line(s, 0, min_future_rows=2)
    assert t["future_peak_line"] == 220.0
    assert math.isnan(t["retracement"])


def test_checkpoint_bands_select_first_row_in_band():
    s = prepare_series(_series())
    assert decision_row_index(s, 40.0, 50.0) == 0
    assert decision_row_index(s, 50.0, 60.0) == 2
    assert decision_row_index(s, 90.0, 95.0) == 6
    cps = checkpoint_targets(s, DECISION_BANDS, min_future_rows=2)
    assert [c["band"] for c in cps] == ["40-50", "50-60", "60-70", "70-80", "80-90"]
    first = cps[0]
    assert first["current_total_points"] == 90
    assert first["opening_line"] == 210.0
    assert first["score_minus_line"] == -120.0


def test_checkpoint_excludes_band_when_too_few_future_rows():
    s = prepare_series(_series())
    cps = checkpoint_targets(s, DECISION_BANDS, min_future_rows=4)
    # 80-90 band picks row index 5, only 2 future rows -> excluded
    bands = [c["band"] for c in cps]
    assert bands == ["40-50", "50-60", "60-70"]


def test_cumulative_score_peak_is_not_market_peak():
    s = prepare_series(_series())
    assert cumulative_score_peak(s) == 170.0
    t = future_peak_line(s, 0, min_future_rows=3)
    assert t["future_peak_line"] == 224.5
    assert cumulative_score_peak(s) != t["future_peak_line"]


def test_velocity_and_acceleration_targets():
    rows = [
        {"elapsed_game_minutes": 0.0, "total_points": 0},
        {"elapsed_game_minutes": 1.0, "total_points": 2},
        {"elapsed_game_minutes": 5.0, "total_points": 12},
        {"elapsed_game_minutes": 6.0, "total_points": 20},
        {"elapsed_game_minutes": 10.0, "total_points": 24},
    ]
    v = scoring_velocity_peak(rows, 5.0)
    assert v is not None and v > 0
    a = scoring_acceleration_peak(rows, 5.0)
    assert a is not None
    assert scoring_velocity_peak(rows[:1], 5.0) is None
    assert scoring_acceleration_peak(rows[:2], 5.0) is None
