#!/usr/bin/env python3
"""Peak / running-minimum research pipeline v2 (BLM Continuous Learning Protocol).

Versioned successor to ``scripts/peak_runmin_research.py`` (label ``peak-runmin-v1``).
v1 labels are PRESERVED unchanged; this pipeline adds, on the same market-total-line
series (``live_total_line``):

  * timing targets inherited from v1 (peak_done, runmin_done, peak_band, runmin_band)
  * future peak / running-minimum NUMERICAL value bands (absolute level)
  * future peak / running-minimum MAGNITUDE (signed delta vs the decision line)
  * movement-magnitude bands using the existing PLAN-005 residual/movement edges
  * magnitude regression + residual-based uncertainty intervals
  * a price-aware historical entry-timing evaluation (OVER / UNDER / NO BET)

Read-only against ``blm_metrics_clean.db`` (``mode=ro`` + ``PRAGMA query_only``).
No production logic, betting rules or services are touched.
"""
from __future__ import annotations

import argparse
import bisect
import importlib.util
import json
import math
import random
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# ── load v1 module (preserved, not modified) ──────────────────────────────
_V1_PATH = Path(__file__).resolve().parents[1] / "scripts" / "peak_runmin_research.py"
_spec = importlib.util.spec_from_file_location("peak_runmin_research_v1", _V1_PATH)
v1 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(v1)

FEATURES = v1.FEATURES
CHECKPOINTS = v1.CHECKPOINTS
SPLIT_FRACTIONS = v1.SPLIT_FRACTIONS
DEFAULT_DB = v1.DEFAULT_DB

LABEL_VERSION = "peak-runmin-v2"
MODEL_VERSION = "peak-runmin-logreg-v2"
MOVEMENT_BAND_EDGES = [0.0, 2.5, 5.0, 10.0, 20.0]  # PLAN-005-style line-movement edges
N_VALUE_BINS = 10


# ── pure helpers (importable by tests) ────────────────────────────────────

def movement_band(abs_delta):
    """Map an absolute line-movement magnitude to a 0..4 band using PLAN-005 edges."""
    a = abs(float(abs_delta))
    if a >= MOVEMENT_BAND_EDGES[-1]:
        return len(MOVEMENT_BAND_EDGES) - 1
    for i in range(len(MOVEMENT_BAND_EDGES) - 1):
        if a < MOVEMENT_BAND_EDGES[i + 1]:
            return i
    return len(MOVEMENT_BAND_EDGES) - 2


def quantile_edges(values, n_bins=N_VALUE_BINS):
    """Return (n_bins-1) split thresholds from sorted training values."""
    xs = sorted(float(v) for v in values)
    if not xs:
        return []
    n = len(xs)
    edges = []
    for b in range(1, n_bins):
        idx = int(round(b / n_bins * (n - 1)))
        idx = max(0, min(n - 1, idx))
        edges.append(xs[idx])
    # de-duplicate while keeping order
    out = []
    for e in edges:
        if not out or e > out[-1]:
            out.append(e)
    return out


def value_band(value, edges):
    """Map a numeric value to a 0..(len(edges)) bin using training quantile edges."""
    if value is None or edges is None:
        return None
    v = float(value)
    b = bisect.bisect_right(edges, v)
    if b < 0:
        b = 0
    if b > len(edges):
        b = len(edges)
    return int(b)


def future_peak_delta_of(rows, idx):
    fut = [float(r["live_total_line"]) for r in rows[idx:]]
    cur = float(rows[idx]["live_total_line"])
    return max(fut) - cur, max(fut), min(fut)


def favourable_over(future_peak_delta, future_min_delta):
    # for an OVER entry at the decision line: favourable = line can rise
    return float(future_peak_delta)


def favourable_under(future_peak_delta, future_min_delta):
    # for an UNDER entry: favourable = line can fall
    return float(-future_min_delta)


# ── data loading (read-only) ──────────────────────────────────────────────

def open_readonly(path):
    return v1.open_readonly(path)


def fetch_game_rows(con, gid):
    return [dict(r) for r in con.execute(
        "SELECT p.id, p.progress_pct, p.live_total_line, p.pace_gap, "
        "p.projected_final_total, p.fair_total, p.terminal, p.captured_at, "
        "p.market_status, p.market_age_seconds, o.over_price, o.under_price "
        "FROM clean_projections p LEFT JOIN clean_observations o "
        "ON o.id = p.observation_id WHERE p.source_game_id=? "
        "ORDER BY p.captured_at, p.id", (str(gid),))]


