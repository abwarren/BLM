from __future__ import annotations

import json

from blm_v4.anticipatory_opportunity.strategy_v2_experiment import (
    bootstrap_ci,
    is_verified,
    summarize,
)


def test_is_verified_requires_raw_ok_and_total_match():
    raw = {"1": {"status": "OK", "total": 200, "home": 100, "away": 100}}
    assert is_verified("1", 200, raw) is True
    assert is_verified("1", 199, raw) is False
    assert is_verified("1", 200, {"1": {"status": "PENDING", "total": 200}}) is False
    assert is_verified("missing", 200, raw) is False
    assert is_verified("1", 200, {"1": {"status": "OK", "total": None}}) is False


def test_bootstrap_ci_returns_bounds_or_none():
    lo, hi = bootstrap_ci([1.0, -1.0, 1.0, -1.0] * 20)
    assert lo is not None and hi is not None
    assert lo <= hi
    assert bootstrap_ci([]) == (None, None)
    assert bootstrap_ci([1.0]) == (None, None)


def test_summarize_counts_only_verified_accepted():
    opps = [
        {"decision": "ACCEPT", "settlement_status": "verified", "provider": "CYBER_2K26",
         "profit": 0.8, "clv": 1.2, "outcome": "win"},
        {"decision": "ACCEPT", "settlement_status": "unverified", "provider": "CYBER_2K26",
         "profit": None, "clv": 0.5, "outcome": None},
        {"decision": "REJECT", "settlement_status": "unverified", "provider": "CYBER_2K26",
         "profit": None, "clv": None, "outcome": None, "reason": "no_entry_price"},
    ]
    s = summarize(opps)
    assert s["candidates"] == 3
    assert s["accepted"] == 2
    assert s["rejected"] == 1
    assert s["accepted_verified"] == 1
    assert s["accepted_unverified"] == 1
    assert s["n_profit"] == 1
    assert s["roi_pct"] == 80.0
    assert s["rejected_reasons"] == {"no_entry_price": 1}


def test_frozen_configs_are_present_and_immutable_shape():
    cfg = json.loads(open("analysis/strategy_v2_frozen_configs.json").read())
    assert cfg["freeze_date"] == "2026-12-29"
    assert set(cfg["configs"].keys()) == {"baseline", "A", "B", "C", "D", "E"}
    assert cfg["configs"]["baseline"]["entry_progress_min"] == 70.0
    assert cfg["configs"]["A"]["entry_progress_min"] == 75.0
    assert cfg["configs"]["B"]["entry_progress_min"] == 80.0
    assert cfg["configs"]["C"]["entry_progress_min"] == 85.0
    assert cfg["configs"]["D"]["filters"]["pace_difference_max"] == 0.0
    assert cfg["configs"]["E"]["filters"]["under_price_max"] == 2.00
    # train cutoff preserved
    assert cfg["training_cutoff"] == "2026-12-03T19:12:00Z"


def test_ledger_has_required_columns():
    import csv
    rows = list(csv.DictReader(open("analysis/strategy_v2_opportunity_ledger.csv")))
    assert rows
    required = {
        "game_id", "provider", "first_seen_at", "strategy", "progress",
        "entry_line", "under_price", "over_price", "stake", "market_age",
        "market_status", "pace_difference", "market_fair_difference",
        "decision", "reason", "closing_line", "clv", "settlement_status",
        "final_total", "outcome", "profit",
    }
    assert required.issubset(set(rows[0].keys()))
    # accepted and rejected both present
    decisions = {r["decision"] for r in rows}
    assert decisions == {"ACCEPT", "REJECT"}
    # no verified settled in current test split (invariant for this run)
    verified = [r for r in rows if r["settlement_status"] == "verified"]
    assert verified == []  # 0 verified test-split outcomes (documented blocker)
