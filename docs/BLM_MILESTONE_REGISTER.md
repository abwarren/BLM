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
- `BLOCKED_AWAITING_QA`: independent QA is unavailable or has not responded.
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

## Milestone decisions

_No milestones accepted yet._

