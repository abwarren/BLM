"""Target-definition framework for Best UNDER Opportunity V3.

All targets are built from the observed live market total line
(`clean_observations.live_total_line`, non-terminal VALID rows only).

Definitions (for a game observation series ordered by (captured_at, id)):

A. cumulative_score_peak
   max(total_points over the game). Cumulative score; NOT a market target.
B. scoring_velocity_peak(window_minutes)
   max points scored per minute over a rolling window of game time.
C. scoring_acceleration_peak(window_minutes)
   max increase in scoring velocity between adjacent windows.
D. future_peak_line(T)
   max(live_total_line for observations strictly after T until game end).
E. future_min_line(T)
   min(live_total_line for observations strictly after T until game end).
F. line_retracement(T)
   future_peak_line - min(line after the peak row). NaN when the peak is the
   last observation (no subsequent line).
G. peak_timing(T)
   progress_pct at the future peak minus progress_pct at T; and seconds from
   T's captured_at to the peak row's captured_at.

No future value is ever used as a feature. Future rows are used only to build
training labels.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence

DECISION_BANDS: Sequence[tuple] = (
    (40.0, 50.0),
    (50.0, 60.0),
    (60.0, 70.0),
    (70.0, 80.0),
    (80.0, 90.0),
    (90.0, 95.0),
)

MIN_FUTURE_ROWS = 3


def parse_ts(ts: Optional[str]) -> Optional[datetime]:
    """Parse an ISO UTC timestamp string (accepts trailing Z)."""
    if not ts:
        return None
    s = str(ts).strip().replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def _valid_line_rows(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Keep VALID, non-terminal rows with usable progress and market line.

    Deduplicate exact repeated observations. Order by (captured_at, id).
    """
    out: List[Dict[str, Any]] = []
    seen = set()
    for r in rows:
        if r.get("status") not in (None, "VALID"):
            continue
        if int(r.get("terminal") or 0) == 1:
            continue
        if r.get("captured_at") is None:
            continue
        if r.get("progress_pct") is None or r.get("live_total_line") is None:
            continue
        key = (r["captured_at"], r.get("id"), r["progress_pct"], r["live_total_line"])
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    out.sort(key=lambda r: (str(r["captured_at"]), int(r.get("id") or 0)))
    return out


def future_peak_line(series: Sequence[Dict[str, Any]], index: int,
                     min_future_rows: int = MIN_FUTURE_ROWS) -> Optional[Dict[str, Any]]:
    """Target D/E/F/G for decision row `index` in an ordered line series.

    Returns None when fewer than `min_future_rows` future line rows exist.
    """
    if index < 0 or index >= len(series):
        return None
    future = list(series[index + 1:])
    if len(future) < max(1, int(min_future_rows)):
        return None
    cur = series[index]
    peak_pos = max(range(len(future)), key=lambda i: (future[i]["live_total_line"], -i))
    peak_row = future[peak_pos]
    min_pos = min(range(len(future)), key=lambda i: (future[i]["live_total_line"], i))
    min_row = future[min_pos]

    after_peak = future[peak_pos + 1:]
    if after_peak:
        post_min = min(r["live_total_line"] for r in after_peak)
        retracement = float(peak_row["live_total_line"]) - float(post_min)
    else:
        retracement = float("nan")

    t0 = parse_ts(cur["captured_at"])
    t1 = parse_ts(peak_row["captured_at"])
    seconds_to_peak = (t1 - t0).total_seconds() if (t0 and t1) else float("nan")

    return {
        "current_line": float(cur["live_total_line"]),
        "current_progress": float(cur["progress_pct"]),
        "future_peak_line": float(peak_row["live_total_line"]),
        "future_peak_progress": float(peak_row["progress_pct"]),
        "future_peak_captured_at": peak_row["captured_at"],
        "future_min_line": float(min_row["live_total_line"]),
        "future_min_progress": float(min_row["progress_pct"]),
        "future_min_captured_at": min_row["captured_at"],
        "peak_minus_current": float(peak_row["live_total_line"]) - float(cur["live_total_line"]),
        "min_minus_current": float(min_row["live_total_line"]) - float(cur["live_total_line"]),
        "peak_timing_progress": float(peak_row["progress_pct"]) - float(cur["progress_pct"]),
        "peak_timing_seconds": seconds_to_peak,
        "retracement": retracement,
        "n_future_rows": len(future),
        "is_new_peak": 1 if float(peak_row["live_total_line"]) > float(cur["live_total_line"]) else 0,
    }


