# Peak & Running-Minimum Research — v2 (UNREVIEWED — NOT APPROVED)

- Generated: 2026-12-18T07:06:23.842019+00:00
- Git base SHA: `ea429530397ef23071a54a8c0d2528b0d44ae847`
- Label version: `peak-runmin-v2` (v1 preserved separately)
- Model version: `peak-runmin-logreg-v2`
- QA state: **AWAITING_QA** (independent DeepSeek review unavailable)
- Production status: research only — NOT promoted, NOT wired into decision logic

## H0 — Data inventory
- clean_games: 87872
- games with final_total: 162
- classifications: {'BETUAL_NBA': 84397, 'CYBER_2K26': 3475}
- deterministic sample: 3774 games (limit=4000, seed=42)
- examples (decision checkpoints): 28176

## H3 — Versioned label definitions (v2)
- Target series: market total line (`live_total_line`), not score, not projected total (same as v1).
- Inherited from v1 (unchanged): `peak_done`/`runmin_done` (binary, no future row strictly extends the running extremum; ties count as done); `peak_band`/`runmin_band` (progress decile 0..9 of the game-wide extremum).
- NEW `game_peak_value` / `game_min_value`: game-wide max/min `live_total_line` (absolute level).
- NEW `game_peak_value_band` / `game_min_value_band`: decile band of the game-wide extremum level, edges from the training split only.
- NEW `future_peak_value` / `future_min_value`: max/min `live_total_line` from the decision row to end of game (inclusive).
- NEW `future_peak_value_band` / `future_min_value_band`: decile band of the forward extremum level, edges from the training split only.
- NEW `future_peak_delta` / `future_min_delta`: signed movement from the decision line to the forward extremum (>=0 for peak, <=0 for min).
- NEW `future_peak_delta_band` / `future_runmin_delta_band`: 5-class movement-magnitude band using PLAN-005-style edges [0,2.5,5,10,20,+inf] on the absolute movement.
- Magnitude regression targets: `future_peak_delta` and `future_min_delta` (signed).
- Uncertainty: residual quantiles from the training split; test interval coverage reported.
- Decision checkpoints: first valid row at/after progress decile 10..90. Features use only rows up to that row.
- Terminal rows excluded; rows with NULL `live_total_line` excluded.

## Value-band edges (from training split, deciles)
- `game_peak_value`: [160.5, 169.5, 175.5, 183.5, 190.5, 199.5, 215.5, 230.5, 244.5]
- `game_min_value`: [144.5, 153.5, 160.5, 167.5, 174.5, 183.5, 196.5, 210.5, 225.5]
- `future_peak_value`: [156.5, 166.5, 173.5, 180.5, 188.5, 197.5, 211.5, 228.5, 242.5]
- `future_min_value`: [146.5, 155.5, 162.5, 170.5, 177.5, 186.5, 199.5, 214.5, 230.5]

## H6 — Chronological game-level split
- games: train=2641, val=566, test=567
- rows: {'train': 19177, 'val': 4362, 'test': 4637}

## H2/H5 — Results

### `game_peak_value_band` (10-class)

| set / model | n | acc | within-1 band | macro F1 | log loss |
|---|---:|---:|---:|---:|---:|
| train (model) | 19177 | 0.552 | 0.9318 | 0.4806 | 1.2493 |
| test (model) | 4637 | 0.532 | 0.95 | 0.4457 | 1.256 |
| test baseline majority | 4637 | 0.1229 | 0.3282 | 0.0219 | 24.2345 |
| test baseline progress-only | 4637 | 0.121 | 0.325 | 0.0316 | 2.3043 |

Per-competition (test):

| competition | n | acc | within-1 | macro F1 | log loss |
|---|---:|---:|---:|---:|---:|
| BETUAL_NBA | 4527 | 0.5352 | 0.949 | 0.4453 | 1.257 |
| CYBER_2K26 | 110 | 0.4 | 0.9909 | 0.3012 | 1.2173 |

