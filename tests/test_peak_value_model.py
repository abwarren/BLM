"""Tests for blm_v4.peak_value_model (four-target peak/runmin prediction)."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from blm_v4.peak_value_model import (
    predict_eventual_peak_value,
    predict_eventual_min_value,
    predict_peak_progress,
    predict_min_progress,
    predict_all,
)


def _rows():
    rows = []
    for i in range(10):
        rows.append({
            "progress_pct": i * 10,
            "live_total_line": 160 + i * 2,
            "pace_gap": 1.0,
            "projected_final_total": 200 + i,
            "fair_total": 190 + i,
            "terminal": 0,
        })
    return rows


def test_peak_value_returns_four_components():
    out = predict_eventual_peak_value(_rows())
    assert out is not None
    assert "peak_value_band" in out
    assert "peak_value_estimate" in out
    assert "future_peak_value" in out
    assert "future_peak_delta" in out
    assert "future_peak_value_interval" in out


def test_min_value_returns_components():
    out = predict_eventual_min_value(_rows())
    assert out is not None
    assert "min_value_band" in out
    assert "min_value_estimate" in out
    assert "future_min_value" in out
    assert "future_min_delta" in out


def test_progress_predictions():
    p = predict_peak_progress(_rows())
    m = predict_min_progress(_rows())
    assert p is not None and "peak_progress_band" in p
    assert m is not None and "min_progress_band" in m


def test_predict_all_four_targets():
    out = predict_all(_rows())
    assert set(out.keys()) == {"eventual_peak_value", "peak_progress",
                               "eventual_min_value", "min_progress"}
    assert all(v is not None for v in out.values())


def test_fail_closed_empty():
    assert predict_eventual_peak_value([]) is None
    assert predict_eventual_min_value([]) is None
    assert predict_peak_progress([]) is None
    assert predict_min_progress([]) is None
    out = predict_all([])
    assert all(v is None for v in out.values())


def test_fail_closed_none_live_line():
    rows = [{"progress_pct": 10, "live_total_line": None, "terminal": 0}]
    assert predict_eventual_peak_value(rows) is None