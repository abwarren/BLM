"""Second-Half Peak V2: V1 features + time-aware statistical knowledge features."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict

import pandas as pd

from .data import FEATURE_COLUMNS
from .knowledge import KNOWLEDGE_FEATURES, MODEL_KNOWLEDGE_FEATURES
from .run_eval import (
    chronological_split, evaluate_target, classification_analysis, write_report,
)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="/home/ubuntu/blm/ml/second_half_peak/runs/dataset_all_v2.csv")
    ap.add_argument("--out", default="/home/ubuntu/blm/ml/second_half_peak/runs/eval_v2_stable")
    ap.add_argument("--feature-set", choices=["stable", "all"], default="stable")
    ap.add_argument("--v1-results", default="/home/ubuntu/blm/ml/second_half_peak/runs/eval_all/results.json")
    args = ap.parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    df = pd.read_csv(args.data)
    kfeats = MODEL_KNOWLEDGE_FEATURES if args.feature_set == "stable" else KNOWLEDGE_FEATURES
    feature_cols = FEATURE_COLUMNS + [c for c in kfeats if c in df.columns]
    train, val, test = chronological_split(df)
    split_info = {"n_train": len(train), "n_val": len(val), "n_test": len(test)}
    results: Dict[str, Any] = {}
    pred_rows = []
    for target in ["second_half_peak", "second_half_peak_increment"]:
        results[target] = evaluate_target(
            train, val, test, target, results, pred_rows, None,
            out_dir / "models", feature_cols=feature_cols)
    classification = classification_analysis(train, val, test, out_dir, feature_cols=feature_cols)
    meta = {
        "model_version": f"second-half-peak-v2-knowledge-{args.feature_set}-lgbm",
        "features": feature_cols,
        "knowledge_features": kfeats,
        "train_rows": split_info["n_train"], "val_rows": split_info["n_val"], "test_rows": split_info["n_test"],
    }
    (out_dir / "model_version.json").write_text(json.dumps(meta, indent=2))
    (out_dir / "results.json").write_text(json.dumps(
        {"results": results, "classification": classification, "split": split_info}, indent=2, default=str))
    write_report(out_dir, {"kept": len(df), "games_considered": len(df)}, results, classification, split_info)

    # V1 vs V2 comparison for LightGBM
    v1_path = Path(args.v1_results)
    lines = ["# V1 vs V2 (LightGBM, test set)", ""]
    if v1_path.exists():
        v1 = json.loads(v1_path.read_text())["results"]
        for target in ["second_half_peak", "second_half_peak_increment"]:
            a = v1.get(target, {}).get("lightgbm", {})
            b = results.get(target, {}).get("lightgbm", {})
            lines.append(f"## {target}")
            lines.append("")
            lines.append("| Metric | V1 | V2 | Change |")
            lines.append("|---|---:|---:|---:|")
            for key in ["mae", "rmse", "median_abs_error", "pct_within_5", "pct_within_10", "interval_80_coverage", "interval_90_coverage"]:
                va = a.get(key); vb = b.get(key)
                if va is None or vb is None:
                    continue
                lines.append(f"| {key} | {va:.4f} | {vb:.4f} | {vb-va:+.4f} |")
            lines.append("")
    else:
        lines.append("V1 results file not found; comparison skipped.")
    (out_dir / "comparison_v1_v2.md").write_text("\n".join(lines))
    print("Done V2. Results in", out_dir)


if __name__ == "__main__":
    main()
