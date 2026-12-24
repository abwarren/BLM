"""Train and evaluate the Second-Half Peak Prediction V1 models."""
from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd
import joblib

from .data import FEATURE_COLUMNS, build_dataset, DEFAULT_DB
from .ledger import persist_prediction, score_prediction

RANDOM_STATE = 42


def chronological_split(df: pd.DataFrame, ratios=(0.70, 0.15, 0.15)):
    df = df.sort_values("first_seen_at").reset_index(drop=True)
    n = len(df)
    n_train = int(n * ratios[0])
    n_val = int(n * ratios[1])
    train = df.iloc[:n_train].reset_index(drop=True)
    val = df.iloc[n_train:n_train + n_val].reset_index(drop=True)
    test = df.iloc[n_train + n_val:].reset_index(drop=True)
    return train, val, test


def regression_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> Dict[str, float]:
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    err = y_pred - y_true
    ae = np.abs(err)
    return {
        "n": int(len(y_true)),
        "mae": float(np.mean(ae)) if len(ae) else float("nan"),
        "rmse": float(np.sqrt(np.mean(err ** 2))) if len(err) else float("nan"),
        "bias": float(np.mean(err)) if len(err) else float("nan"),
        "median_abs_error": float(np.median(ae)) if len(ae) else float("nan"),
        "pct_within_3": float(np.mean(ae <= 3.0)) if len(ae) else float("nan"),
        "pct_within_5": float(np.mean(ae <= 5.0)) if len(ae) else float("nan"),
        "pct_within_10": float(np.mean(ae <= 10.0)) if len(ae) else float("nan"),
    }


def peak_band(x: np.ndarray, edges: List[float]) -> np.ndarray:
    return np.digitize(np.asarray(x, dtype=float), edges, right=False) - 1


def band_metrics(y_true: np.ndarray, y_pred: np.ndarray, edges: List[float]) -> Dict[str, Any]:
    yt = peak_band(y_true, edges)
    yp = peak_band(y_pred, edges)
    acc = float(np.mean(yt == yp)) if len(yt) else float("nan")
    classes = sorted(set(yt.tolist()) | set(yp.tolist()))
    f1s = []
    for c in classes:
        tp = int(np.sum((yt == c) & (yp == c)))
        fp = int(np.sum((yt != c) & (yp == c)))
        fn = int(np.sum((yt == c) & (yp != c)))
        if tp + fp + fn == 0:
            continue
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1s.append(2 * prec * rec / (prec + rec) if (prec + rec) else 0.0)
    return {"accuracy": acc, "macro_f1": float(np.mean(f1s)) if f1s else float("nan"),
            "n_classes_true": int(len(set(yt.tolist())))}


def interval_bounds(residuals: np.ndarray, level: float) -> Tuple[float, float]:
    alpha = (1.0 - level) / 2.0
    lo = float(np.quantile(residuals, alpha))
    hi = float(np.quantile(residuals, 1.0 - alpha))
    return lo, hi


def coverage(y_true: np.ndarray, y_pred: np.ndarray, lo: float, hi: float) -> float:
    low = y_pred + lo
    high = y_pred + hi
    return float(np.mean((y_true >= low) & (y_true <= high))) if len(y_true) else float("nan")


def get_models():
    models = {}
    from sklearn.linear_model import LinearRegression
    from sklearn.ensemble import RandomForestRegressor
    from sklearn.pipeline import Pipeline
    from sklearn.impute import SimpleImputer
    from sklearn.preprocessing import StandardScaler
    models["linear"] = lambda: Pipeline([
        ("imp", SimpleImputer(strategy="median")),
        ("scale", StandardScaler()),
        ("reg", LinearRegression()),
    ])
    models["random_forest"] = lambda: Pipeline([
        ("imp", SimpleImputer(strategy="median")),
        ("reg", RandomForestRegressor(n_estimators=200, random_state=RANDOM_STATE, n_jobs=6, min_samples_leaf=3)),
    ])
    try:
        from lightgbm import LGBMRegressor
        models["lightgbm"] = lambda: LGBMRegressor(
            n_estimators=300, learning_rate=0.05, num_leaves=31,
            random_state=RANDOM_STATE, n_jobs=6, verbose=-1)
    except Exception:
        pass
    try:
        from xgboost import XGBRegressor
        models["xgboost"] = lambda: XGBRegressor(
            n_estimators=300, max_depth=6, learning_rate=0.05,
            random_state=RANDOM_STATE, n_jobs=6, tree_method="hist")
    except Exception:
        pass
    return models


