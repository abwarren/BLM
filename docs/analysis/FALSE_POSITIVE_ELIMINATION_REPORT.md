# BLM — FALSE-POSITIVE ELIMINATION REPORT (2026-12-30)

Research only. No production change. No DB writes. No strategy change.
Evidence label: **LOCAL VERIFIED** for data reads; **EXPLORATORY** for all
filter/threshold results.

## 0. Bottom line

- The only independently verified settlement population is **90 games**
  (86 CYBER_2K26, 4 BETUAL_NBA). 88 have a usable entry line + outcome;
  the analysis dataset below has **89 rows** (86 CYBER, 3 BETUAL).
- **All 89 are in-sample (train split). The chronological test split has
  0 verified settlements.** Therefore chronological out-of-sample
  profitability is **NOT EVALUABLE**. No filter is recommended or promoted.
- Headline in-sample (89 games): 49 wins / 40 losses, win rate 55.1%
  (95% CI 44.7–65.0%), flat-stake ROI **+3.63%** (95% CI −16.0% to +23.2%).
  The confidence interval straddles zero. This is not a demonstrated edge.
- No existing C-series strategy has independently verified settlements:
  C1/C3/C5/R2 are NOT EVALUABLE on the clean DB; C2 rejects more candidates
  than baseline but has 0 verified outcomes. See prior audits.

## 1. Population and source

Dataset: `analysis/false_positive_elimination_dataset_2026-12-30.csv`
Result: `analysis/false_positive_elimination_2026-12-30.json`
Script: `blm_v4/anticipatory_opportunity/false_positive_elimination.py`
(read-only, `mode=ro&immutable=1` on `blm_metrics_clean.db`).

Entry-time metrics were reconstructed from:
- `clean_observations` (progress, line, under/over price, pace_difference,
  market_fair_difference, required/actual pace, projected/fair total, minutes)
- `clean_projections` (recent_pace_3m/5m, pace_acceleration,
  required_to_actual_ratio, projection_vs_live_line)
- `deviation_residuals` (z_score, market_trajectory_residual, benchmark_std)
  — only available for 60 of 89 games
- `clean_market_observations` (previous-line move)

Settlements come from `analysis/settlement_reconciliation_156_2026-12-29.json`
(strict `verified_raw_ok_agree` only).

| Slice | n | wins | losses | win rate |
|---|---|---|---|---|
| All strict verified | 89 | 49 | 40 | 55.1% |
| CYBER_2K26 | 86 | 48 | 38 | 55.8% |
| BETUAL_NBA | 3 | 1 | 2 | 33.3% |
| train split | 89 | 49 | 40 | 55.1% |
| test split | 0 | — | — | — |

## 2. False-positive classification (40 losses)

Categories are not mutually exclusive. Counts are descriptive only.

| Code | Category | Losses | Definition used |
|---|---|---|---|
| FP1 | Pace trap | 23 | required pace > actual pace yet game went over |
| FP2 | Market trap | 39 | fair_total below entry line (market already repriced down) |
| FP3 | Volatility trap | 1 | benchmark std > 20 |
| FP4 | Timing trap | 36 | entry progress < 75 |
| FP5 | Baseline trap | 2 | z_score > 1.0 |
| FP6 | Data-quality trap | 0 | missing price and z both absent |

Observation: FP2 and FP4 dominate. At entry the market fair total already
sat below the live line in 39 of 40 losses, and most losses were taken at
progress < 75. This is consistent with the earlier finding that UNDER
alerts can be systematically early and priced.

## 3. Winning vs losing cohort comparison

Means at entry for the 49 wins vs 40 losses (95% CI from `mean_ci` in JSON).
Key differences (win − loss):

| Metric | Win mean | Loss mean | Diff |
|---|---|---|---|
| z_score | 1.024 | 0.134 | +0.890 |
| market_trajectory_residual | 8.412 | 3.519 | +4.893 |
| projection_vs_live_line | −7.271 | −4.970 | −2.301 |
| projected_final_total | 163.83 | 167.94 | −4.11 |
| price_discrepancy | −55.67 | −51.06 | −4.61 |
| required_to_actual_ratio | 1.062 | 1.131 | −0.069 |
| entry_progress | 70.90 | 71.31 | −0.42 |
| under_price | 1.882 | 1.890 | −0.008 |
| pace_difference | −0.584 | −0.392 | −0.191 |

Interpretation: winners had a lower projected/fair final total relative to
the entry line (more UNDER value), a lower required-to-actual pace ratio,
and a higher (positive) z-score and market-trajectory residual. The
differences are small and the CIs are wide. None is statistically strong
at n=89.

## 4. Threshold sensitivity analysis

A one-sided scan was run over 13 metrics × thresholds × direction:
**89 tests**. Bonferroni alpha for 0.05 is **0.00056**. With n=89 no
result survives that correction, and no threshold is promoted.

Top in-sample slices by ROI (all exploratory, small n):

