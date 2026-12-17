# BLM EXPERT PLAN
## Autonomous Basketball Intelligence, Market Analytics, Machine Learning and Continuous Development

**Repository:** `abwarren/BLM`  
**Canonical path:** `docs/BLM_EXPERT_PLAN.md`  
**Plan owner:** BLM project owner  
**Status:** MASTER DEVELOPMENT PLAN — implementation must follow the repository's existing research gates  
**Created:** 2026-12-17

---

## 1. Mission

Build BLM into a reliable, league-aware basketball market-intelligence platform that can:

1. Capture and preserve timestamped live-game and market observations.
2. Understand each competition as a distinct statistical population.
3. Model basketball scoring trajectories and bookmaker market-line behaviour as separate problems.
4. Detect developing and confirmed market/trajectory extrema without future-data leakage.
5. Estimate probabilities and expected value only where evidence supports them.
6. Rank potential opportunities by evidence quality, price, timing, uncertainty and risk.
7. Learn from settled outcomes through controlled, reproducible model evaluation.
8. Use specialist AI models and retrieval to explain, investigate and support research—not to replace validated quantitative logic.
9. Operate through auditable autonomous agents whose work is directed and recorded in this repository.

**Primary operating principle:** data and reproducible quantitative evidence determine model outputs. LLMs assist with research, interpretation, orchestration and explanation; they do not invent probabilities, edges or betting signals.

---

## 2. Source of truth and authority

This plan is the consolidated strategic roadmap. It does not silently override existing frozen research specifications, architecture decisions, security rules or production safeguards.

Precedence:

1. Existing frozen research specifications and explicit production safety gates.
2. Existing architecture decisions and repository governance instructions.
3. This BLM Expert Plan for strategic sequencing and future work.
4. Individual task directives and agent-generated proposals.

Before every task, an agent must inspect the current repository state and read the applicable instructions. At minimum:

- `README.md`
- `ROADMAP.md`
- `docs/PLAN-005-RESEARCH-GATES-AND-PROSPECTIVE-CONFIRMATION.md`
- relevant architecture, schema, API, research and deployment documents
- any `AGENTS.md`, `MASTER_DIRECTIVE.md`, `START_HERE.md`, sprint or session files if they exist on the active branch

Do not assume a governance file exists at repository root merely because an earlier chat or local copy referenced it. Locate it in the current checkout and report missing or moved files.

### Agent state-recovery protocol

Before modifying anything:

1. Identify repository, branch, HEAD SHA, upstream and working tree state.
2. Read `git status`, existing diffs, recent commits and active work.
3. Identify uncommitted work and files owned by another process or agent.
4. Never reset, clean, stash, overwrite or discard work to make the tree convenient.
5. Use a separate branch or worktree when isolation is needed.
6. State the task hypothesis, intended files, acceptance tests and rollback plan.
7. Execute the smallest safe change.
8. Run targeted tests, then the relevant wider suite.
9. Record results and evidence in the repository.
10. Commit and push only when the task authorization permits it; verify the resulting remote commit.

Every task report must include: repository/path, branch, base and resulting SHAs, changed files, tests and outcomes, unresolved risks, commit/push status, and production impact.

Do not modify governance files, frozen specifications, credentials, production betting logic or deployment configuration without explicit authorization.

---

## 3. Existing verified project direction

The repository README currently describes BLM as a production-grade quantitative live-basketball analytics platform. Its stated research sequence is:

Observation → measurement → forensic audit → historical validation → calibration → interaction discovery → replication → prospective confirmation → independent replication → predictive research → production consideration.

The README states that the prospective confirmation specification is frozen and that predictive modeling and production betting logic are not yet authorized by that research gate. The dedicated PLAN-005 document defines the frozen prospective protocol. **That protocol remains controlling until formally changed through its own authorized process.**

The repository README also records these principles:

- Historical data is the primary source of truth.
- Every observation is timestamped and reproducible.
- No future information may enter contemporaneous decisions.
- Statistical populations remain isolated.
- Presentation, business logic and scraping logic remain separated.
- Historical research relationships are not automatically betting signals.

### Infrastructure and data audit snapshot

A separate infrastructure audit supplied on 2026-12-17 reported the following. Treat these as audit observations requiring fresh verification before operational decisions; they are not a substitute for querying the live host.

