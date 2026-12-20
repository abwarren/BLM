# BLM Autonomous Local AI and Continuous Learning Architecture

**Date:** 2026-12-18  
**Status:** PROPOSED WORKSTREAM — NOT IMPLEMENTED / NOT APPROVED  
**Branch:** `fix/persistence-drop-window-2026-11-23`

## 1. Mission

Build a locally hosted BLM AI and numerical prediction system that operates continuously, evaluates predictions against verified outcomes, investigates errors, trains challenger models and improves future predictions through controlled validation.

The target is a 24/7 feedback loop. It is not an unrestricted self-modifying agent and it must not change production predictions without passing validation and the applicable approval gate.

## 2. Architecture

1. **Live data collection:** PokerBet market lines, snapshots, odds, game state and results.
2. **Durable prediction and observation store:** immutable prediction records, feature snapshots, model versions and settlement state.
3. **Numerical prediction engine:** statistical/ML models produce numerical forecasts, probabilities and uncertainty.
4. **Local AI research agent:** a locally hosted language model analyses errors, proposes hypotheses, coordinates experiments and writes reports.
5. **Feedback engine:** joins predictions to verified outcomes and calculates error, bias, calibration and segmented performance.
6. **Training pipeline:** builds versioned challenger models from causally valid datasets.
7. **Validation and promotion gate:** compares candidates with the current champion on chronological holdouts and monitored forward data.

Keep production ingestion, durable persistence and live prediction services isolated from resource-intensive model training and AI research.

## 3. Local model and runtime audit

The existing repository status has previously documented:
- Production host `portable-ubuntu`: generic `qwen2.5:7b` was documented as a 24/7 systemd service.
- AWS staging `blm-stage-cpt`: Ollama with `blm-expert` 7B and `qwen2.5-coder:7b` was documented as active and inference-verified.

These are historical audit findings, not a claim of current live status. Reverify before relying on them.

Initial model roles:
- BLM Expert 7B: domain-specific analysis and research assistance.
- Qwen 2.5 7B / coder variant: general reasoning, coding and experiment support.
- Numerical ML models: authoritative basketball predictions and probabilities.
- Ollama or another verified local inference runtime: model serving.

Do not assume a language model should itself calculate or learn the numerical forecasting weights. Use it to analyse, explain and coordinate; use reproducible numerical models for forecasting.

Audit model names, parameter counts, quantisation, disk size, context configuration, loaded/running state, endpoints, access controls, CPU/RAM use and interference with production workloads. Do not install, remove or replace models without approval.

## 4. Immutable prediction memory

Every prediction must have a permanent, auditable record containing:
- Prediction ID, game ID and competition.
- Prediction timestamp and checkpoint.
- Market total line and available price/odds.
- Predicted total, direction, probability, confidence and uncertainty.
- Feature snapshot and feature-generation version.
- Model name, version, parameters and code/data references.
- Settlement state and verified actual result.
- Error and evaluation-cycle reference.

Never overwrite historical predictions when models change. Preserve the exact information available at prediction time so that every forecast can be reproduced. Unsettled, missing and disputed outcomes must remain explicitly distinguished.

## 5. Automated feedback and diagnostics

On verified settlement:
- Reconcile the result against its source.
- Mark the prediction as settled only when the outcome is verified.
- Calculate absolute error, squared error, signed bias and directional outcome.
- Track MAE, RMSE, bias, directional accuracy and probability calibration.
- Segment results by competition, checkpoint, market state and model version.
- Detect systematic overprediction/underprediction and performance deterioration.
- Record missing labels, late results and reconciliation failures separately from model errors.

Do not treat unverified or missing outcomes as ground truth.

## 6. Research agent responsibilities

The local agent may:
- Analyse prediction failures and recurring error patterns.
- Investigate league and checkpoint differences.
- Examine pace, line movement, market discrepancies and uncertainty.
- Propose new features, labels and candidate models.
- Create controlled experiments and run approved offline research.
- Produce reproducible reports and record rejected hypotheses.

