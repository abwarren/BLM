#!/usr/bin/env python3
"""Phase 2: Prepare numerical training data for peak 70-80 model.

Extracts first-half time-series and engineered features for each game.
Read-only against blm_metrics_clean.db.
"""
from __future__ import annotations

import argparse, csv, json, pickle, sqlite3, time
from pathlib import Path
import numpy as np
import pandas as pd

DB = "/home/ubuntu/BLM/blm_metrics_clean.db"
BASE = Path("/home/ubuntu/BLM/data/peak_70_80_v1")

def open_ro(path):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.execute("PRAGMA query_only=1")
    con.row_factory = sqlite3.Row
    return con

def load_manifest(path):
    with open(path) as f:
        return list(csv.DictReader(f))

def fetch_half_data(con, gid, max_progress=50.0):
    """Fetch projection + observation rows up to max_progress for a game."""
    proj = [dict(r) for r in con.execute(
        "SELECT progress_pct, live_total_line, actual_pts_per_min, required_pts_per_min, "
        "pace_gap, current_total_points, remaining_game_minutes, terminal "
        "FROM clean_projections WHERE source_game_id=? AND progress_pct<=? "
        "ORDER BY captured_at, id", (gid, max_progress))]
    obs = [dict(r) for r in con.execute(
        "SELECT progress_pct, home_score, away_score, total_points, elapsed_game_minutes, "
        "actual_pts_per_min, required_pts_per_min, pace_difference, z_score, live_total_line, "
        "over_price, under_price "
        "FROM clean_observations WHERE source_game_id=? AND progress_pct<=? "
        "ORDER BY captured_at, id", (gid, max_progress))]
    return proj, obs

def engineer_features(proj, obs):
    """Create engineered features from first-half data."""
    feats = {}
    # Projection-based
    lines = [r['live_total_line'] for r in proj if r.get('live_total_line') is not None]
    if lines:
        feats['proj_line_mean'] = np.mean(lines)
        feats['proj_line_max'] = np.max(lines)
        feats['proj_line_min'] = np.min(lines)
        feats['proj_line_std'] = np.std(lines) if len(lines) > 1 else 0.0
        feats['proj_line_first'] = lines[0]
        feats['proj_line_last'] = lines[-1]
        feats['proj_line_trend'] = lines[-1] - lines[0] if len(lines) > 1 else 0.0
        feats['proj_n_obs'] = len(lines)
    else:
        for k in ['proj_line_mean','proj_line_max','proj_line_min','proj_line_std',
                  'proj_line_first','proj_line_last','proj_line_trend','proj_n_obs']:
            feats[k] = np.nan

    paces = [r['actual_pts_per_min'] for r in proj if r.get('actual_pts_per_min') is not None]
    if paces:
        feats['proj_pace_mean'] = np.mean(paces)
        feats['proj_pace_max'] = np.max(paces)
        feats['proj_pace_min'] = np.min(paces)
        feats['proj_pace_std'] = np.std(paces) if len(paces) > 1 else 0.0
        feats['proj_pace_trend'] = paces[-1] - paces[0] if len(paces) > 1 else 0.0
    else:
        for k in ['proj_pace_mean','proj_pace_max','proj_pace_min','proj_pace_std','proj_pace_trend']:
            feats[k] = np.nan

    gaps = [r['pace_gap'] for r in proj if r.get('pace_gap') is not None]
    if gaps:
        feats['proj_gap_mean'] = np.mean(gaps)
        feats['proj_gap_max'] = np.max(gaps)
        feats['proj_gap_min'] = np.min(gaps)
        feats['proj_gap_std'] = np.std(gaps) if len(gaps) > 1 else 0.0
    else:
        for k in ['proj_gap_mean','proj_gap_max','proj_gap_min','proj_gap_std']:
            feats[k] = np.nan

    # Observation-based
    scores = [r['total_points'] for r in obs if r.get('total_points') is not None]
    if scores:
        feats['obs_score_mean'] = np.mean(scores)
        feats['obs_score_max'] = np.max(scores)
        feats['obs_score_last'] = scores[-1]
        feats['obs_score_trend'] = scores[-1] - scores[0] if len(scores) > 1 else 0.0
        feats['obs_n'] = len(scores)
    else:
        for k in ['obs_score_mean','obs_score_max','obs_score_last','obs_score_trend','obs_n']:
            feats[k] = np.nan

    home = [r['home_score'] for r in obs if r.get('home_score') is not None]
    away = [r['away_score'] for r in obs if r.get('away_score') is not None]
    if home and away:
        feats['home_score_last'] = home[-1]
        feats['away_score_last'] = away[-1]
        feats['score_diff_last'] = home[-1] - away[-1]
        feats['total_score_last'] = home[-1] + away[-1]
    else:
        for k in ['home_score_last','away_score_last','score_diff_last','total_score_last']:
            feats[k] = np.nan

    zscores = [r['z_score'] for r in obs if r.get('z_score') is not None]
    if zscores:
        feats['z_mean'] = np.mean(zscores)
        feats['z_max'] = np.max(zscores)
        feats['z_min'] = np.min(zscores)
        feats['z_std'] = np.std(zscores) if len(zscores) > 1 else 0.0
    else:
        for k in ['z_mean','z_max','z_min','z_std']:
            feats[k] = np.nan

    # Progress at last observation
    if obs:
        feats['last_progress'] = obs[-1].get('progress_pct', np.nan)
    elif proj:
        feats['last_progress'] = proj[-1].get('progress_pct', np.nan)
    else:
        feats['last_progress'] = np.nan

    return feats