### `game_min_value_band` (10-class)

| set / model | n | acc | within-1 band | macro F1 | log loss |
|---|---:|---:|---:|---:|---:|
| train (model) | 19177 | 0.5448 | 0.9329 | 0.5208 | 1.2513 |
| test (model) | 4637 | 0.5243 | 0.9388 | 0.4935 | 1.258 |
| test baseline majority | 4637 | 0.108 | 0.1889 | 0.0195 | 24.6457 |
| test baseline progress-only | 4637 | 0.0869 | 0.2678 | 0.0397 | 2.3027 |

Per-competition (test):

| competition | n | acc | within-1 | macro F1 | log loss |
|---|---:|---:|---:|---:|---:|
| BETUAL_NBA | 4527 | 0.5251 | 0.9404 | 0.4912 | 1.2546 |
| CYBER_2K26 | 110 | 0.4909 | 0.8727 | 0.2983 | 1.3958 |

### `future_peak_value_band` (10-class)

| set / model | n | acc | within-1 band | macro F1 | log loss |
|---|---:|---:|---:|---:|---:|
| train (model) | 19177 | 0.5335 | 0.9227 | 0.5131 | 1.2632 |
| test (model) | 4637 | 0.5387 | 0.9336 | 0.5008 | 1.2564 |
| test baseline majority | 4637 | 0.1113 | 0.1803 | 0.02 | 24.5563 |
| test baseline progress-only | 4637 | 0.1264 | 0.2435 | 0.0584 | 2.298 |

Per-competition (test):

| competition | n | acc | within-1 | macro F1 | log loss |
|---|---:|---:|---:|---:|---:|
| BETUAL_NBA | 4527 | 0.5425 | 0.9344 | 0.5027 | 1.2557 |
| CYBER_2K26 | 110 | 0.3818 | 0.9 | 0.2461 | 1.2823 |

### `future_min_value_band` (10-class)

| set / model | n | acc | within-1 band | macro F1 | log loss |
|---|---:|---:|---:|---:|---:|
| train (model) | 19177 | 0.5336 | 0.9211 | 0.4876 | 1.2581 |
| test (model) | 4637 | 0.5197 | 0.9271 | 0.4653 | 1.2575 |
| test baseline majority | 4637 | 0.1225 | 0.3086 | 0.0218 | 24.2464 |
| test baseline progress-only | 4637 | 0.1225 | 0.2655 | 0.0541 | 2.2992 |

Per-competition (test):

| competition | n | acc | within-1 | macro F1 | log loss |
|---|---:|---:|---:|---:|---:|
| BETUAL_NBA | 4527 | 0.5229 | 0.9278 | 0.4696 | 1.2556 |
| CYBER_2K26 | 110 | 0.3909 | 0.9 | 0.2326 | 1.3342 |

### `future_peak_delta_band` (5-class)

| set / model | n | acc | within-1 band | macro F1 | log loss |
|---|---:|---:|---:|---:|---:|
| train (model) | 19177 | 0.4139 | 0.6823 | 0.2407 | 1.321 |
| test (model) | 4637 | 0.4309 | 0.6828 | 0.2488 | 1.2981 |
| test baseline majority | 4637 | 0.4156 | 0.559 | 0.1174 | 16.1484 |
| test baseline progress-only | 4637 | 0.4283 | 0.6685 | 0.2454 | 1.3027 |

Per-competition (test):

| competition | n | acc | within-1 | macro F1 | log loss |
|---|---:|---:|---:|---:|---:|
| BETUAL_NBA | 4527 | 0.4336 | 0.681 | 0.2487 | 1.2941 |
| CYBER_2K26 | 110 | 0.3182 | 0.7545 | 0.2186 | 1.4661 |

### `future_runmin_delta_band` (5-class)