def evaluate_target(train: pd.DataFrame, val: pd.DataFrame, test: pd.DataFrame,
                    target: str, out: Dict[str, Any], pred_rows: List[Dict[str, Any]],
                    ledger_path: str | None = None, model_dir: Path | None = None,
                    feature_cols: List[str] | None = None) -> Dict[str, Any]:
    cols = feature_cols or FEATURE_COLUMNS
    Xtr = train[cols].astype(float)
    Xva = val[cols].astype(float)
    Xte = test[cols].astype(float)
    ytr = train[target].to_numpy(dtype=float)
    yva = val[target].to_numpy(dtype=float)
    yte = test[target].to_numpy(dtype=float)

    results: Dict[str, Any] = {}
    # Baseline: historical average increment from training set
    if target == "second_half_peak_increment":
        base_pred = np.full(len(yte), float(np.mean(ytr)))
    else:
        mean_inc = float(np.mean(train["second_half_peak_increment"].to_numpy(dtype=float)))
        base_pred = test["halftime_total"].to_numpy(dtype=float) + mean_inc
    val_base = np.full(len(yva), float(np.mean(ytr))) if target == "second_half_peak_increment" else \
        val["halftime_total"].to_numpy(dtype=float) + float(np.mean(train["second_half_peak_increment"].to_numpy(dtype=float)))
    res_base = yva - val_base
    lo80, hi80 = interval_bounds(res_base, 0.80)
    lo90, hi90 = interval_bounds(res_base, 0.90)
    r = regression_metrics(yte, base_pred)
    r["interval_80_coverage"] = coverage(yte, base_pred, lo80, hi80)
    r["interval_90_coverage"] = coverage(yte, base_pred, lo90, hi90)
    r["interval_80_width"] = float(hi80 - lo80)
    r["interval_90_width"] = float(hi90 - lo90)
    r["interval_80_bounds"] = [lo80, hi80]
    r["interval_90_bounds"] = [lo90, hi90]
    r["band_peak_total"] = band_metrics(yte, base_pred, PEAK_TOTAL_EDGES) if target == "second_half_peak" else None
    r["band_increment"] = band_metrics(yte, base_pred, INCREMENT_EDGES) if target == "second_half_peak_increment" else None
    results["baseline_mean"] = r

    models = get_models()
    for name, factory in models.items():
        try:
            model = factory()
            model.fit(Xtr, ytr)
            if name == "lightgbm" and model_dir is not None:
                model_dir.mkdir(parents=True, exist_ok=True)
                joblib.dump(model, model_dir / f"{target}_lightgbm.joblib")
            pva = model.predict(Xva)
            pte = model.predict(Xte)
            res = yva - pva
            lo80, hi80 = interval_bounds(res, 0.80)
            lo90, hi90 = interval_bounds(res, 0.90)
            m = regression_metrics(yte, pte)
            m["interval_80_coverage"] = coverage(yte, pte, lo80, hi80)
            m["interval_90_coverage"] = coverage(yte, pte, lo90, hi90)
            m["interval_80_width"] = float(hi80 - lo80)
            m["interval_90_width"] = float(hi90 - lo90)
            m["interval_80_bounds"] = [lo80, hi80]
            m["interval_90_bounds"] = [lo90, hi90]
            m["band_peak_total"] = band_metrics(yte, pte, PEAK_TOTAL_EDGES) if target == "second_half_peak" else None
            m["band_increment"] = band_metrics(yte, pte, INCREMENT_EDGES) if target == "second_half_peak_increment" else None
            results[name] = m
            # subgroup metrics on test for this model
            results[name]["subgroups"] = subgroup_metrics(test, yte, pte)
            if name == "lightgbm":
                for i, row in test.iterrows():
                    pred_rows.append({
                        "game_id": row["game_id"], "target": target, "model": name,
                        "actual": float(yte[i]), "prediction": float(pte[i]),
                        "residual_low_80": lo80, "residual_high_80": hi80,
                        "residual_low_90": lo90, "residual_high_90": hi90,
                    })
        except Exception as e:
            results[name] = {"error": str(e)}
    return results


PEAK_TOTAL_EDGES = [0, 100, 125, 150, 175, 200, 225, 250, 10000]
INCREMENT_EDGES = [0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 10000]


