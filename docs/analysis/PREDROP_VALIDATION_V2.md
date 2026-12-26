# Pre-Drop Validation V2 (research only)

Research only. No production changes. No collector/executor/machine changes.

## Data and split
- Dataset: `/home/ubuntu/blm-opp-research/docs/analysis/validated_opportunity_dataset_v2.csv`
- Cutoff: progress_pct <= 92.0 (actionable observations only)
- Target: `drop_ge_3_h9999` (market total drops >= 3 points at any later actionable observation in same game)
- Split (chronological by game first observation): train 285 games / 30612 obs, val 95 / 10143, test 96 / 9298
- Base drop rate: train 0.671, val 0.715, test 0.672
- Train bucket base rates: {"0-25": 0.795, "25-50": 0.774, "50-75": 0.71, "75-92": 0.389}
- Outcome label: Betual `final_total` (trusted label per BLM rules; not FT-verified against srv store; 0 reconciliation overlap).

## Q1. Does the model beat a progress-only baseline?

This is the main edge test. A model that mostly learns "early game = more drops later" is not a useful pattern engine.

### val
| Model | AUC | Brier | Precision | Recall | FPR | Base rate | Pred pos rate |
|---|---:|---:|---:|---:|---:|---:|---:|
| Full LightGBM (all features) | 0.736 | 0.201 | 0.824 | 0.740 | 0.396 | 0.715 | 0.642 |
| Progress-only logistic | 0.698 | 0.185 | 0.782 | 0.940 | 0.656 | 0.715 | 0.859 |
| Bucket base-rate baseline | 0.676 | 0.183 | 0.799 | 0.854 | 0.538 | 0.715 | 0.764 |

### test
| Model | AUC | Brier | Precision | Recall | FPR | Base rate | Pred pos rate |
|---|---:|---:|---:|---:|---:|---:|---:|
| Full LightGBM (all features) | 0.722 | 0.201 | 0.775 | 0.757 | 0.452 | 0.672 | 0.657 |
| Progress-only logistic | 0.713 | 0.193 | 0.742 | 0.940 | 0.671 | 0.672 | 0.852 |
| Bucket base-rate baseline | 0.690 | 0.191 | 0.764 | 0.873 | 0.554 | 0.672 | 0.769 |

### Test lift by progress bucket (precision)
| Bucket | N | Base rate | Full precision | Progress-LR precision | Bucket baseline precision | Lift full-base | Lift full-progressLR |
|---|---:|---:|---:|---:|---:|---:|---:|
| 0-25 | 1639 | 0.819 | 0.816 | 0.819 | 0.819 | -0.003 | -0.003 |
| 25-50 | 2791 | 0.781 | 0.792 | 0.781 | 0.781 | +0.011 | +0.011 |
| 50-75 | 2718 | 0.713 | 0.764 | 0.713 | 0.713 | +0.051 | +0.051 |
| 75-92 | 2150 | 0.368 | 0.609 | 0.539 | 0.000 | +0.241 | +0.070 |

### High-confidence threshold check (test)
| Threshold | N | Actual precision | Bucket base avg | Lift vs bucket base | Pred mean | Games |
|---:|---:|---:|---:|---:|---:|---:|
| 0.5 | 6110 | 0.775 | 0.730 | +0.045 | 0.704 | 96 |
| 0.6 | 4758 | 0.801 | 0.735 | +0.066 | 0.747 | 96 |
| 0.7 | 3054 | 0.834 | 0.742 | +0.093 | 0.801 | 92 |
| 0.8 | 1413 | 0.858 | 0.749 | +0.110 | 0.863 | 90 |
| 0.9 | 316 | 0.896 | 0.754 | +0.141 | 0.931 | 67 |

### Precision at fixed recall = 0.7 (test)
| Model | Threshold | Selected | Precision | Recall | FPR |
|---|---:|---:|---:|---:|---:|
| Full LightGBM | 0.541 | 5600 | 0.785 | 0.703 | 0.395 |
| Progress-only LR | 0.639 | 5600 | 0.792 | 0.709 | 0.383 |
| Bucket base-rate | 0.710 | 7148 | 0.764 | 0.873 | 0.554 |

Note: the bucket base-rate baseline predicts the train base rate of each progress bucket; when that rate is below 0.5 (late game) it predicts no-drop for all rows, so its precision at threshold 0.5 is degenerate (0). AUC and Brier are the fairer comparison there.

**Read:** If lift over the progress/bucket baseline is small, the model is mostly a progress proxy, not a drop-pattern detector.

## Q2. Does it identify repeatable graph patterns before drops?