| set / model | n | acc | within-1 band | macro F1 | log loss |
|---|---:|---:|---:|---:|---:|
| train (model) | 19177 | 0.4173 | 0.6838 | 0.2329 | 1.3076 |
| test (model) | 4637 | 0.4276 | 0.6862 | 0.2408 | 1.2908 |
| test baseline majority | 4637 | 0.4003 | 0.5443 | 0.1143 | 16.5715 |
| test baseline progress-only | 4637 | 0.4253 | 0.6795 | 0.2354 | 1.2997 |

Per-competition (test):

| competition | n | acc | within-1 | macro F1 | log loss |
|---|---:|---:|---:|---:|---:|
| BETUAL_NBA | 4527 | 0.4296 | 0.6852 | 0.2406 | 1.2858 |
| CYBER_2K26 | 110 | 0.3455 | 0.7273 | 0.2312 | 1.4972 |

### `future_peak_delta` (regression)

| set | n | MAE | RMSE | bias | corr |
|---|---:|---:|---:|---:|---:|
| train | 19177 | 4.0291 | 5.3413 | -0.0 | 0.4412 |
| test | 4637 | 4.0482 | 5.1943 | 0.9046 | 0.4289 |

- Test residual quantiles (train fit): {'q10': -5.845, 'q90': 7.199, 'q05': -7.148, 'q95': 10.434}
- Test 80% interval coverage: 0.7887
- Test 90% interval coverage: 0.8896

### `future_min_delta` (regression)

| set | n | MAE | RMSE | bias | corr |
|---|---:|---:|---:|---:|---:|
| train | 19177 | 3.8413 | 5.2332 | 0.0 | 0.4295 |
| test | 4637 | 3.8647 | 5.0616 | -0.5457 | 0.4233 |

- Test residual quantiles (train fit): {'q10': -6.736, 'q90': 5.566, 'q05': -9.787, 'q95': 6.863}
- Test 80% interval coverage: 0.7861
- Test 90% interval coverage: 0.8814

## Entry research (price-aware, historical)

- Eligible rows (both prices present): 4637
- Feasible @<=30s: 4637 (1.0)
- Feasible @<=60s: 4637 (1.0)

### OVER candidates (top 20% by predicted magnitude)

- candidates: 927; price-implied break-even: 0.5422
- stats: {'n': 927, 'mean_favourable_movement': 8.443, 'mean_adverse_movement': 7.982, 'frac_favourable_ge_5': 0.647, 'frac_favourable_gt_adverse': 0.493, 'settlement_n': 182, 'settlement_win_rate': 0.467, 'mean_over_price': 1.86, 'mean_under_price': 1.901}
- non-candidates: {'n': 927, 'mean_peak_movement': 6.718, 'mean_min_movement': 6.784}

### UNDER candidates (top 20% by predicted magnitude)

- candidates: 927; price-implied break-even: 0.5413
- stats: {'n': 927, 'mean_favourable_movement': 8.147, 'mean_adverse_movement': 8.225, 'frac_favourable_ge_5': 0.65, 'frac_favourable_gt_adverse': 0.482, 'settlement_n': 179, 'settlement_win_rate': 0.525, 'mean_over_price': 1.901, 'mean_under_price': 1.863}
- non-candidates: {'n': 927, 'mean_peak_movement': 6.723, 'mean_min_movement': 6.941}

- NO BET rows: 2783

## Interpretation and limitations
- v1 labels/timing models are preserved separately (`peak-runmin-v1`); this v2 adds numerical value/magnitude targets.
- Bounded deterministic sample (limit=12000, seed 42); full-population rerun required.
- Settlement coverage is sparse (`final_total`/`final_settled_total` populated for very few games); settlement metrics are reported only on the overlapping subset and must not be overstated.
- Band models and regression are research-only; no EV/profitability claim without calibrated probabilities and reliable prices.
- No independent QA (DeepSeek unavailable) -> AWAITING_QA.
- Not wired into decision logic and not promoted.
