"""Training pipeline for the High-Confidence Opportunity Detection Engine.

Read-only against blm_metrics_clean.db. Produces model artefacts under
ml/models/opportunity_engine_v1/ (created if missing). Uses chronological
splits by game start time.

Targets:
- Peak event probability (qualifying future peak)  -> classifier
- Peak magnitude (future peak increment)           -> regressor
- Peak timing (progress pct of future peak)        -> regressor
- Min event probability (qualifying future min)    -> classifier
- Min magnitude (future min decrement)            -> regressor
- Min timing (progress pct of future min)         -> regressor

"Qualifying" threshold is configurable (default 3.0 points movement).
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import (brier_score_loss, mean_absolute_error,
                            roc_auc_score)
from sklearn.model_selection import train_test_split

from blm_v4.anticipatory_opportunity.data_loader import iter_sampled_games
from blm_v4.anticipatory_opportunity.features import features_at, FEATURE_NAMES
from blm_v4.anticipatory_opportunity.labels import build_labels
from blm_v4.anticipatory_opportunity.calibration import (fit_calibrator,
                                                       confidence_bucket_report,
                                                       precision_at_coverage)

ROOT = Path(os.environ.get("BLM_DATA_ROOT", str(Path(__file__).resolve().parents[2])))
OUT_DIR = ROOT / "ml" / "models" / "opportunity_engine_v1"
MIN_MOVEMENT = 3.0


def build_examples(n_games: int, classification: str | None = None, seed: int = 42):
    examples = []
    for gid, ts, rows in iter_sampled_games(classification=classification, limit=n_games, min_rows=20):
        # chronological: we will sort later; keep ts
        # Build one example per checkpoint with enough future.
        n = len(rows)
        for i in range(n):
            if (n - i - 1) < 3:
                continue
            lab = build_labels(rows, i, game_identity=gid, min_movement=MIN_MOVEMENT)
            feats = features_at(rows, i)
            if feats is None:
                continue
            # current total fallback
            rec = {
                "game_id": gid,
                "start_ts": ts,
                "checkpoint_index": i,
                "features": feats,
                "current_total": lab.current_total,
                "future_peak": lab.future_peak,
                "future_min": lab.future_minimum,
                "peak_increment": lab.peak_increment,
                "min_decrement": lab.min_decrement,
                "peak_timing": lab.peak_timing_progress,
                "min_timing": lab.min_timing_progress,
                "peak_event": 1 if lab.has_future_peak else 0,
                "min_event": 1 if lab.has_future_min else 0,
            }
            examples.append(rec)
    return examples


def to_arrays(examples):
    X = np.array([e["features"] for e in examples], dtype=float)
    y_peak_event = np.array([e["peak_event"] for e in examples], dtype=int)
    y_min_event = np.array([e["min_event"] for e in examples], dtype=int)
    # magnitude targets only where event occurred
    peak_mag = np.array([e["peak_increment"] if e["peak_increment"] is not None else 0.0 for e in examples], dtype=float)
    min_mag = np.array([e["min_decrement"] if e["min_decrement"] is not None else 0.0 for e in examples], dtype=float)
    peak_time = np.array([e["peak_timing"] if e["peak_timing"] is not None else 0.0 for e in examples], dtype=float)
    min_time = np.array([e["min_timing"] if e["min_timing"] is not None else 0.0 for e in examples], dtype=float)
    meta = pd.DataFrame([{k: v for k, v in e.items() if k != "features"} for e in examples])
    return X, y_peak_event, y_min_event, peak_mag, min_mag, peak_time, min_time, meta


def chronological_split(meta, test_size=0.2, val_size=0.1):
    # sort by start_ts then game_id
    order = sorted(range(len(meta)), key=lambda i: (str(meta.iloc[i]["start_ts"]), str(meta.iloc[i]["game_id"])))
    n = len(order)
    n_test = int(n * test_size)
    n_val = int(n * val_size)
    test_idx = order[-n_test:]
    val_idx = order[-(n_test + n_val):-n_test] if n_val > 0 else []
    train_idx = order[:-(n_test + n_val)] if (n_test + n_val) > 0 else order
    return train_idx, val_idx, test_idx


def train_lgb_classifier(Xtr, ytr, Xva, yva):
    dtrain = lgb.Dataset(Xtr, label=ytr, feature_name=FEATURE_NAMES)
    dval = lgb.Dataset(Xva, label=yva, feature_name=FEATURE_NAMES, reference=dtrain)
    params = dict(objective="binary", metric="auc", learning_rate=0.05,
                  num_leaves=31, min_data_in_leaf=50, verbose=-1,
                  num_threads=2, force_col_wise=True)
    model = lgb.train(params, dtrain, num_boost_round=300,
                      valid_sets=[dval], callbacks=[lgb.early_stopping(30, verbose=False)])
    return model


def train_lgb_regressor(Xtr, ytr, Xva, yva):
    dtrain = lgb.Dataset(Xtr, label=ytr, feature_name=FEATURE_NAMES)
    dval = lgb.Dataset(Xva, label=yva, feature_name=FEATURE_NAMES, reference=dtrain)
    params = dict(objective="regression", metric="mae", learning_rate=0.05,
                  num_leaves=31, min_data_in_leaf=50, verbose=-1,
                  num_threads=2, force_col_wise=True)
    model = lgb.train(params, dtrain, num_boost_round=300,
                      valid_sets=[dval], callbacks=[lgb.early_stopping(30, verbose=False)])
    return model


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n-games", type=int, default=800)
    ap.add_argument("--classification", default=None)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    print("Building examples...")
    examples = build_examples(args.n_games, classification=args.classification, seed=args.seed)
    print("n examples:", len(examples))
    if len(examples) < 100:
        print("Not enough examples; aborting.")
        return

    X, ype, yme, pmag, mmag, ptime, mtime, meta = to_arrays(examples)

    train_idx, val_idx, test_idx = chronological_split(meta)
    print("split sizes:", len(train_idx), len(val_idx), len(test_idx))

    Xtr, Xva, Xte = X[train_idx], X[val_idx], X[test_idx]
    ype_tr, ype_va, ype_te = ype[train_idx], ype[val_idx], ype[test_idx]
    yme_tr, yme_va, yme_te = yme[train_idx], yme[val_idx], yme[test_idx]

    # Peak event classifier
    print("Training peak event classifier...")
    peak_clf = train_lgb_classifier(Xtr, ype_tr, Xva, ype_va)
    peak_prob_raw = peak_clf.predict(Xte)
    # calibrate on val
    val_raw = peak_clf.predict(Xva)
    iso = fit_calibrator(val_raw, ype_va, method="isotonic")
    peak_prob_cal = iso.predict(peak_prob_raw)

    print("Peak event AUC (raw):", roc_auc_score(ype_te, peak_prob_raw) if len(set(ype_te)) > 1 else None)
    print("Peak event Brier (cal):", brier_score_loss(ype_te, peak_prob_cal))

    # Min event classifier
    print("Training min event classifier...")
    min_clf = train_lgb_classifier(Xtr, yme_tr, Xva, yme_va)
    min_prob_raw = min_clf.predict(Xte)
    val_raw_min = min_clf.predict(Xva)
    iso_min = fit_calibrator(val_raw_min, yme_va, method="isotonic")
    min_prob_cal = iso_min.predict(min_prob_raw)
    print("Min event AUC (raw):", roc_auc_score(yme_te, min_prob_raw) if len(set(yme_te)) > 1 else None)

    # Magnitude regressors (trained on all, target magnitude; zero where no event)
    print("Training peak magnitude regressor...")
    peak_mag_model = train_lgb_regressor(Xtr, pmag[train_idx], Xva, pmag[val_idx])
    peak_mag_pred = peak_mag_model.predict(Xte)
    print("Peak mag MAE:", mean_absolute_error(pmag[test_idx], peak_mag_pred))

    print("Training min magnitude regressor...")
    min_mag_model = train_lgb_regressor(Xtr, mmag[train_idx], Xva, mmag[val_idx])
    min_mag_pred = min_mag_model.predict(Xte)
    print("Min mag MAE:", mean_absolute_error(mmag[test_idx], min_mag_pred))

    # Timing regressors
    print("Training peak timing regressor...")
    peak_time_model = train_lgb_regressor(Xtr, ptime[train_idx], Xva, ptime[val_idx])
    peak_time_pred = peak_time_model.predict(Xte)
    print("Peak timing MAE:", mean_absolute_error(ptime[test_idx], peak_time_pred))

    print("Training min timing regressor...")
    min_time_model = train_lgb_regressor(Xtr, mtime[train_idx], Xva, mtime[val_idx])
    min_time_pred = min_time_model.predict(Xte)
    print("Min timing MAE:", mean_absolute_error(mtime[test_idx], min_time_pred))

    # Confidence bucket report for peak
    print("\n=== Peak confidence bucket report (calibrated) ===")
    for row in confidence_bucket_report(peak_prob_cal, ype_te):
        print(row)
    print("\n=== Peak precision at coverage ===")
    for row in precision_at_coverage(peak_prob_cal, ype_te):
        print(row)

    print("\n=== Min confidence bucket report (calibrated) ===")
    for row in confidence_bucket_report(min_prob_cal, yme_te):
        print(row)

    # Save artefacts
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    peak_clf.save_model(str(OUT_DIR / "peak_event_lgb.txt"))
    min_clf.save_model(str(OUT_DIR / "min_event_lgb.txt"))
    peak_mag_model.save_model(str(OUT_DIR / "peak_mag_lgb.txt"))
    min_mag_model.save_model(str(OUT_DIR / "min_mag_lgb.txt"))
    peak_time_model.save_model(str(OUT_DIR / "peak_time_lgb.txt"))
    min_time_model.save_model(str(OUT_DIR / "min_time_lgb.txt"))

    # Save calibrators as JSON (isotonic x/y thresholds)
    def _iso_to_dict(cal):
        if cal.method != "isotonic":
            return {"method": cal.method}
        iso = cal._iso
        return {
            "method": "isotonic",
            "X_thresholds": [float(x) for x in iso.X_thresholds_],
            "y_thresholds": [float(y) for y in iso.y_thresholds_],
        }
    (OUT_DIR / "peak_calibrator.json").write_text(json.dumps(_iso_to_dict(iso)))
    (OUT_DIR / "min_calibrator.json").write_text(json.dumps(_iso_to_dict(iso_min)))

    meta_out = {
        "n_games_requested": args.n_games,
        "n_examples": len(examples),
        "split": {"train": len(train_idx), "val": len(val_idx), "test": len(test_idx)},
        "min_movement": MIN_MOVEMENT,
        "feature_names": FEATURE_NAMES,
        "classification": args.classification,
    }
    (OUT_DIR / "metadata.json").write_text(json.dumps(meta_out, indent=2))
    print("Saved to", OUT_DIR)


if __name__ == "__main__":
    main()
