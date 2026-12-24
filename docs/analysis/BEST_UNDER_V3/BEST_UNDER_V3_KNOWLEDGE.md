# Best UNDER Opportunity V3 — Knowledge Base

Status: research only, version v3, approval status research_only. No model is approved for production.

## 1. Primary objective

The objective of Best UNDER V3 is the BEST UNDER OPPORTUNITY: identify when and where to enter an UNDER bet on the live bookmaker total line for the highest expected value. The system predicts future movement of the live market total line. Predicting the final basketball total is only one supporting output. The commercial question is whether entering UNDER now is better than waiting for a later line.

## 2. Future peak market line (primary target)

The future peak market line for a live observation time T is:

future_peak_line(T) = max(live_total_line for observations strictly after T until game end).

It is the highest actual bookmaker live total line observed after the decision time T. The label uses only rows after T; future rows are never inputs to features. The series is built from clean_observations rows with status VALID, terminal 0, progress_pct not null and live_total_line not null, ordered by (captured_at, id) with exact duplicates removed.

The peak movement target is future_peak_rise = future_peak_line(T) - current_line(T). This is stored as peak_minus_current. It measures additional line movement beyond knowing the current line. A useful model must beat the naive baseline "future peak = current line" on MAE out of sample.

## 3. Future minimum market line

future_min_line(T) = min(live_total_line for observations strictly after T until game end). It is the lowest future live market total. Ties keep the earliest row. The minimum line helps judge how far the line can fall if BLM waits or if a later entry becomes available.

## 4. Retracement

line_retracement(T) = future_peak_line - minimum line after the peak row. It is the peak-to-trough drop after the future peak. If the future peak is the last observed row, retracement is undefined (NaN). Retracement is needed to estimate the risk that waiting gives back line value after the peak.

## 5. Peak timing

Peak timing is the time until the future peak line. It is defined in two ways: peak_timing_progress = progress_pct at the future peak row minus progress_pct at T (in progress points), and peak_timing_seconds = captured_at at the future peak row minus captured_at at T in seconds. Captured future timestamps are used only to build labels; they are never features. Median timing by band falls from 22.5 progress points at 40-50% to 1.25 at 90-95%.

## 6. Score peak vs market peak

Four separate targets are never merged into one field called peak:
- cumulative_score_peak: max(total_points) over the game. This is cumulative score and was the V1 Second-Half Peak target. It is NOT a market-line target and is kept only as a reference.
- scoring_velocity_peak: max points per minute over rolling 1, 2, 3 or 5 minute game-time windows.
- scoring_acceleration_peak: max increase in scoring velocity between adjacent rolling windows.
- future_peak_line: max observed live_total_line after T. This is the primary market-line peak target.
Also separate: future_min_line, line_retracement, peak_timing, final_total.

## 7. Why Second-Half Peak V1 failed

Second-Half Peak V1 used cumulative total_points after halftime. total_points is cumulative, so the second-half peak equals the final total in 99.94% of eligible games (76,351 games). V1 therefore was effectively a halftime final-total predictor, not a market-line peak predictor. It does not measure the bookmaker live total line. The V1 target definition is superseded in V3 and V1 answer text must not override V3 market-line definitions.

## 8. Historical market-line data available for training

Database clean_observations (read-only) holds 14,092,480 rows; clean_games holds 88,021 games; the eligible V1 pool has 76,351 games. Of those, 75,714 games (99.17%) have at least one valid live market line row, and 63,832 games (83.6%) meet the strict sufficiency rule. Valid line rows total 7,514,614. Median valid line rows per game is 53. Median raw market event rows (clean_market_observations) per game is 80. A 500-game provenance check found 47,881 of 47,881 valid line rows equal a raw clean_market_observations line at the same market_captured_at. No line is manufactured from scores. Data quality: 0 exact duplicate rows, 0 same-timestamp conflicts, 99.98% of line rows have both OVER and UNDER prices.

## 9. Decision checkpoints and game progress bands

