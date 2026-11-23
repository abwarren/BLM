"""SCORE PROVABILITY — when a score can support a pace condition at all.

Why this module exists (2026-11-23 review, defect B4):

  The alert page showed an ACTIVE 75%-class alert with

      Score at Trigger: 0.0   Required: 17.54   Gap -17.54   Strength >=1.35

  for a game rendered as "4th Quarter, 12:00, 0-0".  ``required_pts_per_min``
  is ``(line - total) / remaining`` (``clean_metrics.pace_metrics``), so a
  zero total does not mean "a slow game" — it means the arithmetic was done
  against a scoreboard that does not exist yet, and the result is a maximal
  UNDER out of nothing.  The same phantom is already documented and refused
  on the EXECUTION side by ``trade_window.score_reason`` (which is why that
  function exists at all); the ALERT layer had no equivalent leg, so the
  panel could advertise a condition the engine would never take.

  ``blm_v4/live_analytics/under_alert.py`` is frozen byte-for-byte by
  ``tests/test_trade_move_filter_2026_10_12.py`` and
  ``tests/test_trade_competition_exclusion_2026_10_13.py`` (the production
  condition — 75%, strict 1.04 — must never drift silently), so the leg
  lives here, beside it, and is applied by the API where the eligibility
  verdict is assembled.  The condition itself is untouched.

Scope, deliberately narrow:

  * A PRESENT but impossible score (0, negative, non-finite, unparsable)
    refuses the alert.  At a 75% checkpoint both sides have played three
    quarters, so 0-0 is not a real state.
  * An ABSENT score (``None``) is NOT gated, for the same reason
    ``score_reason`` leaves it alone: with no total there is no
    ``required_pts_per_min`` either, so the pace layer has already failed
    closed and there is nothing to suppress.
  * The leg can only SUPPRESS.  An already-ineligible verdict keeps its own
    (more informative) reason; nothing here can create an alert.
"""
from __future__ import annotations

from typing import Any, Optional


def _finite(value: Any) -> Optional[float]:
    """The value as a finite float, else None (booleans excluded)."""
    if value is None or isinstance(value, bool):
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if f == f and f not in (float("inf"), float("-inf")) else None


def scored_points_provable(scored_points: Any) -> bool:
    """True when a PRESENT score can support a pace condition.

    ``None`` returns True by contract — absence is handled upstream by the
    pace layer, which computes no required pace without a total.
    """
    if scored_points is None:
        return True
    p = _finite(scored_points)
    return p is not None and p > 0


def alert_eligibility_with_score(eligibility: dict,
                                 scored_points: Any) -> dict:
    """Apply the SCORE-PROVABILITY leg to an existing eligibility verdict.

    Returns the verdict unchanged when it is already ineligible or when the
    score is provable (or absent), and ``{"eligible": False, "reason":
    "no_score"}`` when a present score cannot support the condition — the
    0-0-at-75% phantom.  Both alert families (the production 75% alert and
    the Q3 break) consume the same eligibility, so one leg covers them.
    """
    if not (eligibility or {}).get("eligible"):
        return eligibility
    if scored_points_provable(scored_points):
        return eligibility
    return {"eligible": False, "reason": "no_score"}
