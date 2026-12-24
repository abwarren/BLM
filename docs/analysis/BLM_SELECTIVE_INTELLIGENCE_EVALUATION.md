# Selective Intelligence Evaluation — Status Note

- Generated: 2026-12-24
- Status: **not started**
- QA state: **AWAITING_QA**

## Purpose

Once the historical opportunity dataset is validated, train a separate
opportunity-selection model that learns to distinguish strong opportunities from
weak ones, with the primary objective of high precision at low coverage.

## Candidates to evaluate

- LightGBM
- XGBoost
- CatBoost

## Selection thresholds to test

- top 1%
- top 3%
- top 5%
- top 10%

Thresholds must be selected on validation data, not on the final test set.

## Validation rules

- Chronological train/validation/test splits.
- No future observations in prediction inputs.
- No settlement information in features.
- No threshold optimization on the final test set.
- Untouched chronological test set for final evaluation.

## Current state

No model has been trained. This note exists so the deliverable is represented in
the repository. Actual training and evaluation belong after the data-readiness audit
and the opportunity dataset contract are agreed.
