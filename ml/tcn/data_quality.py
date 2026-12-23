from __future__ import annotations
import sqlite3, json, math
from collections import Counter
from pathlib import Path
import numpy as np


def connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def audit(db_path: str) -> dict:
    c = connect(db_path)
    out = {}
    out["db_path"] = db_path
    out["clean_games_rows"] = c.execute("SELECT COUNT(*) FROM clean_games").fetchone()[0]
    out["clean_observations_rows"] = c.execute("SELECT COUNT(*) FROM clean_observations").fetchone()[0]
    out["distinct_games_in_obs"] = c.execute("SELECT COUNT(DISTINCT source_game_id) FROM clean_observations").fetchone()[0]

    status = {}
    for r in c.execute("SELECT status, COUNT(*) FROM clean_observations GROUP BY status").fetchall():
        status[r[0] if r[0] is not None else "NULL"] = r[1]
    out["status_counts"] = status

    out["null_progress_pct"] = c.execute("SELECT COUNT(*) FROM clean_observations WHERE progress_pct IS NULL").fetchone()[0]
    out["null_captured_at"] = c.execute("SELECT COUNT(*) FROM clean_observations WHERE captured_at IS NULL").fetchone()[0]
    out["null_live_total_line"] = c.execute("SELECT COUNT(*) FROM clean_observations WHERE live_total_line IS NULL").fetchone()[0]
    out["null_source_game_id"] = c.execute("SELECT COUNT(*) FROM clean_observations WHERE source_game_id IS NULL OR source_game_id='' ").fetchone()[0]

    dup = c.execute("""
        SELECT COUNT(*) FROM (
          SELECT source_game_id, captured_at, progress_pct, live_total_line, home_score, away_score, COUNT(*) as n
          FROM clean_observations
          GROUP BY source_game_id, captured_at, progress_pct, live_total_line, home_score, away_score
          HAVING n > 1
        )
    """).fetchone()[0]
    out["duplicate_observation_groups"] = dup

    bad_order_games = c.execute("""
        WITH ordered AS (
          SELECT source_game_id, id, captured_at,
                 LAG(captured_at) OVER (PARTITION BY source_game_id ORDER BY id) as prev_ts
          FROM clean_observations
        )
        SELECT COUNT(DISTINCT source_game_id) FROM ordered
        WHERE prev_ts IS NOT NULL AND captured_at < prev_ts
    """).fetchone()[0]
    out["games_with_non_monotonic_captured_at"] = bad_order_games

    rows = c.execute("""
        SELECT source_game_id, captured_at FROM clean_observations
        WHERE captured_at IS NOT NULL
        ORDER BY source_game_id, captured_at
    """).fetchall()
    from datetime import datetime
    def parse_ts(s):
        if s is None: return None
        s = str(s)
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S.%f"):
            try:
                return datetime.strptime(s.replace("Z",""), fmt)
            except Exception:
                continue
        try:
            return datetime.fromisoformat(s.replace("Z",""))
        except Exception:
            return None
    intervals = []
    prev_gid = None
    prev_t = None
    neg_or_zero = 0
    huge = 0
    per_game_medians = []
    game_intervals = []
    for gid, ts in rows:
        t = parse_ts(ts)
        if gid != prev_gid:
            if game_intervals:
                per_game_medians.append(float(np.median(game_intervals)))
            game_intervals = []
            prev_gid = gid
            prev_t = t
            continue
        if t is not None and prev_t is not None:
            dt = (t - prev_t).total_seconds()
            intervals.append(dt)
            game_intervals.append(dt)
            if dt <= 0:
                neg_or_zero += 1
            if dt > 1800:
                huge += 1
        prev_t = t
    if game_intervals:
        per_game_medians.append(float(np.median(game_intervals)))
    out["interval_samples"] = len(intervals)
    out["interval_non_positive"] = neg_or_zero
    out["interval_over_30min"] = huge
    if intervals:
        arr = np.array(intervals, dtype=float)
        out["interval_seconds_p50"] = float(np.percentile(arr, 50))
        out["interval_seconds_p90"] = float(np.percentile(arr, 90))
        out["interval_seconds_p99"] = float(np.percentile(arr, 99))
        out["interval_seconds_max"] = float(np.max(arr))
    if per_game_medians:
        gm = np.array(per_game_medians, dtype=float)
        out["game_median_interval_p50"] = float(np.percentile(gm, 50))
        out["game_median_interval_p90"] = float(np.percentile(gm, 90))
        out["game_median_interval_p99"] = float(np.percentile(gm, 99))

    games = c.execute("SELECT source_game_id FROM clean_games").fetchall()
    label_ok = 0
    label_bad = 0
    label_bad_reasons = Counter()
    for (gid,) in games:
        r = c.execute("""
            SELECT progress_pct, live_total_line, terminal
            FROM clean_observations
            WHERE source_game_id=? AND progress_pct IS NOT NULL AND live_total_line IS NOT NULL
              AND (terminal IS NULL OR terminal=0)
            ORDER BY captured_at, id
        """, (gid,)).fetchall()
        if len(r) < 3:
            label_bad += 1
            label_bad_reasons["too_few_valid_rows"] += 1
            continue
        progs = [float(x[0]) for x in r]
        lines = [float(x[1]) for x in r]
        if any(math.isnan(p) or math.isnan(v) for p,v in zip(progs, lines)):
            label_bad += 1
            label_bad_reasons["nan_values"] += 1
            continue
        if min(progs) < 0 or max(progs) > 100.5:
            label_bad += 1
            label_bad_reasons["progress_out_of_range"] += 1
            continue
        if max(progs) < 50:
            label_bad += 1
            label_bad_reasons["incomplete_game_max_progress_lt_50"] += 1
            continue
        label_ok += 1
    out["label_valid_games"] = label_ok
    out["label_invalid_games"] = label_bad
    out["label_invalid_reasons"] = dict(label_bad_reasons)

    out["exclusion_rules"] = [
        "EXCLUDE_ROW: status in {MISSING_CLOCK, REPLAY} for feature input (kept in raw table).",
        "EXCLUDE_ROW: progress_pct IS NULL for feature/label input.",
        "EXCLUDE_ROW: captured_at IS NULL for sequence ordering.",
        "EXCLUDE_ROW: terminal == 1 for feature input (terminal rows not used as live state).",
        "EXCLUDE_GAME_LABEL: fewer than 3 valid (non-null progress, non-null line, non-terminal) rows.",
        "EXCLUDE_GAME_LABEL: max progress < 50 (incomplete game; full-game peak/runmin label not trusted).",
        "EXCLUDE_GAME_LABEL: progress out of [0, 100.5] or NaN line/progress.",
        "EXCLUDE_SNAPSHOT: cutoff snapshot has fewer than min_valid_rows rows at or before cutoff.",
        "DEDUP_RULE: when duplicate observation groups exist, keep earliest row by id (documented; not applied to raw table).",
        "ORDER_RULE: sort by captured_at then id within game; flag non-monotonic captured_at games in report.",
        "NO_IMPUTE: missing values are not invented; numeric NaNs remain NaN and are masked/filled with 0 only at tensor normalization step (documented).",
        "LEAKAGE_RULE: feature rows must have progress_pct <= cutoff*100; labels computed from full valid game rows but never used as features.",
    ]
    out["reconstruction_rules"] = [
        "Sort observations by captured_at ascending, then id ascending.",
        "For each game, compute peak/runmin labels from valid non-terminal rows with non-null progress and line.",
        "For each cutoff, keep only rows with progress_pct <= cutoff_percent.",
        "If duplicate rows exist for same (game,captured_at,progress,line,score), keep first by id for training snapshot.",
        "No missing value invention; normalization uses train-set mean/std and fills NaN with 0 after normalization.",
    ]

    out["post_filter_valid_feature_rows"] = c.execute("""
        SELECT COUNT(*) FROM clean_observations
        WHERE status='VALID' AND progress_pct IS NOT NULL AND captured_at IS NOT NULL
    """).fetchone()[0]
    out["post_filter_valid_feature_rows_non_terminal"] = c.execute("""
        SELECT COUNT(*) FROM clean_observations
        WHERE status='VALID' AND progress_pct IS NOT NULL AND captured_at IS NOT NULL
          AND (terminal IS NULL OR terminal=0)
    """).fetchone()[0]
    out["post_filter_rows_with_line"] = c.execute("""
        SELECT COUNT(*) FROM clean_observations
        WHERE status='VALID' AND progress_pct IS NOT NULL AND captured_at IS NOT NULL
          AND (terminal IS NULL OR terminal=0) AND live_total_line IS NOT NULL
    """).fetchone()[0]
    c.close()
    return out


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="/srv/blm/data/live/blm_metrics_clean.db")
    ap.add_argument("--out", default="/home/ubuntu/blm/ml/tcn/runs/data_quality_audit.json")
    args = ap.parse_args()
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    report = audit(args.db)
    Path(args.out).write_text(json.dumps(report, indent=2))
    print(json.dumps({"ok": True, "out": args.out,
                      "games": report["clean_games_rows"],
                      "obs": report["clean_observations_rows"],
                      "label_valid_games": report["label_valid_games"],
                      "label_invalid_games": report["label_invalid_games"]}, indent=2))

if __name__ == "__main__":
    main()
