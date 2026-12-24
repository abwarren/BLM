# Second-Half Peak V1 — Statistical Knowledge Layer Report (2026-12-24)

## Scope and data

- Source pool: 88,021 games in `/srv/blm/data/live/blm_metrics_clean.db`.
- Eligible games used here: **76,351** (after halftime and second-half data checks).
- Model validation uses a chronological split, not random mixing. See `SECOND_HALF_PEAK_V1_RESULTS.md`.
- These are descriptive historical statistics. They are not causal findings.
- Limitation: `total_points` is cumulative, so second-half peak equals final total in 99.94% of eligible games.

## 1. Historical second-half peak distributions

| Target | n | Mean | Std | Min | p25 | p50 | p75 | p90 | p95 | p99 | Max |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Second-half peak | 76,351 | 184.03 | 35.67 | 54.0 | 158.0 | 179.0 | 209.0 | 235.0 | 247.0 | 267.0 | 311.0 |
| Peak increment (peak - halftime) | 76,351 | 90.79 | 20.56 | 0.0 | 77.0 | 90.0 | 104.0 | 118.0 | 125.0 | 137.0 | 218.0 |

**Peak period distribution**

| Peak period | n | Share |
|---|---|---|
| Q4 | 74,758 | 97.9% |
| Q3 | 1,593 | 2.1% |

**Peak distribution by game classification**

| Class | n | Peak mean | Peak median | Peak std | Inc mean | Inc median | Peak progress mean | Q3 peak share |
|---|---|---|---|---|---|---|---|---|
| BETUAL_NBA | 73,857 | 183.02 | 177.00 | 35.64 | 90.26 | 89.00 | 95.34 | 2.1% |
| CYBER_2K26 | 2,494 | 213.91 | 213.00 | 20.40 | 106.62 | 107.00 | 98.08 | 1.3% |

**Peak histogram**

| Peak bin | n | Share |
|---|---|---|
| 0-<120 | 1,442 | 1.9% |
| 120-<140 | 4,918 | 6.4% |
| 140-<160 | 13,831 | 18.1% |
| 160-<180 | 18,661 | 24.4% |
| 180-<200 | 13,524 | 17.7% |
| 200-<220 | 9,559 | 12.5% |
| 220-<260 | 12,861 | 16.8% |
| >=260 | 1,555 | 2.0% |

**Increment histogram**

| Increment bin | n | Share |
|---|---|---|
| 0-<60 | 3,628 | 4.8% |
| 60-<80 | 18,546 | 24.3% |
| 80-<90 | 15,983 | 20.9% |
| 90-<100 | 13,609 | 17.8% |
| 100-<110 | 10,270 | 13.5% |
| 110-<130 | 12,111 | 15.9% |
| >=130 | 2,204 | 2.9% |


## 2. Conditional averages based on halftime total

Groups are `halftime_total` ranges. `Q3 peak` is the share of games whose highest second-half total happened in Q3. `Inc >= 80` is the share of games with an increment of at least 80 points.

| Halftime total | n | Share | Peak mean | Peak median | Peak std | Inc mean | Inc median | Inc std | Peak progress mean | Q3 peak | Inc >= 80 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 0-<60 | 2,454 | 3.2% | 138.39 | 137.00 | 24.45 | 87.03 | 85.00 | 26.21 | 90.42 | 6.8% | 58.4% |
| 60-<80 | 16,566 | 21.7% | 149.75 | 150.00 | 17.38 | 77.73 | 78.00 | 16.40 | 93.94 | 3.4% | 44.5% |
| 80-<90 | 16,226 | 21.3% | 166.26 | 167.00 | 15.74 | 81.69 | 82.00 | 15.25 | 95.24 | 2.3% | 58.2% |
| 90-<100 | 14,285 | 18.7% | 182.12 | 182.00 | 16.67 | 87.89 | 88.00 | 16.05 | 95.86 | 1.8% | 74.1% |
| 100-<110 | 10,404 | 13.6% | 202.20 | 203.00 | 17.41 | 97.93 | 98.00 | 16.65 | 96.42 | 1.2% | 89.4% |
| 110-<120 | 8,029 | 10.5% | 221.57 | 222.00 | 15.64 | 107.31 | 108.00 | 14.98 | 96.78 | 0.9% | 96.8% |
| 120-<140 | 7,620 | 10.0% | 241.85 | 242.00 | 15.91 | 114.82 | 116.00 | 14.12 | 96.95 | 0.6% | 98.7% |
| >=140 | 767 | 1.0% | 268.10 | 269.00 | 17.99 | 122.96 | 125.00 | 17.36 | 96.79 | 1.0% | 98.6% |