def _ordered_valid_rows(rows):
    return v1._ordered_valid_rows(rows)


def build_examples_for_game(rows, gid, classification, checkpoints=CHECKPOINTS):
    """v2 examples: v1 timing labels + numerical value/magnitude labels."""
    valid = _ordered_valid_rows(rows)
    if len(valid) < 3:
        return []
    peak_val, peak_pct, min_val, min_pct = v1.game_extrema(valid)
    if peak_pct is None or min_pct is None:
        return []
    game_peak_value = float(peak_val)
    game_min_value = float(min_val)

    v1_examples = v1.build_examples_for_game(rows, gid, classification, checkpoints)
    by_cp = {e["checkpoint"]: e for e in v1_examples}

    out = []
    for k, e in by_cp.items():
        # locate decision row index for this checkpoint
        idx = None
        for i, r in enumerate(valid):
            p = r.get("progress_pct")
            if p is not None and float(p) >= k:
                idx = i
                break
        if idx is None:
            continue
        cur_line = float(valid[idx]["live_total_line"])
        fut_lines = [float(r["live_total_line"]) for r in valid[idx:]]
        fpeak = max(fut_lines)
        fmin = min(fut_lines)
        fpeak_delta = fpeak - cur_line
        fmin_delta = fmin - cur_line

        e2 = dict(e)
        e2.update({
            "game_peak_value": game_peak_value,
            "game_min_value": game_min_value,
            "game_peak_timing_band": v1.band_of(peak_pct),
            "game_min_timing_band": v1.band_of(min_pct),
            "future_peak_value": float(fpeak),
            "future_min_value": float(fmin),
            "future_peak_delta": float(fpeak_delta),
            "future_min_delta": float(fmin_delta),
            "market_status": valid[idx].get("market_status"),
            "market_age_seconds": valid[idx].get("market_age_seconds"),
            "over_price": valid[idx].get("over_price"),
            "under_price": valid[idx].get("under_price"),
            "progress_at_checkpoint": float(valid[idx].get("progress_pct")),
            "live_line_at_checkpoint": cur_line,
        })
        # movement magnitude bands (PLAN-005-style) — available without train edges
        e2["future_peak_delta_band"] = movement_band(fpeak_delta)
        e2["future_runmin_delta_band"] = movement_band(-fmin_delta)
        out.append(e2)
    out.sort(key=lambda x: x["checkpoint"])
    return out


def build_dataset(con, limit, seed):
    rng = random.Random(seed)
    meta = {str(r[0]): (r[1], r[2]) for r in con.execute(
        "SELECT source_game_id, classification, first_seen_at FROM clean_games")}
    gids = list(meta.keys())
    rng.shuffle(gids)
    if limit and limit < len(gids):
        gids = gids[:limit]
    examples = []
    games_used = 0
    game_dates = {}
    for i, gid in enumerate(gids):
        rows = fetch_game_rows(con, gid)
        if not rows:
            continue
        classification = meta.get(str(gid), (None, None))[0]
        ex = build_examples_for_game(rows, gid, classification)
        if not ex:
            continue
        examples.extend(ex)
        game_dates[str(gid)] = ex[0]["first_at"] or meta.get(str(gid), (None, None))[1]
        games_used += 1
        if (i + 1) % 500 == 0:
            print(f"  scanned {i + 1}/{len(gids)} games, examples={len(examples)}",
                  file=sys.stderr, flush=True)
    return examples, game_dates, games_used


def chronological_split(game_dates, fractions=SPLIT_FRACTIONS):
    return v1.chronological_split(game_dates, fractions)


def assign_value_bands(examples, edges):
    """Assign absolute value bands in-place using training-derived edges."""
    for e in examples:
        e["game_peak_value_band"] = value_band(e.get("game_peak_value"), edges.get("game_peak_value", []))
        e["game_min_value_band"] = value_band(e.get("game_min_value"), edges.get("game_min_value", []))
        e["future_peak_value_band"] = value_band(e.get("future_peak_value"), edges.get("future_peak_value", []))
        e["future_min_value_band"] = value_band(e.get("future_min_value"), edges.get("future_min_value", []))


# ── models (reuse v1) ─────────────────────────────────────────────────────

def train_binary(X, y, epochs=1200, lr=0.1, l2=1e-3):
    return v1.train_binary(X, y, epochs=epochs, lr=lr, l2=l2)


def train_multiclass(X, y, n_class=10, epochs=800, lr=0.1, l2=1e-3):
    return v1.train_multiclass(X, y, n_class=n_class, epochs=epochs, lr=lr, l2=l2)


