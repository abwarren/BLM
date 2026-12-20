# BLM Expert Plan — Milestone Register

**Authority:** `docs/BLM_EXPERT_PLAN.md` Section 8A  
**Rule:** No milestone is complete without objective evidence and independent QA PASS for the exact artefacts.  
**Default QA reviewer:** DeepSeek, independent of Qwen implementation.  
**Release rule:** QA pending, unavailable, failed or stale = deployment blocked. Qwen may continue isolated, unreviewed work.

## Current register

| ID | Milestone | Dependencies | Implementer | Independent QA | State | Evidence / commit | QA verdict |
|---|---|---|---|---|---|---|---|
| P0 | Repository recovery and enforcement controls | None | Qwen / execution agent | DeepSeek | NOT_STARTED | Pending | Pending |
| P1 | Production safety and infrastructure | P0 | Qwen / execution agent | DeepSeek | NOT_STARTED | Pending | Pending |
| P2 | Data integrity and canonical datasets | P1 | Qwen / execution agent | DeepSeek | NOT_STARTED | Pending | Pending |
| P3 | League profiles and descriptive intelligence | P2 | Qwen / research agent | DeepSeek | NOT_STARTED | Pending | Pending |
| P4 | Market and trajectory research | P2, P3; frozen PLAN-005 governs | Qwen / research agent | DeepSeek | NOT_STARTED | Pending | Pending |
| P5 | Predictive modelling research | P4 exit gates | Qwen / research agent | DeepSeek | NOT_STARTED | Pending | Pending |
| P6 | Historical similarity and RAG | P2, P3 | Qwen / execution agent | DeepSeek | NOT_STARTED | Pending | Pending |
| P7 | BLM Expert AI models | P2, P6 | Qwen | DeepSeek | NOT_STARTED | Pending | Pending |
| P8 | Decision support and shadow evaluation | P4, P5, P7 | Qwen / execution agent | DeepSeek | NOT_STARTED | Pending | Pending |
| P9 | Continuous improvement and operations | Applicable P1–P8 gates | Qwen / execution agent | DeepSeek | NOT_STARTED | Pending | Pending |

## State definitions

- `NOT_STARTED`: no implementation work accepted.
- `IN_PROGRESS`: work is underway; no completion claim permitted.
- `READY_FOR_QA`: deliverables and evidence package are frozen for review.
- `QA_IN_PROGRESS`: independent reviewer is actively testing.
- `CHANGES_REQUESTED`: reviewer found issues; acceptance is withheld.
- `IN_REMEDIATION`: implementer is correcting findings.
- `AWAITING_QA`: artefact submitted; independent QA has not yet returned a verdict. This exact state must remain visible until review completes.
- `BLOCKED_BY_DEPENDENCY`: a task cannot proceed because a required upstream milestone is not accepted.
- `BLOCKED_AWAITING_QA`: legacy alias only; new records must use `AWAITING_QA`.
- `QA_PASS`: independent reviewer passed the exact artefacts and commit.
- `MILESTONE_ACCEPTED`: all exit criteria and QA requirements met; evidence recorded.
- `RELEASE_CANDIDATE`: all relevant milestones accepted; awaiting owner authorization.
- `OWNER_AUTHORIZED`: explicit project-owner release authorization recorded.
- `DEPLOYED`: deployed and post-deployment checks passed.
- `QA_FAIL`: review failed; remediation required.

## Update protocol

For every state change, add a dated entry below containing the milestone ID, previous/new state, implementer, reviewer, exact commit SHA, evidence links, findings and next action. Never delete prior entries; append corrections with explanation.

## QA cycle log

_No QA cycles recorded yet._

## Continuous learning cycle register

