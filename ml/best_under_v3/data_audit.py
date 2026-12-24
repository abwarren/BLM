"""Phase 2 data-readiness audit: historical live market-line coverage and
future peak-line label constructability (research only, read-only DB).

Answers:
  Q1. How many of the 76,351 eligible games have sufficient market-line data?
  Q2. Can we construct reliable future peak-line labels at multiple live
      observation points?
  Q3. Can we train and validate a model that predicts the future peak line
      before it occurs? (feasibility evidence only; no model is trained here.)

Usage:
  .venv/bin/python -m ml.best_under_v3.data_audit \
      --eligible ml/second_half_peak/runs/dataset_all.csv \
      --db /srv/blm/data/live/blm_metrics_clean.db \
      --out-dir /srv/blm/data/research/best_under_v3 \
      --summary docs/analysis/BEST_UNDER_V3/data_audit_v1.json
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd

from ml.best_under_v3.market_line_targets import (
    DECISION_BANDS, MIN_FUTURE_ROWS, checkpoint_targets, prepare_series,
)

DEFAULT_DB = "/srv/blm/data/live/blm_metrics_clean.db"
DEFAULT_ELIGIBLE = "/home/ubuntu/blm/ml/second_half_peak/runs/dataset_all.csv"
DEFAULT_OUT = "/srv/blm/data/research/best_under_v3"

MIN_LINE_ROWS = 8
MIN_BANDS = 4


def _connect(db_path: str) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _pct(x: float) -> float:
    return round(100.0 * float(x), 2)


def audit_game(con: sqlite3.Connection, game_id: str) -> Dict[str, Any]:
    obs = con.execute(
        "SELECT id, captured_at, progress_pct, elapsed_game_minutes, total_points,"
        " live_total_line, over_price, under_price, status, terminal"
        " FROM clean_observations WHERE source_game_id = ?"
        " ORDER BY captured_at, id", (game_id,)).fetchall()
    rows = [dict(r) for r in obs]
    series = prepare_series(rows)

    # --- Q1 coverage ---
    progs = [float(r["progress_pct"]) for r in series]
    lines = [float(r["live_total_line"]) for r in series]
    bands = {min(9, max(0, int(p // 10))) for p in progs}
    n_line = len(series)
    distinct_lines = len(set(lines))
    pmin = min(progs) if progs else None
    pmax = max(progs) if progs else None
    first_seen = series[0]["captured_at"] if series else None
    last_line_ts = series[-1]["captured_at"] if series else None

    # duplicates / ordering (audit only)
    valid_rows = [r for r in rows if r.get("status") == "VALID"
                  and int(r.get("terminal") or 0) == 0
                  and r.get("progress_pct") is not None
                  and r.get("live_total_line") is not None]
    keys = [(r["captured_at"], r["id"], r["progress_pct"], r["live_total_line"]) for r in valid_rows]
    exact_dups = len(keys) - len(set(keys))
    by_ts: Dict[str, set] = {}
    for r in valid_rows:
        by_ts.setdefault(r["captured_at"], set()).add(r["live_total_line"])
    conflicting_ts = sum(1 for v in by_ts.values() if len(v) > 1)
    # timestamp ordering for VALID line rows ordered by id (capture order)
    nonmono = 0
    prev = None
    for r in valid_rows:
        if prev is not None and str(r["captured_at"]) < str(prev):
            nonmono += 1
        prev = r["captured_at"]

    price_ok = sum(1 for r in series if r.get("under_price") is not None
                   and r.get("over_price") is not None)

    # secondary source: clean_market_observations event log
    mkt_rows, mkt_distinct = con.execute(
        "SELECT COUNT(*), COUNT(DISTINCT line_value) FROM clean_market_observations"
        " WHERE source_game_id = ?", (game_id,)).fetchone()

    # settlement availability (final score)
    g = con.execute(
        "SELECT final_total, status, classification FROM clean_games"
        " WHERE source_game_id = ?", (game_id,)).fetchone()
    last_score_row = None
    for r in reversed(rows):
        if r.get("total_points") is not None:
            last_score_row = r
            break

    # --- Q2 label constructability ---
    cps = checkpoint_targets(series, DECISION_BANDS, MIN_FUTURE_ROWS)
    n_cp = len(cps)
    sufficiency = {
        "has_any_market_line": n_line >= 1,
        "min_rows_ge_8": n_line >= MIN_LINE_ROWS,
        "covers_start_le_50": (pmin is not None and pmin <= 50.0),
        "covers_end_ge_85": (pmax is not None and pmax >= 85.0),
        "distinct_bands_ge_4": len(bands) >= MIN_BANDS,
        "line_moved_ge_2_values": distinct_lines >= 2,
        "checkpoints_ge_3": n_cp >= 3,
    }
    sufficient = all(sufficiency.values())

    rec: Dict[str, Any] = {
        "game_id": str(game_id),
        "classification": g["classification"] if g else None,
        "game_status": g["status"] if g else None,
        "n_obs_total": len(rows),
        "n_valid_rows": len(valid_rows),
        "n_line_rows": n_line,
        "distinct_lines": distinct_lines,
        "progress_min": pmin,
        "progress_max": pmax,
        "bands_covered": len(bands),
        "first_line_ts": first_seen,
        "last_line_ts": last_line_ts,
        "exact_duplicates": exact_dups,
        "conflicting_same_ts": conflicting_ts,
        "nonmonotonic_rows": nonmono,
        "rows_with_prices": price_ok,
        "mkt_event_rows": int(mkt_rows or 0),
        "mkt_event_distinct_lines": int(mkt_distinct or 0),
        "has_final_total": 1 if (g and g["final_total"] is not None) else 0,
        "last_score_total": last_score_row["total_points"] if last_score_row else None,
        "last_score_progress": last_score_row["progress_pct"] if last_score_row else None,
        "n_checkpoints": n_cp,
        "sufficient": int(sufficient),
    }
    rec.update({f"crit_{k}": int(v) for k, v in sufficiency.items()})
    return {"game": rec, "checkpoints": [dict(c, game_id=str(game_id)) for c in cps]}


def _describe(values: List[float]) -> Dict[str, Any]:
    a = pd.Series(values, dtype=float).dropna()
    if a.empty:
        return {"n": 0}
    return {
        "n": int(len(a)), "mean": round(float(a.mean()), 3),
        "std": round(float(a.std()), 3),
        "min": round(float(a.min()), 3),
        "p10": round(float(a.quantile(0.10)), 3),
        "p25": round(float(a.quantile(0.25)), 3),
        "p50": round(float(a.quantile(0.50)), 3),
        "p75": round(float(a.quantile(0.75)), 3),
        "p90": round(float(a.quantile(0.90)), 3),
        "max": round(float(a.max()), 3),
    }


def _spearman(x: pd.Series, y: pd.Series) -> float:
    d = pd.concat([x, y], axis=1).dropna()
    if len(d) < 10:
        return float("nan")
    return round(float(d.iloc[:, 0].rank().corr(d.iloc[:, 1].rank())), 4)


def summarise(games: List[Dict[str, Any]], checkpoints: List[Dict[str, Any]]) -> Dict[str, Any]:
    gdf = pd.DataFrame(games)
    cdf = pd.DataFrame(checkpoints)
    total = len(gdf)
    out: Dict[str, Any] = {"games_total": total}

    # Q1
    out["q1_coverage"] = {
        "has_any_line": int(gdf["n_line_rows"].ge(1).sum()),
        "pct_has_any_line": _pct(gdf["n_line_rows"].ge(1).mean()),
        "n_line_rows": _describe(gdf["n_line_rows"].tolist()),
        "distinct_lines": _describe(gdf["distinct_lines"].tolist()),
        "bands_covered": _describe(gdf["bands_covered"].tolist()),
        "mkt_event_rows": _describe(gdf["mkt_event_rows"].tolist()),
        "criteria_counts": {
            c: int(gdf[c].sum()) for c in [
                "crit_has_any_market_line", "crit_min_rows_ge_8",
                "crit_covers_start_le_50", "crit_covers_end_ge_85",
                "crit_distinct_bands_ge_4", "crit_line_moved_ge_2_values",
                "crit_checkpoints_ge_3"]},
        "sufficient_games": int(gdf["sufficient"].sum()),
        "pct_sufficient": _pct(gdf["sufficient"].mean()),
        "sufficient_by_classification": {
            str(k): {"n": int(v["size"]), "sufficient": int(v["sum"]),
                     "pct": _pct(v["sum"] / max(1, v["size"]))}
            for k, v in gdf.groupby("classification")["sufficient"]
            .agg(["size", "sum"]).to_dict("index").items()
        },
        "quality_audit": {
            "games_with_exact_duplicates": int(gdf["exact_duplicates"].gt(0).sum()),
            "games_with_conflicting_same_timestamp": int(gdf["conflicting_same_ts"].gt(0).sum()),
            "games_with_nonmonotonic_order": int(gdf["nonmonotonic_rows"].gt(0).sum()),
            "rows_with_prices": int(gdf["rows_with_prices"].sum()),
            "line_rows_total": int(gdf["n_line_rows"].sum()),
            "pct_line_rows_with_both_prices": _pct(gdf["rows_with_prices"].sum() / max(1, gdf["n_line_rows"].sum())),
        },
        "settlement": {
            "games_with_final_total": int(gdf["has_final_total"].sum()),
            "games_with_last_score_total": int(gdf["last_score_total"].notna().sum()),
            "pct_last_score_total": _pct(gdf["last_score_total"].notna().mean()),
            "last_score_progress": _describe(gdf["last_score_progress"].astype(float).tolist()),
        },
    }

    # Q2
    if cdf.empty:
        out["q2_labels"] = {"checkpoints_total": 0}
        return out
    band_stats = {}
    for (lo, hi) in DECISION_BANDS:
        band = f"{int(lo)}-{int(hi)}"
        sub = cdf[cdf["band"] == band]
        if sub.empty:
            band_stats[band] = {"n": 0}
            continue
        band_stats[band] = {
            "n": int(len(sub)),
            "games": int(sub["game_id"].nunique()),
            "pct_games_reachable": _pct(sub["game_id"].nunique() / max(1, total)),
            "share_line_rose": _pct(sub["is_new_peak"].mean()),
            "peak_minus_current": _describe(sub["peak_minus_current"].tolist()),
            "min_minus_current": _describe(sub["min_minus_current"].tolist()),
            "future_peak_line": _describe(sub["future_peak_line"].tolist()),
            "future_min_line": _describe(sub["future_min_line"].tolist()),
            "peak_timing_progress": _describe(sub["peak_timing_progress"].tolist()),
            "peak_timing_seconds": _describe(sub["peak_timing_seconds"].tolist()),
            "retracement": _describe(sub["retracement"].tolist()),
        }
    out["q2_labels"] = {
        "checkpoints_total": int(len(cdf)),
        "games_with_ge1_checkpoint": int(cdf["game_id"].nunique()),
        "games_with_ge3_checkpoints": int(
            (cdf.groupby("game_id")["band"].nunique() >= 3).sum()),
        "by_band": band_stats,
        "min_future_rows_required": MIN_FUTURE_ROWS,
    }

    # Q3 feasibility evidence (descriptive only, no model fit)
    cdf = cdf.copy()
    games_sorted = sorted(gdf["game_id"].tolist())
    n = len(games_sorted)
    tr, va = int(n * 0.70), int(n * 0.85)
    split_set = {"train_games": set(games_sorted[:tr]),
                 "valid_games": set(games_sorted[tr:va]),
                 "test_games": set(games_sorted[va:])}
    split_cp = {k: int(cdf["game_id"].isin(v).sum()) for k, v in split_set.items()}
    target_std = {band: float(cdf[cdf["band"] == band]["peak_minus_current"].std())
                  for band in cdf["band"].unique()}
    feat_cols = ["current_line", "current_progress", "score_minus_line",
                 "line_minus_opening", "opening_line", "n_prior_line_rows"]
    corr = {}
    for f in feat_cols:
        if f not in cdf.columns:
            continue
        corr[f] = {
            "vs_peak_minus_current": _spearman(cdf[f], cdf["peak_minus_current"]),
            "vs_future_peak_line": _spearman(cdf[f], cdf["future_peak_line"]),
            "vs_future_min_line": _spearman(cdf[f], cdf["future_min_line"]),
            "vs_peak_timing_progress": _spearman(cdf[f], cdf["peak_timing_progress"]),
        }
    # same-game target structure: is the future peak already capped near the line?
    near_cap = float((cdf["peak_minus_current"] <= 0.5).mean())
    out["q3_feasibility"] = {
        "chronological_split_games": {k: len(v) for k, v in split_set.items()},
        "chronological_split_checkpoints": split_cp,
        "target_std_peak_minus_current_by_band": {
            k: round(v, 4) for k, v in target_std.items()},
        "checkpoint_rows_available_for_training": int(len(cdf)),
        "share_peak_within_0.5_of_current": _pct(near_cap),
        "causal_feature_spearman": corr,
        "note": "Descriptive feasibility only. No model is trained in this audit.",
    }
    return out


def run(db_path: str, eligible_csv: str, out_dir: str, summary_path: str,
        limit: int | None = None) -> Dict[str, Any]:
    elig = pd.read_csv(eligible_csv)
    game_ids = elig["game_id"].astype(str).tolist()
    if limit:
        game_ids = game_ids[:limit]
    con = _connect(db_path)
    games: List[Dict[str, Any]] = []
    checkpoints: List[Dict[str, Any]] = []
    for i, gid in enumerate(game_ids, 1):
        res = audit_game(con, gid)
        games.append(res["game"])
        checkpoints.extend(res["checkpoints"])
        if i % 10000 == 0:
            print(f"audited {i}/{len(game_ids)}", flush=True)
    con.close()
    summary = summarise(games, checkpoints)
    summary["db"] = db_path
    summary["eligible_csv"] = eligible_csv
    summary["limit"] = limit

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(games).to_parquet(out / "game_coverage_v1.parquet", index=False)
    pd.DataFrame(checkpoints).to_parquet(out / "checkpoints_v1.parquet", index=False)
    Path(summary_path).parent.mkdir(parents=True, exist_ok=True)
    Path(summary_path).write_text(json.dumps(summary, indent=2, default=str))
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--eligible", default=DEFAULT_ELIGIBLE)
    ap.add_argument("--out-dir", default=DEFAULT_OUT)
    ap.add_argument("--summary", default="/home/ubuntu/blm/docs/analysis/BEST_UNDER_V3/data_audit_v1.json")
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args()
    s = run(args.db, args.eligible, args.out_dir, args.summary, args.limit)
    print(json.dumps(s, indent=2, default=str)[:6000])


if __name__ == "__main__":
    main()
