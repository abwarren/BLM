from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from .config import TCNConfig
from .data import list_games, chronological_split, build_dataset, fit_normalizer
from .baselines import flatten_sequences, train_lightgbm_baseline, train_xgboost_baseline
from .metrics import band_metrics, regression_metrics, timing_error

import lightgbm as lgb
import xgboost as xgb


def regression_baseline(X_train, y_train, X_val, y_val, model_type="lgb"):
    if model_type == "lgb":
        m = lgb.LGBMRegressor(n_estimators=200, learning_rate=0.05, verbose=-1, random_state=42)
        m.fit(X_train, y_train)
        pred = m.predict(X_val)
    else:
        m = xgb.XGBRegressor(n_estimators=200, learning_rate=0.05, random_state=42, tree_method="hist")
        m.fit(X_train, y_train)
        pred = m.predict(X_val)
    return pred


def main():
    cfg = TCNConfig(
        db_path="/srv/blm/data/live/blm_metrics_clean.db",
        out_dir="/home/ubuntu/blm/ml/tcn/runs/benchmark",
        max_games=1200,
        cutoff_progress=0.5,
        max_seq_len=64,
    )
    out_dir = Path(cfg.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    import sqlite3, pandas as pd
    conn = sqlite3.connect(cfg.db_path)
    gdf = pd.read_sql_query("SELECT source_game_id, first_seen_at FROM clean_games ORDER BY first_seen_at LIMIT ?", conn, params=(cfg.max_games,))
    conn.close()
    ids = gdf["source_game_id"].tolist()
    first_seen = dict(zip(gdf["source_game_id"], gdf["first_seen_at"]))
    split = chronological_split(ids, first_seen, (0.7, 0.15, 0.15))

    train_raw, train_labels, train_games = build_dataset(cfg.db_path, split.train, cfg.cutoff_progress, cfg.max_seq_len, 5)
    val_raw, val_labels, val_games = build_dataset(cfg.db_path, split.val, cfg.cutoff_progress, cfg.max_seq_len, 5)

    mean, std = fit_normalizer(train_raw)
    Xtr, yptr, yrr = flatten_sequences(train_raw, train_labels)
    Xva, ypva, yrva = flatten_sequences(val_raw, val_labels)

    # normalize tabular? keep raw
    results = {}
    t0 = time.time()
    # LightGBM band
    lgb_peak, lgb_peak_m = train_lightgbm_baseline(Xtr, yptr, Xva, ypva)
    lgb_runmin, lgb_runmin_m = train_lightgbm_baseline(Xtr, yrr, Xva, yrva)
    results["lightgbm_peak_band"] = lgb_peak_m
    results["lightgbm_runmin_band"] = lgb_runmin_m

    xgb_peak, xgb_peak_m = train_xgboost_baseline(Xtr, yptr, Xva, ypva)
    xgb_runmin, xgb_runmin_m = train_xgboost_baseline(Xtr, yrr, Xva, yrva)
    results["xgboost_peak_band"] = xgb_peak_m
    results["xgboost_runmin_band"] = xgb_runmin_m

    # Regression baselines (timing/magnitude)
    # peak timing
    ptr = np.array([l["peak_progress"] for l in train_labels], dtype=float)
    pvr = np.array([l["peak_progress"] for l in val_labels], dtype=float)
    pmr = np.array([l["peak_value"] for l in train_labels], dtype=float)
    pmv = np.array([l["peak_value"] for l in val_labels], dtype=float)
    rtr = np.array([l["runmin_progress"] for l in train_labels], dtype=float)
    rvr = np.array([l["runmin_progress"] for l in val_labels], dtype=float)
    rmr = np.array([l["runmin_value"] for l in train_labels], dtype=float)
    rmv = np.array([l["runmin_value"] for l in val_labels], dtype=float)

    for name in ["lgb", "xgb"]:
        pt_pred = regression_baseline(Xtr, ptr, Xva, pvr, "lgb" if name == "lgb" else "xgb")
        pm_pred = regression_baseline(Xtr, pmr, Xva, pmv, "lgb" if name == "lgb" else "xgb")
        rt_pred = regression_baseline(Xtr, rtr, Xva, rvr, "lgb" if name == "lgb" else "xgb")
        rm_pred = regression_baseline(Xtr, rmr, Xva, rmv, "lgb" if name == "lgb" else "xgb")
        results[f"{name}_peak_timing_mae"] = float(np.mean(np.abs(pvr - pt_pred)))
        results[f"{name}_peak_mag_mae"] = float(np.mean(np.abs(pmv - pm_pred)))
        results[f"{name}_runmin_timing_mae"] = float(np.mean(np.abs(rvr - rt_pred)))
        results[f"{name}_runmin_mag_mae"] = float(np.mean(np.abs(rmv - rm_pred)))

    results["time_s"] = round(time.time() - t0, 1)
    results["n_train"] = len(train_games)
    results["n_val"] = len(val_games)
    (out_dir / "benchmark_results.json").write_text(json.dumps(results, indent=2))
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()