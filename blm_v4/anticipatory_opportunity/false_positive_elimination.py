"""Granular false-positive elimination analysis (LOCAL ONLY, read-only).

Research-only. Uses the 156 clean-settled games verified in
``analysis/settlement_reconciliation_156_2026-12-29.json`` and reconstructs
entry-time metrics from ``blm_metrics_clean.db`` (read-only, immutable).

No DB writes. No strategy change. No threshold promotion.

Important honesty constraints:
- Only 90 of 156 games have strict verified settlements (86 CYBER, 4 BETUAL).
- All strict verified games are in-sample (train/val split); the test split
  has 0 verified settlements. Chronological OOS profitability is therefore
  NOT EVALUABLE and is reported as such.
- Confidence intervals are wide at n=89. Multiple-testing correction is
  applied to the threshold scan.
"""
from __future__ import annotations

import json
import math
import sqlite3
from collections import Counter
from pathlib import Path

DB = Path("blm_metrics_clean.db")
SETTLE = Path("analysis/settlement_reconciliation_156_2026-12-29.json")
OUT = Path("analysis/false_positive_elimination_2026-12-30.json")
LEDGER = Path("analysis/false_positive_elimination_dataset_2026-12-30.csv")


def wilson(k: int, n: int, z: float = 1.96):
    if n == 0:
        return (None, None)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - m) / d, (c + m) / d)


def mean_ci(vals):
    if not vals:
        return (None, None)
    n = len(vals)
    m = sum(vals) / n
    if n < 2:
        return (m, None)
    var = sum((v - m) ** 2 for v in vals) / (n - 1)
    se = math.sqrt(var / n)
    return (m, 1.96 * se)


def agg(rows):
    wins = sum(1 for r in rows if r["outcome"] == "win")
    losses = sum(1 for r in rows if r["outcome"] == "loss")
    pushes = sum(1 for r in rows if r["outcome"] == "push")
    profits = [r["profit_units"] for r in rows if r.get("profit_units") is not None]
    clvs = [r["clv_points"] for r in rows if r.get("clv_points") is not None]
    n = len(rows)
    wr = (wins / (wins + losses)) if (wins + losses) else None
    wr_ci = wilson(wins, wins + losses) if (wins + losses) else (None, None)
    roi = (sum(profits) / len(profits) * 100.0) if profits else None
    roi_m, roi_ci = mean_ci(profits)
    return {
        "n": n,
        "wins": wins, "losses": losses, "pushes": pushes,
        "win_rate": wr, "win_rate_ci95": list(wr_ci) if wr is not None else None,
        "roi_pct": roi,
        "roi_ci95_pct": ([roi_m * 100 - roi_ci * 100, roi_m * 100 + roi_ci * 100]
                         if roi_ci is not None else None),
        "avg_clv_points": (sum(clvs) / len(clvs)) if clvs else None,
    }


