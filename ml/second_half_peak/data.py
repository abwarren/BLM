"""Data and target construction for the Second-Half Peak Prediction model.

Only first-half information is used as features. The target is the maximum
game-total progression observed after the halftime boundary.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

DEFAULT_DB = "/srv/blm/data/live/blm_metrics_clean.db"


def connect(db_path: str) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def parse_period(label: Optional[str]) -> Optional[float]:
    """Map a period label to an ordinal period. Halftime = 2.5, OT = 5+."""
    if not label:
        return None
    s = str(label).strip().lower()
    if not s:
        return None
    if "1st" in s or s in ("q1", "1"):
        return 1.0
    if "2nd" in s or s in ("q2", "2"):
        return 2.0
    if "half" in s:
        return 2.5
    if "3rd" in s or s in ("q3", "3"):
        return 3.0
    if "4th" in s or s in ("q4", "4"):
        return 4.0
    if "overtime" in s or "ot" in s or "5th" in s or "6th" in s:
        return 5.0
    return None


def _half_minutes(classification: Optional[str], total_game_minutes: Optional[float]) -> float:
    if total_game_minutes and total_game_minutes > 0:
        return float(total_game_minutes) / 2.0
    if classification == "BETUAL_NBA":
        return 20.0
    return 24.0


def _to_float(x: Any) -> float:
    try:
        if x is None:
            return float("nan")
        return float(x)
    except (TypeError, ValueError):
        return float("nan")


def load_game_rows(con: sqlite3.Connection, game_id: str) -> List[sqlite3.Row]:
    q = """
    SELECT o.id, o.source_game_id, o.captured_at, o.home_score, o.away_score,
           o.total_points, o.elapsed_game_minutes, o.total_game_minutes,
           o.progress_pct, o.live_total_line, o.projected_final_total,
           o.fair_total, o.market_fair_difference, o.over_price, o.under_price,
           o.status, o.terminal, s.period_label, s.clock
    FROM clean_observations o
    LEFT JOIN clean_snapshots s ON s.id = o.snapshot_id
    WHERE o.source_game_id = ? AND o.captured_at IS NOT NULL
    ORDER BY o.captured_at, o.id
    """
    return con.execute(q, (game_id,)).fetchall()


def clean_rows(rows: List[sqlite3.Row]) -> List[Dict[str, Any]]:
    """Keep VALID, non-terminal rows with usable progress and total. Dedup identical rows."""
    out = []
    seen = set()
    for r in rows:
        if r["status"] != "VALID":
            continue
        if int(r["terminal"] or 0) == 1:
            continue
        if r["captured_at"] is None or r["progress_pct"] is None or r["total_points"] is None:
            continue
        key = (r["captured_at"], r["progress_pct"], r["total_points"], r["home_score"], r["away_score"])
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "id": r["id"],
            "captured_at": r["captured_at"],
            "home_score": _to_float(r["home_score"]),
            "away_score": _to_float(r["away_score"]),
            "total_points": _to_float(r["total_points"]),
            "elapsed_game_minutes": _to_float(r["elapsed_game_minutes"]),
            "total_game_minutes": _to_float(r["total_game_minutes"]),
            "progress_pct": _to_float(r["progress_pct"]),
            "live_total_line": _to_float(r["live_total_line"]),
            "projected_final_total": _to_float(r["projected_final_total"]),
            "fair_total": _to_float(r["fair_total"]),
            "market_fair_difference": _to_float(r["market_fair_difference"]),
            "over_price": _to_float(r["over_price"]),
            "under_price": _to_float(r["under_price"]),
            "period_label": r["period_label"],
            "period_order": parse_period(r["period_label"]),
            "clock": r["clock"],
        })
    return out


def split_halftime(rows: List[Dict[str, Any]], classification: Optional[str],
                   total_game_minutes: Optional[float] = None
                   ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """Return (first_half_rows, second_half_rows, boundary_meta).

    Primary boundary uses period_label ordinals. Rows without a label use elapsed
    game minutes relative to half time. Never uses 50% progress as the only rule.
    """
    hm = _half_minutes(classification, total_game_minutes)
    first: List[Dict[str, Any]] = []
    second: List[Dict[str, Any]] = []
    has_period_labels = any(r["period_order"] is not None for r in rows)
    for r in rows:
        po = r["period_order"]
        if po is not None:
            if po <= 2.5:
                first.append(r)
            else:
                second.append(r)
        else:
            eh = r["elapsed_game_minutes"]
            if not np.isnan(eh):
                if eh <= hm - 1e-6:
                    first.append(r)
                elif eh > hm + 1e-6:
                    second.append(r)
                else:
                    # exactly at the half-minute boundary and no label: use progress
                    if r["progress_pct"] <= 50.0:
                        first.append(r)
                    else:
                        second.append(r)
            else:
                # missing elapsed and label: fall back to progress
                if r["progress_pct"] <= 50.0:
                    first.append(r)
                else:
                    second.append(r)
    meta = {
        "half_minutes": hm,
        "has_period_labels": has_period_labels,
        "boundary_method": "period_label" if has_period_labels else "elapsed_fallback",
    }
    return first, second, meta


def _period_for_row(r: Dict[str, Any], half_minutes: float) -> int:
    """Return 1=Q1, 2=Q2, 3=Q3, 4=Q4, 5=OT for a row."""
    po = r["period_order"]
    if po is not None:
        if po <= 1.0:
            return 1
        if po <= 2.5:
            return 2
        if po <= 3.0:
            return 3
        if po <= 4.0:
            return 4
        return 5
    eh = r["elapsed_game_minutes"]
    quarter = half_minutes / 2.0
    if not np.isnan(eh):
        if eh <= quarter:
            return 1
        if eh <= half_minutes:
            return 2
        if eh <= half_minutes + quarter:
            return 3
        if eh <= half_minutes + 2 * quarter:
            return 4
        return 5
    return 2 if r["progress_pct"] <= 50.0 else 4


def _max_quarter_total(rows: List[Dict[str, Any]], q: int, half_minutes: float) -> float:
    vals = [r["total_points"] for r in rows if _period_for_row(r, half_minutes) == q]
    return max(vals) if vals else float("nan")


def _recent_slope(rows: List[Dict[str, Any]], n: int = 6) -> float:
    """Slope of total_points vs elapsed minutes over the last n first-half rows."""
    pts = []
    for r in rows[-n:]:
        if not np.isnan(r["elapsed_game_minutes"]) and not np.isnan(r["total_points"]):
            pts.append((r["elapsed_game_minutes"], r["total_points"]))
    if len(pts) < 2:
        return float("nan")
    xs = np.array([p[0] for p in pts], dtype=float)
    ys = np.array([p[1] for p in pts], dtype=float)
    if np.ptp(xs) < 1e-9:
        return float("nan")
    return float(np.polyfit(xs, ys, 1)[0])


def _volatility(rows: List[Dict[str, Any]]) -> float:
    rates = []
    for a, b in zip(rows, rows[1:]):
        dt = b["elapsed_game_minutes"] - a["elapsed_game_minutes"]
        dp = b["total_points"] - a["total_points"]
        if dt > 1e-6:
            rates.append(dp / dt)
    if len(rates) < 2:
        return float("nan")
    return float(np.nanstd(np.array(rates, dtype=float)))


def build_features(first: List[Dict[str, Any]], classification: Optional[str],
                   half_minutes: float) -> Dict[str, float]:
    """Causal halftime features. Uses only rows in `first`."""
    half = first[-1]
    halftime_total = float(half["total_points"])
    q1_total = _max_quarter_total(first, 1, half_minutes)
    q2_total = _max_quarter_total(first, 2, half_minutes)
    q1_points = q1_total
    q2_points = q2_total - q1_total if not (np.isnan(q2_total) or np.isnan(q1_total)) else float("nan")
    first_half_peak = max(r["total_points"] for r in first)
    peak_row = max(first, key=lambda r: r["total_points"])
    lines = [r["live_total_line"] for r in first if not np.isnan(r["live_total_line"])]
    market_half = half["live_total_line"]
    if np.isnan(market_half):
        market_half = lines[-1] if lines else float("nan")
    opening_proxy = lines[0] if lines else float("nan")
    return {
        "halftime_total": halftime_total,
        "q1_points": q1_points,
        "q2_points": q2_points,
        "q1_q2_change": q2_points - q1_points if not (np.isnan(q2_points) or np.isnan(q1_points)) else float("nan"),
        "first_half_peak": float(first_half_peak),
        "first_half_peak_progress": float(peak_row["progress_pct"]),
        "first_half_rate": halftime_total / half_minutes if half_minutes > 0 else float("nan"),
        "recent_momentum": _recent_slope(first, 6),
        "recent_rate_3min": _recent_rate(first, 3.0),
        "home_total": float(half["home_score"]),
        "away_total": float(half["away_score"]),
        "imbalance": abs(float(half["home_score"]) - float(half["away_score"])),
        "volatility": _volatility(first),
        "market_total_at_halftime": market_half,
        "market_diff": halftime_total - market_half if not np.isnan(market_half) else float("nan"),
        "opening_total_proxy": opening_proxy,
        "opening_diff": halftime_total - opening_proxy if not np.isnan(opening_proxy) else float("nan"),
        "total_game_minutes": float(half["total_game_minutes"]) if not np.isnan(half["total_game_minutes"]) else float("nan"),
        "n_first_half_obs": float(len(first)),
        "is_cyber": 1.0 if classification == "CYBER_2K26" else 0.0,
    }


def _recent_rate(rows: List[Dict[str, Any]], minutes: float) -> float:
    last = rows[-1]
    if np.isnan(last["elapsed_game_minutes"]):
        return float("nan")
    target = last["elapsed_game_minutes"] - minutes
    prev = None
    for r in reversed(rows[:-1]):
        if not np.isnan(r["elapsed_game_minutes"]) and r["elapsed_game_minutes"] <= target:
            prev = r
            break
    if prev is None:
        return float("nan")
    dt = last["elapsed_game_minutes"] - prev["elapsed_game_minutes"]
    if dt <= 1e-6:
        return float("nan")
    return float((last["total_points"] - prev["total_points"]) / dt)


def build_game_record(rows: List[sqlite3.Row], classification: Optional[str],
                      final_total: Optional[float], game_status: Optional[str]
                      ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Return (record, exclusion_reason). record contains features and targets."""
    cleaned = clean_rows(rows)
    if not cleaned:
        return None, "no_valid_rows"
    total_minutes = cleaned[-1]["total_game_minutes"]
    first, second, meta = split_halftime(cleaned, classification, total_minutes)
    if not first:
        return None, "missing_halftime_first_half"
    if len(first) < 3:
        return None, "insufficient_first_half_rows"
    if not second:
        return None, "missing_second_half"
    if len(second) < 1:
        return None, "insufficient_second_half_rows"
    if game_status != "ended":
        return None, "game_not_ended"
    half_minutes = meta["half_minutes"]
    halftime = first[-1]
    halftime_total = float(halftime["total_points"])
    second_peak_row = max(second, key=lambda r: r["total_points"])
    second_half_peak = float(second_peak_row["total_points"])
    peak_q = _period_for_row(second_peak_row, half_minutes)
    period_name = {1: "Q1", 2: "Q2", 3: "Q3", 4: "Q4", 5: "OT"}.get(peak_q, "UNK")
    feats = build_features(first, classification, half_minutes)
    ft = _to_float(final_total)
    if np.isnan(ft):
        ft = float(second[-1]["total_points"])
    rec = dict(feats)
    rec.update({
        "game_id": None,
        "classification": classification,
        "halftime_ts": halftime["captured_at"],
        "halftime_total": halftime_total,
        "second_half_peak": second_half_peak,
        "second_half_peak_increment": second_half_peak - halftime_total,
        "peak_period": period_name,
        "peak_progress": float(second_peak_row["progress_pct"]),
        "peak_elapsed_minutes": float(second_peak_row["elapsed_game_minutes"]),
        "final_total": ft,
        "n_second_half_obs": float(len(second)),
        "boundary_method": meta["boundary_method"],
    })
    return rec, None


