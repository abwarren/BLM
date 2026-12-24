# Second-Half Peak V1 — Results Report (2026-12-24)

## 1. Experiment setup
- Data: 76,351 eligible games from `/srv/blm/data/live/blm_metrics_clean.db`.
- Chronological split by `first_seen_at`: train 53,445 / validation 11,452 / test 11,454. No game appears in more than one split. Test set was not used for fitting.
- Features: 20 causal halftime features (first half only). Targets: `second_half_peak` and `second_half_peak_increment`.
- Models: historical mean baseline, linear regression, random forest, LightGBM, XGBoost.
- Intervals: 80% and 90% residual intervals fitted on validation residuals.
- Reproducible entry point: `python -m ml.second_half_peak.run_eval --data <dataset.csv> --out <dir>`.

## 2. Output A — Second-half peak (full out-of-sample test)

| Model | n | MAE | RMSE | Bias | MedAE | <=3 | <=5 | <=10 | 80% cov | 90% cov | Peak-band acc |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Historical mean | 11454 | 14.54 | 18.56 | -0.54 | 12.32 | 0.130 | 0.215 | 0.426 | 0.842 | 0.930 | 0.483 |
| Linear regression | 11454 | 8.31 | 11.36 | 1.18 | 6.65 | 0.236 | 0.384 | 0.689 | 0.837 | 0.931 | 0.689 |
| Random forest | 11454 | 8.25 | 11.16 | -0.25 | 6.68 | 0.233 | 0.384 | 0.692 | 0.844 | 0.938 | 0.685 |
| **LightGBM** | 11454 | **8.04** | **10.95** | **0.03** | **6.54** | **0.243** | **0.395** | **0.703** | 0.843 | 0.938 | **0.695** |
| XGBoost | 11454 | 8.13 | 11.06 | -0.19 | 6.58 | 0.240 | 0.393 | 0.697 | 0.841 | 0.934 | 0.690 |

LightGBM MAE is 44.7% lower than the historical mean baseline (8.04 vs 14.54). Bias is near zero.

## 3. Output B — Second-half peak increment (full out-of-sample test)

| Model | n | MAE | RMSE | Bias | MedAE | <=3 | <=5 | <=10 | 80% cov | 90% cov | Increment-band acc |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Historical mean | 11454 | 14.54 | 18.56 | -0.54 | 12.32 | 0.130 | 0.215 | 0.426 | 0.842 | 0.930 | 0.199 |
| Linear regression | 11454 | 8.31 | 11.36 | 1.18 | 6.65 | 0.236 | 0.384 | 0.689 | 0.837 | 0.931 | 0.515 |
| Random forest | 11454 | 8.22 | 11.12 | -0.30 | 6.67 | 0.237 | 0.388 | 0.690 | 0.839 | 0.937 | 0.508 |
| **LightGBM** | 11454 | **8.01** | **10.93** | **-0.04** | **6.53** | **0.245** | **0.396** | **0.706** | 0.846 | 0.936 | **0.510** |
| XGBoost | 11454 | 8.10 | 11.03 | -0.21 | 6.58 | 0.243 | 0.392 | 0.699 | 0.843 | 0.936 | 0.507 |

Intervals (LightGBM increment): 80% residual bounds -13.34 to +14.12 (width 27.46); 90% bounds -18.74 to +18.12 (width 36.87). Coverages are close to nominal on the test set.

## 4. Subgroup results (LightGBM, test set, target = second_half_peak)

| Group | n | MAE | Bias | Within 10 |
|---|---:|---:|---:|---:|
| Peak in Q3 | 64 | 62.57 | 62.57 | 0.000 |
| Peak in Q4 | 11,390 | 7.73 | -0.32 | 0.707 |
| Peak in OT | 0 | — | — | — |
| Halftime total < 80 | 2,293 | 7.82 | 0.59 | 0.715 |
| Halftime total 80–100 | 5,005 | 7.74 | -0.16 | 0.716 |
| Halftime total 100–120 | 2,881 | 8.51 | 0.15 | 0.686 |
| Halftime total >= 120 | 1,275 | 8.54 | -0.52 | 0.669 |
| BETUAL_NBA | 11,236 | 7.99 | 0.07 | 0.705 |
| CYBER_2K26 | 218 | 10.52 | -2.18 | 0.610 |

