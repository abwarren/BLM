# BLM Strategy V2 — Controlled Out-of-Sample Experiment Spec

**Execution mode:** LOCAL ONLY. **Research status:** READ-ONLY / NON-PRODUCTION.
**EC2:** PROHIBITED. **Model training:** PROHIBITED. **Production changes:** PROHIBITED.

## 1. Objective

Determine whether a more selective BLM UNDER strategy can outperform the
existing 70% progress baseline using independently verified outcomes.
Improve actual betting profitability, not prediction accuracy. Build Strategy V2
as a research challenger. Do not replace, modify or promote the existing strategy.

The 90% profitable-decision target remains an unvalidated research objective.

## 2. Verified starting position

- Strict OOS pipeline exists: `blm_v4/anticipatory_opportunity/oos_profitability_experiment.py` (commit `195c80a`).
- Test split: 5,863 candidates, 2,831 accepted, 0 independently verified raw finals.
  Test split is not scorable for profitability today.
- 90 strict raw-OK-agree settled games (86 CYBER, 4 BETUAL), all in train split.
  +3.63% ROI is in-sample only; not used to change live rules.
- Raw DB torn; 65,600 of ~71,969 readable; 14 GB free, 80 GB needed. No repair.
- Clean DB has no foul/free-throw/overtime fields. Game-condition checks use only
  available fields: period, clock, progress, scores, pace, projection, market.

## 3. Frozen configs

Configs are in `analysis/strategy_v2_frozen_configs.json`. They are frozen before
execution; no rules change after outcomes are seen.

- Baseline: Existing UNDER 70% (progress >= 70, no extra filters).
- A: progress >= 75.
- B: progress >= 80.
- C: progress >= 85.
- D: progress >= 70 plus pace_difference <= 0, market_fair_difference <= -5,
  market age <= 300s, market status LIVE.
- E: progress >= 75 plus D filters plus under price <= 2.00.

Thresholds for D were set from domain reasoning and train-verified-game
distributions (pace_difference and market_fair_difference are negative for
under-favourable games), documented here before test execution. No test data
was used to set them.

## 4. Data eligibility and outcome integrity

- Primary (scorable): independently verified raw final outcome (raw OK + total agrees),
  post-training-cutoff. Only this population supports ROI/win-rate conclusions.
- Secondary (unverified): candidate/accepted opportunities without verified outcome.
  Used for volume, acceptance rate, rejection reasons, market availability.
  Never used to claim verified ROI.

## 5. Opportunity ledger

Every candidate opportunity (accepted and rejected) is recorded with: game ID,
provider, first seen, progress, period, clock, score, entry line, under/over price,
stake, market age, market status, projection, market-fair difference (not OE
confidence), decision, reason, strategy version, closing line, CLV, settlement
source, settlement status, final total, outcome, profit.

Ledger is append-only. OE confidence is not stored; market_fair_difference is
never relabelled as OE confidence.

## 6. Execution

Run Baseline and A-D as frozen configs on the same eligible game population
(test split). E runs only after A-D are recorded. All use identical settlement
rules, stake, and entry-time-only information. Game-level resampling for CIs
(multiple checkpoints per game are not independent).

## 7. Success gate

Promotion requires all:
- Positive out-of-sample ROI on verified outcomes only.
- At least 200 verified settled accepted opportunities.
- 95% bootstrap ROI CI width <= 10 percentage points.
- Positive average CLV.
- Provider robustness (>= 50 verified accepted per provider where available).
- Segment robustness (no single line/price/progress segment drives result).
- Leakage audit passes (no future obs, no closing price in entry, no settlement
  fields in features, no test outcomes in thresholds, no train/test overlap, no
  checkpoint inflation).

If sample/CI requirements are not met: classify as INSUFFICIENT EVIDENCE.

## 8. Current stop condition

Test split has 0 independently verified raw finals. Therefore:
- Complete frozen config audit.
- Verify pipeline records accepted/rejected.
- Validate ledger and reporting outputs.
- Produce secondary unverified report.
- Do not calculate or claim test-set profitability.
- Stop profitability evaluation.

Status: PIPELINE READY — TEST SPLIT NOT SCORABLE.
Blocker: INDEPENDENT RAW OUTCOME RECOVERY AND VERIFICATION REQUIRED.

## 9. Restrictions

Research and local inspection only. Prohibited: EC2/SSH/AWS, production DB writes,
raw repair/salvage, collector changes/restarts, executor/betting changes, live
strategy changes, model training/promotion, threshold changes, test-split changes,
overwriting prior predictions/outcomes, modifying other agents' work.

## 10. Deliverables

1. This spec.
2. `analysis/strategy_v2_frozen_configs.json`.
3. `analysis/strategy_v2_experiment_results.json`.
4. `analysis/strategy_v2_opportunity_ledger.csv`.
5. `analysis/strategy_v2_verified_results.json`.
6. `analysis/strategy_v2_unverified_results.json`.
7. `docs/analysis/BLM_STRATEGY_V2_OUT_OF_SAMPLE_REPORT.md`.
8. Automated tests (config freeze, temporal leakage, settlement eligibility,
   ledger immutability, metric calculations).

Update `STATUS.md` with milestone, commit hash, local verification status.
"""