| Metric | Filter | n | win rate | ROI | 95% ROI CI |
|---|---|---|---|---|---|
| pace_acceleration | ≤ −3.0 | 17 | 0.71 | +33.5% | −8.9% to +75.9% |
| under_price | ≥ 2.00 | 14 | 0.64 | +29.9% | −22.8% to +82.5% |
| z_score | ≥ 0.0 | 30 | 0.67 | +24.4% | −7.7% to +56.6% |
| recent_pace_3m | ≤ 2.0 | 11 | 0.64 | +22.4% | −35.2% to +79.9% |
| recent_pace_3m | ≤ 3.0 | 22 | 0.64 | +21.4% | −18.0% to +60.7% |

Every one of these intervals crosses zero. The scan is also exposed to
multiple-testing inflation: with 89 tests the best-looking slice is
expected to look good by chance.

## 5. Interaction analysis

24 two-condition interactions with n ≥ 6. Result:
`analysis/false_positive_interactions_2026-12-30.json`.

Best in-sample interactions (exploratory, n very small):

| Interaction | n | win rate | ROI |
|---|---|---|---|
| under_price ≥ 2.0 AND recent_pace_3m ≤ 3.0 | 6 | 0.83 | +68.3% |
| pace_acceleration ≥ 1.0 AND z_score ≥ 0.0 | 8 | 0.88 | +60.6% |
| z_score ≥ 0.0 AND under_price ≥ 2.0 | 6 | 0.67 | +34.7% |
| pace_acceleration ≥ 1.0 AND pace_difference ≤ 0.0 | 17 | 0.71 | +31.0% |
| z_score ≥ 0.0 AND pace_difference ≤ 0.0 | 28 | 0.68 | +26.5% |

With n=6–28 these are not evidence of an edge. They are hypotheses for
future independent testing only.

## 6. Precision vs coverage curves

Selected curves (win rate = precision against fixed outcome; coverage =
share of the 89-game population kept).

pace_acceleration (≤ threshold):
| threshold | coverage | win rate | ROI |
|---|---|---|---|
| ≤ 1.0 | 0.61 | 0.52 | −2.1% |
| ≤ 0.0 | 0.52 | 0.57 | +6.3% |
| ≤ −1.0 | 0.40 | 0.56 | +4.8% |
| ≤ −3.0 | 0.19 | 0.71 | +33.5% |

z_score (≥ threshold):
| threshold | coverage | win rate | ROI |
|---|---|---|---|
| ≥ −1.0 | 0.63 | 0.55 | +4.4% |
| ≥ −0.5 | 0.53 | 0.60 | +11.9% |
| ≥ 0.0 | 0.34 | 0.67 | +24.4% |
| ≥ 0.5 | 0.16 | 0.64 | +19.9% |

under_price (≥ threshold):
| threshold | coverage | win rate | ROI |
|---|---|---|---|
| ≥ 1.7 | 1.00 | 0.55 | +3.6% |
| ≥ 1.8 | 0.88 | 0.53 | +0.5% |
| ≥ 1.9 | 0.53 | 0.51 | +0.3% |
| ≥ 2.0 | 0.16 | 0.64 | +29.9% |

Pattern: raising precision shrinks coverage sharply (to 16–34%), and the
curves are jagged due to small n. No curve shows a stable, monotone
precision gain large enough to recommend a filter.

## 7. Opportunity rejection analysis

Scanned filters reject 34–84% of the population to chase small in-sample
ROI gains, while the 95% ROI intervals stay wide and cross zero. Applying
any of the top filters would:
- drop coverage to 16–34%,
- rely on 6–30 games,
- and be unvalidated out-of-sample.

Rejecting opportunities purely to raise headline precision is not
supported by this data.

## 8. Chronological out-of-sample profitability

| Split | Verified settlements |
|---|---|
| train | 89 |
| val | 0 (strict) |
| test | 0 |

**Verdict: NOT EVALUABLE.** The test split has 0 independently verified
settlements, so no chronological out-of-sample profitability test is
possible. No filter can be labelled validly profitable.

## 9. Recommended filters

**None recommended for promotion.**

Evidence-supported observations only, for future validation:
1. Entry-time market fair total below the live line (FP2) is the most
   common loss condition. Re-test on independent data whether
   `price_discrepancy` below a threshold helps.
2. Earlier timing (progress < 75) dominates losses (FP4). Test whether a
   later minimum progress improves precision without destroying coverage.
3. Positive z-score and lower `required_to_actual_ratio` appear more often
   in wins. Re-test with a larger independent sample.

All three must be validated on independently verified out-of-sample
settlements before any production use.

## 10. Data limits and caveats

- Verified out-of-sample sample size: **0**.
- In-sample sample size: **89**; confidence intervals wide and cross zero.
- z-score / market-trajectory residual coverage: 60/89 at entry.
- Losses include 2 no-entry-price games excluded from the 89-row dataset.
- C-series strategies independently: not evaluable with verified outcomes.
- No threshold, filter, or strategy was changed or promoted.

## Files
- `analysis/false_positive_elimination_dataset_2026-12-30.csv`
- `analysis/false_positive_elimination_2026-12-30.json`
- `analysis/false_positive_interactions_2026-12-30.json`
- `blm_v4/anticipatory_opportunity/false_positive_elimination.py`