Every experiment must include an ID, hypothesis, dataset snapshot, code/model version, evaluation method, result and decision. The agent must be able to reject its own hypothesis when evidence does not support it.

The agent must not directly edit production model weights, live decision logic or historical prediction records.

## 7. Controlled continuous learning

Implement periodic or event-triggered retraining and challenger evaluation:
- Maintain chronological game-level train/validation/test partitions.
- Keep a genuinely unseen holdout.
- Prevent future-data leakage in features, labels, scaling and threshold selection.
- Preserve the current champion and every candidate version.
- Compare candidates against simple baselines and the current champion.
- Evaluate calibration, uncertainty, stability and per-competition coverage.
- Monitor concept drift and data-quality drift.
- Require sufficient verified sample size before drawing conclusions.

Online learning may be researched, but it must use only information available at each historical prediction time and must be replayable.

## 8. Champion/challenger promotion

A candidate can be recommended only when it:
- Improves on the current baseline under predeclared metrics.
- Passes chronological out-of-sample evaluation.
- Has adequate settled sample coverage.
- Shows acceptable calibration and stability.
- Does not materially regress important competitions or checkpoints without an explicitly approved trade-off.
- Has no unresolved leakage, integrity or reproducibility defects.

If evidence is insufficient, mark it `AWAITING_VALIDATION`. If it fails, retain it as a failed experiment and keep the existing champion.

**Initial governance:** automate research, training and validation; require owner approval for production model promotion. Do not enable autonomous production promotion until separate acceptance criteria and independent QA are approved.

## 9. 24/7 operations

Operate continuously:
- Market collection and prediction generation.
- Immutable prediction logging.
- Result reconciliation and feedback calculations.
- Performance and drift monitoring.
- Scheduled research and candidate training.
- Candidate evaluation and reporting.

Provide systemd/service supervision, restart policy, durable job queues, idempotent jobs, structured logs, resource limits, health checks, alerts and restart recovery. AI and training workloads must not starve the collector, persistence workers or live prediction service.

Training should be scheduled or triggered when sufficient new verified data exists, not run continuously without purpose.

## 10. Dashboard requirements

Expose:
- Active champion and model version.
- Predictions generated, settled and outstanding.
- MAE, RMSE, bias, directional accuracy and calibration.
- Performance by competition and checkpoint.
- Recent errors and detected drift.
- Feedback/reconciliation health.
- Research experiments and candidate results.
- Promotion history and current learning pipeline health.
- Local model runtime health and resource utilisation.

## 11. Phased execution checklist

Execute sequentially. Each phase must produce evidence and a report before progressing. A blocked phase must record the blocker and may continue only with independent, non-destructive work.

### Phase 1 — Repository and environment reconnaissance
- [ ] Confirm repository, branch, commit and working-tree state.
- [ ] Identify the physical execution host.
- [ ] Audit production, staging and legacy environments.
- [ ] Record CPU, RAM, disk, filesystem and utilisation.
- [ ] Identify BLM services and workload placement.
- [ ] Reverify current local model/runtime state.
- [ ] Reconfirm database integrity and backup/restore status using read-only checks.

**Deliverable:** infrastructure and model baseline.

### Phase 2 — Local AI runtime
- [ ] Inventory models, quantisation, size and context settings.
- [ ] Verify inference endpoints, authentication and service supervision.
- [ ] Measure inference latency and CPU/RAM use.
- [ ] Verify restart/recovery behaviour.
- [ ] Establish resource isolation from production ingestion.
- [ ] Recommend model-host placement and capacity.

**Deliverable:** local AI runtime audit and deployment design.

### Phase 3 — Prediction memory and data contracts
- [ ] Define immutable prediction schema.
- [ ] Define feature snapshot and model-version contracts.
- [ ] Define settlement provenance and verified-outcome rules.
- [ ] Define idempotent reconciliation.
- [ ] Define retention, backup and restore requirements.
- [ ] Test reproducibility of historical predictions.

**Deliverable:** prediction memory specification and tests.

