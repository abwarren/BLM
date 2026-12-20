# BLM Peak Distribution and Cross-League Research Standard

**Status:** Research standard — implementation and empirical conclusions pending.
**Scope:** Virtual basketball live-total trajectories, peak timing, peak-to-final differences, league-specific behaviour, cross-league transfer, and candidate UNDER entry research.
**Authority:** Subordinate to `AGENTS.md`, `STATUS.md`, `DECISIONS.md`, the data-integrity standard, and the existing milestone/QA rules. This document does not approve a model or betting strategy.

## 1. Research objective

Determine, from complete and point-in-time historical evidence, whether the maximum observed in-game live total is systematically above the actual final combined score; quantify the size and timing of that difference; identify pre-peak signals; and test whether those signals support executable UNDER entries.

The operator's reported observation that the final score is below the maximum live total in more than 95% of games is a **hypothesis to verify**, not an established repository result. Do not repeat it as a measured fact until independently reproduced with exact denominators and uncertainty.

## 2. Canonical definitions

For game (g), let (L_{g,i}) be the valid bookmaker live total at observation (i), ordered by event timestamp, and let (F_g) be the actual final combined score.

- **Observed peak line:** (P_g = \max_i L_{g,i}).
- **Peak timestamp:** earliest timestamp at which (P_g) is observed (also retain all tied timestamps).
- **Peak progress:** elapsed game progress at the peak, calculated from the authoritative game clock/period mapping.
- **Peak-to-final difference:** (D_g = P_g - F_g).
- **Peak-to-final percentage difference:** (D\%_g = 100(P_g-F_g)/P_g), only when (P_g>0).
- **Below-peak indicator:** (B_g=1) when (F_g<P_g); equality and above-peak outcomes must be separately counted.

Use the actual final combined score, not the pre-game closing total, not the last live bookmaker line, and not cumulative points unless a separate research question explicitly defines those as targets.

The observed maximum is the maximum among captured snapshots, not necessarily the true continuous-time maximum. Record observation cadence, gaps, stale quotes, market identity, provider, timestamps and coverage. Flag games where missing observations make peak measurement unreliable.

## 3. Data integrity and eligibility

Before calculating results:

1. Identify the authoritative game ID, league/competition, developer/provider, event start/end, market type, live-total observations and final score.
2. Deduplicate observations deterministically; preserve raw source records.
3. Reject or quarantine impossible timestamps, wrong markets, invalid totals, stale observations and unresolved game identities under documented rules.
4. Keep missing/partial games visible in coverage reports; never silently drop them.
5. Define eligibility rules before inspecting outcomes and apply them to every league.
6. Report raw games, unique games, eligible games, excluded/quarantined games, games with adequate live-line coverage, and games with verified final scores.
7. Do not treat settled-game counts as backtested-game counts.

## 4. Required descriptive analysis

For all eligible games and separately for each league/developer:

- Distribution of (D_g) and (D\%_g): count, mean, median, standard deviation, quantiles, tails and confidence intervals.
- Share with (F_g<P_g), (F_g=P_g), and (F_g>P_g), with numerator and denominator.
- Peak timing distribution across fixed elapsed-progress bands (0–10%, ..., 90–100%).
- Peak magnitude and peak-to-final difference by peak-timing band.
- Results by season/time period, game format, provider/developer and relevant market conditions where reliably available.
- Snapshot cadence, missingness, stale-line rate and uncertainty caused by sparse observations.

Do not report only averages. Show distributions and tails; identify small samples and wide uncertainty.

## 5. League-first, cross-league-second analysis

### 5.1 Independent league profiles

Build a separate descriptive profile for every league/provider with sufficient data. Keep league identity and developer identity distinct where they are not one-to-one. Quantify within-league variability and temporal stability.

### 5.2 Similarity testing

Compare league distributions and trajectory features using appropriate statistical methods, effect sizes and uncertainty intervals. Correct for multiple comparisons where many leagues/features are tested. Distinguish visual similarity from statistically supported similarity.

### 5.3 Transfer testing

Test three alternatives:
- league-specific model;
- pooled cross-league model;
- hierarchical/partial-pooling model with league/provider effects.

Use chronological, game-level walk-forward splits. Keep all observations from a game in one split. Evaluate transfer on leagues and time periods not used for fitting or feature selection. Cross-league information is retained only if it improves prospective/out-of-sample performance over the relevant league-specific baseline.

