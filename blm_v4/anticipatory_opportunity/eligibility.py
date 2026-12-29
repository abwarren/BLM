"""Fail-closed eligibility gate for Opportunity Engine research rows.

Every row used as a prediction input must carry a verified, fresh (LIVE)
market line and a valid, non-terminal observation state. Any doubt about the
market (missing line, unknown/stale status, unknown or excessive age) is
refused. The gate never substitutes an older line and never treats an
unrecognised status as live.

Two levels:

* ``row_eligibility(row, ...)`` — one projection+observation row on its own.
* ``filter_eligible_rows(rows, ...)`` — one game, time-ordered. Applies the
  row gate and refuses rows that break sequence integrity (timestamp
  reversal, score regression, progress regression) relative to the last
  accepted row.

Rejected rows are always returned with reason codes; nothing is dropped
silently. This package does not write to any database.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Optional

DEFAULT_MAX_MARKET_AGE_SECONDS = 300.0  # matches pace_projector.FRESH_LINE_SECONDS
DEFAULT_CUTOFF = "2026-12-18T09:42:39Z"  # torn raw cut-off; later rows excluded

# Row-level reason codes
ROW_OK = "OK"
TIMESTAMP_MISSING = "TIMESTAMP_MISSING"
TIMESTAMP_INVALID = "TIMESTAMP_INVALID"
POST_CUTOFF = "POST_CUTOFF"
MARKET_LINE_MISSING = "MARKET_LINE_MISSING"
MARKET_LINE_INVALID = "MARKET_LINE_INVALID"
MARKET_STATUS_MISSING = "MARKET_STATUS_MISSING"
MARKET_STATUS_UNKNOWN = "MARKET_STATUS_UNKNOWN"
MARKET_STALE = "MARKET_STALE"
MARKET_AGE_UNKNOWN = "MARKET_AGE_UNKNOWN"
MARKET_AGE_ABOVE_LIMIT = "MARKET_AGE_ABOVE_LIMIT"
OBS_STATUS_PREFIX = "OBS_STATUS_"
TERMINAL_ROW = "TERMINAL_ROW"
NOT_PREDICTIVE_ELIGIBLE = "NOT_PREDICTIVE_ELIGIBLE"
CLOCK_MISSING = "CLOCK_MISSING"
PROGRESS_OUT_OF_RANGE = "PROGRESS_OUT_OF_RANGE"
SCORE_MISSING = "SCORE_MISSING"
SCORE_NEGATIVE = "SCORE_NEGATIVE"
SCORE_MISMATCH = "SCORE_MISMATCH"

# Sequence-level reason codes
TIMESTAMP_REVERSAL = "TIMESTAMP_REVERSAL"
SCORE_REGRESSION = "SCORE_REGRESSION"
PROGRESS_REGRESSION = "PROGRESS_REGRESSION"


def _parse_ts(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _finite(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(v) or math.isinf(v):
        return None
    return v


def row_eligibility(
    row: Mapping[str, Any],
    *,
    cutoff: str = DEFAULT_CUTOFF,
    max_market_age_seconds: float = DEFAULT_MAX_MARKET_AGE_SECONDS,
) -> dict[str, Any]:
    """Return ``{"eligible": bool, "reasons": [str, ...]}`` for one row.

    Fail-closed: every check must pass. ``cutoff`` is the exclusive upper
    bound on the observation timestamp (ISO-8601, UTC).
    """
    reasons: list[str] = []

    # 1. Timestamp and pre-cutoff window
    ts = _parse_ts(row.get("captured_at"))
    cutoff_dt = _parse_ts(cutoff)
    if row.get("captured_at") is None:
        reasons.append(TIMESTAMP_MISSING)
    elif ts is None:
        reasons.append(TIMESTAMP_INVALID)
    elif cutoff_dt is not None and ts >= cutoff_dt:
        reasons.append(POST_CUTOFF)

    # 2. Market line must exist and be usable
    line = _finite(row.get("live_total_line"))
    if row.get("live_total_line") is None:
        reasons.append(MARKET_LINE_MISSING)
    elif line is None or line <= 0:
        reasons.append(MARKET_LINE_INVALID)

    # 3. Market status must be provably LIVE (fail closed)
    status = row.get("market_status")
    if status is None or str(status).strip() == "":
        reasons.append(MARKET_STATUS_MISSING)
    else:
        s = str(status).strip().upper()
        if s == "STALE":
            reasons.append(MARKET_STALE)
        elif s == "MISSING":
            reasons.append(MARKET_STATUS_MISSING)
        elif s != "LIVE":
            reasons.append(MARKET_STATUS_UNKNOWN)

    # 4. Market age must be known and within the freshness bound
    age = _finite(row.get("market_age_seconds"))
    if age is None:
        # Only an already-LIVE row may fall back to the captured timestamps;
        # unknown age on its own is refused.
        if MARKET_STATUS_MISSING not in reasons and MARKET_STATUS_UNKNOWN not in reasons:
            mts = _parse_ts(row.get("market_captured_at"))
            if ts is not None and mts is not None:
                age = max(0.0, (ts - mts).total_seconds())
    if age is None:
        if line is not None:
            reasons.append(MARKET_AGE_UNKNOWN)
    elif age < 0 or age > float(max_market_age_seconds):
        reasons.append(MARKET_AGE_ABOVE_LIMIT)

    # 5. Observation status must be VALID
    obs_status = row.get("status")
    if obs_status is None:
        reasons.append(OBS_STATUS_PREFIX + "MISSING")
    elif str(obs_status).strip().upper() != "VALID":
        reasons.append(OBS_STATUS_PREFIX + str(obs_status).strip().upper())

    # 6. Terminal rows are settlement/audit only
    if row.get("terminal"):
        reasons.append(TERMINAL_ROW)

    # 7. Must be explicitly predictive-eligible
    if "predictive_eligible" in row and not row.get("predictive_eligible"):
        reasons.append(NOT_PREDICTIVE_ELIGIBLE)

    # 8. Clock/progress
    progress = _finite(row.get("progress_pct"))
    if row.get("progress_pct") is None:
        reasons.append(CLOCK_MISSING)
    elif progress is None or progress < 0 or progress >= 100:
        reasons.append(PROGRESS_OUT_OF_RANGE)

    # 9. Score consistency (when score fields are supplied)
    home = _finite(row.get("home_score"))
    away = _finite(row.get("away_score"))
    total = _finite(row.get("total_points"))
    if any(k in row for k in ("home_score", "away_score")):
        if total is None or home is None or away is None:
            reasons.append(SCORE_MISSING)
        else:
            if home < 0 or away < 0 or total < 0:
                reasons.append(SCORE_NEGATIVE)
            elif abs((home + away) - total) > 1e-6:
                reasons.append(SCORE_MISMATCH)

    return {"eligible": not reasons, "reasons": reasons}


def filter_eligible_rows(
    rows: Iterable[Mapping[str, Any]],
    *,
    cutoff: str = DEFAULT_CUTOFF,
    max_market_age_seconds: float = DEFAULT_MAX_MARKET_AGE_SECONDS,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Apply the row gate and sequence checks to one time-ordered game.

    Returns ``(accepted, rejected)``. Each rejected entry is
    ``{"index": int, "reasons": [str, ...]}``. Sequence checks compare
    against the last accepted row, so a stale row can never reset the
    baseline used to detect regressions.
    """
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    last_ts: Optional[datetime] = None
    last_total: Optional[float] = None
    last_progress: Optional[float] = None

    for i, row in enumerate(rows):
        res = row_eligibility(
            row, cutoff=cutoff, max_market_age_seconds=max_market_age_seconds,
        )
        reasons = list(res["reasons"])
        if res["eligible"]:
            ts = _parse_ts(row.get("captured_at"))
            total = _finite(row.get("total_points"))
            progress = _finite(row.get("progress_pct"))
            if last_ts is not None and ts is not None and ts < last_ts:
                reasons.append(TIMESTAMP_REVERSAL)
            if last_total is not None and total is not None and total < last_total:
                reasons.append(SCORE_REGRESSION)
            if last_progress is not None and progress is not None and progress < last_progress:
                reasons.append(PROGRESS_REGRESSION)
        if reasons:
            rejected.append({"index": i, "reasons": reasons})
            continue
        accepted.append(dict(row))
        last_ts = _parse_ts(row.get("captured_at"))
        last_total = _finite(row.get("total_points"))
        last_progress = _finite(row.get("progress_pct"))

    return accepted, rejected


def summarise_rejections(rejected: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    """Count reason codes across rejected rows (a row may have several)."""
    counts: dict[str, int] = {}
    for item in rejected:
        for reason in item.get("reasons", ()):
            counts[reason] = counts.get(reason, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))
