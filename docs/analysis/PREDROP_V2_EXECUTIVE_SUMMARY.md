# BLM Pre-Drop Pattern Recognition, Variance Attribution and Opportunity Lifecycle V2 — Executive Summary

**Mode:** research only. No production integration, no collector/executor/betting-machine changes, no automatic model promotion, no live betting.
**Date:** 2026-12-25/26 (EC2 worktree `/home/ubuntu/blm-opp-research`).

---

## 1. What was audited and why V1 used only 476 games

- V1 pre-drop and lifecycle code, scripts, metrics and reports were inspected. V1 scripts were in `/tmp` only; V1 model weights were not persisted.
- V1 joined collector `market_observations` (MatchTotal with line + over/under odds) to `betual_game_ends` final totals by exact `source_game_id`. At V1 build time only 476 games matched both.
- The broader `/srv/blm/data/live/blm_metrics_clean.db` has **88,021 games**, **9,700,757 market observations** and market lines/odds for **85,959 games** over Sep–Dec. However, `clean_games.final_total` is populated for only **162 games (19 BETUAL_NBA)**.
- V2 therefore derived `final_total = max(total_points)` over VALID observations for ended games. On the 19 BETUAL_NBA reference games this matched official `clean_games.final_total` **19/19 exactly**.
- The collector DB is live and growing: at the audit snapshot it had **1,034** MatchTotal line+odds games and **954** matched to Betual final totals (still 0 overlap with the verified result store).

## 2. V2 research dataset

- **79,437 ended BETUAL_NBA games**, **6,303,886 actionable observations** (progress <= 92, VALID, explicit line + over/under price + total_points).
- Chronological game-level split (first actionable observation): **47,662 train / 15,887 val / 15,888 locked test** games.
  - Train: 2026-09-05 to 2026-11-12
  - Val: 2026-11-12 to 2026-12-01
  - Test: 2026-12-01 to 2026-12-18
- Excluded: 126,855 REPLAY rows, 2,010,525 MISSING_CLOCK rows, 4,829 terminal rows. Duplicate actionable (game, timestamp, line) groups: **0**.
- Targets kept separate: market-total drop of >= 2, 3, 4, 5 points at any later actionable observation in the same game. Primary target = **>= 3 points**.
- Drop base rates (train / val / test): 2pt 0.766/0.783/0.671; **3pt 0.682/0.695/0.582**; 4pt 0.600/0.611/0.501; 5pt 0.518/0.526/0.427.

## 3. Pre-drop pattern recognition — findings

### 3.1 Models vs baselines (primary target drop >= 3, locked test)

| Model | Test AUC | Test PR-AUC | Test Brier | Notes |
|---|---:|---:|---:|---|
| Overall base rate (train 0.682) | n/a | n/a | 0.2454 | constant baseline |
| Progress-only logistic | 0.7135 | 0.7291 | 0.2130 | progress-aware baseline |
| Time-and-score logistic | 0.7085 | 0.7267 | 0.2176 | progress + elapsed + points |
| Market-direction logistic | 0.5738 | 0.6389 | 0.2422 | line deltas / downs |
| Pace logistic | 0.6482 | 0.6928 | 0.2274 | pace + projection gap |
| V1 21-feature LightGBM (retrained on V2 train) | 0.7352 | 0.7585 | 0.2002 | V1 weights not persisted |
| **V2 pattern LightGBM (68 features)** | **0.7615** | **0.7878** | **0.1914** | calibrated isotonic on val, ECE 0.030 |

