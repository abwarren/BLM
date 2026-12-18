"""Tests for the peak/running-min research pipeline (2026-12-18).

Checks label tie semantics, strict no-future-leakage of features, chronological
game-level split integrity and metric helpers.  No database access required.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

_PATH = Path(__file__).resolve().parents[1] / "scripts" / "peak_runmin_research.py"
_spec = importlib.util.spec_from_file_location("peak_runmin_research", _PATH)
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)


def _row(i, progress, line, term=0, at=None):
    return {
        "id": i, "progress_pct": progress, "live_total_line": line,
        "pace_gap": 0.0, "projected_final_total": line,
        "fair_total": line, "terminal": term,
        "captured_at": at or f"2026-12-01T00:{i:02d}:00Z",
    }


def test_band_of_floor_and_clamp():
    assert mod.band_of(0.0) == 0
    assert mod.band_of(9.99) == 0
    assert mod.band_of(10.0) == 1
    assert mod.band_of(89.9) == 8
    assert mod.band_of(99.9) == 9
    assert mod.band_of(100.0) == 9
    assert mod.band_of(250.0) == 9
    assert mod.band_of(None) is None


def test_game_extrema_ties_keep_earliest():
    rows = [_row(1, 10, 200), _row(2, 20, 210), _row(3, 30, 210),
            _row(4, 40, 190), _row(5, 50, 190)]
    peak, peak_pct, mn, min_pct = mod.game_extrema(rows)
    assert peak == 210 and peak_pct == 20
    assert mn == 190 and min_pct == 40


def test_features_are_causal_no_future_leakage():
    # Two games identical up to the decision row but different afterwards.
    head = [_row(1, 10, 200), _row(2, 20, 205), _row(3, 30, 202)]
    tail_a = [_row(4, 40, 180), _row(5, 50, 170)]
    tail_b = [_row(4, 40, 260), _row(5, 50, 150)]
    ex_a = mod.build_examples_for_game(head + tail_a, "g1", "C",
                                       checkpoints=[30])
    ex_b = mod.build_examples_for_game(head + tail_b, "g2", "C",
                                       checkpoints=[30])
    assert len(ex_a) == 1 and len(ex_b) == 1
    # Features at checkpoint 30 must be identical regardless of the future.
    assert ex_a[0]["features"] == ex_b[0]["features"]
    # Labels legitimately differ because they use the future.
    assert ex_a[0]["peak_done"] != ex_b[0]["peak_done"]


def test_peak_done_tie_counts_as_done():
    # No future row strictly exceeds running max -> done.
    rows = [_row(1, 10, 200), _row(2, 20, 210), _row(3, 30, 210)]
    ex = mod.build_examples_for_game(rows, "g", "C", checkpoints=[20])
    assert ex[0]["peak_done"] == 1
    rows2 = [_row(1, 10, 200), _row(2, 20, 210), _row(3, 30, 211)]
    ex2 = mod.build_examples_for_game(rows2, "g", "C", checkpoints=[20])
    assert ex2[0]["peak_done"] == 0


def test_runmin_done_tie_counts_as_done():
    rows = [_row(1, 10, 200), _row(2, 20, 190), _row(3, 30, 190)]
    ex = mod.build_examples_for_game(rows, "g", "C", checkpoints=[20])
    assert ex[0]["runmin_done"] == 1
    rows2 = [_row(1, 10, 200), _row(2, 20, 190), _row(3, 30, 189)]
    ex2 = mod.build_examples_for_game(rows2, "g", "C", checkpoints=[20])
    assert ex2[0]["runmin_done"] == 0


def test_terminal_and_null_rows_excluded():
    rows = [_row(1, 10, 200), _row(2, 20, 210),
            _row(3, 30, 999, term=1),
            _row(4, 40, None),
            _row(5, 50, 220)]
    ex = mod.build_examples_for_game(rows, "g", "C", checkpoints=[10, 20])
    assert len(ex) == 2
    # Terminal 999 must not influence the peak; the valid peak is 220 at 50%.
    assert ex[0]["peak_band"] == mod.band_of(50)
    assert ex[0]["peak_band"] != mod.band_of(30)


def test_band_label_uses_game_wide_extremum():
    rows = [_row(1, 10, 200), _row(2, 20, 205), _row(3, 75, 240),
            _row(4, 90, 230)]
    ex = mod.build_examples_for_game(rows, "g", "C", checkpoints=[10, 20])
    assert all(e["peak_band"] == mod.band_of(75) for e in ex)
    assert all(e["runmin_band"] == mod.band_of(10) for e in ex)


def test_chronological_split_no_game_overlap():
    dates = {f"g{i}": f"2026-12-01T00:{i:02d}:00Z" for i in range(100)}
    train, val, test = mod.chronological_split(dates)
    assert train and val and test
    assert not (train & val) and not (train & test) and not (val & test)
    assert len(train) + len(val) + len(test) == 100
    # chronological ordering: every train date <= every test date
    assert max(dates[g] for g in train) <= min(dates[g] for g in test)


def test_auc_and_binary_metrics_basic():
    assert round(mod._auc([0, 0, 1, 1], [0.1, 0.4, 0.6, 0.9]), 6) == 1.0
    assert round(mod._auc([1, 0], [0.5, 0.5]), 6) == 0.5
    m = mod.binary_metrics([0, 1], [0.2, 0.8])
    assert m["accuracy"] == 1.0
    assert m["n"] == 2