### Phase 4 — Feedback engine
- [ ] Implement verified settlement matching.
- [ ] Calculate error and calibration metrics.
- [ ] Segment performance by competition/checkpoint/model.
- [ ] Separate data failures from model failures.
- [ ] Add drift and quality monitoring.
- [ ] Test missing, delayed, duplicate and disputed results.

**Deliverable:** feedback engine, metrics and test evidence.

### Phase 5 — Research agent
- [ ] Define constrained tool permissions.
- [ ] Connect the local model to read-only analytical data.
- [ ] Create experiment templates and reproducibility records.
- [ ] Implement error-analysis reports.
- [ ] Require explicit experiment hypotheses and acceptance metrics.
- [ ] Prevent direct production writes or model promotion.

**Deliverable:** controlled local research agent.

### Phase 6 — Challenger training and validation
- [ ] Establish baseline numerical models.
- [ ] Implement chronological, game-level splits.
- [ ] Add leakage tests.
- [ ] Implement candidate training and versioning.
- [ ] Compare challenger versus champion and baselines.
- [ ] Evaluate uncertainty, calibration and segment stability.
- [ ] Preserve failed candidates and holdout integrity.

**Deliverable:** reproducible challenger pipeline.

### Phase 7 — 24/7 orchestration
- [ ] Implement supervised services and restart policies.
- [ ] Add durable queues and idempotent scheduled jobs.
- [ ] Add resource limits and workload priorities.
- [ ] Add monitoring, alerts and daily summaries.
- [ ] Test restart, outage and recovery scenarios.
- [ ] Verify production collection remains healthy under AI load.

**Deliverable:** operational 24/7 learning loop.

### Phase 8 — Dashboard and governance
- [ ] Expose prediction and settlement coverage.
- [ ] Expose model and feedback metrics.
- [ ] Expose research and challenger history.
- [ ] Expose drift and pipeline health.
- [ ] Implement champion/challenger decision records.
- [ ] Keep production promotion approval-gated.

**Deliverable:** learning dashboard and governance evidence.

### Phase 9 — Independent QA and acceptance
- [ ] Review data lineage and immutability.
- [ ] Test leakage prevention and temporal correctness.
- [ ] Test prediction reproducibility.
- [ ] Test settlement and feedback correctness.
- [ ] Test model comparison and promotion gates.
- [ ] Test service recovery and resource isolation.
- [ ] Obtain independent QA for exact commits and artifacts.
- [ ] Record PASS, FAIL or AWAITING_QA.

**Deliverable:** acceptance package. No production promotion before approval.

### Phase 10 — Repository completion
- [ ] Update `STATUS.md`.
- [ ] Update `docs/BLM_MILESTONE_REGISTER.md`.
- [ ] Add tests and documentation.
- [ ] Run relevant test suites.
- [ ] Preserve other agents' uncommitted work.
- [ ] Commit and push to the authorised branch.
- [ ] Verify remote commit and report SHA.

**Deliverable:** implementation and completion report.

## 12. Execution and safety rules

1. No production prediction records may be overwritten.
2. No unverified outcomes may be used as ground truth.
3. No future-data leakage.
4. No uncontrolled self-modification.
5. No automatic production promotion without explicit approval.
6. No destructive database recovery, rebuild or cleanup without authorisation.
7. No new infrastructure expenditure or provisioning without authorisation.
8. Preserve other agents' uncommitted work.
9. Record actual test output; do not fabricate results.
10. Report the execution machine, models found, files changed, tests, blockers, commit SHA and push verification.

## 13. Relationship to existing BLM milestones

This work supports P7 (BLM Expert AI models), P8 (decision support and shadow evaluation) and P9 (continuous improvement and operations). It does not bypass prerequisite milestones P0–P6. Existing C0001 and C0002 research cycles remain AWAITING_QA and must not be promoted by this proposal.

**Final objective:** BLM becomes a locally hosted, continuously operating and evidence-driven prediction platform that learns from verified prediction outcomes while protecting production data integrity and model governance.
