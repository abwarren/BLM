from __future__ import annotations
import os, sys, tempfile
import pytest

from ml.second_half_peak.data import (
    parse_period, split_halftime, build_features, build_game_record,
    clean_rows, FEATURE_COLUMNS, TARGET_COLUMNS,
)
from ml.second_half_peak.run_eval import chronological_split, regression_metrics, band_metrics, PEAK_TOTAL_EDGES
from ml.second_half_peak.ledger import persist_prediction, score_prediction, fetch_joined


def row(id, period, elapsed, progress, total, home, away, line=None, status="VALID", terminal=0, captured=None):
    return {
        "id": id, "source_game_id": "g1",
        "captured_at": captured or f"2026-01-01T00:00:{id:02d}Z",
        "home_score": home, "away_score": away, "total_points": total,
        "elapsed_game_minutes": elapsed, "total_game_minutes": 40.0,
        "progress_pct": progress, "live_total_line": line,
        "projected_final_total": None, "fair_total": None, "market_fair_difference": None,
        "over_price": None, "under_price": None,
        "period_label": period, "period_order": parse_period(period), "clock": None,
        "status": status, "terminal": terminal,
    }


def test_parse_period():
    assert parse_period("1st Quarter") == 1.0
    assert parse_period("2nd Quarter") == 2.0
    assert parse_period("Halftime") == 2.5
    assert parse_period("3rd Quarter") == 3.0
    assert parse_period("4th Quarter") == 4.0
    assert parse_period("Overtime") >= 5.0
    assert parse_period(None) is None


def test_halftime_boundary_uses_period_label_not_progress():
    # A 3rd-quarter row can have 50% progress; it must still be second half.
    rows = [
        row(1, "1st Quarter", 10, 25, 40, 20, 20, line=200),
        row(2, "2nd Quarter", 19.5, 48.75, 80, 40, 40, line=190),
        row(3, "3rd Quarter", 20.0, 50.0, 82, 41, 41, line=185),
        row(4, "4th Quarter", 30, 75, 120, 60, 60, line=175),
    ]
    first, second, meta = split_halftime(rows, "BETUAL_NBA", 40.0)
    assert meta["boundary_method"] == "period_label"
    assert [r["id"] for r in first] == [1, 2]
    assert [r["id"] for r in second] == [3, 4]


def test_halftime_boundary_elapsed_fallback():
    rows = [
        row(1, None, 5, 12.5, 20, 10, 10),
        row(2, None, 19, 47.5, 70, 35, 35),
        row(3, None, 21, 52.5, 75, 37, 38),
    ]
    first, second, meta = split_halftime(rows, "BETUAL_NBA", 40.0)
    assert meta["boundary_method"] == "elapsed_fallback"
    assert [r["id"] for r in first] == [1, 2]
    assert [r["id"] for r in second] == [3]


def test_second_half_target_excludes_first_half_peak():
    rows = [
        row(0, "1st Quarter", 5, 12.5, 20, 10, 10, line=215),
        row(1, "1st Quarter", 10, 25, 55, 30, 25, line=210),
        row(2, "2nd Quarter", 20, 50, 100, 50, 50, line=205),
        row(3, "3rd Quarter", 30, 75, 140, 70, 70, line=200),
        row(4, "4th Quarter", 40, 100, 190, 95, 95, line=190),
    ]
    rec, reason = build_game_record(rows, "BETUAL_NBA", 190, "ended")
    assert reason is None
    assert rec["halftime_total"] == 100
    assert rec["second_half_peak"] == 190  # not the first-half 100/55
    assert rec["second_half_peak_increment"] == 90
    assert rec["peak_period"] == "Q4"
    assert rec["first_half_peak"] == 100


