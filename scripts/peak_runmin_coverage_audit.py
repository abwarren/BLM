#!/usr/bin/env python3
"""Peak / running-minimum coverage audit (BLM cross-league research standard).

Read-only against ``blm_metrics_clean.db`` (``mode=ro`` + ``PRAGMA query_only``).
Produces a reproducible per-game coverage audit and a per-classification
descriptive peak profile.  It does NOT touch production decision logic, does
NOT mutate any database, and does NOT promote a model.

Deliverable 3 of ``docs/analysis/PEAK_DISTRIBUTION_CROSS_LEAGUE_RESEARCH_STANDARD.md``:
a reproducible dataset/coverage audit with eligibility rules applied to every
league, plus the per-league descriptive peak profile required by section 4.

Canonical definitions (standard section 2):
  * observed peak line P_g = max_i L_{g,i} (live_total_line)
  * peak timestamp = earliest timestamp at which P_g is observed (ties keep
    the earliest row)
  * running minimum R_g = min_i L_{g,i}
  * peak progress = elapsed game progress at the peak
  * peak-to-final difference D_g = P_g - F_g (only when F_g available)
  * below-peak indicator B_g = 1 when F_g < P_g

Eligibility (standard section 3, preregistered):
  * game must have at least MIN_VALID_LINE_ROWS (default 3) valid
    (non-terminal, non-NULL live_total_line) projection rows;
  * games with fewer rows are kept visible as excluded, never silently
    dropped.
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
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

MIN_VALID_LINE_ROWS = 3
LABEL_VERSION = "peak-runmin-coverage-v1"
DEFAULT_DB = "/home/ubuntu/BLM/blm_metrics_clean.db"


# ── pure helpers (importable by tests, no DB / no I/O) ────────────────────


def band_of(progress_pct):
    """Progress decile 0..9 (floor(progress/10), clamped). Standard section 4."""
    if progress_pct is None:
        return None
    b = int(float(progress_pct) // 10)
    return max(0, min(9, b))


def game_extrema(rows):
    """Return (peak_val, peak_pct, min_val, min_pct) over ascending rows.

    Ties keep the earliest row (strict greater / strict lower updates only).
    Canonical peak timestamp = earliest timestamp at which the max is observed.
    """
    peak_val = min_val = None
    peak_pct = min_pct = None
    peak_at = min_at = None
    for r in rows:
        v = r.get("live_total_line")
        if v is None:
            continue
        v = float(v)
        p = r.get("progress_pct")
        at = r.get("captured_at")
        if peak_val is None or v > peak_val + 1e-9:
            peak_val = v
            peak_pct = p
            peak_at = at
        if min_val is None or v < min_val - 1e-9:
            min_val = v
            min_pct = p
            min_at = at
    return (peak_val, peak_pct, peak_at, min_val, min_pct, min_at)


def _ordered_valid_rows(rows):
    out = [r for r in rows
           if not r.get("terminal") and r.get("live_total_line") is not None]
    out.sort(key=lambda r: (r.get("captured_at") or "", r.get("id") or 0))
    return out


def game_coverage(rows, final_total=None):
    """Compute a per-game coverage record from its projection rows.

    Returns a dict with raw/valid/terminal counts, progress range, distinct
    progress bands, adequacy flag, and the game-wide peak/run-min (only over
    valid rows).  No future data is used; peak/run-min are retrospective
    over the whole game (descriptive, not predictive).
    """
    rows = list(rows or [])
    valid = _ordered_valid_rows(rows)
    peak_val, peak_pct, peak_at, min_val, min_pct, min_at = game_extrema(valid)
    progress_vals = [float(r["progress_pct"]) for r in valid
                     if r.get("progress_pct") is not None]
    bands = sorted({band_of(r.get("progress_pct")) for r in valid
                    if r.get("progress_pct") is not None})
    bands = [b for b in bands if b is not None]
    n_rows = len(rows)
    n_valid = len(valid)
    n_terminal = sum(1 for r in rows if r.get("terminal"))
    n_null_line = sum(1 for r in rows if r.get("live_total_line") is None)
    adequate = n_valid >= MIN_VALID_LINE_ROWS
    peak_to_final = None
    below_peak = None
    if peak_val is not None and final_total is not None:
        peak_to_final = float(peak_val) - float(final_total)
        below_peak = 1 if float(final_total) < float(peak_val) - 1e-9 else 0
    return {
        "n_rows": n_rows,
        "n_valid_line": n_valid,
        "n_terminal": n_terminal,
        "n_null_line": n_null_line,
        "progress_min": (min(progress_vals) if progress_vals else None),
        "progress_max": (max(progress_vals) if progress_vals else None),
        "distinct_progress_bands": bands,
        "n_distinct_progress_bands": len(bands),
        "adequate": adequate,
        "exclusion_reason": None if adequate else "insufficient_valid_line_rows",
        "peak_val": peak_val,
        "peak_pct": peak_pct,
        "peak_at": peak_at,
        "peak_band": band_of(peak_pct) if peak_pct is not None else None,
        "min_val": min_val,
        "min_pct": min_pct,
        "min_at": min_at,
        "min_band": band_of(min_pct) if min_pct is not None else None,
        "final_total": (None if final_total is None else float(final_total)),
        "peak_to_final_diff": peak_to_final,
        "below_peak": below_peak,
    }


def eligibility_reason(cov):
    if cov["n_valid_line"] < MIN_VALID_LINE_ROWS:
        return "insufficient_valid_line_rows"
    if cov["peak_val"] is None:
        return "no_valid_peak"
    return None


def aggregate_coverage(per_game):
    """Aggregate per-game coverage records into per-classification counts.

    Returns a dict keyed by classification with raw/with-proj/adequate/excluded
    counts and final-score availability.
    """
    agg = defaultdict(lambda: {
        "raw_games": 0,
        "games_with_projections": 0,
        "games_with_no_projections": 0,
        "adequate_games": 0,
        "excluded_games": 0,
        "exclusion_reasons": Counter(),
        "games_with_final_total": 0,
        "games_below_peak": 0,
        "games_equal_peak": 0,
        "games_above_peak": 0,
    })
    for g in per_game:
        cls = g["classification"] or "UNKNOWN"
        a = agg[cls]
        a["raw_games"] += 1
        if g["n_rows"] > 0:
            a["games_with_projections"] += 1
        else:
            a["games_with_no_projections"] += 1
        if g["adequate"]:
            a["adequate_games"] += 1
        else:
            a["excluded_games"] += 1
            a["exclusion_reasons"][g["exclusion_reason"]] += 1
        if g["final_total"] is not None:
            a["games_with_final_total"] += 1
            if g["below_peak"] == 1:
                a["games_below_peak"] += 1
            elif g["below_peak"] == 0 and g["peak_to_final_diff"] is not None \
                    and abs(g["peak_to_final_diff"]) < 1e-9:
                a["games_equal_peak"] += 1
            elif g["below_peak"] == 0 and g["peak_to_final_diff"] is not None:
                a["games_above_peak"] += 1
    # convert Counters to dicts for JSON
    for a in agg.values():
        a["exclusion_reasons"] = dict(a["exclusion_reasons"])
    return {k: dict(v) for k, v in agg.items()}


def peak_progress_histogram(per_game, adequate_only=True):
    """Count of peaks by progress band (0..9), per classification."""
    out = defaultdict(lambda: [0] * 10)
    for g in per_game:
        if adequate_only and not g["adequate"]:
            continue
        if g["peak_band"] is None:
            continue
        cls = g["classification"] or "UNKNOWN"
        out[cls][g["peak_band"]] += 1
    return {k: list(v) for k, v in out.items()}


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return (sum(xs) / len(xs)) if xs else None


def _median(xs):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    n = len(xs)
    mid = n // 2
    if n % 2:
        return xs[mid]
    return (xs[mid - 1] + xs[mid]) / 2.0


def descriptive_profile(per_game, adequate_only=True):
    """Per-classification descriptive peak profile (standard section 4/5.1)."""
    by_cls = defaultdict(list)
    for g in per_game:
        if adequate_only and not g["adequate"]:
            continue
        by_cls[g["classification"] or "UNKNOWN"].append(g)
    out = {}
    for cls, gs in by_cls.items():
        peak_pcts = [g["peak_pct"] for g in gs if g["peak_pct"] is not None]
        min_pcts = [g["min_pct"] for g in gs if g["min_pct"] is not None]
        diffs = [g["peak_to_final_diff"] for g in gs
                 if g["peak_to_final_diff"] is not None]
        peak_vals = [g["peak_val"] for g in gs if g["peak_val"] is not None]
        min_vals = [g["min_val"] for g in gs if g["min_val"] is not None]
        n_with_final = sum(1 for g in gs if g["final_total"] is not None)
        n_below = sum(1 for g in gs if g["below_peak"] == 1)
        hist = [0] * 10
        for g in gs:
            if g["peak_band"] is not None:
                hist[g["peak_band"]] += 1
        out[cls] = {
            "n_games": len(gs),
            "n_with_final_total": n_with_final,
            "peak_progress_mean": _mean(peak_pcts),
            "peak_progress_median": _median(peak_pcts),
            "runmin_progress_mean": _mean(min_pcts),
            "runmin_progress_median": _median(min_pcts),
            "peak_line_mean": _mean(peak_vals),
            "runmin_line_mean": _mean(min_vals),
            "peak_to_final_diff_mean": _mean(diffs),
            "peak_to_final_diff_median": _median(diffs),
            "n_below_peak": n_below,
            "share_below_peak": (round(n_below / n_with_final, 4)
                                 if n_with_final else None),
            "peak_progress_band_histogram": hist,
        }
    return out


# ── data loading (read-only) ──────────────────────────────────────────────


def open_readonly(path):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.execute("PRAGMA query_only=1")
    con.row_factory = sqlite3.Row
    return con


def fetch_game_projection_rows(con, gid):
    return [dict(r) for r in con.execute(
        "SELECT id, progress_pct, live_total_line, terminal, captured_at "
        "FROM clean_projections WHERE source_game_id=? "
        "ORDER BY captured_at, id", (str(gid),))]


def build_audit(con, limit, seed):
    meta = {str(r[0]): (r[1], r[2], r[3]) for r in con.execute(
        "SELECT source_game_id, classification, first_seen_at, final_total "
        "FROM clean_games")}
    gids = list(meta.keys())
    if seed is not None:
        random.Random(seed).shuffle(gids)
    if limit and limit < len(gids):
        gids = gids[:limit]
    per_game = []
    t0 = time.time()
    for i, gid in enumerate(gids):
        cls, first_at, final_total = meta.get(str(gid), (None, None, None))
        try:
            final_total = None if final_total is None else float(final_total)
        except (TypeError, ValueError):
            final_total = None
        rows = fetch_game_projection_rows(con, gid)
        cov = game_coverage(rows, final_total=final_total)
        cov["game_id"] = str(gid)
        cov["classification"] = cls
        cov["first_seen_at"] = first_at
        per_game.append(cov)
        if (i + 1) % 1000 == 0:
            print(f"  scanned {i + 1}/{len(gids)} games "
                  f"in {time.time() - t0:.1f}s", file=sys.stderr, flush=True)
    return per_game, len(gids)


def _git_sha():
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True,
            stderr=subprocess.DEVNULL).strip()
    except Exception:
        return "unknown"


def write_report(path, r):
    lines = []
    lines.append("# Peak / Running-Minimum Coverage Audit — v1 (UNREVIEWED — NOT APPROVED)")
    lines.append("")
    lines.append(f"- Generated: {r['generated_at']}")
    lines.append(f"- Git base SHA: `{r['git_sha']}`")
    lines.append(f"- Label version: `{r['label_version']}`")
    lines.append(f"- Database: `{r['db']}`")
    lines.append(f"- Games scanned: {r['games_scanned']} (limit={r['limit']}, seed={r['seed']})")
    lines.append("- QA state: **AWAITING_QA**")
    lines.append("- Production status: research only — NOT promoted, NOT wired into decision logic")
    lines.append("")
    lines.append("## H0 — Coverage (per classification)")
    lines.append("")
    lines.append("| classification | raw | with proj | no proj | adequate | excluded | with final_total | below peak (of final) |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    for cls, a in r["aggregate"].items():
        lines.append(
            f"| {cls} | {a['raw_games']} | {a['games_with_projections']} | "
            f"{a['games_with_no_projections']} | {a['adequate_games']} | "
            f"{a['excluded_games']} | {a['games_with_final_total']} | "
            f"{a['games_below_peak']} |")
    lines.append("")
    lines.append("Exclusion reasons:")
    for cls, a in r["aggregate"].items():
        lines.append(f"- {cls}: {a['exclusion_reasons']}")
    lines.append("")
    lines.append("## H1 — Descriptive peak profile (adequate games only)")
    lines.append("")
    lines.append("| classification | n | n_with_final | peak_prog_mean | peak_prog_median | peak_to_final_mean | share_below_peak |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    for cls, p in r["descriptive_profile"].items():
        lines.append(
            f"| {cls} | {p['n_games']} | {p['n_with_final_total']} | "
            f"{p['peak_progress_mean']} | {p['peak_progress_median']} | "
            f"{p['peak_to_final_diff_mean']} | {p['share_below_peak']} |")
    lines.append("")
    lines.append("Peak-progress band histogram (adequate games, bands 0..9):")
    for cls, p in r["descriptive_profile"].items():
        lines.append(f"- {cls}: {p['peak_progress_band_histogram']}")
    lines.append("")
    lines.append("## H2 — Peak-progress histogram (all adequate games)")
    lines.append("")
    for cls, h in r["peak_progress_histogram"].items():
        lines.append(f"- {cls}: {h}")
    lines.append("")
    lines.append("## Interpretation and limitations")
    lines.append("- Read-only audit; no DB writes, no model promotion, no production wiring.")
    lines.append("- final_total is sparsely populated (see counts); peak-to-final metrics apply only to the settled subset. Do not treat settled-game counts as backtested-game counts (standard section 3.7).")
    lines.append("- Adequacy threshold (MIN_VALID_LINE_ROWS) is preregistered in this script; changes require a documented decision.")
    lines.append("- Sample is bounded by --limit; full-population run required before any conclusion.")
    lines.append("- Operator's reported '>95% below peak' observation is a hypothesis to verify, not an established result (standard section 1).")
    lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--limit", type=int, default=5000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out-dir", default="ml/models/peak_runmin_coverage_v1")
    ap.add_argument("--report", default="docs/analysis/PEAK_RUNMIN_COVERAGE_AUDIT_2026-12-21.md")
    args = ap.parse_args(argv)

    t0 = time.time()
    con = open_readonly(args.db)
    per_game, n_scanned = build_audit(con, args.limit, args.seed)
    con.close()
    print(f"audited {len(per_game)} games in {time.time() - t0:.1f}s", file=sys.stderr)

    agg = aggregate_coverage(per_game)
    prof = descriptive_profile(per_game, adequate_only=True)
    hist = peak_progress_histogram(per_game, adequate_only=True)

    results = {
        "label_version": LABEL_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "git_sha": _git_sha(),
        "db": args.db,
        "limit": args.limit,
        "seed": args.seed,
        "games_scanned": n_scanned,
        "games_audited": len(per_game),
        "min_valid_line_rows": MIN_VALID_LINE_ROWS,
        "aggregate": agg,
        "descriptive_profile": prof,
        "peak_progress_histogram": hist,
    }

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "coverage_audit.json").write_text(json.dumps(results, indent=2, default=str))
    # also dump per-game records for reproducibility
    (out_dir / "per_game.json").write_text(json.dumps(per_game, indent=2, default=str))
    write_report(Path(args.report), results)
    print("wrote", out_dir, "and", args.report, file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
