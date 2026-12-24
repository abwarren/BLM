# Peak Market-Line Target Definition and Data Readiness (Best UNDER V3)

Date: 2026-12-24
Repository: `/home/ubuntu/blm` (EC2, branch `research/best-under-opportunity-v3`)
Database: `/srv/blm/data/live/blm_metrics_clean.db` (read-only)
Eligible game pool: 76,351 games (`ml/second_half_peak/runs/dataset_all.csv`, Second-Half Peak V1 eligibility)
Artefacts: `/srv/blm/data/research/best_under_v3/game_coverage_v1.parquet`,
`/srv/blm/data/research/best_under_v3/checkpoints_v1.parquet`,
`docs/analysis/BEST_UNDER_V3/data_audit_v1.json`
Code: `ml/best_under_v3/market_line_targets.py`, `ml/best_under_v3/data_audit.py`
Tests: `tests/best_under_v3/test_market_line_targets.py` (11 passed)

Scope: research only. No production model, threshold, collector or database was changed.
No model was trained for this report.

---

## 1. Why the old peak definition is replaced

Second-Half Peak V1 used `total_points` (cumulative game score) after halftime.
That value rises with the score and equals the final total in 99.94% of games.
It is a cumulative scoring peak, not a market-line peak. It is kept only as a
reference target (`cumulative_score_peak`), never as the primary label.

The V3 primary target is the **future peak live market total line**: the
highest `live_total_line` the bookmaker actually shows after the decision time T.

## 2. Target definitions (exact)

Source series for a game: all rows of `clean_observations` with
`status = 'VALID'`, `terminal = 0`, `progress_pct` not null and
`live_total_line` not null. Rows are ordered by `(captured_at, id)` and exact
duplicates are removed. `live_total_line` is the observed market total line.

For a decision row at index `i` (time T), future rows are all rows with
`j > i` (captured strictly after T, until game end). Future rows are used only
to make labels. They are never features.

| Target | Definition |
|---|---|
| A. cumulative_score_peak | `max(total_points)` over the game. Reference only. |
| B. scoring_velocity_peak(w) | `max` of `(total_points[b] - total_points[a]) / (elapsed[b] - elapsed[a])` over rolling elapsed-time windows of w minutes (w = 1, 2, 3, 5 where data allows). |
| C. scoring_acceleration_peak(w) | `max((v[b] - v[a]) / (elapsed[b] - elapsed[a]))` between adjacent rolling-window velocities. |
| D. future_peak_line(T) | `max(live_total_line[j] for all j > i)`. Ties keep the earliest row. **Primary peak target.** |
| E. future_min_line(T) | `min(live_total_line[j] for all j > i)`. Ties keep the earliest row. |
| F. line_retracement(T) | `future_peak_line - min(live_total_line after the peak row)`. NaN if the peak is the last row. |
| G. peak_timing(T) | `progress_pct(peak row) - progress_pct(T)`; and `captured_at(peak) - captured_at(T)` in seconds. |

Decision checkpoints: the first VALID line row in each game-progress band:
40–50, 50–60, 60–70, 70–80, 80–90, 90–95 percent.

Label reliability rule (preregistered): a checkpoint gets a label only when
at least 3 future line rows exist after T. This prevents noisy maxima from a
single late observation.

Supporting outputs used later for the UNDER engine: `current_line`,
`under_price`, `over_price`, `score_minus_line`, `line_minus_opening`,
`opening_line`, `n_prior_line_rows`. All are known at T.

## 3. Question 1 — How many of the 76,351 games have sufficient market-line data?

**Answer: 63,832 of 76,351 games (83.6%) meet the full sufficiency rule.
75,714 games (99.17%) have at least one valid live market-line row.**

Sufficiency rule (all seven must hold):
at least 1 line row; at least 8 line rows; earliest line row at or before 50%
progress; latest line row at or after 85% progress; at least 4 distinct 10%
progress bands covered; at least 2 distinct line values (market moved); at
least 3 labelled checkpoints.

