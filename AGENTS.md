# BLM — Mandatory Agent Instructions

These rules apply to every human and automated agent working in this repository, on every task and branch.

## Read and inspect before acting
1. Read `docs/AGENT_OPERATING_STANDARD.md` and `docs/QUANTITATIVE_PREDICTION_AND_LEARNING_STANDARD.md` before making changes. The latter is mandatory for all prediction, RAG, evaluation, training and model-promotion work.
2. Inspect the repository, remote, branch, HEAD SHA and `git status --short`.
3. Read `STATUS.md`, the relevant milestone entry and the task's existing research/design documents.
4. For trajectory research, read `docs/analysis/PEAK_RUNMIN_RESEARCH_2026-12-18.md` if present on the active branch. If missing, locate the correct branch/ref and report the discrepancy; do not recreate it from memory.
5. Preserve all uncommitted and untracked work. Never reset, clean, overwrite or discard another agent's work.

## Primary BLM trajectory objective
The primary research objective is to forecast actual in-game trajectory peaks and troughs using the maximum amount of eligible historical game data that can be processed reliably. Final-score prediction is not a substitute.

Keep separate:
- historical peak/trough labelling and detection;
- forward peak timing, trough timing and magnitude prediction;
- trajectory direction and uncertainty;
- downstream live OVER/UNDER entry optimisation.

Establish the meaning, units, sampling cadence and provenance of every chart series before modelling. Test cross-league and cross-season generalisation empirically; never assume visual similarity proves generalisation.

## Data-first accuracy requirements
- Establish exact counts for available, eligible, processed, successfully backtested, failed, skipped, incomplete and remaining games.
- Maximise coverage: backtest every eligible historical game, not an arbitrary small sample. Batch, checkpoint, resume and deduplicate processing.
- Preserve game-level outputs and exclusion reasons. Never silently drop records.
- Validate source data, timestamps, game identity, periods, score/market series, missingness, duplicates, outliers and temporal ordering before use.
- Reconcile counts across source databases, canonical datasets and backtest outputs. Explain every difference.
- Do not trade data quality for volume. Use all eligible data, but quarantine corrupt, ambiguous or incomplete records and report them.
- Use chronological walk-forward evaluation, strict point-in-time feature availability and untouched holdouts. Prevent all future-data leakage.
- Report sample sizes, coverage, confidence intervals/uncertainty, calibration, timing error and performance by league, season and time period.
- Compare against simple baselines and the current champion. Keep champion models immutable; retain failed challengers and their evidence.
- Evaluate betting profitability separately from forecasting accuracy, using historically available executable prices, realistic latency and market movement. Do not claim an edge from training fit or prediction accuracy alone.

## Execution and release controls
Plan before editing. Prefer isolated task branches/worktrees and small commits. Never force-push or make destructive changes to shared work. Run relevant tests and submit exact commits/artifacts for independent QA. Missing, pending, stale or failed QA blocks promotion and deployment. Production changes and model promotion require explicit project-owner authorisation.

## Required repository reporting
Every task must create a dated report under `docs/agent-reports/` using `docs/agent-reports/REPORT_TEMPLATE.md`. Include repository/workspace, remote, branch, starting/ending SHA, initial working-tree state, files changed, exact commands and test results, dataset snapshot, game counts, validation method, metrics, limitations, QA status, blockers and next action.

Update `STATUS.md` and the milestone register when applicable. Commit and push the report with the work on the task branch. A task is not complete until its evidence and report are committed and pushed. Give the owner the branch, commit SHA and report path. If blocked, report the blocker rather than claiming success.

No agent may waive this standard. Only the project owner may approve a documented exception.
