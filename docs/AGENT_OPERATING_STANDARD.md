# BLM Agent Operating Standard

**Status:** Mandatory for every agent and every task. The root `AGENTS.md` is the entry point.

## 1. Data before assumptions
The BLM trajectory research objective is to forecast the timing and magnitude of actual in-game peaks and troughs from historical game trajectories. Final-score prediction may be supporting context, but it does not replace this objective.

Before modelling, define each source series: what it measures, units, sampling cadence, timestamps, game/league/season identity, provenance and whether the value was genuinely available at the prediction time. Define peak/trough labels and thresholds reproducibly and test sensitivity to those definitions.

## 2. Maximum eligible historical coverage
Backtest every eligible historical game available in the canonical datasets, subject to documented quality controls. Do not choose an arbitrary small sample. Build batch processing with checkpoints, resumability, idempotency and deduplication.

Publish a reconciled coverage ledger containing:
- source games available;
- unique games after deduplication;
- eligible games;
- games processed and successfully backtested;
- failed, skipped, incomplete and quarantined games, with reasons;
- games remaining and estimated processing completion, if processing is ongoing;
- counts by league, season and date range.

Do not confuse settled games, raw records, jobs persisted, software tests or games actually backtested. Reconcile counts between source databases, canonical datasets and backtest outputs. Explain every discrepancy.

## 3. Data quality is not optional
Validate identifiers, duplicates, timestamps/time zones, event ordering, period boundaries, score/trajectory continuity, missing values, impossible values, outliers and source consistency. Preserve raw source records and create versioned, reproducible cleaned datasets. Quarantine questionable data instead of silently deleting it. Record exclusion rules and counts.

Maximising volume must never mean feeding corrupted, misaligned or future information into a model. Report both coverage and quality; never hide one behind the other.

## 4. Prediction tasks remain distinct
Evaluate separately:
1. historical peak/trough detection and labels;
2. forward peak timing and magnitude prediction;
3. forward trough timing and magnitude prediction;
4. trajectory direction/state and uncertainty;
5. downstream live OVER/UNDER entry timing and execution.

Use the elapsed-game-time bands 0–10%, 10–20%, 20–30%, 30–40%, 40–50%, 50–60%, 60–70%, 70–80%, 80–90% and 90–100% where appropriate, while retaining exact timestamps and raw resolution. Do not reduce all analysis to ten bins if that destroys turning-point precision.

Measure within-league, cross-league, cross-season and temporal generalisation. Similar-looking curves are a hypothesis to test, not proof of common behaviour.

## 5. Accuracy and validation
Use chronological walk-forward replay and strict point-in-time feature availability. Preserve an untouched holdout and do not tune repeatedly against it. Prevent leakage from final scores, later market prices, post-event statistics or any feature unavailable at the prediction timestamp.

Compare against simple baselines and the current champion. Report, as applicable:
- peak and trough detection precision/recall and event matching rules;
- peak/trough timing error in seconds and percentage of game elapsed;
- magnitude error;
- trajectory-direction accuracy;
- probability calibration and uncertainty;
- sample sizes and confidence intervals;
- breakdowns by league, season, game state and time horizon;
- robustness to label thresholds, missingness and source changes.

Evaluate OVER/UNDER entry performance separately using only prices available at the proposed entry time, realistic execution/latency and market movement. Report ROI/yield, drawdown, sample size and uncertainty. Predictive accuracy does not by itself establish a profitable betting edge.

## 6. Reproducibility and model governance
Every experiment must identify the immutable dataset snapshot, query/extraction version, feature/label definitions, code SHA, configuration, random seed and exact reproduction command. Keep champion and challenger separate. Preserve failed experiments and their reports. Do not silently replace a champion.

An implementation agent cannot approve its own work. Independent QA must review the exact frozen commit and artifacts. Pending, missing, stale or failed QA blocks promotion and deployment. Owner authorisation is separately required for production changes.

## 7. Mandatory agent report
For every task, create `docs/agent-reports/YYYY-MM-DD_<task>.md` from `docs/agent-reports/REPORT_TEMPLATE.md`. Include starting/ending repository state, branch and SHAs, files changed, exact commands/results, data snapshot, reconciled game counts, quality/exclusion counts, validation methodology, metrics, limitations, QA verdict and next action. Update `STATUS.md` and the milestone register when relevant. Commit and push the report with the work on the task branch.

## 8. Enforcement
The root `AGENTS.md` instructs repository-aware agents to follow this standard. Pull requests must link the required report and declare compliance. Repository administrators should configure branch protection to require CI checks and reviews and to restrict direct pushes to protected branches. CI checks are process controls; they do not replace technical review, independent model QA or owner release approval. Any exception requires explicit project-owner approval and a written record in the repository.


## 9. Anti-bias and research integrity — mandatory

The agent must report what the data shows, not what the project hopes to find.

- Do not select games, leagues, seasons, time windows, chart segments, features, thresholds or metrics because they support a preferred hypothesis.
- Define hypotheses, target labels, inclusion/exclusion rules and primary evaluation metrics before inspecting final test outcomes where practicable. Record changes to these definitions with dates and reasons.
- Include every eligible game under the frozen criteria. If a game is excluded, record its identifier, exclusion reason and count. Never silently remove inconvenient observations.
- Report positive, negative and null findings. Include failed experiments and sensitivity analyses; do not publish only the best-performing run.
- Disclose missing data, duplicate handling, outliers, data-source changes, class imbalance, survivorship/selection effects and any known coverage gaps.
- Report results across all relevant leagues, seasons, time periods and predefined subgroups. Do not hide weak subgroups behind an aggregate score.
- Preserve a baseline and untouched chronological holdout. Do not repeatedly tune against the holdout or change the test set after seeing results.
- Separate exploratory analysis from confirmatory evaluation. Label post-hoc discoveries as exploratory and require fresh out-of-sample validation.
- Record all tested model variants and selection decisions. Explain why the final model was chosen, including where it lost.
- Make raw counts and denominators visible alongside percentages and metrics. Never report accuracy without sample size and evaluation definition.

A reviewer must be able to reproduce the reported result from the identified data snapshot and code/configuration. A governance workflow can check declarations and report structure, but only substantive independent review can assess whether the analysis is genuinely unbiased.


## 10. Quantitative prediction authority and continuous improvement — mandatory

Follow `docs/QUANTITATIVE_PREDICTION_AND_LEARNING_STANDARD.md` for the complete architecture and acceptance gates. Quantitative models alone issue authoritative numerical forecasts. RAG/LLM agents are restricted to retrieval, research, hypothesis generation and review. Forecasts must be timestamped and immutable; peak, trough, trajectory, OVER and UNDER tasks must have separate scoreboards; evaluation must be independent; and champion/challenger improvements require chronological out-of-sample evidence, independent QA and project-owner authorisation. These are technical controls to implement, not merely prompt conventions.
