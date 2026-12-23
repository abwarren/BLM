from __future__ import annotations

import numpy as np
from sklearn.metrics import (
    accuracy_score, f1_score, log_loss, brier_score_loss, mean_absolute_error,
)


def band_metrics(y_true: np.ndarray, y_pred: np.ndarray, y_prob: np.ndarray) -> dict:
    # y_prob: (N, K)
    out = {
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "macro_f1": float(f1_score(y_true, y_pred, average="macro", zero_division=0)),
    }
    try:
        out["log_loss"] = float(log_loss(y_true, y_prob, labels=list(range(y_prob.shape[1]))))
    except Exception:
        out["log_loss"] = float("nan")
    # multiclass Brier: mean sum of squared (p - onehot)^2
    onehot = np.zeros_like(y_prob)
    onehot[np.arange(len(y_true)), y_true] = 1.0
    out["brier"] = float(np.mean(np.sum((y_prob - onehot) ** 2, axis=1)))
    return out


def regression_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict:
    return {
        "mae": float(mean_absolute_error(y_true, y_pred)),
    }


def timing_error(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    return float(np.mean(np.abs(y_true - y_pred)))