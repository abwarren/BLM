# Anticipatory Opportunity Research — Status and Decisions

- Generated: 2026-12-24
- Status: **research scaffolding started; no trained model; no backtest; no promotion**
- QA state: **AWAITING_QA**
- Primary dataset: 90-day clean window subject to
  `docs/analysis/BLM_90_DAY_DATA_READINESS_AUDIT.md`
- Existing upstream model: `blm_v4/peak_value_model.py` (four-target value/timing)

## 1. Objective

BLM should anticipate a small percentage of exceptionally strong opportunities,
forecast when entry conditions may emerge, monitor the market while waiting, and
enter only when predefined conditions are met.

The primary optimization target is **precision of selected opportunities**, not
total prediction coverage.

A 90%+ hit rate is a research target, not an assumed result.

## 2. Current state

Work done in this session:

- Created `docs/analysis/BLM_90_DAY_DATA_READINESS_AUDIT.md`.
- Created `docs/analysis/BLM_ANTICIPATORY_OPPORTUNITY_RESEARCH.md`.
- Created scaffolding package `blm_v4/anticipatory_opportunity/`:
  - `README.md`
  - `forecast_snapshot.py`
- Created initial tests `tests/anticipatory_opportunity/test_forecast_snapshot.py`.
- Created placeholder research notes `docs/analysis/BLM_HISTORICAL_OPPORTUNITY_DISCOVERY.md`
  and `docs/analysis/BLM_OPPORTUNITY_BACKTEST_REPORT.md` and
  `docs/analysis/BLM_SELECTIVE_INTELLIGENCE_EVALUATION.md` as todo skeletons for later.

No model training has occurred. No backtest has run.

## 3. Relationship to the existing peak value model

The Anticipatory Opportunity Engine is layered **above** the existing four-target
Peak Value Model.

Existing upstream capability:

- `predict_eventual_peak_value`
- `predict_eventual_min_value`
- `predict_peak_progress`
- `predict_min_progress`
- `predict_all`

Relevant probe results already in the repository:

- `docs/analysis/PROBE_PEAK_RUNMIN_V2_DRIVE_2026-12-24.md` shows peak/min value MAE
  and timing error on a bounded deterministic sample.
- Value prediction is strong in that probe; timing prediction is still far from
  precise enough to select 90% winners by itself.

This package does not replace that model. It builds the forecast, monitoring,
selection, and persistence layers around it.

## 4. First decisions

1. Research dataset is the recent 90-day clean window pending the data-readiness
   audit.
2. No training or approval until the data-readiness findings are documented and
   independently QA'd.
3. Every forecast is stored immutably; original forecasts are never overwritten.
4. Features must be reconstructable from information available at the prediction
   timestamp.
5. Settlement outcomes are labels only, never model inputs.
6. Chronological train/validation/test splits are mandatory.
7. The engine must be allowed to return `NO_OPPORTUNITY`.
8. Betting safety limits and execution authority remain server-side and outside
   this package.

## 5. Stop conditions

- Do not train any model before the data-readiness audit is documented.
- Do not promote any model before independent QA and chronological test-set
  evaluation.
- Do not treat timing-only results as evidence of a 90%+ selection hit rate.

## 6. Known limitations and risks

- The current local environment is a laptop, not an EC2 instance.
- The raw `blm_pokerbet.db` is torn; the newest clean rows have partial provenance.
- Settlement coverage is sparse across the clean dataset.
- Exact 90-day window counts were still being computed when this note was written.
- Existing peak/min probe results are from a bounded sample, not full population.

## 7. Next actions

- Finish the exact 90-day window counts and fold them into the data-readiness audit.
- Add market-line validity, duplicate, replay, clock, and market-integrity checks
  for the window.
- Build the historical opportunity dataset contract under this package.
- Implement Engine A and Engine B scaffolding in a testable form.
- Implement the backtesting engine in a chronological replay form.
- Train and evaluate only after the dataset and validation rules are agreed.

## 8. Related files

- `blm_v4/anticipatory_opportunity/README.md`
- `blm_v4/anticipatory_opportunity/forecast_snapshot.py`
- `tests/anticipatory_opportunity/test_forecast_snapshot.py`
- `docs/analysis/BLM_90_DAY_DATA_READINESS_AUDIT.md`
- `docs/analysis/BLM_HISTORICAL_OPPORTUNITY_DISCOVERY.md`
- `docs/analysis/BLM_OPPORTUNITY_BACKTEST_REPORT.md`
- `docs/analysis/BLM_SELECTIVE_INTELLIGENCE_EVALUATION.md`
- `blm_v4/peak_value_model.py`
- `docs/analysis/PROBE_PEAK_RUNMIN_V2_DRIVE_2026-12-24.md`
