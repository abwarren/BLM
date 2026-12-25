"""Confidence calibration and selective-opportunity reporting.

This module supports the High-Confidence Opportunity Detection Engine.

Three performance targets (must be kept separate):
1. Prediction accuracy      - how close predicted peak/minimum is to reality.
2. Confidence reliability   - whether a stated 90% probability performs near 90%.
3. Opportunity profitability - whether selected opportunities have positive EV.

This module addresses (2) and the selection gate used before (3).
It does not claim profitability.

Research objective (directive clarification): reach 85-90%+ precision at
controlled coverage. The confidence-bucket report is the primary result.
The engine must be allowed to abstain (NO OPPORTUNITY).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Optional, Sequence

import numpy as np
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression


# Reporting buckets from the directive. These are labels, not guarantees.
CONFIDENCE_BUCKETS: list[tuple[str, float, float]] = [
    ("50-59", 0.50, 0.60),
    ("60-69", 0.60, 0.70),
    ("70-79", 0.70, 0.80),
    ("80-84", 0.80, 0.85),
    ("85-89", 0.85, 0.90),
    ("90-94", 0.90, 0.95),
    ("95-100", 0.95, 1.01),  # upper bound inclusive for 1.0
]


def bucket_name(probability: float) -> Optional[str]:
    """Return the directive bucket name, or None when below 50%."""
    if probability is None or not np.isfinite(probability):
        return None
    p = float(probability)
    if p < 0.50:
        return None
    for name, lo, hi in CONFIDENCE_BUCKETS:
        if lo <= p < hi:
            return name
    if p == 1.0:
        return "95-100"
    return None


@dataclass
class CalibrationModel:
    method: str  # "isotonic" or "platt" or "identity"
    _iso: Optional[IsotonicRegression] = None
    _lr: Optional[LogisticRegression] = None

    def predict(self, raw_scores: Sequence[float]) -> np.ndarray:
        x = np.asarray(raw_scores, dtype=float)
        if self.method == "identity":
            return np.clip(x, 0.0, 1.0)
        if self.method == "isotonic":
            if self._iso is None:
                raise ValueError("isotonic model is not fitted")
            return np.clip(self._iso.predict(x), 0.0, 1.0)
        if self.method == "platt":
            if self._lr is None:
                raise ValueError("platt model is not fitted")
            return np.clip(self._lr.predict_proba(x.reshape(-1, 1))[:, 1], 0.0, 1.0)
        raise ValueError(f"unknown calibration method: {self.method}")


def fit_calibrator(
    raw_scores: Sequence[float],
    outcomes: Sequence[int],
    method: str = "isotonic",
) -> CalibrationModel:
    """Fit a probability calibrator on a validation set.

    raw_scores: model scores (higher means more likely).
    outcomes:   1 for event happened, 0 for not.
    method:     "isotonic" or "platt" or "identity".
    """
    x = np.asarray(raw_scores, dtype=float)
    y = np.asarray(outcomes, dtype=int)
    if x.shape[0] != y.shape[0]:
        raise ValueError("raw_scores and outcomes length mismatch")
    if x.shape[0] == 0:
        raise ValueError("cannot fit calibrator on empty data")
    if method == "identity":
        return CalibrationModel(method="identity")
    if method == "isotonic":
        iso = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0)
        iso.fit(x, y)
        return CalibrationModel(method="isotonic", _iso=iso)
    if method == "platt":
        # Platt scaling: logistic regression on the raw score.
        lr = LogisticRegression(solver="lbfgs")
        lr.fit(x.reshape(-1, 1), y)
        return CalibrationModel(method="platt", _lr=lr)
    raise ValueError(f"unknown calibration method: {method}")


def confidence_bucket_report(
    probabilities: Sequence[float],
    outcomes: Sequence[int],
) -> list[dict[str, Any]]:
    """Build the confidence-bucket report.

    Returns one row per directive bucket with:
    - bucket: label
    - n: number of predictions in bucket
    - coverage: share of all predictions
    - predicted_mean: mean calibrated probability
    - observed_rate: actual event rate
    - precision: same as observed_rate for binary event selection
    - gap: observed_rate - predicted_mean (calibration error)
    """
    p = np.asarray(probabilities, dtype=float)
    y = np.asarray(outcomes, dtype=int)
    if p.shape[0] != y.shape[0]:
        raise ValueError("probabilities and outcomes length mismatch")
    total = int(p.shape[0])
    rows: list[dict[str, Any]] = []
    for name, lo, hi in CONFIDENCE_BUCKETS:
        mask = (p >= lo) & (p < hi)
        if name == "95-100":
            mask = (p >= lo) & (p <= 1.0)
        n = int(mask.sum())
        if n == 0:
            rows.append({
                "bucket": name,
                "n": 0,
                "coverage": 0.0,
                "predicted_mean": None,
                "observed_rate": None,
                "precision": None,
                "gap": None,
            })
            continue
        pred_mean = float(p[mask].mean())
        obs = float(y[mask].mean())
        rows.append({
            "bucket": name,
            "n": n,
            "coverage": round(n / total, 6) if total else 0.0,
            "predicted_mean": round(pred_mean, 6),
            "observed_rate": round(obs, 6),
            "precision": round(obs, 6),
            "gap": round(obs - pred_mean, 6),
        })
    return rows


def precision_at_coverage(
    probabilities: Sequence[float],
    outcomes: Sequence[int],
    thresholds: Optional[Sequence[float]] = None,
) -> list[dict[str, Any]]:
    """Precision/coverage tradeoff for selective prediction.

    For each threshold, selects predictions with probability >= threshold.
    This is the key report for the "85-90%+ precision at controlled coverage"
    objective.
    """
    p = np.asarray(probabilities, dtype=float)
    y = np.asarray(outcomes, dtype=int)
    if p.shape[0] != y.shape[0]:
        raise ValueError("probabilities and outcomes length mismatch")
    total = int(p.shape[0])
    if thresholds is None:
        thresholds = [0.50, 0.60, 0.70, 0.80, 0.85, 0.90, 0.95]
    rows: list[dict[str, Any]] = []
    for t in thresholds:
        mask = p >= float(t)
        n = int(mask.sum())
        if n == 0:
            rows.append({
                "threshold": float(t),
                "n_selected": 0,
                "coverage": 0.0,
                "precision": None,
                "avg_probability": None,
            })
            continue
        rows.append({
            "threshold": float(t),
            "n_selected": n,
            "coverage": round(n / total, 6) if total else 0.0,
            "precision": round(float(y[mask].mean()), 6),
            "avg_probability": round(float(p[mask].mean()), 6),
        })
    return rows


@dataclass(frozen=True)
class OpportunityDecision:
    qualifies: bool
    classification: str  # HIGH CONFIDENCE / MODERATE CONFIDENCE / LOW CONFIDENCE / NO OPPORTUNITY
    reason: str
    probability: float
    bucket: Optional[str]
    quality_score: Optional[float]


def classify_opportunity(
    probability: float,
    *,
    min_probability: float = 0.80,
    quality_score: Optional[float] = None,
    min_quality_score: Optional[float] = None,
    data_quality_ok: bool = True,
    model_agreement_ok: bool = True,
) -> OpportunityDecision:
    """Apply the abstention-first opportunity gate.

    A prediction does not qualify only because probability is high.
    Data quality and model agreement can force NO OPPORTUNITY.
    """
    p = float(probability)
    b = bucket_name(p)

    if not data_quality_ok:
        return OpportunityDecision(False, "NO OPPORTUNITY", "data_quality_failed", p, b, quality_score)
    if not model_agreement_ok:
        return OpportunityDecision(False, "NO OPPORTUNITY", "model_disagreement", p, b, quality_score)
    if min_quality_score is not None and quality_score is not None and quality_score < min_quality_score:
        return OpportunityDecision(False, "NO OPPORTUNITY", "quality_score_below_minimum", p, b, quality_score)

    if p < 0.70:
        return OpportunityDecision(False, "NO OPPORTUNITY", "probability_below_70", p, b, quality_score)
    if p < 0.80:
        return OpportunityDecision(False, "LOW CONFIDENCE", "probability_70_79_moderate_candidate_only", p, b, quality_score)
    # p >= 0.80
    if p < 0.85:
        cls = "MODERATE CONFIDENCE"
    elif p < 0.90:
        cls = "HIGH CONFIDENCE"
    else:
        cls = "HIGH CONFIDENCE"
    qualifies = p >= min_probability
    reason = "qualified" if qualifies else "probability_below_selected_minimum"
    if not qualifies:
        cls = "LOW CONFIDENCE" if p < 0.80 else "MODERATE CONFIDENCE"
    return OpportunityDecision(qualifies, cls, reason, p, b, quality_score)


def opportunity_quality_score(
    *,
    calibrated_probability: float,
    expected_magnitude: Optional[float] = None,
    timing_uncertainty: Optional[float] = None,
    interval_width: Optional[float] = None,
    historical_reliability: Optional[float] = None,
    model_agreement: Optional[float] = None,
    data_quality: Optional[float] = None,
) -> float:
    """Compute Opportunity Quality Score (0-100).

    This is separate from calibrated probability. A score of 90 is NOT a 90%
    probability.

    Missing components are treated as neutral (0.5 on 0-1 scale) except
    calibrated_probability which is required.
    """
    def _n01(value: Optional[float], default: float = 0.5) -> float:
        if value is None or not np.isfinite(value):
            return default
        return float(np.clip(value, 0.0, 1.0))

    p = _n01(calibrated_probability, default=0.0)
    mag = _n01(expected_magnitude)
    # Lower uncertainty/interval width is better.
    timing = 1.0 - _n01(timing_uncertainty)
    interval = 1.0 - _n01(interval_width)
    hist = _n01(historical_reliability)
    agree = _n01(model_agreement)
    dq = _n01(data_quality)

    # Weights sum to 1.0. Probability is important but not the only input.
    score01 = (
        0.35 * p
        + 0.10 * mag
        + 0.10 * timing
        + 0.10 * interval
        + 0.15 * hist
        + 0.10 * agree
        + 0.10 * dq
    )
    return round(float(np.clip(score01 * 100.0, 0.0, 100.0)), 4)
