from __future__ import annotations

import sqlite3
import math
from typing import List, Dict, Tuple, Optional
from dataclasses import dataclass

import numpy as np
import pandas as pd

FEATURE_COLS = [
    "progress_pct",
    "home_score",
    "away_score",
    "total_points",
    "score_diff",
    "elapsed_game_minutes",
    "remaining_game_minutes",
    "total_game_minutes",
    "actual_pts_per_min",
    "required_pts_per_min",
    "pace_difference",
    "live_total_line",
    "projected_final_total",
    "fair_total",
    "market_fair_difference",
    "over_price",
    "under_price",
]


@dataclass
class GameSplit:
    train: List[str]
    val: List[str]
    test: List[str]


def connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def list_games(db_path: str) -> pd.DataFrame:
    conn = connect(db_path)
    df = pd.read_sql_query(
        "SELECT source_game_id, classification, first_seen_at, last_seen_at, "
        "final_home, final_away, final_total, final_result_status "
        "FROM clean_games", conn)
    conn.close()
    df = df.sort_values("first_seen_at").reset_index(drop=True)
    return df


def load_game_rows(db_path: str, game_id: str) -> pd.DataFrame:
    conn = connect(db_path)
    df = pd.read_sql_query(
        "SELECT * FROM clean_observations WHERE source_game_id = ? "
        "AND status = 'VALID' AND captured_at IS NOT NULL "
        "ORDER BY captured_at, id", conn, params=(game_id,))
    conn.close()
    # Dedup rule: keep earliest row by id for identical observation snapshots.
    dup_cols = [c for c in ["captured_at","progress_pct","live_total_line","home_score","away_score"] if c in df.columns]
    if dup_cols:
        df = df.drop_duplicates(subset=dup_cols, keep="first")
    return df


def compute_labels(rows: pd.DataFrame) -> Optional[Dict]:
    # Use rows with non-null live_total_line, non-null progress_pct, terminal==0
    valid = rows[(rows["live_total_line"].notna()) &
                 (rows["progress_pct"].notna()) &
                 (rows["terminal"].fillna(0) == 0)].copy()
    if len(valid) < 3:
        return None
    progress = valid["progress_pct"].to_numpy(dtype=float)
    lines = valid["live_total_line"].to_numpy(dtype=float)
    peak_idx = int(np.argmax(lines))  # first max (ties -> earliest)
    runmin_idx = int(np.argmin(lines))  # first min
    peak_progress = float(progress[peak_idx])
    runmin_progress = float(progress[runmin_idx])
    peak_value = float(lines[peak_idx])
    runmin_value = float(lines[runmin_idx])
    peak_band = int(min(9, max(0, math.floor(peak_progress / 10.0))))
    runmin_band = int(min(9, max(0, math.floor(runmin_progress / 10.0))))
    return {
        "peak_progress": peak_progress,
        "runmin_progress": runmin_progress,
        "peak_value": peak_value,
        "runmin_value": runmin_value,
        "peak_band": peak_band,
        "runmin_band": runmin_band,
    }


def build_features(rows: pd.DataFrame) -> pd.DataFrame:
    df = rows.copy()
    if "score_diff" not in df.columns:
        df["score_diff"] = df["home_score"].fillna(0) - df["away_score"].fillna(0)
    for col in FEATURE_COLS:
        if col not in df.columns:
            df[col] = np.nan
    return df[FEATURE_COLS]


def make_sequence(db_path: str, game_id: str, cutoff_progress: float,
                  min_valid_rows: int) -> Optional[Tuple[np.ndarray, Dict]]:
    rows = load_game_rows(db_path, game_id)
    if rows.empty:
        return None
    labels = compute_labels(rows)
    if labels is None:
        return None
    # Feature rows up to cutoff, with non-null progress
    valid = rows[(rows["progress_pct"].notna()) &
                 (rows["terminal"].fillna(0) == 0)].copy()
    valid = valid[valid["progress_pct"] <= cutoff_progress * 100.0]
    if len(valid) < min_valid_rows:
        return None
    valid = valid.sort_values("captured_at").reset_index(drop=True)
    feat_df = build_features(valid)
    # Ensure live_total_line present; drop rows where it is null? keep but nan
    seq = feat_df.to_numpy(dtype=np.float32)
    return seq, labels