Patterns were mined on train (3-observation state tokens: line direction, pace sign, projection-vs-line, downs count). Top 20 train patterns were tested on val/test.
- Train top-20 patterns evaluated on val: matched_obs=1474, precision=0.811 vs val base 0.715
- Train top-20 patterns evaluated on test: matched_obs=1188, precision=0.781 vs test base 0.672
- Top-50 train/test mined-pattern overlap count: 34
- Overlap examples: ['linedown|paceneg|projabove|fewdowns -> linedown|paceneg|projabove|fewdowns -> lineup|paceneg|projabove|fewdowns', 'linedown|paceneg|projabove|fewdowns -> linedown|paceneg|projabove|manydowns -> lineup|paceneg|projabove|fewdowns', 'linedown|paceneg|projabove|fewdowns -> linedown|paceneg|projabove|manydowns -> lineup|paceneg|projabove|manydowns', 'linedown|paceneg|projabove|fewdowns -> lineflat|paceneg|projabove|fewdowns -> lineup|paceneg|projabove|fewdowns', 'linedown|paceneg|projabove|fewdowns -> lineup|paceneg|projabove|fewdowns -> linedown|paceneg|projabove|fewdowns']

Top 10 train patterns:
| Pattern | N | Drops | Precision | Wilson lo |
|---|---:|---:|---:|---:|
| lineflat|pacepos|projbelow|fewdowns -> lineup|pacepos|projbelow|fewdowns -> linedown|pacepos|projbelow|fewdowns | 36 | 32 | 0.889 | 0.747 |
| linedown|paceneg|projabove|manydowns -> lineup|paceneg|projabove|fewdowns -> lineup|paceneg|projabove|fewdowns | 163 | 140 | 0.859 | 0.797 |
| lineup|paceneg|projabove|manydowns -> lineflat|paceneg|projabove|fewdowns -> lineup|paceneg|projabove|fewdowns | 31 | 26 | 0.839 | 0.674 |
| lineup|pacepos|projbelow|fewdowns -> linedown|pacepos|projbelow|fewdowns -> lineup|pacepos|projbelow|fewdowns | 37 | 31 | 0.838 | 0.689 |
| lineup|pacepos|projbelow|fewdowns -> lineflat|pacepos|projbelow|fewdowns -> linedown|pacepos|projbelow|fewdowns | 42 | 35 | 0.833 | 0.694 |
| lineflat|pacepos|projbelow|fewdowns -> linedown|pacepos|projbelow|fewdowns -> lineup|pacepos|projbelow|fewdowns | 30 | 25 | 0.833 | 0.664 |
| linedown|paceneg|projabove|fewdowns -> lineup|paceneg|projabove|fewdowns -> lineup|paceneg|projabove|fewdowns | 704 | 571 | 0.811 | 0.781 |
| linedown|paceneg|projabove|manydowns -> linedown|paceneg|projabove|manydowns -> lineup|paceneg|projabove|manydowns | 193 | 156 | 0.808 | 0.747 |
| lineup|paceneg|projabove|fewdowns -> linedown|paceneg|projabove|manydowns -> lineup|paceneg|projabove|fewdowns | 197 | 159 | 0.807 | 0.746 |
| linedown|paceneg|projabove|manydowns -> lineflat|paceneg|projabove|fewdowns -> lineup|paceneg|projabove|fewdowns | 197 | 159 | 0.807 | 0.746 |

Top 10 independently mined test patterns:
| Pattern | N | Drops | Precision | Wilson lo |
|---|---:|---:|---:|---:|
| linedown|paceneg|projabove|manydowns -> lineup|paceneg|projabove|manydowns -> lineup|paceneg|projabove|fewdowns | 20 | 17 | 0.850 | 0.640 |
| linedown|paceneg|projabove|manydowns -> linedown|paceneg|projabove|manydowns -> lineup|paceneg|projabove|fewdowns | 25 | 21 | 0.840 | 0.653 |
| lineup|paceneg|projabove|fewdowns -> lineflat|paceneg|projabove|fewdowns -> lineup|paceneg|projabove|fewdowns | 149 | 121 | 0.812 | 0.742 |
| linedown|paceneg|projabove|fewdowns -> linedown|paceneg|projabove|manydowns -> lineup|paceneg|projabove|fewdowns | 53 | 43 | 0.811 | 0.686 |
| linedown|paceneg|projabove|manydowns -> lineup|paceneg|projabove|fewdowns -> lineup|paceneg|projabove|fewdowns | 35 | 28 | 0.800 | 0.641 |
| linedown|paceneg|projabove|fewdowns -> linedown|paceneg|projabove|fewdowns -> lineup|paceneg|projabove|fewdowns | 133 | 105 | 0.789 | 0.713 |
| lineflat|paceneg|projabove|fewdowns -> linedown|paceneg|projabove|manydowns -> lineup|paceneg|projabove|fewdowns | 23 | 18 | 0.783 | 0.581 |
| linedown|paceneg|projabove|fewdowns -> lineup|paceneg|projabove|fewdowns -> lineup|paceneg|projabove|fewdowns | 191 | 149 | 0.780 | 0.716 |
| lineup|paceneg|projabove|fewdowns -> linedown|paceneg|projabove|manydowns -> lineup|paceneg|projabove|fewdowns | 45 | 35 | 0.778 | 0.637 |
| linedown|paceneg|projabove|manydowns -> linedown|paceneg|projabove|manydowns -> lineup|paceneg|projabove|manydowns | 45 | 35 | 0.778 | 0.637 |