def train_regression(X, y, epochs=1500, lr=0.05, l2=1e-3):
    import numpy as np
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=float)
    mean, std = v1._standardise(X)
    Xs = (X - mean) / std
    w = np.zeros(Xs.shape[1])
    b = 0.0
    n = len(y)
    for _ in range(epochs):
        pred = Xs @ w + b
        err = pred - y
        w -= lr * (Xs.T @ err / n + l2 * w)
        b -= lr * float(err.mean())
    return {"features": FEATURES, "mean": mean.tolist(), "std": std.tolist(),
            "weights": w.tolist(), "bias": float(b)}


def pred_binary(model, X):
    return v1.pred_binary(model, X)


def pred_multiclass(model, X):
    return v1.pred_multiclass(model, X)


def pred_regression(model, X):
    import numpy as np
    X = np.asarray(X, dtype=float)
    mean = np.asarray(model["mean"]); std = np.asarray(model["std"])
    w = np.asarray(model["weights"]); b = model["bias"]
    return ((X - mean) / std) @ w + b


# ── metrics (reuse v1) ────────────────────────────────────────────────────

def binary_metrics(y, p):
    return v1.binary_metrics(y, p)


def multiclass_metrics(y, P):
    return v1.multiclass_metrics(y, P)


def regression_metrics(y, pred):
    import numpy as np
    y = np.asarray(y, dtype=float)
    pred = np.asarray(pred, dtype=float)
    n = len(y)
    if n == 0:
        return {"n": 0}
    err = pred - y
    mae = float(np.mean(np.abs(err)))
    rmse = float(np.sqrt(np.mean(err ** 2)))
    bias = float(np.mean(err))
    # pearson correlation
    if y.std() == 0 or pred.std() == 0:
        corr = None
    else:
        corr = float(np.corrcoef(y, pred)[0, 1])
    return {"n": n, "mae": round(mae, 4), "rmse": round(rmse, 4),
            "bias": round(bias, 4), "corr": None if corr is None else round(corr, 4)}


def calibration_table(y, p, bins=10):
    return v1.calibration_table(y, p, bins)


# ── entry research ────────────────────────────────────────────────────────

def load_finals_map():
    """Load eu-swarm finals cache if present (read-only). Returns dict gid->final_total."""
    out = {}
    for p in ("analysis/zscore_finals_window_2026-12-08.json",):
        fp = Path(p)
        if not fp.exists():
            fp = Path("/home/ubuntu/BLM") / p
        if fp.exists():
            try:
                d = json.loads(fp.read_text())
                for gid, v in d.get("finals", {}).items():
                    if isinstance(v, dict) and "final_total" in v:
                        out[str(gid)] = v["final_total"]
            except Exception:
                pass
    return out


