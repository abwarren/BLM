# BLM Quantitative Prediction and Continuous Improvement Standard

**Status:** Mandatory architecture and operating contract for all prediction, research, evaluation and model-governance agents.

## 1. Objective and authority

BLM's primary objective is to forecast the evolving in-game scoring trajectory and identify statistically defensible live OVER/UNDER opportunities. The system must not collapse these distinct objectives into final-score prediction.

**Quantitative models are the sole authoritative source of numerical forecasts.** They produce the predictions from versioned data, features, parameters and inference code. LLM agents, including local models and external reasoning models, may research, retrieve evidence, propose hypotheses, explain results and review experiments. They must not invent, overwrite, silently adjust or present their own uncalibrated opinions as official quantitative predictions.

A model prediction is not a betting instruction. A separate decision layer must evaluate the available market line, odds, uncertainty, execution assumptions and expected value.

## 2. Separate responsibilities

Keep these responsibilities logically and operationally separate. They may be implemented by services, jobs or agents, but each must have explicit inputs, outputs and permissions.

1. **Prediction service:** runs the approved quantitative model and writes immutable, timestamped forecasts.
2. **Outcome/label service:** determines realised trajectory events and outcomes using the frozen definitions, after the relevant event window has passed.
3. **Evaluation service:** joins forecasts to realised outcomes and calculates task-specific metrics. It cannot edit forecasts.
4. **Research agent(s):** use RAG and approved data access to retrieve prior experiments, inspect errors, formulate hypotheses and propose features or challengers. They cannot approve their own work.
5. **Training/experiment service:** trains and tests challengers on permitted training data and records every run.
6. **Independent QA/release authority:** verifies evidence and reproducibility; only the project owner authorises production promotion.

Enforce separation with database roles, service credentials, append-only tables or equivalent controls. Do not rely solely on prompt instructions.

## 3. Prediction tasks and output contract

Maintain separate targets, forecasts and scoreboards for:

- **Peak:** whether/when the next relevant peak occurs, its event time, magnitude and uncertainty.
- **Trough:** whether/when the next relevant trough occurs, its event time, magnitude and uncertainty.
- **Trajectory state/direction:** current state and forecast direction over explicitly defined horizons.
- **Turning-point timing tolerance:** exact timing and predeclared tolerance windows, including adjacent elapsed-time bands where appropriate.
- **OVER entry:** candidate entry timestamp, market line and odds available at that timestamp, forecast distribution, estimated probability, expected value and uncertainty.
- **UNDER entry:** the same fields, evaluated independently.
- **Final score:** supporting task only; it must not replace trajectory forecasting.

Retain raw event timestamps and sampling resolution. Ten-percent elapsed-game-time bands may be useful summaries, but must not erase turning-point timing precision.

Every forecast must include at least: unique prediction ID; game/event ID; league and season; prediction timestamp; game clock/period and elapsed-time fraction; target/task and forecast horizon; predicted value or event window; uncertainty/probability; model name/version; code SHA; feature/data snapshot identifiers; configuration; and status. Entry forecasts must additionally record the contemporaneously available market line, odds, source and timestamp, plus the execution assumptions used.

## 4. Immutable prediction ledger

Write each forecast once to an append-only prediction ledger before its outcome is known. Corrections are new linked records with a reason; never update or delete the original forecast. Record abstentions and unavailable predictions as well as successful predictions.

The ledger must preserve the exact forecast as issued, the inference timestamp, model artifact/version, code and configuration identifiers, point-in-time feature snapshot, market snapshot where relevant, and eventual evaluation link. Enforce uniqueness/idempotency so retries do not create duplicate predictions.

The evaluator must not expose future outcomes to the prediction service. Backtests must replay the same information that would have been available at each historical prediction timestamp.

## 5. Independent measurement and scoreboards

Evaluate each task separately. At minimum report:

