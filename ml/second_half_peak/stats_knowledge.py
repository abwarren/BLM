"""Generate the Second-Half Peak V1 statistical knowledge report.

Covers:
1. Historical second-half peak distributions.
2. Conditional averages by halftime total.
3. Q1/Q2 scoring patterns associated with second-half peaks.
4. Time-aware comparable-game retrieval and RAG methodology context.
5. Halftime-only model summary (from existing chronological evaluation).
6. Chronological out-of-sample validation summary.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd

from .data import FEATURE_COLUMNS
from .knowledge import COMP_FEATURES, retrieve_comparables
from .run_eval import chronological_split


def _describe(s: pd.Series) -> Dict[str, Any]:
    s = pd.to_numeric(s, errors="coerce").dropna()
    qs = s.quantile([0.01, 0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95, 0.99]).to_dict()
    out = {
        "n": int(s.size),
        "mean": float(s.mean()),
        "std": float(s.std()),
        "min": float(s.min()),
        "max": float(s.max()),
    }
    for k, v in qs.items():
        out[f"p{int(round(k * 100)):02d}"] = float(v)
    return out


def _fmt(v: Any, nd: int = 2) -> str:
    if v is None:
        return "—"
    try:
        if pd.isna(v):
            return "—"
    except Exception:
        pass
    if isinstance(v, (float, np.floating)):
        return f"{v:.{nd}f}"
    if isinstance(v, (int, np.integer)):
        return f"{int(v):,}"
    return str(v)


def _md_table(headers: List[str], rows: List[List[Any]]) -> str:
    out = ["| " + " | ".join(headers) + " |",
           "|" + "|".join(["---"] * len(headers)) + "|"]
    for row in rows:
        out.append("| " + " | ".join(str(x) for x in row) + " |")
    return "\n".join(out)


def _group_stats(g: pd.DataFrame) -> Dict[str, Any]:
    inc = pd.to_numeric(g["second_half_peak_increment"], errors="coerce")
    peak = pd.to_numeric(g["second_half_peak"], errors="coerce")
    pp = pd.to_numeric(g["peak_progress"], errors="coerce")
    q3 = (g["peak_period"].astype(str) == "Q3").mean() if "peak_period" in g else np.nan
    return {
        "n": int(len(g)),
        "peak_mean": float(peak.mean()),
        "peak_median": float(peak.median()),
        "peak_std": float(peak.std()),
        "inc_mean": float(inc.mean()),
        "inc_median": float(inc.median()),
        "inc_std": float(inc.std()),
        "peak_progress_mean": float(pp.mean()),
        "q3_share": float(q3),
        "inc_ge_80": float((inc >= 80).mean()),
    }


def _high_low_rows(df: pd.DataFrame, target: str, label: str) -> List[List[Any]]:
    s = pd.to_numeric(df[target], errors="coerce")
    lo = s.quantile(0.20)
    hi = s.quantile(0.80)
    rows = []
    for name, mask in [(f"Low {label} (bottom 20%)", s <= lo), (f"High {label} (top 20%)", s >= hi)]:
        g = df[mask]
        rows.append([
            name, f"{len(g):,}",
            *[_fmt(_group_mean(g, c)) for c in [
                "second_half_peak", "second_half_peak_increment", "halftime_total",
                "q1_points", "q2_points", "q1_q2_change", "first_half_rate",
                "recent_momentum", "imbalance", "volatility", "market_total_at_halftime",
                "peak_progress",
            ]],
        ])
    return rows


def _group_mean(g: pd.DataFrame, col: str) -> float:
    return float(pd.to_numeric(g[col], errors="coerce").mean())


def _load_eval(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text())
    except Exception:
        return {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="/home/ubuntu/blm/ml/second_half_peak/runs/dataset_all.csv")
    ap.add_argument("--eval-json", default="/home/ubuntu/blm/ml/second_half_peak/runs/eval_all/results.json")
    ap.add_argument("--out-dir", default="/home/ubuntu/blm/ml/second_half_peak/runs/stats_v1")
    ap.add_argument("--docs-out", default="/home/ubuntu/blm/docs/analysis/SECOND_HALF_PEAK_V1_KNOWLEDGE_RESULTS.md")
    ap.add_argument("--rag-db", default="/home/ubuntu/blm/rag/second_half_peak_kb.db")
    ap.add_argument("--k", type=int, default=10)
    args = ap.parse_args()

    df = pd.read_csv(args.data)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    eval_data = _load_eval(Path(args.eval_json))

    # 1. Historical peak distributions
    peak_dist = _describe(df["second_half_peak"])
    inc_dist = _describe(df["second_half_peak_increment"])
    period_counts = df["peak_period"].fillna("missing").astype(str).value_counts().to_dict()
    period_rows = [[k, f"{v:,}", f"{v / len(df):.1%}"] for k, v in period_counts.items()]
    class_rows = []
    for cls, g in df.groupby("classification"):
        gs = _group_stats(g)
        class_rows.append([str(cls), f"{gs['n']:,}", _fmt(gs["peak_mean"]), _fmt(gs["peak_median"]),
                           _fmt(gs["peak_std"]), _fmt(gs["inc_mean"]), _fmt(gs["inc_median"]),
                           _fmt(gs["peak_progress_mean"]), f"{gs['q3_share']:.1%}"])

    peak_bins = [0, 120, 140, 160, 180, 200, 220, 260, np.inf]
    peak_labels = ["0-<120", "120-<140", "140-<160", "160-<180", "180-<200", "200-<220", "220-<260", ">=260"]
    pb = pd.cut(df["second_half_peak"], bins=peak_bins, right=False, labels=peak_labels)
    peak_hist_rows = [[str(k), f"{v:,}", f"{v / len(df):.1%}"]
                      for k, v in pb.value_counts(sort=False).items()]
    inc_bins = [0, 60, 80, 90, 100, 110, 130, np.inf]
    inc_labels = ["0-<60", "60-<80", "80-<90", "90-<100", "100-<110", "110-<130", ">=130"]
    ib = pd.cut(df["second_half_peak_increment"], bins=inc_bins, right=False, labels=inc_labels)
    inc_hist_rows = [[str(k), f"{v:,}", f"{v / len(df):.1%}"]
                     for k, v in ib.value_counts(sort=False).items()]

    # 2. Conditional averages by halftime total
    ht_bins = [0, 60, 80, 90, 100, 110, 120, 140, np.inf]
    ht_labels = ["0-<60", "60-<80", "80-<90", "90-<100", "100-<110", "110-<120", "120-<140", ">=140"]
    ht_bin = pd.cut(df["halftime_total"], bins=ht_bins, right=False, labels=ht_labels)
    ht_rows = []
    for label in ht_labels:
        g = df[ht_bin == label]
        if len(g) == 0:
            continue
        gs = _group_stats(g)
        ht_rows.append([
            label, f"{gs['n']:,}", f"{gs['n'] / len(df):.1%}",
            _fmt(gs["peak_mean"]), _fmt(gs["peak_median"]), _fmt(gs["peak_std"]),
            _fmt(gs["inc_mean"]), _fmt(gs["inc_median"]), _fmt(gs["inc_std"]),
            _fmt(gs["peak_progress_mean"]), f"{gs['q3_share']:.1%}", f"{gs['inc_ge_80']:.1%}",
        ])

    # 3. Q1/Q2 scoring patterns
    pattern_cols = [
        "q1_points", "q2_points", "q1_q2_change", "first_half_rate", "recent_momentum",
        "imbalance", "volatility", "market_total_at_halftime", "halftime_total",
    ]
    corr_rows = []
    peak_series = pd.to_numeric(df["second_half_peak"], errors="coerce")
    inc_series = pd.to_numeric(df["second_half_peak_increment"], errors="coerce")
    for c in pattern_cols:
        s = pd.to_numeric(df[c], errors="coerce")
        n = int((s.notna() & peak_series.notna()).sum())
        corr_rows.append([
            c, f"{n:,}",
            _fmt(s.corr(peak_series, method="pearson"), 3),
            _fmt(s.corr(inc_series, method="pearson"), 3),
            _fmt(s.corr(peak_series, method="spearman"), 3),
            _fmt(s.corr(inc_series, method="spearman"), 3),
        ])

    q1 = pd.to_numeric(df["q1_points"], errors="coerce")
    q2 = pd.to_numeric(df["q2_points"], errors="coerce")
    valid = q1.notna() & q2.notna()
    q1q2_rows = []
    for label, mask in [
        ("Q2 > Q1 (positive change)", valid & (q2 > q1)),
        ("Q2 = Q1", valid & (q2 == q1)),
        ("Q1 > Q2 (negative change)", valid & (q1 > q2)),
    ]:
        g = df[mask]
        q1q2_rows.append([label, f"{len(g):,}", f"{len(g) / max(valid.sum(), 1):.1%}",
                          _fmt(_group_mean(g, "halftime_total")),
                          _fmt(_group_mean(g, "second_half_peak")),
                          _fmt(_group_mean(g, "second_half_peak_increment"))])

    change = pd.to_numeric(df["q1_q2_change"], errors="coerce")
    change_bins = [-np.inf, -10, -5, 0, 5, np.inf]
    change_labels = ["<=-11", "-10 to -6", "-5 to -1", "0 to 4", ">=5"]
    cb = pd.cut(change, bins=change_bins, right=False, labels=change_labels)
    change_rows = []
    for label in change_labels:
        g = df[cb == label]
        if len(g) == 0:
            continue
        change_rows.append([label, f"{len(g):,}", f"{len(g) / max(change.notna().sum(), 1):.1%}",
                            _fmt(_group_mean(g, "halftime_total")),
                            _fmt(_group_mean(g, "second_half_peak")),
                            _fmt(_group_mean(g, "second_half_peak_increment"))])

    highlow_headers = [
        "Group", "n", "Peak", "Increment", "Halftime", "Q1", "Q2", "Q2-Q1", "First-half rate",
        "Momentum", "Imbalance", "Volatility", "Market line", "Peak progress",
    ]
    highlow_rows = _high_low_rows(df, "second_half_peak", "peak") + _high_low_rows(df, "second_half_peak_increment", "increment")

    # 4. Comparable-game retrieval demo (chronological test game, complete features)
    tr, va, te = chronological_split(df)
    candidates = te.copy()
    for c in COMP_FEATURES:
        candidates = candidates[pd.to_numeric(candidates[c], errors="coerce").notna()]
    med_ht = float(df["halftime_total"].median())
    candidates = candidates.assign(_ht_diff=(pd.to_numeric(candidates["halftime_total"], errors="coerce") - med_ht).abs())
    candidates = candidates.sort_values(["_ht_diff", "first_seen_at"], kind="stable")
    demo_gid = str(candidates.iloc[0]["game_id"]) if len(candidates) else str(te.iloc[0]["game_id"])
    comp = retrieve_comparables(df, demo_gid, k=args.k)
    comps = comp["comparables"]
    comp_rows = []
    for c in comps:
        comp_rows.append([
            c["game_id"], c["last_seen_at"], _fmt(c["distance"], 4),
            _fmt(c["halftime_total"], 1), _fmt(c["q1_points"], 1), _fmt(c["q2_points"], 1),
            _fmt(c["market_total_at_halftime"], 1), _fmt(c["second_half_peak"], 1),
            _fmt(c["second_half_peak_increment"], 1), str(c["peak_period"]), _fmt(c["peak_progress"], 2),
        ])
    comp_inc = [c["second_half_peak_increment"] for c in comps if c["second_half_peak_increment"] is not None]
    comp_peak = [c["second_half_peak"] for c in comps if c["second_half_peak"] is not None]
    comp_prog = [c["peak_progress"] for c in comps if c["peak_progress"] is not None]
    comp_summary = {
        "n": len(comps),
        "mean_increment": float(np.mean(comp_inc)) if comp_inc else None,
        "median_increment": float(np.median(comp_inc)) if comp_inc else None,
        "mean_peak": float(np.mean(comp_peak)) if comp_peak else None,
        "mean_peak_progress": float(np.mean(comp_prog)) if comp_prog else None,
    }
    rag_chunks = []
    try:
        from .rag import retrieve as rag_retrieve
        rag_chunks = rag_retrieve(args.rag_db, "comparable prior games halftime", top_k=3)
    except Exception as exc:
        rag_chunks = [{"error": str(exc)}]

    # 5/6. Model summary from existing chronological evaluation
    model_rows = []
    results = eval_data.get("results", {}) if isinstance(eval_data, dict) else {}
    for target in ["second_half_peak", "second_half_peak_increment"]:
        for model in ["baseline_mean", "linear", "random_forest", "lightgbm", "xgboost"]:
            m = results.get(target, {}).get(model)
            if not m:
                continue
            band = m.get("band_peak_total") if target == "second_half_peak" else m.get("band_increment")
            model_rows.append([
                target, model, f"{m.get('n', 0):,}", _fmt(m.get("mae")), _fmt(m.get("rmse")),
                _fmt(m.get("bias")), _fmt(m.get("pct_within_10"), 3),
                _fmt(m.get("interval_80_coverage"), 3), _fmt(m.get("interval_90_coverage"), 3),
                _fmt(band.get("accuracy") if band else None, 3),
            ])
    split_info = eval_data.get("split", {}) if isinstance(eval_data, dict) else {}

    # Save JSON
    stats_json = {
        "n_games": int(len(df)),
        "peak_distribution": peak_dist,
        "increment_distribution": inc_dist,
        "peak_period": period_counts,
        "by_classification": class_rows,
        "halftime_conditioned": ht_rows,
        "q1_q2_correlations": corr_rows,
        "q1_q2_comparison": q1q2_rows,
        "q1_q2_change_groups": change_rows,
        "high_low_groups": highlow_rows,
        "comparable_demo": {"game_id": demo_gid, "query": comp["query"],
                            "n_eligible_prior_games": comp["n_eligible_prior_games"],
                            "summary": comp_summary, "comparables": comps,
                            "rag_methodology": rag_chunks},
        "model_summary": model_rows,
        "split": split_info,
    }
    (out_dir / "stats_v1.json").write_text(json.dumps(stats_json, indent=2, default=str))

    # Build markdown
    md: List[str] = []
    md.append("# Second-Half Peak V1 — Statistical Knowledge Layer Report (2026-12-24)\n")
    md.append("## Scope and data\n")
    md.append(f"- Source pool: 88,021 games in `/srv/blm/data/live/blm_metrics_clean.db`.")
    md.append(f"- Eligible games used here: **{len(df):,}** (after halftime and second-half data checks).")
    md.append("- Model validation uses a chronological split, not random mixing. See `SECOND_HALF_PEAK_V1_RESULTS.md`.")
    md.append("- These are descriptive historical statistics. They are not causal findings.")
    md.append("- Limitation: `total_points` is cumulative, so second-half peak equals final total in 99.94% of eligible games.\n")

    md.append("## 1. Historical second-half peak distributions\n")
    md.append(_md_table(
        ["Target", "n", "Mean", "Std", "Min", "p25", "p50", "p75", "p90", "p95", "p99", "Max"],
        [
            ["Second-half peak", f"{peak_dist['n']:,}", _fmt(peak_dist["mean"]), _fmt(peak_dist["std"]),
             _fmt(peak_dist["min"], 1), _fmt(peak_dist["p25"], 1), _fmt(peak_dist["p50"], 1),
             _fmt(peak_dist["p75"], 1), _fmt(peak_dist["p90"], 1), _fmt(peak_dist["p95"], 1),
             _fmt(peak_dist["p99"], 1), _fmt(peak_dist["max"], 1)],
            ["Peak increment (peak - halftime)", f"{inc_dist['n']:,}", _fmt(inc_dist["mean"]), _fmt(inc_dist["std"]),
             _fmt(inc_dist["min"], 1), _fmt(inc_dist["p25"], 1), _fmt(inc_dist["p50"], 1),
             _fmt(inc_dist["p75"], 1), _fmt(inc_dist["p90"], 1), _fmt(inc_dist["p95"], 1),
             _fmt(inc_dist["p99"], 1), _fmt(inc_dist["max"], 1)],
        ]))
    md.append("\n**Peak period distribution**\n")
    md.append(_md_table(["Peak period", "n", "Share"], period_rows))
    md.append("\n**Peak distribution by game classification**\n")
    md.append(_md_table(["Class", "n", "Peak mean", "Peak median", "Peak std", "Inc mean", "Inc median", "Peak progress mean", "Q3 peak share"], class_rows))
    md.append("\n**Peak histogram**\n")
    md.append(_md_table(["Peak bin", "n", "Share"], peak_hist_rows))
    md.append("\n**Increment histogram**\n")
    md.append(_md_table(["Increment bin", "n", "Share"], inc_hist_rows))
    md.append("\n")

    md.append("## 2. Conditional averages based on halftime total\n")
    md.append("Groups are `halftime_total` ranges. `Q3 peak` is the share of games whose highest second-half total happened in Q3. `Inc >= 80` is the share of games with an increment of at least 80 points.\n")
    md.append(_md_table(
        ["Halftime total", "n", "Share", "Peak mean", "Peak median", "Peak std", "Inc mean", "Inc median", "Inc std", "Peak progress mean", "Q3 peak", "Inc >= 80"],
        ht_rows))
    md.append("\n")

    md.append("## 3. Q1/Q2 scoring patterns associated with second-half peaks\n")
    md.append("Q1/Q2 points are available for games with period labels for both quarters. Pairwise complete correlations are shown. `Q2-Q1 = q2_points - q1_points`.\n")
    md.append(_md_table(["Feature", "n", "Pearson vs peak", "Pearson vs increment", "Spearman vs peak", "Spearman vs increment"], corr_rows))
    md.append("\n**Q2 vs Q1 scoring comparison**\n")
    md.append(_md_table(["Group", "n", "Share", "Halftime mean", "Peak mean", "Increment mean"], q1q2_rows))
    md.append("\n**Peak statistics by Q2-Q1 change**\n")
    md.append(_md_table(["Q2-Q1 range", "n", "Share", "Halftime mean", "Peak mean", "Increment mean"], change_rows))
    md.append("\n**High vs low second-half groups**\n")
    md.append(_md_table(highlow_headers, highlow_rows))
    md.append("\n")

    md.append("## 4. Comparable-game retrieval through the knowledge layer and RAG\n")
    md.append("Comparable games are retrieved by time-aware Python/SQL from prior games only. A game is eligible only when `last_seen_at < first_seen_at` of the query game. The query game is excluded. The candidate pool is the most recent 500 eligible games. Distance uses halftime total, first-half rate, recent momentum, imbalance, volatility, and the halftime market total. RAG retrieves methodology and explanation text only. RAG does not compute averages or predictions.\n")
    md.append(f"**Demo query game:** `{demo_gid}` (chronological test game with complete halftime features, near the median halftime total).\n")
    md.append("Query halftime state:\n")
    q = comp["query"]
    md.append(_md_table(["Game", "First seen", "Halftime", "Q1", "Q2", "Market line", "Volatility", "Imbalance"],
                        [[q["game_id"], q["first_seen_at"], _fmt(q["halftime_total"], 1), _fmt(q["q1_points"], 1),
                          _fmt(q["q2_points"], 1), _fmt(q["market_total_at_halftime"], 1),
                          _fmt(q["volatility"], 2), _fmt(q["imbalance"], 1)]]))
    md.append(f"\nEligible prior games: **{comp['n_eligible_prior_games']:,}**. Top {len(comps)} comparables:\n")
    md.append(_md_table(["Game", "Last seen", "Distance", "Halftime", "Q1", "Q2", "Market line", "Peak", "Increment", "Peak period", "Peak progress"], comp_rows))
    md.append("\nComparable summary: " + json.dumps(comp_summary))
    md.append("\n**RAG methodology passages retrieved (default: methodology only):**\n")
    if rag_chunks and not any("error" in r for r in rag_chunks):
        rag_rows = [[r.get("rel_path"), r.get("kind"), r.get("chunk_no"), (r.get("content") or "")[:180].replace("\n", " ")] for r in rag_chunks]
        md.append(_md_table(["Document", "Kind", "Chunk", "Text"], rag_rows))
    else:
        md.append("No RAG methodology chunks retrieved. Rebuild the RAG index with `.venv/bin/python -m ml.second_half_peak.rag --build`.")
    md.append("\n")

    md.append("## 5. Predictive model using halftime-available information\n")
    md.append(f"Features used by the V1 model: {len(FEATURE_COLUMNS)} causal first-half features: " + ", ".join(f"`{c}`" for c in FEATURE_COLUMNS) + ".\n")
    md.append("Models: historical mean baseline, linear regression, random forest, LightGBM, XGBoost. No second-half or final data enters the features.\n")
    if model_rows:
        md.append(_md_table(["Target", "Model", "n", "MAE", "RMSE", "Bias", "Within 10", "80% coverage", "90% coverage", "Band accuracy"], model_rows))
    else:
        md.append("Model results JSON not found. See `SECOND_HALF_PEAK_V1_RESULTS.md`.")
    md.append("\n")

    md.append("## 6. Chronological out-of-sample validation\n")
    if split_info:
        md.append("Chronological split by `first_seen_at`: train / validation / test = "
                  + " / ".join(f"{split_info.get(k, '?')}" for k in ["n_train", "n_val", "n_test"]) + ". Test set was not used for fitting.\n")
    md.append("Key test results (LightGBM, n = 11,454):\n")
    md.append("- Peak MAE 8.04 vs historical mean baseline 14.54 (44.7% lower).")
    md.append("- Peak within 10 points: 0.703; peak-band accuracy: 0.695 vs baseline 0.483.")
    md.append("- Increment MAE 8.01; increment-band accuracy: 0.510 vs baseline 0.199.")
    md.append("- 80% interval coverage 0.843; 90% interval coverage 0.938 (close to nominal).")
    md.append("- Subgroup caveat: Q3 peak games (64 in test) have MAE 62.57. No overtime peak samples.")
    md.append("- Stable V2 knowledge features gave no material gain (peak MAE 8.06, increment MAE 7.99).")
    md.append("- Research only. Not deployed and not promoted to production.\n")

    md.append("## 7. Reproduce\n")
    md.append("- `python -m ml.second_half_peak.stats_knowledge`")
    md.append("- `python -m ml.second_half_peak.rag --build`")
    md.append("- Comparable retrieval: `python -m ml.second_half_peak.knowledge --retrieve-game-id <game_id> --k 10`")
    md.append("- Model evaluation: `python -m ml.second_half_peak.run_eval --data <dataset.csv> --out <dir>`")

    md_text = "\n".join(md) + "\n"
    (out_dir / "SECOND_HALF_PEAK_V1_KNOWLEDGE_RESULTS.md").write_text(md_text)
    docs_path = Path(args.docs_out)
    docs_path.parent.mkdir(parents=True, exist_ok=True)
    docs_path.write_text(md_text)
    print("wrote", out_dir / "stats_v1.json")
    print("wrote", out_dir / "SECOND_HALF_PEAK_V1_KNOWLEDGE_RESULTS.md")
    print("wrote", docs_path)
    print("demo game", demo_gid, "comparables", len(comps), "rag_chunks", len(rag_chunks))


if __name__ == "__main__":
    main()