## 3. Q1/Q2 scoring patterns associated with second-half peaks

Q1/Q2 points are available for games with period labels for both quarters. Pairwise complete correlations are shown. `Q2-Q1 = q2_points - q1_points`.

| Feature | n | Pearson vs peak | Pearson vs increment | Spearman vs peak | Spearman vs increment |
|---|---|---|---|---|---|
| q1_points | 66,581 | 0.799 | 0.579 | 0.801 | 0.604 |
| q2_points | 66,341 | 0.713 | 0.436 | 0.734 | 0.501 |
| q1_q2_change | 66,341 | -0.078 | -0.144 | -0.074 | -0.121 |
| first_half_rate | 76,351 | 0.863 | 0.548 | 0.863 | 0.587 |
| recent_momentum | 44,758 | 0.153 | 0.079 | 0.189 | 0.097 |
| imbalance | 76,351 | 0.063 | 0.038 | 0.051 | 0.032 |
| volatility | 74,929 | 0.154 | 0.120 | 0.143 | 0.102 |
| market_total_at_halftime | 73,126 | 0.923 | 0.718 | 0.917 | 0.738 |
| halftime_total | 76,351 | 0.880 | 0.565 | 0.885 | 0.612 |

**Q2 vs Q1 scoring comparison**

| Group | n | Share | Halftime mean | Peak mean | Increment mean |
|---|---|---|---|---|---|
| Q2 > Q1 (positive change) | 20,189 | 30.4% | 92.85 | 180.97 | 88.13 |
| Q2 = Q1 | 2,162 | 3.3% | 93.81 | 183.55 | 89.74 |
| Q1 > Q2 (negative change) | 43,990 | 66.3% | 94.05 | 186.30 | 92.25 |

**Peak statistics by Q2-Q1 change**

| Q2-Q1 range | n | Share | Halftime mean | Peak mean | Increment mean |
|---|---|---|---|---|---|
| <=-11 | 19,505 | 29.4% | 93.61 | 187.60 | 93.99 |
| -10 to -6 | 12,063 | 18.2% | 94.43 | 185.51 | 91.08 |
| -5 to -1 | 12,422 | 18.7% | 94.37 | 185.04 | 90.67 |
| 0 to 4 | 9,754 | 14.7% | 93.39 | 182.81 | 89.41 |
| >=5 | 12,597 | 19.0% | 92.59 | 180.00 | 87.41 |

**High vs low second-half groups**

| Group | n | Peak | Increment | Halftime | Q1 | Q2 | Q2-Q1 | First-half rate | Momentum | Imbalance | Volatility | Market line | Peak progress |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Low peak (bottom 20%) | 15,835 | 139.09 | 67.07 | 72.02 | 37.80 | 34.49 | -3.33 | 3.60 | 3.57 | 7.25 | 1.65 | 154.37 | 90.77 |
| High peak (top 20%) | 15,327 | 238.08 | 117.59 | 120.49 | 63.33 | 57.33 | -6.02 | 5.96 | 4.29 | 8.30 | 2.21 | 235.90 | 97.35 |
| Low increment (bottom 20%) | 16,461 | 144.16 | 64.16 | 80.00 | 41.09 | 38.82 | -2.27 | 4.00 | 3.79 | 7.44 | 1.73 | 161.76 | 90.76 |
| High increment (top 20%) | 16,066 | 232.06 | 119.47 | 112.59 | 60.01 | 53.55 | -6.73 | 5.56 | 4.17 | 8.15 | 2.18 | 227.42 | 97.23 |


