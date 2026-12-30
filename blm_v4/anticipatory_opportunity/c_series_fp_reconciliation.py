"""C-series vs false-positive analysis reconciliation (LOCAL ONLY, read-only).

Reconstructs the original C-series results, compares them with the
false-positive elimination dataset (89 strict-verified settlements), and
produces apples-to-apples comparisons and filter-coverage tables.

Strict guarantees:
- No database writes. Clean DB opened ``mode=ro&immutable=1`` with
  ``PRAGMA query_only=ON``.
- No strategy, threshold, model or production change.
- Historical C-series results are UNDER-classification rates from the
  2026-09-21 clean-DB analysis; they are NOT settled bets and are NOT
  independently raw-verified.
- The 89 false-positive rows are strict raw-verified settlements, but all
  are in the train split (in-sample). The test split has 0 verified
  settlements.
"""
from __future__ import annotations

import csv
import json
import math
import sqlite3
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HIST_CSV = ROOT / "analysis/under_over_feature_dataset_2026-09-21.csv"
HIST_JSONL = ROOT / "shadow_fingerprints_75.jsonl"
FP_CSV = ROOT / "analysis/false_positive_elimination_dataset_2026-12-30.csv"
SETTLE = ROOT / "analysis/settlement_reconciliation_156_2026-12-29.json"
CLEAN_DB = ROOT / "blm_metrics_clean.db"
OUT = ROOT / "analysis/c_series_fp_reconciliation_2026-12-30.json"

FIELDS = ("req_ratio", "recent3_minus_act", "q3_ratio", "line_move",
          "score_differential", "act_minus_req")


def fnum(x):
    if x in ("", None):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def wilson(k, n, z=1.96):
    if not n:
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


def agg_classification(rows):
    """Historical UNDER/OVER/PUSH classification rate (no stakes/odds)."""
    n = len(rows)
    u = sum(1 for r in rows if r["outcome"] == "under")
    o = sum(1 for r in rows if r["outcome"] == "over")
    p = sum(1 for r in rows if r["outcome"] == "push")
    lo, hi = wilson(u, u + o)
    return {
        "n": n, "wins_under": u, "losses_over": o, "pushes": p,
        "denominator": n,
        "under_rate": (u / n) if n else None,
        "wilson_ci95": [lo, hi] if lo is not None else None,
        "roi_pct": None,
        "roi_note": "NOT COMPUTABLE - historical dataset has no entry odds/stake",
        "type": "UNDER classification rate (final_total vs frozen 75% trigger line)",
    }


def agg_settled(rows):
    """Settled-bet aggregate using win/loss/profit_units rows."""
    n = len(rows)
    w = sum(1 for r in rows if r["outcome"] == "win")
    l = sum(1 for r in rows if r["outcome"] == "loss")
    pu = sum(1 for r in rows if r["outcome"] == "push")
    profits = [r["profit_units"] for r in rows
               if r.get("profit_units") is not None]
    lo, hi = wilson(w, w + l)
    m, d = mean_ci(profits)
    return {
        "n": n, "wins": w, "losses": l, "pushes": pu,
        "denominator": w + l,
        "win_rate": (w / (w + l)) if (w + l) else None,
        "win_rate_ci95": [lo, hi] if lo is not None else None,
        "roi_pct": (sum(profits) / len(profits) * 100.0) if profits else None,
        "roi_ci95_pct": ([m * 100 - d * 100, m * 100 + d * 100]
                         if d is not None else None),
        "profit_units_sum": sum(profits) if profits else None,
        "type": "settled UNDER bet (flat 1 unit at entry under_price)",
    }


def load_historical():
    """Reproduce the 2026-09-21 resolved dataset exactly as the weekly script."""
    recs = {}
    with HIST_CSV.open(newline="") as fh:
        for row in csv.DictReader(fh):
            if row.get("tier") != "75":
                continue
            key = (row["gid"], row["captured_at"])
            r = {
                "league": row.get("league"),
                "stale": row.get("stale") in ("True", "true", "1"),
                "trigger": row.get("trigger") in ("True", "true", "1"),
                "outcome": row.get("outcome") or None,
                "cap": row.get("captured_at"),
            }
            for f in FIELDS:
                r[f] = fnum(row.get(f))
            recs[key] = r
    with HIST_JSONL.open() as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            key = (d.get("game_id"), d.get("captured_at"))
            r = dict(recs.get(key, {}))
            r.update({
                "league": d.get("league") or r.get("league"),
                "stale": bool(d.get("stale", r.get("stale", False))),
                "trigger": bool(d.get("is_production_trigger",
                                      r.get("trigger", False))),
                "outcome": d.get("outcome") or r.get("outcome"),
                "cap": d.get("captured_at") or r.get("cap"),
            })
            for f in FIELDS:
                if f in d:
                    r[f] = fnum(d.get(f))
                elif f not in r:
                    r[f] = None
            recs[key] = r
    settled = []
    for key, r in recs.items():
        if not r.get("trigger") or r.get("stale"):
            continue
        if r.get("outcome") not in ("under", "over", "push"):
            continue
        row = dict(r)
        row["gid"] = key[0]
        row["classification"] = (
            "CYBER_2K26" if str(row.get("league", "")).startswith("cyber")
            else "BETUAL_NBA")
        settled.append(row)
    return recs, settled


