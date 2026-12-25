"""Score the val split with the saved V2 model for validation-only threshold selection."""
import json
import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = "/home/ubuntu/blm-opp-research"
sys.path.insert(0, ROOT)
from blm_v4.opportunity_research_v2.patterns_v2 import build_state_codes

RES = "/srv/blm/data/research/predrop_v2"
OBS = os.path.join(RES, "obs_v2.parquet")
ISO = os.path.join(RES, "v2_iso_d3.json")
MODEL = os.path.join(RES, "v2_model_d3.txt")
OUT = os.path.join(RES, "val_scored_v2.parquet")

t0 = time.time()
art = json.load(open(ISO))
features = art["features"]
medians = np.array(art["imputer_medians"], dtype=float)
top_codes = art["top_pattern_codes"]

cols = [
    "obs_id", "gid", "captured_at", "split", "progress_pct", "total_points", "line",
    "over_price", "under_price", "proj", "fair", "mfd", "pace_difference", "actual_pace",
    "required_pace", "line_delta_1", "line_delta_3", "line_delta_5", "line_vol_5",
    "pts_vol_5", "pts_delta_1", "pts_delta_3", "pts_per_prog", "proj_minus_line",
    "fair_minus_line", "mins_since_start", "last_down", "downs_5", "ups_5",
    "drawdown_from_max", "n_prior_obs", "line_change_from_first", "secs_since_prev",
    "market_age_sec", "line_accel_1", "line_rate_1", "over_delta_1", "under_delta_1",
    "quarter_idx", "req_to_actual", "bucket", "final_total", "max_progress",
    "drop_ge_3", "max_drop_rest", "has_future_obs",
]
df = pd.read_parquet(OBS, columns=cols)
df = df[df.split == "val"].copy()
df = df.replace([np.inf, -np.inf], np.nan)
df = df.sort_values(["gid", "captured_at", "obs_id"]).reset_index(drop=True)
print("val rows", len(df), "t", round(time.time() - t0, 1), flush=True)

code, tri, c1, c2, c3, c4 = build_state_codes(df)
df["state_code"] = code
for j, tc in enumerate(top_codes):
    df[f"pat_{j}"] = (tri == tc).astype("int8")
df["pat_any"] = df["tri_code"] if False else 0
df["pat_any"] = (np.isin(tri, top_codes)).astype("int8")

X = df[features].to_numpy(dtype=float)
# impute NaN with medians
inds = np.where(np.isnan(X))
X[inds] = np.take(medians, inds[1])
import lightgbm as lgb

booster = lgb.Booster(model_file=MODEL)
raw = booster.predict(X)
cal = np.interp(raw, np.array(art["X"]), np.array(art["y"]))
df["p_v2_drop3_raw"] = raw
df["p_v2_drop3"] = cal

keep = [
    "obs_id", "gid", "captured_at", "progress_pct", "line", "over_price", "under_price",
    "fair", "proj", "pace_difference", "actual_pace", "required_pace", "line_delta_1",
    "line_vol_5", "market_age_sec", "max_drop_rest", "drop_ge_2", "drop_ge_3", "drop_ge_4",
    "drop_ge_5", "has_future_obs", "bucket", "final_total", "max_progress",
    "drop_ge_2", "p_v2_drop3", "p_v2_drop3_raw",
]
keep = list(dict.fromkeys([c for c in keep if c in df.columns]))
df[keep].to_parquet(OUT, index=False)
print("saved", OUT, len(df), "AUC check:",
      float(__import__("sklearn.metrics", fromlist=["roc_auc_score"]).roc_auc_score(df["drop_ge_3"], cal)),
      "t", round(time.time() - t0, 1), flush=True)