- Production host reported as Ubuntu 24.04, 8 CPU cores, approximately 23 GB RAM and a 233 GB disk with only approximately 2.4 GB free.
- Staging EC2 host reported as `t3.2xlarge`, 8 vCPU and 32 GB RAM, in AWS Cape Town region `af-south-1`; staging data was frozen and not a live production collector.
- Production database files were reported at approximately 60 GB for `blm_pokerbet.db`, 16 GB for `blm_metrics_clean.db`, plus smaller databases.
- Reported historical data counts included approximately 74.6k games, 71.9k results, 617k snapshots, 1.4m market observations, 13.66m clean observations and 11.53m clean projections.
- The audit's database/table counts and earlier estimates differ. Agents must query the current databases, record query definitions and timestamps, and reconcile counts before using them as training-set sizes.
- The production disk-full condition is a priority operational risk. Do not run expensive analytics, install large packages or create intermediate datasets on a nearly full production disk.

The current host, storage, database sizes, IAM permissions and backups must be re-audited before migration or model-training work.

---

## 4. Target system architecture

Build the platform as separate, testable layers.

### A. Collection and event layer

- Discover live basketball events and capture market snapshots.
- Preserve raw source payloads or immutable source evidence where permitted.
- Timestamp every observation in UTC and retain source/event identifiers.
- Record collector health, missed ticks, retries, latency and source freshness.
- Keep scraping/browser automation isolated from business and statistical logic.
- Make collection idempotent and recoverable after process restarts.
- Track schema and source changes explicitly.

### B. Canonical data and quality layer

- Maintain canonical game, competition, team, market, checkpoint, prediction and settlement entities.
- Preserve raw data separately from normalized/cleaned data.
- Track provenance, source timestamp, ingestion timestamp and transformation version.
- Detect duplicate, missing, stale, out-of-order and impossible observations.
- Define explicit rules for game identity, event reconciliation, period/clock normalization and settlement.
- Never silently overwrite historical source observations.
- Produce reproducible data-quality reports and quarantines.

### C. League intelligence layer

Each competition is an isolated modelling population by default. Build league profiles for each supported competition, including:

- scoring distribution and total distribution
- pace and possession/scoring dynamics
- quarter/period scoring patterns
- market-line movement and update frequency
- market freshness and stale-line behaviour
- volatility, variance and tail behaviour
- overtime frequency and settlement treatment
- blowout frequency and foul/late-game distortion
- team and roster effects where reliable data exists
- source coverage, sample size and data-quality confidence

Do not pool competitions merely to increase row counts. Any cross-league model must demonstrate transferability through explicit out-of-sample testing and retain league-specific calibration.

### D. Quantitative modelling layer

Maintain distinct model families:

1. **Final-total model:** estimates the distribution of the final basketball total using only information available at the prediction timestamp.
2. **Market-line model:** estimates likely market-line movement, market response or future line state.
3. **Market/trajectory residual model:** measures the difference between the live market line and the projected basketball trajectory.
4. **Market freshness model:** measures age, update cadence and stale-market risk.
5. **Opportunity/decision layer:** combines independently validated model outputs with the available price, uncertainty, execution constraints and risk controls.

Do not conflate a forecast of the final score with a forecast of the bookmaker's next line. The two targets, labels, features and evaluation metrics must remain separate.

The user's established BLM factor framework is a research reference, not an automatically authorized production formula:

- Pace Reality (P): 0.30
- Line movement anomalies (L): 0.20
- Injury/rotation volatility (I): 0.20
- Blowout/foul distortion risk (B): 0.10
- Team-total price mismatch (T): 0.20

The existing OLV principle is to compare the model's prediction against the market line—not against the model's own prediction. Any future implementation must define the exact target, timestamp, market price and calculation, then validate it. Do not assume the legacy weights are optimal or calibrated.

### E. Market structure and extrema intelligence

Develop algorithms for:

- rolling minima/maxima and local extrema
- peaks, troughs, reversals and trend persistence
- line velocity, acceleration and volatility
- market update intervals and freshness
- deviations between market line and projected trajectory
- cross-checkpoint and cross-period market structure
- unusual movement relative to the competition's own baseline

Maintain two separate concepts:

- **Confirmed extrema:** retrospective labels that may use later observations and are for research/training labels only.
- **Developing extrema:** causal, real-time estimates that use only observations available at the current timestamp.

Never expose a retrospectively confirmed turning point as if it had been known live. Every live feature must pass a timestamp-based leakage test.

### F. Similarity and retrieval layer

Use numerical similarity for comparable historical game states. Candidate methods include:

- standardized feature vectors and nearest-neighbour search
- FAISS CPU or an equivalent vector index for numeric similarity
- DuckDB/Polars for large-scale analytical queries
- a vector database such as Qdrant or Chroma for textual knowledge retrieval, if justified

Similarity matches must be filtered by competition, game phase, score/clock state, market freshness and data quality. Return sample size, match distance, outcome distribution and uncertainty—not just a nearest-match narrative.

Use RAG for durable textual knowledge: definitions, research papers, model cards, league profiles, architecture notes, incident reports and validated findings. Do not place millions of raw observations into a text vector store as a substitute for a proper analytical database.