The Q3 group is small (0.6% of test) but has very high error because those games show a total decrease after the Q3 peak (data anomaly or label issue). Overtime has no test samples.

## 5. Meaningful additional peak — classification analysis
A game is classified as producing a meaningful additional peak if `second_half_peak_increment >= threshold`. Logistic regression on halftime features.

| Threshold | Positive train | Positive test | AUC | Accuracy | F1 |
|---:|---:|---:|---:|---:|---:|
| 40 | 52,736 | 11,421 | 0.687 | 0.997 | 0.999 |
| 60 | 50,566 | 11,196 | 0.724 | 0.977 | 0.989 |
| 80 | 37,603 | 8,362 | 0.858 | 0.798 | 0.874 |
| 100 | 17,525 | 3,414 | 0.944 | 0.891 | 0.813 |

Thresholds 40 and 60 are near-all-positive and are not useful as filters. Thresholds 80 and 100 are more discriminative. The threshold choice changes both sample size and classifier accuracy.

## 6. Live prediction and ledger (Phase 7)
- Immutable tables: `halftime_peak_predictions` and `halftime_peak_outcomes` in `ml/second_half_peak/runs/eval_all/halftime_ledger.db`.
- Stored fields: game id, halftime timestamp, halftime total, predicted peak, predicted increment, 80%/90% intervals, model version, feature snapshot, created time.
- A repeat insert for the same `(game, model_version, target_mode)` returns false and does not change the prediction.
- 11,454 test predictions were persisted and scored. One additional live-demo prediction was written and scored for game `31948410` (predicted peak 141.6, actual 127, actual increment 55).
- Live script: `python -m ml.second_half_peak.predict_halftime --game-id <id> --model-dir ... --ledger ...` (uses only first-half rows).

## 7. Model versioning and artifacts
- Model version: `second-half-peak-v1-lgbm`.
- Saved models: `ml/second_half_peak/runs/eval_all/models/second_half_peak_lightgbm.joblib` and `second_half_peak_increment_lightgbm.joblib`.
- Metadata: `ml/second_half_peak/runs/eval_all/model_version.json` (features, split sizes, interval bounds, creation UTC).
- Training and evaluation are deterministic (random seed 42). The model was not deployed to production.

## 8. Tests
`ml/second_half_peak/tests`: 10 passed.
- Halftime boundary uses period label, not 50% progress.
- Elapsed fallback works when labels are missing.
- Second-half target excludes first-half peaks.
- First-half peak is kept as a feature.
- Leakage test: changing second-half data does not change features.
- Target columns are disjoint from feature columns.
- Chronological split has no game overlap.
- Metrics, exclusions, and immutable ledger tests pass.

## 9. Limitations and interpretation
- Because `total_points` is cumulative, `second_half_peak` equals `final_total` in 99.94% of eligible games. This V1 model is effectively a halftime final-total predictor, not a peak-detection model for a line that moves up and down.
- No overtime peak samples were available in the eligible set.
- Q3 peak anomalies (1,593 games total; 64 in test) are not handled well.
- Overtime identification relies on the `OT` label; no OT peak was observed.
- Halftime market line is missing for 4.2% of games.
- Test results are retrospective and from a chronological holdout. The model is research-only and must not be promoted without shadow deployment and approval.
- The user-requested decision "does first-half information have predictive value for second-half peaks?" is **yes** in this dataset: LightGBM MAE 8.04 vs baseline 14.54, and peak-band accuracy 0.695 vs 0.483. But the target is close to final total, so the result should be read with that caveat.
