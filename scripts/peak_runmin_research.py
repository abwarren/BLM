#!/usr/bin/env python3
"""Peak / running-minimum band research pipeline (BLM Continuous Learning Protocol).

Read-only against ``blm_metrics_clean.db`` (``mode=ro`` + ``PRAGMA query_only``).
Produces a versioned event-time replay dataset, retrospective peak / running-min
labels, simple baselines, chronological game-level evaluation and v1 model
artefacts.  It does NOT touch production decision logic or deploy anything.

Target series: the market total line (``live_total_line``).  This is NOT the
accumulated game score and NOT the projected final total.

Label version: ``peak-runmin-v1``
  * peak / running-min of the market total line over the whole game
    (ties keep the EARLIEST row).
  * ``peak_band`` / ``runmin_band``: progress decile (0..9) of the game-wide
    extremum, floor(progress_pct / 10), clamped to 0..9.
  * ``peak_done`` / ``runmin_done`` at decision row i: 1 iff no later row
    makes a new extremum (strictly higher / strictly lower) than the running
    extremum up to row i.  Ties count as done (earlier extremum retained).
  * Decision checkpoints: first valid row at/after progress decile k in
    10,20,...,90.  Features use ONLY rows up to and including that row.

Evaluation: chronological game-level split (70% train / 15% val / 15% test by
each game's first timestamp), per-competition (classification) breakdown.
Models are simple standardised logistic regressions in the existing JSON
format, saved under a versioned directory so prior artefacts are preserved.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

FEATURES = [
    "progress_pct", "live_total_line", "olv", "running_max", "running_min",
    "pace_gap", "projected_final_total", "fair_total",
    "peak_minus_olv", "live_minus_olv",
]
CHECKPOINTS = list(range(10, 100, 10))
LABEL_VERSION = "peak-runmin-v1"
MODEL_VERSION = "peak-runmin-logreg-v1"
SPLIT_FRACTIONS = (0.70, 0.15, 0.15)
DEFAULT_DB = "/home/ubuntu/BLM/blm_metrics_clean.db"


# ── label / feature construction (pure, importable by tests) ──────────────

def band_of(progress_pct):
    """Progress decile 0..9 for a checkpoint progress percentage."""
    if progress_pct is None:
        return None
    b = int(float(progress_pct) // 10)
    return max(0, min(9, b))


def game_extrema(rows):
    """Return (peak_val, peak_pct, min_val, min_pct) over ascending rows.

    Ties keep the earliest row (strict greater / strict lower updates only).
    """
    peak_val = min_val = None
    peak_pct = min_pct = None
    for r in rows:
        v = float(r["live_total_line"])
        p = r.get("progress_pct")
        if peak_val is None or v > peak_val + 1e-9:
            peak_val = v
            peak_pct = p
        if min_val is None or v < min_val - 1e-9:
            min_val = v
            min_pct = p
    return peak_val, peak_pct, min_val, min_pct


def _ordered_valid_rows(rows):
    out = [r for r in rows
           if not r.get("terminal") and r.get("live_total_line") is not None]
    out.sort(key=lambda r: (r.get("captured_at") or "", r.get("id") or 0))
    return out


def feature_vector(prefix_rows, current_row):
    """Causal feature vector from rows up to and including ``current_row``."""
    lines = [float(r["live_total_line"]) for r in prefix_rows]
    olv = lines[0]
    rmax = max(lines)
    rmin = min(lines)
    v = float(current_row["live_total_line"])
    pace = current_row.get("pace_gap")
    proj = current_row.get("projected_final_total")
    fair = current_row.get("fair_total")
    prog = current_row.get("progress_pct")
    return [
        float(prog) if prog is not None else 0.0,
        v,
        olv,
        rmax,
        rmin,
        float(pace) if pace is not None else 0.0,
        float(proj) if proj is not None else 0.0,
        float(fair) if fair is not None else 0.0,
        rmax - olv,
        v - olv,
    ]


def build_examples_for_game(rows, gid, classification,
                            checkpoints=CHECKPOINTS):
    """Build causal examples with retrospective labels for one game."""
    rows = _ordered_valid_rows(rows)
    if len(rows) < 3:
        return []
    peak_val, peak_pct, min_val, min_pct = game_extrema(rows)
    if peak_pct is None or min_pct is None:
        return []
    peak_band = band_of(peak_pct)
    runmin_band = band_of(min_pct)
    examples = []
    used = set()
    for k in checkpoints:
        idx = None
        for i, r in enumerate(rows):
            p = r.get("progress_pct")
            if p is not None and float(p) >= k:
                idx = i
                break
        if idx is None or idx in used:
            continue
        used.add(idx)
        prefix = rows[:idx + 1]
        cur = rows[idx]
        feats = feature_vector(prefix, cur)
        running_max = feats[3]
        running_min = feats[4]
        future = [float(r["live_total_line"]) for r in rows[idx + 1:]]
        # done = no future row strictly extends the running extremum
        peak_done = 1 if (not future or max(future) <= running_max + 1e-9) else 0
        runmin_done = 1 if (not future or min(future) >= running_min - 1e-9) else 0
        examples.append({
            "game_id": str(gid),
            "classification": classification,
            "captured_at": cur.get("captured_at"),
            "first_at": rows[0].get("captured_at"),
            "checkpoint": k,
            "features": feats,
            "peak_band": peak_band,
            "runmin_band": runmin_band,
            "peak_done": peak_done,
            "runmin_done": runmin_done,
        })
    return examples


def chronological_split(game_dates, fractions=SPLIT_FRACTIONS):
    """Split unique game ids by their first timestamp (no game in 2 splits)."""
    ordered = sorted(game_dates.items(), key=lambda kv: (kv[1] or "", kv[0]))
    n = len(ordered)
    n_train = int(n * fractions[0])
    n_val = int(n * fractions[1])
    train = {g for g, _ in ordered[:n_train]}
    val = {g for g, _ in ordered[n_train:n_train + n_val]}
    test = {g for g, _ in ordered[n_train + n_val:]}
    return train, val, test


# ── models (numpy, same JSON schema as existing peak models) ──────────────

def _standardise(Xtr):
    import numpy as np
    mean = Xtr.mean(axis=0)
    std = Xtr.std(axis=0)
    std[std == 0] = 1.0
    return mean, std


def train_binary(X, y, epochs=1200, lr=0.1, l2=1e-3):
    import numpy as np
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=float)
    mean, std = _standardise(X)
    Xs = (X - mean) / std
    w = np.zeros(Xs.shape[1])
    b = 0.0
    n = len(y)
    for _ in range(epochs):
        z = np.clip(Xs @ w + b, -30, 30)
        p = 1.0 / (1.0 + np.exp(-z))
        d = p - y
        w -= lr * (Xs.T @ d / n + l2 * w)
        b -= lr * float(d.mean())
    return {"features": FEATURES, "mean": mean.tolist(), "std": std.tolist(),
            "weights": w.tolist(), "bias": float(b), "threshold": 0.5}


def train_multiclass(X, y, n_class=10, epochs=800, lr=0.1, l2=1e-3):
    import numpy as np
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=int)
    mean, std = _standardise(X)
    Xs = (X - mean) / std
    n, d = Xs.shape
    W = np.zeros((n_class, d))
    b = np.zeros(n_class)
    Yoh = np.zeros((n, n_class))
    Yoh[np.arange(n), y] = 1.0
    for _ in range(epochs):
        Z = Xs @ W.T + b
        Z = Z - np.max(Z, axis=1, keepdims=True)
        P = np.exp(Z)
        P = P / P.sum(axis=1, keepdims=True)
        dZ = (P - Yoh) / n
        W -= lr * (dZ.T @ Xs + l2 * W)
        b -= lr * dZ.sum(axis=0)
    return {"features": FEATURES, "mean": mean.tolist(), "std": std.tolist(),
            "weights": W.tolist(), "bias": b.tolist(), "classes": list(range(n_class))}


def pred_binary(model, X):
    import numpy as np
    X = np.asarray(X, dtype=float)
    mean = np.asarray(model["mean"]); std = np.asarray(model["std"])
    w = np.asarray(model["weights"]); b = model["bias"]
    z = np.clip(((X - mean) / std) @ w + b, -30, 30)
    return 1.0 / (1.0 + np.exp(-z))


def pred_multiclass(model, X):
    import numpy as np
    X = np.asarray(X, dtype=float)
    mean = np.asarray(model["mean"]); std = np.asarray(model["std"])
    W = np.asarray(model["weights"]); b = np.asarray(model["bias"])
    Z = ((X - mean) / std) @ W.T + b
    Z = Z - np.max(Z, axis=1, keepdims=True)
    P = np.exp(Z)
    return P / P.sum(axis=1, keepdims=True)


# ── metrics ───────────────────────────────────────────────────────────────

def sigmoid(z):
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))


def binary_metrics(y, p):
    n = len(y)
    if n == 0:
        return {"n": 0}
    pos = sum(1 for v in y if v == 1)
    pred = [1 if pi >= 0.5 else 0 for pi in p]
    acc = sum(1 for a, b in zip(pred, y) if a == b) / n
    brier = sum((pi - yi) ** 2 for pi, yi in zip(p, y)) / n
    eps = 1e-12
    ll = -sum(yi * math.log(max(pi, eps)) + (1 - yi) * math.log(max(1 - pi, eps))
              for pi, yi in zip(p, y)) / n
    # AUC via pairwise rank (sample-safe: full pairwise when n small, else rank)
    auc = _auc(y, p)
    return {"n": n, "positive_rate": round(pos / n, 4),
            "accuracy": round(acc, 4), "auc": None if auc is None else round(auc, 4),
            "brier": round(float(brier), 4),
            "log_loss": round(float(ll), 4)}


def _auc(y, p):
    pairs = sorted(zip(p, y), key=lambda t: t[0])
    n = len(pairs)
    n_pos = sum(1 for _, yi in pairs if yi == 1)
    n_neg = n - n_pos
    if n_pos == 0 or n_neg == 0:
        return None
    # rank-sum with tie handling
    rank_sum = 0.0
    i = 0
    while i < n:
        j = i
        while j < n and pairs[j][0] == pairs[i][0]:
            j += 1
        avg_rank = (i + 1 + j) / 2.0
        rank_sum += avg_rank * sum(1 for k in range(i, j) if pairs[k][1] == 1)
        i = j
    return (rank_sum - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg)


def multiclass_metrics(y, P):
    import numpy as np
    y = np.asarray(y, dtype=int)
    P = np.asarray(P, dtype=float)
    n = len(y)
    if n == 0:
        return {"n": 0}
    pred = P.argmax(axis=1)
    acc = float((pred == y).mean())
    within1 = float((abs(pred - y) <= 1).mean())
    eps = 1e-12
    ll = float(-np.mean(np.log(np.clip(P[np.arange(n), y], eps, 1.0))))
    labels = sorted(set(int(v) for v in y))
    f1s = []
    for c in range(P.shape[1]):
        tp = int(((pred == c) & (y == c)).sum())
        fp = int(((pred == c) & (y != c)).sum())
        fn = int(((pred != c) & (y == c)).sum())
        if tp == 0 and fp == 0 and fn == 0:
            continue
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1s.append(2 * prec * rec / (prec + rec) if (prec + rec) else 0.0)
    return {"n": n, "accuracy": round(acc, 4),
            "within_1_band": round(within1, 4),
            "macro_f1": round(sum(f1s) / len(f1s), 4) if f1s else 0.0,
            "log_loss": round(ll, 4)}


def calibration_table(y, p, bins=10):
    rows = []
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        idx = [i for i, pi in enumerate(p)
               if (lo <= pi < hi) or (b == bins - 1 and pi >= hi)]
        if not idx:
            continue
        mean_p = sum(p[i] for i in idx) / len(idx)
        mean_y = sum(y[i] for i in idx) / len(idx)
        rows.append({"bin": f"{lo:.1f}-{hi:.1f}", "n": len(idx),
                     "pred": round(mean_p, 3), "obs": round(mean_y, 3)})
    return rows


# ── data loading ──────────────────────────────────────────────────────────

def open_readonly(path):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.execute("PRAGMA query_only=1")
    con.row_factory = sqlite3.Row
    return con


def inventory(con):
    g = con.execute(
        "SELECT COUNT(*), SUM(CASE WHEN final_total IS NOT NULL THEN 1 ELSE 0 END) "
        "FROM clean_games").fetchone()
    out = {"clean_games": g[0], "games_with_final_total": g[1]}
    cls = {r[0]: r[1] for r in con.execute(
        "SELECT classification, COUNT(*) FROM clean_games GROUP BY classification")}
    out["games_by_classification"] = cls
    return out


def fetch_game_rows(con, gid):
    return [dict(r) for r in con.execute(
        "SELECT id, progress_pct, live_total_line, pace_gap, "
        "projected_final_total, fair_total, terminal, captured_at "
        "FROM clean_projections WHERE source_game_id=? "
        "ORDER BY captured_at, id", (str(gid),))]


def build_dataset(con, limit, seed):
    rng = random.Random(seed)
    # Peak/running-min labels are derived from the market-line series only;
    # they do NOT require a settled final_total (which is sparse here).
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


def _git_sha():
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True,
            stderr=subprocess.DEVNULL).strip()
    except Exception:
        return "unknown"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--limit", type=int, default=4000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out-dir", default="ml/models/peak_runmin_v1")
    ap.add_argument("--report", default="docs/analysis/PEAK_RUNMIN_RESEARCH_2026-12-18.md")
    args = ap.parse_args(argv)

    import numpy as np
    t0 = time.time()
    con = open_readonly(args.db)
    inv = inventory(con)
    print("inventory:", json.dumps(inv), file=sys.stderr)
    examples, game_dates, games_used = build_dataset(con, args.limit, args.seed)
    con.close()
    print(f"built {len(examples)} examples from {games_used} games "
          f"in {time.time() - t0:.1f}s", file=sys.stderr)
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
    print("split games train/val/test:", len(train_g), len(val_g), len(test_g),
          "rows:", {k: len(v) for k, v in sets.items()}, file=sys.stderr)

    def XY(split, target):
        X = [e["features"] for e in sets[split]]
        y = [e[target] for e in sets[split]]
        return np.array(X, float), np.array(y)

    results = {"label_version": LABEL_VERSION,
               "model_version": MODEL_VERSION,
               "seed": args.seed, "limit": args.limit,
               "games_used": games_used, "examples": len(examples),
               "split_games": {"train": len(train_g), "val": len(val_g),
                               "test": len(test_g)},
               "split_rows": {k: len(v) for k, v in sets.items()},
               "features": FEATURES,
               "inventory": inv,
               "generated_at": datetime.now(timezone.utc).isoformat(),
               "git_sha": _git_sha(),
               "competitions_test": {}}

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # ── binary targets ──
    for target in ("peak_done", "runmin_done"):
        Xtr, ytr = XY("train", target)
        Xte, yte = XY("test", target)
        model = train_binary(Xtr, ytr)
        p_tr = pred_binary(model, Xtr)
        p_te = pred_binary(model, Xte)
        # baseline: majority probability = train positive rate
        base_p = float(ytr.mean())
        base = [base_p] * len(yte)
        # baseline: progress-only logistic
        prog_model = train_binary(Xtr[:, [0]], ytr)
        prog_p = pred_binary(prog_model, Xte[:, [0]])
        res = {
            "train": binary_metrics(list(ytr), list(p_tr)),
            "test": binary_metrics(list(yte), list(p_te)),
            "baseline_majority_test": binary_metrics(list(yte), base),
            "baseline_progress_only_test": binary_metrics(list(yte), list(prog_p)),
            "calibration_test": calibration_table(list(yte), list(p_te)),
            "by_competition_test": {},
        }
        # per-competition test breakdown
        for comp in sorted(set(e["classification"] for e in sets["test"])):
            idx = [i for i, e in enumerate(sets["test"])
                   if e["classification"] == comp]
            if not idx:
                continue
            res["by_competition_test"][comp] = binary_metrics(
                [sets["test"][i][target] for i in idx],
                [float(p_te[i]) for i in idx])
        model_out = dict(model)
        model_out.update({"model_version": MODEL_VERSION,
                          "target": target, "label_version": LABEL_VERSION,
                          "trained_on_games": len(train_g),
                          "features": FEATURES})
        (out_dir / f"{target}.json").write_text(json.dumps(model_out, indent=2))
        results[target] = res
        print(target, "test:", res["test"],
              "baseline_progress:", res["baseline_progress_only_test"],
              file=sys.stderr)

    # ── band (multiclass) targets ──
    for target in ("peak_band", "runmin_band"):
        Xtr, ytr = XY("train", target)
        Xte, yte = XY("test", target)
        model = train_multiclass(Xtr, ytr)
        P_tr = pred_multiclass(model, Xtr)
        P_te = pred_multiclass(model, Xte)
        # baseline: majority band from train
        vals, counts = np.unique(ytr, return_counts=True)
        maj = int(vals[counts.argmax()])
        P_maj = np.tile(np.eye(10)[maj], (len(yte), 1))
        # baseline: progress-only multinomial
        prog_model = train_multiclass(Xtr[:, [0]], ytr)
        P_prog = pred_multiclass(prog_model, Xte[:, [0]])
        res = {
            "train": multiclass_metrics(ytr, P_tr),
            "test": multiclass_metrics(yte, P_te),
            "baseline_majority_test": multiclass_metrics(yte, P_maj),
            "baseline_progress_only_test": multiclass_metrics(yte, P_prog),
            "by_competition_test": {},
        }
        for comp in sorted(set(e["classification"] for e in sets["test"])):
            idx = [i for i, e in enumerate(sets["test"])
                   if e["classification"] == comp]
            if not idx:
                continue
            res["by_competition_test"][comp] = multiclass_metrics(
                np.array([sets["test"][i][target] for i in idx]),
                P_te[idx])
        model_out = dict(model)
        model_out.update({"model_version": MODEL_VERSION,
                          "target": target, "label_version": LABEL_VERSION,
                          "trained_on_games": len(train_g),
                          "features": FEATURES})
        (out_dir / f"{target}.json").write_text(json.dumps(model_out, indent=2))
        results[target] = res
        print(target, "test:", res["test"],
              "baseline_progress:", res["baseline_progress_only_test"],
              file=sys.stderr)

    # carry competition breakdown on test set into report JSON
    results["test_by_competition"] = {}
    for comp in sorted(set(e["classification"] for e in sets["test"])):
        results["test_by_competition"][comp] = sum(
            1 for e in sets["test"] if e["classification"] == comp)

    (out_dir / "metadata.json").write_text(json.dumps(results, indent=2))
    write_report(Path(args.report), results)
    print("wrote models to", out_dir, "and report to", args.report, file=sys.stderr)
    return 0


def write_report(path: Path, r: dict):
    import numpy as np
    lines = []
    lines.append("# Peak & Running-Minimum Band Research — v1 (UNREVIEWED — NOT APPROVED)")
    lines.append("")
    lines.append(f"- Generated: {r['generated_at']}")
    lines.append(f"- Git base SHA: `{r['git_sha']}`")
    lines.append(f"- Label version: `{r['label_version']}`")
    lines.append(f"- Model version: `{r['model_version']}`")
    lines.append("- QA state: **AWAITING_QA** (independent DeepSeek review unavailable)")
    lines.append("- Production status: research only — NOT promoted, NOT wired into decision logic")
    lines.append("")
    lines.append("## H0 — Data inventory (read-only snapshot)")
    lines.append(f"- clean_games: {r['inventory']['clean_games']}")
    lines.append(f"- games with final_total: {r['inventory']['games_with_final_total']}")
    lines.append(f"- classifications: {r['inventory']['games_by_classification']}")
    lines.append(f"- deterministic sample: {r['games_used']} games (limit={r['limit']}, seed={r['seed']})")
    lines.append(f"- examples (decision checkpoints): {r['examples']}")
    lines.append("")
    lines.append("## H3 — Versioned label definitions")
    lines.append("- Target series: market total line (`live_total_line`), not score, not projected total.")
    lines.append("- `peak` / `running_min`: max / min `live_total_line` over the whole game; ties keep the EARLIEST row.")
    lines.append("- `peak_band` / `runmin_band`: progress decile 0..9 of that extremum, floor(progress_pct/10) clamped to 0..9.")
    lines.append("- `peak_done` / `runmin_done` at decision row i: 1 iff no later row makes a new extremum (strictly higher/lower); ties count as done.")
    lines.append("- Decision checkpoints: first valid row at/after progress decile 10..90. Features use only rows up to that row.")
    lines.append("- Terminal rows excluded; rows with NULL live_total_line excluded.")
    lines.append("")
    lines.append("## H6 — Chronological game-level split")
    lines.append(f"- games: train={r['split_games']['train']}, val={r['split_games']['val']}, test={r['split_games']['test']}")
    lines.append(f"- rows: {r['split_rows']}")
    lines.append("- Games are assigned wholly to one split by first timestamp; no game spans splits.")
    lines.append("")
    lines.append("## H2/H5 — Results")
    lines.append("")
    for target in ("peak_done", "runmin_done"):
        if target not in r:
            continue
        res = r[target]
        lines.append(f"### `{target}` (binary)")
        lines.append("")
        lines.append("| set / model | n | acc | AUC | Brier | log loss |")
        lines.append("|---|---:|---:|---:|---:|---:|")
        for label, m in [
            ("train (model)", res["train"]),
            ("test (model)", res["test"]),
            ("test baseline majority", res["baseline_majority_test"]),
            ("test baseline progress-only", res["baseline_progress_only_test"]),
        ]:
            lines.append(f"| {label} | {m['n']} | {m['accuracy']} | {m.get('auc')} | {m['brier']} | {m['log_loss']} |")
        lines.append("")
        lines.append("Per-competition (test):")
        lines.append("")
        lines.append("| competition | n | acc | AUC | Brier | log loss |")
        lines.append("|---|---:|---:|---:|---:|---:|")
        for comp, m in res["by_competition_test"].items():
            lines.append(f"| {comp} | {m['n']} | {m['accuracy']} | {m.get('auc')} | {m['brier']} | {m['log_loss']} |")
        lines.append("")
        lines.append("Calibration (test):")
        lines.append("")
        lines.append("| pred bin | n | mean pred | observed |")
        lines.append("|---|---:|---:|---:|")
        for c in res["calibration_test"]:
            lines.append(f"| {c['bin']} | {c['n']} | {c['pred']} | {c['obs']} |")
        lines.append("")
    for target in ("peak_band", "runmin_band"):
        if target not in r:
            continue
        res = r[target]
        lines.append(f"### `{target}` (10-class)")
        lines.append("")
        lines.append("| set / model | n | acc | within-1 band | macro F1 | log loss |")
        lines.append("|---|---:|---:|---:|---:|---:|")
        for label, m in [
            ("train (model)", res["train"]),
            ("test (model)", res["test"]),
            ("test baseline majority", res["baseline_majority_test"]),
            ("test baseline progress-only", res["baseline_progress_only_test"]),
        ]:
            lines.append(f"| {label} | {m['n']} | {m['accuracy']} | {m['within_1_band']} | {m['macro_f1']} | {m['log_loss']} |")
        lines.append("")
        lines.append("Per-competition (test):")
        lines.append("")
        lines.append("| competition | n | acc | within-1 | macro F1 | log loss |")
        lines.append("|---|---:|---:|---:|---:|---:|")
        for comp, m in res["by_competition_test"].items():
            lines.append(f"| {comp} | {m['n']} | {m['accuracy']} | {m['within_1_band']} | {m['macro_f1']} | {m['log_loss']} |")
        lines.append("")
    lines.append("## Interpretation and limitations")
    lines.append("- Tests meet ONLY the declared v1 protocol gates: causal features, chronological game-level split, per-competition reporting, simple baselines.")
    lines.append("- Class imbalance in the tail bands can make macro F1 low even when accuracy looks high; inspect the per-competition and calibration tables.")
    lines.append("- The sample is deterministic and bounded, not the full population. Full-population rerun is required before any conclusion.")
    lines.append("- No prices/odds are evaluated here; this measures peak/runmin timing, not EV or profitability.")
    lines.append("- The unreviewed prior draft (`scripts/train_*peak*`, `ml/models/*.json`, `blm_v4/peak_model.py`, `api.py` wiring) uses a random split and has no baselines/tests; it is NOT used by this pipeline and remains unapproved.")
    lines.append("- Next: independent QA (H7), then a full-population run and a price-aware entry-timing evaluation (H5) before any decision-support consideration.")
    lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines))


if __name__ == "__main__":
    raise SystemExit(main())
