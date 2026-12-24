"""Tests for LLM benchmark v2 oracles, schema validation and case design."""
from __future__ import annotations

from ml.best_under_v3.llm_benchmark import (
    DECISION_CASES,
    ERROR_CASES,
    EV_CASES,
    ERROR_LABELS,
    lenient_json,
    oracle_entry,
    oracle_error,
    oracle_ev,
    strict_json,
    validate_decision_schema,
    validate_ev_schema,
    verify_oracles,
)


def test_oracles_self_consistent():
    assert verify_oracles()["decision_cases"] == str(len(DECISION_CASES))


def test_entry_rule_boundaries():
    assert oracle_entry(0.05, 0.05) == "ENTER"      # equal positive -> ENTER
    assert oracle_entry(0.0, 0.0) == "REJECT"       # equal zero -> REJECT
    assert oracle_entry(0.0, 0.04) == "WAIT"
    assert oracle_entry(0.03, 0.0) == "ENTER"
    assert oracle_entry(-0.02, 0.01) == "WAIT"
    assert oracle_entry(0.01, -0.02) == "ENTER"
    assert oracle_entry(-0.01, -0.10) == "REJECT"
    assert oracle_entry(0.001, 0.0005) == "ENTER"


def test_entry_expected_cases_match_oracle():
    for c in DECISION_CASES:
        assert c["expected"] == oracle_entry(c["current_ev"], c["future_ev"])
    kinds = {c["expected"] for c in DECISION_CASES}
    assert kinds == {"ENTER", "WAIT", "REJECT"}


def test_decision_cases_include_boundary_and_contradiction():
    names = {c["name"] for c in DECISION_CASES}
    for must in ["boundary_tie_positive", "boundary_zero_tie",
                 "contradiction_neg_to_pos", "contradiction_pos_to_neg"]:
        assert must in names


def test_ev_oracle_values():
    assert abs(oracle_ev(0.5, 2.0) - 0.0) < 1e-12
    assert abs(oracle_ev(0.55, 1.9) - 0.045) < 1e-12
    assert abs(oracle_ev(0.0, 2.0) - (-1.0)) < 1e-12
    assert abs(oracle_ev(1.0, 1.85) - 0.85) < 1e-12
    assert abs(oracle_ev(0.45, 1.9, 0.10) - (-0.045)) < 1e-12


def test_ev_cases_expected_match_oracle():
    for c in EV_CASES:
        assert abs(c["expected_ev"] - oracle_ev(c["p_win"], c["odds"], c["p_push"])) < 1e-9
    names = {c["name"] for c in EV_CASES}
    assert "push_case" in names and "break_even" in names


def test_error_rule_boundaries():
    assert oracle_error(0.0, 4.5, 84.0, 99.0) == "CENSORED_PEAK"
    assert oracle_error(5.0, 3.0, 98.0, 60.0) == "MODEL_UNDERPREDICTED"  # exactly +2
    assert oracle_error(1.0, 3.0, 98.0, 60.0) == "MODEL_OVERPREDICTED"   # exactly -2
    assert oracle_error(0.0, 0.0, 90.0, 95.0) == "LATE_PEAK"             # last 90 not <90
    assert oracle_error(9.0, 2.0, 85.0, 99.0) == "MODEL_UNDERPREDICTED"  # priority order
    assert oracle_error(2.0, 2.0, 98.0, 80.0) == "MODEL_OVERPREDICTED"   # fallback


def test_error_cases_expected_match_oracle_and_labels():
    for c in ERROR_CASES:
        assert c["expected"] == oracle_error(c["actual_rise"], c["predicted_rise"],
                                             c["last_progress"], c["peak_progress"])
        assert c["expected"] in ERROR_LABELS
    names = {c["name"] for c in ERROR_CASES}
    assert "boundary_under_eq_plus2" in names
    assert "boundary_over_eq_minus2" in names
    assert "contradiction_low_last_but_underpredicted" in names


def test_schema_validation_accepts_good_and_rejects_bad():
    good = {"entry": "ENTER", "confidence": 0.9, "reason": "current EV is higher"}
    ok, msg = validate_decision_schema(good)
    assert ok and msg == "ok"
    for bad in [
        {"entry": "BET", "confidence": 0.9, "reason": "x"},
        {"entry": "ENTER", "confidence": 1.5, "reason": "x"},
        {"entry": "ENTER", "confidence": 0.9, "reason": ""},
        {"entry": "ENTER", "confidence": 0.9},
        {"entry": "ENTER", "confidence": 0.9, "reason": "x", "extra": 1},
    ]:
        ok, _ = validate_decision_schema(bad)
        assert not ok


def test_strict_and_lenient_json():
    assert strict_json('{"entry":"ENTER","confidence":0.9,"reason":"r"}') is not None
    assert strict_json('```json\n{"entry":"ENTER"}\n```') is None
    assert strict_json('Here is the JSON: {"entry":"ENTER"}') is None
    assert lenient_json('```json\n{"entry":"ENTER"}\n```') == {"entry": "ENTER"}
    assert lenient_json('blah {"ev": 0.04} done') == {"ev": 0.04}


def test_ev_schema_validation():
    assert validate_ev_schema({"ev": 0.05})[0]
    assert not validate_ev_schema({"ev": "0.05"})[0]
    assert not validate_ev_schema({"ev": 0.05, "x": 1})[0]
    assert not validate_ev_schema({"value": 0.05})[0]
