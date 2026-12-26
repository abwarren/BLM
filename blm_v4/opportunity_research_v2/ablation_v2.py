"""Ablation: V2 drop3 model with/without cadence and pattern features (research only)."""
import json
import os
import sys
import time

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

ROOT = "/home/ubuntu/blm-opp-research"
sys.path.insert(0, ROOT)
from blm_v4.opportunity_research_v2.patterns_v2 import build_state_codes, sample_per_bin

RES = "/srv/blm/data/research/predrop_v2"
OBS = os.path.join(RES, "obs_v2.parquet")
ISO = os.path.join(RES, "v2_iso_d3.json")
OUT = os.path.join(ROOT, "docs/analysis/PREDROP_V2_ABLATION.json")
T0 = time.time()


def log(*a):
    print("[%5.1fs]" % (time.time() - T0), *a, flush=True)


def main():
    art = json.load(open(ISO))
    full_feats = art["features"]
    top_codes = art["top_pattern_codes"]
    cadence = ["market_age_sec", "secs_since_prev", "n_prior_obs", "mins_since_start"]
    pattern_feats = [f"pat_{j}" for j in range(len(top_codes))] + ["pat_any", "state_code"]

    cols = [
        "obs_id", "gid", "captured_at", "split", "progress_pct", "total_points", "line",
        "over_price", "under_price", "proj", "fair", "mfd", "pace_difference", "actual_pace",
        "required_pace", "line_delta_1", "line_delta_3", "line_delta_5", "line_vol_5",
        "pts_vol_5", "pts_delta_1", "pts_delta_3", "pts_per_prog", "proj_minus_line",
        "fair_minus_line", "mins_since_start", "last_down", "downs_5", "ups_5",
        "drawdown_from_max", "n_prior_obs", "line_change_from_first", "secs_since_prev",
        "market_age_sec", "line_accel_1", "line_rate_1", "over_delta_1", "under_delta_1",
        "quarter_idx", "req_to_actual", "bucket", "drop_ge_3",
    ]
    df = pd.read_parquet(OBS, columns=cols)
    df = df.replace([np.inf, -np.inf], np.nan)
    df = df.sort_values(["gid", "captured_at", "obs_id"]).reset_index(drop=True)
    code, tri, *_ = build_state_codes(df)
    df["state_code"] = code
    for j, tc in enumerate(top_codes):
        df[f"pat_{j}"] = (tri == tc).astype("int8")
    df["pat_any"] = np.isin(tri, top_codes).astype("int8")
    log("loaded/features", len(df))

    tr = sample_per_bin(df[df.split == "train"])
    va = sample_per_bin(df[df.split == "val"])
    te = df[df.split == "test"]
    log("samples", len(tr), len(va), len(te))

    feature_sets = {
        "full": full_feats,
        "no_cadence": [f for f in full_feats if f not in cadence],
        "no_pattern_features": [f for f in full_feats if f not in pattern_feats],
        "no_cadence_no_patterns": [f for f in full_feats if f not in cadence and f not in pattern_feats],
        "v1_21_features": [
            "progress_pct", "line", "total_points", "proj", "fair", "pace_difference",
            "line_delta_1", "line_delta_3", "line_delta_5", "line_vol_5", "pts_vol_5",
            "pts_per_prog", "proj_minus_line", "fair_minus_line", "mins_since_start",
            "last_down", "downs_5", "ups_5", "drawdown_from_max", "pts_delta_1", "n_prior_obs",
        ],
    }
    ytr = tr["drop_ge_3"].astype(int).to_numpy()
    yva = va["drop_ge_3"].astype(int).to_numpy()
    yte = te["drop_ge_3"].astype(int).to_numpy()
    med = np.nanmedian(tr[full_feats].to_numpy(dtype=float), axis=0)
    out = {}
    for name, feats in feature_sets.items():
        # impute with train medians aligned to full_feats positions
        idx = [full_feats.index(f) for f in feats]
        Xtr = tr[feats].to_numpy(dtype=float)
        Xva = va[feats].to_numpy(dtype=float)
        Xte = te[feats].to_numpy(dtype=float)
        for X in (Xtr, Xva, Xte):
            inds = np.where(np.isnan(X))
            X[inds] = med[idx][inds[1]]
        model = lgb.LGBMClassifier(
            n_estimators=500, learning_rate=0.05, num_leaves=63, min_child_samples=50,
            subsample=0.9, colsample_bytree=0.9, random_state=42, verbose=-1,
        )
        model.fit(Xtr, ytr, eval_set=[(Xva, yva)], eval_metric="binary_logloss",
                  callbacks=[lgb.early_stopping(50, verbose=False)])
        pte = model.predict_proba(Xte)[:, 1]
        pva = model.predict_proba(Xva)[:, 1]
        out[name] = {
            "n_features": len(feats),
            "val_auc": float(roc_auc_score(yva, pva)),
            "test_auc": float(roc_auc_score(yte, pte)),
            "test_pr_auc": float(average_precision_score(yte, pte)),
            "test_brier": float(brier_score_loss(yte, pte)),
            "best_iteration": int(model.best_iteration_ or 0),
        }
        log(name, out[name])
    with open(OUT, "w") as f:
        json.dump({"target": "drop_ge_3", "results": out, "note": "LightGBM ablation on identical train/val/test samples; no test-based tuning."}, f, indent=2)
    log("wrote", OUT)


if __name__ == "__main__":
    main()
