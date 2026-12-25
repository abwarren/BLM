# Pre-Drop Pattern Recognition Engine — Step 2 (research only)
Research only. No production changes. Data: validated_opportunity_dataset_v2.csv (Betual finals as trusted labels). 92% prediction cutoff enforced on actionable observations.
## Splits (chronological by game first observation)
train 285 games / 30612 obs; val 95 / 10143; test 96 / 9298.
Target (primary): `drop_ge_3_h9999` = market total drops >=3 points at any later actionable observation (<=92%). Base rates: train 0.671, val 0.715, test 0.672.
## Model (LightGBM, time-causal features)
train AUC n/a; val AUC 0.736 acc 0.701 prec 0.824 rec 0.740 FPR 0.396; test AUC 0.722 acc 0.689 prec 0.775 rec 0.757 FPR 0.452.
Confusion (test): TN/FP/FN/TP = 1671/1376/1517/4734.
## Top features (importance)
- line: 1336
- drawdown_from_max: 732
- n_prior_obs: 688
- mins_since_start: 672
- current_total_points: 657
- pace_gap: 638
- fair_total: 619
- projected_final_total: 524
- fair_minus_line: 522
- progress_pct: 508
- proj_minus_line: 454
- pts_vol_5: 397
## Decision tree rules (depth<=4)
```
|--- progress_pct <= 76.25
|   |--- line_delta_1 <= 0.50
|   |   |--- progress_pct <= 46.25
|   |   |   |--- pts_vol_5 <= 10.58
|   |   |   |   |--- class: 1
|   |   |   |--- pts_vol_5 >  10.58
|   |   |   |   |--- class: 0
|   |   |--- progress_pct >  46.25
|   |   |   |--- ups_5 <= 0.50
|   |   |   |   |--- class: 0
|   |   |   |--- ups_5 >  0.50
|   |   |   |   |--- class: 1
|   |--- line_delta_1 >  0.50
|   |   |--- line_delta_1 <= 3.50
|   |   |   |--- pts_vol_5 <= 7.42
|   |   |   |   |--- class: 1
|   |   |   |--- pts_vol_5 >  7.42
|   |   |   |   |--- class: 0
|   |   |--- line_delta_1 >  3.50
|   |   |   |--- pts_delta_1 <= 7.50
|   |   |   |   |--- class: 1
|   |   |   |--- pts_delta_1 >  7.50
|   |   |   |   |--- class: 1
|--- progress_pct >  76.25
|   |--- progress_pct <= 83.75
|   |   |--- ups_5 <= 0.50
|   |   |   |--- pace_gap <= -0.54
|   |   |   |   |--- class: 0
|   |   |   |--- pace_gap >  -0.54
|   |   |   |   |--- class: 0
|   |   |--- ups_5 >  0.50
|   |   |   |--- line_delta_1 <= -1.50
|   |   |   |   |--- class: 0
|   |   |   |--- line_delta_1 >  -1.50
|   |   |   |   |--- class: 0
|   |--- progress_pct >  83.75
|   |   |--- progress_pct <= 88.75
|   |   |   |--- n_prior_obs <= 85.50
|   |   |   |   |--- class: 0
|   |   |   |--- n_prior_obs >  85.50
|   |   |   |   |--- class: 0
|   |   |--- progress_pct >  88.75
|   |   |   |--- fair_minus_line <= 5.75
|   |   |   |   |--- class: 0
|   |   |   |--- fair_minus_line >  5.75
|   |   |   |   |--- class: 0

```
## Top univariate differences (train)
- progress_pct: drop_mean=44.569 vs nondrop_mean=60.160 (diff -15.591)
- mins_since_start: drop_mean=15.543 vs nondrop_mean=21.631 (diff -6.088)
- current_total_points: drop_mean=95.214 vs nondrop_mean=121.695 (diff -26.481)
- n_prior_obs: drop_mean=52.131 vs nondrop_mean=69.246 (diff -17.115)
- ups_5: drop_mean=1.292 vs nondrop_mean=1.032 (diff 0.259)
- line_delta_1: drop_mean=0.208 vs nondrop_mean=-0.375 (diff 0.582)
- drawdown_from_max: drop_mean=-5.514 vs nondrop_mean=-7.162 (diff 1.648)
- line_vol_5: drop_mean=1.604 vs nondrop_mean=1.377 (diff 0.227)
- line_delta_3: drop_mean=0.278 vs nondrop_mean=-0.410 (diff 0.688)
- line_delta_5: drop_mean=0.325 vs nondrop_mean=-0.419 (diff 0.744)
- projected_final_total: drop_mean=223.723 vs nondrop_mean=209.580 (diff 14.142)
- pts_per_prog: drop_mean=2.237 vs nondrop_mean=2.096 (diff 0.141)
## Top sequence patterns (3-obs state, min support 20) by precision
- lineup|paceneg|projabove|manydowns -> lineup|paceneg|projabove|fewdowns -> lineup|paceneg|projabove|fewdowns: n=20, drops=19, precision=0.950, wilson_lo=0.950
- linedown|pacepos|projbelow|manydowns -> lineup|pacepos|projbelow|fewdowns -> lineflat|pacepos|projbelow|fewdowns: n=20, drops=19, precision=0.950, wilson_lo=0.950
- linedown|pacepos|projbelow|fewdowns -> lineup|pacepos|projbelow|fewdowns -> lineup|pacepos|projbelow|fewdowns: n=26, drops=24, precision=0.923, wilson_lo=0.923
- linedown|pacepos|projbelow|manydowns -> lineflat|pacepos|projbelow|fewdowns -> lineup|pacepos|projbelow|fewdowns: n=23, drops=21, precision=0.913, wilson_lo=0.913
- linedown|pacepos|projbelow|fewdowns -> linedown|pacepos|projbelow|fewdowns -> lineup|pacepos|projbelow|fewdowns: n=33, drops=30, precision=0.909, wilson_lo=0.909
- lineup|pacepos|projbelow|fewdowns -> lineflat|pacepos|projbelow|fewdowns -> lineup|pacepos|projbelow|fewdowns: n=29, drops=26, precision=0.897, wilson_lo=0.897
- lineflat|pacepos|projbelow|fewdowns -> linedown|pacepos|projbelow|fewdowns -> lineup|pacepos|projbelow|fewdowns: n=50, drops=44, precision=0.880, wilson_lo=0.880
- linedown|pacepos|projbelow|fewdowns -> linedown|pacepos|projbelow|manydowns -> linedown|pacepos|projbelow|manydowns: n=23, drops=20, precision=0.870, wilson_lo=0.870
- linedown|pacepos|projbelow|fewdowns -> lineflat|pacepos|projbelow|fewdowns -> lineup|pacepos|projbelow|fewdowns: n=38, drops=33, precision=0.868, wilson_lo=0.868
- linedown|paceneg|projabove|manydowns -> lineup|paceneg|projabove|fewdowns -> lineup|paceneg|projabove|fewdowns: n=253, drops=216, precision=0.854, wilson_lo=0.854
- lineflat|pacepos|projbelow|fewdowns -> lineup|pacepos|projbelow|fewdowns -> linedown|pacepos|projbelow|fewdowns: n=54, drops=46, precision=0.852, wilson_lo=0.852
- lineup|pacepos|projbelow|fewdowns -> linedown|pacepos|projbelow|fewdowns -> lineup|pacepos|projbelow|fewdowns: n=47, drops=39, precision=0.830, wilson_lo=0.830
## Lead time
Detected drops in test: 75; median lead 0.0 min; mean 0.7 min.
## Extra targets
- drop_ge_2_h9999: val prec 0.877 rec 0.746 FPR 0.394 (base 0.791); test prec 0.841 rec 0.761 FPR 0.435 (base 0.752).
- drop_ge_5_h9999: val prec 0.680 rec 0.702 FPR 0.399 (base 0.548); test prec 0.631 rec 0.759 FPR 0.437 (base 0.496).
- drop_ge_3_h5: val prec 0.703 rec 0.704 FPR 0.381 (base 0.562); test prec 0.671 rec 0.677 FPR 0.381 (base 0.535).
- drop_ge_3_h10: val prec 0.766 rec 0.717 FPR 0.403 (base 0.648); test prec 0.738 rec 0.710 FPR 0.413 (base 0.620).
## Caveats
- Labels are future within same game; time-causal features only. No post-92% observations used.
- Betual finals are trusted labels but not FT-verified (0 overlap with verified store).
- Locked test is 96 games in one recent period, BETUAL_NBA, MatchTotal only.
- This is research; no production changes.