def entry_research(examples, finals_map):
    """Price-aware historical entry evaluation on eligible rows."""
    # eligible: has both prices, LIVE-ish, fresh
    eligible = []
    for e in examples:
        if e.get("over_price") is None or e.get("under_price") is None:
            continue
        eligible.append(e)

    def feasible(e, age_limit):
        ms = e.get("market_status")
        age = e.get("market_age_seconds")
        if ms is not None and str(ms).upper() not in ("LIVE", "VALID"):
            # keep permissive: count as feasible only if LIVE
            if str(ms).upper() != "LIVE":
                return False
        if age is None:
            return True
        try:
            return float(age) <= age_limit
        except Exception:
            return True

    feas30 = [e for e in eligible if feasible(e, 30)]
    feas60 = [e for e in eligible if feasible(e, 60)]

    # ranking helpers
    def top_fraction(rows, key, frac=0.20):
        if not rows:
            return [], []
        ordered = sorted(rows, key=key, reverse=True)
        k = max(1, int(len(ordered) * frac))
        return ordered[:k], ordered[k:]

    # OVER candidates by predicted future peak delta
    # We don't have predictions here; use actual future_peak_delta as an oracle
    # upper bound and predicted via a simple progress baseline for comparison.
    # The report uses model predictions computed in main() and passed in via
    # example["pred_future_peak_delta"] / ["pred_future_min_delta"].
    over_cand, over_rest = top_fraction(feas30, lambda e: e.get("pred_future_peak_delta", e.get("future_peak_delta", 0.0)))
    under_cand, under_rest = top_fraction(feas30, lambda e: e.get("pred_future_runmin_magnitude", -e.get("future_min_delta", 0.0)))

    def over_stats(rows):
        if not rows:
            return {"n": 0}
        fav = [e.get("future_peak_delta", 0.0) for e in rows]
        adv = [e.get("future_min_delta", 0.0) for e in rows]  # negative; adverse magnitude = -min
        adv_mag = [-x for x in adv]
        wins = []
        for e in rows:
            ft = finals_map.get(str(e["game_id"]))
            if ft is not None:
                wins.append(1 if ft > e.get("live_line_at_checkpoint", 0) else 0)
        return {
            "n": len(rows),
            "mean_favourable_movement": round(sum(fav) / len(fav), 3),
            "mean_adverse_movement": round(sum(adv_mag) / len(adv_mag), 3),
            "frac_favourable_ge_5": round(sum(1 for v in fav if v >= 5) / len(fav), 3),
            "frac_favourable_gt_adverse": round(sum(1 for f, a in zip(fav, adv_mag) if f > a) / len(fav), 3),
            "settlement_n": len(wins),
            "settlement_win_rate": (round(sum(wins) / len(wins), 3) if wins else None),
            "mean_over_price": round(sum(e.get("over_price", 0) for e in rows) / len(rows), 3),
            "mean_under_price": round(sum(e.get("under_price", 0) for e in rows) / len(rows), 3),
        }

    def under_stats(rows):
        if not rows:
            return {"n": 0}
        fav = [-e.get("future_min_delta", 0.0) for e in rows]  # how far line falls
        adv = [e.get("future_peak_delta", 0.0) for e in rows]
        wins = []
        for e in rows:
            ft = finals_map.get(str(e["game_id"]))
            if ft is not None:
                wins.append(1 if ft < e.get("live_line_at_checkpoint", 0) else 0)
        return {
            "n": len(rows),
            "mean_favourable_movement": round(sum(fav) / len(fav), 3),
            "mean_adverse_movement": round(sum(adv) / len(adv), 3),
            "frac_favourable_ge_5": round(sum(1 for v in fav if v >= 5) / len(fav), 3),
            "frac_favourable_gt_adverse": round(sum(1 for f, a in zip(fav, adv) if f > a) / len(fav), 3),
            "settlement_n": len(wins),
            "settlement_win_rate": (round(sum(wins) / len(wins), 3) if wins else None),
            "mean_over_price": round(sum(e.get("over_price", 0) for e in rows) / len(rows), 3),
            "mean_under_price": round(sum(e.get("under_price", 0) for e in rows) / len(rows), 3),
        }

    def nobet_stats(rows):
        if not rows:
            return {"n": 0}
        fav_o = [e.get("future_peak_delta", 0.0) for e in rows]
        fav_u = [-e.get("future_min_delta", 0.0) for e in rows]
        return {
            "n": len(rows),
            "mean_peak_movement": round(sum(fav_o) / len(fav_o), 3),
            "mean_min_movement": round(sum(fav_u) / len(fav_u), 3),
        }

    # price-implied break-even for candidate rows
    def price_edge(rows, side):
        if not rows:
            return None
        if side == "OVER":
            be = [1.0 / max(e.get("over_price", 1.0), 1.0001) for e in rows]
        else:
            be = [1.0 / max(e.get("under_price", 1.0), 1.0001) for e in rows]
        return round(sum(be) / len(be), 4)

    result = {
        "eligible_rows": len(eligible),
        "feasible_30s": len(feas30),
        "feasible_60s": len(feas60),
        "feasibility_30s_frac": round(len(feas30) / max(1, len(eligible)), 4),
        "feasibility_60s_frac": round(len(feas60) / max(1, len(eligible)), 4),
        "OVER": {
            "candidates_n": len(over_cand),
            "stats": over_stats(over_cand),
            "non_candidates_stats": nobet_stats(over_rest[:len(over_cand)] if over_rest else []),
            "price_implied_be": price_edge(over_cand, "OVER"),
        },
        "UNDER": {
            "candidates_n": len(under_cand),
            "stats": under_stats(under_cand),
            "non_candidates_stats": nobet_stats(under_rest[:len(under_cand)] if under_rest else []),
            "price_implied_be": price_edge(under_cand, "UNDER"),
        },
        "NO_BET_rows": len(feas30) - len(over_cand) - len(under_cand),
    }
    return result


# ── report writer ─────────────────────────────────────────────────────────