Decision checkpoints are the first valid market-line row in each game-progress band: 40-50, 50-60, 60-70, 70-80, 80-90, 90-95 percent. A checkpoint receives a label only when at least 3 future line rows exist after T. Total labels: 368,914 across 74,342 games. The 70-80% band is a priority from earlier BLM research but no band is assumed optimal; each band is evaluated separately.

## 10. Two populations: broad and high-confidence

Broad dataset: all games with at least one labelled checkpoint, 74,342 games and 368,914 labels. Line movement is not required, so stable-line games are kept (2,170 games).
High-confidence dataset: the strict sufficiency rule, 63,832 games and 341,903 labels. Rule: at least 8 line rows, earliest row at or before 50% progress, latest row at or after 85% progress, at least 4 progress bands, at least 2 distinct line values, at least 3 labelled checkpoints.
Both populations must be trained and evaluated. Do not automatically exclude stable-line games.

## 11. Censoring of future peak labels

A future peak label is censored when market-line collection stops before the true peak. Censoring tiers: terminal_market_line (terminal observation with market line, 11,742 labels), terminal_observed_no_line (1,476 labels), late_line_covered (no terminal, last line row at or above 97.5% progress, 242,212 labels), possibly_censored (last line row below 97.5% progress, 113,484 labels, 30.76% of all labels). Possibly censored labels have lower observed peak rise (mean +5.71 vs +9.52 at 40-50). Every label keeps game_censor_tier, end_verified and peak_is_last_observed flags. Primary peak evaluation uses the end-covered subset of 255,430 labels; possibly censored labels are reported separately and never mixed silently.

## 12. Settlement verification and rules

Verified final scores: 147 games in the eligible training pool (156 in the whole database) with final_result_status FINAL and final_total. For all 156, the last observed total equals the final total. Games with a terminal observation: 2,347 in the eligible pool; 2,016 of them have a market line at the terminal row. Games with a Finished or ended snapshot: 1,062. All 76,351 eligible games have status ended and a last observed score. Max observed progress below 90% (incomplete): 10,415 games; below 80% (possibly abandoned): 3,261 games. Overtime games: 21, flagged separately.
Settlement rules: ROI is computed only on FINAL-verified games until a larger verified final-score source is backfilled. Model evaluation may use the last observed total with end_verified or end_covered flags and must not call it verified settlement. Games below 90% progress are excluded from settlement-sensitive evaluation. MatchTotal includes overtime by default but needs confirmation before ROI.

## 13. UNDER probability, odds and expected value

UNDER probability is the probability that the game final total settles below the available UNDER line. For decimal odds O and win probability p the expected value is EV = p * (O - 1) - (1 - p). Break-even probability is p_break_even = 1 / O. The engine must handle whole-point and half-point lines: a whole-point line pushes (stake returned, EV 0 contribution) when the final total equals the line; a half-point line never pushes. Decimal odds are the returned total including stake. Odds conversion and push settlement must use settlement-aware EV. The UNDER engine also considers the final-total distribution, prediction uncertainty, available UNDER and OVER prices, market line and execution assumptions. A higher future line is not automatically better if the price is worse.

## 14. When should BLM wait rather than enter now

BLM compares current entry expected value with the predicted future entry opportunity. The decision needs: current UNDER EV, predicted future EV, probability the line rises, probability the line falls, expected line improvement, risk of waiting, expected EV of waiting, and opportunity ranking. BLM waits only when the expected value of waiting is higher after accounting for price, win probability, risk that the line never reaches the predicted peak, and opportunity cost. A higher line with poor odds can be worse than a lower line with a better price. Enter recommendation is one of enter, wait, reject.

## 15. Causal feature definitions

