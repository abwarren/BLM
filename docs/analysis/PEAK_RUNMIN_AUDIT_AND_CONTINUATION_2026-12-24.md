# Peak / Running-Minimum — Audit and Continuation (2026-12-24)

## 1. Existing implementations (audit)

| Layer | Location | Targets served | Status |
|---|---|---|---|
| Logistic (v1) | `ml/models/peak_runmin_v1/*.json` + `scripts/peak_runmin_research.py` | peak_done, runmin_done, peak_band, runmin_band | AWAITING_QA; 9 tests pass |
| Logistic (v2) | `ml/models/peak_runmin_v2/*.json` + `scripts/peak_runmin_research_v2.py` | + game/future value bands, movement bands, future_peak_delta, future_min_delta regression | AWAITING_QA; 14 tests pass |
| Production module | `blm_v4/peak_model.py` (uncommitted draft) | peak_done, runmin_done, peak_band, runmin_band | unreviewed draft; no tests |
| TCN research | `ml/tcn/` (untracked) | all four (band/timing/mag for peak+min) | research only; 2 tests; torch not installed in this env |
| 70-80 band model | `scripts/peak_70_80_*` | 70-80% band recognition | F1=0.099, low predictive ability |
| Coverage audit | `scripts/peak_runmin_coverage_audit.py` | adequacy / eligibility | 11 tests pass |

## 2. Completed, tested, validated

- 34 tests pass across `test_peak_runmin_research_2026_12_18.py`,
  `test_peak_runmin_research_v2_2026_12_18.py`,
  `test_peak_runmin_coverage_audit_2026_12_21.py`.
- v1 held-out: peak_done AUC 0.8465, runmin_done AUC 0.8325;
  peak_band acc 0.1726 (within-1 0.5050); runmin_band acc 0.1827 (within-1 0.4985).
- v2 held-out: future_peak_value_band acc 0.5387 (within-1 0.9336);
  future_min_value_band acc 0.5197 (within-1 0.9271);
  future_peak_delta MAE 4.048 (corr 0.4289); future_min_delta MAE 3.865 (corr 0.4233).
- TCN (medium, 2000 games): peak timing MAE 14.62, runmin timing MAE 14.52;
  magnitude MAE 10.81 / 19.57.
- All cycles remain AWAITING_QA; no model promoted.

## 3. Four-target coverage gap (primary objective)

The production module served progress-point (band) and done (binary) but did
NOT predict the eventual value. v2 research had the value models but they
were not wired into importable production code.

## 4. Continuation added this session

- New additive module `blm_v4/peak_value_model.py` exposing:
  - `predict_eventual_peak_value` (value band + estimate + future peak value + delta + interval)
  - `predict_eventual_min_value` (value band + estimate + future min value + delta + interval)
  - `predict_peak_progress` (progress point band)
  - `predict_min_progress` (progress point band)
  - `predict_all` (all four targets)
- Fail-closed on missing rows / missing live line / missing model files.
- New tests `tests/test_peak_value_model.py`: 6 passed.
- No existing file overwritten; `blm_v4/peak_model.py` draft left untouched.

## 5. Outstanding tasks

- Independent QA (DeepSeek) of v1/v2 labels, splits, metrics, and the new module.
- Full-population rerun of v1/v2 once storage and torn-DB blockers clear.
- Probability calibration and threshold tuning on a held-out validation set.
- TCN population scale-up; torch not installed in this environment (tests skipped).
- Wiring the four-target predictions into the dashboard/API (currently the
  uncommitted `api.py` draft handles only progress/done; value wiring pending).
- Settlement coverage: only ~162 games have `final_total`; value targets do not
  depend on it, but profitability/EV evaluation does.
PY