def prepare_split(con, manifest_path, label):
    manifest = load_manifest(manifest_path)
    rows = []
    for i, m in enumerate(manifest):
        gid = m['game_id']
        proj, obs = fetch_half_data(con, gid, 50.0)
        feats = engineer_features(proj, obs)
        feats['game_id'] = gid
        feats['label'] = label
        feats['classification'] = m['classification']
        feats['first_seen_at'] = m['first_seen_at']
        feats['actual_peak_pct'] = float(m['peak_pct'])
        rows.append(feats)
        if (i + 1) % 50 == 0:
            print(f"  prepared {i+1}/{len(manifest)} {label}", flush=True)
    return pd.DataFrame(rows)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DB)
    ap.add_argument("--out-dir", default=str(BASE / "prepared"))
    args = ap.parse_args()

    con = open_ro(args.db)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Training: positive=1, negative=0
    print("Preparing positive training...", flush=True)
    pos_df = prepare_split(con, BASE / "training" / "positive_manifest.csv", 1)
    print("Preparing negative training...", flush=True)
    neg_df = prepare_split(con, BASE / "training" / "negative_manifest.csv", 0)
    train_df = pd.concat([pos_df, neg_df], ignore_index=True)

    # Validation
    print("Preparing positive validation...", flush=True)
    pos_val_df = prepare_split(con, BASE / "training" / "positive_val_manifest.csv", 1)
    print("Preparing negative validation...", flush=True)
    neg_val_df = prepare_split(con, BASE / "training" / "negative_val_manifest.csv", 0)
    val_df = pd.concat([pos_val_df, neg_val_df], ignore_index=True)

    # Test (no labels revealed yet — store actual_peak_pct separately)
    print("Preparing test...", flush=True)
    test_manifest = load_manifest(BASE / "test" / "test_manifest.csv")
    test_rows = []
    for i, m in enumerate(test_manifest):
        gid = m['game_id']
        proj, obs = fetch_half_data(con, gid, 50.0)
        feats = engineer_features(proj, obs)
        feats['game_id'] = gid
        feats['classification'] = m['classification']
        feats['first_seen_at'] = m['first_seen_at']
        feats['_actual_peak_pct'] = float(m['peak_pct'])  # hidden until evaluation
        test_rows.append(feats)
        if (i + 1) % 200 == 0:
            print(f"  prepared {i+1}/{len(test_manifest)} test", flush=True)
    test_df = pd.DataFrame(test_rows)

    # Save
    train_df.to_parquet(out_dir / "train.parquet", index=False)
    val_df.to_parquet(out_dir / "val.parquet", index=False)
    test_df.to_parquet(out_dir / "test.parquet", index=False)

    # Save feature list
    feature_cols = [c for c in train_df.columns
                    if c not in ('game_id', 'label', 'classification', 'first_seen_at',
                                 'actual_peak_pct', '_actual_peak_pct')]
    (out_dir / "feature_cols.json").write_text(json.dumps(feature_cols, indent=2))

    print(f"Train: {len(train_df)}, Val: {len(val_df)}, Test: {len(test_df)}")
    print(f"Features: {len(feature_cols)}")
    print(f"Saved to {out_dir}")
    con.close()

if __name__ == "__main__":
    main()