## 4. Comparable-game retrieval through the knowledge layer and RAG

Comparable games are retrieved by time-aware Python/SQL from prior games only. A game is eligible only when `last_seen_at < first_seen_at` of the query game. The query game is excluded. The candidate pool is the most recent 500 eligible games. Distance uses halftime total, first-half rate, recent momentum, imbalance, volatility, and the halftime market total. RAG retrieves methodology and explanation text only. RAG does not compute averages or predictions.

**Demo query game:** `31824531` (chronological test game with complete halftime features, near the median halftime total).

Query halftime state:

| Game | First seen | Halftime | Q1 | Q2 | Market line | Volatility | Imbalance |
|---|---|---|---|---|---|---|---|
| 31824531 | 2026-12-07T11:29:03.970594Z | 91.0 | 46.0 | 45.0 | 167.5 | 1.39 | 9.0 |

Eligible prior games: **65,598**. Top 10 comparables:

| Game | Last seen | Distance | Halftime | Q1 | Q2 | Market line | Peak | Increment | Peak period | Peak progress |
|---|---|---|---|---|---|---|---|---|---|---|
| 31821670 | 2026-12-07T06:44:49.073610Z | 0.4762 | 85.0 | 51.0 | 34.0 | 168.5 | 156.0 | 71.0 | Q4 | 97.50 |
| 31822503 | 2026-12-07T08:21:56.093983Z | 0.4799 | 83.0 | 49.0 | 34.0 | 170.5 | 152.0 | 69.0 | Q4 | 97.50 |
| 31821669 | 2026-12-07T06:44:49.025373Z | 0.5817 | 86.0 | 36.0 | 50.0 | 168.5 | 179.0 | 93.0 | Q4 | 97.50 |
| 31822853 | 2026-12-07T08:58:04.439128Z | 0.7271 | 85.0 | 36.0 | 49.0 | 155.5 | 148.0 | 63.0 | Q4 | 97.50 |
| 31822481 | 2026-12-07T08:18:05.120662Z | 0.7339 | 94.0 | 48.0 | 46.0 | 180.5 | 190.0 | 96.0 | Q4 | 97.50 |
| 31823316 | 2026-12-07T10:18:14.379192Z | 0.9314 | 95.0 | 44.0 | 51.0 | 180.5 | 189.0 | 94.0 | Q4 | 97.50 |
| 31822501 | 2026-12-07T08:21:56.066685Z | 1.0905 | 75.0 | 39.0 | 36.0 | 161.5 | 145.0 | 70.0 | Q4 | 97.50 |
| 31821478 | 2026-12-07T06:29:42.268573Z | 1.4102 | 81.0 | 46.0 | 35.0 | 161.5 | 166.0 | 85.0 | Q4 | 97.50 |
| 31821474 | 2026-12-07T06:29:46.851852Z | 1.4524 | 94.0 | 51.0 | 43.0 | 183.5 | 197.0 | 103.0 | Q4 | 95.00 |
| 31821472 | 2026-12-07T06:29:42.178287Z | 1.7957 | 97.0 | 48.0 | 49.0 | 182.5 | 169.0 | 72.0 | Q4 | 97.50 |

Comparable summary: {"n": 10, "mean_increment": 81.6, "median_increment": 78.5, "mean_peak": 169.1, "mean_peak_progress": 97.25}

**RAG methodology passages retrieved (default: methodology only):**

