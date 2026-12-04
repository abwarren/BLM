"""Regression: project() must never fabricate a placeholder expected_total.

2026-12-04: every BETUAL virtual game had zero rows in `pokerbet.snapshots`
(the DB is torn, so every write is deferred).  `project([])` then took the
``pace = total_line if total_line else 100.0`` fallback and returned
``expected_total = 100.0``, which was stamped on every clean observation as
`projected_final_total` / `fair_total` for four days.  A total of 100 sits
far below every basketball line, so the field read as a maximum-confidence
UNDER on every game while carrying no information at all.

Invariant: no observations -> no projection.  A number is only ever
returned when there is observed evidence (a scoring rate and/or a line).
"""

from __future__ import annotations

from blm_v4.projection import project


def _row(**over):
    row = {
        "classification": "BETUAL_NBA",
        "captured_at": "2026-12-04T11:00:00.000000Z",
        "quarter": None,
        "period_label": "4th Quarter",
        "clock": "05:00",
        "home_score": 100,
        "away_score": 90,
        "total_line": None,
    }
    row.update(over)
    return row


def test_empty_history_has_no_projection():
    p = project([])
    assert p["expected_total"] is None
    assert p["home_projection"] is None
    assert p["away_projection"] is None
    assert p["pace"] is None
    assert p["market_total"] is None


def test_empty_history_is_never_a_placeholder_number():
    """The exact defect: 100.0 (or any constant) must not appear."""
    for _ in range(3):
        assert project([])["expected_total"] is None


def test_no_line_still_projects_from_observed_pace():
    """A live row with no market line keeps its pace-based projection."""
    p = project([_row()])
    assert p["pace"] is not None
    assert p["expected_total"] is not None
    assert p["expected_total"] >= 190.0


def test_market_total_is_observed_line_only():
    assert project([_row(total_line=200.5)])["market_total"] == 200.5
    assert project([])["market_total"] is None