Never transfer an edge to a league merely because charts look similar. Unknown or unsupported league mappings must abstain or use a separately validated fallback.

## 6. Peak forecasting and causal features

The prediction task is prospective: at each decision timestamp, use only information available by that timestamp.

Evaluate:
- peak timing/progress forecast;
- peak-line magnitude forecast;
- probability that the peak has already occurred;
- forecast peak-to-final difference and final-score distribution;
- warning lead time before the eventual peak.

Features must not include future snapshots, final score, eventual peak, post-entry line movement, retrospective labels or identifiers that leak outcomes. Label definitions and decision checkpoints must be versioned. Use chronological walk-forward evaluation and untouched holdouts.

Report exact peak-band accuracy, adjacent-band tolerance accuracy, timing error in game-clock units/progress points, peak magnitude error, calibration, coverage and abstention rate. Compare against simple progress-only and league-specific baselines.

## 7. UNDER entry evaluation is a separate task

A high frequency of final scores below the maximum observed live line does **not** by itself establish that an UNDER bet at the peak, or before it, is profitable.

For each candidate entry policy, simulate only executable decision-time information:
- actual available UNDER line and odds at the proposed entry timestamp;
- exact timestamp and game state;
- settlement against the actual final combined score and the market's settlement rules;
- realistic quote availability, latency, limits, voids and missing-price handling.

Test entry at the predicted peak and predefined lead windows (for example one, two and three observation rounds before it), without selecting the best window on the final test set. Report win rate, loss rate, push/void rate, average odds, expected return, drawdown and uncertainty. Keep forecast accuracy separate from betting returns.

No betting execution, stake changes, or production signal activation is authorised by this research standard.

## 8. Edge Registry

Record each candidate edge with:
- stable edge ID and version;
- league/provider scope and eligibility conditions;
- point-in-time feature definition and entry rule;
- dataset snapshot, code/model SHA and evaluation periods;
- sample counts and exclusions;
- historical, validation, untouched-test and prospective shadow results;
- confidence intervals and calibration;
- UNDER price/odds and net return metrics where applicable;
- known failure conditions and limitations;
- status: `RESEARCH`, `ELITE`, `REJECTED`, `SUSPENDED`.

An edge becomes `ELITE` only after independent QA of a frozen artifact and evidence package, adequate sample size/power, robust out-of-sample performance, and prospective shadow validation. Thresholds must be specified before final evaluation, not chosen after seeing results. Monitor drift and suspend an edge when evidence deteriorates.

## 9. Anti-bias and reproducibility rules

- Include every game meeting preregistered eligibility criteria.
- Publish positive, negative and inconclusive results.
- Preserve failed experiments and previous model versions.
- Never tune repeatedly against the final holdout.
- Never select leagues, bands, time windows or thresholds because they produce a preferred result.
- Report all denominators, missingness, exclusions and uncertainty.
- Keep exploratory discovery separate from confirmatory validation.
- A result that contradicts the hypothesis must be reported without changing the labels to rescue it.

## 10. Required deliverables and acceptance criteria

The implementing agent must:
1. Audit existing schemas, scripts, model artifacts and the v1/v2 peak-runmin reports before coding.
2. Reconcile the existing label definitions with this standard; document any incompatibility rather than silently relabelling prior results.
3. Produce a reproducible dataset/coverage audit and versioned labels.
4. Produce per-league profiles and cross-league comparison results.
5. Benchmark league-specific, pooled and hierarchical models.
6. Produce chronological walk-forward reports with leakage checks and baselines.
7. Produce a separate entry-policy evaluation; do not infer profitability from peak-to-final frequency.
8. Add targeted tests for definitions, ties, missing snapshots, stale observations, market identity, time ordering, leakage and league isolation.
9. Update `STATUS.md`, `docs/BLM_MILESTONE_REGISTER.md` and a dated report under `docs/agent-reports/`.
10. Submit exact commit SHAs and reproducible commands/results for independent DeepSeek QA. Keep the milestone `AWAITING_QA` until QA returns a verdict.

**No model promotion, live betting execution or production deployment is authorised by this document.**

## 11. Governing principle

**Learn each league independently first. Compare leagues second. Combine information only when controlled out-of-sample evidence proves that sharing improves prediction. Let the complete eligible dataset determine the conclusion; never let the desired conclusion determine the dataset.**