- peak event detection and peak timing/magnitude error;
- trough event detection and trough timing/magnitude error;
- trajectory direction/state accuracy by horizon;
- exact and tolerance-window timing accuracy, with tolerance fixed before confirmatory testing;
- probability calibration and uncertainty quality;
- OVER entry and UNDER entry results separately.

For entry evaluation, use only executable prices genuinely available at the proposed entry time, with realistic latency, market movement, settlement rules and void handling. Report ROI/yield, number of bets, exposure, drawdown, uncertainty and benchmark comparisons. Forecast accuracy and betting profitability are different outcomes and must never be conflated.

Every metric must show its numerator/denominator or sample size, evaluation definition, uncertainty/confidence interval where applicable, and breakdowns by league, season, time period and predefined game-state subgroup. Include baselines and the current champion. Do not publish an aggregate that hides weak or failing subgroups.

## 6. RAG and LLM boundaries

RAG is a retrieval and research-memory layer, not a forecasting model or a training algorithm. It may retrieve:
- verified historical game examples and comparable trajectory segments;
- prior prediction records and scored errors;
- experiment reports, feature definitions and model cards;
- documented data-quality issues, exclusions and failed experiments;
- approved research hypotheses and their validation status.

Retrieved material must retain provenance, timestamps, dataset/version references and whether it is exploratory or confirmed. Similarity retrieval is not proof of predictive relevance. RAG must not leak future game information into a live prediction or historical replay.

LLM agents may explain a forecast or recommend an experiment, but the official forecast must be generated by the approved quantitative inference service. Any LLM-derived feature must be explicitly specified, reproducible, point-in-time safe and evaluated like every other feature.

## 7. Controlled improvement cycle

Use this repeatable cycle:

1. Freeze target definitions, dataset snapshot, inclusion rules, metrics and validation plan.
2. Establish and retain a baseline/champion benchmark.
3. Generate and store predictions without access to future outcomes.
4. Score forecasts after outcomes mature; preserve all failures, abstentions and exclusions.
5. Analyse errors and subgroups. Mark discoveries made after inspecting results as exploratory.
6. Train challenger models using training data only. Record all tested variants and selection decisions.
7. Compare champion and challenger on identical chronological walk-forward folds and an untouched holdout.
8. Run independent QA against the frozen code, artifacts, data snapshot and report.
9. Promote only if predeclared acceptance criteria are met, results are reproducible, no material subgroup regression is concealed, and the project owner authorises release.
10. Monitor live/shadow performance and drift; roll back when predeclared safety or performance limits are breached.

New data may trigger scheduled evaluation or retraining proposals. It must not automatically replace the champion. Never tune repeatedly against the untouched holdout.

## 8. Required experiment and model records

For each run, preserve:
- experiment ID, timestamp, owner/agent and objective;
- hypothesis and whether exploratory or confirmatory;
- dataset snapshot, query/extraction version and reconciled game coverage;
- inclusion/exclusion rules and game-level exclusion reasons;
- labels, features, horizons, code SHA, model artifact, configuration and random seeds;
- exact commands, environment and reproduction instructions;
- all tested variants, not only the selected model;
- per-task and per-subgroup results, denominators and uncertainty;
- negative/null findings, failures, limitations and known leakage risks;
- champion/challenger decision, independent QA verdict and owner release decision.

## 9. Mandatory acceptance gates

A task is not complete unless:
- official forecasts come from a versioned quantitative model;
- forecasts are immutable and timestamped before outcomes;
- peak, trough, trajectory, OVER and UNDER are measured separately;
- historical replay uses point-in-time information and chronological validation;
- RAG/LLM agents are prevented from acting as the authoritative predictor or evaluator;
- coverage, exclusions, failures, null results and negative results are disclosed;
- a dated report is committed and pushed under `docs/agent-reports/`;
- independent QA and project-owner release approval are recorded before promotion.

The repository's governance workflow checks declarations and report structure. It does not prove model correctness, unbiased research, absence of leakage or profitability. Those require substantive independent review.
