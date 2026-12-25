"""Point-in-time label construction for the opportunity engine.

Labels are computed from information AFTER the prediction timestamp and must
never be used as model inputs. Every label records the prediction-time index
it was derived from so leakage can be audited.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any, Iterable, Optional, Sequence


@dataclass(frozen=True)
class OpportunityLabels:
    game_identity: str
    prediction_index: int
    prediction_timestamp: Optional[str]
    current_total: Optional[float]
    future_peak: Optional[float]
    future_minimum: Optional[float]
    peak_increment: Optional[float]   # future_peak - current_total
    min_decrement: Optional[float]    # current_total - future_minimum
    peak_timing_progress: Optional[float]  # progress pct at future peak
    min_timing_progress: Optional[float]   # progress pct at future minimum
    n_future: int
    has_future_peak: bool
    has_future_min: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _total(row: dict) -> Optional[float]:
    for k in ("live_total_line", "total_points", "current_total_points", "current_total"):
        v = row.get(k)
        if v is not None:
            try:
                return float(v)
            except (TypeError, ValueError):
                continue
    return None


def _progress(row: dict) -> Optional[float]:
    for k in ("progress_pct", "progress", "peak_timing_progress"):
        v = row.get(k)
        if v is not None:
            try:
                return float(v)
            except (TypeError, ValueError):
                continue
    return None


def _timestamp(row: dict) -> Optional[str]:
    for k in ("captured_at", "observation_timestamp", "timestamp", "computed_at"):
        v = row.get(k)
        if v is not None:
            return str(v)
    return None


def build_labels(
    rows: Sequence[dict],
    prediction_index: int,
    *,
    game_identity: str = "",
    min_movement: float = 0.0,
) -> OpportunityLabels:
    """Build labels for one prediction checkpoint.

    rows: time-ordered observations for the game (ascending by time).
    prediction_index: index in rows at which the prediction is made. Only
        rows[prediction_index+1:] may contribute to future_* labels.
    min_movement: minimum absolute movement to count as a real peak/min.
        When 0, any future extremum counts.
    """
    if not rows:
        return OpportunityLabels(
            game_identity=game_identity, prediction_index=prediction_index,
            prediction_timestamp=None, current_total=None, future_peak=None,
            future_minimum=None, peak_increment=None, min_decrement=None,
            peak_timing_progress=None, min_timing_progress=None, n_future=0,
            has_future_peak=False, has_future_min=False,
        )
    idx = max(0, min(prediction_index, len(rows) - 1))
    pred_row = rows[idx]
    current = _total(pred_row)
    ts = _timestamp(pred_row)
    future = list(rows[idx + 1:])

    if not future:
        return OpportunityLabels(
            game_identity=game_identity, prediction_index=idx,
            prediction_timestamp=ts, current_total=current, future_peak=None,
            future_minimum=None, peak_increment=None, min_decrement=None,
            peak_timing_progress=None, min_timing_progress=None, n_future=0,
            has_future_peak=False, has_future_min=False,
        )

    future_totals = [(_total(r), _progress(r), r) for r in future]
    valid = [(t, pr, r) for (t, pr, r) in future_totals if t is not None]
    if not valid:
        return OpportunityLabels(
            game_identity=game_identity, prediction_index=idx,
            prediction_timestamp=ts, current_total=current, future_peak=None,
            future_minimum=None, peak_increment=None, min_decrement=None,
            peak_timing_progress=None, min_timing_progress=None,
            n_future=len(future), has_future_peak=False, has_future_min=False,
        )

    peak_t, peak_p, _ = max(valid, key=lambda x: x[0])
    min_t, min_p, _ = min(valid, key=lambda x: x[0])

    peak_increment = (peak_t - current) if current is not None else None
    min_decrement = (current - min_t) if current is not None else None

    has_peak = (peak_increment is not None) and (peak_increment >= min_movement)
    has_min = (min_decrement is not None) and (min_decrement >= min_movement)

    return OpportunityLabels(
        game_identity=game_identity,
        prediction_index=idx,
        prediction_timestamp=ts,
        current_total=current,
        future_peak=peak_t,
        future_minimum=min_t,
        peak_increment=peak_increment,
        min_decrement=min_decrement,
        peak_timing_progress=peak_p,
        min_timing_progress=min_p,
        n_future=len(future),
        has_future_peak=has_peak,
        has_future_min=has_min,
    )


def build_dataset(
    game_rows: Iterable[tuple[str, Sequence[dict]]],
    *,
    min_future: int = 1,
    min_movement: float = 0.0,
) -> list[dict[str, Any]]:
    """Build a flat dataset of (game, checkpoint) labels.

    game_rows: iterable of (game_identity, rows_time_ordered).
    Only checkpoints with at least `min_future` future observations are kept.
    """
    out: list[dict[str, Any]] = []
    for game_id, rows in game_rows:
        rows = list(rows)
        n = len(rows)
        for i in range(n):
            if (n - i - 1) < min_future:
                continue
            lab = build_labels(rows, i, game_identity=game_id, min_movement=min_movement)
            out.append(lab.to_dict())
    return out
