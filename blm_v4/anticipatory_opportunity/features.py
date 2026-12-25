"""Prediction-time feature construction (no leakage).

All features are computed from rows[0..prediction_index] only.
"""

from __future__ import annotations

from typing import Optional, Sequence

import numpy as np


def _vals(rows, key):
    out = []
    for r in rows:
        v = r.get(key)
        if v is None:
            continue
        try:
            out.append(float(v))
        except (TypeError, ValueError):
            continue
    return out


def features_at(rows: Sequence[dict], prediction_index: int) -> Optional[list[float]]:
    """Return a fixed-length feature vector for one checkpoint.

    Returns None when insufficient data.
    """
    if not rows:
        return None
    idx = max(0, min(prediction_index, len(rows) - 1))
    prefix = list(rows[: idx + 1])
    if not prefix:
        return None

    lines = _vals(prefix, "live_total_line")
    if not lines:
        # fall back to total_points
        lines = _vals(prefix, "total_points")
    if not lines:
        lines = _vals(prefix, "current_total_points")
    if not lines:
        return None

    last = prefix[-1]
    progress = last.get("progress_pct")
    progress = float(progress) if progress is not None else 0.0

    live = float(lines[-1])
    olv = float(lines[0])
    rmax = float(max(lines))
    rmin = float(min(lines))

    def _f(key, default=0.0):
        v = last.get(key)
        if v is None:
            return default
        try:
            return float(v)
        except (TypeError, ValueError):
            return default

    pace_gap = _f("pace_gap")
    proj = _f("projected_final_total")
    fair = _f("fair_total")

    # momentum / recent movement
    recent_moves = [lines[i] - lines[i - 1] for i in range(1, len(lines))]
    recent_total_movement = float(sum(recent_moves)) if recent_moves else 0.0
    volatility = float(np.std(lines)) if len(lines) > 1 else 0.0
    max_move = float(max(recent_moves)) if recent_moves else 0.0
    min_move = float(min(recent_moves)) if recent_moves else 0.0

    # scoring rate
    elapsed = _f("elapsed_game_minutes", 0.0)
    scoring_rate = (live / elapsed) if elapsed > 0 else 0.0
    # first-half-ish: use first half of prefix
    half = max(1, len(lines) // 2)
    first_half_rate = (lines[half - 1] / (elapsed / 2.0)) if (elapsed > 0 and half > 0) else 0.0

    # recent pace features
    recent_pace = _f("recent_pace_1m", 0.0)
    pace_accel = _f("pace_acceleration", 0.0)

    feats = [
        progress,
        live,
        olv,
        rmax,
        rmin,
        pace_gap,
        proj,
        fair,
        rmax - olv,
        live - olv,
        recent_total_movement,
        volatility,
        max_move,
        min_move,
        scoring_rate,
        first_half_rate,
        recent_pace,
        pace_accel,
        float(len(prefix)),
        rmax - rmin,
    ]
    # Replace nan/inf
    feats = [0.0 if (isinstance(v, float) and (np.isnan(v) or np.isinf(v))) else v for v in feats]
    return feats


FEATURE_NAMES = [
    "progress_pct",
    "live_total_line",
    "olv",
    "running_max",
    "running_min",
    "pace_gap",
    "projected_final_total",
    "fair_total",
    "peak_minus_olv",
    "live_minus_olv",
    "recent_total_movement",
    "volatility",
    "max_move",
    "min_move",
    "scoring_rate",
    "first_half_rate",
    "recent_pace_1m",
    "pace_acceleration",
    "n_observations",
    "range_lines",
]
