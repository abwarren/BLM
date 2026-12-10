"""The served ``under_alert_rung`` block is display-only and canonical (2026-12-10).

Operator request: show Req / Act / Avg / Req÷Avg (gate) / Act÷Avg / To rung /
Gap / P on the dashboard.  "To rung" is the live line's position against the
FROZEN trigger line expressed in the market's OWN rung size — a betting-rule
quantity, so it is computed SERVER-SIDE by the ONE canonical implementation in
``blm_v4.betting.rung`` (docs/rag/13_AUTOBET_RUNG.md).  The dashboard renders
the served value verbatim and never re-derives it.

These tests pin the payload block's contract:

  * it encodes the canonical ``rungs_moved`` (not a point difference);
  * -1 rung is ALLOW and -2 is REJECT (the canonical boundary);
  * an unprovable rung size / missing operand reports ``None`` (fail closed,
    never a guessed 0.5);
  * the block is a DISPLAY sibling — it cannot raise and it is not part of
    ``under_alert``, so it can never change an alert or an execution decision.
"""
from __future__ import annotations

import pytest

from blm_v4.api import _rung_position_block
from blm_v4.betting import rung


LADDER = [204.5, 205.0, 205.5]


def test_one_rung_down_is_allowed():
    block = _rung_position_block(
        {"total_line": 205.0, "observed_lines": LADDER}, 205.5)
    assert block["rung_size"] == 0.5
    assert block["rungs_moved"] == -1.0
    assert block["decision"] == rung.ALLOW


def test_two_rungs_down_is_rejected():
    block = _rung_position_block(
        {"total_line": 204.5, "observed_lines": LADDER}, 205.5)
    assert block["rungs_moved"] == -2.0
    assert block["decision"] == rung.REJECT
    assert block["reason"] == rung.R_MOVED_TOO_FAR


def test_upward_move_is_allowed():
    block = _rung_position_block(
        {"total_line": 206.5, "observed_lines": LADDER}, 205.5)
    assert block["rungs_moved"] == 2.0
    assert block["decision"] == rung.ALLOW


def test_ambiguous_ladder_fails_closed_without_a_guess():
    block = _rung_position_block(
        {"total_line": 205.0, "observed_lines": [205.0]}, 205.5)
    assert block["rung_size"] is None
    assert block["rungs_moved"] is None
    assert block["decision"] == rung.REJECT


def test_missing_trigger_line_fails_closed():
    block = _rung_position_block(
        {"total_line": 205.0, "observed_lines": LADDER}, None)
    assert block["rungs_moved"] is None
    assert block["reason"] == rung.R_MARKET_MISSING


@pytest.mark.parametrize("market", [
    None,
    {},
    {"observed_lines": "junk"},
    {"total_line": "n/a", "observed_lines": LADDER},
])
def test_malformed_market_never_raises(market):
    block = _rung_position_block(market, 205.5)
    assert set(block) == {"rung_size", "rungs_moved", "decision", "reason"}


def test_block_delegates_to_the_one_canonical_decision():
    market = {"total_line": 203.5, "observed_lines": LADDER}
    block = _rung_position_block(market, 205.5)
    canonical = rung.under_rung_decision(
        market["total_line"], 205.5, rung.infer_rung_size(LADDER))
    assert block["decision"] == canonical["decision"]
    assert block["reason"] == canonical["reason"]
    assert block["rungs_moved"] == canonical["rungs_moved"]
