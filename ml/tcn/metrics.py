from __future__ import annotations

import numpy as np
from sklearn.metrics import (
    accuracy_score, f1_score, log_loss, brier_score_loss, mean_absolute_error,
)


def top2_accuracy(y_true: np.ndarray, y_prob: np.ndarray) -> float:
    if len(y_true) == 0:
        return float("nan")
    top2 = np.argsort(y_prob, axis=1)[:, -2:]
    hit = np.array([y_true[i] in top2[i] for i in range(len(y_true))])
    return float(hit.mean())


def expected_calibration_error(y_true: np.ndarray, y_prob: np.ndarray,
                              n_bins: int = 10) -> float:
    # Multiclass ECE using predicted class confidence.
    if len(y_true) == 0:
        return float("nan")
    conf = y_prob.max(axis=1)
    pred = y_prob.argmax(axis=1)
    correct = (pred == y_true).astype(float)
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    n = len(y_true)
    for i in range(n_bins):
        lo, hi = bins[i], bins[i + 1]
        mask = (conf > lo) & (conf <= hi)
        if mask.sum() == 0:
            continue
        acc = correct[mask].mean()
        c = conf[mask].mean()
        ece += (mask.sum() / n) * abs(acc - c)
    return float(ece)


def band_metrics(y_true: np.ndarray, y_pred: np.ndarray, y_prob: np.ndarray) -> dict:
    # y_prob: (N, K)
    out = {
        "accuracy": float(accuracy_score(y_true, y_pred)) if len(y_true) else float("nan"),
        "macro_f1": float(f1_score(y_true, y_pred, average="macro", zero_division=0)) if len(y_true) else float("nan"),
        "top2_accuracy": top2_accuracy(y_true, y_prob),
        "ece": expected_calibration_error(y_true, y_prob),
    }
    try:
        out["log_loss"] = float(log_loss(y_true, y_prob, labels=list(range(y_prob.shape[1]))))
    except Exception:
        out["log_loss"] = float("nan")
    # multiclass Brier: mean sum of squared (p - onehot)^2
    onehot = np.zeros_like(y_prob)
    if len(y_true):
        onehot[np.arange(len(y_true)), y_true] = 1.0
    out["brier"] = float(np.mean(np.sum((y_prob - onehot) ** 2, axis=1))) if len(y_true) else float("nan")
    return out


def regression_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict:
    if len(y_true) == 0:
        return {"mae": float("nan")}
    return {
        "mae": float(mean_absolute_error(y_true, y_pred)),
    }


def timing_error(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    if len(y_true) == 0:
        return float("nan")
    return float(np.mean(np.abs(y_true - y_pred)))