### G. AI specialist and teacher layer

**Specialist:** Qwen-family 7B-class model (or benchmarked successor), adapted to BLM terminology, research protocol, repository architecture and analytical workflows.

**Teacher/research supervisor:** DeepSeek large model (including a 100B-class option where available) used selectively for research synthesis, code review, dataset design, hypothesis critique, documentation and generation of training examples.

Operating rules:

- The specialist is the routine domain assistant; the teacher is called for complex research and review.
- The teacher must not be treated as a source of ground truth. All factual claims must be checked against data, code, documentation or cited research.
- Generate instruction/training examples from validated evidence and repository documentation.
- Use LoRA/QLoRA fine-tuning only after a curated dataset, evaluation set and suitable GPU environment exist.
- Do not attempt full fine-tuning on a CPU-only production host.
- Benchmark local inference latency, memory, throughput and quality before selecting quantization or deployment hardware.
- Model outputs must cite the data/query/version they rely on and clearly state uncertainty.
- LLMs must not directly alter live betting rules, stake sizes or production model weights.

---

## 5. Learning and validation framework

### Data leakage controls

Every training and evaluation row must carry a prediction timestamp and a feature-availability timestamp. Features must be reconstructed as they were known at the decision point.

Required controls:

- chronological train/validation/test splits
- walk-forward evaluation
- game-level grouping to prevent checkpoint leakage across splits
- competition-level reporting
- strict exclusion of post-event and post-settlement information from live features
- frozen feature definitions and dataset versioning
- reproducible seeds, code versions and query definitions

### Model evaluation

Evaluate each target with metrics appropriate to that target.

For final-total predictions:
- MAE and RMSE
- signed bias and calibration by predicted range
- predictive interval coverage
- probability calibration and proper scoring rules when probabilities are produced

For market-line movement:
- direction accuracy with class balance
- magnitude error
- timing error
- calibration and confidence
- performance by league, market age and game phase

For decision research:
- price-aware expected value only when probabilities are calibrated
- closing-line value where reliable closing prices exist
- ROI and drawdown only as secondary, variance-aware measures
- sample sizes and confidence intervals
- comparison against simple baselines

Never select a model on ROI alone. Do not infer a reliable edge from a small or selectively sampled group.

### Champion/challenger governance

- Keep a frozen baseline.
- Train challengers in isolated experiments.
- Evaluate challengers on unseen chronological data.
- Promote only after predeclared acceptance criteria are met.
- Keep model artefacts, training data versions, feature versions and evaluation reports.
- Retain rollback capability.
- Do not retrain or deploy automatically after every settled game.

---

## 6. Opportunity ranking and decision discipline

The future decision engine may rank candidate positions, but it must be allowed to return **NO BET**.

A candidate should include:

- competition and game identity
- timestamp and game state
- market line and offered price
- modelled final-total distribution
- independent market-line forecast, if relevant
- residual and market-age features
- estimated probability and uncertainty
- price-implied probability
- estimated edge/EV only when inputs are validated
- data-quality and sample-size flags
- execution delay and stale-price warning
- reasons for rejection or qualification

Do not use an arbitrary 0–100 score as a probability. If a composite score is used for prioritisation, publish its definition, calibration status and component contributions. A score is not an edge and does not authorize a wager.

---

## 7. Infrastructure and deployment plan

### Immediate operational priority

Re-audit and resolve the reported production disk pressure before heavy analysis. Determine what is consuming space, identify safe retention/archival candidates, verify backups and restore procedures, and expand storage or migrate only through a controlled plan.

### Target compute

The strategic requirement is a Linux environment with **16 vCPU** for parallel data processing and service workloads. Size RAM and storage from measured workload benchmarks; a 64 GB RAM class is a reasonable planning target for the reported database footprint, not a final sizing decision.

Before provisioning:

- compare current AWS instance families and Cape Town availability/pricing
- measure CPU, memory, disk throughput and inference workload
- size EBS from database footprint, growth and temporary analytical space
- design separate production, staging and backup storage
- confirm IAM permissions using least privilege
- confirm backups include the full databases, not just code archives

Do not terminate the existing production host or Windows environment until the replacement is validated and rollback is available. Keep a recoverable snapshot and a tested restore path.

### Migration acceptance criteria

- source and destination database integrity checks pass
- row counts and key aggregates reconcile
- collector and API services start and remain healthy
- dashboard and critical endpoints pass smoke tests
- background jobs and scheduled tasks are verified
- performance benchmarks meet measured targets
- monitoring, alerting, log rotation and backup jobs work
- DNS/routing and TLS are verified
- rollback procedure is documented and tested