- V2 beats progress-only in ranking (AUC +0.048) and within every progress band: 0–25% 0.627 vs 0.523; 25–50% 0.655 vs 0.529; 50–75% 0.683 vs 0.570; 75–92% 0.771 vs 0.729.
- At test threshold 0.5: precision 0.715, recall 0.833, FPR 0.461. At the val-selected recall-0.7 threshold (0.709): precision 0.806, recall 0.452, FPR 0.151. Recall drops from 0.70 on val to 0.45 on test because of period drift.
- **Ablation (`PREDROP_V2_ABLATION.json`):** removing the mined sequence-pattern features changes test AUC from 0.7616 to 0.7613 (**~0.0003**); removing cadence features changes it to 0.7587; removing both gives 0.7586. The V2 lift over V1 (0.7615 vs 0.7352) comes mainly from additional continuous market/pace features, not from the discrete mined sequences.

### 3.2 Sequence pattern catalogue

- 709 three-observation state patterns with train support >= 500.
- 291 had FDR-significant precision above the progress-bucket expectation on train, but **359 had negative lift vs progress** (the patterns often just reflect game progress).
- On unseen val/test: 662 patterns still occurred (support >= 30 on test); only **32 of 709** repeated with positive progress-adjusted lift on train, val and test (support >= 30).
- Example repeatable patterns have modest support (e.g., 37–144 test occurrences) and test lift +0.08 to +0.14 over progress expectation. They do not form a broad, high-support rule set.
- **Read:** recognisable sequences exist, but most in-sample precision is progress or small-sample noise. Discrete pattern features add almost nothing to the model.

### 3.3 Warning quality (primary target, locked test)

- Per-signal lead (first future observation where line <= signal line − 3): **median 2.63 min** (p25 1.32, p75 5.74); 81.6% of detected signals had >= 1 min lead. For 5-point drops: median 4.96 min.
- Event-level “any earlier signal in the game” lead is 12.34 min median, but this is inflated because signals fire early in many games; per-signal lead is the realistic warning estimate.
- Only **43.5%** of signals had positive modeled EV at entry; median EV −0.076. About 49% had line at least 2 points above fair.
- The residual model for P(UNDER win) based on fair total was poorly calibrated on test: Brier 0.2996 vs base UNDER win rate 0.5114.

### 3.4 Numerical prediction

- `fair_total` equals `projected_final_total` in 99.97% of rows.
- Test residual (`final_total − fair_total`): mean **+8.07**, MAE **22.26**, RMSE **38.99** (train mean +7.34, MAE 20.10, RMSE 27.23).
- Conditional residual std on test: 0–25% progress 46.45; 25–50% 36.96; 50–75% 34.55; 75–92% 31.92; low volatility 36.03, mid 36.50, high 37.90. Uncertainty is clearly conditional, not one global sigma.

## 4. Variance and error attribution — findings

- Test drop-prediction calibration errors: 17 of 18 segment tests were BH-FDR significant, but 94% were same-direction positive gaps (mean +0.023, range −0.020 to +0.046). This is a uniform level shift consistent with **period drift** (drop3 base rate 0.682 train -> 0.582 test), not a segment-specific structural model error.
- Segment gaps persist across the two test halves (bucket correlation 0.69; volatility 0.72), because the drift covers the whole test period.
- Data/execution issues (category C): observation density fell from **88.2 obs/game (train)** to **26.1 (test)**; 24.9% of quotes older than 15 s, 3.67% older than 60 s; median quote age 5.89 s; 6.58% of gaps between observations > 60 s. REPLAY/MISSING_CLOCK/terminal rows were excluded before modelling.
- Market-vs-fair gap shifted sharply: median `line − fair` = train +7.5, val +9.5, **test −0.5**. Candidate-row median EV shifted from +0.42 on val to −0.21 on test. This is a major input-regime change, not a model-weight issue.
- **Conclusion:** no reproducible structural model error is established; most error is ordinary variance plus period/coverage drift. Outcome may be partly unpredictable. No automatic retraining is justified by these results.

## 5. Opportunity Lifecycle V2 — changes and replay validation