| Cycle | Dataset snapshot | Candidate model/version | Backtest report | DeepSeek QA | Distillation status | Decision | State |
|---|---|---|---|---|---|---|---|
| C0001 | clean_projections sample: 11,251 games / 84,725 examples, seed 42, label `peak-runmin-v1` | `peak-runmin-logreg-v1` | `docs/analysis/PEAK_RUNMIN_RESEARCH_2026-12-18.md` | AWAITING_QA (DeepSeek unavailable) | Not started | No promotion | AWAITING_QA |
| C0002 | clean_projections sample: 3,774 games / 28,176 examples, seed 42, label `peak-runmin-v2` | `peak-runmin-logreg-v2` | `docs/analysis/PEAK_RUNMIN_RESEARCH_V2_2026-12-18.md` | AWAITING_QA (DeepSeek unavailable) | Not started | No promotion | AWAITING_QA |

Each cycle must preserve prior champion and holdout integrity. A failed candidate is retained as a failed experiment; it is not silently overwritten. The next cycle begins with a fresh data audit and reproducible replay.

## Milestone decisions

_No milestones accepted yet._


## Operational rule for parallel work

An item in `AWAITING_QA` stays in that state until the independent reviewer records PASS, FAIL or a request for changes against its exact SHA/version. Qwen may continue independent tasks in isolation. DeepSeek may continue reviewing other ready, dependency-safe items. Dependent milestones remain `BLOCKED_BY_DEPENDENCY`. No pending item can be treated as approved or deployed.

## Phase 0 update log (appended 2026-12-17)

- P0: NOT_STARTED -> IN_PROGRESS (repo recovery + plan adoption). Implementer: execution agent. Reviewer: DeepSeek (unavailable). Branch: `fix/persistence-drop-window-2026-11-23`. Evidence: `docs/analysis/REPO_RECOVERY_AND_REAUDIT_2026-12-17.md`, this register, `STATUS.md` entry 2026-12-17. QA verdict: Pending (DeepSeek unavailable -> AWAITING_QA for any submitted artefact). No milestone accepted. Dependent milestones P1..P9 remain BLOCKED_BY_DEPENDENCY until P0 accepted.

## Continuous learning update log (appended 2026-12-18)

- C0001: NOT_STARTED -> AWAITING_QA. Implementer: execution agent. Reviewer: DeepSeek (unavailable). Branch: `fix/persistence-drop-window-2026-11-23`. Evidence: `scripts/peak_runmin_research.py`, `docs/analysis/PEAK_RUNMIN_RESEARCH_2026-12-18.md`, `ml/models/peak_runmin_v1/` (4 models + metadata + model card), `tests/test_peak_runmin_research_2026_12_18.py` (9 passed). Target series: market total line (`live_total_line`); labels `peak_runmin_v1`; chronological game-level split; per-competition metrics; simple baselines. QA verdict: Pending (DeepSeek unavailable -> AWAITING_QA). Decision: no promotion; not wired into decision logic. P4/P5 remain NOT_STARTED / BLOCKED_BY_DEPENDENCY (P0/P1 unresolved). Prior untracked draft (`ml/models/peak_done_logreg.json` etc., `blm_v4/peak_model.py`, uncommitted `api.py` wiring) is superseded and left uncommitted/unapproved.

## Phase 0 / Phase 1 update log (appended 2026-12-20)

- P0: IN_PROGRESS (unchanged). P1: NOT_STARTED (unchanged — dependency on P0 acceptance). Read-only P1 audit evidence gathered in isolation; no state promoted. Implementer: execution agent (Buffy). Reviewer: DeepSeek unavailable -> any artefact is AWAITING_QA. Branch: `fix/persistence-drop-window-2026-11-23`, base `df8d491`. Evidence: `docs/EC2_EXECUTION_AUDIT_2026-12-20.md`, `scripts/host_audit.py` (new, read-only), `tests/test_host_audit_2026_12_20.py` (9 passed). Findings: host is a bare-metal HP EliteBook 820 G2 (4 logical CPUs, 15.5 GiB RAM, no GPU, `systemd-detect-virt` = none), **not** the directive's 16-vCPU/32-GB EC2; root filesystem 97.1% used (6.7 GiB free); `blm-server.service` and `blm-collector.service` have no unit files and no running processes; last pokerbet snapshot 2026-12-18T09:42:39Z; local `qwen2.5:7b` benchmarked at 0.79 tokens/s generation (unusable). Production impact: none (no service change, no DB write). Next: operator decision on storage and service restoration, then large-file attribution completion. QA verdict: Pending (DeepSeek unavailable).

