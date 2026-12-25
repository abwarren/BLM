"""Tests for point-in-time label construction."""

from __future__ import annotations

from blm_v4.anticipatory_opportunity.labels import build_labels, build_dataset


def _rows():
    return [
        {"captured_at": "t0", "live_total_line": 200.0, "progress_pct": 10.0},
        {"captured_at": "t1", "live_total_line": 205.0, "progress_pct": 30.0},
        {"captured_at": "t2", "live_total_line": 212.0, "progress_pct": 60.0},
        {"captured_at": "t3", "live_total_line": 208.0, "progress_pct": 80.0},
        {"captured_at": "t4", "live_total_line": 203.0, "progress_pct": 100.0},
    ]


def test_build_labels_no_leakage():
    rows = _rows()
    lab = build_labels(rows, 1)
    # prediction at index 1 (205.0); future includes 212,208,203
    assert lab.current_total == 205.0
    assert lab.future_peak == 212.0
    assert lab.future_minimum == 203.0
    assert lab.peak_increment == 7.0
    assert lab.min_decrement == 2.0
    assert lab.peak_timing_progress == 60.0
    assert lab.min_timing_progress == 100.0
    assert lab.n_future == 3


def test_build_labels_last_checkpoint_no_future():
    rows = _rows()
    lab = build_labels(rows, len(rows) - 1)
    assert lab.n_future == 0
    assert lab.future_peak is None
    assert lab.has_future_peak is False


def test_build_dataset_filters_min_future():
    game_rows = [("g1", _rows())]
    ds = build_dataset(game_rows, min_future=2)
    # last two checkpoints (indices 3,4) have <2 future -> excluded
    assert len(ds) == 3
    assert all(d["game_identity"] == "g1" for d in ds)
    # first checkpoint has 4 future
    assert ds[0]["n_future"] == 4


def test_no_opportunity_explicit_not_in_labels():
    # labels module does not fabricate; ensure None handled
    rows = [{"captured_at": "t0", "live_total_line": 200.0, "progress_pct": 10.0}]
    lab = build_labels(rows, 0)
    assert lab.n_future == 0
    assert lab.future_peak is None
