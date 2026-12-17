# BLM Expert Plan — Historical Backtesting, Entry-Timing Research and Continuous Learning Protocol

**Canonical path:** `docs/BLM_CONTINUOUS_LEARNING_PROTOCOL.md`  
**Parent authority:** `docs/BLM_EXPERT_PLAN.md`  
**QA authority:** DeepSeek independent of Qwen implementation  
**Status:** REQUIRED SPECIFICATION — implementation and results must be recorded in the repository

---

## 1. Purpose and research objective

The central quantitative objective is to investigate whether BLM can forecast, early enough and with measurable reliability, the evolving game-total and market-line trajectory so that it can identify better-timed candidate entries for **OVER and UNDER** positions.

The research must explicitly investigate:

- the future local or session peak of the relevant live total/market-line series
- the future running minimum and meaningful local troughs
- the probability, magnitude and timing of a reversal or continued movement
- whether a candidate OVER or UNDER entry is favourable at the currently available line and price
- how much potential value is lost by entering too early or too late
- whether the model can distinguish a real turning point from noise, a temporary pause or a stale market quote

This is a research objective, not a claim that peaks, troughs or profitable entries can always be predicted. The model must be permitted to abstain. A line chart is a useful visual and diagnostic representation, but the production calculation must use timestamped numerical data and reproducible algorithms—not visual intuition alone.

## 2. Define the time series before modelling

Do not treat every plotted line as the same target. The first task is to inventory and document each available series, including units, source, update cadence and timestamp meaning.

At minimum, distinguish:

1. **Live game total / score trajectory:** the actual accumulated points and any derived projection of the final game total.
2. **Market total line:** the bookmaker's currently offered total line at each timestamp.
3. **Market price/odds:** the offered price for OVER and UNDER at that line.
4. **Model fair total:** the model's predicted final-total distribution at that timestamp.
5. **Residual series:** a precisely defined market-versus-model or market-versus-trajectory difference.
6. **Market age and movement:** time since the last valid market update, line delta, velocity and acceleration.

The model must not confuse a game's accumulated score (which is non-decreasing) with a market line (which can rise and fall), or confuse a model's projected final total with the bookmaker's offered line.

For every series, define:
- canonical field name and units
- source table/column and source identity
- event timestamp and ingestion timestamp
- update frequency and missing-value rules
- whether it is directly observed or derived
- whether it is available at decision time T
- transformation code/version

If the historical data does not contain a required series or reliable price, report the gap. Do not fabricate a substitute or infer a missing historical quote.

## 3. Historical data comes first — mandatory research order

Do not start with live deployment or model fine-tuning. First prove the research method against historical data.

### H0 — Data inventory and provenance

- Inventory all candidate source tables and relevant fields.
- Reconcile game identity, competition, timestamps, settlement and market history.
- Quantify missingness, duplicates, stale observations, timestamp ordering and coverage.
- Verify that market-line observations and odds belong to the same event and market.
- Produce a data dictionary and lineage report.

**Gate:** no modelling until the dataset can be reconstructed and its limitations are documented.

### H1 — Build event-time replay datasets

- Reconstruct each game in strict event-time order.
- Preserve every historical checkpoint as it was available at that point.
- Create deterministic replay snapshots for each decision timestamp.
- Keep source time and ingestion time separate.
- Record late-arriving or corrected data without rewriting what the model could have known earlier.
- Split by whole game, not by individual checkpoint, to prevent checkpoints from the same game leaking across train and test sets.

**Gate:** deterministic replay of sampled games matches the source history and has no future observations in a checkpoint's feature set.

### H2 — Establish simple baselines

Before training Qwen or a complex ML model, benchmark simple, reproducible baselines:

- current market line carried forward
- current live total / simple pace projection where valid
- rolling mean and rolling trend
- league/game-phase historical baseline
- simple extrema/reversal heuristics
- a no-entry or fixed-entry-time baseline

Baselines must be evaluated on identical games, timestamps, prices and settlement rules as the candidate model.

**Gate:** baseline report with sample sizes, metrics, confidence intervals and known limitations.

### H3 — Label historical peaks, troughs and entry outcomes

Create separate retrospective labels for training/evaluation. Examples include:
- future maximum market total within fixed horizons
- future minimum market total within fixed horizons
- maximum favourable/adverse line movement after a candidate timestamp
- time-to-peak, time-to-trough and reversal occurrence
- future final game total and settlement outcome
- achievable execution outcome using a historically available price, where reliable quote data exists

Every label must specify its horizon, timestamp, source series, tie handling, missing-data handling and whether it uses future information. Future information is permitted only in the **label** for retrospective training/evaluation—not in live features or the contemporaneous prediction.

Avoid a single vague target called "the peak". Specify whether it means:
- maximum market total from timestamp T to the end of the game;
- maximum live projected total over a fixed future horizon;
- maximum actual accumulated score (which is structurally non-decreasing and is not a useful reversal target);
- maximum residual or another explicitly named series.