The staging EC2 instance previously reported as `t3.2xlarge` is not to be assumed to be production. Verify instance identity, role and data freshness before any action.

### Storage and analytics tools

Evaluate DuckDB and Polars for analytical scans and transformations; evaluate SQLite/PostgreSQL according to operational access and concurrency requirements. Avoid copying huge datasets unnecessarily. Use partitioned, incremental processing and materialized analytical features where appropriate.

---

## 8. Agentic development operating model

Agents work from repository instructions, not chat history.

### Roles

- **Controller/architect:** recovers project state, defines scope, reviews risk and accepts results.
- **Execution agent:** implements one bounded task, runs tests and reports evidence.
- **Research/quant agent:** investigates data and model hypotheses without changing production decision logic.
- **Independent reviewer:** challenges assumptions, checks leakage, validates test coverage and reviews diffs.

One agent must not silently assume another agent's task or overwrite its work.

### Required task lifecycle

`OBSERVE → HYPOTHESIZE → DIRECT → EXECUTE → MEASURE → CLASSIFY → DECIDE → RECORD`

Every task directive must state:

- objective and reason
- authoritative source documents
- allowed and prohibited files/systems
- current branch and base SHA
- expected deliverables
- acceptance criteria and tests
- data/production safety constraints
- rollback or recovery procedure

Agents must distinguish facts, hypotheses, proposals and completed work. They must never report a task as complete without test output or other verifiable evidence.

### Documentation

Keep this master plan strategic. Detailed implementation belongs in focused documents under `docs/`, with links added here. Update project status, sprint/session records and relevant model cards when a milestone changes the actual project state.

---

## 8A. Mandatory sequential execution programme and independent QA authority

**This section is a hard execution contract for every AI agent, developer, reviewer and deployment process working on BLM. It is not optional guidance.** No agent may skip, combine, silently waive or self-certify a milestone. A milestone is not complete because code exists, a model responds, a task appears successful, or an agent says it is done. Completion requires the evidence and independent approvals defined below.

### 8A.1 Authority and model responsibilities

**Qwen — implementation and specialist model**
- Qwen may research, plan, write code, build datasets, run experiments, prepare documentation and continue permitted work.
- Qwen must submit its outputs, test evidence, assumptions, known limitations and exact version/commit to independent QA.
- Qwen may run its own unit tests and perform self-review as an engineering aid, but self-review is never independent QA and cannot approve a milestone.
- Qwen cannot approve its own model quality, training data quality, evaluation results, safety, release readiness or deployment.

**DeepSeek — independent QA and feedback authority**
- DeepSeek is the designated independent QA reviewer for Qwen-produced work and Qwen model releases.
- DeepSeek must review the actual artefacts and evidence: source diffs, tests, data samples/lineage, evaluation reports, model outputs, prompts, retrieval results and relevant logs. It must not approve based only on Qwen's summary.
- DeepSeek must challenge assumptions, attempt to reproduce results, identify defects and leakage, test edge cases, assess regressions and return a written verdict with evidence.
- DeepSeek is not an unquestionable oracle. Its QA findings must be evidence-based, reproducible where possible and checked against deterministic tests, source data and repository policy.
- DeepSeek must not modify and approve the same change without an independent review boundary. Where DeepSeek proposes a correction, Qwen or a separate implementer applies it; DeepSeek then retests it.

**Human/project owner — release authorization**
- Independent QA approval is necessary but not sufficient for a production release.
- Production deployment, changes to production betting logic, stake logic, live decision thresholds, model promotion and destructive infrastructure actions require explicit project-owner authorization in addition to all technical gates.
- Neither Qwen nor DeepSeek can grant this authorization on the owner's behalf.

### 8A.2 Mandatory feedback loop

Every milestone deliverable follows this loop:

`QWEN IMPLEMENTS → EVIDENCE PACKAGE → DEEPSEEK QA → WRITTEN FINDINGS → QWEN REMEDIATES → DEEPSEEK RETESTS`

Repeat until DeepSeek records **PASS** against every acceptance criterion and there are no unresolved critical/high-severity defects. The final QA record must identify the exact commit, model version, dataset version and test/evaluation run it approves.

Each QA cycle must produce:
1. QA review ID and timestamp.
2. Exact artefact identifiers: repository, branch, commit SHA, file/model/dataset versions.
3. Scope reviewed and acceptance criteria.
4. Tests independently executed or reproduced, with commands and results.
5. Findings classified as BLOCKER, CRITICAL, HIGH, MEDIUM or LOW.
6. Required remediation, owner and due/next action.
7. Final verdict: PASS, FAIL or BLOCKED.
8. Explicit statement of residual risks and what was not tested.