def write_report(path, r):
    lines = []
    lines.append("# Peak & Running-Minimum Research — v2 (UNREVIEWED — NOT APPROVED)")
    lines.append("")
    lines.append(f"- Generated: {r['generated_at']}")
    lines.append(f"- Git base SHA: `{r['git_sha']}`")
    lines.append(f"- Label version: `{r['label_version']}` (v1 preserved separately)")
    lines.append(f"- Model version: `{r['model_version']}`")
    lines.append("- QA state: **AWAITING_QA** (independent DeepSeek review unavailable)")
    lines.append("- Production status: research only — NOT promoted, NOT wired into decision logic")
    lines.append("")
    lines.append("## H0 — Data inventory")
    lines.append(f"- clean_games: {r['inventory']['clean_games']}")
    lines.append(f"- games with final_total: {r['inventory']['games_with_final_total']}")
    lines.append(f"- classifications: {r['inventory']['games_by_classification']}")
    lines.append(f"- deterministic sample: {r['games_used']} games (limit={r['limit']}, seed={r['seed']})")
    lines.append(f"- examples (decision checkpoints): {r['examples']}")
    lines.append("")
    lines.append("## H3 — Versioned label definitions (v2)")
    lines.append("- Target series: market total line (`live_total_line`), not score, not projected total (same as v1).")
    lines.append("- Inherited from v1 (unchanged): `peak_done`/`runmin_done` (binary, no future row strictly extends the running extremum; ties count as done); `peak_band`/`runmin_band` (progress decile 0..9 of the game-wide extremum).")
    lines.append("- NEW `game_peak_value` / `game_min_value`: game-wide max/min `live_total_line` (absolute level).")
    lines.append("- NEW `game_peak_value_band` / `game_min_value_band`: decile band of the game-wide extremum level, edges from the training split only.")
    lines.append("- NEW `future_peak_value` / `future_min_value`: max/min `live_total_line` from the decision row to end of game (inclusive).")
    lines.append("- NEW `future_peak_value_band` / `future_min_value_band`: decile band of the forward extremum level, edges from the training split only.")
    lines.append("- NEW `future_peak_delta` / `future_min_delta`: signed movement from the decision line to the forward extremum (>=0 for peak, <=0 for min).")
    lines.append("- NEW `future_peak_delta_band` / `future_runmin_delta_band`: 5-class movement-magnitude band using PLAN-005-style edges [0,2.5,5,10,20,+inf] on the absolute movement.")
    lines.append("- Magnitude regression targets: `future_peak_delta` and `future_min_delta` (signed).")
    lines.append("- Uncertainty: residual quantiles from the training split; test interval coverage reported.")
    lines.append("- Decision checkpoints: first valid row at/after progress decile 10..90. Features use only rows up to that row.")
    lines.append("- Terminal rows excluded; rows with NULL `live_total_line` excluded.")
    lines.append("")
    lines.append("## Value-band edges (from training split, deciles)")
    for name, edges in r.get("value_band_edges", {}).items():
        lines.append(f"- `{name}`: {[round(e, 2) for e in edges]}")
    lines.append("")
    lines.append("## H6 — Chronological game-level split")
    lines.append(f"- games: train={r['split_games']['train']}, val={r['split_games']['val']}, test={r['split_games']['test']}")
    lines.append(f"- rows: {r['split_rows']}")
    lines.append("")
    lines.append("## H2/H5 — Results")
    lines.append("")
    # classification results
    for target in ("game_peak_value_band", "game_min_value_band",
                   "future_peak_value_band", "future_min_value_band",
                   "future_peak_delta_band", "future_runmin_delta_band"):
        if target not in r:
            continue
        res = r[target]
        ncls = res.get("n_classes", 10)
        lines.append(f"### `{target}` ({ncls}-class)")
        lines.append("")
        lines.append("| set / model | n | acc | within-1 band | macro F1 | log loss |")
        lines.append("|---|---:|---:|---:|---:|---:|")
        for label, m in [("train (model)", res["train"]), ("test (model)", res["test"]),
                        ("test baseline majority", res["baseline_majority_test"]),
                        ("test baseline progress-only", res["baseline_progress_only_test"])]:
            lines.append(f"| {label} | {m['n']} | {m['accuracy']} | {m['within_1_band']} | {m['macro_f1']} | {m['log_loss']} |")
        lines.append("")
        lines.append("Per-competition (test):")
        lines.append("")
        lines.append("| competition | n | acc | within-1 | macro F1 | log loss |")
        lines.append("|---|---:|---:|---:|---:|---:|")
        for comp, m in res["by_competition_test"].items():
            lines.append(f"| {comp} | {m['n']} | {m['accuracy']} | {m['within_1_band']} | {m['macro_f1']} | {m['log_loss']} |")
        lines.append("")
    # regression results
    for target in ("future_peak_delta", "future_min_delta"):
        if target not in r:
            continue
        res = r[target]
        lines.append(f"### `{target}` (regression)")
        lines.append("")
        lines.append("| set | n | MAE | RMSE | bias | corr |")
        lines.append("|---|---:|---:|---:|---:|---:|")
        for label in ("train", "test"):
            m = res[label]
            lines.append(f"| {label} | {m['n']} | {m['mae']} | {m['rmse']} | {m['bias']} | {m['corr']} |")
        lines.append("")
        lines.append(f"- Test residual quantiles (train fit): {res.get('interval_quantiles')}")
        lines.append(f"- Test 80% interval coverage: {res.get('coverage_80')}")
        lines.append(f"- Test 90% interval coverage: {res.get('coverage_90')}")
        lines.append("")
    # entry research
    er = r.get("entry_research", {})
    lines.append("## Entry research (price-aware, historical)")
    lines.append("")
    lines.append(f"- Eligible rows (both prices present): {er.get('eligible_rows')}")
    lines.append(f"- Feasible @<=30s: {er.get('feasible_30s')} ({er.get('feasibility_30s_frac')})")
    lines.append(f"- Feasible @<=60s: {er.get('feasible_60s')} ({er.get('feasibility_60s_frac')})")
    lines.append("")
    for side in ("OVER", "UNDER"):
        s = er.get(side, {})
        st = s.get("stats", {})
        lines.append(f"### {side} candidates (top 20% by predicted magnitude)")
        lines.append("")
        lines.append(f"- candidates: {s.get('candidates_n')}; price-implied break-even: {s.get('price_implied_be')}")
        lines.append(f"- stats: {st}")
        lines.append(f"- non-candidates: {s.get('non_candidates_stats')}")
        lines.append("")
    lines.append(f"- NO BET rows: {er.get('NO_BET_rows')}")
    lines.append("")
    lines.append("## Interpretation and limitations")
    lines.append("- v1 labels/timing models are preserved separately (`peak-runmin-v1`); this v2 adds numerical value/magnitude targets.")
    lines.append("- Bounded deterministic sample (limit=12000, seed 42); full-population rerun required.")
    lines.append("- Settlement coverage is sparse (`final_total`/`final_settled_total` populated for very few games); settlement metrics are reported only on the overlapping subset and must not be overstated.")
    lines.append("- Band models and regression are research-only; no EV/profitability claim without calibrated probabilities and reliable prices.")
    lines.append("- No independent QA (DeepSeek unavailable) -> AWAITING_QA.")
    lines.append("- Not wired into decision logic and not promoted.")
    lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines))


