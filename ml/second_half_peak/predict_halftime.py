"""Live halftime prediction writer for Second-Half Peak V1.

Usage:
  python -m ml.second_half_peak.predict_halftime --game-id <id> --model-dir <dir> --ledger <db>
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict

import pandas as pd
import joblib

from .data import (
    connect, load_game_rows, clean_rows, split_halftime, build_features,
    FEATURE_COLUMNS, DEFAULT_DB,
)
from .ledger import persist_prediction, score_prediction


def build_halftime_features(con, game_id: str):
    g = con.execute(
        "SELECT source_game_id, classification, final_total, status FROM clean_games WHERE source_game_id=?",
        (game_id,)).fetchone()
    if g is None:
        raise ValueError(f"game not found: {game_id}")
    rows = load_game_rows(con, game_id)
    cleaned = clean_rows(rows)
    if not cleaned:
        raise ValueError("no clean rows")
    first, second, meta = split_halftime(cleaned, g["classification"], cleaned[-1]["total_game_minutes"])
    if not first:
        raise ValueError("no first-half rows; cannot build halftime snapshot")
    feats = build_features(first, g["classification"], meta["half_minutes"])
    return feats, dict(g), cleaned, first


def predict_and_persist(db_path: str, game_id: str, model_dir: str, ledger_path: str,
                        model_version: str = "second-half-peak-v1-lgbm") -> Dict[str, Any]:
    con = connect(db_path)
    feats, g, cleaned, first = build_halftime_features(con, game_id)
    con.close()
    X = pd.DataFrame([{c: feats.get(c, float("nan")) for c in FEATURE_COLUMNS}])
    md = Path(model_dir)
    peak_model = joblib.load(md / "second_half_peak_lightgbm.joblib")
    inc_model = joblib.load(md / "second_half_peak_increment_lightgbm.joblib")
    pred_peak = float(peak_model.predict(X)[0])
    pred_inc = float(inc_model.predict(X)[0])
    meta_path = md.parent / "model_version.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    p80 = meta.get("peak_interval_80_bounds") or meta.get("increment_interval_80_bounds") or [0.0, 0.0]
    p90 = meta.get("peak_interval_90_bounds") or meta.get("increment_interval_90_bounds") or [0.0, 0.0]
    record = {
        "game_id": game_id,
        "halftime_ts": first[-1]["captured_at"],
        "halftime_total": float(feats["halftime_total"]),
        "predicted_second_half_peak": pred_peak,
        "predicted_peak_increment": pred_inc,
        "interval_low_80": pred_peak + float(p80[0]),
        "interval_high_80": pred_peak + float(p80[1]),
        "interval_low_90": pred_peak + float(p90[0]),
        "interval_high_90": pred_peak + float(p90[1]),
        "model_version": model_version,
        "target_mode": "halftime",
        "confidence": None,
        "features_json": {k: (None if isinstance(v, float) and v != v else v) for k, v in feats.items()},
    }
    inserted = persist_prediction(ledger_path, record)
    if g["status"] == "ended":
        # outcome only if a second-half peak can be constructed from the rows
        second_peak = max([r["total_points"] for r in cleaned if r["period_order"] is not None and r["period_order"] > 2.5] or [None])
        if second_peak is not None:
            peak_rows = [r for r in cleaned if r["period_order"] is not None and r["period_order"] > 2.5]
            pk = max(peak_rows, key=lambda r: r["total_points"])
            period = {3: "Q3", 4: "Q4", 5: "OT"}.get(int(pk["period_order"]), "OT")
            score_prediction(ledger_path, game_id, model_version,
                             float(second_peak), float(second_peak) - float(feats["halftime_total"]), period)
    record["inserted"] = inserted
    return record


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--game-id", required=True)
    ap.add_argument("--model-dir", default="/home/ubuntu/blm/ml/second_half_peak/runs/eval_all/models")
    ap.add_argument("--ledger", default="/home/ubuntu/blm/ml/second_half_peak/runs/eval_all/halftime_ledger.db")
    ap.add_argument("--model-version", default="second-half-peak-v1-lgbm")
    args = ap.parse_args()
    rec = predict_and_persist(args.db, args.game_id, args.model_dir, args.ledger, args.model_version)
    print(json.dumps(rec, indent=2, default=str))


if __name__ == "__main__":
    main()