A PASS applies only to the exact artefacts and versions reviewed. Any material code, prompt, model, dataset, feature, configuration or dependency change invalidates the relevant approval and requires impact assessment and, where affected, a new QA cycle.

### 8A.3 If DeepSeek or independent QA is unavailable

- Qwen may continue non-release work in an isolated working branch, experiment branch, sandbox or draft workspace, provided it does not endanger production or corrupt shared data.
- Qwen must label the work **UNREVIEWED — NOT APPROVED** and preserve its evidence package for later review.
- Qwen may not merge the work into the protected release branch, tag it as release-ready, promote a model, change production configuration, deploy it, activate live decisions or represent it as QA-approved.
- The milestone status must remain **BLOCKED — AWAITING INDEPENDENT QA**.
- If DeepSeek is unavailable, the project owner may explicitly appoint a different independent QA model, human reviewer or external test process. The substitute must be independent of the implementation being reviewed and must use the same acceptance criteria and evidence requirements.
- Qwen cannot nominate itself, simulate DeepSeek's approval, write a fabricated QA verdict or convert a timeout/no-response into PASS.
- No QA response is not a pass. Silence, partial review, unavailable tools or inconclusive results mean BLOCKED.

### 8A.4 Required milestone state machine

Every milestone must have exactly one authoritative state:

`NOT_STARTED → IN_PROGRESS → READY_FOR_QA → QA_IN_PROGRESS → CHANGES_REQUESTED → IN_REMEDIATION → READY_FOR_QA`

A successful path is:

`READY_FOR_QA → QA_IN_PROGRESS → QA_PASS → MILESTONE_ACCEPTED`

A failed or unavailable path is:

`QA_FAIL → IN_REMEDIATION`

or

`QA_UNAVAILABLE → AWAITING_QA`

`AWAITING_QA` is the exact required state whenever a submitted artefact is waiting for independent review. It is not COMPLETE or ACCEPTED. While one item is AWAITING_QA, Qwen may work on independent, dependency-safe tasks in an isolated branch and DeepSeek may continue processing other ready QA items. Dependent work remains BLOCKED_BY_DEPENDENCY. The waiting item stays visible and retains its exact submitted SHA/version until reviewed.

Only the project owner may authorize the final production-release state after all required milestones and QA gates pass:

`MILESTONE_ACCEPTED → RELEASE_CANDIDATE → OWNER_AUTHORIZED → DEPLOYED`

Forbidden transitions:
- IN_PROGRESS directly to MILESTONE_ACCEPTED.
- READY_FOR_QA directly to MILESTONE_ACCEPTED.
- QA_FAIL or BLOCKED directly to RELEASE_CANDIDATE.
- Qwen self-approval to QA_PASS.
- QA approval for one SHA/version being reused for a different artefact without documented impact review.
- Any deployment while an applicable QA gate is pending, failed or blocked.

### 8A.5 Milestone completion contract

For each milestone, the execution agent must create or update a tracked milestone record in the repository containing:

- milestone ID, title, objective and dependencies
- status and accountable implementer
- exact scope and exclusions
- acceptance criteria written before implementation
- changed files and commit SHA
- data/model/configuration versions where applicable
- commands and complete relevant test results
- performance, security, leakage and regression evidence as applicable
- QA review ID, DeepSeek verdict and findings
- remediation commits and retest evidence
- owner authorization where required
- final completion date and next milestone

A milestone cannot be marked COMPLETE unless:
1. Every required deliverable exists.
2. Every acceptance criterion has objective evidence.
3. Required tests pass.
4. Independent QA has returned PASS for the exact artefacts.
5. All BLOCKER, CRITICAL and HIGH findings are resolved and retested.
6. No prohibited production or research-gate change occurred.
7. The milestone record is committed to the repository.
8. Dependencies are formally accepted.

If a criterion cannot be tested, it must be marked NOT VERIFIED; it cannot be treated as passed. If a dependency fails, all dependent milestones remain blocked.

### 8A.6 Programme order and no-skipping rule

The programme phases in Section 9 must be completed in dependency order. Agents may do isolated research or prepare later-phase drafts in parallel, but they must not claim a later phase complete, promote its outputs or use it to bypass an earlier gate.

The controlling rules are:
- Complete Phase 0 and obtain independent QA acceptance before declaring the programme operational.
- Complete infrastructure safety and verified backup/restore gates before high-volume processing or migration.
- Complete data integrity and temporal provenance gates before training or trusting derived features.
- Complete league profiles and sample-quality checks before league-specific model claims.
- Preserve the frozen PLAN-005 prospective protocol; no agent may weaken or retune it to obtain a pass.
- Complete quantitative validation before any AI-assisted interpretation is treated as decision evidence.
- Complete specialist-model evaluation and independent DeepSeek QA before considering a Qwen model release.
- Complete shadow-mode and owner authorization gates before any live decision-support or production betting change.
- Production deployment remains blocked until all applicable gates pass, independent QA is current, and the project owner authorizes release.

