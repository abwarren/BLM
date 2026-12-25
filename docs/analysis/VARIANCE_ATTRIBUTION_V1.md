# Variance and Error Attribution V1 (research only)

Research only. No production, collector, executor or betting changes. Data: V2 pre-drop dataset (`/srv/blm/data/research/predrop_v2/obs_v2.parquet`) and locked-test scored rows.

## 1. Numerical residual distributions (final_total minus fair_total)

| Split | N | Mean | Std | MAE | RMSE | p5 | p50 | p95 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| train | 4205133 | 7.34 | 26.22 | 20.10 | 27.23 | -34.0 | 7.5 | 44.5 |
| val | 1683396 | 7.88 | 26.69 | 20.63 | 27.83 | -35.5 | 8.5 | 45.5 |
| test | 413744 | 8.07 | 38.14 | 22.26 | 38.99 | -32.5 | 0.0 | 93.0 |

Projected-final-total residuals (test): {"n": 413744, "mean": 8.072503770447426, "std": 38.14423832048427, "mae": 22.260815866816195, "rmse": 38.989078396055845, "p1": -78.0, "p5": -32.5, "p25": -8.0, "p50": 0.0, "p75": 11.5, "p95": 93.0, "p99": 144.0, "skew": 1.4228472522555036, "kurtosis": 4.487037129156152}

Note: `projected_final_total` and `fair_total` are identical in 99.97% of actionable rows in this dataset, so their residual tables coincide.

## 2. Conditional uncertainty (test)

Fair-total residual std by progress band:
- 0-25: n=104453, mean=3.73, std=46.45, rmse=46.60
- 25-50: n=109078, mean=9.89, std=36.96, rmse=38.26
- 50-75: n=118615, mean=10.23, std=34.55, rmse=36.03
- 75-92: n=81598, mean=8.07, std=31.92, rmse=32.93

By volatility category (line_vol_5 tertiles from train):
- low: n=35791, mean=3.33, std=36.03, rmse=36.18
- mid: n=105299, mean=6.58, std=36.50, rmse=37.09
- high: n=241305, mean=9.38, std=37.90, rmse=39.04
- unknown: n=31349, mean=8.46, std=46.31, rmse=47.07

## 3. Drop-prediction error attribution (test)
- Test observations scored: 414554
- Segment tests performed: 18; BH FDR<0.05 significant: 17

Largest calibration gaps (actual drop3 rate minus model probability):

| Segment | N | Actual | Pred | Gap | BH q |
|---|---:|---:|---:|---:|---:|
| quarter_idx=3 | 102341 | 0.280 | 0.234 | +0.046 | 0 |
| bucket=75-92 | 81744 | 0.228 | 0.192 | +0.037 | 3.5e-186 |
| bucket=50-75 | 118922 | 0.569 | 0.535 | +0.034 | 9.15e-138 |
| vol_cat=high | 241834 | 0.589 | 0.556 | +0.033 | 3.08e-300 |
| density_cat=high_density | 277298 | 0.595 | 0.564 | +0.031 | 0 |
| test_half=test_first_half | 182156 | 0.582 | 0.553 | +0.029 | 3.82e-185 |
| vol_cat=mid | 105501 | 0.556 | 0.530 | +0.026 | 1.41e-86 |
| fresh_cat=fresh<=15s | 413096 | 0.581 | 0.556 | +0.026 | 0 |

Persistence across first vs second half of the test period:
- bucket: segments=4, gap corr=0.6882774512288259, sign agreement=1.0
- vol_cat: segments=4, gap corr=0.7237826333945152, sign agreement=1.0
- fresh_cat: segments=1, gap corr=None, sign agreement=None
- density_cat: segments=2, gap corr=1.0, sign agreement=1.0

## 4. Data / execution audit (category C)
- Market quote age (seconds): median 5.89, p90 26.80, p95 39.35, p99 486.32; >15s 24.92%; >60s 3.67%.
- Seconds since previous observation: median 10.46; non-positive 0.000%; >60s 6.58%.
- Excluded before modelling: REPLAY 126,855 rows; MISSING_CLOCK 2,010,525 rows; terminal 4,829 rows. Duplicate actionable (game, timestamp, line) groups: 0.
- Observation density by split (obs/game): train=88.2, val=106.0, test=26.1
- drop_ge_3 base rate by split: train=0.682, val=0.695, test=0.582
- Final-total label check: 19/19 BETUAL_NBA reference games matched clean_games.final_total exactly.
- Market-vs-fair shift (median line minus fair_total): train 7.50, val 9.50, test -0.50. The test period has a much smaller market-vs-fair gap, so UNDER value/EV distributions shift sharply from val to test.

## 5. Error classification
- **B_ordinary_variance / period drift**: drop_ge_3 base rate train 0.682 -> test 0.582 (gap -0.100); observation density changed 88.2 -> 26.1 obs/game. Action: do not retrain automatically; treat period/coverage drift as an input-validity issue before model change.
- **A_genuine_model_error: NOT ESTABLISHED**: 17 of 18 segment calibration-gap tests survive BH FDR 0.05 on test; positive-gap share 0.9411764705882353; mean gap +0.0226; range [-0.0199, +0.0459]. The gaps are same-direction positive level shifts (model under-predicts drop rate on test), matching the base-rate drop from train to test, not a segment-specific sign reversal. Segment ranking persists across test halves because the drift affects the whole test period. No reproducible structural error pattern is established. Action: do not change model weights from these tests; monitor base-rate and data-density drift as input validity issues. Do not treat significance alone as betting value.
- **C_data_execution_error**: REPLAY rows excluded 126855; MISSING_CLOCK excluded 2010525; stale market quotes >15s 24.9%; observation density dropped sharply in test. Action: investigate collector/market-capture coverage and stale quotes before changing model weights.

## 6. Conclusion
- drop_prediction: Test calibration gaps are mostly a uniform positive level shift consistent with ordinary variance and period/coverage drift (train drop rate 0.682 -> test 0.582, density 88.2 -> 26.1 obs/game). No segment-specific structural model error is established; the outcome may be partly unpredictable.
- numerical_final_total: Residual std is conditional on progress and volatility; report conditional uncertainty rather than a single global sigma.
- data_quality: Replay/missing-clock/terminal rows were excluded; actionable duplicates were zero; stale quotes exist and observation density changed by split.
- allowed_conclusion: Outcome may be partly unpredictable; no automatic retraining justified by these results.

## Limits
- Residual/calibration checks measure prediction error, not betting profitability.
- Segment tests are approximate normal-approximation tests; BH FDR is applied across tested segments.
- Test period has lower observation density than train; this can affect both features and base rates.
- The derived final_total label is used for the 88k dataset; 19/19 reference games matched official final_total.
