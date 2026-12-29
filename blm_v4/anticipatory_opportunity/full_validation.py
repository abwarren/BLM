"""Full chronological validation for Opportunity Engine V1.

Read-only against blm_metrics_clean.db. Applies the fail-closed eligibility
gate, uses strict chronological split boundaries, evaluates one pre-declared
checkpoint per game (game-level, not row-level), and reports game-level
metrics with bootstrap confidence intervals.

Because the existing OE V1 artefacts were trained on a 50-game spread sample
that includes 3 test-split games, this module also trains a fresh research
model on the train split only and evaluates it on the untouched test split.
No production database is written; predictions go to the append-only ledger.

Run with the project venv (LightGBM):
    venv/bin/python -m blm_v4.anticipatory_opportunity.full_validation \
        --cohort CYBER_2K26
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any, Optional, Sequence

import numpy as np

from blm_v4.anticipatory_opportunity.features import FEATURE_NAMES, features_at
from blm_v4.anticipatory_opportunity.labels import build_labels
from blm_v4.anticipatory_opportunity.prediction_ledger import (
    append_predictions, default_ledger_path,
)
from blm_v4.anticipatory_opportunity.research_pipeline import (
    CUTOFF, iter_eligible_games,
)

ROOT = Path(os.environ.get("BLM_DATA_ROOT", str(Path(__file__).resolve().parents[2])))
MODEL_DIR = ROOT / "ml" / "models" / "opportunity_engine_v1"

TARGET_PROGRESS_PCT = 70.0
MIN_FUTURE = 3
MIN_MOVEMENT = 3.0
DECLARED_THRESHOLDS = (0.50, 0.70, 0.80, 0.90)


def select_game_checkpoint(
    rows: Sequence[dict[str, Any]],
    *,
    target_progress_pct: float = TARGET_PROGRESS_PCT,
    min_future: int = MIN_FUTURE,
) -> Optional[int]:
    """Return the first eligible checkpoint at/after target progress that
    still has ``min_future`` future rows. Deterministic, pre-declared rule;
    no tuning on the test split. Returns None when no such row exists."""
    n = len(rows)
    for i, row in enumerate(rows):
        if i + min_future >= n:
            break
        p = row.get("progress_pct")
        if p is not None and float(p) >= float(target_progress_pct):
            return i
    return None


def build_game_level_example(
    rows: Sequence[dict[str, Any]],
    *,
    game_id: str,
    start_ts: Optional[str],
    classification: Optional[str],
    target_progress_pct: float = TARGET_PROGRESS_PCT,
    min_future: int = MIN_FUTURE,
    min_movement: float = MIN_MOVEMENT,
) -> Optional[dict[str, Any]]:
    """One prediction per game at the pre-declared checkpoint.

    Features use only rows[0..idx]; labels use only rows[idx+1:].
    """
    idx = select_game_checkpoint(
        rows, target_progress_pct=target_progress_pct, min_future=min_future,
    )
    if idx is None:
        return None
    feats = features_at(rows, idx)
    if feats is None:
        return None
    lab = build_labels(rows, idx, game_identity=game_id, min_movement=min_movement)
    return {
        "game_id": game_id,
        "classification": classification,
        "start_ts": start_ts,
        "checkpoint_index": idx,
        "observation_timestamp": rows[idx].get("captured_at"),
        "progress_pct": rows[idx].get("progress_pct"),
        "features": feats,
        "peak_event": 1 if lab.has_future_peak else 0,
        "min_event": 1 if lab.has_future_min else 0,
        "peak_increment": lab.peak_increment,
        "min_decrement": lab.min_decrement,
    }


def _safe_auc(y: np.ndarray, p: np.ndarray) -> Optional[float]:
    from sklearn.metrics import roc_auc_score
    if len(y) < 2 or len(set(y.tolist())) < 2:
        return None
    return float(roc_auc_score(y, p))


def _brier(y: np.ndarray, p: np.ndarray) -> Optional[float]:
    from sklearn.metrics import brier_score_loss
    if len(y) == 0:
        return None
    return float(brier_score_loss(y, p))


def threshold_selection(
    y: np.ndarray, p: np.ndarray, thresholds: Sequence[float],
) -> list[dict[str, Any]]:
    """Pre-declared probability thresholds: coverage, selected count,
    precision and recall at each threshold (game level)."""
    out = []
    n = len(y)
    for t in thresholds:
        sel = p >= float(t)
        k = int(sel.sum())
        row: dict[str, Any] = {
            "threshold": float(t),
            "n_selected": k,
            "coverage": round(k / n, 6) if n else 0.0,
            "precision": None,
            "recall": None,
        }
        if k:
            row["precision"] = round(float(y[sel].mean()), 6)
            if y.sum() > 0:
                row["recall"] = round(float((y & sel.astype(int)).sum() / y.sum()), 6)
        out.append(row)
    return out


def bootstrap_game_metrics(
    y: Sequence[int], p: Sequence[float], *,
    threshold: float = 0.80, n_boot: int = 2000, seed: int = 42,
) -> dict[str, Any]:
    """Game-level bootstrap 95% CI for AUC, Brier and precision@threshold."""
    y_arr = np.asarray(y, dtype=int)
    p_arr = np.asarray(p, dtype=float)
    rng = np.random.default_rng(int(seed))
    n = len(y_arr)
    if n == 0:
        return {"n_boot": 0}
    aucs: list[float] = []
    briers: list[float] = []
    precs: list[float] = []
    for _ in range(int(n_boot)):
        idx = rng.integers(0, n, size=n)
        yy, pp = y_arr[idx], p_arr[idx]
        a = _safe_auc(yy, pp)
        if a is not None:
            aucs.append(a)
        briers.append(float(_brier(yy, pp)))
        sel = pp >= float(threshold)
        if sel.any():
            precs.append(float(yy[sel].mean()))

    def _ci(vals: list[float]) -> Optional[list[float]]:
        if not vals:
            return None
        lo, hi = np.percentile(vals, [2.5, 97.5])
        return [round(float(lo), 6), round(float(hi), 6)]

    return {
        "n_boot": int(n_boot),
        "threshold": float(threshold),
        "auc_ci95": _ci(aucs),
        "brier_ci95": _ci(briers),
        "precision_ci95": _ci(precs),
    }


def summarise_game_level(
    examples: Sequence[dict[str, Any]],
    raw_peak: Sequence[float], cal_peak: Sequence[float],
    raw_min: Sequence[float], cal_min: Sequence[float],
    thresholds: Sequence[float] = DECLARED_THRESHOLDS,
) -> dict[str, Any]:
    """Summarise game-level predictions (one row per game)."""
    res: dict[str, Any] = {"n_games": len(examples), "thresholds": list(thresholds)}
    if not examples:
        return res
    yp = np.asarray([e["peak_event"] for e in examples], dtype=int)
    ym = np.asarray([e["min_event"] for e in examples], dtype=int)
    rp = np.asarray(raw_peak, dtype=float)
    cp = np.asarray(cal_peak, dtype=float)
    rm = np.asarray(raw_min, dtype=float)
    cm = np.asarray(cal_min, dtype=float)
    res["peak_event"] = {
        "base_rate": round(float(yp.mean()), 6),
        "auc_raw": _safe_auc(yp, rp),
        "auc_calibrated": _safe_auc(yp, cp),
        "brier_raw": round(float(_brier(yp, rp)), 6),
        "brier_calibrated": round(float(_brier(yp, cp)), 6),
        "selection": threshold_selection(yp, cp, thresholds),
        "bootstrap": bootstrap_game_metrics(yp, cp),
    }
    res["min_event"] = {
        "base_rate": round(float(ym.mean()), 6),
        "auc_raw": _safe_auc(ym, rm),
        "auc_calibrated": _safe_auc(ym, cm),
        "brier_raw": round(float(_brier(ym, rm)), 6),
        "brier_calibrated": round(float(_brier(ym, cm)), 6),
        "selection": threshold_selection(ym, cm, thresholds),
        "bootstrap": bootstrap_game_metrics(ym, cm),
    }
    return res


def _load_existing_artifacts(model_dir: Path):
    import lightgbm as lgb
    boosters = {
        name: lgb.Booster(model_file=str(model_dir / name))
        for name in ("peak_event_lgb.txt", "min_event_lgb.txt")
    }
    cals = {}
    for key in ("peak_calibrator.json", "min_calibrator.json"):
        raw = json.loads((model_dir / key).read_text())
        if raw.get("method") == "isotonic":
            cals[key] = (np.asarray(raw["X_thresholds"], dtype=float),
                         np.asarray(raw["y_thresholds"], dtype=float))
        else:
            cals[key] = None
    return boosters, cals


def _calibrate(raw: np.ndarray, cal) -> np.ndarray:
    if cal is None:
        return np.clip(raw, 0.0, 1.0)
    x, y = cal
    return np.clip(np.interp(raw, x, y), 0.0, 1.0)


def collect_game_level(
    cohort: str, split: str, *,
    max_games: Optional[int] = None, sample_every: int = 1,
    min_rows: int = 20,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Build one prediction example per qualifying game (deterministic)."""
    out: list[dict[str, Any]] = []
    stats = {"games_scanned": 0, "games_with_eligible_rows": 0,
             "games_with_checkpoint": 0, "eligible_rows": 0}
    for g in iter_eligible_games(
        cohort, split=split, max_games=max_games, min_rows=min_rows,
        sample_every=sample_every,
    ):
        stats["games_scanned"] += 1
        if len(g["rows"]) < min_rows:
            continue
        stats["games_with_eligible_rows"] += 1
        stats["eligible_rows"] += len(g["rows"])
        ex = build_game_level_example(
            g["rows"], game_id=g["game_id"], start_ts=g["start_ts"],
            classification=g["classification"],
        )
        if ex is not None:
            stats["games_with_checkpoint"] += 1
            out.append(ex)
    return out, stats


