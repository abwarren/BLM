#!/usr/bin/env python3
"""Phase 7-8: Reveal actual results and evaluate predictions."""
from __future__ import annotations

import json
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.metrics import (confusion_matrix, accuracy_score, precision_score,
                             recall_score, f1_score, roc_auc_score, brier_score_loss)

BASE = Path("/home/ubuntu/BLM/data/peak_70_80_v1")
PREP = BASE / "prepared"
PRED = BASE / "predictions"

def main():
    # Load predictions
    pred_records = []
    with open(PRED / "predictions.jsonl") as f:
        for line in f:
            pred_records.append(json.loads(line))
    pred_df = pd.DataFrame(pred_records)

    # Load test data with actual peak progress
    test_df = pd.read_parquet(PREP / "test.parquet")
    actual_peak = test_df.set_index("game_id")["_actual_peak_pct"]

    # Determine actual qualifying (70-80% = band 7)
    def is_qualifying(pct):
        band = int(float(pct) // 10)
        return 1 if band == 7 else 0

    # Merge
    pred_df["actual_peak_pct"] = pred_df["game_id"].map(actual_peak)
    pred_df["actual_qualifying"] = pred_df["actual_peak_pct"].apply(is_qualifying)

    y_true = pred_df["actual_qualifying"].values
    y_pred = pred_df["classification_binary"].values
    y_prob = pred_df["prediction_probability"].values

    # Confusion matrix
    cm = confusion_matrix(y_true, y_pred)
    tn, fp, fn, tp = cm.ravel()

    metrics = {
        "total_games": len(pred_df),
        "actual_qualifying": int(y_true.sum()),
        "predicted_qualifying": int(y_pred.sum()),
        "true_positive": int(tp),
        "false_positive": int(fp),
        "false_negative": int(fn),
        "true_negative": int(tn),
        "precision": float(precision_score(y_true, y_pred, zero_division=0)),
        "recall": float(recall_score(y_true, y_pred, zero_division=0)),
        "f1": float(f1_score(y_true, y_pred, zero_division=0)),
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "roc_auc": float(roc_auc_score(y_true, y_prob)),
        "brier": float(brier_score_loss(y_true, y_prob)),
        "capture_rate": float(tp / y_true.sum()) if y_true.sum() > 0 else 0.0,
    }

    # By classification
    by_cls = {}
    for cls in pred_df["classification"].unique():
        sub = pred_df[pred_df["classification"] == cls]
        yt = sub["actual_qualifying"].values
        yp = sub["classification_binary"].values
        by_cls[cls] = {
            "n": len(sub),
            "actual_qualifying": int(yt.sum()),
            "predicted_qualifying": int(yp.sum()),
            "tp": int(((yt == 1) & (yp == 1)).sum()),
            "fp": int(((yt == 0) & (yp == 1)).sum()),
            "fn": int(((yt == 1) & (yp == 0)).sum()),
            "tn": int(((yt == 0) & (yp == 0)).sum()),
        }

    metrics["by_classification"] = by_cls

    # Save results
    (BASE / "evaluation_results.json").write_text(json.dumps(metrics, indent=2))

    # Print report
    print("=" * 60)
    print("PHASE 7-8: EVALUATION RESULTS")
    print("=" * 60)
    print(f"Total games: {metrics['total_games']}")
    print(f"Actual qualifying (70-80%): {metrics['actual_qualifying']}")
    print(f"Predicted qualifying: {metrics['predicted_qualifying']}")
    print()
    print("CONFUSION MATRIX:")
    print(f"  True Positive:  {tp}")
    print(f"  False Positive: {fp}")
    print(f"  False Negative: {fn}")
    print(f"  True Negative:  {tn}")
    print()
    print(f"Precision:  {metrics['precision']:.4f}")
    print(f"Recall:     {metrics['recall']:.4f}")
    print(f"F1 Score:   {metrics['f1']:.4f}")
    print(f"Accuracy:   {metrics['accuracy']:.4f}")
    print(f"ROC-AUC:    {metrics['roc_auc']:.4f}")
    print(f"Brier:      {metrics['brier']:.4f}")
    print(f"Capture Rate: {metrics['capture_rate']:.4f}")
    print()
    print("By Classification:")
    for cls, d in by_cls.items():
        print(f"  {cls}: n={d['n']}, actual_qual={d['actual_qualifying']}, "
              f"pred_qual={d['predicted_qualifying']}, TP={d['tp']}, FP={d['fp']}, "
              f"FN={d['fn']}, TN={d['tn']}")
    print()
    print(f"Saved to {BASE / 'evaluation_results.json'}")

    # Save per-game evaluation
    eval_df = pred_df[["game_id", "classification", "first_seen_at",
                        "prediction_probability", "classification_binary",
                        "actual_peak_pct", "actual_qualifying"]]
    eval_df.to_parquet(BASE / "evaluation_per_game.parquet", index=False)

if __name__ == "__main__":
    main()