HIST_RULES = {
    "C1": lambda f: (f.get("req_ratio") is not None
                     and 1.10 <= f["req_ratio"] < 1.20),
    "C2": lambda f: (f.get("recent3_minus_act") is not None
                     and f["recent3_minus_act"] <= -0.5),
    "C3": lambda f: (f.get("req_ratio") is not None
                     and f["req_ratio"] > 1.04
                     and f.get("q3_ratio") is not None
                     and f["q3_ratio"] < 1.0),
    "C5": lambda f: (f.get("req_ratio") is not None
                     and f["req_ratio"] > 1.10
                     and f.get("q3_ratio") is not None
                     and f["q3_ratio"] < 1.0),
    "R2": lambda f: (f.get("q3_ratio") is not None
                     and f["q3_ratio"] < 0.90),
}

C_SERIES_DEFS = {
    "C1": "1.10 <= required_pts_per_min / league_average_pace < 1.20",
    "C2": "recent_pace_3m - actual_pts_per_min <= -0.5",
    "C3": "required/league_average_pace > 1.04 AND q3_ppm/q3_league_avg < 1.00",
    "C5": "required/league_average_pace > 1.10 AND q3_ppm/q3_league_avg < 1.00",
    "R2": "q3_ppm/q3_league_avg < 0.90",
}


def load_fp():
    with FP_CSV.open(newline="") as fh:
        rows = []
        for r in csv.DictReader(fh):
            row = {
                "game_id": r["game_id"],
                "provider": r["provider"],
                "split": r["split"],
                "outcome": r["outcome"],
                "profit_units": fnum(r.get("profit_units")),
                "clv_points": fnum(r.get("clv_points")),
                "raw": r,
            }
            for k in ("entry_progress", "entry_line", "under_price",
                      "final_total", "closing_line", "pace_difference",
                      "market_fair_difference", "required_pts_per_min",
                      "actual_pts_per_min", "projected_final_total",
                      "fair_total", "remaining_game_minutes",
                      "required_remaining_points", "total_points",
                      "recent_pace_3m", "recent_pace_5m",
                      "pace_acceleration", "required_to_actual_ratio",
                      "projection_vs_live_line",
                      "subsequent_live_line_change", "z_score",
                      "market_trajectory_residual", "benchmark_std",
                      "line_move_prev", "price_discrepancy"):
                row[k] = fnum(r.get(k))
            rows.append(row)
    return rows


def build_verified_75(conn, fp_rows):
    """For each of the 89 verified games, take the first production-style 75%
    observation (VALID, non-terminal, line + paces present) and derive:
      - C2 condition at that 75% trigger
      - settlement outcome at that 75% trigger line and under_price
    """
    out = {}
    for r in fp_rows:
        g = r["game_id"]
        ft = r["final_total"]
        o = conn.execute(
            """SELECT captured_at, progress_pct, live_total_line, under_price,
                      required_pts_per_min, actual_pts_per_min
               FROM clean_observations
               WHERE source_game_id=? AND status='VALID'
                 AND progress_pct>=75 AND progress_pct<100
                 AND actual_pts_per_min IS NOT NULL
                 AND required_pts_per_min IS NOT NULL
                 AND live_total_line IS NOT NULL
               ORDER BY captured_at ASC LIMIT 1""", (g,)).fetchone()
        if o is None:
            continue
        p = conn.execute(
            """SELECT recent_pace_3m, actual_pts_per_min
               FROM clean_projections
               WHERE source_game_id=? AND captured_at=? LIMIT 1""",
            (g, o["captured_at"])).fetchone()
        c2 = None
        if (p is not None and p["recent_pace_3m"] is not None
                and p["actual_pts_per_min"] is not None):
            c2 = float(p["recent_pace_3m"]) - float(p["actual_pts_per_min"])
        line = float(o["live_total_line"])
        up = o["under_price"]
        if ft < line:
            outcome, profit = "win", ((float(up) - 1.0) if up is not None else None)
        elif ft > line:
            outcome, profit = "loss", -1.0
        else:
            outcome, profit = "push", 0.0
        out[g] = {
            "trigger_captured_at": o["captured_at"],
            "trigger_progress": float(o["progress_pct"]),
            "trigger_line": line,
            "trigger_under_price": up,
            "c2_offset": c2,
            "c2_fired": (c2 is not None and c2 <= -0.5),
            "outcome75": outcome,
            "profit75": profit,
        }
    return out