def chronological_split(game_ids: List[str], first_seen: Dict[str, str],
                        ratios: Tuple[float, float, float] = (0.7, 0.15, 0.15)
                        ) -> GameSplit:
    ordered = sorted(game_ids, key=lambda g: first_seen.get(g, ""))
    n = len(ordered)
    n_train = int(n * ratios[0])
    n_val = int(n * ratios[1])
    train = ordered[:n_train]
    val = ordered[n_train:n_train + n_val]
    test = ordered[n_train + n_val:]
    return GameSplit(train=train, val=val, test=test)


def fit_normalizer(sequences: List[np.ndarray]) -> Tuple[np.ndarray, np.ndarray]:
    if not sequences:
        return np.zeros(len(FEATURE_COLS), dtype=np.float32), np.ones(len(FEATURE_COLS), dtype=np.float32)
    all_vals = np.concatenate(sequences, axis=0)
    mean = np.nanmean(all_vals, axis=0)
    std = np.nanstd(all_vals, axis=0)
    std = np.where(std < 1e-6, 1.0, std)
    mean = np.where(np.isnan(mean), 0.0, mean)
    return mean.astype(np.float32), std.astype(np.float32)


def normalize_sequence(seq: np.ndarray, mean: np.ndarray, std: np.ndarray) -> np.ndarray:
    out = (seq - mean) / std
    out = np.where(np.isnan(out), 0.0, out)
    return out.astype(np.float32)


def pad_sequences(sequences: List[np.ndarray], max_len: int) -> Tuple[np.ndarray, np.ndarray]:
    n = len(sequences)
    n_feat = sequences[0].shape[1] if sequences else len(FEATURE_COLS)
    X = np.zeros((n, max_len, n_feat), dtype=np.float32)
    lengths = np.zeros(n, dtype=np.int64)
    for i, seq in enumerate(sequences):
        L = min(len(seq), max_len)
        X[i, :L] = seq[:L]
        lengths[i] = L
    return X, lengths


def build_dataset(db_path: str, game_ids: List[str], cutoff_progress: float,
                  max_seq_len: int, min_valid_rows: int
                  ) -> Tuple[np.ndarray, np.ndarray, List[Dict], List[str]]:
    seqs_raw = []
    labels = []
    used_games = []
    for gid in game_ids:
        res = make_sequence(db_path, gid, cutoff_progress, min_valid_rows)
        if res is None:
            continue
        seq, lab = res
        if len(seq) == 0:
            continue
        seqs_raw.append(seq)
        labels.append(lab)
        used_games.append(gid)
    if not seqs_raw:
        empty = np.zeros((0, max_seq_len, len(FEATURE_COLS)), dtype=np.float32)
        return empty, np.zeros(0, dtype=np.int64), [], []
    return seqs_raw, labels, used_games


def to_tensors(seqs_raw, labels, mean, std, max_seq_len):
    import torch
    norm_seqs = [normalize_sequence(s, mean, std) for s in seqs_raw]
    X, lengths = pad_sequences(norm_seqs, max_seq_len)
    # labels arrays
    peak_band = np.array([l["peak_band"] for l in labels], dtype=np.int64)
    runmin_band = np.array([l["runmin_band"] for l in labels], dtype=np.int64)
    peak_timing = np.array([l["peak_progress"] for l in labels], dtype=np.float32) / 100.0
    runmin_timing = np.array([l["runmin_progress"] for l in labels], dtype=np.float32) / 100.0
    peak_mag = np.array([l["peak_value"] for l in labels], dtype=np.float32) / 200.0
    runmin_mag = np.array([l["runmin_value"] for l in labels], dtype=np.float32) / 200.0
    X_t = torch.from_numpy(X).permute(0, 2, 1).contiguous()  # (B, C, T)
    return X_t, torch.from_numpy(lengths), {
        "peak_band": torch.from_numpy(peak_band),
        "runmin_band": torch.from_numpy(runmin_band),
        "peak_timing": torch.from_numpy(peak_timing),
        "runmin_timing": torch.from_numpy(runmin_timing),
        "peak_mag": torch.from_numpy(peak_mag),
        "runmin_mag": torch.from_numpy(runmin_mag),
    }