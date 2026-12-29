"""Evaluate existing Opportunity Engine V1 artefacts on eligible clean rows.

Read-only against blm_metrics_clean.db. Uses the fail-closed eligibility
gate and chronological split boundaries from research_pipeline. Every
prediction is appended to the research prediction ledger before any outcome
is inspected; the ledger is never updated. Labels are future market
movements only (not settlement results). No training is performed.

Run with the project venv (LightGBM is installed there):
    venv/bin/python -m blm_v4.anticipatory_opportunity.evaluate_v1 \
        --cohort CYBER_2K26 --split test --max-games 60 --sample-every 2
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any, Optional

import numpy as np

from blm_v4.anticipatory_opportunity.calibration import (
    confidence_bucket_report, precision_at_coverage,
)
from blm_v4.anticipatory_opportunity.features import FEATURE_NAMES
from blm_v4.anticipatory_opportunity.prediction_ledger import (
    append_predictions, default_ledger_path,
)
from blm_v4.anticipatory_opportunity.research_pipeline import (
    CUTOFF, build_examples_from_rows, iter_eligible_games, split_for_ts,
)

ROOT = Path(os.environ.get("BLM_DATA_ROOT", str(Path(__file__).resolve().parents[2])))
MODEL_DIR = ROOT / "ml" / "models" / "opportunity_engine_v1"
MODEL_FILES = (
    "peak_event_lgb.txt", "min_event_lgb.txt",
    "peak_mag_lgb.txt", "min_mag_lgb.txt",
    "peak_time_lgb.txt", "min_time_lgb.txt",
)


def _load_artifacts(model_dir: Path):
    import lightgbm as lgb
    boosters = {name: lgb.Booster(model_file=str(model_dir / name))
                for name in MODEL_FILES}
    calibs = {}
    for key in ("peak_calibrator.json", "min_calibrator.json"):
        raw = json.loads((model_dir / key).read_text())
        if raw.get("method") == "isotonic":
            calibs[key] = (np.asarray(raw["X_thresholds"], dtype=float),
                           np.asarray(raw["y_thresholds"], dtype=float))
        else:
            calibs[key] = None
    return boosters, calibs


def _apply_calibrator(raw: np.ndarray, cal) -> np.ndarray:
    if cal is None:
        return np.clip(raw, 0.0, 1.0)
    x, y = cal
    return np.clip(np.interp(raw, x, y), 0.0, 1.0)


def _safe_auc(y: np.ndarray, p: np.ndarray) -> Optional[float]:
    from sklearn.metrics import roc_auc_score
    if len(set(y.tolist())) < 2:
        return None
    return round(float(roc_auc_score(y, p)), 6)


def _brier(y: np.ndarray, p: np.ndarray) -> Optional[float]:
    from sklearn.metrics import brier_score_loss
    if len(y) == 0:
        return None
    return round(float(brier_score_loss(y, p)), 6)


def _mae(y: np.ndarray, p: np.ndarray) -> Optional[float]:
    if len(y) == 0:
        return None
    return round(float(np.mean(np.abs(y - p))), 6)


def _top_fraction_precision(p: np.ndarray, y: np.ndarray, fracs=(0.01, 0.03, 0.05, 0.10)):
    out = []
    n = len(p)
    order = np.argsort(-p, kind="stable")
    for frac in fracs:
        k = max(1, int(round(n * frac))) if n else 0
        sel = order[:k]
        out.append({
            "top_fraction": frac,
            "n_selected": int(k),
            "coverage": round(k / n, 6) if n else 0.0,
            "precision": round(float(y[sel].mean()), 6) if k else None,
            "avg_probability": round(float(p[sel].mean()), 6) if k else None,
        })
    return out


def evaluate(
    cohort: str,
    *,
    split: str = "test",
    max_games: Optional[int] = None,
    sample_every: int = 1,
    min_rows: int = 20,
    min_future: int = 3,
    min_movement: float = 3.0,
    model_dir: Path = MODEL_DIR,
    ledger_path: Optional[str] = None,
    experiment_id: Optional[str] = None,
    write_ledger: bool = True,
) -> dict[str, Any]:
    boosters, calibs = _load_artifacts(Path(model_dir))
    meta = json.loads((Path(model_dir) / "metadata.json").read_text())
    if list(meta.get("feature_names", FEATURE_NAMES)) != list(FEATURE_NAMES):
        raise ValueError("model feature names do not match feature builder")
    experiment_id = experiment_id or f"oe_v1_eval_{cohort}_{split}"

    all_examples: list[dict[str, Any]] = []
    games_scanned = 0
    games_with_eligible = 0
    raw_rows = 0
    eligible_rows = 0

    for g in iter_eligible_games(
        cohort, split=split, max_games=max_games, min_rows=min_rows,
        sample_every=sample_every,
    ):
        games_scanned += 1
        raw_rows += g["raw_count"]
        if len(g["rows"]) < min_rows:
            continue
        games_with_eligible += 1
        eligible_rows += len(g["rows"])
        ex = build_examples_from_rows(
            g["rows"], game_id=g["game_id"], start_ts=g["start_ts"],
            classification=g["classification"],
            min_future=min_future, min_movement=min_movement,
        )
        for e in ex:
            e["observation_timestamp"] = g["rows"][e["checkpoint_index"]]["captured_at"]
        all_examples.extend(ex)

    metrics: dict[str, Any] = {
        "experiment_id": experiment_id,
        "cohort": cohort,
        "split": split,
        "cutoff": CUTOFF,
        "model_metadata": {
            "n_examples_trained": meta.get("n_examples"),
            "split": meta.get("split"),
            "min_movement": meta.get("min_movement"),
            "classification": meta.get("classification"),
            "note": "existing artefact; not retrained for this evaluation",
        },
        "games_scanned": games_scanned,
        "games_with_min_eligible_rows": games_with_eligible,
        "raw_rows": raw_rows,
        "eligible_rows": eligible_rows,
        "n_examples": len(all_examples),
        "ledger_written": 0,
        "ledger_path": ledger_path or default_ledger_path(),
    }
    if not all_examples:
        return metrics

    X = np.asarray([e["features"] for e in all_examples], dtype=float)
    raw_peak = boosters["peak_event_lgb.txt"].predict(X)
    raw_min = boosters["min_event_lgb.txt"].predict(X)
    cal_peak = _apply_calibrator(np.asarray(raw_peak, dtype=float), calibs["peak_calibrator.json"])
    cal_min = _apply_calibrator(np.asarray(raw_min, dtype=float), calibs["min_calibrator.json"])
    pred_peak_mag = boosters["peak_mag_lgb.txt"].predict(X)
    pred_min_mag = boosters["min_mag_lgb.txt"].predict(X)
    pred_peak_time = boosters["peak_time_lgb.txt"].predict(X)
    pred_min_time = boosters["min_time_lgb.txt"].predict(X)

    y_peak = np.asarray([e["peak_event"] for e in all_examples], dtype=int)
    y_min = np.asarray([e["min_event"] for e in all_examples], dtype=int)
    peak_mag = np.asarray([e["peak_increment"] if e["peak_increment"] is not None else 0.0
                           for e in all_examples], dtype=float)
    min_mag = np.asarray([e["min_decrement"] if e["min_decrement"] is not None else 0.0
                          for e in all_examples], dtype=float)
    peak_time = np.asarray([e["peak_timing"] if e["peak_timing"] is not None else 0.0
                            for e in all_examples], dtype=float)
    min_time = np.asarray([e["min_timing"] if e["min_timing"] is not None else 0.0
                           for e in all_examples], dtype=float)

    metrics["metrics"] = {
        "peak_event": {
            "base_rate": round(float(y_peak.mean()), 6),
            "auc_raw": _safe_auc(y_peak, np.asarray(raw_peak, dtype=float)),
            "auc_calibrated": _safe_auc(y_peak, cal_peak),
            "brier_raw": _brier(y_peak, np.asarray(raw_peak, dtype=float)),
            "brier_calibrated": _brier(y_peak, cal_peak),
            "confidence_buckets": confidence_bucket_report(cal_peak, y_peak),
            "precision_at_threshold": precision_at_coverage(cal_peak, y_peak),
            "top_fraction_precision": _top_fraction_precision(cal_peak, y_peak),
        },
        "min_event": {
            "base_rate": round(float(y_min.mean()), 6),
            "auc_raw": _safe_auc(y_min, np.asarray(raw_min, dtype=float)),
            "auc_calibrated": _safe_auc(y_min, cal_min),
            "brier_raw": _brier(y_min, np.asarray(raw_min, dtype=float)),
            "brier_calibrated": _brier(y_min, cal_min),
            "confidence_buckets": confidence_bucket_report(cal_min, y_min),
            "precision_at_threshold": precision_at_coverage(cal_min, y_min),
            "top_fraction_precision": _top_fraction_precision(cal_min, y_min),
        },
        "regression": {
            "peak_increment_mae": _mae(peak_mag, np.asarray(pred_peak_mag, dtype=float)),
            "min_decrement_mae": _mae(min_mag, np.asarray(pred_min_mag, dtype=float)),
            "peak_timing_mae": _mae(peak_time, np.asarray(pred_peak_time, dtype=float)),
            "min_timing_mae": _mae(min_time, np.asarray(pred_min_time, dtype=float)),
        },
    }

    if write_ledger:
        records = []
        for i, e in enumerate(all_examples):
            records.append({
                "prediction_id": f"{experiment_id}:{e['game_id']}:{e['checkpoint_index']}",
                "experiment_id": experiment_id,
                "model_version": "opportunity_engine_v1",
                "cohort": cohort,
                "split": split,
                "source_game_id": e["game_id"],
                "checkpoint_index": e["checkpoint_index"],
                "observation_timestamp": e["observation_timestamp"],
                "predicted_peak_event": round(float(raw_peak[i]), 6),
                "predicted_min_event": round(float(raw_min[i]), 6),
                "calibrated_peak_prob": round(float(cal_peak[i]), 6),
                "calibrated_min_prob": round(float(cal_min[i]), 6),
                "predicted_peak_increment": round(float(pred_peak_mag[i]), 4),
                "predicted_min_decrement": round(float(pred_min_mag[i]), 4),
                "predicted_peak_timing": round(float(pred_peak_time[i]), 4),
                "predicted_min_timing": round(float(pred_min_time[i]), 4),
                "direction": None,
                "confidence": round(float(max(cal_peak[i], cal_min[i])), 6),
                "input_ref": {"source_game_id": e["game_id"],
                              "checkpoint_index": e["checkpoint_index"],
                              "observation_timestamp": e["observation_timestamp"]},
                "payload_json": {
                    "feature_names": FEATURE_NAMES,
                    "features": [round(float(x), 6) for x in e["features"]],
                },
            })
        metrics["ledger_written"] = append_predictions(
            ledger_path or default_ledger_path(), records,
        )
    return metrics


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cohort", required=True)
    ap.add_argument("--split", choices=("train", "val", "test"), default="test")
    ap.add_argument("--max-games", type=int, default=None)
    ap.add_argument("--sample-every", type=int, default=1)
    ap.add_argument("--min-rows", type=int, default=20)
    ap.add_argument("--min-future", type=int, default=3)
    ap.add_argument("--min-movement", type=float, default=3.0)
    ap.add_argument("--ledger", default=None)
    ap.add_argument("--experiment-id", default=None)
    ap.add_argument("--no-ledger", action="store_true")
    ap.add_argument("--output", default=None)
    args = ap.parse_args()
    out = evaluate(
        args.cohort, split=args.split, max_games=args.max_games,
        sample_every=args.sample_every, min_rows=args.min_rows,
        min_future=args.min_future, min_movement=args.min_movement,
        ledger_path=args.ledger, experiment_id=args.experiment_id,
        write_ledger=not args.no_ledger,
    )
    text = json.dumps(out, indent=2)
    if args.output:
        Path(args.output).write_text(text)
    print(text)


if __name__ == "__main__":
    main()