def _git_sha():
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True,
                                     stderr=subprocess.DEVNULL).strip()
    except Exception:
        return "unknown"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--limit", type=int, default=4000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out-dir", default="ml/models/peak_runmin_v2")
    ap.add_argument("--report", default="docs/analysis/PEAK_RUNMIN_RESEARCH_V2_2026-12-18.md")
    args = ap.parse_args(argv)

    import numpy as np
    t0 = time.time()
    con = open_readonly(args.db)
    inv = v1.inventory(con)
    print("inventory:", json.dumps(inv), file=sys.stderr)
    examples, game_dates, games_used = build_dataset(con, args.limit, args.seed)
    con.close()
    print(f"built {len(examples)} examples from {games_used} games in {time.time()-t0:.1f}s",
          file=sys.stderr)
    if not examples:
        print("NO EXAMPLES — abort", file=sys.stderr)
        return 2

    train_g, val_g, test_g = chronological_split(game_dates)
    sets = {"train": [], "val": [], "test": []}
    for e in examples:
        g = e["game_id"]
        if g in train_g:
            sets["train"].append(e)
        elif g in val_g:
            sets["val"].append(e)
        elif g in test_g:
            sets["test"].append(e)
    print("split games", len(train_g), len(val_g), len(test_g),
          "rows", {k: len(v) for k, v in sets.items()}, file=sys.stderr)

    # ── value-band edges from training split only ──
    edges = {}
    for name, key in (("game_peak_value", "game_peak_value"),
                      ("game_min_value", "game_min_value"),
                      ("future_peak_value", "future_peak_value"),
                      ("future_min_value", "future_min_value")):
        edges[name] = quantile_edges([e[key] for e in sets["train"]])
    for s in sets.values():
        assign_value_bands(s, edges)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    def XY(split, target):
        X = [e["features"] for e in sets[split]]
        y = [e[target] for e in sets[split]]
        return np.array(X, float), np.array(y)

    results = {"label_version": LABEL_VERSION, "model_version": MODEL_VERSION,
               "seed": args.seed, "limit": args.limit, "games_used": games_used,
               "examples": len(examples),
               "split_games": {"train": len(train_g), "val": len(val_g), "test": len(test_g)},
               "split_rows": {k: len(v) for k, v in sets.items()},
               "features": FEATURES, "inventory": inv,
               "generated_at": datetime.now(timezone.utc).isoformat(),
               "git_sha": _git_sha(),
               "value_band_edges": edges,
               "competitions_test": {}}

    # ── classification: absolute value bands (10-class) ──
    for target in ("game_peak_value_band", "game_min_value_band",
                   "future_peak_value_band", "future_min_value_band"):
        Xtr, ytr = XY("train", target)
        Xte, yte = XY("test", target)
        ytr_i = np.asarray(ytr, dtype=int)
        yte_i = np.asarray(yte, dtype=int)
        model = train_multiclass(Xtr, ytr_i, n_class=N_VALUE_BINS)
        P_tr = pred_multiclass(model, Xtr)
        P_te = pred_multiclass(model, Xte)
        vals, counts = np.unique(ytr_i, return_counts=True)
        maj = int(vals[counts.argmax()])
        P_maj = np.tile(np.eye(N_VALUE_BINS)[maj], (len(yte_i), 1))
        prog_model = train_multiclass(Xtr[:, [0]], ytr_i, n_class=N_VALUE_BINS)
        P_prog = pred_multiclass(prog_model, Xte[:, [0]])
        res = {
            "n_classes": N_VALUE_BINS,
            "train": multiclass_metrics(ytr_i, P_tr),
            "test": multiclass_metrics(yte_i, P_te),
            "baseline_majority_test": multiclass_metrics(yte_i, P_maj),
            "baseline_progress_only_test": multiclass_metrics(yte_i, P_prog),
            "by_competition_test": {},
        }
        for comp in sorted(set(e["classification"] for e in sets["test"])):
            idx = [i for i, e in enumerate(sets["test"]) if e["classification"] == comp]
            if not idx:
                continue
            res["by_competition_test"][comp] = multiclass_metrics(
                np.array([sets["test"][i][target] for i in idx], dtype=int),
                P_te[idx])
        model_out = dict(model)
        model_out.update({"model_version": MODEL_VERSION, "target": target,
                          "label_version": LABEL_VERSION,
                          "trained_on_games": len(train_g), "features": FEATURES,
                          "value_band_edges": edges})
        (out_dir / f"{target}.json").write_text(json.dumps(model_out, indent=2))
        results[target] = res
        print(target, "test:", res["test"], file=sys.stderr)

    # ── classification: movement magnitude bands (5-class) ──
    for target in ("future_peak_delta_band", "future_runmin_delta_band"):
        ncls = len(MOVEMENT_BAND_EDGES)  # 5 bands: 0..4
        Xtr, ytr = XY("train", target)
        Xte, yte = XY("test", target)
        ytr_i = np.asarray(ytr, dtype=int)
        yte_i = np.asarray(yte, dtype=int)
        model = train_multiclass(Xtr, ytr_i, n_class=ncls)
        P_tr = pred_multiclass(model, Xtr)
        P_te = pred_multiclass(model, Xte)
        vals, counts = np.unique(ytr_i, return_counts=True)
        maj = int(vals[counts.argmax()])
        P_maj = np.tile(np.eye(ncls)[maj], (len(yte_i), 1))
        prog_model = train_multiclass(Xtr[:, [0]], ytr_i, n_class=ncls)
        P_prog = pred_multiclass(prog_model, Xte[:, [0]])
        res = {
            "n_classes": ncls,
            "train": multiclass_metrics(ytr_i, P_tr),
            "test": multiclass_metrics(yte_i, P_te),
            "baseline_majority_test": multiclass_metrics(yte_i, P_maj),
            "baseline_progress_only_test": multiclass_metrics(yte_i, P_prog),
            "by_competition_test": {},
        }
        for comp in sorted(set(e["classification"] for e in sets["test"])):
            idx = [i for i, e in enumerate(sets["test"]) if e["classification"] == comp]
            if not idx:
                continue
            res["by_competition_test"][comp] = multiclass_metrics(
                np.array([sets["test"][i][target] for i in idx], dtype=int),
                P_te[idx])
        model_out = dict(model)
        model_out.update({"model_version": MODEL_VERSION, "target": target,
                          "label_version": LABEL_VERSION,
                          "trained_on_games": len(train_g), "features": FEATURES})
        (out_dir / f"{target}.json").write_text(json.dumps(model_out, indent=2))
        results[target] = res
        print(target, "test:", res["test"], file=sys.stderr)

    # ── regression: magnitude with uncertainty ──
    for target, sign in (("future_peak_delta", 1.0), ("future_min_delta", 1.0)):
        ytr = np.array([e[target] for e in sets["train"]], dtype=float)
        yte = np.array([e[target] for e in sets["test"]], dtype=float)
        Xtr, _ = XY("train", target)
        Xte, _ = XY("test", target)
        model = train_regression(Xtr, ytr)
        ptr = pred_regression(model, Xtr)
        pte = pred_regression(model, Xte)
        # residual quantiles from train
        resid_tr = ytr - ptr
        q10 = float(np.quantile(resid_tr, 0.10))
        q90 = float(np.quantile(resid_tr, 0.90))
        q05 = float(np.quantile(resid_tr, 0.05))
        q95 = float(np.quantile(resid_tr, 0.95))
        cov80 = float(np.mean((yte >= pte + q10) & (yte <= pte + q90)))
        cov90 = float(np.mean((yte >= pte + q05) & (yte <= pte + q95)))
        res = {
            "train": regression_metrics(ytr, ptr),
            "test": regression_metrics(yte, pte),
            "interval_quantiles": {"q10": round(q10, 3), "q90": round(q90, 3),
                                   "q05": round(q05, 3), "q95": round(q95, 3)},
            "coverage_80": round(cov80, 4),
            "coverage_90": round(cov90, 4),
        }
        model_out = dict(model)
        model_out.update({"model_version": MODEL_VERSION, "target": target,
                          "label_version": LABEL_VERSION,
                          "trained_on_games": len(train_g), "features": FEATURES,
                          "interval_quantiles": res["interval_quantiles"]})
        (out_dir / f"{target}.json").write_text(json.dumps(model_out, indent=2))
        results[target] = res
        print(target, "test:", res["test"], "cov80", res["coverage_80"], file=sys.stderr)

        # attach predictions to test examples for entry research
        if target == "future_peak_delta":
            for i, e in enumerate(sets["test"]):
                e["pred_future_peak_delta"] = float(pte[i])
        if target == "future_min_delta":
            for i, e in enumerate(sets["test"]):
                e["pred_future_min_delta"] = float(pte[i])
                e["pred_future_runmin_magnitude"] = float(-pte[i])

    # ── entry research ──
    finals_map = load_finals_map()
    er = entry_research(sets["test"], finals_map)
    results["entry_research"] = er
    print("entry research:", json.dumps(er), file=sys.stderr)

    results["test_by_competition"] = {}
    for comp in sorted(set(e["classification"] for e in sets["test"])):
        results["test_by_competition"][comp] = sum(
            1 for e in sets["test"] if e["classification"] == comp)

    (out_dir / "metadata.json").write_text(json.dumps(results, indent=2, default=str))

    # model card
    card = f"""# Model Card — Peak / Running-Minimum v2

**State:** EXPERIMENTAL — UNREVIEWED — NOT APPROVED (AWAITING_QA)
**Version:** `{MODEL_VERSION}`
**Label version:** `{LABEL_VERSION}` (v1 preserved separately)
**Report:** `{args.report}`
**Pipeline:** `scripts/peak_runmin_research_v2.py`

## Targets (market total line `live_total_line`)
Inherited from v1: `peak_done`/`runmin_done`, `peak_band`/`runmin_band`.
New: `game_peak_value_band`, `game_min_value_band`, `future_peak_value_band`,
`future_min_value_band` (10-class absolute level deciles), `future_peak_delta_band`,
`future_runmin_delta_band` (5-class movement magnitude), plus regression
`future_peak_delta`, `future_min_delta` with residual uncertainty intervals.

## Inputs (causal only)
Same 10 features as v1. Prices are used in entry research, not as model features.

## Evaluation
See the report for held-out test metrics, per-competition tables, calibration,
regression uncertainty coverage and entry research.

## Limitations
- Bounded deterministic sample (limit={args.limit}, seed {args.seed}); full-population rerun required.
- Settlement coverage sparse; settlement metrics reported only on overlapping subset.
- No independent QA -> AWAITING_QA. Not promoted.
"""
    (out_dir / "MODEL_CARD.md").write_text(card)

    write_report(Path(args.report), results)
    print("wrote models to", out_dir, "and report to", args.report, file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
