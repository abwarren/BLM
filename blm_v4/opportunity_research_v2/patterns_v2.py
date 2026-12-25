"""Pre-Drop Pattern Recognition V2 (research only).

Loads the saved V2 dataset, mines chronological state-sequence patterns on the
train split, fits progress-aware baselines + V1-feature + V2 pattern models,
and evaluates on chronological val/test splits. No threshold tuning on test.

Outputs:
  docs/analysis/PREDROP_V2_METRICS.json
  docs/analysis/PREDROP_PATTERN_CATALOGUE_V2.csv
  /srv/blm/data/research/predrop_v2/test_scored_v2.parquet
  /srv/blm/data/research/predrop_v2/v2_model_d3.txt
  /srv/blm/data/research/predrop_v2/v2_iso_d3.json
"""
import json
import math
import os
import time

import lightgbm as lgb
import numpy as np
import pandas as pd
from scipy.stats import norm
from sklearn.impute import SimpleImputer
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score, precision_recall_fscore_support

ROOT = "/home/ubuntu/blm-opp-research"
RES = "/srv/blm/data/research/predrop_v2"
OUT_JSON = os.path.join(ROOT, "docs/analysis/PREDROP_V2_METRICS.json")
OUT_CAT = os.path.join(ROOT, "docs/analysis/PREDROP_PATTERN_CATALOGUE_V2.csv")
OBS = os.path.join(RES, "obs_v2.parquet")
CUTOFF = 92.0
MAGS = [2, 3, 4, 5]
PRIMARY = 3
MIN_SUPPORT_TRAIN = 500
N_PATTERN_FEATURES = 30
T0 = time.time()


def log(*a):
    print("[%6.1fs]" % (time.time() - T0), *a, flush=True)


def wilson_lo(k, n, z=1.96):
    if n <= 0:
        return 0.0
    p = k / n
    den = 1 + z * z / n
    c = p + z * z / (2 * n)
    m = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    return (c - m) / den


def bh_qvalues(pvals):
    p = np.asarray(pvals, dtype=float)
    n = len(p)
    if n == 0:
        return p
    order = np.argsort(p)
    ranked = p[order] * n / np.arange(1, n + 1)
    ranked = np.minimum.accumulate(ranked[::-1])[::-1]
    q = np.empty(n)
    q[order] = np.minimum(ranked, 1.0)
    return q


def state_components(df):
    dl = df["line_delta_1"].to_numpy(dtype=float)
    c1 = np.where(np.isnan(dl) | (np.abs(dl) <= 0.5), 0, np.where(dl < -0.5, 1, 2))  # flat/down/up
    pdv = df["pace_difference"].to_numpy(dtype=float)
    c2 = np.where(np.isnan(pdv), 0, np.where(pdv < 0, 1, 2))  # na, actual<required, actual>=required
    pml = df["proj_minus_line"].to_numpy(dtype=float)
    c3 = np.where(np.isnan(pml), 0, np.where(pml < -2, 1, np.where(pml > 2, 2, 3)))  # na,below,near,above
    d5 = df["downs_5"].to_numpy(dtype=float)
    c4 = (d5 >= 3).astype(int)  # manydowns
    return c1, c2, c3, c4


def tok_label(c1, c2, c3, c4):
    l1 = ["lineflat/na", "linedown", "lineup"][int(c1)]
    l2 = ["paceNA", "pacelow", "pacehigh"][int(c2)]
    l3 = ["projNA", "projbelow", "projnear", "projabove"][int(c3)]
    l4 = ["fewdowns", "manydowns"][int(c4)]
    return "|".join([l1, l2, l3, l4])


def build_state_codes(df):
    c1, c2, c3, c4 = state_components(df)
    code = (((c1 * 3 + c2) * 4 + c3) * 2 + c4).astype(np.int64)
    s = pd.Series(code, index=df.index)
    g = df["gid"]
    p1 = s.groupby(g, sort=False).shift(1)
    p2 = s.groupby(g, sort=False).shift(2)
    tri = ((p2 * 72 + p1) * 72 + s)
    tri = tri.where(p1.notna() & p2.notna(), -1).astype(np.int64)
    return code, tri.to_numpy(), c1, c2, c3, c4