| Criterion | Games passing | Share |
|---|---:|---:|
| At least 1 valid line row | 75,714 | 99.17% |
| At least 8 valid line rows | 74,191 | 97.17% |
| Earliest line at ≤ 50% progress | 73,283 | 95.98% |
| Latest line at ≥ 85% progress | 70,500 | 92.34% |
| ≥ 4 progress bands covered | 73,799 | 96.66% |
| ≥ 2 distinct line values | 73,329 | 96.04% |
| ≥ 3 labelled checkpoints | 68,077 | 89.16% |
| **All criteria (sufficient)** | **63,832** | **83.60%** |

By classification: BETUAL_NBA 61,563 / 73,857 (83.35%); CYBER_2K26 2,269 / 2,494 (90.98%).

Market-line volume per game: valid line rows mean 98.4, median 53, p10 13,
p90 224. Distinct lines per game mean 14.3, median 14. Raw event-log rows
(`clean_market_observations`) mean 121.1, median 80.

Data-quality audit (over all 76,351 games, 7,514,614 valid line rows):
- Exact duplicate rows: 0 games.
- Same timestamp with conflicting line values: 0 games.
- Non-monotonic capture order: 0 games.
- Rows with both OVER and UNDER prices: 7,512,937 / 7,514,614 = 99.98%.

Are these historical market lines genuine?
A 500-game random sample (47,881 VALID line rows) was checked against
`clean_market_observations`. Every row's `live_total_line` equals a raw
`line_value` at its own `market_captured_at` (47,881 / 47,881 = 100%).
No line is manufactured from scores. Multiple raw sources exist
(`event_view` 3.45M rows, `ws` 6.25M rows) and can quote different lines at
the same instant; the observation row stores the line of its own source.

Settlement data (needed later for UNDER outcome):
`clean_games.final_total` exists for only 152 games (0.2%). The last observed
`total_points` exists for 100% of games, at progress p10 = 90.0 and median
97.5. Final-total labels must therefore come from the last observed score
until final scores are backfilled; this limitation is recorded.

## 4. Question 2 — Can we construct reliable future peak-line labels at multiple live observation points?

**Answer: Yes, for most games and all six bands.** 368,914 checkpoint labels
were built across 74,342 games; 68,077 games have at least 3 labelled bands.
Every band has 45,000+ labels.

Per-band label summary (future rows strictly after T, ≥ 3 future rows):

| Band | Labels | Games | Share line rises to future peak | Peak − current mean / std / median | Min − current mean | Timing progress median | Retracement median / mean |
|---|---:|---:|---:|---|---:|---:|---|
| 40–50 | 67,669 | 67,669 | 86.5% | +6.89 / 6.07 / +6.0 | −7.10 | 22.5 pts | 10.0 / 9.82 |
| 50–60 | 67,800 | 67,800 | 84.6% | +6.18 / 5.63 / +5.0 | −6.43 | 17.5 pts | 8.0 / 8.78 |
| 60–70 | 67,302 | 67,302 | 81.4% | +5.21 / 5.05 / +5.0 | −5.60 | 12.5 pts | 7.0 / 7.42 |
| 70–80 | 64,502 | 64,502 | 77.9% | +4.32 / 4.54 / +4.0 | −4.72 | 7.5 pts | 6.0 / 6.01 |
| 80–90 | 56,191 | 56,191 | 73.1% | +3.18 / 3.75 / +3.0 | −3.42 | 5.0 pts | 4.0 / 4.08 |
| 90–95 | 45,450 | 45,450 | 55.5% | +1.41 / 2.69 / +1.0 | −1.78 | 1.25 pts | 1.0 / 1.66 |

Interpretation:
- The market line usually rises after T. The later the decision, the smaller
  the expected rise and the more often the peak already passed.