Likewise define the "running minimum" precisely. Store both the label definition and its version.

### H4 — Backdated causal simulation

Run a historical walk-forward replay:
1. At timestamp T, load only data available by T.
2. Calculate features and model output using the version that would have existed at T.
3. Record the predicted peak/trough distribution, timing range, confidence and candidate action.
4. Record the offered market line and price available at T.
5. Advance the replay clock without exposing future observations.
6. Score the prediction only after the defined horizon or settlement is reached.
7. Repeat for every eligible checkpoint and game.

The replay must simulate realistic decision latency, market freshness, quote availability and execution constraints. Do not assume a price was executable merely because it appears in a later database row.

### H5 — Entry timing and position evaluation

For each eligible timestamp, independently evaluate:
- OVER entry candidate
- UNDER entry candidate
- NO BET

The evaluation must compare the model's probability distribution with the price-implied probability and available odds. Where calibrated probabilities and reliable prices do not exist, report prediction error and movement diagnostics only; do not report EV or profitability.

Evaluate:
- entry price versus later market prices
- closing-line value where closing quotes are valid
- favourable and adverse movement after entry
- final settlement under the actual market rules
- timing error and missed-opportunity cost
- drawdown, variance and confidence intervals
- performance by league, game phase, market age, line movement regime and price band

Do not assume that predicting a peak or trough automatically yields a profitable wager. The direction, entry price, odds, timing, settlement rules and uncertainty all matter.

### H6 — Chronological and league-specific validation

- Use chronological train/validation/test partitions.
- Use game-level grouping.
- Report every competition separately.
- Keep a final untouched holdout set.
- Do not repeatedly tune against the holdout.
- Run walk-forward folds and report degradation across time.
- Include confidence intervals and minimum sample rules.
- Compare all models to the same baselines.

### H7 — Independent DeepSeek QA

DeepSeek reviews the full historical research package, independently reproduces selected replays, audits labels and feature timestamps, challenges the peak/trough definitions, tests for leakage and checks the entry simulation.

No result advances because Qwen says it passed. The state remains **AWAITING_QA** until DeepSeek returns a written verdict for the exact code, dataset and model versions.

---

## 4. Peak, trough and running-minimum model design

Treat extrema prediction as a probabilistic forecasting problem, not a deterministic promise.

For each target series and horizon, investigate separate outputs:

- probability that the current value is within a defined tolerance of a future local peak
- probability that a future peak/trough occurs within a time interval
- expected magnitude and uncertainty range of the future maximum/minimum
- probability of reversal versus continuation
- expected adverse/favourable movement after a proposed entry
- confidence that the current quote is fresh and executable

Use causal inputs only:
- current and lagged line values
- rolling slope, velocity and acceleration
- volatility and range
- time since last market update
- game clock, period and score state
- modelled final-total distribution and its uncertainty
- competition-specific historical priors
- relevant contextual variables only when their timestamps prove availability

Retrospective extrema labels can use future observations. Live predictions cannot. Maintain separate code paths and schemas for retrospective label generation and causal feature generation.

A model should provide a distribution or calibrated probability where possible, not just a point estimate. Use tolerance bands because market data is discrete and noisy. Document how multiple equal highs/lows, plateaus and noisy oscillations are handled.

## 5. Line-chart diagnostics

For every representative historical replay, generate charts that align:

- market total line over time
- actual accumulated game total
- projected final total and uncertainty band
- model-predicted peak/trough windows
- actual retrospective peak/trough labels
- candidate OVER/UNDER/NO BET timestamps
- actual available odds/price, if recorded
- market-age/staleness markers

Charts must visibly distinguish:
- information known at timestamp T
- prediction made at T
- future outcome revealed after T
- retrospective labels

Never draw future extrema on the live-information layer without a clear retrospective annotation. Chart inspection supplements numerical metrics; it does not replace them.

## 6. Continuous development and learning cycle

The programme is iterative. After completing a full research/development cycle, the agents must return to the beginning of the cycle and repeat using newly accepted evidence. This is a controlled loop, not uncontrolled self-modification.

Required cycle:

`DATA AUDIT → EVENT REPLAY → BASELINES → LABELS → BACKTEST → ERROR ANALYSIS → QWEN IMPROVEMENT → DEEPSEEK QA → DISTILLATION → REGRESSION TEST → NEXT CYCLE`

At the end of each cycle:

1. Identify the largest verified error categories and performance gaps.
2. Determine whether errors arise from data quality, target definition, feature availability, model bias, calibration, market freshness, league differences or execution assumptions.
3. Propose one or more testable improvements.
4. Record hypotheses before running the experiment.
5. Create a new dataset/feature/model version; do not overwrite the previous accepted version.
6. Train or tune the challenger using only approved training partitions.
7. Evaluate on validation data and then the protected holdout according to the predeclared protocol.
8. Submit the exact artefacts and evidence to DeepSeek.
9. Remediate findings and repeat QA.
10. Promote only if all gates pass; otherwise retain the prior champion and document the failure.
11. Add validated lessons to the knowledge base and next-cycle backlog.
12. Begin the next cycle with a fresh audit and reproducible run.