A blocked milestone must not be hidden by changing its name, splitting it into cosmetic subtasks, marking it "mostly complete", or moving its deliverables into another phase.

### 8A.7 Mandatory QA test domains

DeepSeek's review must select tests appropriate to the milestone and explicitly record not-applicable areas. The programme must cover:

**Software and engineering**
- correctness, edge cases, error handling and regression
- code quality, maintainability and architecture boundaries
- security, secrets handling, permissions and dependency risks
- reproducibility, observability and failure recovery

**Data and research**
- source provenance, row counts and transformation lineage
- duplicate, missing, stale and out-of-order records
- temporal leakage and post-settlement contamination
- game-level split integrity and competition isolation
- statistical validity, sample sizes, uncertainty and baseline comparison
- reproducibility of reported findings

**Qwen and AI quality**
- factual accuracy against repository/data evidence
- hallucination and unsupported-claim rate
- correct use of BLM definitions and terminology
- tool-use correctness and permission boundaries
- prompt injection and untrusted-data handling
- retrieval relevance, citation/provenance correctness and stale knowledge
- consistency across repeated and adversarial prompts
- calibration of uncertainty and appropriate refusal/abstention
- regression against a frozen domain evaluation set

**Release readiness**
- exact artefact/version identity
- compatibility, resource use and latency
- monitoring, rollback and incident handling
- all applicable research, production and owner-authorization gates

### 8A.8 Technical enforcement requirements

The agent must not rely on prose instructions alone. As an early Phase 0/Phase 7 deliverable, it must inspect the repository's available CI and deployment mechanisms and implement appropriate enforceable controls, subject to owner authorization:

- protected release branch with required independent QA and CI checks
- required status check that verifies a passing QA record matches the exact commit SHA
- deployment workflow that refuses to run if QA status is missing, stale, failed or for a different SHA
- model registry states that distinguish EXPERIMENTAL, UNREVIEWED, QA_APPROVED, RELEASE_CANDIDATE and PRODUCTION
- immutable evaluation reports and model/dataset version references
- audit log for QA verdicts, owner approvals, promotions and deployments
- least-privilege credentials so Qwen cannot bypass release controls or self-approve required checks

If repository settings or credentials prevent technical enforcement, the agent must report the limitation as a BLOCKER and provide the exact manual control required. It must not claim that a rule is enforced when it is only documented. Do not grant broad administrator access to solve this.

### 8A.10 Historical-first entry-timing research and continuous learning

The central model objective is to investigate optimal timing for OVER and UNDER candidate entries by forecasting the future peak, running minimum, troughs and reversals of explicitly defined game-total and market-line time series. This must be tested on historical data first.

The detailed mandatory protocol is [BLM Continuous Learning Protocol](BLM_CONTINUOUS_LEARNING_PROTOCOL.md). It is part of this master plan and is not optional.

Execution order:
1. Inventory and validate historical data, prices, timestamps, market identity and settlement rules.
2. Reconstruct event-time replay datasets.
3. Establish simple baselines before complex ML or LLM work.
4. Define versioned future-peak, future-minimum, reversal and entry-outcome labels.
5. Run causal historical backtests using only information available at each decision timestamp.
6. Evaluate OVER, UNDER and NO BET with realistic historical prices and execution assumptions.
7. Analyse errors by league, game phase, market age, sample quality and price.
8. Improve Qwen/model features or training only against documented error categories.
9. Submit the exact code/data/model versions and evidence to DeepSeek.
10. Remediate and repeat independent QA until PASS.
11. Distil only validated, provenance-backed findings into the specialist's knowledge/training pipeline.
12. Run regression tests and begin the next versioned cycle.

Do not confuse accumulated game score, projected final total, market total line, odds or residuals. Define each series and the meaning of "peak" and "running minimum" before training. Retrospective extrema may use future data as labels only; all live features and predictions must remain causal. The line charts must show the market line, actual game total, projected total/uncertainty, predicted extrema windows, retrospective extrema labels, candidate entry points and price/market-age information where available. Charts are diagnostics; all results must be numerically reproducible.

### 8A.11 Continuous loop and programme restart

After Phase 9, the programme does not stop. It returns to a new versioned cycle beginning with data and system audit, then replays, baselines, labels, backtests, error analysis, model improvement, independent QA, distillation and regression. The cycle must preserve the prior champion, all failed experiments, datasets, reports, QA findings and promotion decisions.

No model self-modifies or deploys itself. Every improvement is a separately versioned candidate. The final holdout must remain protected from training and tuning. DeepSeek QA feedback may inform new training examples only when the correction is supported by evidence and the example has provenance. The evaluation set must not leak into training.