### 5.1 Changes
- Candidate now stores game ID, detection timestamp, market line, odds, progress, prediction, signals, model version and creation reason.
- Confirmation requires **all mandatory multi-signal rules**; no single signal confirms. Rules cover progress window, data freshness, predictive evidence, market price edge, EV, odds sanity, UNDER-supportive pace, no sharp up-line spike, volatility and prediction uncertainty.
- Added pre-submission revalidation, separate submission attempts vs bookmaker acceptance, ENTERED only on acceptance, settlement record on ENTERED, expiry sweep, duplicate-entry guard, and deterministic clock for replay.
- 13 lifecycle tests and 4 continuous-learning tests: **17/17 passed**.

### 5.2 Replay on unseen chronological test games (15,888 games)
- Candidate rule: first observation per game with progress 70–92, `p_drop3 >= 0.5`, `line >= fair`. Candidates: **5,562**.
- Confirmation thresholds selected on val only (13.9% candidate-row pass share on val).

| Strategy | Bets (games) | Win rate | ROI % | ROI 95% CI | Net units | Max DD units | Avg EV |
|---|---:|---:|---:|---|---:|---:|---:|
| Immediate entry | 5,562 (5,562) | 0.583 | **−5.56** | [−7.61, −3.42] | −309.28 | −321.51 | −0.122 |
| Candidate then confirm | 26 (26) | 0.654 | **+14.12** | [−20.54, +47.01] | +3.67 | −2.00 | +0.491 |
| No entry | 0 | n/a | 0.00 | n/a | 0.00 | 0.00 | n/a |

- Lifecycle states: 26 ENTERED, 5,471 REJECTED, 65 EXPIRED, 0 CANCELLED. Confirmation rate 0.47%.
- Average candidate-to-entry waiting time 0.40 min (median 0.25). Among 26 confirmed entries, 20 had a future >= 3 point drop; median candidate-to-drop warning 1.35 min.
- Confirmed entries had only **26** bets (< 30 minimum); the ROI CI includes zero. Immediate entry lost on average with a CI excluding zero on the negative side.
- Price effect at confirmation vs candidate line: mean +0.31, higher in 38.5% and lower in 11.5%.
- **Verdict:** candidate-then-confirm avoided most immediate-entry losses in this test, but the sample is far too small and the CI is too wide to claim an edge.

## 6. Continuous learning design

Implemented in research-only module `blm_v4/opportunity_research_v2/continuous_learning.py`:
1. Append-only prediction ledger storing game ID, direction, timestamp, model version, probability, line, odds and data flags. Duplicate keys are rejected; predictions are never overwritten.
2. Outcome receipt from the trusted outcome workflow; conflicting outcomes are rejected.
3. Error calculation and attribution: DATA_ERROR for flagged rows, GENUINE_MODEL_ERROR candidate for residuals beyond 3 historical std, otherwise VARIANCE.
4. Challenger gate on unseen chronological games; requires enough independent games and minimum AUC/Brier gain; **never auto-promotes** — manual approval is required.

## 7. Answers to the 8 acceptance questions

1. **Repeatable patterns before drops?** Partly. 709 patterns were mined; 291 were significant vs progress on train; only 32 repeated with positive progress-adjusted lift on val and test. No broad, high-support repeatable rule set was found.
2. **Do they outperform progress-aware baselines?** The V2 model beats progress-only in AUC (0.761 vs 0.713) and inside every progress band. However, the mined sequence features add ~0.0003 AUC; the lift comes from other market/pace features, not the sequences. The model does not separate cleanly at usable thresholds: at threshold 0.5, FPR is 0.461; at the val-selected threshold, test recall is only 0.452.
3. **How early?** Per-signal median lead ~2.6 min for 3-point drops (p25 1.3, p75 5.7); ~5.0 min for 5-point drops. Warning is short.
4. **False signals?** Common. FPR 46.1% at 0.5 threshold; FPR 15.1% at the high threshold but with 45.2% recall. Only 43.5% of signals had positive modeled EV at entry.
5. **Genuine pattern vs random variance?** Not demonstrated. Test calibration errors are mostly a uniform positive level shift driven by period/density drift; data/execution issues are present; discrete patterns add almost nothing in ablation.
6. **Does waiting for confirmation improve outcomes?** Not proven. Immediate entry ROI −5.56% (CI excludes 0 negatively); confirmed entry ROI +14.12% on only 26 bets with CI [−20.54%, +47.01%]. Insufficient sample.
7. **Profitable UNDER opportunity after realistic odds?** No validated evidence. Immediate entry is negative; confirmed entry is too small and uncertain. **NOT VALIDATED.**
8. **Reproducible on unseen chronological games?** The pipeline is reproducible from saved data and scripts, but results are unstable across periods (val-to-test base-rate, density and line-vs-fair shifts). Not validated out of sample.