def sample_per_bin(df, binw=4.0):
    b = (df["progress_pct"] // binw).astype("int16")
    tmp = df.assign(_b=b)
    keep = ~tmp.duplicated(subset=["gid", "_b"], keep="first")
    return df.loc[keep.to_numpy()].copy()


def available_proba(y, p):
    try:
        return float(roc_auc_score(y, p)) if len(np.unique(y)) > 1 else None
    except Exception:
        return None


def eval_probs(y, p, threshold=None):
    y = np.asarray(y).astype(int)
    p = np.asarray(p, dtype=float)
    out = {"n": int(len(y)), "base_rate": float(y.mean()) if len(y) else None}
    out["auc"] = available_proba(y, p)
    out["pr_auc"] = float(average_precision_score(y, p)) if len(np.unique(y)) > 1 else None
    out["brier"] = float(brier_score_loss(y, p)) if len(y) else None
    if threshold is None:
        threshold = 0.5
    pred = (p >= threshold).astype(int)
    prec, rec, f1, _ = precision_recall_fscore_support(y, pred, average="binary", zero_division=0)
    tn = int(((pred == 0) & (y == 0)).sum())
    fp = int(((pred == 1) & (y == 0)).sum())
    out.update(
        {
            "threshold": float(threshold),
            "precision": float(prec),
            "recall": float(rec),
            "f1": float(f1),
            "fpr": float(fp / (fp + tn)) if (fp + tn) else 0.0,
            "pred_pos_rate": float(pred.mean()),
            "tp": int(((pred == 1) & (y == 1)).sum()),
            "fp": fp,
            "tn": tn,
            "fn": int(((pred == 0) & (y == 1)).sum()),
        }
    )
    return out


def ece(y, p, bins=10):
    y = np.asarray(y, dtype=float)
    p = np.asarray(p, dtype=float)
    edges = np.linspace(0, 1, bins + 1)
    tot = len(y)
    e = 0.0
    for i in range(bins):
        m = (p >= edges[i]) & (p < edges[i + 1]) if i < bins - 1 else (p >= edges[i]) & (p <= edges[i + 1])
        if m.sum() > 0:
            e += (m.sum() / tot) * abs(y[m].mean() - p[m].mean())
    return float(e)


def threshold_for_recall(y, p, target=0.7):
    y = np.asarray(y).astype(int)
    p = np.asarray(p, dtype=float)
    order = np.argsort(-p)
    ys = y[order]
    tp = np.cumsum(ys)
    fp = np.cumsum(1 - ys)
    rec = tp / max(1, ys.sum())
    idx = int(np.argmin(np.abs(rec - target)))
    return float(p[order][idx])


def threshold_for_f1(y, p):
    y = np.asarray(y).astype(int)
    p = np.asarray(p, dtype=float)
    best_t, best_f1 = 0.5, -1
    for q in np.linspace(0.02, 0.98, 97):
        t = float(np.quantile(p, q))
        pred = (p >= t).astype(int)
        tp = ((pred == 1) & (y == 1)).sum()
        fp = ((pred == 1) & (y == 0)).sum()
        fn = ((pred == 0) & (y == 1)).sum()
        f1 = 2 * tp / max(1, 2 * tp + fp + fn)
        if f1 > best_f1:
            best_f1, best_t = f1, t
    return best_t


def reliability_table(y, p, bins=10):
    edges = np.linspace(0, 1, bins + 1)
    rows = []
    for i in range(bins):
        m = (p >= edges[i]) & (p < edges[i + 1]) if i < bins - 1 else (p >= edges[i]) & (p <= edges[i + 1])
        if m.sum() > 0:
            rows.append(
                {
                    "bin": f"{edges[i]:.1f}-{edges[i+1]:.1f}",
                    "n": int(m.sum()),
                    "pred_mean": float(p[m].mean()),
                    "actual_rate": float(np.asarray(y)[m].mean()),
                }
            )
    return rows


def main():
    df = pd.read_parquet(OBS)
    log("loaded", df.shape)
    df = df.sort_values(["gid", "captured_at", "obs_id"]).reset_index(drop=True)
    fcols = df.select_dtypes(include=["float64", "float32"]).columns
    df[fcols] = df[fcols].replace([np.inf, -np.inf], np.nan)

    # state / sequence codes on full sequence
    code, tri, c1, c2, c3, c4 = build_state_codes(df)
    df["state_code"] = code.astype("int16")
    df["tri_code"] = tri
    # progress-bucket baseline rates from train (progress-only expectation)
    train_mask = (df["split"] == "train").to_numpy()
    bucket_rates = {}
    for D in MAGS:
        bucket_rates[D] = (
            df.loc[train_mask].groupby("bucket")[f"drop_ge_{D}"].mean().to_dict()
        )
    for D in MAGS:
        df[f"exp_prog_{D}"] = df["bucket"].map(bucket_rates[D]).astype("float32")

    # ---------------- pattern mining on train (full train observations) ----------------
    log("mining patterns on train...")
    tr = df[df["split"] == "train"]
    tr_valid = tr[tr["tri_code"] >= 0]
    g = tr_valid.groupby("tri_code", sort=False)
    stats = g.agg(
        n=("drop_ge_3", "size"),
        drops=("drop_ge_3", "sum"),
        exp=("exp_prog_3", "sum"),
        exp2=("exp_prog_3", "mean"),
    )
    stats = stats[stats["n"] >= MIN_SUPPORT_TRAIN].copy()
    stats["precision"] = stats["drops"] / stats["n"]
    stats["exp_progress"] = stats["exp"] / stats["n"]
    stats["lift_vs_progress"] = stats["precision"] - stats["exp_progress"]
    stats["base_rate_train"] = float(tr["drop_ge_3"].mean())
    stats["lift_vs_base"] = stats["precision"] - stats["base_rate_train"]
    stats["wilson_lo"] = [wilson_lo(int(k), int(n)) for k, n in zip(stats["drops"], stats["n"])]
    # one-sided binomial-ish z test against progress expectation (normal approximation)
    p0 = np.clip(stats["exp_progress"].to_numpy(), 1e-6, 1 - 1e-6)
    obs = stats["drops"].to_numpy()
    n = stats["n"].to_numpy()
    z = (obs - n * p0) / np.sqrt(n * p0 * (1 - p0))
    pv = norm.sf(z)
    stats["p_value"] = pv
    stats["q_value_bh"] = bh_qvalues(pv)
    log("train patterns with support >= %d: %d" % (MIN_SUPPORT_TRAIN, len(stats)))

    # decode token strings for catalogue (all possible state codes)
    state_label = {}
    for _a in range(3):
        for _b in range(3):
            for _c in range(4):
                for _d in range(2):
                    sc = (((_a * 3 + _b) * 4 + _c) * 2 + _d)
                    state_label[sc] = tok_label(_a, _b, _c, _d)
    # tri_code decode: ((p2*72)+p1)*72+cur
    def decode_tri(tc):
        cur = tc % 72
        rest = tc // 72
        p1 = rest % 72
        p2 = rest // 72
        return " -> ".join([state_label.get(int(p2), "?"), state_label.get(int(p1), "?"), state_label.get(int(cur), "?")])

    # top pattern features for model (selected on train only): highest lift_vs_progress with q<0.05
    cand = stats[(stats["q_value_bh"] < 0.05) & (stats["lift_vs_progress"] > 0)].sort_values(
        ["lift_vs_progress", "n"], ascending=[False, False]
    )
    top_pat = cand.head(N_PATTERN_FEATURES)
    top_codes = list(top_pat.index)
    log("selected top pattern features:", len(top_codes))
    for j, tc in enumerate(top_codes):
        df[f"pat_{j}"] = (df["tri_code"].to_numpy() == tc).astype("int8")
    if top_codes:
        df["pat_any"] = (df["tri_code"].isin(top_codes)).astype("int8")
    else:
        df["pat_any"] = 0

    # ---------------- evaluate catalogue on val/test ----------------
    cat_rows = []
    for split_name in ["val", "test"]:
        d = df[df["split"] == split_name]
        v = d[d["tri_code"] >= 0]
        # stats for all mined train patterns present in split
        idx = stats.index
        vv = v[v["tri_code"].isin(idx)]
        gv = vv.groupby("tri_code", sort=False)
        st = gv.agg(n=(f"drop_ge_3", "size"), drops=(f"drop_ge_3", "sum"), exp=("exp_prog_3", "sum"))
        stats[f"{split_name}_n"] = st["n"]
        stats[f"{split_name}_drops"] = st["drops"]
        stats[f"{split_name}_precision"] = st["drops"] / st["n"]
        stats[f"{split_name}_exp_progress"] = st["exp"] / st["n"]
        stats[f"{split_name}_lift_vs_progress"] = (
            stats[f"{split_name}_precision"] - stats[f"{split_name}_exp_progress"]
        )
        stats[f"{split_name}_base_rate"] = float(d[f"drop_ge_{PRIMARY}"].mean())
        stats[f"{split_name}_lift_vs_base"] = stats[f"{split_name}_precision"] - stats[f"{split_name}_base_rate"]

    # catalogue: train support >= 200, include top by precision and top by lift
    cat = stats[stats["n"] >= 200].copy()
    cat["pattern"] = [decode_tri(int(i)) for i in cat.index]
    cat["n_components"] = 3
    # repeatability flag: test support >= 30, test lift_vs_progress > 0.02
    cat["repeatable"] = (
        (cat["lift_vs_progress"] > 0.02)
        & (cat.get("val_n", pd.Series(0, index=cat.index)).fillna(0) >= 30)
        & (cat.get("val_lift_vs_progress", pd.Series(0, index=cat.index)).fillna(-1) > 0)
        & (cat.get("test_n", pd.Series(0, index=cat.index)).fillna(0) >= 30)
        & (cat.get("test_lift_vs_progress", pd.Series(0, index=cat.index)).fillna(-1) > 0.02)
    )
    cat = cat.sort_values(["lift_vs_progress", "n"], ascending=[False, False])
    cat_out = cat[
        [
            "pattern",
            "n",
            "drops",
            "precision",
            "exp_progress",
            "lift_vs_progress",
            "lift_vs_base",
            "wilson_lo",
            "q_value_bh",
            "val_n",
            "val_precision",
            "val_lift_vs_progress",
            "val_lift_vs_base",
            "test_n",
            "test_precision",
            "test_lift_vs_progress",
            "test_lift_vs_base",
            "repeatable",
        ]
    ].reset_index(drop=True)
    cat_out.to_csv(OUT_CAT, index=False)
    log("catalogue rows:", len(cat_out), "repeatable:", int(cat_out["repeatable"].sum()))

    # pattern catalogue summary
    cat_summary = {
        "patterns_support_ge_200": int(len(cat_out)),
        "patterns_support_ge_min": int(len(stats)),
        "significant_vs_progress_train_fdr05": int((stats["q_value_bh"] < 0.05).sum()),
        "negative_lift_vs_progress_train": int((stats["lift_vs_progress"] < 0).sum()),
        "test_present": int((cat_out["test_n"].fillna(0) >= 30).sum()),
        "repeatable_definition": "train lift_vs_progress>0.02 and val lift>0 and test lift>0.02 with val/test support>=30",
        "repeatable_positive_lift_train_and_test": int(cat_out["repeatable"].sum()),
        "top_train_by_lift": cat_out.head(10).to_dict("records"),
        "top_repeatable_by_test_lift": cat_out[cat_out["repeatable"]]
        .sort_values("test_lift_vs_progress", ascending=False)
        .head(10)
        .to_dict("records"),
    }

    # ---------------- modeling ----------------
    log("building model samples...")
    tr_all = df[df["split"] == "train"]
    va_all = df[df["split"] == "val"]
    te_all = df[df["split"] == "test"]
    tr_s = sample_per_bin(tr_all)
    va_s = sample_per_bin(va_all)
    log("model sample sizes train/val/test:", len(tr_s), len(va_s), len(te_all))

    v1_features = [
        "progress_pct",
        "line",
        "total_points",
        "proj",
        "fair",
        "pace_difference",
        "line_delta_1",
        "line_delta_3",
        "line_delta_5",
        "line_vol_5",
        "pts_vol_5",
        "pts_per_prog",
        "proj_minus_line",
        "fair_minus_line",
        "mins_since_start",
        "last_down",
        "downs_5",
        "ups_5",
        "drawdown_from_max",
        "pts_delta_1",
        "n_prior_obs",
    ]
    v2_extra = [
        "mfd",
        "actual_pace",
        "required_pace",
        "pts_delta_3",
        "line_change_from_first",
        "secs_since_prev",
        "market_age_sec",
        "line_accel_1",
        "line_rate_1",
        "over_delta_1",
        "under_delta_1",
        "quarter_idx",
        "req_to_actual",
        "over_price",
        "under_price",
        "state_code",
    ] + [f"pat_{j}" for j in range(len(top_codes))] + (["pat_any"] if top_codes else [])
    v2_features = v1_features + v2_extra

    baseline_specs = {
        "progress_only_lr": ["progress_pct"],
        "time_and_score_lr": ["progress_pct", "mins_since_start", "total_points", "pts_per_prog"],
        "market_direction_lr": ["line_delta_1", "line_delta_3", "downs_5", "ups_5", "drawdown_from_max"],
        "pace_lr": ["actual_pace", "required_pace", "pace_difference", "proj_minus_line", "req_to_actual"],
    }

    results = {}
    # store for scoring
    scored_val = {}
    test_preds = {}

    def fit_lgb(Xtr, ytr, Xva, yva, n_est=500):
        params = dict(
            n_estimators=n_est,
            learning_rate=0.05,
            num_leaves=63,
            min_child_samples=50,
            subsample=0.9,
            colsample_bytree=0.9,
            random_state=42,
            verbose=-1,
        )
        model = lgb.LGBMClassifier(**params)
        model.fit(
            Xtr,
            ytr,
            eval_set=[(Xva, yva)],
            eval_metric="binary_logloss",
            callbacks=[lgb.early_stopping(50, verbose=False)],
        )
        return model

    def prep(features):
        imp = SimpleImputer(strategy="median")
        Xtr = imp.fit_transform(tr_s[features])
        Xva = imp.transform(va_s[features])
        Xte = imp.transform(te_all[features])
        return imp, Xtr, Xva, Xte

    # ----- baselines + V1 + V2 for PRIMARY target -----
    for target_name, base_feats in baseline_specs.items():
        ytr = tr_s[f"drop_ge_{PRIMARY}"].astype(int).to_numpy()
        yva = va_s[f"drop_ge_{PRIMARY}"].astype(int).to_numpy()
        yte = te_all[f"drop_ge_{PRIMARY}"].astype(int).to_numpy()
        imp, Xtr, Xva, Xte = prep(base_feats)
        lr = LogisticRegression(max_iter=1000)
        lr.fit(Xtr, ytr)
        pva = lr.predict_proba(Xva)[:, 1]
        pte = lr.predict_proba(Xte)[:, 1]
        thr_rec = threshold_for_recall(yva, pva, 0.7)
        results[target_name] = {
            "features": base_feats,
            "val": eval_probs(yva, pva, 0.5),
            "test": eval_probs(yte, pte, thr_rec),
            "test_auc": available_proba(yte, pte),
            "test_pr_auc": float(average_precision_score(yte, pte)),
            "test_brier": float(brier_score_loss(yte, pte)),
            "test_ece": ece(yte, pte),
            "val_selected_threshold_recall0.7": thr_rec,
            "test_at_0.5": eval_probs(yte, pte, 0.5),
            "test_precision_recall_at_recall0.7": eval_probs(yte, pte, thr_rec),
        }
        test_preds[target_name] = pte
        log("baseline", target_name, "val AUC", results[target_name]["val"]["auc"], "test AUC", results[target_name]["test_auc"])

    ytr = tr_s[f"drop_ge_{PRIMARY}"].astype(int).to_numpy()
    yva = va_s[f"drop_ge_{PRIMARY}"].astype(int).to_numpy()
    yte = te_all[f"drop_ge_{PRIMARY}"].astype(int).to_numpy()

    # overall historical base-rate baseline (train base rate)
    base_rate = float(ytr.mean())
    pte_const = np.full(len(yte), base_rate)
    results["overall_base_rate"] = {
        "train_base_rate": base_rate,
        "test": eval_probs(yte, pte_const, 0.5),
        "test_auc": None,
        "test_pr_auc": None,
        "test_brier": float(brier_score_loss(yte, pte_const)),
        "note": "constant train base rate; AUC undefined; precision at 0.5 recorded.",
    }

    # V1-feature LightGBM (retrained on V2 data because V1 model was not persisted)
    imp1, Xtr1, Xva1, Xte1 = prep(v1_features)
    m1 = fit_lgb(Xtr1, ytr, Xva1, yva)
    pva1 = m1.predict_proba(Xva1)[:, 1]
    pte1 = m1.predict_proba(Xte1)[:, 1]
    thr_rec1 = threshold_for_recall(yva, pva1, 0.7)
    results["v1_feature_lgbm"] = {
        "note": "V1 21-feature LightGBM retrained on V2 dataset; V1 script did not persist model weights.",
        "features": v1_features,
        "val": eval_probs(yva, pva1, 0.5),
        "test": eval_probs(yte, pte1, thr_rec1),
        "test_auc": available_proba(yte, pte1),
        "test_pr_auc": float(average_precision_score(yte, pte1)),
        "test_brier": float(brier_score_loss(yte, pte1)),
        "test_ece": ece(yte, pte1),
        "val_selected_threshold_recall0.7": thr_rec1,
        "test_at_0.5": eval_probs(yte, pte1, 0.5),
        "test_precision_recall_at_recall0.7": eval_probs(yte, pte1, thr_rec1),
    }
    test_preds["v1_feature_lgbm"] = pte1
    log("v1-feature LGBM test AUC", results["v1_feature_lgbm"]["test_auc"])

    # V2 pattern model
    imp2, Xtr2, Xva2, Xte2 = prep(v2_features)
    m2 = fit_lgb(Xtr2, ytr, Xva2, yva, n_est=700)
    raw_va = m2.predict_proba(Xva2)[:, 1]
    raw_te = m2.predict_proba(Xte2)[:, 1]
    # isotonic calibration on val (val never used to tune weights beyond early stop)
    iso = IsotonicRegression(out_of_bounds="clip")
    iso.fit(raw_va, yva)
    pva2 = iso.predict(raw_va)
    pte2 = iso.predict(raw_te)
    thr_rec2 = threshold_for_recall(yva, pva2, 0.7)
    thr_f1_2 = threshold_for_f1(yva, pva2)
    results["v2_pattern_lgbm"] = {
        "features": v2_features,
        "n_pattern_features": len(top_codes),
        "val": eval_probs(yva, pva2, thr_f1_2),
        "test": eval_probs(yte, pte2, thr_rec2),
        "test_auc": available_proba(yte, pte2),
        "test_pr_auc": float(average_precision_score(yte, pte2)),
        "test_brier": float(brier_score_loss(yte, pte2)),
        "test_ece": ece(yte, pte2),
        "val_selected_threshold_recall0.7": thr_rec2,
        "val_selected_threshold_f1": thr_f1_2,
        "test_at_0.5": eval_probs(yte, pte2, 0.5),
        "test_precision_recall_at_recall0.7": eval_probs(yte, pte2, thr_rec2),
        "test_precision_recall_at_f1_threshold": eval_probs(yte, pte2, thr_f1_2),
        "calibration_reliability_test": reliability_table(yte, pte2),
        "feature_importance_top20": sorted(
            zip(v2_features, m2.feature_importances_.tolist()), key=lambda x: x[1], reverse=True
        )[:20],
        "val_raw_auc": available_proba(yva, raw_va),
    }
    test_preds["v2_pattern_lgbm"] = pte2
    log("v2 pattern LGBM test AUC", results["v2_pattern_lgbm"]["test_auc"], "Brier", results["v2_pattern_lgbm"]["test_brier"])

    # save V2 model / calibrator / scored test
    m2.booster_.save_model(os.path.join(RES, "v2_model_d3.txt"))
    with open(os.path.join(RES, "v2_iso_d3.json"), "w") as f:
        json.dump(
            {
                "X": iso.X_thresholds_.tolist() if hasattr(iso, "X_thresholds_") else None,
                "y": iso.y_thresholds_.tolist() if hasattr(iso, "y_thresholds_") else None,
                "features": v2_features,
                "imputer_medians": [float(x) for x in imp2.statistics_],
                "top_pattern_codes": [int(c) for c in top_codes],
            },
            f,
        )
    test_out = te_all[
        [
            "obs_id",
            "gid",
            "captured_at",
            "progress_pct",
            "line",
            "over_price",
            "under_price",
            "fair",
            "proj",
            "pace_difference",
            "actual_pace",
            "required_pace",
            "line_delta_1",
            "line_vol_5",
            "market_age_sec",
            "max_drop_rest",
            "drop_ge_2",
            "drop_ge_3",
            "drop_ge_4",
            "drop_ge_5",
            "has_future_obs",
            "bucket",
            "final_total",
            "max_progress",
            "final_total_source",
        ]
    ].copy()
    test_out["p_v2_drop3"] = pte2
    test_out["p_v2_drop3_raw"] = raw_te
    for k, v in test_preds.items():
        test_out[f"p_{k}"] = v
    test_out.to_parquet(os.path.join(RES, "test_scored_v2.parquet"), index=False)
    log("saved test scored")

    # ----- per progress band performance on test (primary) -----
    band_stats = {}
    te_df = te_all.copy()
    te_df["p_v2"] = pte2
    te_df["p_progress"] = test_preds["progress_only_lr"]
    te_df["p_v1"] = pte1
    for b in ["0-25", "25-50", "50-75", "75-92"]:
        d = te_df[te_df["bucket"] == b]
        y = d[f"drop_ge_{PRIMARY}"].astype(int).to_numpy()
        band_stats[b] = {
            "n": int(len(d)),
            "base_rate": float(y.mean()) if len(y) else None,
            "v2_auc": available_proba(y, d["p_v2"].to_numpy()),
            "progress_lr_auc": available_proba(y, d["p_progress"].to_numpy()),
            "v1_auc": available_proba(y, d["p_v1"].to_numpy()),
            "v2_precision_at_0.5": eval_probs(y, d["p_v2"].to_numpy(), 0.5)["precision"],
            "v2_recall_at_0.5": eval_probs(y, d["p_v2"].to_numpy(), 0.5)["recall"],
            "v2_fpr_at_0.5": eval_probs(y, d["p_v2"].to_numpy(), 0.5)["fpr"],
            "progress_lr_precision_at_0.5": eval_probs(y, d["p_progress"].to_numpy(), 0.5)["precision"],
            "progress_lr_fpr_at_0.5": eval_probs(y, d["p_progress"].to_numpy(), 0.5)["fpr"],
        }

    # ----- multiple drop magnitudes: V2 model vs progress-only LR -----
    mag_results = {}
    for D in MAGS:
        ytr_d = tr_s[f"drop_ge_{D}"].astype(int).to_numpy()
        yva_d = va_s[f"drop_ge_{D}"].astype(int).to_numpy()
        yte_d = te_all[f"drop_ge_{D}"].astype(int).to_numpy()
        if D == PRIMARY:
            mag_results[D] = {
                "v2": results["v2_pattern_lgbm"]["test"],
                "v2_auc": results["v2_pattern_lgbm"]["test_auc"],
                "v2_pr_auc": results["v2_pattern_lgbm"]["test_pr_auc"],
                "progress_lr_auc": results["progress_only_lr"]["test_auc"],
                "progress_lr_pr_auc": results["progress_only_lr"]["test_pr_auc"],
                "base_rate_test": float(yte_d.mean()),
            }
            continue
        m = fit_lgb(Xtr2, ytr_d, Xva2, yva_d, n_est=500)
        rva = m.predict_proba(Xva2)[:, 1]
        rte = m.predict_proba(Xte2)[:, 1]
        iso_d = IsotonicRegression(out_of_bounds="clip")
        iso_d.fit(rva, yva_d)
        pva_d = iso_d.predict(rva)
        pte_d = iso_d.predict(rte)
        thr_d = threshold_for_recall(yva_d, pva_d, 0.7)
        mag_results[D] = {
            "v2": eval_probs(yte_d, pte_d, thr_d),
            "v2_auc": available_proba(yte_d, pte_d),
            "v2_pr_auc": float(average_precision_score(yte_d, pte_d)),
            "v2_brier": float(brier_score_loss(yte_d, pte_d)),
            "val_selected_threshold_recall0.7": thr_d,
            "base_rate_test": float(yte_d.mean()),
        }
        log("magnitude", D, "v2 test AUC", mag_results[D]["v2_auc"])
        # progress-only logistic for this magnitude
        pimp = SimpleImputer(strategy="median")
        Xp_tr = pimp.fit_transform(tr_s[["progress_pct"]])
        Xp_va = pimp.transform(va_s[["progress_pct"]])
        Xp_te = pimp.transform(te_all[["progress_pct"]])
        lrd = LogisticRegression(max_iter=1000)
        lrd.fit(Xp_tr, ytr_d)
        pva_lr = lrd.predict_proba(Xp_va)[:, 1]
        pte_lr = lrd.predict_proba(Xp_te)[:, 1]
        thr_lr = threshold_for_recall(yva_d, pva_lr, 0.7)
        mag_results[D]["progress_lr_auc"] = available_proba(yte_d, pte_lr)
        mag_results[D]["progress_lr_pr_auc"] = float(average_precision_score(yte_d, pte_lr))
        mag_results[D]["progress_lr"] = eval_probs(yte_d, pte_lr, thr_lr)

    # ----- warning / lead time analysis on test (primary D=3) -----
    log("lead time analysis...")
    threshold_rec = results["v2_pattern_lgbm"]["val_selected_threshold_recall0.7"]
    threshold_f1 = results["v2_pattern_lgbm"]["val_selected_threshold_f1"]
    # fit residual model on train for EV / p_under (final_total - fair)
    train_res = tr_s["final_total"].to_numpy() - tr_s["fair"].to_numpy()
    train_res = train_res[np.isfinite(train_res)]
    res_mean = float(np.mean(train_res))
    res_std = float(np.std(train_res))
    # by progress band
    band_thr = {}
    for b in ["0-25", "25-50", "50-75", "75-92"]:
        r = tr_s.loc[tr_s["bucket"] == b, "final_total"].to_numpy() - tr_s.loc[tr_s["bucket"] == b, "fair"].to_numpy()
        r = r[np.isfinite(r)]
        band_thr[b] = {
            "mean": float(np.mean(r)) if len(r) else res_mean,
            "std": float(np.std(r)) if len(r) else res_std,
            "n": int(len(r)),
        }

    def p_under_row(row):
        b = row["bucket"]
        mu = band_thr.get(b, {}).get("mean", res_mean)
        sd = band_thr.get(b, {}).get("std", res_std)
        if not np.isfinite(sd) or sd <= 1e-6:
            return None
        z = (row["line"] - row["fair"] - mu) / sd
        return float(norm.cdf(z))

    te = te_all.copy()
    te["p_v2"] = pte2

    def p_under_vec(d):
        mu = d["bucket"].map({b: band_thr[b]["mean"] for b in band_thr}).fillna(res_mean)
        sd = d["bucket"].map({b: band_thr[b]["std"] for b in band_thr}).fillna(res_std)
        sd = sd.replace(0, np.nan)
        return norm.cdf((d["line"] - d["fair"] - mu) / sd)

    te["p_under"] = p_under_vec(te)
    te["ev_under"] = te["p_under"] * te["under_price"] - 1.0

    # recompute run_max per test game from full line sequence (using all obs in df, test only)
    te_full = df[df["split"] == "test"][["gid", "obs_id", "captured_at", "line", "progress_pct", "run_max"]].copy()
    # event detection: line <= run_max - D and previous row not event
    lead = {}
    for mag in MAGS:
        d3 = te_full.sort_values(["gid", "captured_at", "obs_id"]).copy()
        d3["is_event"] = (d3["line"] <= d3["run_max"] - mag).astype(int)
        d3["prev_ev"] = d3.groupby("gid", sort=False)["is_event"].shift(1).fillna(0)
        events = d3[(d3["is_event"] == 1) & (d3["prev_ev"] == 0)].copy()
        # match signals
        sig = te[["gid", "obs_id", "captured_at", "p_v2", "progress_pct", "ev_under", "line", "under_price"]].copy()
        sig["signal"] = sig["p_v2"] >= threshold_rec
        sig = sig[sig["signal"]]
        # earliest signal before event per game (strictly before event timestamp)
        # merge events with signals per game via groupby
        sig_groups = {gid: grp.sort_values("captured_at") for gid, grp in sig.groupby("gid")}
        leads = []
        detected = 0
        covered_events = 0
        for _, ev in events.iterrows():
            covered_events += 1
            sg = sig_groups.get(ev["gid"])
            if sg is None:
                continue
            prior = sg[sg["captured_at"] < ev["captured_at"]]
            if len(prior) == 0:
                continue
            first = prior.iloc[0]
            lead_min = (ev["captured_at"] - first["captured_at"]).total_seconds() / 60.0
            leads.append(lead_min)
            detected += 1
        arr = np.array(leads)
        lead[mag] = {
            "events": int(covered_events),
            "events_with_prior_signal": int(detected),
            "event_detection_rate": float(detected / covered_events) if covered_events else None,
            "lead_min_p25": float(np.percentile(arr, 25)) if len(arr) else None,
            "lead_min_median": float(np.median(arr)) if len(arr) else None,
            "lead_min_p75": float(np.percentile(arr, 75)) if len(arr) else None,
            "lead_min_max": float(np.max(arr)) if len(arr) else None,
            "lead_min_mean": float(np.mean(arr)) if len(arr) else None,
            "pct_lead_ge_1min": float((arr >= 1).mean()) if len(arr) else None,
            "pct_lead_gt_0": float((arr > 0).mean()) if len(arr) else None,
        }
        log("lead mag", mag, lead[mag])

    # per-signal lead (first future obs where line <= signal line - D) on a bounded scan
    sig = te[te["p_v2"] >= threshold_rec].copy()
    per_sig = {}
    base_ts = pd.Timestamp("2026-01-01", tz="UTC")
    te_by_game = {}
    for gid, grp in te.groupby("gid"):
        g2 = grp.sort_values(["captured_at", "obs_id"])
        secs = (g2["captured_at"] - base_ts).dt.total_seconds().to_numpy()
        te_by_game[gid] = (g2["obs_id"].to_numpy(), g2["line"].to_numpy(dtype=float), secs)
    sig_secs = (sig["captured_at"] - base_ts).dt.total_seconds().to_numpy()
    for mag in MAGS:
        leads = []
        n_drop = 0
        n_no_future = 0
        for k, r in enumerate(sig.itertuples(index=False)):
            oid_arr, lines, times = te_by_game[r.gid]
            pos = int(np.argmax(oid_arr == r.obs_id))
            if pos + 1 >= len(lines):
                n_no_future += 1
                continue
            fut_lines = lines[pos + 1 :]
            hits = np.where(fut_lines <= r.line - mag)[0]
            if len(hits) == 0:
                continue
            n_drop += 1
            t = times[pos + 1 + int(hits[0])]
            leads.append((t - sig_secs[k]) / 60.0)
        arr = np.array(leads, dtype=float)
        per_sig[mag] = {
            "n_signals": int(len(sig)),
            "n_signals_with_future_drop": int(n_drop),
            "n_signals_no_future_obs": int(n_no_future),
            "lead_min_p25": float(np.percentile(arr, 25)) if len(arr) else None,
            "lead_min_median": float(np.median(arr)) if len(arr) else None,
            "lead_min_p75": float(np.percentile(arr, 75)) if len(arr) else None,
            "lead_min_max": float(np.max(arr)) if len(arr) else None,
            "lead_min_mean": float(np.mean(arr)) if len(arr) else None,
            "pct_lead_ge_1min": float((arr >= 1).mean()) if len(arr) else None,
            "pct_lead_gt_0": float((arr > 0).mean()) if len(arr) else None,
        }
        log("per-signal lead", mag, per_sig[mag])

    # value at entry: among signals, share with positive EV at entry
    sig_ev = sig["ev_under"].dropna()
    value_at_entry = {
        "signals": int(len(sig)),
        "pct_ev_positive": float((sig_ev > 0).mean()) if len(sig_ev) else None,
        "pct_line_above_fair_2": float(((sig["line"] - sig["fair"]) >= 2).mean()) if len(sig) else None,
        "median_ev": float(sig_ev.median()) if len(sig_ev) else None,
        "n_ev_valid": int(len(sig_ev)),
    }

    # ----- numerical prediction metrics (final_total vs fair / proj) -----
    num = {}
    te = te.copy()
    te["res_fair"] = te["final_total"] - te["fair"]
    te["res_proj"] = te["final_total"] - te["proj"]
    # volatility category from train line_vol_5 tertiles
    vol_vals = tr_s["line_vol_5"].dropna()
    t1, t2 = np.percentile(vol_vals, [33.3, 66.7])

    def vol_cat(v):
        if pd.isna(v):
            return "unknown"
        if v <= t1:
            return "low"
        if v <= t2:
            return "mid"
        return "high"

    te["vol_cat"] = te["line_vol_5"].map(vol_cat)
    for col, name in [("res_fair", "fair_total"), ("res_proj", "projected_final_total")]:
        num[name] = {
            "overall": {
                "n": int(te[col].notna().sum()),
                "bias": float(te[col].mean()),
                "mae": float(te[col].abs().mean()),
                "rmse": float(np.sqrt((te[col] ** 2).mean())),
                "p50_abs": float(te[col].abs().median()),
            },
            "by_bucket": {
                b: {
                    "n": int(te.loc[te.bucket == b, col].notna().sum()),
                    "bias": float(te.loc[te.bucket == b, col].mean()),
                    "mae": float(te.loc[te.bucket == b, col].abs().mean()),
                    "rmse": float(np.sqrt((te.loc[te.bucket == b, col] ** 2).mean())),
                }
                for b in ["0-25", "25-50", "50-75", "75-92"]
            },
            "by_volatility": {
                c: {
                    "n": int(te.loc[te.vol_cat == c, col].notna().sum()),
                    "bias": float(te.loc[te.vol_cat == c, col].mean()),
                    "mae": float(te.loc[te.vol_cat == c, col].abs().mean()),
                    "rmse": float(np.sqrt((te.loc[te.vol_cat == c, col] ** 2).mean())),
                }
                for c in ["low", "mid", "high", "unknown"]
            },
        }

    # ----- residual-based UNDER calibration check on test -----
    te["p_under_test"] = p_under_vec(te)
    valid = te[te["p_under_test"].notna() & te["final_total"].notna()].copy()
    valid["under_win"] = (valid["final_total"] < valid["line"]).astype(int)
    # probability calibration: p_under uses fair residual; report Brier and reliability
    under_cal = {
        "n": int(len(valid)),
        "base_under_win_rate": float(valid["under_win"].mean()) if len(valid) else None,
        "brier_p_under": float(brier_score_loss(valid["under_win"], valid["p_under_test"].fillna(0.5))) if len(valid) else None,
        "reliability": reliability_table(valid["under_win"].to_numpy(), valid["p_under_test"].fillna(0.5).to_numpy()),
        "residual_std_train_fair": res_std,
        "residual_mean_train_fair": res_mean,
        "band_residuals_train": band_thr,
    }

    # ----- build metrics json -----
    metrics = {
        "generated_by": "blm_v4/opportunity_research_v2/patterns_v2.py",
        "dataset": OBS,
        "cutoff": CUTOFF,
        "population": {
            "games": int(df["gid"].nunique()),
            "obs": int(len(df)),
            "train_games": int(df.loc[df.split == "train", "gid"].nunique()),
            "val_games": int(df.loc[df.split == "val", "gid"].nunique()),
            "test_games": int(df.loc[df.split == "test", "gid"].nunique()),
            "train_obs": int((df.split == "train").sum()),
            "val_obs": int((df.split == "val").sum()),
            "test_obs": int((df.split == "test").sum()),
        },
        "targets": {
            "primary": f"drop_ge_{PRIMARY}",
            "definition": "market total drops by >= D points at any later actionable observation (progress<=92) in same game",
            "base_rates": {
                f"drop_ge_{D}": {
                    "all": float(df[f"drop_ge_{D}"].mean()),
                    "train": float(df.loc[df.split == "train", f"drop_ge_{D}"].mean()),
                    "val": float(df.loc[df.split == "val", f"drop_ge_{D}"].mean()),
                    "test": float(df.loc[df.split == "test", f"drop_ge_{D}"].mean()),
                }
                for D in MAGS
            },
            "bucket_base_rates_train_by_magnitude": {
                str(D): {k: float(v) for k, v in bucket_rates[D].items()} for D in MAGS
            },
        },
        "pattern_catalogue_summary": cat_summary,
        "models": results,
        "per_progress_band_test": band_stats,
        "multiple_drop_magnitudes": {str(k): v for k, v in mag_results.items()},
        "warning_quality_event_level": {str(k): v for k, v in lead.items()},
        "warning_quality_per_signal": {str(k): v for k, v in per_sig.items()},
        "value_at_entry": value_at_entry,
        "numerical_prediction_test": num,
        "under_probability_calibration_test": under_cal,
        "notes": [
            "All features are time-causal within each game's observation record.",
            "No post-92% observation is used as a feature or as a drop target.",
            "Locked test = last 20% of games by first actionable observation; never used for feature selection or thresholds.",
            "Val-selected thresholds: recall0.7 and F1 selected on val only.",
            "V1 model weights were not persisted by the V1 script; v1_feature_lgbm retrains the V1 feature set on the V2 train split.",
            "Pattern features and pattern selection use train split only; catalogue repeatability is reported on val/test.",
            "Outcome label = clean_games.final_total where present, else max(total_points) for ended games; 19/19 BETUAL_NBA reference games matched exactly.",
        ],
        "split_dates": None,
    }
    # include split dates from games_v2
    try:
        gmeta = pd.read_parquet(os.path.join(RES, "games_v2.parquet"))
        metrics["split_dates"] = {
            s: [str(gmeta.loc[gmeta.split == s, "first_action_ts"].min()), str(gmeta.loc[gmeta.split == s, "first_action_ts"].max())]
            for s in ["train", "val", "test"]
        }
        metrics["population"]["test_period"] = metrics["split_dates"]["test"]
    except Exception as e:
        metrics["split_dates_error"] = str(e)

    with open(OUT_JSON, "w") as f:
        json.dump(metrics, f, indent=2, default=str)
    log("wrote", OUT_JSON, OUT_CAT)


if __name__ == "__main__":
    main()