- The future minimum line is usually below the current line, because the line
  often falls later. Peak-to-trough retracement is large (median 10 points at
  40–50%, 6 at 70–80%). Both are needed to judge waiting against entering now.
- Labels are right-censored at the last observation. 92.3% of games have line
  data at ≥ 85% progress and 86.4% at ≥ 90%; the 90–95 band has the fewest
  labels (59.5% of games). Late-band labels are the least certain.

## 5. Question 3 — Can we train and validate a model that predicts the future peak line before it occurs?

**Answer: The evidence says training is feasible, and the design can be
validated out-of-sample. Predictive skill itself is not yet proven, because
no model was trained for this report.**

Feasibility evidence (descriptive, no model fit):
- Chronological game-level split (70 / 15 / 15 by game order):
  53,445 train games / 11,453 valid / 11,453 test.
  Checkpoint rows: 264,355 train / 53,800 valid / 50,759 test.
  All rows of one game stay in one partition.
- The target varies widely against the naive "peak = current line" baseline
  (mean absolute error of that baseline):

  | Band | Naive peak MAE | Naive min MAE | Target std (peak − current) |
  |---|---:|---:|---:|
  | 40–50 | 7.21 | 7.10 | 6.07 |
  | 50–60 | 6.52 | 6.43 | 5.63 |
  | 60–70 | 5.59 | 5.60 | 5.05 |
  | 70–80 | 4.73 | 4.72 | 4.54 |
  | 80–90 | 3.54 | 3.42 | 3.75 |
  | 90–95 | 1.79 | 1.78 | 2.69 |

- Causal features at T already rank the target monotonically (Spearman):
  `current_progress` vs peak−current = −0.349;
  `score_minus_line` (= current score − current line) vs peak−current = −0.343;
  `current_progress` vs peak timing = −0.498;
  `score_minus_line` vs peak timing = −0.461;
  `current_line` vs future peak line = 0.986 (strong level anchor).

  So the level of the future peak is mostly anchored by the current line, and
  the remaining move is linked to progress and score-vs-line. This gives a
  testable baseline ladder: current line only, then current line + progress,
  then all causal features.
- No future row, final score, or post-T line enters any feature. Target
  construction uses only rows with index > i.

What still has to be done before claiming success:
1. Train gradient-boosting and quantile baselines on the 264k-row train split.
2. Evaluate peak-line MAE / RMSE / band accuracy and timing error on the
   11,453-game valid split, then the held-out test split.
3. Repeat with separate model heads for future minimum line, timing and
   final-total distribution.
4. Only then build the UNDER probability and expected-value engine.

Per instruction, no model training was run in this phase.

## 6. Limitations

- `final_total` is present for only 152 games; settlement must use the last
  observed score until backfilled.
- Labels are right-censored at the last observation; 13.6% of games lack line
  data at ≥ 90% progress.
- 16.4% of games fail the strict market-data sufficiency rule and are
  excluded from training.
- `live_total_line` can switch source (`event_view` vs `ws`); the audit found
  no conflicting same-timestamp rows inside `clean_observations`, but source
  is not a model feature yet.
- `peak_timing_seconds` can be large when capture gaps are large (median
  timing uses progress points to stay comparable across games).
- These are observational associations, not causal effects.

## 7. Reproduce

```
cd /home/ubuntu/blm
.venv/bin/python -m pytest tests/best_under_v3/test_market_line_targets.py -q
.venv/bin/python -m ml.best_under_v3.data_audit \
  --eligible ml/second_half_peak/runs/dataset_all.csv \
  --db /srv/blm/data/live/blm_metrics_clean.db \
  --out-dir /srv/blm/data/research/best_under_v3 \
  --summary docs/analysis/BEST_UNDER_V3/data_audit_v1.json
```

## 8. Next phase

Phase 4 (RAG audit and re-engineering), then Phase 5–7 (features and baseline
models) after approval to spend EC2 compute.
