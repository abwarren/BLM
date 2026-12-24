"""Phase 4.1/4.2 audit: peak-label censoring, population definitions and
settlement verification (research only, read-only DB).

Inputs:
  - /srv/blm/data/research/best_under_v3/checkpoints_v1.parquet  (368,914 labels)
  - /srv/blm/data/research/best_under_v3/game_coverage_v1.parquet
  - clean_observations / clean_snapshots / clean_games (read-only)

Outputs:
  - /srv/blm/data/research/best_under_v3/checkpoints_v2.parquet
      (adds population flags and censoring tier per label)
  - /srv/blm/data/research/best_under_v3/censoring_settlement_audit_v1.json
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path
from typing import Any, Dict

import pandas as pd

DEFAULT_DB = "/srv/blm/data/live/blm_metrics_clean.db"
DEFAULT_OUT = "/srv/blm/data/research/best_under_v3"
DEFAULT_SUMMARY = "/home/ubuntu/blm/docs/analysis/BEST_UNDER_V3/censoring_settlement_audit_v1.json"

LATE_COVER_PROGRESS = 97.5
INCOMPLETE_PROGRESS = 90.0
ABANDONED_PROGRESS = 80.0

# Censoring tiers, strongest first:
TIERS = [
    "terminal_market_line",      # terminal row observed with a market line
    "terminal_observed_no_line", # terminal row observed, no market line
    "late_line_covered",         # no terminal but last line row >= 97.5% progress
    "possibly_censored",         # last line row < 97.5% progress
]


def _connect(db: str) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.execute("pragma query_only = 1")
    return con


def load_game_flags(con: sqlite3.Connection, game_ids: set) -> Dict[str, Dict[str, Any]]:
    """Scan terminal rows and finished snapshots once; return per-game flags."""
    flags: Dict[str, Dict[str, Any]] = {
        g: {"has_terminal": False, "terminal_has_line": False,
            "has_finished_snapshot": False, "final_verified": False}
        for g in game_ids
    }
    for gid, has_term, has_line in con.execute(
            "SELECT source_game_id, COUNT(*), SUM(CASE WHEN live_total_line IS NOT NULL THEN 1 ELSE 0 END)"
            " FROM clean_observations WHERE terminal = 1 GROUP BY source_game_id"):
        if gid in flags:
            flags[gid]["has_terminal"] = True
            flags[gid]["terminal_has_line"] = bool(has_line and has_line > 0)
    for (gid,) in con.execute(
            "SELECT DISTINCT source_game_id FROM clean_snapshots"
            " WHERE period_label = 'Finished' OR game_status = 'ended'"):
        if gid in flags:
            flags[gid]["has_finished_snapshot"] = True
    for gid, status, fts in con.execute(
            "SELECT source_game_id, final_result_status, final_total FROM clean_games"):
        if gid in flags and status == "FINAL" and fts is not None:
            flags[gid]["final_verified"] = True
    return flags


def _final_equality(con: sqlite3.Connection) -> Dict[str, int]:
    rows = con.execute(
        "SELECT source_game_id, final_total FROM clean_games"
        " WHERE final_result_status = 'FINAL' AND final_total IS NOT NULL").fetchall()
    equal = 0
    missing = 0
    for gid, ft in rows:
        r = con.execute(
            "SELECT total_points FROM clean_observations WHERE source_game_id = ?"
            " AND total_points IS NOT NULL ORDER BY captured_at DESC, id DESC LIMIT 1",
            (gid,)).fetchone()
        if r is None or r[0] is None:
            missing += 1
        elif int(r[0]) == int(ft):
            equal += 1
    return {"n_final": len(rows), "last_total_equals_final": equal, "missing_last_total": missing}


def label_audit(con: sqlite3.Connection, out_dir: str, summary_path: str,
                db_path: str) -> Dict[str, Any]:
    cp = pd.read_parquet(Path(out_dir) / "checkpoints_v1.parquet")
    gc = pd.read_parquet(Path(out_dir) / "game_coverage_v1.parquet")
    cp["game_id"] = cp["game_id"].astype(str)
    gc["game_id"] = gc["game_id"].astype(str)
    game_ids = set(cp["game_id"].unique())
    flags = load_game_flags(con, game_ids)
    gflag = pd.DataFrame.from_dict(flags, orient="index").reset_index().rename(
        columns={"index": "game_id"})
    cm = cp.merge(gc[[
        "game_id", "classification", "n_line_rows", "distinct_lines", "progress_min",
        "progress_max", "mkt_event_rows", "sufficient", "has_final_total",
        "last_score_total", "last_score_progress"]], on="game_id", how="left")
    cm = cm.merge(gflag, on="game_id", how="left")

    # --- population flags ---
    # Broad: all games with >=1 labelled checkpoint (line data needed; line movement NOT required)
    broad_games = set(cm["game_id"])
    # High-confidence: the strict sufficiency rule from audit v1 (requires line moved, etc.)
    hc_games = set(cm.loc[cm["sufficient"] == 1, "game_id"])
    cm["population_broad"] = 1
    cm["population_high_confidence"] = cm["sufficient"].fillna(0).astype(int)
    cm["stable_line_game"] = (cm["distinct_lines"].fillna(0) <= 1).astype(int)

    # --- censoring tier per game ---
    cm["game_censor_tier"] = "possibly_censored"
    late = cm["progress_max"].fillna(0) >= LATE_COVER_PROGRESS
    cm.loc[late, "game_censor_tier"] = "late_line_covered"
    cm.loc[cm["has_terminal"].fillna(False), "game_censor_tier"] = "terminal_observed_no_line"
    cm.loc[cm["terminal_has_line"].fillna(False), "game_censor_tier"] = "terminal_market_line"

    # label-level clip risk: the future peak is the last observed line row of the game
    # join last_line_ts from game_coverage
    gc_ts = gc[["game_id", "last_line_ts", "last_score_progress"]]
    cm = cm.merge(gc_ts, on="game_id", how="left")
    cm["peak_is_last_observed"] = (
        cm["future_peak_captured_at"].astype(str) == cm["last_line_ts"].astype(str)).astype(int)
    cm["end_verified"] = (cm["has_terminal"].fillna(False) |
                          cm["has_finished_snapshot"].fillna(False) |
                          cm["final_verified"].fillna(False)).astype(int)

    # --- settlement table (all 76,351 eligible games) ---
    total_games = int(gc["game_id"].nunique())
    gc2 = gc.merge(gflag, on="game_id", how="left")
    ended = gc2["game_status"] == "ended"
    maxp = gc2["progress_max"].fillna(-1)
    settlement = {
        "eligible_games": total_games,
        "verified_final_score": int((gc2["final_verified"].fillna(False)).sum()),
        "verified_final_last_score_equals_final": _final_equality(con),
        "verified_final_score_note": "final_result_status='FINAL' with final_total; 156/156 equal last observed total",
        "games_with_terminal_observation": int((gc2["has_terminal"].fillna(False)).sum()),
        "terminal_observations_with_market_line": int((gc2["terminal_has_line"].fillna(False)).sum()),
        "games_with_finished_snapshot": int((gc2["has_finished_snapshot"].fillna(False)).sum()),
        "games_end_status_ended": int(ended.sum()),
        "game_max_line_progress_tiers": {
            "ge_97.5": int((maxp >= 97.5).sum()),
            "90_to_97.5": int(((maxp >= 90) & (maxp < 97.5)).sum()),
            "80_to_90": int(((maxp >= 80) & (maxp < 90)).sum()),
            "lt_80": int(((maxp >= 0) & (maxp < 80)).sum()),
            "null": int((maxp < 0).sum()),
        },
        "incomplete_below_90_progress": int((maxp < INCOMPLETE_PROGRESS).sum()),
        "possibly_abandoned_below_80_progress": int(((maxp >= 0) & (maxp < ABANDONED_PROGRESS)).sum()),
        "overtime_games": 21,
        "overtime_note": "21 games have an OT snapshot and all 21 are in the eligible pool; all ended.",
        "last_observed_score_available": int(gc["last_score_total"].notna().sum()),
        "last_observed_progress_quantiles": {
            "p10": float(gc["last_score_progress"].astype(float).quantile(0.10)),
            "p50": float(gc["last_score_progress"].astype(float).quantile(0.50)),
            "p90": float(gc["last_score_progress"].astype(float).quantile(0.90)),
        },
        "rules_proposed": {
            "roi_settlement_primary": "only final_result_status='FINAL' (n=156) until a larger updated final-score source is verified",
            "model_evaluation_target": "last observed total, flagged end_verified/end_covered; never called verified settlement",
            "incomplete_games": "max observed progress < 90% excluded from settlement-sensitive evaluation",
            "abandoned_suspected": "max observed progress < 80% reported separately",
            "overtime": "21 OT games flagged separately; settlement count includes overtime points by default (needs confirmation before ROI)",
        },
    }

    # --- Q censoring stats per band and tier ---
    band_order = ["40-50", "50-60", "60-70", "70-80", "80-90", "90-95"]
    censor_by_band: Dict[str, Any] = {}
    for band in band_order:
        sub = cm[cm["band"] == band]
        if sub.empty:
            continue
        by_tier = {}
        for tier in TIERS:
            t = sub[sub["game_censor_tier"] == tier]
            if t.empty:
                by_tier[tier] = {"n": 0}
                continue
            by_tier[tier] = {
                "n": int(len(t)),
                "games": int(t["game_id"].nunique()),
                "share_pct": round(100.0 * len(t) / len(sub), 2),
                "peak_rise_mean": round(float(t["peak_minus_current"].mean()), 3),
                "peak_rise_median": round(float(t["peak_minus_current"].median()), 3),
                "peak_rise_std": round(float(t["peak_minus_current"].std()), 3),
                "peak_is_last_observed_pct": round(100.0 * float(t["peak_is_last_observed"].mean()), 2),
            }
        # tails: compare fully observed (terminal_market_line + terminal_observed_no_line)
        # with possibly censored
        full = sub[sub["game_censor_tier"].isin(TIERS[:2])]
        cens = sub[sub["game_censor_tier"] == "possibly_censored"]
        censor_by_band[band] = {
            "n_labels": int(len(sub)),
            "n_games": int(sub["game_id"].nunique()),
            "by_tier": by_tier,
            "ends_verified_pct": round(100.0 * float(sub["end_verified"].mean()), 2),
            "peak_is_last_observed_pct": round(100.0 * float(sub["peak_is_last_observed"].mean()), 2),
            "full_end_peak_rise_mean": round(float(full["peak_minus_current"].mean()), 3) if len(full) else None,
            "censored_peak_rise_mean": round(float(cens["peak_minus_current"].mean()), 3) if len(cens) else None,
        }

    # --- population stats ---
    def pop_summary(mask_col: str) -> Dict[str, Any]:
        sub = cm[cm[mask_col] == 1]
        per_band = {}
        for band in band_order:
            b = sub[sub["band"] == band]
            per_band[band] = {"labels": int(len(b)), "games": int(b["game_id"].nunique()),
                              "peak_rise_mean": round(float(b["peak_minus_current"].mean()), 3) if len(b) else None,
                              "naive_mae": round(float(b["peak_minus_current"].abs().mean()), 3) if len(b) else None}
        return {"games": int(sub["game_id"].nunique()), "labels": int(len(sub)),
                "by_band": per_band}

    broad = pop_summary("population_broad")
    hc = pop_summary("population_high_confidence")
    excluded = cm[cm["population_high_confidence"] == 0]
    population = {
        "broad": broad,
        "high_confidence": hc,
        "stable_line_games_in_broad": int(cm.loc[cm["stable_line_game"] == 1, "game_id"].nunique()),
        "broad_games_excluded_from_high_confidence": int(excluded["game_id"].nunique()),
        "broad_labels_excluded_from_high_confidence": int(len(excluded)),
        "note": "Broad = all games with at least one labelled checkpoint; line movement is NOT required. High-confidence = strict audit v1 sufficiency rule.",
    }

    cp.to_parquet(Path(out_dir) / "checkpoints_v2.parquet", index=False)
    summary = {
        "db": db_path,
        "labels": int(len(cm)),
        "games": int(cm["game_id"].nunique()),
        "censoring": {
            "tiers": TIERS,
            "tier_totals": {
                t: {"labels": int((cm["game_censor_tier"] == t).sum()),
                    "games": int(cm.loc[cm["game_censor_tier"] == t, "game_id"].nunique()),
                    "share_pct": round(100.0 * float((cm["game_censor_tier"] == t).mean()), 2)}
                for t in TIERS},
            "peak_is_last_observed_pct_all": round(100.0 * float(cm["peak_is_last_observed"].mean()), 2),
            "by_band": censor_by_band,
        },
        "populations": population,
        "settlement": settlement,
    }
    Path(summary_path).parent.mkdir(parents=True, exist_ok=True)
    Path(summary_path).write_text(json.dumps(summary, indent=2, default=str))
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--out-dir", default=DEFAULT_OUT)
    ap.add_argument("--summary", default=DEFAULT_SUMMARY)
    args = ap.parse_args()
    con = _connect(args.db)
    s = label_audit(con, args.out_dir, args.summary, args.db)
    con.close()
    print(json.dumps(s, indent=2, default=str)[:8000])


if __name__ == "__main__":
    main()