**Read:** High precision on small train-mined samples is not enough. Repeatability requires the same patterns to show lift on unseen test games.

## Q3. How early does it identify drops?

### test full model
- True-positive signals: 4734
- False-positive signals: 1376
- Lead time measured from signaling observation to first future obs where line <= that obs line - 3. Median 1.50 min; all TP signals have a future drop by construction.
- Lead time (minutes): min 0.01, p25 0.61, median 1.50, p75 3.99, max 28.62, mean 3.19

### test progress-only LR
- True-positive signals: 5878
- False-positive signals: 2046
- Lead time measured from signaling observation to first future obs where line <= that obs line - 3. Median 1.68 min; all TP signals have a future drop by construction.
- Lead time (minutes): min 0.01, p25 0.67, median 1.68, p75 4.30, max 28.62, mean 3.34

### Per-game (first signal per game)
| Split/model | Games | Games signaled | Games with drop | Signal precision/game | Game drop base rate |
|---|---:|---:|---:|---:|---:|
| val full | 95 | 95 | 93 | 0.853 | 0.979 |
| test full | 96 | 96 | 95 | 0.781 | 0.990 |
| test progress-lr | 96 | 96 | 95 | 0.802 | 0.990 |

**Read:** Median lead is only ~1.5 min (p75 ~4 min); the model usually fires within a few minutes of the drop, not well before it. Early-warning value is limited.

## Q4. Does staged confirmation improve actual UNDER results?

Simulation (research only): candidate when progress 70-92, pace_gap < 0, line-fair >= 2. Confirm when 2 consecutive qualifying observations and no line up-spike > 3. UNDER profit uses Betual final_total and under_odds.

| Split | Candidates | Confirmed | Unconfirmed | All-candidate ROI% | Confirmed ROI% (at confirm) | Confirmed ROI% (at candidate) | Unconfirmed ROI% (at candidate) |
|---|---:|---:|---:|---:|---:|---:|---:|
| train | 412 | 181 | 231 | 8.75 | 23.06 | 21.14 | -0.95 |
| val | 150 | 71 | 79 | 15.71 | 32.76 | 27.82 | 4.84 |
| test | 170 | 71 | 99 | 2.82 | 0.42 | 0.55 | 4.45 |

All qualifying UNDER observations (not staged, same condition universe):
| Split | N | ROI% | Win rate | Games |
|---|---:|---:|---:|---:|
| train | 911 | 28.76 | 0.694 | 162 |
| val | 394 | 38.41 | 0.746 | 64 |
| test | 371 | 19.98 | 0.647 | 58 |

**Read:** Confirmation helps only if confirmed entries beat the same candidate universe on out-of-sample splits with enough samples.

## Q5. Genuine pattern vs random variance / progress proxy

- Test AUC: full 0.722 vs progress-only 0.713 vs bucket baseline 0.690 (full-progress gap +0.009).
- Test precision: full 0.775 vs progress-only 0.742 (gap +0.033).
- Test FPR: full 0.452 vs progress-only 0.671.
- Pattern overlap top-50 train/test: 34.

Precision@recall=0.7 on test: full 0.785 (FPR 0.395) vs progress-LR 0.792 (FPR 0.383) vs bucket 0.764 (FPR 0.554).

## Verdict

- NO STRONG EDGE: full model AUC is close to progress-only baseline; most signal is likely progress/timing, not a repeatable graph pattern.
- HIGH FPR: false-positive rate is too high for entry confirmation without strict extra filters.
- CONFIRMATION NOT SHOWN TO HELP: confirmed ROI 0.42% vs unconfirmed 4.45% on test.
- NOT PRODUCTION-READY. No integration. No promotion.

## Caveats
- Research only. No production, collector, executor, or betting-machine changes.
- Betual final_total used as trusted outcome label; not FT-verified against srv store (0 overlap).
- Locked test is 96 games, one recent period, BETUAL_NBA, MatchTotal only.
- Observations are correlated within games; per-game metrics are more meaningful than per-observation precision.
- No post-92% observations used. Features are time-causal within the observation record.
- The lifecycle simulation is a heuristic research simulation, not a validated strategy.