While an artefact is AWAITING_QA, the independent QA agent should continue reviewing other ready, dependency-safe work. Qwen may also continue independent work in an isolated workspace. Neither activity changes the waiting artefact's state or authorizes its dependent milestones.

### 8A.9 Programme dashboard

The live milestone register is [`BLM_MILESTONE_REGISTER.md`](BLM_MILESTONE_REGISTER.md). It is the authoritative status ledger and must be updated on every state transition. Maintain one row per phase/milestone:

| ID | Milestone | Dependencies | Implementer | QA reviewer | State | Evidence/commit | QA verdict |
|---|---|---|---|---|---|---|---|
| P0 | Repository recovery and controls | None | Qwen/agent | DeepSeek | NOT_STARTED | Pending | Pending |
| P1 | Production safety and infrastructure | P0 | Qwen/agent | DeepSeek | NOT_STARTED | Pending | Pending |
| P2 | Data integrity and canonical datasets | P1 | Qwen/agent | DeepSeek | NOT_STARTED | Pending | Pending |
| P3 | League profiles | P2 | Qwen/agent | DeepSeek | NOT_STARTED | Pending | Pending |
| P4 | Market and trajectory research | P2, P3; PLAN-005 governs | Qwen/research agent | DeepSeek | NOT_STARTED | Pending | Pending |
| P5 | Predictive modelling research | P4 exit gates | Qwen/research agent | DeepSeek | NOT_STARTED | Pending | Pending |
| P6 | Similarity and RAG | P2, P3 | Qwen/agent | DeepSeek | NOT_STARTED | Pending | Pending |
| P7 | BLM Expert AI models | P2, P6 | Qwen | DeepSeek | NOT_STARTED | Pending | Pending |
| P8 | Decision support and shadow evaluation | P4, P5, P7 | Qwen/agent | DeepSeek | NOT_STARTED | Pending | Pending |
| P9 | Continuous operations | P1–P8 applicable gates | Qwen/agent | DeepSeek | NOT_STARTED | Pending | Pending |

The register must be updated whenever state changes. Do not pre-mark work complete based on chat history or unverified reports. First inspect the repository and gather evidence.

---

---

## 9. Phased execution roadmap

Phases are ordered by dependency and risk. Work may proceed in parallel only when dependencies and data/production isolation are explicit.

### Phase 0 — Repository recovery and plan adoption

**Objective:** establish one authoritative operating context.

Deliverables:
- verify current default branch and working tree
- locate and read all active directives and architecture records
- reconcile existing plans and identify duplicates or conflicts
- link this plan from README and the active roadmap, subject to governance
- establish current status, owners, milestones and acceptance criteria

Exit: an agent can start from a clean session and recover the project state without relying on chat history.

### Phase 1 — Production safety and infrastructure

**Objective:** make the current system safe to operate and analyse.

Deliverables:
- fresh host and disk audit
- full database backup inventory and restore test
- resolve production disk pressure
- storage growth and I/O benchmark
- 16-vCPU Linux target sizing and cost comparison
- least-privilege IAM and migration runbook
- staging migration rehearsal and rollback validation

Exit: recoverable production deployment with verified storage headroom and monitoring.

### Phase 2 — Data integrity and canonical datasets

**Objective:** establish trusted, reproducible analytical data.

Deliverables:
- current database/table inventory and count reconciliation
- canonical event/game/market/checkpoint/settlement schema
- duplicate, missing, stale and out-of-order diagnostics
- provenance and timestamp audit
- immutable raw-to-clean transformation lineage
- versioned dataset builder and quality dashboard

Exit: versioned datasets whose rows, labels and temporal availability can be reproduced.

### Phase 3 — League profiles and descriptive intelligence

**Objective:** understand each competition independently.

Deliverables:
- competition taxonomy and mapping audit
- league-level distributions and baselines
- game-phase and quarter/period profiles
- market freshness/update profiles
- volatility and late-game distortion profiles
- minimum sample and confidence reporting

Exit: each supported league has a validated profile and known coverage limitations.

### Phase 4 — Market and trajectory research

**Objective:** deepen the existing observational research without breaking frozen specifications.

Deliverables:
- preserve and run the PLAN-005 prospective confirmation process as written
- separate final-total and market-line targets
- timestamp-correct residual and freshness features
- causal developing-extrema algorithms
- retrospective confirmed-extrema labels kept separate
- market movement velocity/acceleration features
- OLV/CLV definitions, source requirements and audit tests
- independent replication plan

Exit: research gates pass before any predictive or production promotion. Frozen confirmation criteria are not altered to force a pass.

### Phase 5 — Predictive modelling research