FEATURE_COLUMNS = [
    "halftime_total", "q1_points", "q2_points", "q1_q2_change",
    "first_half_peak", "first_half_peak_progress", "first_half_rate",
    "recent_momentum", "recent_rate_3min", "home_total", "away_total",
    "imbalance", "volatility", "market_total_at_halftime", "market_diff",
    "opening_total_proxy", "opening_diff", "total_game_minutes",
    "n_first_half_obs", "is_cyber",
]
TARGET_COLUMNS = [
    "second_half_peak", "second_half_peak_increment", "final_total",
    "peak_period", "peak_progress", "peak_elapsed_minutes", "n_second_half_obs",
]


def build_dataset(db_path: str = DEFAULT_DB, max_games: Optional[int] = None,
                  offset: int = 0, save_path: Optional[str] = None) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    con = connect(db_path)
    games = con.execute(
        "SELECT source_game_id, classification, final_total, status, first_seen_at, last_seen_at "
        "FROM clean_games ORDER BY first_seen_at"
    ).fetchall()
    con.close()
    if offset:
        games = games[offset:]
    if max_games:
        games = games[:max_games]
    records = []
    exclusions: Dict[str, int] = {}
    con = connect(db_path)
    for i, g in enumerate(games, 1):
        gid = g["source_game_id"]
        rows = load_game_rows(con, gid)
        rec, reason = build_game_record(rows, g["classification"], g["final_total"], g["status"])
        if rec is None:
            exclusions[reason] = exclusions.get(reason, 0) + 1
            continue
        rec["game_id"] = gid
        rec["first_seen_at"] = g["first_seen_at"]
        rec["last_seen_at"] = g["last_seen_at"]
        records.append(rec)
        if i % 1000 == 0:
            print(f"processed {i}/{len(games)} kept={len(records)}", flush=True)
    con.close()
    df = pd.DataFrame(records)
    if not df.empty:
        df = df.sort_values("first_seen_at").reset_index(drop=True)
    summary = {
        "db": db_path, "games_considered": len(games), "kept": len(df),
        "exclusions": exclusions,
        "boundary_methods": {str(k): int(v) for k, v in df["boundary_method"].value_counts().items()} if not df.empty else {},
        "peak_periods": {str(k): int(v) for k, v in df["peak_period"].value_counts().items()} if not df.empty else {},
    }
    if save_path:
        Path(save_path).parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(save_path) if save_path.endswith(".parquet") else df.to_csv(save_path, index=False)
    return df, summary


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--max-games", type=int, default=1000)
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--out", default="/home/ubuntu/blm/ml/second_half_peak/runs/dataset.csv")
    args = ap.parse_args()
    df, summary = build_dataset(args.db, args.max_games, args.offset, args.out)
    print(json.dumps(summary, indent=2, default=str))
    if not df.empty:
        print(df[["game_id", "halftime_total", "second_half_peak", "second_half_peak_increment", "peak_period"]].head(10).to_string())
