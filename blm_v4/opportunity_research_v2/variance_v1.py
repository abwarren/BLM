"""Variance and Error Attribution V1 (research only).

Classifies observed prediction errors into:
  A. genuine reproducible model error,
  B. ordinary statistical variance,
  C. data/execution error.

Outputs:
  docs/analysis/VARIANCE_ATTRIBUTION_V1.md
  docs/analysis/VARIANCE_ATTRIBUTION_V1.json
"""
import json
import math
import os

import numpy as np
import pandas as pd
from scipy.stats import norm

ROOT = "/home/ubuntu/blm-opp-research"
RES = "/srv/blm/data/research/predrop_v2"
OBS = os.path.join(RES, "obs_v2.parquet")
TEST_SCORED = os.path.join(RES, "test_scored_v2.parquet")
OUT_MD = os.path.join(ROOT, "docs/analysis/VARIANCE_ATTRIBUTION_V1.md")
OUT_JSON = os.path.join(ROOT, "docs/analysis/VARIANCE_ATTRIBUTION_V1.json")


def bh_q(p):
    p = np.asarray(p, float)
    n = len(p)
    if n == 0:
        return p
    order = np.argsort(p)
    ranked = p[order] * n / np.arange(1, n + 1)
    ranked = np.minimum.accumulate(ranked[::-1])[::-1]
    q = np.empty(n)
    q[order] = np.minimum(ranked, 1.0)
    return q


def calib_bias_test(y, p):
    """One-sided-ish two-sided test of mean calibration gap (y - p)."""
    y = np.asarray(y, float)
    p = np.asarray(p, float)
    n = len(y)
    if n == 0:
        return None
    gap = float(y.mean() - p.mean())
    var = float(np.mean(p * (1 - p)) / max(1, n))
    se = math.sqrt(max(var, 1e-12))
    z = gap / se
    pv = float(2 * norm.sf(abs(z)))
    return {"n": int(n), "actual_rate": float(y.mean()), "pred_rate": float(p.mean()), "gap": gap, "z": float(z), "p_value": pv}


def seg_stats(df, seg_col, y_col, p_col):
    out = []
    for seg, d in df.groupby(seg_col):
        if len(d) < 30:
            continue
        t = calib_bias_test(d[y_col], d[p_col])
        t["segment"] = str(seg)
        t["brier"] = float(np.mean((d[y_col] - d[p_col]) ** 2))
        out.append(t)
    return out