def subgroup_metrics(test: pd.DataFrame, y_true: np.ndarray, y_pred: np.ndarray) -> Dict[str, Any]:
    out = {}
    groups = {
        "peak_period": test["peak_period"].astype(str).to_numpy(),
    }
    ht = test["halftime_total"].to_numpy(dtype=float)
    buckets = np.where(ht < 80, "<80", np.where(ht < 100, "80-100", np.where(ht < 120, "100-120", ">=120")))
    groups["halftime_total_bucket"] = buckets
    groups["classification"] = test["classification"].astype(str).to_numpy()
    for gname, vals in groups.items():
        out[gname] = {}
        for v in sorted(set(vals.tolist())):
            mask = vals == v
            if int(mask.sum()) == 0:
                continue
            m = regression_metrics(y_true[mask], y_pred[mask])
            out[gname][v] = m
    return out


def classification_analysis(train: pd.DataFrame, val: pd.DataFrame, test: pd.DataFrame,
                            out_dir: Path, feature_cols: List[str] | None = None) -> Dict[str, Any]:
    """Analyse 'meaningful additional peak' thresholds and classifier quality."""
    from sklearn.pipeline import Pipeline
    from sklearn.impute import SimpleImputer
    from sklearn.preprocessing import StandardScaler
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import roc_auc_score, accuracy_score, precision_score, recall_score, f1_score
    res = {}
    cols = feature_cols or FEATURE_COLUMNS
    Xtr = train[cols].astype(float)
    Xva = val[cols].astype(float)
    Xte = test[cols].astype(float)
    inc_tr = train["second_half_peak_increment"].to_numpy(dtype=float)
    inc_va = val["second_half_peak_increment"].to_numpy(dtype=float)
    inc_te = test["second_half_peak_increment"].to_numpy(dtype=float)
    for thr in [40, 60, 80, 100]:
        ytr = (inc_tr >= thr).astype(int)
        yva = (inc_va >= thr).astype(int)
        yte = (inc_te >= thr).astype(int)
        entry = {
            "threshold": thr,
            "positive_train": int(ytr.sum()),
            "positive_val": int(yva.sum()),
            "positive_test": int(yte.sum()),
            "n_train": int(len(ytr)),
            "n_test": int(len(yte)),
        }
        if len(set(ytr.tolist())) > 1 and len(set(yte.tolist())) > 1:
            clf = Pipeline([("imp", SimpleImputer(strategy="median")),
                            ("scale", StandardScaler()),
                            ("clf", LogisticRegression(max_iter=2000))])
            clf.fit(Xtr, ytr)
            p = clf.predict(Xte)
            prob = clf.predict_proba(Xte)[:, 1]
            entry.update({
                "auc": float(roc_auc_score(yte, prob)),
                "accuracy": float(accuracy_score(yte, p)),
                "precision": float(precision_score(yte, p, zero_division=0)),
                "recall": float(recall_score(yte, p, zero_division=0)),
                "f1": float(f1_score(yte, p, zero_division=0)),
            })
        res[str(thr)] = entry
    (out_dir / "classification_analysis.json").write_text(json.dumps(res, indent=2))
    return res


