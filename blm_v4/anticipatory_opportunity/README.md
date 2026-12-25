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

## Directory policy

- Keep research code, fixtures, and tests under this package instead of scattering
  them across `scripts/`.
- Keep analysis artefacts under `docs/analysis/`, not in the package itself.
- Do not write to production databases from research code; use read-only paths
  where applicable.
