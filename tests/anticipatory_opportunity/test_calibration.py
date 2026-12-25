"""Tests for confidence calibration and selective reporting."""

from __future__ import annotations

import numpy as np

from blm_v4.anticipatory_opportunity.calibration import (
    bucket_name,
    classify_opportunity,
    confidence_bucket_report,
    fit_calibrator,
    opportunity_quality_score,
    precision_at_coverage,
)


def test_bucket_name_ranges():
    assert bucket_name(0.49) is None
    assert bucket_name(0.50) == "50-59"
    assert bucket_name(0.79) == "70-79"
    assert bucket_name(0.80) == "80-84"
    assert bucket_name(0.89) == "85-89"
    assert bucket_name(0.90) == "90-94"
    assert bucket_name(0.95) == "95-100"
    assert bucket_name(1.0) == "95-100"


def test_fit_calibrator_identity():
    cal = fit_calibrator([0.1, 0.9], [0, 1], method="identity")
    out = cal.predict([0.2, 0.8])
    assert np.allclose(out, [0.2, 0.8])


def test_fit_calibrator_isotonic_monotonic():
    raw = np.linspace(0, 1, 100)
    y = (raw > 0.6).astype(int)
    cal = fit_calibrator(raw, y, method="isotonic")
    preds = cal.predict([0.1, 0.5, 0.7, 0.9])
    # monotonic
    assert preds[0] <= preds[1] <= preds[2] <= preds[3]
    assert all(0.0 <= p <= 1.0 for p in preds)


def test_confidence_bucket_report_counts():
    probs = [0.55, 0.56, 0.85, 0.91, 0.92]
    outcomes = [0, 1, 1, 1, 0]
    rows = confidence_bucket_report(probs, outcomes)
    by = {r["bucket"]: r for r in rows}
    assert by["50-59"]["n"] == 2
    assert by["85-89"]["n"] == 1
    assert by["90-94"]["n"] == 2
    assert by["90-94"]["precision"] == 0.5
    # coverage sums to 1.0 over all rows with n>0
    cov = sum(r["coverage"] for r in rows)
    assert abs(cov - 1.0) < 1e-6


def test_precision_at_coverage():
    probs = [0.9, 0.8, 0.7, 0.4]
    outcomes = [1, 1, 0, 0]
    rows = precision_at_coverage(probs, outcomes, thresholds=[0.8, 0.9])
    by = {r["threshold"]: r for r in rows}
    assert by[0.8]["n_selected"] == 2
    assert by[0.8]["precision"] == 1.0
    assert by[0.9]["n_selected"] == 1
    assert by[0.9]["coverage"] == 0.25


def test_classify_opportunity_abstains_below_70():
    d = classify_opportunity(0.65)
    assert d.qualifies is False
    assert d.classification == "NO OPPORTUNITY"


def test_classify_opportunity_abstains_on_data_quality():
    d = classify_opportunity(0.95, data_quality_ok=False)
    assert d.qualifies is False
    assert d.reason == "data_quality_failed"


def test_classify_opportunity_high_confidence():
    d = classify_opportunity(0.92, data_quality_ok=True, model_agreement_ok=True)
    assert d.qualifies is True
    assert d.classification == "HIGH CONFIDENCE"
    assert d.bucket == "90-94"


def test_quality_score_separate_from_probability():
    s = opportunity_quality_score(calibrated_probability=0.9, data_quality=1.0,
                                  model_agreement=1.0, historical_reliability=1.0,
                                  timing_uncertainty=0.0, interval_width=0.0,
                                  expected_magnitude=1.0)
    assert 0 <= s <= 100
    # not equal to probability percent in a trivial way; it's a composite
    assert s > 80
    s2 = opportunity_quality_score(calibrated_probability=0.9, data_quality=0.0,
                                   model_agreement=0.0, historical_reliability=0.0)
    assert s2 < s