def collect_all_examples(
    cohort: str, split: str, *,
    max_games: Optional[int] = None, sample_every: int = 1,
    min_rows: int = 20,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Build all checkpoint examples for model fitting (train/val only)."""
    from blm_v4.anticipatory_opportunity.research_pipeline import build_examples_from_rows
    out: list[dict[str, Any]] = []
    stats = {"games_scanned": 0, "games_with_eligible_rows": 0, "eligible_rows": 0}
    for g in iter_eligible_games(
        cohort, split=split, max_games=max_games, min_rows=min_rows,
        sample_every=sample_every,
    ):
        stats["games_scanned"] += 1
        if len(g["rows"]) < min_rows:
            continue
        stats["games_with_eligible_rows"] += 1
        stats["eligible_rows"] += len(g["rows"])
        out.extend(build_examples_from_rows(
            g["rows"], game_id=g["game_id"], start_ts=g["start_ts"],
            classification=g["classification"],
            min_future=MIN_FUTURE, min_movement=MIN_MOVEMENT,
        ))
    return out, stats


def train_strict_model(
    cohort: str = "CYBER_2K26", *,
    train_max_games: int = 250,
    train_sample_every: Optional[int] = None,
    val_max_games: Optional[int] = None,
    log=print,
) -> dict[str, Any]:
    """Train a fresh research model on the train split only, calibrate on the
    val split, and return the fitted objects. No artefacts are promoted."""
    import lightgbm as lgb

    if train_sample_every is None:
        # deterministic spread across the train split; ~250 games
        train_sample_every = 8
    log("building train examples...")
    train_ex, train_stats = collect_all_examples(
        cohort, "train", max_games=train_max_games,
        sample_every=train_sample_every,
    )
    log(f"train examples: {len(train_ex)} {train_stats}")
    log("building val examples...")
    val_ex, val_stats = collect_all_examples(
        cohort, "val", max_games=val_max_games,
    )
    log(f"val examples: {len(val_ex)} {val_stats}")

    Xtr = np.asarray([e["features"] for e in train_ex], dtype=float)
    Xva = np.asarray([e["features"] for e in val_ex], dtype=float)
    models = {}
    for target in ("peak_event", "min_event"):
        ytr = np.asarray([e[target] for e in train_ex], dtype=int)
        yva = np.asarray([e[target] for e in val_ex], dtype=int)
        dtr = lgb.Dataset(Xtr, label=ytr, feature_name=FEATURE_NAMES)
        dva = lgb.Dataset(Xva, label=yva, feature_name=FEATURE_NAMES, reference=dtr)
        params = dict(objective="binary", metric="auc", learning_rate=0.05,
                      num_leaves=31, min_data_in_leaf=50, verbose=-1,
                      num_threads=2, force_col_wise=True)
        booster = lgb.train(params, dtr, num_boost_round=300,
                            valid_sets=[dva],
                            callbacks=[lgb.early_stopping(30, verbose=False)])
        models[target] = booster
        log(f"{target} trained; best_iter={booster.best_iteration}")
    return {
        "models": models, "train_examples": train_ex, "val_examples": val_ex,
        "train_stats": train_stats, "val_stats": val_stats,
        "train_sample_every": train_sample_every,
        "train_max_games": train_max_games,
        "val_max_games": val_max_games,
    }


def _fit_isotonic(raw: np.ndarray, y: np.ndarray):
    from blm_v4.anticipatory_opportunity.calibration import fit_calibrator
    return fit_calibrator(raw, y, method="isotonic")


def _predict_examples(models, examples):
    X = np.asarray([e["features"] for e in examples], dtype=float)
    return models["peak_event"].predict(X), models["min_event"].predict(X)


def _iso_json(cal) -> dict[str, Any]:
    if getattr(cal, "method", None) != "isotonic" or cal._iso is None:
        return {"method": getattr(cal, "method", "identity")}
    return {
        "method": "isotonic",
        "X_thresholds": [float(x) for x in cal._iso.X_thresholds_],
        "y_thresholds": [float(y) for y in cal._iso.y_thresholds_],
    }


def run_validation(
    cohort: str = "CYBER_2K26", *,
    train_max_games: int = 250,
    train_sample_every: Optional[int] = None,
    val_max_games: Optional[int] = None,
    ledger_path: Optional[str] = None,
    experiment_id: Optional[str] = None,
    write_ledger: bool = True,
    log=print,
) -> dict[str, Any]:
    """Run existing-artefact and fresh-train game-level test validation."""
    exp = experiment_id or f"oe_strict_validation_{cohort}_20261229"
    out: dict[str, Any] = {
        "cohort": cohort, "cutoff": CUTOFF,
        "checkpoint_rule": {
            "target_progress_pct": TARGET_PROGRESS_PCT,
            "min_future": MIN_FUTURE, "min_movement": MIN_MOVEMENT,
            "thresholds": list(DECLARED_THRESHOLDS),
        },
    }

    log("collecting test game-level examples...")
    test_ex, test_stats = collect_game_level(cohort, "test")
    out["test"] = test_stats
    out["test"]["n_game_examples"] = len(test_ex)
    if not test_ex:
        return out

    # 1. Existing artefacts (contaminated: training sample had 3 test games)
    boosters, cals = _load_existing_artifacts(MODEL_DIR)
    Xte = np.asarray([e["features"] for e in test_ex], dtype=float)
    rp = boosters["peak_event_lgb.txt"].predict(Xte)
    rm = boosters["min_event_lgb.txt"].predict(Xte)
    cp = _calibrate(np.asarray(rp, dtype=float), cals["peak_calibrator.json"])
    cm = _calibrate(np.asarray(rm, dtype=float), cals["min_calibrator.json"])
    out["existing_artefacts_game_level"] = summarise_game_level(
        test_ex, rp, cp, rm, cm,
    )
    out["existing_artefacts_warning"] = (
        "existing artefacts were trained on a 50-game spread sample that "
        "includes 3 test-split games (reconstructed via sample_game_ids); "
        "these game-level results are therefore diagnostic only, not untouched."
    )

    # 2. Fresh strict model: train on train split, calibrate on val split
    fit = train_strict_model(
        cohort, train_max_games=train_max_games,
        train_sample_every=train_sample_every,
        val_max_games=val_max_games, log=log,
    )
    val_ex = fit["val_examples"]
    rp_va, rm_va = _predict_examples(fit["models"], val_ex)
    yp_va = np.asarray([e["peak_event"] for e in val_ex], dtype=int)
    ym_va = np.asarray([e["min_event"] for e in val_ex], dtype=int)
    iso_p = _fit_isotonic(np.asarray(rp_va, dtype=float), yp_va)
    iso_m = _fit_isotonic(np.asarray(rm_va, dtype=float), ym_va)

    rp_s, rm_s = _predict_examples(fit["models"], test_ex)
    cp_s = iso_p.predict(np.asarray(rp_s, dtype=float))
    cm_s = iso_m.predict(np.asarray(rm_s, dtype=float))
    out["strict_model"] = {
        "trained_on_split": "train",
        "calibrated_on_split": "val",
        "train_examples": len(fit["train_examples"]),
        "val_examples": len(val_ex),
        "train_stats": fit["train_stats"],
        "val_stats": fit["val_stats"],
        "train_sample_every": fit["train_sample_every"],
        "train_max_games": fit["train_max_games"],
        "calibrators": {"peak": _iso_json(iso_p), "min": _iso_json(iso_m)},
        "test_game_level": summarise_game_level(test_ex, rp_s, cp_s, rm_s, cm_s),
    }

    if write_ledger:
        records = []
        for i, e in enumerate(test_ex):
            records.append({
                "prediction_id": f"{exp}:{e['game_id']}",
                "experiment_id": exp,
                "model_version": "oe_v1_strict_train_only_20261229",
                "cohort": cohort, "split": "test",
                "source_game_id": e["game_id"],
                "checkpoint_index": e["checkpoint_index"],
                "observation_timestamp": e["observation_timestamp"],
                "predicted_peak_event": round(float(rp_s[i]), 6),
                "predicted_min_event": round(float(rm_s[i]), 6),
                "calibrated_peak_prob": round(float(cp_s[i]), 6),
                "calibrated_min_prob": round(float(cm_s[i]), 6),
                "direction": None,
                "confidence": round(float(max(cp_s[i], cm_s[i])), 6),
                "input_ref": {
                    "source_game_id": e["game_id"],
                    "checkpoint_index": e["checkpoint_index"],
                    "observation_timestamp": e["observation_timestamp"],
                    "progress_pct": e["progress_pct"],
                },
                "payload_json": {
                    "feature_names": FEATURE_NAMES,
                    "features": [round(float(x), 6) for x in e["features"]],
                },
            })
        out["ledger_written"] = append_predictions(
            ledger_path or default_ledger_path(), records,
        )
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cohort", default="CYBER_2K26")
    ap.add_argument("--train-max-games", type=int, default=250)
    ap.add_argument("--train-sample-every", type=int, default=None)
    ap.add_argument("--val-max-games", type=int, default=None)
    ap.add_argument("--ledger", default=None)
    ap.add_argument("--experiment-id", default=None)
    ap.add_argument("--no-ledger", action="store_true")
    ap.add_argument("--output", default=None)
    args = ap.parse_args()
    out = run_validation(
        args.cohort, train_max_games=args.train_max_games,
        train_sample_every=args.train_sample_every,
        val_max_games=args.val_max_games,
        ledger_path=args.ledger, experiment_id=args.experiment_id,
        write_ledger=not args.no_ledger,
    )
    text = json.dumps(out, indent=2)
    if args.output:
        Path(args.output).write_text(text)
    print(text)


if __name__ == "__main__":
    main()