Every feature has a precise definition, source, timestamp and causal availability rule. Scoring features: current cumulative score, quarter score, halftime score, second-half score, rolling scoring velocity, scoring acceleration, scoring volatility, scoring consistency. Market features: current live total line, opening total (earliest observed line in the game up to T), halftime total, historical live market lines up to T, UNDER and OVER prices, market-line movement, line movement velocity, market/score divergence, price changes. Temporal features: game progress, quarter, time remaining, time since last scoring event, observation intervals. Model intelligence features: historical predictions available at T, residuals available at T, prediction uncertainty, model disagreement, historical calibration.
Used in the v1 audit: current_line, current_progress, score_minus_line (current score minus current line), line_minus_opening, opening_line, n_prior_line_rows. All are known at T. Future rows after T, final scores and post-T lines are never features. This prevents future-data leakage.

## 16. Model architecture and approval gates

Candidate architectures: statistical baselines, LightGBM gradient boosting, existing TCN, quantile regression, probabilistic models, multi-task neural networks with separate heads for future peak line, future minimum line, peak timing, final-total distribution and UNDER probability. Use the smallest reliable architecture. Do not assume TCN is superior. No model is currently approved; approval_status is research_only. Production promotion requires explicit approval. Training must pass audits first (censoring, settlement, populations, target rise). Predict distributions (P10, P25, P50, P75, P90) and quantify uncertainty.

## 17. Training, validation and leakage rules

Use chronological game-level splits: all observations of one game stay in one partition. Chronological split for the checkpoint dataset: 53,445 train / 11,453 valid / 11,453 test games; 264,355 / 53,800 / 50,759 checkpoint labels. Prevent same-game contamination, future-data leakage, duplicate game contamination, target leakage and post-T market observations in features. Save experiment configuration and seeds. Use incremental and resumable training where practical. LightGBM baseline runs in 10-30 minutes on EC2 CPU; TCN comparison would take 1-3 hours.

## 18. Evaluation metrics

Peak market-line model: peak-line MAE, RMSE, peak-band accuracy, peak timing error. Minimum market-line model: minimum-line MAE, RMSE, minimum-band accuracy. Final-total model: MAE, RMSE, bias, quantile loss. UNDER decision engine: Brier score, log loss, probability calibration, expected ROI, actual ROI, win/loss/push, maximum drawdown, opportunity ranking, performance by game-progress band. Compare against existing BLM models and simple market baselines. High final-total accuracy alone is not sufficient; the system must identify better UNDER opportunities.

## 19. Known limitations

final_total is verified for only 147 eligible games. Labels are right-censored at the last observation and 30.8% of labels are possibly censored. 16.4% of games fail the strict market-data sufficiency rule. live_total_line can switch source between event_view and ws. peak_timing_seconds can be large when capture gaps are large. Observed associations are not causal effects. Historical results are descriptive until out-of-sample models are trained and validated. No betting ROI may be claimed without verified settlements.

## 20. RAG policy and obsolete definitions

The V3 knowledge base stores metadata for every chunk: research_version, target_type, model_version, doc_type, data_source and approval_status. Default retrieval returns current v3 chunks only. Superseded V1 chunks (cumulative score peak, Second-Half Peak V1) are excluded by default and retrievable only with allow_superseded=True, so obsolete score-based peak definitions cannot silently override the future peak market line definition. Retrieval is full-text BM25 over section-level chunks with query token OR semantics. RAG only explains; it does not compute numerical predictions.

## 21. LLM policy

Local LLM candidates are qwen2.5:0.5b (0.5B) and llama3.2:1b (1.2B). The LLM handles research interpretation, structured prediction explanations, RAG retrieval answers, prediction-error categorisation, diagnostics and historical summaries. It must not replace or silently change the numerical prediction engine. Use the smallest model that passes structured-output validity, grounding and latency needs. The LLM never changes numerical forecasts.

## 22. Continuous feedback and self-correction

Controlled loop: collect live observation, generate prediction, record prediction and timestamp, record market line and odds, observe outcome, compute prediction error, compute settled outcome, categorise error, store validated example, retrain on a controlled schedule, validate, compare with frozen benchmark, register version, require approval before production. No automatic deployment. The LLM cannot silently change numerical outputs. Validated labels must not contaminate training labels.
