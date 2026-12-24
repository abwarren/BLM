"""Time-aware BLM Statistical Knowledge Layer for Second-Half Peak V2.

All historical statistics are computed only from games that ended before the
query game started (last_seen_at < first_seen_at). No future outcome is used.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

KNOWLEDGE_FEATURES = [
    "hist_n_games",
    "hist_increment_mean",
    "hist_increment_std",
    "hist_increment_p25",
    "hist_increment_median",
    "hist_increment_p75",
    "hist_peak_progress_mean",
    "hist_halftime_total_mean",
    "hist_volatility_mean",
    "hist_bucket_n",
    "hist_bucket_increment_mean",
    "hist_bucket_increment_std",
    "comp_k_increment_mean",
    "comp_k_peak_progress_mean",
    "comp_k_n",
]
# Stable knowledge features used in the V2 model. Raw global history counts and
# slowly drifting global stats are excluded because they shift over time and
# cause tree models to extrapolate poorly on later games.
MODEL_KNOWLEDGE_FEATURES = [
    "comp_k_increment_mean",
    "comp_k_peak_progress_mean",
    "hist_bucket_increment_mean",
    "hist_bucket_increment_std",
    "hist_increment_median",
    "hist_peak_progress_mean",
    "hist_halftime_total_mean",
]


COMP_FEATURES = [
    "halftime_total", "first_half_rate", "recent_momentum",
    "imbalance", "volatility", "market_total_at_halftime",
]
COMP_SCALES = np.array([20.0, 2.0, 2.0, 10.0, 2.0, 20.0], dtype=float)


def _bucket_values(halftime_total: np.ndarray) -> np.ndarray:
    ht = np.asarray(halftime_total, dtype=float)
    out = np.full(ht.shape, 3, dtype=np.int8)
    out[ht < 80] = 0
    out[(ht >= 80) & (ht < 100)] = 1
    out[(ht >= 100) & (ht < 120)] = 2
    return out


def _comp_vectors(df: pd.DataFrame) -> np.ndarray:
    n = len(df)
    X = np.zeros((n, len(COMP_FEATURES)), dtype=np.float32)
    for j, c in enumerate(COMP_FEATURES):
        if c in df.columns:
            v = pd.to_numeric(df[c], errors="coerce").to_numpy(dtype=float)
            v = np.where(np.isnan(v), 0.0, v)
            X[:, j] = (v / COMP_SCALES[j]).astype(np.float32)
    return X


def build_knowledge_features(df: pd.DataFrame, max_pool: int = 500, k: int = 25) -> pd.DataFrame:
    """Return KNOWLEDGE_FEATURES aligned to df's current row order.

    Requires columns: game_id, first_seen_at, last_seen_at, halftime_total,
    second_half_peak_increment, peak_progress, volatility, and COMP_FEATURES.
    """
    n = len(df)
    out = pd.DataFrame(np.full((n, len(KNOWLEDGE_FEATURES)), np.nan), columns=KNOWLEDGE_FEATURES)
    if n == 0:
        return out
    first_ns = pd.to_datetime(df["first_seen_at"], utc=True).astype("int64").to_numpy()
    last_ns = pd.to_datetime(df["last_seen_at"], utc=True).astype("int64").to_numpy()
    inc = pd.to_numeric(df["second_half_peak_increment"], errors="coerce").to_numpy(dtype=float)
    peak_prog = pd.to_numeric(df["peak_progress"], errors="coerce").to_numpy(dtype=float)
    ht = pd.to_numeric(df["halftime_total"], errors="coerce").to_numpy(dtype=float)
    vol = pd.to_numeric(df["volatility"], errors="coerce").to_numpy(dtype=float)
    buckets = _bucket_values(ht)
    Xc = _comp_vectors(df)
    order_first = np.argsort(first_ns, kind="stable")
    order_last = np.argsort(last_ns, kind="stable")

    # running global sums
    g_n = 0
    g_inc_sum = 0.0
    g_inc_sq = 0.0
    g_prog_sum = 0.0
    g_ht_sum = 0.0
    g_vol_sum = 0.0
    # bucket sums: 4 buckets
    b_n = np.zeros(4, dtype=np.int64)
    b_sum = np.zeros(4, dtype=float)
    b_sq = np.zeros(4, dtype=float)
    # rolling pool (last max_pool eligible games by last_seen_at)
    pool_ids: List[int] = []
    pool_X = np.zeros((max_pool, len(COMP_FEATURES)), dtype=np.float32)
    pool_inc = np.zeros(max_pool, dtype=float)
    pool_prog = np.zeros(max_pool, dtype=float)
    pool_count = 0
    pool_pos = 0

    ptr = 0
    for idx in order_first:
        cur_first = first_ns[idx]
        # add all reference games that ended before the current game started
        while ptr < n and last_ns[order_last[ptr]] < cur_first:
            ref = int(order_last[ptr]); ptr += 1
            if ref == int(idx):
                continue
            r_inc = inc[ref]
            if not np.isnan(r_inc):
                g_n += 1
                g_inc_sum += r_inc
                g_inc_sq += r_inc * r_inc
                b = buckets[ref]
                b_n[b] += 1
                b_sum[b] += r_inc
                b_sq[b] += r_inc * r_inc
                # pool
                pool_X[pool_pos] = Xc[ref]
                pool_inc[pool_pos] = r_inc
                pool_prog[pool_pos] = peak_prog[ref] if not np.isnan(peak_prog[ref]) else 0.0
                pool_pos = (pool_pos + 1) % max_pool
                pool_count = min(pool_count + 1, max_pool)
            if not np.isnan(peak_prog[ref]):
                g_prog_sum += peak_prog[ref]
            if not np.isnan(ht[ref]):
                g_ht_sum += ht[ref]
            if not np.isnan(vol[ref]):
                g_vol_sum += vol[ref]

        if g_n > 0:
            mean = g_inc_sum / g_n
            var = max(g_inc_sq / g_n - mean * mean, 0.0)
            out.iat[idx, 0] = float(g_n)
            out.iat[idx, 1] = float(mean)
            out.iat[idx, 2] = float(np.sqrt(var))
            out.iat[idx, 6] = float(g_prog_sum / g_n)
            out.iat[idx, 7] = float(g_ht_sum / g_n)
            out.iat[idx, 8] = float(g_vol_sum / g_n)
        # rolling distribution quantiles from pool (prior games only)
        if pool_count > 0:
            vals = pool_inc[:pool_count]
            q25, q50, q75 = np.percentile(vals, [25, 50, 75])
            out.iat[idx, 3] = float(q25)
            out.iat[idx, 4] = float(q50)
            out.iat[idx, 5] = float(q75)
        b = buckets[idx]
        if b_n[b] > 0:
            bmean = b_sum[b] / b_n[b]
            bvar = max(b_sq[b] / b_n[b] - bmean * bmean, 0.0)
            out.iat[idx, 9] = float(b_n[b])
            out.iat[idx, 10] = float(bmean)
            out.iat[idx, 11] = float(np.sqrt(bvar))
        # comparable prior games (k nearest in rolling pool)
        if pool_count > 0:
            pp = pool_count
            if pool_count >= max_pool:
                # pool_X is full and circular; all rows valid after wrap
                pass
            dist = np.sum((pool_X[:pp] - Xc[idx]) ** 2, axis=1)
            kk = min(k, pp)
            nearest = np.argpartition(dist, kk - 1)[:kk]
            out.iat[idx, 12] = float(np.mean(pool_inc[nearest]))
            out.iat[idx, 13] = float(np.mean(pool_prog[nearest]))
            out.iat[idx, 14] = float(kk)
    return out


def _safe_num(v):
    return None if pd.isna(v) else float(v)


def retrieve_comparables(df: pd.DataFrame, game_id, k: int = 10, max_pool: int = 500):
    """Return prior comparable games for one query game.

    Only games with last_seen_at < query first_seen_at are eligible. The query
    game itself is excluded. Distances use the same features and scales as
    build_knowledge_features. This function does not use the query game outcome.
    The returned outcome fields are for inspection only, never for features.
    """
    n = len(df)
    ids = df["game_id"].astype(str).to_numpy()
    matches = np.where(ids == str(game_id))[0]
    if len(matches) == 0:
        raise ValueError(f"game_id not found: {game_id}")
    qidx = int(matches[0])
    first_ns = pd.to_datetime(df["first_seen_at"], utc=True).astype("int64").to_numpy()
    last_ns = pd.to_datetime(df["last_seen_at"], utc=True).astype("int64").to_numpy()
    eligible = np.where((last_ns < first_ns[qidx]) & (np.arange(n) != qidx))[0]
    query = {
        "game_id": str(df.iloc[qidx]["game_id"]),
        "first_seen_at": str(df.iloc[qidx]["first_seen_at"]),
        "last_seen_at": str(df.iloc[qidx]["last_seen_at"]),
        "halftime_total": _safe_num(df.iloc[qidx].get("halftime_total")),
        "q1_points": _safe_num(df.iloc[qidx].get("q1_points")),
        "q2_points": _safe_num(df.iloc[qidx].get("q2_points")),
        "first_half_rate": _safe_num(df.iloc[qidx].get("first_half_rate")),
        "recent_momentum": _safe_num(df.iloc[qidx].get("recent_momentum")),
        "imbalance": _safe_num(df.iloc[qidx].get("imbalance")),
        "volatility": _safe_num(df.iloc[qidx].get("volatility")),
        "market_total_at_halftime": _safe_num(df.iloc[qidx].get("market_total_at_halftime")),
    }
    if len(eligible) == 0:
        return {"query": query, "n_eligible_prior_games": 0, "comparables": []}
    order = np.argsort(last_ns[eligible], kind="stable")
    pool_idx = eligible[order[-max_pool:]] if len(eligible) > max_pool else eligible[order]
    Xc = _comp_vectors(df)
    dist = np.sum((Xc[pool_idx] - Xc[qidx]) ** 2, axis=1)
    kk = min(int(k), len(pool_idx))
    nearest = np.argsort(dist, kind="stable")[:kk]
    comps = []
    for pos in nearest:
        r = int(pool_idx[pos])
        row = df.iloc[r]
        comps.append({
            "game_id": str(row["game_id"]),
            "first_seen_at": str(row["first_seen_at"]),
            "last_seen_at": str(row["last_seen_at"]),
            "distance": float(dist[pos]),
            "halftime_total": _safe_num(row.get("halftime_total")),
            "q1_points": _safe_num(row.get("q1_points")),
            "q2_points": _safe_num(row.get("q2_points")),
            "first_half_rate": _safe_num(row.get("first_half_rate")),
            "recent_momentum": _safe_num(row.get("recent_momentum")),
            "imbalance": _safe_num(row.get("imbalance")),
            "volatility": _safe_num(row.get("volatility")),
            "market_total_at_halftime": _safe_num(row.get("market_total_at_halftime")),
            "second_half_peak": _safe_num(row.get("second_half_peak")),
            "second_half_peak_increment": _safe_num(row.get("second_half_peak_increment")),
            "peak_period": None if pd.isna(row.get("peak_period")) else str(row.get("peak_period")),
            "peak_progress": _safe_num(row.get("peak_progress")),
        })
    return {"query": query, "n_eligible_prior_games": int(len(eligible)), "comparables": comps}


if __name__ == "__main__":
    import argparse
    import json
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="/home/ubuntu/blm/ml/second_half_peak/runs/dataset_all.csv")
    ap.add_argument("--out", default="/home/ubuntu/blm/ml/second_half_peak/runs/dataset_all_v2.csv")
    ap.add_argument("--retrieve-game-id", default=None)
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--rag-query", default="comparable prior games halftime")
    args = ap.parse_args()
    df = pd.read_csv(args.data)
    if args.retrieve_game_id is not None:
        res = retrieve_comparables(df, args.retrieve_game_id, k=args.k)
        rag_chunks = []
        try:
            from .rag import DEFAULT_KB, retrieve as rag_retrieve
            rag_chunks = rag_retrieve(DEFAULT_KB, args.rag_query, top_k=3)
        except Exception as exc:
            rag_chunks = [{"error": str(exc)}]
        print(json.dumps({"comparables": res, "rag_methodology": rag_chunks}, indent=2, default=str))
        raise SystemExit(0)
    kf = build_knowledge_features(df)
    out = pd.concat([df.reset_index(drop=True), kf.reset_index(drop=True)], axis=1)
    out.to_csv(args.out, index=False)
    print("wrote", args.out, out.shape)
    print(out[KNOWLEDGE_FEATURES].describe().round(2).to_string())
