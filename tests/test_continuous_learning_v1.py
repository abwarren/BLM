import os
import sys
import tempfile

sys.path.insert(0, "/home/ubuntu/blm-opp-research")

from blm_v4.opportunity_research_v2.continuous_learning import (
    LedgerError,
    PredictionLedger,
    attribute_error,
    challenger_gate,
    compute_errors,
)


def test_append_only_prediction_and_outcome():
    fd, path = tempfile.mkstemp(suffix=".jsonl")
    os.close(fd)
    try:
        os.remove(path)
        led = PredictionLedger(path)
        led.record_prediction("g1", "v1", 0.7, recorded_at="2026-12-01T10:00:00Z", line=220.0, odds=1.8)
        try:
            led.record_prediction("g1", "v1", 0.7, recorded_at="2026-12-01T10:00:00Z", line=220.0, odds=1.8)
            assert False
        except LedgerError:
            pass
        led.record_outcome("g1", 215.0, recorded_at="2026-12-01T12:00:00Z")
        # same outcome idempotent
        led.record_outcome("g1", 215.0)
        try:
            led.record_outcome("g1", 225.0)
            assert False
        except LedgerError:
            pass
        preds, outs = led.snapshot()
        assert len(preds) == 1 and outs["g1"]["final_total"] == 215.0
    finally:
        if os.path.exists(path):
            os.remove(path)


def test_compute_errors_and_attribution():
    fd, path = tempfile.mkstemp(suffix=".jsonl")
    os.close(fd)
    try:
        os.remove(path)
        led = PredictionLedger(path)
        led.record_prediction("g1", "v1", 0.8, recorded_at="2026-12-01T10:00:00Z", line=220.0)
        led.record_prediction("g2", "v1", 0.8, recorded_at="2026-12-01T10:01:00Z", line=230.0, data_flags=["stale_quote"])
        led.record_outcome("g1", 215.0)
        led.record_outcome("g2", 215.0)
        rows = compute_errors(led, prediction_std=10.0)
        by = {r["game_id"]: r for r in rows}
        assert by["g1"]["actual_under"] == 1
        assert abs(by["g1"]["brier"] - 0.04) < 1e-9
        assert by["g1"]["error_class"] == "VARIANCE"
        assert by["g2"]["error_class"] == "DATA_ERROR"
    finally:
        if os.path.exists(path):
            os.remove(path)


def test_attribute_error_levels():
    assert attribute_error(5.0, 10.0) == "VARIANCE"
    assert attribute_error(35.0, 10.0) == "GENUINE_MODEL_ERROR"
    assert attribute_error(0.0, 10.0, ["replay_row"]) == "DATA_ERROR"


def test_challenger_gate_never_auto_promotes():
    res = challenger_gate(
        {"auc": 0.70, "brier": 0.21},
        {"auc": 0.75, "brier": 0.19},
        n_games=500,
    )
    assert res["eligible_for_manual_review"] is True
    assert res["auto_promoted"] is False
    res2 = challenger_gate(
        {"auc": 0.70, "brier": 0.21},
        {"auc": 0.701, "brier": 0.209},
        n_games=10,
    )
    assert res2["eligible_for_manual_review"] is False
    assert res2["auto_promoted"] is False