| Document | Kind | Chunk | Text |
|---|---|---|---|
| SECOND_HALF_PEAK_V2_KNOWLEDGE_LAYER.md | methodology | 4 | ## 3. Statistical Knowledge Layer (`ml/second_half_peak/knowledge.py`) - Uses only reference games that ended before the query game started:   `last_seen_at < first_seen_at`. - Run |
| SECOND_HALF_PEAK_V1_DATA_READINESS.md | methodology | 12 | Historical second-half peak distributions, conditional averages by halftime total, and Q1/Q2 scoring patterns are computed by reproducible SQL/Python from the eligible dataset. Com |


## 5. Predictive model using halftime-available information

Features used by the V1 model: 20 causal first-half features: `halftime_total`, `q1_points`, `q2_points`, `q1_q2_change`, `first_half_peak`, `first_half_peak_progress`, `first_half_rate`, `recent_momentum`, `recent_rate_3min`, `home_total`, `away_total`, `imbalance`, `volatility`, `market_total_at_halftime`, `market_diff`, `opening_total_proxy`, `opening_diff`, `total_game_minutes`, `n_first_half_obs`, `is_cyber`.

Models: historical mean baseline, linear regression, random forest, LightGBM, XGBoost. No second-half or final data enters the features.

| Target | Model | n | MAE | RMSE | Bias | Within 10 | 80% coverage | 90% coverage | Band accuracy |
|---|---|---|---|---|---|---|---|---|---|
| second_half_peak | baseline_mean | 11,454 | 14.54 | 18.56 | -0.54 | 0.426 | 0.842 | 0.930 | 0.483 |
| second_half_peak | linear | 11,454 | 8.31 | 11.36 | 1.18 | 0.689 | 0.837 | 0.931 | 0.689 |
| second_half_peak | random_forest | 11,454 | 8.25 | 11.16 | -0.25 | 0.692 | 0.844 | 0.938 | 0.685 |
| second_half_peak | lightgbm | 11,454 | 8.04 | 10.95 | 0.03 | 0.703 | 0.843 | 0.938 | 0.695 |
| second_half_peak | xgboost | 11,454 | 8.13 | 11.06 | -0.19 | 0.697 | 0.841 | 0.934 | 0.690 |
| second_half_peak_increment | baseline_mean | 11,454 | 14.54 | 18.56 | -0.54 | 0.426 | 0.842 | 0.930 | 0.199 |
| second_half_peak_increment | linear | 11,454 | 8.31 | 11.36 | 1.18 | 0.689 | 0.837 | 0.931 | 0.515 |
| second_half_peak_increment | random_forest | 11,454 | 8.22 | 11.12 | -0.30 | 0.690 | 0.839 | 0.937 | 0.508 |
| second_half_peak_increment | lightgbm | 11,454 | 8.01 | 10.93 | -0.04 | 0.706 | 0.846 | 0.936 | 0.510 |
| second_half_peak_increment | xgboost | 11,454 | 8.10 | 11.03 | -0.21 | 0.699 | 0.843 | 0.936 | 0.507 |


## 6. Chronological out-of-sample validation

Chronological split by `first_seen_at`: train / validation / test = 53445 / 11452 / 11454. Test set was not used for fitting.

Key test results (LightGBM, n = 11,454):

- Peak MAE 8.04 vs historical mean baseline 14.54 (44.7% lower).
- Peak within 10 points: 0.703; peak-band accuracy: 0.695 vs baseline 0.483.
- Increment MAE 8.01; increment-band accuracy: 0.510 vs baseline 0.199.
- 80% interval coverage 0.843; 90% interval coverage 0.938 (close to nominal).
- Subgroup caveat: Q3 peak games (64 in test) have MAE 62.57. No overtime peak samples.
- Stable V2 knowledge features gave no material gain (peak MAE 8.06, increment MAE 7.99).
- Research only. Not deployed and not promoted to production.

## 7. Reproduce

- `python -m ml.second_half_peak.stats_knowledge`
- `python -m ml.second_half_peak.rag --build`
- Comparable retrieval: `python -m ml.second_half_peak.knowledge --retrieve-game-id <game_id> --k 10`
- Model evaluation: `python -m ml.second_half_peak.run_eval --data <dataset.csv> --out <dir>`
