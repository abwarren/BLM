"""Research-only confirmation rule builders for the lifecycle manager.

V1 rules are preserved for backward compatibility and historical simulation
reproduction. V2 adds a multi-signal mandatory rule set where no single signal
can confirm a candidate. Thresholds are configuration, not validated edges.
"""
from typing import Any, Dict, List, Optional


def _num(ev: Dict[str, Any], key: str):
    v = ev.get(key)
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


# ---------------- V1 rules (preserved) ----------------
def rule_progress_window(candidate) -> Dict[str, Any]:
    ev = candidate.evidence
    p = _num(ev, "progress_pct")
    passed = p is not None and 70.0 <= p <= 92.0
    return {
        "name": "progress_in_entry_window",
        "passed": passed,
        "mandatory": True,
        "detail": f"progress_pct={p}",
    }


def rule_pace_gap(candidate) -> Dict[str, Any]:
    ev = candidate.evidence
    pg = _num(ev, "pace_gap")
    passed = pg is not None and pg < 0
    return {
        "name": "pace_gap_negative",
        "passed": passed,
        "mandatory": True,
        "detail": f"pace_gap={pg}",
    }


def rule_no_recent_line_spike(candidate) -> Dict[str, Any]:
    ev = candidate.evidence
    d1 = _num(ev, "line_delta_1")
    passed = d1 is None or d1 <= 3.0
    return {
        "name": "no_recent_line_spike",
        "passed": passed,
        "mandatory": True,
        "detail": f"line_delta_1={d1}",
    }


def rule_value_present(candidate) -> Dict[str, Any]:
    ev = candidate.evidence
    fair = _num(ev, "fair_total")
    line = _num(ev, "line")
    passed = fair is not None and line is not None and (line - fair) >= 2.0
    return {
        "name": "market_above_fair_by_2",
        "passed": passed,
        "mandatory": True,
        "detail": f"line={line} fair={fair}",
    }


def default_rules():
    return [rule_progress_window, rule_pace_gap, rule_no_recent_line_spike, rule_value_present]


# ---------------- V2 rules ----------------
DEFAULT_V2_CFG = {
    "min_progress": 60.0,
    "max_progress": 92.0,
    "min_p_drop": 0.70,
    "min_line_fair_edge": 2.0,
    "min_ev": 0.02,
    "min_under_odds": 1.30,
    "max_under_odds": 3.00,
    "min_market_edge_odds": 1.3,
    "max_market_age_sec": 15.0,
    "max_line_vol_5": 1.5,
    "max_line_up_jump": 2.0,
    "max_prediction_uncertainty": 0.25,
    "min_pace_gap": 0.0,  # required_pace - actual_pace; > 0 fully supports UNDER
}


def _r(name: str, passed: bool, detail: str) -> Dict[str, Any]:
    return {"name": name, "passed": bool(passed), "mandatory": True, "detail": detail}


def rules_v2(cfg: Optional[Dict[str, Any]] = None) -> List:
    c = dict(DEFAULT_V2_CFG)
    if cfg:
        c.update(cfg)

    def rule_progress(candidate):
        p = _num(candidate.evidence, "progress_pct")
        ok = p is not None and c["min_progress"] <= p <= c["max_progress"]
        return _r("progress_window", ok, f"progress_pct={p} window=[{c['min_progress']},{c['max_progress']}]")

    def rule_freshness(candidate):
        a = _num(candidate.evidence, "market_age_sec")
        ok = a is not None and a <= c["max_market_age_sec"]
        return _r("data_freshness", ok, f"market_age_sec={a} max={c['max_market_age_sec']}")

    def rule_prediction(candidate):
        p = _num(candidate.evidence, "p_drop")
        ok = p is not None and p >= c["min_p_drop"]
        return _r("predictive_evidence", ok, f"p_drop={p} min={c['min_p_drop']}")

    def rule_price_edge(candidate):
        fair = _num(candidate.evidence, "fair_total")
        line = _num(candidate.evidence, "line")
        ok = fair is not None and line is not None and (line - fair) >= c["min_line_fair_edge"]
        return _r("market_price_edge", ok, f"line={line} fair={fair} edge={None if (fair is None or line is None) else line-fair}")

    def rule_ev(candidate):
        ev = _num(candidate.evidence, "ev")
        ok = ev is not None and ev > c["min_ev"]
        return _r("expected_value", ok, f"ev={ev} min={c['min_ev']}")

    def rule_odds(candidate):
        o = _num(candidate.evidence, "under_odds")
        ok = o is not None and c["min_under_odds"] <= o <= c["max_under_odds"]
        return _r("odds_present_reasonable", ok, f"under_odds={o}")

    def rule_pace(candidate):
        pg = _num(candidate.evidence, "pace_gap")
        ok = pg is not None and pg > c["min_pace_gap"]
        return _r("scoring_pace_supports_under", ok, f"pace_gap(required-actual)={pg} min={c['min_pace_gap']}")

    def rule_movement(candidate):
        d1 = _num(candidate.evidence, "line_delta_1")
        ok = d1 is not None and d1 <= c["max_line_up_jump"]
        return _r("market_movement_no_up_spike", ok, f"line_delta_1={d1} max={c['max_line_up_jump']}")

    def rule_volatility(candidate):
        v = _num(candidate.evidence, "line_vol_5")
        ok = v is not None and v <= c["max_line_vol_5"]
        return _r("volatility", ok, f"line_vol_5={v} max={c['max_line_vol_5']}")

    def rule_uncertainty(candidate):
        u = _num(candidate.evidence, "prediction_uncertainty")
        ok = u is not None and u <= c["max_prediction_uncertainty"]
        return _r("prediction_uncertainty", ok, f"uncertainty={u} max={c['max_prediction_uncertainty']}")

    return [
        rule_progress,
        rule_freshness,
        rule_prediction,
        rule_price_edge,
        rule_ev,
        rule_odds,
        rule_pace,
        rule_movement,
        rule_volatility,
        rule_uncertainty,
    ]