## 8. Verified / experimental / unsupported / insufficient sample

- **Verified (audited, reproducible):** data counts, splits, 92% cutoff enforcement, zero duplicate actionable rows, 19/19 derived final-total reference match, V1 476-game provenance, no overlap with verified result store, 17/17 tests passing, exact trading arithmetic of replay.
- **Experimental:** V2 model ranking lift, per-band AUC lifts, 32 repeatable patterns, variance-drift diagnosis, lifecycle replay comparisons.
- **Unsupported hypotheses:** discrete pre-drop sequences provide meaningful edge over progress/pace/continuous features; confirmation proves profitable; moving average/drop models are production-ready.
- **Insufficient sample:** confirmed lifecycle entries (26), test period is 18 days in one NBA regime, derived outcome label for most games (not official `final_total`), 0 overlap of collector games with verified settlement store.

## 9. Limitations and recommendations

**Limitations**
- Outcome label for 79k games is derived from max observed total points, not official reconciled finals; 19 reference games matched exactly.
- Test period is one recent window with lower observation density and different market-vs-fair structure.
- Betting replay uses collector odds; no verified FT settlement overlap; pushes are rare; one candidate per game.
- The fair-total model is biased (+8 points on test) and its UNDER probability is poorly calibrated (Brier 0.30).
- Pattern mining uses 3-state tokens; longer/other representations were not explored.

**Recommendations**
1. Keep this work research-only. Do not wire the lifecycle or pattern model into production.
2. Fix data validity first: reconcile collector end totals through the existing verified outcome workflow; measure and monitor observation-density and quote-age drift; freeze input snapshots for every run.
3. Do not invest in discrete pre-drop sequences unless a new representation shows lift beyond continuous progress/pace/market features in ablation.
4. If confirmation is revisited, collect more unseen periods and require at least 30+ independent confirmed games with positive lower CI before any claim.
5. Adopt the continuous-learning ledger and manual challenger gate; never promote on training score alone.

## 10. Reproducibility

- Scripts: `blm_v4/opportunity_research_v2/dataset_v2.py`, `patterns_v2.py`, `ablation_v2.py`, `variance_v1.py`, `lifecycle_validation.py`, `audit_v2.py`, `score_val.py`, `continuous_learning.py`.
- Tests: `tests/test_opportunity_lifecycle_v2.py`, `tests/test_continuous_learning_v1.py`.
- Large data/artifacts: `/srv/blm/data/research/predrop_v2/` (`obs_v2.parquet`, `games_v2.parquet`, `val_scored_v2.parquet`, `test_scored_v2.parquet`, model/iso files, logs, `audit_counts.json`).
- Deliverables in `docs/analysis/`: `PREDROP_V2_AUDIT.md`, `PREDROP_V2_AUDIT.json`, `PREDROP_V2_METRICS.json`, `PREDROP_PATTERN_CATALOGUE_V2.csv`, `PREDROP_V2_ABLATION.json`, `VARIANCE_ATTRIBUTION_V1.md`, `VARIANCE_ATTRIBUTION_V1.json`, `OPPORTUNITY_LIFECYCLE_V2.md`, `LIFECYCLE_VALIDATION_V2.json`, and this summary.

**FINAL STATUS: NOT VALIDATED.** No production integration. No automatic promotion.
