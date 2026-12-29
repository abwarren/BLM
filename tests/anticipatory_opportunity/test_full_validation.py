"""Tests for game-level full chronological validation helpers."""

from __future__ import annotations

import numpy as np

from blm_v4.anticipatory_opportunity.full_validation import (
    bootstrap_game_metrics,
    build_game_level_example,
    select_game_checkpoint,
    summarise_game_level,
    threshold_selection,
)


def _rows(n=8):
    rows = []
    for i in range(n):
        p = i * 12.0
        rows.append({
            "captured_at": f"2026-12-13T10:{i:02d}:00Z",
            "progress_pct": p,
            "live_total_line": 200.0 + i,
            "elapsed_game_minutes": 4.0 + 4.0 * i,
            "total_points": 20 + 10 * i,
            "projected_final_total": 210.0 + i,
            "fair_total": 209.0 + i,
            "pace_gap": 0.5,
            "recent_pace_1m": 1.2,
            "pace_acceleration": 0.0,
        })
    return rows


def test_select_game_checkpoint_uses_first_eligible_at_or_after_target():
    rows = _rows(11)  # progress 0,12,...,120
    assert select_game_checkpoint(rows, target_progress_pct=70.0) == 6
    assert select_game_checkpoint(rows, target_progress_pct=50.0) == 5


def test_select_game_checkpoint_requires_future_rows():
    rows = _rows(4)  # progress 0,12,24,36; none >=70
    assert select_game_checkpoint(rows, target_progress_pct=70.0) is None
    rows = _rows(11)
    assert select_game_checkpoint(rows, target_progress_pct=70.0, min_future=3) == 6
    # with 5 future rows required, index 6 is no longer eligible
    assert select_game_checkpoint(rows, target_progress_pct=70.0, min_future=5) is None


def test_build_game_level_example_has_no_future_in_features():
    rows = _rows(11)
    ex = build_game_level_example(
        rows, game_id="G1", start_ts="2026-12-13T09:00:00Z",
        classification="CYBER_2K26", target_progress_pct=70.0,
    )
    assert ex is not None
    assert ex["checkpoint_index"] == 6
    assert ex["observation_timestamp"] == rows[6]["captured_at"]
    # changing rows after the checkpoint must not change features
    rows2 = [dict(r) for r in rows]
    for r in rows2[7:]:
        r["live_total_line"] = 999.0
    ex2 = build_game_level_example(
        rows2, game_id="G1", start_ts="2026-12-13T09:00:00Z",
        classification="CYBER_2K26", target_progress_pct=70.0,
    )
    assert ex["features"] == ex2["features"]


def test_threshold_selection_reports_coverage_and_precision():
    y = np.array([1, 1, 0, 0])
    p = np.array([0.95, 0.85, 0.60, 0.40])
    rows = threshold_selection(y, p, [0.80, 0.90])
    by_t = {r["threshold"]: r for r in rows}
    assert by_t[0.80]["n_selected"] == 2
    assert by_t[0.80]["coverage"] == 0.5
    assert by_t[0.80]["precision"] == 1.0
    assert by_t[0.80]["recall"] == 1.0
    assert by_t[0.90]["n_selected"] == 1
    assert by_t[0.90]["precision"] == 1.0


def test_bootstrap_game_metrics_has_ci_shape():
    y = np.array([1, 0, 1, 0, 1, 0, 1, 0])
    p = np.array([0.9, 0.2, 0.8, 0.4, 0.7, 0.3, 0.6, 0.1])
    out = bootstrap_game_metrics(y, p, threshold=0.5, n_boot=50)
    assert out["n_boot"] == 50
    assert len(out["auc_ci95"]) == 2
    assert out["auc_ci95"][0] <= out["auc_ci95"][1]


def test_summarise_game_level_handles_single_class():
    ex = [{"peak_event": 1, "min_event": 0}, {"peak_event": 1, "min_event": 0}]
    raw = [0.7, 0.8]
    cal = [0.6, 0.9]
    out = summarise_game_level(ex, raw, cal, raw, cal)
    assert out["n_games"] == 2
    assert out["peak_event"]["auc_raw"] is None
    assert out["min_event"]["base_rate"] == 0.0
