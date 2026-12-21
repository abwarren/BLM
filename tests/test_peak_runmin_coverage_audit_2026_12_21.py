"""Tests for the peak/running-min coverage audit (2026-12-21).

Checks coverage/eligibility rules, extrema tie semantics, peak-to-final
difference, below-peak indicator, aggregation and descriptive profile.
No database access required.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

_PATH = Path(__file__).resolve().parents[1] / "scripts" / "peak_runmin_coverage_audit.py"
_spec = importlib.util.spec_from_file_location("peak_runmin_coverage_audit", _PATH)
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)


def _row(i, progress, line, term=0, at=None):
    return {
        "id": i, "progress_pct": progress, "live_total_line": line,
        "terminal": term,
        "captured_at": at or f"2026-12-01T00:{i:02d}:00Z",
    }


def test_band_of_floor_and_clamp():
    assert mod.band_of(0.0) == 0
    assert mod.band_of(9.99) == 0
    assert mod.band_of(10.0) == 1
    assert mod.band_of(99.9) == 9
    assert mod.band_of(100.0) == 9
    assert mod.band_of(None) is None


def test_game_extrema_ties_keep_earliest():
    rows = [_row(1, 10, 200), _row(2, 20, 210), _row(3, 30, 210),
            _row(4, 40, 190), _row(5, 50, 190)]
    peak, peak_pct, peak_at, mn, min_pct, min_at = mod.game_extrema(rows)
    assert peak == 210 and peak_pct == 20
    assert mn == 190 and min_pct == 40


def test_game_coverage_adequate_and_counts():
    rows = [_row(1, 10, 200), _row(2, 20, 210), _row(3, 30, 205),
            _row(4, 40, 190, term=1), _row(5, 50, None)]
    cov = mod.game_coverage(rows, final_total=195)
    assert cov["n_rows"] == 5
    assert cov["n_valid_line"] == 3
    assert cov["n_terminal"] == 1
    assert cov["n_null_line"] == 1
    assert cov["adequate"] is True
    assert cov["exclusion_reason"] is None
    assert cov["peak_val"] == 210
    assert cov["peak_band"] == 2
    # terminal row with 190 is excluded, so min among valid (200,210,205) is 200
    assert cov["min_val"] == 200
    assert cov["peak_to_final_diff"] == 210 - 195
    assert cov["below_peak"] == 1


def test_game_coverage_inadequate():
    rows = [_row(1, 10, 200), _row(2, 20, 210)]
    cov = mod.game_coverage(rows, final_total=None)
    assert cov["adequate"] is False
    assert cov["exclusion_reason"] == "insufficient_valid_line_rows"
    assert cov["final_total"] is None
    assert cov["peak_to_final_diff"] is None
    assert cov["below_peak"] is None


def test_game_coverage_terminal_rows_excluded_from_extrema():
    rows = [_row(1, 10, 200), _row(2, 20, 210),
            _row(3, 30, 999, term=1), _row(4, 50, 220)]
    cov = mod.game_coverage(rows)
    assert cov["peak_val"] == 220
    assert cov["peak_band"] == 5
    assert cov["peak_val"] != 999


def test_game_coverage_equal_peak_not_below():
    rows = [_row(1, 10, 200), _row(2, 20, 210), _row(3, 30, 205)]
    cov = mod.game_coverage(rows, final_total=210)
    assert cov["below_peak"] == 0
    assert abs(cov["peak_to_final_diff"]) < 1e-9


def test_game_coverage_above_peak():
    rows = [_row(1, 10, 200), _row(2, 20, 210), _row(3, 30, 205)]
    cov = mod.game_coverage(rows, final_total=230)
    assert cov["below_peak"] == 0
    assert cov["peak_to_final_diff"] == 210 - 230


def test_aggregate_coverage_counts():
    g1 = mod.game_coverage([_row(1, 10, 200), _row(2, 20, 210),
                            _row(3, 30, 205)], final_total=195)
    g1["game_id"] = "a"; g1["classification"] = "BETUAL_NBA"
    g2 = mod.game_coverage([_row(1, 10, 200), _row(2, 20, 210)],
                           final_total=None)
    g2["game_id"] = "b"; g2["classification"] = "BETUAL_NBA"
    g3 = mod.game_coverage([_row(1, 10, 100), _row(2, 20, 110),
                            _row(3, 30, 105)], final_total=120)
    g3["game_id"] = "c"; g3["classification"] = "CYBER_2K26"
    agg = mod.aggregate_coverage([g1, g2, g3])
    assert agg["BETUAL_NBA"]["raw_games"] == 2
    assert agg["BETUAL_NBA"]["adequate_games"] == 1
    assert agg["BETUAL_NBA"]["excluded_games"] == 1
    assert agg["BETUAL_NBA"]["games_with_final_total"] == 1
    assert agg["BETUAL_NBA"]["games_below_peak"] == 1
    assert agg["CYBER_2K26"]["raw_games"] == 1
    assert agg["CYBER_2K26"]["adequate_games"] == 1
    assert agg["CYBER_2K26"]["games_with_final_total"] == 1
    assert agg["CYBER_2K26"]["games_below_peak"] == 0


def test_descriptive_profile_basic():
    g1 = mod.game_coverage([_row(1, 10, 200), _row(2, 20, 210),
                            _row(3, 30, 205)], final_total=195)
    g1["game_id"] = "a"; g1["classification"] = "BETUAL_NBA"
    prof = mod.descriptive_profile([g1], adequate_only=True)
    assert "BETUAL_NBA" in prof
    p = prof["BETUAL_NBA"]
    assert p["n_games"] == 1
    assert p["n_with_final_total"] == 1
    assert p["share_below_peak"] == 1.0
    assert p["peak_progress_mean"] == 20


def test_peak_progress_histogram():
    g1 = mod.game_coverage([_row(1, 10, 200), _row(2, 20, 210),
                            _row(3, 30, 205)], final_total=195)
    g1["game_id"] = "a"; g1["classification"] = "BETUAL_NBA"
    h = mod.peak_progress_histogram([g1], adequate_only=True)
    assert h["BETUAL_NBA"][2] == 1
    assert sum(h["BETUAL_NBA"]) == 1


def test_eligibility_reason():
    g = mod.game_coverage([_row(1, 10, 200), _row(2, 20, 210)])
    assert mod.eligibility_reason(g) == "insufficient_valid_line_rows"
    g2 = mod.game_coverage([_row(1, 10, 200), _row(2, 20, 210),
                            _row(3, 30, 205)])
    assert mod.eligibility_reason(g2) is None