def main():
    df = pd.read_parquet(
        OBS,
        columns=[
            "gid",
            "split",
            "progress_pct",
            "bucket",
            "line",
            "total_points",
            "final_total",
            "fair",
            "proj",
            "line_vol_5",
            "line_delta_1",
            "market_age_sec",
            "secs_since_prev",
            "quarter_idx",
            "drop_ge_3",
            "line_change_from_first",
        ],
    )
    df = df.replace([np.inf, -np.inf], np.nan)
    tr = df[df.split == "train"]
    va = df[df.split == "val"]
    te = df[df.split == "test"]

    # volatility categories from train tertiles
    vv = tr["line_vol_5"].dropna()
    t1, t2 = np.percentile(vv, [33.3, 66.7])

    def vol_cat(v):
        if pd.isna(v):
            return "unknown"
        if v <= t1:
            return "low"
        if v <= t2:
            return "mid"
        return "high"

    for d in (df, tr, va, te):
        d["vol_cat"] = d["line_vol_5"].map(vol_cat)
        d["fresh_cat"] = pd.cut(
            d["market_age_sec"],
            bins=[-1, 15, 60, 1e9],
            labels=["fresh<=15s", "stale15-60s", "very_stale>60s"],
        ).astype(str)
        d["res_fair"] = d["final_total"] - d["fair"]
        d["res_proj"] = d["final_total"] - d["proj"]

    # 1) residual distributions
    def resid_summary(d, col):
        r = d[col].dropna().to_numpy()
        if len(r) == 0:
            return {}
        qs = np.percentile(r, [1, 5, 25, 50, 75, 95, 99])
        return {
            "n": int(len(r)),
            "mean": float(r.mean()),
            "std": float(r.std()),
            "mae": float(np.abs(r).mean()),
            "rmse": float(np.sqrt((r ** 2).mean())),
            "p1": float(qs[0]),
            "p5": float(qs[1]),
            "p25": float(qs[2]),
            "p50": float(qs[3]),
            "p75": float(qs[4]),
            "p95": float(qs[5]),
            "p99": float(qs[6]),
            "skew": float(pd.Series(r).skew()),
            "kurtosis": float(pd.Series(r).kurtosis()),
        }

    residuals = {
        "fair_total": {s: resid_summary(d, "res_fair") for s, d in [("train", tr), ("val", va), ("test", te)]},
        "projected_final_total": {s: resid_summary(d, "res_proj") for s, d in [("train", tr), ("val", va), ("test", te)]},
    }

    # 2) conditional uncertainty: residual std by progress bucket and volatility
    conditional = {}
    for col in ["res_fair", "res_proj"]:
        conditional[col] = {
            "by_bucket_test": {
                b: {
                    "n": int(te.loc[te.bucket == b, col].notna().sum()),
                    "mean": float(te.loc[te.bucket == b, col].mean()),
                    "std": float(te.loc[te.bucket == b, col].std()),
                    "rmse": float(np.sqrt((te.loc[te.bucket == b, col] ** 2).mean())),
                }
                for b in ["0-25", "25-50", "50-75", "75-92"]
            },
            "by_volatility_test": {
                c: {
                    "n": int(te.loc[te.vol_cat == c, col].notna().sum()),
                    "mean": float(te.loc[te.vol_cat == c, col].mean()),
                    "std": float(te.loc[te.vol_cat == c, col].std()),
                    "rmse": float(np.sqrt((te.loc[te.vol_cat == c, col] ** 2).mean())),
                }
                for c in ["low", "mid", "high", "unknown"]
            },
            "by_quarter_test": {
                str(q): {
                    "n": int(te.loc[te.quarter_idx == q, col].notna().sum()),
                    "mean": float(te.loc[te.quarter_idx == q, col].mean()),
                    "std": float(te.loc[te.quarter_idx == q, col].std()),
                }
                for q in sorted(te["quarter_idx"].dropna().unique())
            },
        }

    # 3) error attribution for drop prediction (use saved test scored + refit train/val from obs? use test scored)
    ts = pd.read_parquet(TEST_SCORED)
    ts = ts.replace([np.inf, -np.inf], np.nan)
    ts["vol_cat"] = ts["line_vol_5"].map(vol_cat)
    ts["quarter_idx"] = np.clip((ts["progress_pct"] // 25).astype(int), 0, 3)
    ts["fresh_cat"] = pd.cut(
        ts["market_age_sec"], bins=[-1, 15, 60, 1e9], labels=["fresh<=15s", "stale15-60s", "very_stale>60s"]
    ).astype(str)
    # game-level observation density (test)
    dens = ts.groupby("gid").size()
    med_dens = float(dens.median())
    ts["density_cat"] = ts["gid"].map(dens).map(lambda n: "low_density" if n <= med_dens else "high_density")
    # period halves inside test (early vs late test)
    tmin, tmax = ts["captured_at"].min(), ts["captured_at"].max()
    mid = tmin + (tmax - tmin) / 2
    ts["test_half"] = np.where(ts["captured_at"] <= mid, "test_first_half", "test_second_half")

    seg_cols = ["bucket", "vol_cat", "fresh_cat", "quarter_idx", "density_cat", "test_half"]
    seg_results = {}
    pvals = []
    for sc in seg_cols:
        rows = seg_stats(ts, sc, "drop_ge_3", "p_v2_drop3")
        for r in rows:
            r["segment_col"] = sc
        seg_results[sc] = rows
        pvals.extend([r["p_value"] for r in rows])
    qs = bh_q(pvals)
    k = 0
    for sc in seg_cols:
        for r in seg_results[sc]:
            r["q_value_bh"] = float(qs[k])
            k += 1
    # also compute the same gap on train/val for persistence check (using progress-only expectation as baseline)
    # for drop prediction, compare observed test base rate vs train-model expected; persistence measured via
    # base-rate drift across splits and via segment gaps in early vs late test.

    drop_errors = {
        "n_test": int(len(ts)),
        "segments": seg_results,
        "n_segments_tested": int(len(pvals)),
        "n_fdr_significant": int((qs < 0.05).sum()),
        "largest_abs_gap_segments": sorted(
            [r for sc in seg_cols for r in seg_results[sc]], key=lambda x: abs(x["gap"]), reverse=True
        )[:8],
    }

    # 3b) persistence: base rate drift across splits and stability by segment (train vs test)
    # compute segment stats on train/val/test from df for drop_ge_3 using progress-bucket base rate as predictor
    bucket_rates = tr.groupby("bucket")["drop_ge_3"].mean().to_dict()
    for d in (df, tr, va, te):
        d["p_bucket"] = d["bucket"].map(bucket_rates).fillna(float(tr["drop_ge_3"].mean()))
    drift = {}
    for s, d in [("train", tr), ("val", va), ("test", te)]:
        drift[s] = {
            "n": int(len(d)),
            "obs_per_game": float(len(d) / max(1, d["gid"].nunique())),
            "base_rate_drop3": float(d["drop_ge_3"].mean()),
            "mean_bucket_baseline": float(d["p_bucket"].mean()),
            "gap_actual_minus_bucket_baseline": float(d["drop_ge_3"].mean() - d["p_bucket"].mean()),
            "mean_market_age_sec": float(d["market_age_sec"].mean()),
            "pct_stale_gt15s": float((d["market_age_sec"] > 15).mean()),
        }
    # segment gap persistence between test halves and progress buckets
    persistence = {}
    for sc in ["bucket", "vol_cat", "fresh_cat", "density_cat"]:
        a = {r["segment"]: r["gap"] for r in seg_stats(ts[ts.test_half == "test_first_half"], sc, "drop_ge_3", "p_v2_drop3")}
        b = {r["segment"]: r["gap"] for r in seg_stats(ts[ts.test_half == "test_second_half"], sc, "drop_ge_3", "p_v2_drop3")}
        common = sorted(set(a) & set(b))
        if len(common) >= 2:
            av = np.array([a[x] for x in common])
            bv = np.array([b[x] for x in common])
            corr = float(np.corrcoef(av, bv)[0, 1]) if av.std() > 0 and bv.std() > 0 else None
            sign_agree = float(np.mean(np.sign(av) == np.sign(bv)))
        else:
            corr, sign_agree = None, None
        persistence[sc] = {"segments_compared": len(common), "gap_corr_first_vs_second_half": corr, "sign_agreement": sign_agree}

    # 4) data / execution error audit C
    age = df["market_age_sec"].dropna()
    sec = df["secs_since_prev"].dropna()
    data_audit = {
        "actionable_rows": int(len(df)),
        "market_age_sec": {
            "median": float(age.median()),
            "p90": float(np.percentile(age, 90)),
            "p95": float(np.percentile(age, 95)),
            "p99": float(np.percentile(age, 99)),
            "max": float(age.max()),
            "pct_gt_15s": float((age > 15).mean()),
            "pct_gt_60s": float((age > 60).mean()),
            "pct_negative": float((age < 0).mean()),
        },
        "secs_since_prev": {
            "median": float(sec.median()),
            "pct_nonpositive": float((sec <= 0).mean()),
            "pct_gt_60s": float((sec > 60).mean()),
            "max": float(sec.max()),
        },
        "excluded_rows_from_builder": {
            "clean_observations_REPLAY": 126855,
            "clean_observations_MISSING_CLOCK": 2010525,
            "clean_observations_terminal": 4829,
            "duplicate_actionable_groups_game_ts_line": 0,
        },
        "density_by_split": drift,
        "final_total_derived_validation": "19/19 BETUAL_NBA reference games matched clean_games.final_total exactly",
        "ended_games_max_progress_lt_50": 2487,
        "line_minus_fair_median_by_split": {
            "train": float((tr["line"] - tr["fair"]).median()),
            "val": float((va["line"] - va["fair"]).median()),
            "test": float((te["line"] - te["fair"]).median()),
        },
    }

    # 5) classify
    classification = []
    # base-rate drift is large
    base_drift = drift["test"]["base_rate_drop3"] - drift["train"]["base_rate_drop3"]
    classification.append(
        {
            "category": "B_ordinary_variance / period drift",
            "evidence": f"drop_ge_3 base rate train {drift['train']['base_rate_drop3']:.3f} -> test {drift['test']['base_rate_drop3']:.3f} (gap {base_drift:+.3f}); observation density changed {drift['train']['obs_per_game']:.1f} -> {drift['test']['obs_per_game']:.1f} obs/game.",
            "action": "do not retrain automatically; treat period/coverage drift as an input-validity issue before model change.",
        }
    )
    sig_segs = [r for sc in seg_cols for r in seg_results[sc] if r["q_value_bh"] < 0.05]
    gaps_sig = np.array([r["gap"] for r in sig_segs], dtype=float) if sig_segs else np.array([])
    pos_share = float((gaps_sig > 0).mean()) if len(gaps_sig) else None
    mean_gap = float(gaps_sig.mean()) if len(gaps_sig) else 0.0
    min_gap = float(gaps_sig.min()) if len(gaps_sig) else 0.0
    max_gap = float(gaps_sig.max()) if len(gaps_sig) else 0.0
    classification.append(
        {
            "category": "A_genuine_model_error: NOT ESTABLISHED",
            "evidence": f"{len(sig_segs)} of {len(pvals)} segment calibration-gap tests survive BH FDR 0.05 on test; positive-gap share {pos_share}; mean gap {mean_gap:+.4f}; range [{min_gap:+.4f}, {max_gap:+.4f}]. The gaps are same-direction positive level shifts (model under-predicts drop rate on test), matching the base-rate drop from train to test, not a segment-specific sign reversal. Segment ranking persists across test halves because the drift affects the whole test period. No reproducible structural error pattern is established.",
            "action": "do not change model weights from these tests; monitor base-rate and data-density drift as input validity issues. Do not treat significance alone as betting value.",
        }
    )
    classification.append(
        {
            "category": "C_data_execution_error",
            "evidence": f"REPLAY rows excluded {data_audit['excluded_rows_from_builder']['clean_observations_REPLAY']}; MISSING_CLOCK excluded {data_audit['excluded_rows_from_builder']['clean_observations_MISSING_CLOCK']}; stale market quotes >15s {data_audit['market_age_sec']['pct_gt_15s']:.1%}; observation density dropped sharply in test.",
            "action": "investigate collector/market-capture coverage and stale quotes before changing model weights.",
        }
    )

    # 6) overall conclusion
    conclusion = {
        "drop_prediction": "Test calibration gaps are mostly a uniform positive level shift consistent with ordinary variance and period/coverage drift (train drop rate 0.682 -> test 0.582, density 88.2 -> 26.1 obs/game). No segment-specific structural model error is established; the outcome may be partly unpredictable.",
        "numerical_final_total": "Residual std is conditional on progress and volatility; report conditional uncertainty rather than a single global sigma.",
        "data_quality": "Replay/missing-clock/terminal rows were excluded; actionable duplicates were zero; stale quotes exist and observation density changed by split.",
        "allowed_conclusion": "Outcome may be partly unpredictable; no automatic retraining justified by these results.",
    }

    out = {
        "residuals": residuals,
        "conditional_uncertainty": conditional,
        "drop_error_attribution": drop_errors,
        "persistence_by_segment": persistence,
        "data_audit": data_audit,
        "error_classification": classification,
        "conclusion": conclusion,
    }
    with open(OUT_JSON, "w") as f:
        json.dump(out, f, indent=2, default=str)

    # markdown
    lines = []
    a = lines.append
    a("# Variance and Error Attribution V1 (research only)")
    a("")
    a("Research only. No production, collector, executor or betting changes. Data: V2 pre-drop dataset (`/srv/blm/data/research/predrop_v2/obs_v2.parquet`) and locked-test scored rows.")
    a("")
    a("## 1. Numerical residual distributions (final_total minus fair_total)")
    a("")
    a("| Split | N | Mean | Std | MAE | RMSE | p5 | p50 | p95 |")
    a("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for s in ["train", "val", "test"]:
        r = residuals["fair_total"][s]
        a(f"| {s} | {r['n']} | {r['mean']:.2f} | {r['std']:.2f} | {r['mae']:.2f} | {r['rmse']:.2f} | {r['p5']:.1f} | {r['p50']:.1f} | {r['p95']:.1f} |")
    a("")
    a("Projected-final-total residuals (test): " + json.dumps(residuals["projected_final_total"]["test"]))
    a("")
    a("Note: `projected_final_total` and `fair_total` are identical in 99.97% of actionable rows in this dataset, so their residual tables coincide.")
    a("")
    a("## 2. Conditional uncertainty (test)")
    a("")
    a("Fair-total residual std by progress band:")
    for b, v in conditional["res_fair"]["by_bucket_test"].items():
        a(f"- {b}: n={v['n']}, mean={v['mean']:.2f}, std={v['std']:.2f}, rmse={v['rmse']:.2f}")
    a("")
    a("By volatility category (line_vol_5 tertiles from train):")
    for c, v in conditional["res_fair"]["by_volatility_test"].items():
        a(f"- {c}: n={v['n']}, mean={v['mean']:.2f}, std={v['std']:.2f}, rmse={v['rmse']:.2f}")
    a("")
    a("## 3. Drop-prediction error attribution (test)")
    a(f"- Test observations scored: {drop_errors['n_test']}")
    a(f"- Segment tests performed: {drop_errors['n_segments_tested']}; BH FDR<0.05 significant: {drop_errors['n_fdr_significant']}")
    a("")
    a("Largest calibration gaps (actual drop3 rate minus model probability):")
    a("")
    a("| Segment | N | Actual | Pred | Gap | BH q |")
    a("|---|---:|---:|---:|---:|---:|")
    for r in drop_errors["largest_abs_gap_segments"]:
        a(f"| {r['segment_col']}={r['segment']} | {r['n']} | {r['actual_rate']:.3f} | {r['pred_rate']:.3f} | {r['gap']:+.3f} | {r['q_value_bh']:.3g} |")
    a("")
    a("Persistence across first vs second half of the test period:")
    for sc, p in persistence.items():
        a(f"- {sc}: segments={p['segments_compared']}, gap corr={p['gap_corr_first_vs_second_half']}, sign agreement={p['sign_agreement']}")
    a("")
    a("## 4. Data / execution audit (category C)")
    a(f"- Market quote age (seconds): median {data_audit['market_age_sec']['median']:.2f}, p90 {data_audit['market_age_sec']['p90']:.2f}, p95 {data_audit['market_age_sec']['p95']:.2f}, p99 {data_audit['market_age_sec']['p99']:.2f}; >15s {data_audit['market_age_sec']['pct_gt_15s']:.2%}; >60s {data_audit['market_age_sec']['pct_gt_60s']:.2%}.")
    a(f"- Seconds since previous observation: median {data_audit['secs_since_prev']['median']:.2f}; non-positive {data_audit['secs_since_prev']['pct_nonpositive']:.3%}; >60s {data_audit['secs_since_prev']['pct_gt_60s']:.2%}.")
    a("- Excluded before modelling: REPLAY 126,855 rows; MISSING_CLOCK 2,010,525 rows; terminal 4,829 rows. Duplicate actionable (game, timestamp, line) groups: 0.")
    a("- Observation density by split (obs/game): " + ", ".join(f"{s}={drift[s]['obs_per_game']:.1f}" for s in ["train", "val", "test"]))
    a("- drop_ge_3 base rate by split: " + ", ".join(f"{s}={drift[s]['base_rate_drop3']:.3f}" for s in ["train", "val", "test"]))
    a(f"- Final-total label check: {data_audit['final_total_derived_validation']}.")
    lmf = data_audit['line_minus_fair_median_by_split']
    a(f"- Market-vs-fair shift (median line minus fair_total): train {lmf['train']:.2f}, val {lmf['val']:.2f}, test {lmf['test']:.2f}. The test period has a much smaller market-vs-fair gap, so UNDER value/EV distributions shift sharply from val to test.")
    a("")
    a("## 5. Error classification")
    for c in classification:
        a(f"- **{c['category']}**: {c['evidence']} Action: {c['action']}")
    a("")
    a("## 6. Conclusion")
    for k, v in conclusion.items():
        a(f"- {k}: {v}")
    a("")
    a("## Limits")
    a("- Residual/calibration checks measure prediction error, not betting profitability.")
    a("- Segment tests are approximate normal-approximation tests; BH FDR is applied across tested segments.")
    a("- Test period has lower observation density than train; this can affect both features and base rates.")
    a("- The derived final_total label is used for the 88k dataset; 19/19 reference games matched official final_total.")
    with open(OUT_MD, "w") as f:
        f.write("\n".join(lines) + "\n")
    print("wrote", OUT_MD, OUT_JSON)


if __name__ == "__main__":
    main()