def test_peak_within_second_half_not_first_half_value():
    # First-half peak > second-half observations; target still uses second-half max only.
    rows = [
        row(0, "1st Quarter", 5, 12.5, 30, 15, 15),
        row(1, "1st Quarter", 10, 25, 60, 30, 30),
        row(2, "2nd Quarter", 20, 50, 110, 55, 55),
        row(3, "3rd Quarter", 30, 75, 130, 65, 65),
        row(4, "4th Quarter", 40, 100, 150, 75, 75),
    ]
    rec, reason = build_game_record(rows, "BETUAL_NBA", 150, "ended")
    assert reason is None
    assert rec["second_half_peak"] == 150
    assert rec["second_half_peak_increment"] == 40


def test_features_causal_do_not_use_second_half():
    first = [row(0, "1st Quarter", 5, 12.5, 20, 10, 10, line=205),
             row(1, "1st Quarter", 10, 25, 40, 20, 20, line=200),
             row(2, "2nd Quarter", 20, 50, 80, 40, 40, line=195)]
    f1 = build_features(first, "BETUAL_NBA", 20.0)
    # Change second-half values: features built from first half must not change.
    rows_a = first + [row(3, "3rd Quarter", 30, 75, 120, 60, 60, line=190)]
    rows_b = first + [row(3, "3rd Quarter", 30, 75, 999, 500, 499, line=100)]
    ra, _ = build_game_record(rows_a, "BETUAL_NBA", 120, "ended")
    rb, _ = build_game_record(rows_b, "BETUAL_NBA", 999, "ended")
    for c in FEATURE_COLUMNS:
        assert ra[c] == rb[c] or (ra[c] != ra[c] and rb[c] != rb[c])
    assert set(FEATURE_COLUMNS).isdisjoint(set(TARGET_COLUMNS))


def test_exclusions():
    rows = [row(1, "1st Quarter", 10, 25, 40, 20, 20)]
    rec, reason = build_game_record(rows, "BETUAL_NBA", 40, "ended")
    assert rec is None and reason in ("missing_second_half", "insufficient_first_half_rows", "no_valid_rows")


def test_chronological_split_no_overlap():
    import pandas as pd
    df = pd.DataFrame({"first_seen_at": [f"2026-01-{i:02d}T00:00:00Z" for i in range(1, 21)],
                       "game_id": [f"g{i}" for i in range(20)]})
    tr, va, te = chronological_split(df)
    assert len(tr) + len(va) + len(te) == len(df)
    assert set(tr.game_id).isdisjoint(set(va.game_id))
    assert set(va.game_id).isdisjoint(set(te.game_id))
    assert max(tr.first_seen_at) < min(va.first_seen_at) <= max(va.first_seen_at) < min(te.first_seen_at)


def test_metrics_basic():
    y = [100.0, 110.0, 120.0]
    p = [102.0, 108.0, 120.0]
    m = regression_metrics(y, p)
    assert abs(m["mae"] - (4.0/3.0)) < 1e-9
    assert m["pct_within_5"] == 1.0
    bm = band_metrics(y, p, PEAK_TOTAL_EDGES)
    assert 0.0 <= bm["accuracy"] <= 1.0


def test_ledger_immutable():
    fd, path = tempfile.mkstemp(suffix=".db"); os.close(fd)
    try:
        rec = {"game_id": "g1", "halftime_ts": "2026-01-01T00:20:00Z", "halftime_total": 100.0,
               "predicted_second_half_peak": 180.0, "predicted_peak_increment": 80.0,
               "interval_low_80": 160.0, "interval_high_80": 200.0,
               "interval_low_90": 150.0, "interval_high_90": 210.0,
               "model_version": "v1", "target_mode": "halftime",
               "confidence": 0.5, "features_json": {"halftime_total": 100.0}}
        assert persist_prediction(path, rec) is True
        assert persist_prediction(path, rec) is False  # immutable: no update
        assert score_prediction(path, "g1", "v1", 190.0, 90.0, "Q4") is True
        joined = fetch_joined(path)
        assert len(joined) == 1
        assert joined[0]["predicted_second_half_peak"] == 180.0
        assert joined[0]["actual_second_half_peak"] == 190.0
    finally:
        os.unlink(path)