**Objective:** evaluate whether robust out-of-sample predictions can be learned.

Deliverables:
- league-aware baseline models
- final-total model and separate market-line movement model
- walk-forward training/evaluation harness
- probability calibration and uncertainty estimation
- feature importance and drift reports
- champion/challenger registry and model cards

Exit: documented out-of-sample performance against baselines, with sufficient sample sizes and no material leakage.

### Phase 6 — Historical similarity and knowledge retrieval

**Objective:** make historical evidence queryable and useful.

Deliverables:
- comparable-state feature definitions
- league/game-phase filtered similarity search
- confidence-aware neighbour summaries
- RAG corpus of validated documentation and research
- provenance-aware retrieval and citations
- retrieval evaluation set

Exit: every returned comparison or research answer is traceable to source rows or documents.

### Phase 7 — BLM Expert AI models

**Objective:** deploy a specialist AI assistant grounded in BLM's actual system and evidence.

Deliverables:
- Qwen specialist benchmark and system prompt
- DeepSeek teacher/reviewer workflow
- curated, versioned instruction dataset
- domain evaluation set and hallucination/leakage checks
- RAG integration
- optional LoRA/QLoRA fine-tune after GPU and dataset readiness
- role-based tool permissions and audit logging

Exit: specialist performs defined BLM tasks reliably and cannot bypass quantitative or production controls.

### Phase 8 — Decision support and controlled live evaluation

**Objective:** expose validated intelligence without prematurely automating wagering.

Deliverables:
- candidate opportunity view with evidence and uncertainty
- NO BET as a first-class result
- price and stale-market checks
- shadow-mode predictions logged before outcomes
- live monitoring and drift alerts
- independent review and explicit production authorization gate

Exit: sustained, independently reviewed prospective evidence and formal authorization before production betting logic is considered.

### Phase 9 — Continuous improvement and operations

**Objective:** keep the platform reliable as data, markets and models change.

Deliverables:
- automated data-quality and service-health monitoring
- scheduled model evaluation, not blind auto-promotion
- drift and performance alerts
- reproducible retraining pipeline
- backup/restore drills
- incident and change logs
- regular model and infrastructure reviews

Exit: measurable operational reliability, traceability and safe model lifecycle management.

---

## 10. Non-negotiable safeguards

1. No future-data leakage.
2. No mixing of league populations without demonstrated justification.
3. No converting historical association into a live signal without prospective validation.
4. No changing frozen research thresholds to improve results.
5. No model deployment based solely on backtest ROI.
6. No LLM-generated probability or edge accepted without quantitative validation.
7. No autonomous changes to production betting or staking logic.
8. No destructive Git operations or overwriting another agent's work.
9. No migration without verified full backups and rollback.
10. No reporting completion without evidence.
11. No storing secrets, tokens or personal credentials in the repository.
12. Every model, dataset, feature definition and research result must be versioned.

---

## 11. Immediate next actions

Execute in this order:

1. Recover the actual repository state and all active directives.
2. Re-audit production disk usage and stop any process that is filling the disk only if safe and authorized.
3. Verify complete backups and perform a restore test away from production.
4. Reconcile database sizes, row counts, date ranges and competition mappings.
5. Preserve and continue the frozen PLAN-005 prospective confirmation process without retuning it.
6. Produce a measured 16-vCPU Linux infrastructure recommendation and migration runbook.
7. Build the data-quality and league-profile work packages.
8. Only then start expensive historical feature engineering and model experiments.

**Do not begin by fine-tuning an LLM or building an automated betting engine.** The foundations are trustworthy data, temporal correctness, league isolation, infrastructure safety and prospective validation.

---

## 12. Required status reporting

For each phase, maintain a concise record:

| Field | Required content |
|---|---|
| Phase/status | Not started / in progress / blocked / complete |
| Evidence | Report, query, commit, test output or dashboard |
| Data scope | Source tables, dates, competitions, row counts |
| Code | Branch, commit SHA, changed paths |
| Validation | Tests, metrics, baselines, leakage checks |
| Risks | Known limitations and unresolved questions |
| Decision | Continue, revise, hold or reject |
| Next task | One bounded, testable action |

A phase is complete only when its exit criteria are met and the evidence is recorded in the repository.

---

## 13. Relationship to existing plans

This document consolidates strategic direction. It does not replace the detailed frozen research specification:

- [PLAN-005 — Research Gates and Prospective Confirmation](PLAN-005-RESEARCH-GATES-AND-PROSPECTIVE-CONFIRMATION.md)

As implementation documents are created or located, link them here rather than duplicating their detailed procedures. Where this plan and an existing frozen specification appear inconsistent, the frozen specification controls until an authorized decision explicitly resolves the conflict.