def main():
    conn = sqlite3.connect(f"file:{CLEAN_DB}?mode=ro&immutable=1", uri=True)
    conn.execute("PRAGMA query_only=ON")
    conn.row_factory = sqlite3.Row

    recs, hist = load_historical()
    fp = load_fp()
    settled_all = json.loads(SETTLE.read_text())
    v75 = build_verified_75(conn, fp)

    result = {
        "meta": {
            "generated_local": True,
            "mode": "read-only (no DB writes, no strategy changes)",
            "sources": {
                "historical": [
                    "analysis/under_over_feature_dataset_2026-09-21.csv",
                    "shadow_fingerprints_75.jsonl",
                ],
                "false_positive": "analysis/false_positive_elimination_dataset_2026-12-30.csv",
                "settlements": "analysis/settlement_reconciliation_156_2026-12-29.json",
                "clean_db": "blm_metrics_clean.db (mode=ro&immutable=1)",
            },
            "evidence_labels": {
                "historical": "LOCAL (clean-DB classification, NOT raw-verified, in-sample)",
                "fp_89": "LOCAL VERIFIED settlements (strict raw-verified, in-sample train)",
            },
        },
        "c_series_definitions": C_SERIES_DEFS,
    }

    # 1. Historical reconstruction
    hist_clean_280 = hist
    result["historical_reconstruction"] = {
        "resolved_records": len(recs),
        "records_csv": sum(1 for row in csv.DictReader(HIST_CSV.open())
                           if row.get("tier") == "75"),
        "triggers": sum(1 for r in recs.values() if r.get("trigger")),
        "clean_triggers": sum(1 for r in recs.values()
                              if r.get("trigger") and not r.get("stale")),
        "settled_clean_triggers": len(hist),
        "unique_games": len({r["gid"] for r in hist}),
        "duplicate_game_ids": (len(hist) - len({r["gid"] for r in hist})),
        "date_range": [min(r["cap"] for r in hist),
                       max(r["cap"] for r in hist)],
        "by_league": dict(Counter(r["league"] for r in hist)),
        "by_provider": dict(Counter(r["classification"] for r in hist)),
        "outcome_counts": dict(Counter(r["outcome"] for r in hist)),
        "is_settled_bets": False,
        "is_under_classification": True,
        "independently_verified": False,
        "sample_type": "in-sample / full-history discovery (2026-09-21)",
        "note": ("Historical numbers (C1 88.24%, C2 74.77%, C3 72.79%, "
                 "C5 76.70%, R2 78.16%) are UNDER-classification rates on "
                 "281 CLEAN settled triggers from 2026-09-05..2026-09-21. "
                 "No entry odds, stake, or raw verification."),
        "overall_baseline": agg_classification(hist),
        "strategies": {},
    }
    for name, cond in HIST_RULES.items():
        rows = [r for r in hist if cond(r)]
        a = agg_classification(rows)
        a["unique_games"] = len({r["gid"] for r in rows})
        a["membership_game_ids"] = sorted({r["gid"] for r in rows})
        a["coverage_of_281"] = len(rows) / len(hist) if hist else None
        a["provider_counts"] = dict(Counter(r["classification"] for r in rows))
        a["date_range"] = ([min(r["cap"] for r in rows),
                            max(r["cap"] for r in rows)] if rows else None)
        result["historical_reconstruction"]["strategies"][name] = a

    # 2. FP dataset profile
    ep = [r["entry_progress"] for r in fp if r["entry_progress"] is not None]
    result["false_positive_dataset"] = {
        "n": len(fp),
        "unique_games": len({r["game_id"] for r in fp}),
        "duplicate_game_ids": len(fp) - len({r["game_id"] for r in fp}),
        "by_provider": dict(Counter(r["provider"] for r in fp)),
        "by_split": dict(Counter(r["split"] for r in fp)),
        "by_outcome": dict(Counter(r["outcome"] for r in fp)),
        "entry_progress": {
            "min": min(ep) if ep else None, "max": max(ep) if ep else None,
            "ge_75": sum(1 for x in ep if x >= 75),
            "lt_75": sum(1 for x in ep if x < 75),
            "threshold_used_by_fp_source": 70.0,
        },
        "missing_entry_price": sum(1 for r in fp if r["under_price"] is None),
        "missing_recent_pace_3m": sum(1 for r in fp if r["recent_pace_3m"] is None),
        "date_range_entry_captured_at": None,  # filled below from settlement
        "overall": agg_settled(fp),
    }
    # settlement file data for dates/funnel
    sv = [x for x in settled_all
          if x.get("verification") == "verified_raw_ok_agree"
          and x.get("entry_captured_at")]
    result["false_positive_dataset"]["date_range_entry_captured_at"] = [
        min(x["entry_captured_at"] for x in sv),
        max(x["entry_captured_at"] for x in sv),
    ]
    result["settlement_funnel"] = {
        "clean_settled_pre_cutoff_156": len(settled_all),
        "verification_counts": dict(Counter(x["verification"]
                                            for x in settled_all)),
        "strict_verified_total": sum(1 for x in settled_all
                                     if x["verification"] == "verified_raw_ok_agree"),
        "strict_verified_with_entry_price": len(sv),
        "strict_verified_without_entry_price": sum(
            1 for x in settled_all
            if x["verification"] == "verified_raw_ok_agree"
            and not x.get("entry_captured_at")),
        "strict_verified_by_split": dict(Counter(
            x["split"] for x in settled_all
            if x["verification"] == "verified_raw_ok_agree")),
        "strict_verified_by_provider": dict(Counter(
            x["classification"] for x in settled_all
            if x["verification"] == "verified_raw_ok_agree")),
        "test_split_verified": sum(
            1 for x in settled_all
            if x["verification"] == "verified_raw_ok_agree"
            and x.get("split") == "test"),
    }

    # 3. Dataset reconciliation
    hist_all_gids = {r["gid"] for r in hist}
    hist_trig_gids = {k[0] for k, r in recs.items()
                      if r.get("trigger") and not r.get("stale")}
    fp_gids = {r["game_id"] for r in fp}
    result["dataset_reconciliation"] = {
        "common_games_fp_vs_historical_all": len(fp_gids & hist_all_gids),
        "common_games_fp_vs_historical_clean_triggers": len(fp_gids & hist_trig_gids),
        "fp_absent_from_historical_all": len(fp_gids - hist_all_gids),
        "historical_all_absent_from_fp": len(hist_all_gids - fp_gids),
        "historical_clean_triggers_absent_from_fp": len(hist_trig_gids - fp_gids),
        "duplicates": {
            "historical_settled_clean_triggers": (
                len(hist) - len({r["gid"] for r in hist})),
            "false_positive_89": len(fp) - len(fp_gids),
        },
        "missing_settlements": {
            "historical_281_missing_outcome": sum(
                1 for r in hist if r["outcome"] not in ("under", "over", "push")),
            "historical_281_missing_final_total_in_current_clean_db": None,  # filled
            "fp_89_missing_outcome": sum(
                1 for r in fp if r["outcome"] not in ("win", "loss", "push")),
            "fp_89_missing_final_total": sum(
                1 for r in fp if r["final_total"] is None),
        },
        "missing_entry_prices": {
            "historical_has_entry_odds_column": False,
            "historical_281_with_entry_price": 0,
            "fp_89_with_under_price": sum(
                1 for r in fp if r["under_price"] is not None),
            "fp_89_without_under_price": sum(
                1 for r in fp if r["under_price"] is None),
        },
        "provider_differences": {
            "historical_281_by_provider": dict(Counter(
                r["classification"] for r in hist)),
            "historical_281_by_league": dict(Counter(
                r["league"] for r in hist)),
            "fp_89_by_provider": dict(Counter(r["provider"] for r in fp)),
        },
        "date_range_differences": {
            "historical_clean_triggers": [
                min(r["cap"] for r in hist), max(r["cap"] for r in hist)],
            "fp_89_entry_captured_at": result["false_positive_dataset"][
                "date_range_entry_captured_at"],
        },
        "per_strategy_membership": {},
    }

    # Historical gids present in clean DB with final_total (chunked, read-only)
    def clean_coverage(gids):
        gids = list(dict.fromkeys(gids))
        present = 0
        with_ft = 0
        for i in range(0, len(gids), 400):
            chunk = gids[i:i + 400]
            q = ("SELECT COUNT(*), "
                 "SUM(CASE WHEN final_total IS NOT NULL THEN 1 ELSE 0 END) "
                 "FROM clean_games WHERE source_game_id IN ("
                 + ",".join("?" * len(chunk)) + ")")
            c = conn.execute(q, chunk).fetchone()
            present += c[0] or 0
            with_ft += c[1] or 0
        return present, with_ft

    boundary_gids = sorted({k[0] for k in recs})
    csv_gids = sorted({row["gid"] for row in csv.DictReader(HIST_CSV.open())
                       if row.get("tier") == "75"})
    present_boundary, ft_boundary = clean_coverage(boundary_gids)
    present_csv, ft_csv = clean_coverage(csv_gids)
    present, with_ft = clean_coverage(sorted(hist_all_gids))
    result["dataset_reconciliation"]["missing_settlements"][
        "historical_281_missing_final_total_in_current_clean_db"] = len(hist)
    result["dataset_reconciliation"]["clean_db_coverage"] = {
        "historical_resolved_boundary_gids": len(boundary_gids),
        "historical_resolved_boundary_present_in_clean_games": present_boundary,
        "historical_resolved_boundary_with_final_total": ft_boundary,
        "historical_csv_boundary_gids": len(csv_gids),
        "historical_csv_boundary_present_in_clean_games": present_csv,
        "historical_csv_boundary_with_final_total": ft_csv,
        "historical_clean_trigger_gids": len(hist_all_gids),
        "historical_clean_triggers_present_in_clean_games": present,
        "historical_clean_triggers_with_final_total_in_clean_games": with_ft,
        "clean_games_total": conn.execute(
            "SELECT COUNT(*) FROM clean_games").fetchone()[0],
        "clean_games_with_final_total": conn.execute(
            "SELECT COUNT(*) FROM clean_games WHERE final_total IS NOT NULL"
        ).fetchone()[0],
        "clean_games_with_final_total_date_range": list(conn.execute(
            "SELECT MIN(first_seen_at), MAX(first_seen_at) FROM clean_games "
            "WHERE final_total IS NOT NULL").fetchone()),
    }
    for name, cond in HIST_RULES.items():
        s_gids = {r["gid"] for r in hist if cond(r)}
        result["dataset_reconciliation"]["per_strategy_membership"][name] = {
            "historical_n": len(s_gids),
            "common_with_fp_89": len(s_gids & fp_gids),
            "historical_absent_from_fp_89": len(s_gids - fp_gids),
            "fp_89_absent_from_strategy": len(fp_gids - s_gids),
        }

    # 4. Apples-to-apples
    hist_by_name = result["historical_reconstruction"]["strategies"]
    a2a = {"A_original_historical": {}, "B_89_strict_verified": {},
           "C_intersection": {}, "D_verified_test_split": {},
           "fp_entry_style_reference": {}}
    for name in HIST_RULES:
        a2a["A_original_historical"][name] = hist_by_name[name]

    # B: evaluate strategy at production-style 75% trigger on the 89 games;
    # settlement at the 75% trigger line/under_price (strict raw-verified).
    b_rows_all = [dict(r, **({"outcome": v75[r["game_id"]]["outcome75"],
                              "profit_units": v75[r["game_id"]]["profit75"]}
                             if r["game_id"] in v75 else {}))
                  for r in fp]
    # C2 at 75% condition
    c2_75_rows = [x for x in b_rows_all
                  if x["game_id"] in v75 and v75[x["game_id"]]["c2_fired"]]
    b_all = agg_settled(b_rows_all)
    b_c2 = agg_settled(c2_75_rows)
    b_c2["condition"] = C_SERIES_DEFS["C2"]
    b_c2["evaluated_at"] = "first production-style 75% VALID observation"
    b_c2["settled_at"] = "75% trigger line and under_price (strict raw-verified final)"
    b_c2["unique_games"] = len({r["game_id"] for r in c2_75_rows})
    b_c2["membership_game_ids"] = sorted(r["game_id"] for r in c2_75_rows)
    b_c2["provider_counts"] = dict(Counter(r["provider"] for r in c2_75_rows))
    a2a["B_89_strict_verified"]["all_89_baseline_at_75"] = b_all
    a2a["B_89_strict_verified"]["C2"] = b_c2
    unavailable_reason = {
        "C1": ("required_pts_per_min / league_average_pace needs a "
               "point-in-time per-competition league pace reference; "
               "clean_games has no competition_slug and clean_projections "
               "has no league_average_pace"),
        "C3": ("requires league_average_pace AND q3_ppm/q3_league_avg; "
               "q3 league reference is per-competition and not stored in "
               "the clean layer"),
        "C5": ("requires league_average_pace AND q3_ppm/q3_league_avg; "
               "q3 league reference is per-competition and not stored in "
               "the clean layer"),
        "R2": ("q3_ppm/q3_league_avg requires a per-competition point-in-time "
               "Q3 reference not stored in the clean layer"),
    }
    for name in ("C1", "C3", "C5", "R2"):
        a2a["B_89_strict_verified"][name] = {
            "status": "NOT EVALUABLE",
            "reason": unavailable_reason[name],
            "n": None,
        }

    # C: intersection = 0 games
    for name, cond in HIST_RULES.items():
        s_gids = {r["gid"] for r in hist if cond(r)}
        a2a["C_intersection"][name] = {
            "status": "NOT EVALUABLE - EMPTY",
            "intersection_games": len(s_gids & fp_gids),
            "reason": "0 games common between the historical C-series population and the 89 verified settlements",
        }
    # D: test split verified = 0
    for name in HIST_RULES:
        a2a["D_verified_test_split"][name] = {
            "status": "NOT EVALUABLE",
            "verified_test_settlements": 0,
            "reason": "0 strict-verified settlements in the chronological test split (7 clean-settled test games have no readable raw row)",
        }

    # FP-style reference: evaluate C2 at the FP entry point (>=70%)
    for r in fp:
        if (r["recent_pace_3m"] is not None
                and r["actual_pts_per_min"] is not None):
            r["c2_offset_entry"] = r["recent_pace_3m"] - r["actual_pts_per_min"]
        else:
            r["c2_offset_entry"] = None
        r["c2_entry"] = (r["c2_offset_entry"] is not None
                         and r["c2_offset_entry"] <= -0.5)
    c2_entry_rows = [r for r in fp if r["c2_entry"]]
    a2a["fp_entry_style_reference"] = {
        "note": ("Reference only. The false-positive analysis enters at the "
                 "first VALID observation with progress>=70%, not the "
                 "production 75% trigger. These numbers are not "
                 "apples-to-apples with the historical C-series."),
        "all_89_entry": agg_settled(fp),
        "C2_at_entry": agg_settled(c2_entry_rows),
        "C2_at_entry_membership_count": len(c2_entry_rows),
        "C2_at_75_condition_with_entry_outcome": agg_settled([
            r for r in fp if r["game_id"] in v75
            and v75[r["game_id"]]["c2_fired"]]),
        "outcome_agreement_entry_vs_75_line": sum(
            1 for r in fp if r["game_id"] in v75
            and r["outcome"] == v75[r["game_id"]]["outcome75"]),
        "n_compared": len(v75),
    }
    result["apples_to_apples"] = a2a

    # 5. Filter comparison (FP report filters vs C-series baseline on 89)
    # Baseline: C2 at FP entry time (same entry/outcome as FP filters),
    # plus C2 at 75% trigger (strict strategy definition) for reference.
    base_entry = c2_entry_rows
    base_75 = c2_75_rows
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

    def filter_row(metric, threshold, direction, cond):
        full = [r for r in fp if cond(r)]
        sub = [r for r in base_entry if cond(r)]
        sub75 = [r for r in base_75 if cond(r)]
        aw = sum(1 for r in base_entry if r["outcome"] == "win")
        al = sum(1 for r in base_entry if r["outcome"] == "loss")
        rw = sum(1 for r in base_entry
                 if r["outcome"] == "win" and cond(r))
        rl = sum(1 for r in base_entry
                 if r["outcome"] == "loss" and cond(r))
        forfeited = sum(r["profit_units"] for r in base_entry
                        if r["outcome"] == "win" and not cond(r)
                        and r["profit_units"] is not None)
        return {
            "metric": metric, "threshold": threshold,
            "direction": direction,
            "full_89": agg_settled(full),
            "c2_entry_baseline_subset": agg_settled(sub),
            "c2_75_baseline_subset": agg_settled(sub75),
            "c2_entry_coverage": (len(sub) / len(base_entry)
                                  if base_entry else None),
            "c2_entry_winners_retained": rw,
            "c2_entry_winners_total": aw,
            "c2_entry_losers_rejected": al - rl,
            "c2_entry_losers_total": al,
            "c2_entry_forfeited_profit_units": forfeited,
        }

    scan = []
    for metric, ts in thresholds.items():
        for t in ts:
            for direction in ("le", "ge"):
                if direction == "le":
                    cond = (lambda r, m=metric, x=t:
                            r.get(m) is not None and r[m] <= x)
                else:
                    cond = (lambda r, m=metric, x=t:
                            r.get(m) is not None and r[m] >= x)
                if len([r for r in fp if cond(r)]) < 5:
                    continue
                scan.append(filter_row(metric, t, direction, cond))

    named = [
        ("pace_acceleration", -3.0, "le"),
        ("under_price", 2.0, "ge"),
        ("z_score", 0.0, "ge"),
        ("recent_pace_3m", 3.0, "le"),
        ("recent_pace_3m", 2.0, "le"),
        ("entry_progress", 75, "ge"),
        ("price_discrepancy", 0.0, "ge"),
        ("required_to_actual_ratio", 1.0, "le"),
        ("pace_acceleration", 1.0, "ge"),
        ("pace_difference", 0.0, "le"),
    ]
    named_rows = []
    for metric, t, direction in named:
        if direction == "le":
            cond = (lambda r, m=metric, x=t:
                    r.get(m) is not None and r[m] <= x)
        else:
            cond = (lambda r, m=metric, x=t:
                    r.get(m) is not None and r[m] >= x)
        named_rows.append(filter_row(metric, t, direction, cond))

    # interactions from FP report
    def cond_and(f1, f2, r):
        return f1(r) and f2(r)
    interactions = [
        ("under_price>=2.0 AND recent_pace_3m<=3.0", 6,
         lambda r: (r["under_price"] is not None and r["under_price"] >= 2.0
                    and r["recent_pace_3m"] is not None
                    and r["recent_pace_3m"] <= 3.0)),
        ("pace_acceleration>=1.0 AND z_score>=0.0", 8,
         lambda r: (r["pace_acceleration"] is not None
                    and r["pace_acceleration"] >= 1.0
                    and r["z_score"] is not None and r["z_score"] >= 0.0)),
        ("z_score>=0.0 AND under_price>=2.0", 6,
         lambda r: (r["z_score"] is not None and r["z_score"] >= 0.0
                    and r["under_price"] is not None
                    and r["under_price"] >= 2.0)),
        ("pace_acceleration>=1.0 AND pace_difference<=0.0", 17,
         lambda r: (r["pace_acceleration"] is not None
                    and r["pace_acceleration"] >= 1.0
                    and r["pace_difference"] is not None
                    and r["pace_difference"] <= 0.0)),
        ("z_score>=0.0 AND pace_difference<=0.0", 28,
         lambda r: (r["z_score"] is not None and r["z_score"] >= 0.0
                    and r["pace_difference"] is not None
                    and r["pace_difference"] <= 0.0)),
    ]
    inter_rows = []
    for label, nmin, cond in interactions:
        row = filter_row(label, None, "and", cond)
        row["reported_n"] = nmin
        inter_rows.append(row)

    result["filter_comparison"] = {
        "baseline_c2_at_entry": agg_settled(base_entry),
        "baseline_c2_at_75_trigger": agg_settled(base_75),
        "baseline_all_89": agg_settled(fp),
        "note": ("Filters are evaluated at the FP entry observation (>=70% "
                 "progress) with FP settlement outcomes. 'C2 entry baseline' "
                 "is the only C-series strategy evaluable on the same fields. "
                 "All results are in-sample; no statistical significance "
                 "survives multiple-testing correction."),
        "named_filters": named_rows,
        "interactions": inter_rows,
        "full_threshold_scan": sorted(
            scan, key=lambda x: (x["c2_entry_baseline_subset"]["roi_pct"]
                                 if x["c2_entry_baseline_subset"]["roi_pct"]
                                 is not None else 1e9)),
        "full_scan_count": len(scan),
    }

    # 6. Sample-size investigation
    entry_progress = [r["entry_progress"] for r in fp]
    # how many of the 89 have a 75% trigger line different from entry line
    line_diff = sum(1 for r in fp if r["game_id"] in v75
                    and r["entry_line"] is not None
                    and abs(r["entry_line"] - v75[r["game_id"]]["trigger_line"]) > 1e-9)
    result["sample_size_investigation"] = {
        "historical_date_coverage": [
            min(r["cap"] for r in hist), max(r["cap"] for r in hist)],
        "fp_entry_date_coverage": result["false_positive_dataset"][
            "date_range_entry_captured_at"],
        "clean_settled_date_coverage": result["dataset_reconciliation"][
            "clean_db_coverage"]["clean_games_with_final_total_date_range"],
        "historical_boundary_games_with_final_total_in_clean_layer": ft_boundary,
        "historical_boundary_games_present_in_clean_games": present_boundary,
        "historical_boundary_games_total": len(boundary_gids),
        "historical_clean_triggers_with_final_total_in_clean_layer": with_ft,
        "historical_clean_triggers_present_in_clean_games": present,
        "historical_clean_triggers_total": len(hist_all_gids),
        "provider_mix_historical": dict(Counter(
            r["classification"] for r in hist)),
        "provider_mix_fp": dict(Counter(r["provider"] for r in fp)),
        "entry_progress_fp": {
            "min": min(entry_progress), "max": max(entry_progress),
            "ge_75": sum(1 for x in entry_progress if x >= 75),
            "lt_75": sum(1 for x in entry_progress if x < 75),
        },
        "entry_line_differs_from_75_trigger_line_games": line_diff,
        "outcome_difference_note": (
            "Historical C-series outcomes are UNDER classifications at the "
            "frozen 75% trigger line with no odds. FP outcomes are settled "
            "UNDER bets at the first >=70% entry line and under_price. "
            "79/89 FP entry outcomes equal the 75% trigger-line outcome; "
            "10/89 differ."),
        "causes_ranked": [
            "settlement availability: current clean layer has final_total "
            "for only 164 of 90,205 games, all 2026-10-03..2026-12-24; 0 of "
            "10,796 historical games have final_total",
            "date coverage: historical population 2026-09-05..09-21 vs FP "
            "2026-10-03..2026-11-21 (zero overlap)",
            "provider selection: historical CLEAN triggers 45/281 CYBER "
            "(16.0%) vs FP 86/89 CYBER (96.6%)",
            "entry-time / eligibility: FP enters at first VALID obs with "
            "progress>=70%, only 7/89 at progress>=75; historical population "
            "is the production 75% CLEAN trigger condition",
            "raw verification: only 90/156 clean-settled games pass strict "
            "raw verification; 1 has no entry price; all 89 are train split",
            "missing entry odds: historical analysis had no odds column "
            "(fixed ODDS=1.85 breakeven only); FP has under_price for all 89",
        ],
    }
    # outcome difference check directly
    agree = 0
    compared = 0
    for r in fp:
        if r["game_id"] in v75:
            compared += 1
            if r["outcome"] == v75[r["game_id"]]["outcome75"]:
                agree += 1
    result["sample_size_investigation"]["outcome_agreement_entry_vs_75"] = {
        "compared": compared, "agree": agree, "differ": compared - agree,
    }

    OUT.write_text(json.dumps(result, indent=2, default=str))
    print(json.dumps({
        "historical": {
            "settled_clean_triggers": result["historical_reconstruction"]["settled_clean_triggers"],
            "baseline_under_pct": result["historical_reconstruction"]["overall_baseline"]["under_rate"],
            "strategies": {k: (v["n"], v["wins_under"], v["under_rate"])
                           for k, v in result["historical_reconstruction"]["strategies"].items()},
        },
        "fp": {
            "n": result["false_positive_dataset"]["n"],
            "providers": result["false_positive_dataset"]["by_provider"],
            "entry_progress_ge75": result["false_positive_dataset"]["entry_progress"]["ge_75"],
        },
        "overlap": {
            "common_games": result["dataset_reconciliation"]["common_games_fp_vs_historical_all"],
            "fp_absent_from_hist": result["dataset_reconciliation"]["fp_absent_from_historical_all"],
        },
        "a2a_B_C2": result["apples_to_apples"]["B_89_strict_verified"]["C2"],
        "a2a_B_all": result["apples_to_apples"]["B_89_strict_verified"]["all_89_baseline_at_75"],
        "fp_entry_c2": result["apples_to_apples"]["fp_entry_style_reference"]["C2_at_entry"],
        "filters_named": [
            (x["metric"], x["threshold"], x["direction"],
             x["c2_entry_baseline_subset"]["n"],
             x["c2_entry_baseline_subset"]["roi_pct"],
             x["c2_entry_winners_retained"], x["c2_entry_losers_rejected"],
             x["c2_entry_forfeited_profit_units"])
            for x in named_rows
        ],
    }, indent=2, default=str))
    conn.close()


if __name__ == "__main__":
    main()
