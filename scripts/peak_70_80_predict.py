#!/usr/bin/env python3
"""Phase 6: Blind prediction on 1000 test games using first-half data only."""
from __future__ import annotations

import argparse, hashlib, json, pickle, time
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
import pandas as pd
import lightgbm as lgb

BASE = Path("/home/ubuntu/BLM/data/peak_70_80_v1")
PREP = BASE / "prepared"
MODELS = BASE / "models"
PRED = BASE / "predictions"
PRED.mkdir(parents=True, exist_ok=True)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--threshold", type=float, default=0.5)
    args = ap.parse_args()

    # Load model
    model = lgb.Booster(model_file=str(MODELS / "lightgbm.txt"))
    with open(MODELS / "imputer.pkl", "rb") as f:
        imp = pickle.load(f)
    with open(MODELS / "feature_cols.json") as f:
        feature_cols = json.load(f)

    # Load test data (first-half only)
    test_df = pd.read_parquet(PREP / "test.parquet")

    # Ensure column order matches training
    X = test_df[feature_cols].values
    X = imp.transform(X)

    # Predict
    t0 = time.time()
    probs = model.predict(X)
    preds = (probs >= args.threshold).astype(int)
    elapsed = time.time() - t0

    # Build prediction records
    records = []
    for i, row in test_df.iterrows():
        records.append({
            "game_id": row["game_id"],
            "classification": row["classification"],
            "first_seen_at": row["first_seen_at"],
            "prediction_probability": float(probs[i]),
            "predicted_peak_location": None,  # not available from tabular model
            "classification_binary": int(preds[i]),
            "model_version": "peak_70_80_v1_lightgbm",
            "prediction_timestamp": datetime.now(timezone.utc).isoformat(),
            "threshold": args.threshold,
        })

    pred_df = pd.DataFrame(records)
    pred_path = PRED / "predictions.jsonl"
    with open(pred_path, "w") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")

    # Hash the prediction file
    h = hashlib.sha256()
    with open(pred_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    pred_hash = h.hexdigest()

    # Save metadata
    meta = {
        "model_version": "peak_70_80_v1_lightgbm",
        "threshold": args.threshold,
        "n_predictions": len(records),
        "prediction_timestamp": datetime.now(timezone.utc).isoformat(),
        "prediction_file": str(pred_path),
        "prediction_hash_sha256": pred_hash,
        "inference_time_seconds": elapsed,
        "feature_schema": feature_cols,
    }
    (PRED / "prediction_meta.json").write_text(json.dumps(meta, indent=2))

    # Summary
    n_pos = int(preds.sum())
    print(f"Predictions: {len(records)}")
    print(f"Predicted qualifying (70-80%): {n_pos}")
    print(f"Predicted non-qualifying: {len(records) - n_pos}")
    print(f"Inference time: {elapsed:.2f}s")
    print(f"Prediction hash: {pred_hash}")
    print(f"Saved to {pred_path}")

if __name__ == "__main__":
    main()