def write_report(out_dir: Path, summary: Dict[str, Any], results: Dict[str, Any],
                 classification: Dict[str, Any], split_info: Dict[str, Any]):
    lines = []
    lines.append("# Second-Half Peak V1 Results")
    lines.append("")
    lines.append("## Data split")
    lines.append("")
    lines.append(f"- Games kept: {summary.get('kept')} (considered {summary.get('games_considered')})")
    lines.append(f"- Train / Val / Test: {split_info['n_train']} / {split_info['n_val']} / {split_info['n_test']}")
    lines.append("- Chronological split by first_seen_at. Test set not used for fitting.")
    lines.append("")
    for target, tdata in results.items():
        lines.append(f"## Target: {target}")
        lines.append("")
        lines.append("| Model | n | MAE | RMSE | Bias | MedAE | <=3 | <=5 | <=10 | 80% cov | 90% cov | PeakBand Acc | IncBand Acc |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        for name, m in tdata.items():
            if "error" in m:
                lines.append(f"| {name} | error: {m['error']} |")
                continue
            pb = m.get("band_peak_total") or {}
            ib = m.get("band_increment") or {}
            lines.append(
                f"| {name} | {m['n']} | {m['mae']:.2f} | {m['rmse']:.2f} | {m['bias']:.2f} | {m['median_abs_error']:.2f} | "
                f"{m['pct_within_3']:.3f} | {m['pct_within_5']:.3f} | {m['pct_within_10']:.3f} | "
                f"{m.get('interval_80_coverage', float('nan')):.3f} | {m.get('interval_90_coverage', float('nan')):.3f} | "
                f"{pb.get('accuracy', float('nan')):.3f} | {ib.get('accuracy', float('nan')):.3f} |")
        lines.append("")
    lines.append("## Threshold analysis (meaningful additional peak)")
    lines.append("")
    lines.append("| Increment threshold | Positive train | Positive test | AUC | Accuracy | F1 |")
    lines.append("|---:|---:|---:|---:|---:|---:|")
    for thr, e in classification.items():
        lines.append(f"| {thr} | {e['positive_train']} | {e['positive_test']} | {e.get('auc', float('nan')):.3f} | {e.get('accuracy', float('nan')):.3f} | {e.get('f1', float('nan')):.3f} |")
    lines.append("")
    (out_dir / "results.md").write_text("\n".join(lines))


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--data", default="/home/ubuntu/blm/ml/second_half_peak/runs/dataset.csv")
    ap.add_argument("--max-games", type=int, default=10000)
    ap.add_argument("--out", default="/home/ubuntu/blm/ml/second_half_peak/runs/eval")
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--ledger", default=None)
    args = ap.parse_args()
    out_dir = Path(args.out); out_dir.mkdir(parents=True, exist_ok=True)
    data_path = Path(args.data)
    if args.rebuild or not data_path.exists():
        df, summary = build_dataset(args.db, args.max_games, 0, str(data_path))
        (out_dir / "dataset_summary.json").write_text(json.dumps(summary, indent=2, default=str))
    else:
        df = pd.read_csv(data_path) if data_path.suffix == ".csv" else pd.read_parquet(data_path)
        summary = {"kept": len(df), "games_considered": len(df)}
    train, val, test = chronological_split(df)
    split_info = {"n_train": len(train), "n_val": len(val), "n_test": len(test)}
    (out_dir / "split_info.json").write_text(json.dumps(split_info, indent=2))
    results = {}
    pred_rows = []
    for target in ["second_half_peak", "second_half_peak_increment"]:
        results[target] = evaluate_target(train, val, test, target, results, pred_rows, args.ledger, out_dir / "models")
    classification = classification_analysis(train, val, test, out_dir)
    (out_dir / "results.json").write_text(json.dumps({"results": results, "classification": classification, "split": split_info}, indent=2, default=str))
    # Model version metadata
    lgb_inc = results["second_half_peak_increment"].get("lightgbm", {})
    lgb_pk = results["second_half_peak"].get("lightgbm", {})
    meta = {"model_version": "second-half-peak-v1-lgbm", "created_utc": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
            "features": FEATURE_COLUMNS, "targets": ["second_half_peak", "second_half_peak_increment"],
            "train_rows": split_info["n_train"], "val_rows": split_info["n_val"], "test_rows": split_info["n_test"],
            "increment_interval_80_bounds": lgb_inc.get("interval_80_bounds"),
            "increment_interval_90_bounds": lgb_inc.get("interval_90_bounds"),
            "peak_interval_80_bounds": lgb_pk.get("interval_80_bounds"),
            "peak_interval_90_bounds": lgb_pk.get("interval_90_bounds")}
    (out_dir / "model_version.json").write_text(json.dumps(meta, indent=2))
    write_report(out_dir, summary, results, classification, split_info)
    # Persist test predictions from lightgbm into an immutable ledger.
    ledger = args.ledger or str(out_dir / "halftime_ledger.db")
    model_version = "second-half-peak-v1-lgbm"
    # Re-fit lightgbm on train for ledger (test predictions already in pred_rows)
    for r in pred_rows:
        if r["target"] != "second_half_peak_increment":
            continue
        row = test.loc[test["game_id"] == r["game_id"]]
        if row.empty:
            continue
        hr = row.iloc[0]
        pred_peak = float(hr["halftime_total"]) + float(r["prediction"])
        persist_prediction(ledger, {
            "game_id": r["game_id"], "halftime_ts": hr["halftime_ts"],
            "halftime_total": float(hr["halftime_total"]),
            "predicted_second_half_peak": pred_peak,
            "predicted_peak_increment": float(r["prediction"]),
            "interval_low_80": pred_peak + r["residual_low_80"],
            "interval_high_80": pred_peak + r["residual_high_80"],
            "interval_low_90": pred_peak + r["residual_low_90"],
            "interval_high_90": pred_peak + r["residual_high_90"],
            "model_version": model_version, "target_mode": "halftime",
            "confidence": None,
            "features_json": {c: (float(hr[c]) if pd.notna(hr[c]) else None) for c in FEATURE_COLUMNS},
        })
        score_prediction(ledger, r["game_id"], model_version,
                         float(hr["second_half_peak"]), float(hr["second_half_peak_increment"]),
                         str(hr["peak_period"]))
    print("Done. Results in", out_dir, "ledger", ledger)


if __name__ == "__main__":
    main()
