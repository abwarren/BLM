# Anticipatory Opportunity Engine — Research Package

Status: **research scaffolding only**.
This package does not yet implement a trained model or a production execution path.

## Purpose

This package is the top-level home for the selective prediction workstream
described in the BLM master directive:

- anticipate high-quality basketball market opportunities before they materialize;
- forecast future peak, minimum, and entry windows;
- monitor the market while waiting;
- enter only when predefined conditions are met;
- reject opportunities when the original forecast becomes invalid;
- preserve every original forecast.

## What this package is

- A research layer **above** the existing four-target Peak Value Model in
  `blm_v4/peak_value_model.py`.
- A place to build Engine A (early forecast) and Engine B (conditional execution)
  as separate, testable components.
- A place to record forecasts, input snapshots, and decisions immutably.
- A place to build the historical opportunity dataset and backtesting engine.

## What this package is not

- It is not a replacement for the existing peak/minimum models.
- It is not a production betting executor.
- It is not an authority for stake limits or execution safety.
- It is not permitted to promote an unvalidated model.

## First decisions

1. Primary research dataset: the recent 90-day clean window
   (2026-09-25 .. 2026-12-24) subject to the data-readiness audit in
   `docs/analysis/BLM_90_DAY_DATA_READINESS_AUDIT.md`.
2. No model is trained or approved until the data-readiness findings are
   documented and independently QA'd.
3. Every forecast must be stored, not overwritten.
4. All features must be reconstructable from information available at the
   prediction timestamp.
5. Settlement outcomes may be used as labels only, never as model input.
6. Chronological train/validation/test splits are mandatory.
7. Selectivity is the primary metric; the system must be allowed to return
   `NO OPPORTUNITY`.
8. Betting safety limits and execution authority remain server-side and outside
   this research package.

## Implemented research components (2026-12-29)

- `eligibility.py` — fail-closed eligibility gate. A row is refused for
  missing/invalid line, non-LIVE or unknown market status, unknown or > 300 s
  market age, non-VALID observation status, terminal or non-predictive flag,
  missing/invalid clock, score mismatch, post-cutoff timestamp, or sequence
  regression. Never substitutes an older line.
- `research_pipeline.py` — read-only chronological pipeline over pre-cutoff
  clean rows (`mode=ro`, `PRAGMA query_only=1`). Applies the gate per game,
  builds point-in-time examples with `features_at`/`build_labels`, and reports
  eligible/refused counts by reason.
- Tests: `tests/anticipatory_opportunity/test_eligibility.py` and
  `test_research_pipeline.py`.
- Report: `docs/analysis/BLM_OPPORTUNITY_ENGINE_V1_LOCAL_PIPELINE.md`.
- `prediction_ledger.py` — append-only research prediction ledger (new
  separate SQLite file; UPDATE/DELETE blocked by triggers). Outcomes go in a
  separate append-only table.
- `evaluate_v1.py` — evaluates existing OE V1 artefacts on eligible rows with
  the chronological test split, appends predictions to the ledger, and reports
  AUC/Brier/coverage/MAE separately per cohort. No training, no settlement.
- Report: `docs/analysis/BLM_OPPORTUNITY_ENGINE_DATA_VALIDITY_V1.md`.
- `full_validation.py` — full chronological game-level validation (one
  pre-declared checkpoint per game, fresh train-only model, bootstrap CIs,
  strict settlement/ROI availability check). Report:
  `docs/analysis/BLM_OPPORTUNITY_ENGINE_V1_FULL_VALIDATION.md`.
- `train.py` does **not** yet use the gate; do not train on unfiltered rows.

## Directory policy

- Keep research code, fixtures, and tests under this package instead of scattering
  them across `scripts/`.
- Keep analysis artefacts under `docs/analysis/`, not in the package itself.
- Do not write to production databases from research code; use read-only paths
  where applicable.