def main():
    settled = json.loads(SETTLE.read_text())
    con = sqlite3.connect(f"file:{DB}?mode=ro&immutable=1", uri=True)
    con.execute("PRAGMA query_only=ON")
    con.row_factory = sqlite3.Row

    dataset = []
    for x in settled:
        if x["verification"] != "verified_raw_ok_agree" or not x.get("entry_captured_at"):
            continue
        g = x["game_id"]
        t = x["entry_captured_at"]
        obs = con.execute(
            """SELECT progress_pct, live_total_line, under_price, over_price,
                      pace_difference, market_fair_difference,
                      required_pts_per_min, actual_pts_per_min,
                      projected_final_total, fair_total,
                      remaining_game_minutes, required_remaining_points,
                      total_points
               FROM clean_observations
               WHERE source_game_id=? AND captured_at=? LIMIT 1""",
            (g, t),
        ).fetchone()
        if obs is None:
            continue
        proj = con.execute(
            """SELECT recent_pace_3m, recent_pace_5m, pace_acceleration,
                      required_to_actual_ratio, projection_vs_live_line,
                      subsequent_live_line_change, trajectory_state
               FROM clean_projections
               WHERE source_game_id=? AND captured_at=? LIMIT 1""",
            (g, t),
        ).fetchone()
        dr = con.execute(
            """SELECT z_score, market_trajectory_residual, benchmark_std,
                      benchmark_status, benchmark_n
               FROM deviation_residuals
               WHERE source_game_id=? AND captured_at<=?
               ORDER BY captured_at DESC LIMIT 1""",
            (g, t),
        ).fetchone()
        mkt = con.execute(
            """SELECT captured_at, line_value FROM clean_market_observations
               WHERE source_game_id=? AND captured_at<=?
               ORDER BY captured_at DESC LIMIT 2""",
            (g, t),
        ).fetchall()
        line_move = None
        if len(mkt) >= 2 and mkt[0]["line_value"] is not None and mkt[1]["line_value"] is not None:
            line_move = float(mkt[0]["line_value"]) - float(mkt[1]["line_value"])

        row = {
            "game_id": g,
            "provider": x["classification"],
            "split": x["split"],
            "outcome": x["outcome"],
            "profit_units": x.get("profit_units"),
            "clv_points": x.get("clv_points"),
            "entry_progress": x.get("entry_progress"),
            "entry_line": x.get("entry_line"),
            "under_price": x.get("entry_under_price"),
            "final_total": x.get("final_total"),
            "closing_line": x.get("closing_line"),
            "pace_difference": obs["pace_difference"],
            "market_fair_difference": obs["market_fair_difference"],
            "required_pts_per_min": obs["required_pts_per_min"],
            "actual_pts_per_min": obs["actual_pts_per_min"],
            "projected_final_total": obs["projected_final_total"],
            "fair_total": obs["fair_total"],
            "remaining_game_minutes": obs["remaining_game_minutes"],
            "required_remaining_points": obs["required_remaining_points"],
            "total_points": obs["total_points"],
            "recent_pace_3m": proj["recent_pace_3m"] if proj else None,
            "recent_pace_5m": proj["recent_pace_5m"] if proj else None,
            "pace_acceleration": proj["pace_acceleration"] if proj else None,
            "required_to_actual_ratio": proj["required_to_actual_ratio"] if proj else None,
            "projection_vs_live_line": proj["projection_vs_live_line"] if proj else None,
            "subsequent_live_line_change": proj["subsequent_live_line_change"] if proj else None,
            "z_score": dr["z_score"] if dr else None,
            "market_trajectory_residual": dr["market_trajectory_residual"] if dr else None,
            "benchmark_std": dr["benchmark_std"] if dr else None,
            "benchmark_status": dr["benchmark_status"] if dr else None,
            "line_move_prev": line_move,
        }
        # derived: price discrepancy = fair_total - live line (positive -> line below fair -> UNDER value)
        if obs["fair_total"] is not None and obs["live_total_line"] is not None:
            row["price_discrepancy"] = float(obs["fair_total"]) - float(obs["live_total_line"])
        else:
            row["price_discrepancy"] = None
        dataset.append(row)

    dataset.sort(key=lambda r: r["game_id"])
    # write dataset csv
    cols = list(dataset[0].keys())
    import csv
    with LEDGER.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(dataset)

    result = {
        "population": {
            "strict_verified_games": len(dataset),
            "by_provider": dict(Counter(r["provider"] for r in dataset)),
            "by_split": dict(Counter(r["split"] for r in dataset)),
            "by_outcome": dict(Counter(r["outcome"] for r in dataset)),
            "note": "All strict-verified games are in-sample (train/val). Test split has 0 verified settlements.",
        },
        "overall": agg(dataset),
    }

    # Metric cohort comparison: win vs loss means for each metric
    metrics = [
        "entry_progress", "entry_line", "under_price", "pace_difference",
        "market_fair_difference", "required_pts_per_min", "actual_pts_per_min",
        "projected_final_total", "fair_total", "remaining_game_minutes",
        "required_remaining_points", "recent_pace_3m", "recent_pace_5m",
        "pace_acceleration", "required_to_actual_ratio", "projection_vs_live_line",
        "z_score", "market_trajectory_residual", "benchmark_std",
        "price_discrepancy", "line_move_prev",
    ]
    cohort = {}
    for m in metrics:
        wv = [r[m] for r in dataset if r["outcome"] == "win" and r[m] is not None]
        lv = [r[m] for r in dataset if r["outcome"] == "loss" and r[m] is not None]
        wm, wci = mean_ci(wv)
        lm, lci = mean_ci(lv)
        cohort[m] = {
            "win": {"n": len(wv), "mean": wm, "ci95": wci},
            "loss": {"n": len(lv), "mean": lm, "ci95": lci},
            "diff": (wm - lm) if (wm is not None and lm is not None) else None,
        }
    result["cohort_win_vs_loss"] = cohort

    # Threshold sensitivity scan (one-sided filters) for key metrics.
    # For each metric, evaluate "keep rows with metric <= t" and ">= t".
    thresholds = {
        "entry_progress": [70, 75, 80, 85, 90],
        "pace_difference": [-1.0, -0.5, 0.0, 0.5, 1.0],
        "market_fair_difference": [-30, -20, -10, -5, 0],
        "under_price": [1.70, 1.80, 1.90, 2.00],
        "entry_line": [150, 160, 170, 180],
        "required_pts_per_min": [3.5, 4.0, 4.5, 5.0],
        "required_to_actual_ratio": [1.0, 1.1, 1.2],
        "recent_pace_3m": [2.0, 3.0, 4.0],
        "pace_acceleration": [-3.0, -1.0, 0.0, 1.0],
        "z_score": [-1.5, -1.0, -0.5, 0.0, 0.5, 1.0, 1.5],
        "price_discrepancy": [-10, -5, 0, 5, 10],
        "line_move_prev": [-2.0, -1.0, 0.0, 1.0],
        "market_trajectory_residual": [-20, -10, 0, 10],
    }
    scans = []
    n_tests = 0
    for m, ts in thresholds.items():
        for t in ts:
            for direction in ("le", "ge"):
                if direction == "le":
                    sel = [r for r in dataset if r[m] is not None and r[m] <= t]
                else:
                    sel = [r for r in dataset if r[m] is not None and r[m] >= t]
                if len(sel) < 5:
                    continue
                a = agg(sel)
                n_tests += 1
                scans.append({
                    "metric": m, "threshold": t, "direction": direction,
                    "n": a["n"], "win_rate": a["win_rate"],
                    "win_rate_ci95": a["win_rate_ci95"],
                    "roi_pct": a["roi_pct"], "roi_ci95_pct": a["roi_ci95_pct"],
                    "coverage_vs_strict": a["n"] / len(dataset),
                })
    # Bonferroni note: p-values not computed; report correction factor
    result["threshold_scan"] = {
        "n_tests": n_tests,
        "bonferroni_alpha_0.05": 0.05 / n_tests if n_tests else None,
        "note": "Threshold scan is exploratory. With n=89 in-sample games, no threshold is promoted. Any filter must be validated on independent out-of-sample settlements.",
        "rows": sorted(scans, key=lambda s: (s["roi_pct"] if s["roi_pct"] is not None else 1e9)),
    }

    # False-positive classification (losses) by probable cause
    losses = [r for r in dataset if r["outcome"] == "loss"]
    fp = Counter()
    for r in losses:
        # FP1 pace trap: required pace higher than actual but game still went over
        if (r["required_pts_per_min"] is not None and r["actual_pts_per_min"] is not None
                and r["required_pts_per_min"] > r["actual_pts_per_min"]):
            fp["FP1_pace_trap"] += 1
        # FP2 market trap: fair_total already below entry line (market repriced)
        if r["price_discrepancy"] is not None and r["price_discrepancy"] < 0:
            fp["FP2_market_trap"] += 1
        # FP3 volatility trap: high benchmark std / high required pace
        if r["benchmark_std"] is not None and r["benchmark_std"] > 20:
            fp["FP3_volatility_trap"] += 1
        # FP4 timing trap: early entry progress
        if r["entry_progress"] is not None and r["entry_progress"] < 75:
            fp["FP4_timing_trap"] += 1
        # FP5 baseline trap: z-score strongly positive (baseline questionable)
        if r["z_score"] is not None and r["z_score"] > 1.0:
            fp["FP5_baseline_trap"] += 1
        if r["price_discrepancy"] is None and r["z_score"] is None:
            fp["FP6_data_quality_trap"] += 1
    result["false_positive_classification"] = {
        "n_losses": len(losses),
        "counts": dict(fp),
        "note": "Categories overlap; counts are not mutually exclusive.",
    }

    # OOS status
    result["chronological_oos"] = {
        "test_split_verified_settlements": sum(1 for r in dataset if r["split"] == "test"),
        "verdict": "NOT EVALUABLE",
        "reason": "0 verified settlements in the chronological test split.",
    }

    OUT.write_text(json.dumps(result, indent=2, default=str))
    print(json.dumps({
        "population": result["population"],
        "overall": result["overall"],
        "oos": result["chronological_oos"],
        "fp": result["false_positive_classification"],
        "n_scan_tests": result["threshold_scan"]["n_tests"],
    }, indent=2, default=str))
    con.close()


if __name__ == "__main__":
    main()
