"""Tests for the peak/running-min research pipeline v2 (2026-12-18).

Checks band helpers, movement bands, quantile edges, causal no-leakage,
terminal/NULL exclusion, chronological split and metric helpers.  No DB access.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

_PATH = Path(__file__).resolve().parents[1] / "scripts" / "peak_runmin_research_v2.py"
_spec = importlib.util.spec_from_file_location("peak_runmin_research_v2", _PATH)
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)


def _row(i, progress, line, term=0, at=None, status="LIVE", age=5.0, over=1.85, under=1.85):
    return {
        "id": i, "progress_pct": progress, "live_total_line": line,
        "pace_gap": 0.0, "projected_final_total": line, "fair_total": line,
        "terminal": term, "captured_at": at or f"2026-12-01T00:{i:02d}:00Z",
        "market_status": status, "market_age_seconds": age,
        "over_price": over, "under_price": under,
    }


def test_movement_band_edges():
    assert mod.movement_band(0.0) == 0
    assert mod.movement_band(2.4) == 0
    assert mod.movement_band(2.5) == 1
    assert mod.movement_band(4.9) == 1
    assert mod.movement_band(5.0) == 2
    assert mod.movement_band(9.9) == 2
    assert mod.movement_band(10.0) == 3
    assert mod.movement_band(19.9) == 3
    assert mod.movement_band(20.0) == 4
    assert mod.movement_band(100.0) == 4


def test_quantile_edges_and_value_band():
    vals = list(range(0, 100))
    edges = mod.quantile_edges(vals, n_bins=10)
    assert len(edges) == 9
    assert edges == sorted(edges)
    assert mod.value_band(-10, edges) == 0
    assert mod.value_band(1000, edges) == 9
    # monotonic-ish: higher value -> higher or equal band
    assert mod.value_band(5, edges) <= mod.value_band(50, edges) <= mod.value_band(95, edges)


def test_band_of_inherited():
    assert mod.v1.band_of(0.0) == 0
    assert mod.v1.band_of(100.0) == 9


def test_game_extrema_ties_keep_earliest():
    rows = [_row(1, 10, 200), _row(2, 20, 210), _row(3, 30, 210),
            _row(4, 40, 190), _row(5, 50, 190)]
    peak, peak_pct, mn, min_pct = mod.v1.game_extrema(rows)
    assert peak == 210 and peak_pct == 20
    assert mn == 190 and min_pct == 40


def test_features_are_causal_no_future_leakage():
    head = [_row(1, 10, 200), _row(2, 20, 205), _row(3, 30, 202)]
    tail_a = [_row(4, 40, 180), _row(5, 50, 170)]
    tail_b = [_row(4, 40, 260), _row(5, 50, 150)]
    ex_a = mod.build_examples_for_game(head + tail_a, "g1", "C", checkpoints=[30])
    ex_b = mod.build_examples_for_game(head + tail_b, "g2", "C", checkpoints=[30])
    assert len(ex_a) == 1 and len(ex_b) == 1
    assert ex_a[0]["features"] == ex_b[0]["features"]
    # numerical labels legitimately differ
    assert ex_a[0]["future_peak_delta"] != ex_b[0]["future_peak_delta"]


def test_peak_done_tie_counts_as_done():
    rows = [_row(1, 10, 200), _row(2, 20, 210), _row(3, 30, 210)]
    ex = mod.build_examples_for_game(rows, "g", "C", checkpoints=[20])
    assert ex[0]["peak_done"] == 1
    rows2 = [_row(1, 10, 200), _row(2, 20, 210), _row(3, 30, 211)]
    ex2 = mod.build_examples_for_game(rows2, "g", "C", checkpoints=[20])
    assert ex2[0]["peak_done"] == 0


def test_terminal_and_null_rows_excluded():
    rows = [_row(1, 10, 200), _row(2, 20, 210),
            _row(3, 30, 999, term=1),
            _row(4, 40, None),
            _row(5, 50, 220)]
    ex = mod.build_examples_for_game(rows, "g", "C", checkpoints=[10, 20])
    assert len(ex) == 2
    # terminal 999 must not influence the game-wide peak
    assert ex[0]["game_peak_value"] == 220.0
    assert ex[0]["game_peak_value"] != 999.0


def test_future_extrema_forward_looking():
    rows = [_row(1, 10, 200), _row(2, 20, 205), _row(3, 30, 210),
            _row(4, 40, 195), _row(5, 50, 198)]
    ex = mod.build_examples_for_game(rows, "g", "C", checkpoints=[20])
    e = ex[0]
    # from checkpoint 20 onward max is 210, min is 195
    assert e["future_peak_value"] == 210.0
    assert e["future_min_value"] == 195.0
    assert e["future_peak_delta"] == 210.0 - 205.0
    assert e["future_min_delta"] == 195.0 - 205.0


def test_game_wide_value_band_inputs():
    rows = [_row(1, 10, 200), _row(2, 20, 205), _row(3, 75, 240),
            _row(4, 90, 230)]
    ex = mod.build_examples_for_game(rows, "g", "C", checkpoints=[10, 20])
    assert all(e["game_peak_value"] == 240.0 for e in ex)
    assert all(e["game_min_value"] == 200.0 for e in ex)


def test_chronological_split_no_game_overlap():
    dates = {f"g{i}": f"2026-12-01T00:{i:02d}:00Z" for i in range(100)}
    train, val, test = mod.chronological_split(dates)
    assert train and val and test
    assert not (train & val) and not (train & test) and not (val & test)
    assert len(train) + len(val) + len(test) == 100
    assert max(dates[g] for g in train) <= min(dates[g] for g in test)


def test_auc_and_binary_metrics_basic():
    assert round(mod.v1._auc([0, 0, 1, 1], [0.1, 0.4, 0.6, 0.9]), 6) == 1.0
    m = mod.v1.binary_metrics([0, 1], [0.2, 0.8])
    assert m["accuracy"] == 1.0 and m["n"] == 2


def test_regression_metrics_basic():
    m = mod.regression_metrics([1.0, 2.0, 3.0], [1.0, 2.0, 3.0])
    assert m["mae"] == 0.0 and m["rmse"] == 0.0 and m["n"] == 3


def test_entry_research_runs():
    ex = [mod.build_examples_for_game(
        [_row(1, 10, 200), _row(2, 20, 205), _row(3, 75, 240),
         _row(4, 90, 230)], f"g{i}", "C", checkpoints=[20])[0] for i in range(5)]
    for e in ex:
        e["pred_future_peak_delta"] = e["future_peak_delta"]
        e["pred_future_min_delta"] = e["future_min_delta"]
        e["pred_future_runmin_magnitude"] = -e["future_min_delta"]
    res = mod.entry_research(ex, {})
    assert "eligible_rows" in res
    assert "OVER" in res and "UNDER" in res


def test_multiclass_metrics_basic():
    import numpy as np
    P = np.array([[0.7, 0.2, 0.1], [0.1, 0.8, 0.1]])
    m = mod.multiclass_metrics([0, 1], P)
    assert m["accuracy"] == 1.0 and m["n"] == 2