def decision_row_index(series: Sequence[Dict[str, Any]], lo: float, hi: float) -> Optional[int]:
    """First row whose progress_pct is in [lo, hi). None when absent."""
    for i, r in enumerate(series):
        p = float(r["progress_pct"])
        if lo <= p < hi:
            return i
    return None


def checkpoint_targets(series: Sequence[Dict[str, Any]],
                       bands: Sequence[tuple] = DECISION_BANDS,
                       min_future_rows: int = MIN_FUTURE_ROWS
                       ) -> List[Dict[str, Any]]:
    """Build checkpoint rows (one per reachable 10% progress band)."""
    out: List[Dict[str, Any]] = []
    for lo, hi in bands:
        idx = decision_row_index(series, lo, hi)
        if idx is None:
            continue
        tgt = future_peak_line(series, idx, min_future_rows=min_future_rows)
        if tgt is None:
            continue
        cur = series[idx]
        opening_line = series[0]["live_total_line"]
        cur_points = cur.get("total_points")
        row = {
            "band": f"{int(lo)}-{int(hi)}",
            "band_lo": lo,
            "band_hi": hi,
            "decision_index": idx,
            "decision_id": cur.get("id"),
            "decision_captured_at": cur["captured_at"],
            "under_price": cur.get("under_price"),
            "over_price": cur.get("over_price"),
            "current_total_points": cur_points,
            "current_elapsed_minutes": cur.get("elapsed_game_minutes"),
            "opening_line": opening_line,
            "line_minus_opening": float(cur["live_total_line"]) - float(opening_line),
            "n_prior_line_rows": idx + 1,
        }
        if cur_points is not None:
            row["score_minus_line"] = float(cur_points) - float(cur["live_total_line"])
        else:
            row["score_minus_line"] = None
        row.update(tgt)
        out.append(row)
    return out


def rolling_velocity_peak(rows: Sequence[Dict[str, Any]], window_minutes: float = 5.0
                          ) -> Optional[float]:
    """Target B: max points/minute over rolling windows of elapsed game time."""
    pts = [(float(r["elapsed_game_minutes"]), float(r["total_points"]))
           for r in rows
           if r.get("elapsed_game_minutes") is not None and r.get("total_points") is not None]
    if len(pts) < 2:
        return None
    pts.sort()
    best = None
    j = 0
    for i in range(len(pts)):
        while j < len(pts) and pts[j][0] - pts[i][0] < window_minutes:
            j += 1
        k = min(j, len(pts) - 1)
        dt = pts[k][0] - pts[i][0]
        if dt > 1e-6:
            v = (pts[k][1] - pts[i][1]) / dt
            if best is None or v > best:
                best = v
    return best


def scoring_velocity_peak(rows: Sequence[Dict[str, Any]], window_minutes: float = 5.0
                          ) -> Optional[float]:
    """Target B: max points/minute over rolling windows."""
    return rolling_velocity_peak(rows, window_minutes)


def scoring_acceleration_peak(rows: Sequence[Dict[str, Any]], window_minutes: float = 5.0
                              ) -> Optional[float]:
    """Target C: max increase in velocity between adjacent rolling windows."""
    pts = [(float(r["elapsed_game_minutes"]), float(r["total_points"]))
           for r in rows
           if r.get("elapsed_game_minutes") is not None and r.get("total_points") is not None]
    if len(pts) < 3:
        return None
    pts.sort()
    samples = []
    for i in range(len(pts)):
        target = pts[i][0] + window_minutes
        for j in range(i + 1, len(pts)):
            if pts[j][0] >= target - 1e-9:
                dt = pts[j][0] - pts[i][0]
                if dt > 1e-6:
                    samples.append((pts[i][0], (pts[j][1] - pts[i][1]) / dt))
                break
    if len(samples) < 2:
        return None
    best = None
    for (t0, v0), (t1, v1) in zip(samples, samples[1:]):
        if t1 > t0:
            acc = (v1 - v0) / (t1 - t0)
            if best is None or acc > best:
                best = acc
    return best


def cumulative_score_peak(rows: Sequence[Dict[str, Any]]) -> Optional[float]:
    """Target A: maximum cumulative score (reference only, not a market target)."""
    vals = [float(r["total_points"]) for r in rows if r.get("total_points") is not None]
    return max(vals) if vals else None


def prepare_series(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Public helper: clean and order raw observation rows into a line series."""
    return _valid_line_rows(rows)