## Continuous learning update log (appended 2026-12-18, v2)

- C0002: NOT_STARTED -> AWAITING_QA. Implementer: execution agent. Reviewer: DeepSeek (unavailable). Branch: `fix/persistence-drop-window-2026-11-23`. Evidence: `scripts/peak_runmin_research_v2.py`, `tests/test_peak_runmin_research_v2_2026_12_18.py` (14 passed), `docs/analysis/PEAK_RUNMIN_RESEARCH_V2_2026-12-18.md`, `ml/models/peak_runmin_v2/` (11 model files + metadata + model card). Target series: market total line (`live_total_line`); labels `peak-runmin-v2` (v1 preserved); chronological game-level split; per-competition metrics; simple baselines; value-band decile edges from training split; movement bands (PLAN-005-style edges); magnitude regression with residual uncertainty intervals; price-aware entry research (OVER/UNDER/NO BET). QA verdict: Pending (DeepSeek unavailable -> AWAITING_QA). Decision: no promotion; not wired into decision logic. C0001 remains AWAITING_QA and is not superseded.


## Autonomous local AI workstream (proposed, 2026-12-18)

- Architecture and phased execution plan: `docs/architecture/BLM_AUTONOMOUS_AI_ARCHITECTURE.md`.
- Scope supports P7 (BLM Expert AI models), P8 (decision support and shadow evaluation) and P9 (continuous improvement and operations).
- State: PROPOSED / DOCUMENTED ONLY. No implementation or milestone acceptance is claimed.
- Execution must respect P0–P6 dependencies. Existing C0001 and C0002 remain AWAITING_QA.
- Governance: local research, retraining and challenger evaluation may be automated; production model promotion remains owner-approval-gated until separately authorised and independently validated.
- Next action: read-only audit of actual execution host, local model inventory/runtime, resources, prediction record lineage and database/backup integrity. No production writes, model changes, provisioning or spend without explicit approval.

## Status and readiness assessment (appended 2026-12-20)

- Read-only assessment delivered: `docs/agent-reports/BLM_PEAK_RUNMIN_STATUS_AND_READINESS_2026-12-20.md`.
- States unchanged: P0 IN_PROGRESS; P1–P9 NOT_STARTED (no acceptance); C0001 and C0002 remain AWAITING_QA; no model promoted; no production wiring.
- Evidence: v1 commit `a2eba4d`, v2 commit `bd9dbb1`; targeted tests **23 passed in 0.75 s** (2026-12-20); EC2 verified via AWS CLI + SSM; host verified as bare-metal HP EliteBook (`portable-ubuntu`, not EC2).
- Scores (unweighted, scope stated in report): MVP gates 0/12 complete (5 partial, 20.8% partial credit); research standard 2/10 complete (50% partial credit); infrastructure 2/8 (25%); model development 2/8 (25%). Estimated earliest MVP: 6–8 weeks after B1–B6 clear, including 2–4 weeks shadow.
- Blockers: B1 storage 6.3 GB free; B2 collector/server inactive; B3 torn `blm_pokerbet.db` (62 GB); B4 final_total only 162/87,872; B5 DeepSeek QA unavailable; B6 no 16-vCPU target (quota CASE_OPENED); B7 local 7B unusable; B8 no committed production wiring/logging/feedback; B9 cross-league standard not executed.
- Decision: no state change; assessment only. Next: operator unblocks storage/service/DB and QA/compute, then full-population coverage audit and cross-league validation.
