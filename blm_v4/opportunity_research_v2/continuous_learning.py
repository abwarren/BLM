"""Research-only continuous learning ledger and challenger gate.

Design goals from the directive:
  - store predictions with timestamps and model versions, never overwrite;
  - receive completed game outcomes and compute errors;
  - attribute errors to model limitation, ordinary variance or data problem;
  - train/evaluate challengers only on unseen chronological data;
  - never promote automatically.

No production side effects. All writes go to an injected JSONL path.
"""
from __future__ import annotations

import json
import math
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


class LedgerError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class PredictionLedger:
    def __init__(self, path: str):
        self.path = path

    def _append(self, row: Dict[str, Any]) -> None:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "a") as f:
            f.write(json.dumps(row, ensure_ascii=True, default=str) + "\n")

    def _load_all(self) -> List[Dict[str, Any]]:
        if not os.path.exists(self.path):
            return []
        out = []
        with open(self.path) as f:
            for line in f:
                line = line.strip()
                if line:
                    out.append(json.loads(line))
        return out

    def record_prediction(
        self,
        game_id: str,
        model_version: str,
        probability: float,
        recorded_at: Optional[str] = None,
        direction: str = "UNDER",
        line: Optional[float] = None,
        odds: Optional[float] = None,
        features_version: Optional[str] = None,
        data_flags: Optional[List[str]] = None,
        **extra: Any,
    ) -> Dict[str, Any]:
        if not game_id or not model_version:
            raise LedgerError("game_id and model_version are required")
        if not (0.0 <= float(probability) <= 1.0):
            raise LedgerError("probability must be in [0,1]")
        ts = recorded_at or _now()
        key = (game_id, direction, ts, model_version)
        for r in self._load_all():
            if r.get("type") == "prediction" and (
                r.get("game_id"), r.get("direction"), r.get("recorded_at"), r.get("model_version")
            ) == key:
                raise LedgerError(f"prediction already stored (never overwrite): {key}")
        row = {
            "type": "prediction",
            "game_id": game_id,
            "direction": direction,
            "recorded_at": ts,
            "model_version": model_version,
            "probability": float(probability),
            "line": line,
            "odds": odds,
            "features_version": features_version,
            "data_flags": list(data_flags or []),
            **extra,
        }
        self._append(row)
        return row

    def record_outcome(
        self,
        game_id: str,
        final_total: float,
        recorded_at: Optional[str] = None,
        source: str = "trusted_outcome_workflow",
        **extra: Any,
    ) -> Dict[str, Any]:
        for r in self._load_all():
            if r.get("type") == "outcome" and r.get("game_id") == game_id:
                if float(r.get("final_total")) == float(final_total):
                    return r
                raise LedgerError(f"conflicting outcome already stored for {game_id}")
        row = {
            "type": "outcome",
            "game_id": game_id,
            "final_total": float(final_total),
            "recorded_at": recorded_at or _now(),
            "source": source,
            **extra,
        }
        self._append(row)
        return row

    def snapshot(self):
        preds, outs = [], {}
        for r in self._load_all():
            if r.get("type") == "prediction":
                preds.append(r)
            elif r.get("type") == "outcome":
                outs[r["game_id"]] = r
        return preds, outs


def attribute_error(
    residual: float,
    prediction_std: Optional[float] = None,
    data_flags: Optional[List[str]] = None,
) -> str:
    """Classify one prediction error.

    DATA_ERROR: records with known data/execution flags.
    GENUINE_MODEL_ERROR: large repeatable-style residual (> 3 historical std).
    VARIANCE: everything else, including ordinary uncertainty.
    """
    if data_flags:
        return "DATA_ERROR"
    if prediction_std is not None and prediction_std > 0 and abs(residual) > 3.0 * prediction_std:
        return "GENUINE_MODEL_ERROR"
    return "VARIANCE"


def compute_errors(ledger: PredictionLedger, prediction_std: Optional[float] = None):
    preds, outs = ledger.snapshot()
    rows = []
    for p in preds:
        o = outs.get(p["game_id"])
        if o is None:
            continue
        line = p.get("line")
        prob = float(p["probability"])
        final_total = float(o["final_total"])
        if line is not None:
            actual_under = 1 if final_total < float(line) else 0
            brier = (prob - actual_under) ** 2
            residual = actual_under - prob
        else:
            actual_under = None
            brier = None
            residual = None
        rows.append(
            {
                **p,
                "final_total": final_total,
                "actual_under": actual_under,
                "brier": brier,
                "residual": residual,
                "error_class": attribute_error(residual, prediction_std, p.get("data_flags")) if residual is not None else None,
            }
        )
    return rows


def challenger_gate(
    champion: Dict[str, float],
    challenger: Dict[str, float],
    min_auc_gain: float = 0.01,
    min_brier_gain: float = 0.005,
    n_games: int = 0,
    min_games: int = 200,
) -> Dict[str, Any]:
    """Evaluate a challenger on unseen chronological data.

    Never promotes automatically: returns a recommendation requiring manual
    approval. Higher AUC and lower Brier are better.
    """
    reasons = []
    auc_gain = float(challenger.get("auc", 0.0)) - float(champion.get("auc", 0.0))
    brier_gain = float(champion.get("brier", 1.0)) - float(challenger.get("brier", 1.0))
    if n_games < min_games:
        reasons.append(f"insufficient unseen games: {n_games} < {min_games}")
    if auc_gain < min_auc_gain:
        reasons.append(f"AUC gain {auc_gain:.4f} < {min_auc_gain}")
    if brier_gain < min_brier_gain:
        reasons.append(f"Brier gain {brier_gain:.4f} < {min_brier_gain}")
    eligible = len(reasons) == 0
    return {
        "eligible_for_manual_review": bool(eligible),
        "auto_promoted": False,
        "auc_gain": auc_gain,
        "brier_gain": brier_gain,
        "reasons": reasons,
        "note": "Promotion is never automatic; require manual approval after independent replication.",
    }