A new cycle does not reset or erase previous results. Preserve all model versions, datasets, metrics, failures, QA findings and decisions so progress can be measured honestly.

## 7. Distillation and knowledge transfer

DeepSeek may act as teacher/critic and Qwen as the specialist learner, but only validated information can enter the training corpus.

Permitted distillation sources:
- verified repository documentation
- reproducible research reports
- independently QA-approved code explanations
- validated feature definitions and data dictionaries
- corrected Qwen responses with traceable evidence
- accepted backtest/error-analysis findings
- approved domain-specific question/answer examples

For each training example, record provenance, source commit/report, dataset/model version, reviewer and acceptance state.

Do not train on:
- unreviewed Qwen claims
- fabricated or unsupported DeepSeek answers
- contaminated holdout examples
- future information presented as contemporaneous knowledge
- failed hypotheses presented as facts
- secrets, personal data or unauthorized source content

Maintain separate training, validation and locked evaluation corpora. Distillation must not leak the final evaluation set into training. DeepSeek QA feedback should identify the correction and supporting evidence, not merely provide a preferred answer.

Fine-tuning or prompt/RAG changes create a new candidate version and trigger the full regression and independent QA process. No automatic self-modification or live model replacement is permitted.

## 8. Explicit awaiting-QA workflow and parallel progress

Use the exact state **AWAITING_QA** whenever an artefact has been submitted and is waiting for DeepSeek or an approved independent reviewer. Do not replace it with COMPLETE, ACCEPTED, DONE or a vague "pending".

While one item is AWAITING_QA:
- Qwen may continue only on tasks that do not depend on the unapproved artefact, in an isolated branch/worktree or experiment namespace.
- DeepSeek should continue reviewing the queued QA package and may independently review other ready, dependency-safe milestones.
- The controller must keep the waiting item visible in the milestone register and preserve its exact submitted SHA/version.
- Downstream tasks that require the unapproved output remain BLOCKED_BY_DEPENDENCY.
- No release, promotion or deployment may use the unapproved output.
- If DeepSeek is unavailable, the status remains AWAITING_QA; a project-owner-appointed independent substitute may be used. Silence is never approval.

The QA queue must record submission time, reviewer assignment, artefact SHA, current state, findings and next action. Work can proceed in parallel only when it does not bypass a dependency or contaminate a test set.

---

## 9. Acceptance criteria for a candidate entry-timing model

Before a model is considered a valid research candidate, the report must demonstrate:

1. Correct, versioned definitions for every predicted series and extrema target.
2. Reproducible event-time replay.
3. No future-data leakage in features or model selection.
4. A meaningful comparison against simple baselines.
5. Chronological and game-level out-of-sample results.
6. Separate performance for each adequately sampled league.
7. Peak/trough timing and magnitude error, not just directional accuracy.
8. Calibrated uncertainty or explicit limitations if calibration is not achieved.
9. Entry-price and execution realism.
10. OVER, UNDER and NO BET evaluation on identical eligible opportunities.
11. Confidence intervals, sample counts and error analysis.
12. Independent DeepSeek QA PASS for exact artefacts.
13. Documented owner decision before any release or production use.

Passing this list does not guarantee future profitability. It establishes that the research result has met the declared evaluation standard.

## 10. Required repository artefacts

Maintain and version the following under `docs/` and the project's existing data/model-artifact conventions:

- historical data inventory and data dictionary
- event-time replay specification
- extrema target/label specification
- baseline benchmark report
- backtest protocol and run manifests
- league-specific evaluation reports
- line-chart diagnostic examples
- model cards for peak/trough and entry-timing models
- error analysis and experiment register
- DeepSeek QA reports and remediation records
- distillation dataset manifest and provenance
- cycle summary and next-cycle plan
- model promotion/rollback records

Every report must state the exact code commit, dataset snapshot, model version, feature version, date range, competition scope, command/configuration and random seed where applicable.

## 11. Stop conditions

Stop the affected work and record a blocker if:
- source timestamps cannot be trusted
- historical quotes cannot be linked to the correct game/market
- required odds or settlement rules are missing
- future leakage cannot be ruled out
- sample size is inadequate
- replay cannot be reproduced
- data integrity or backup safety is uncertain
- a required independent QA verdict is unavailable
- model quality regresses materially against the champion
- deployment controls can be bypassed

Do not conceal a blocker by narrowing the sample after seeing outcomes, changing target definitions, dropping difficult leagues or modifying thresholds without a pre-registered and documented reason.

## 12. Final operating rule

The system must repeatedly learn from verified historical outcomes, but must never learn by silently rewriting its own standards. Every improvement is a versioned hypothesis, every result is reproducible, every release is independently QA-reviewed, and every deployment is explicitly authorized.

**The objective is the most accurate and reliable model that the evidence can support—not the highest backtest score and not a model that always produces an entry.**
