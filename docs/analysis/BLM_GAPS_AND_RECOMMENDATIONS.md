# BLM Gaps and Recommendations

**Audit date:** 2026-12-29
**Scope:** what is missing, what blocks progress, and the recommended order of
work. No implementation was started.

## 1. Critical gaps (blocking measurable progress)

| # | Gap | Evidence | Impact |
|---|---|---|---|
| G1 | No EC2 access from this session | SSH to `blm-stage-cpt` timed out; `/srv/blm` missing | Directive target cannot be audited directly; EC2 state is prior-recorded only |
| G2 | Local collector and server inactive | user units inactive, port 2262 closed, last DB write 2026-12-25T01:57 | No live data flow |
| G3 | Torn `blm_pokerbet.db` | raw snapshots stop 2026-12-18; prior `PRAGMA` failure | No raw provenance for newest rows; settlement blocked |
| G4 | Disk at 95% (13 GB free) | `df -h /` | Raw DB repair needs ~80 GB |
| G5 | Settlement coverage ~0.2% | `final_total` ~164 of ~90k clean games | No real profitability/ROI/CLV evaluation possible |
| G6 | No independent QA | Milestone register: C0001/C0002 AWAITING_QA | No model can be promoted |
| G7 | No evaluation report for Opportunity Engine v1 | 50-game train artefacts exist, no report | Cannot judge the main research track |
| G8 | Missing deliverables from the anticipatory track | 90-day window counts now written (2026-12-29); backtest, selective intelligence, historical discovery = "not started" | 90% objective cannot be measured |
| G9 | Uncommitted rewrite breaks a test | `blm_v4/peak_value_model.py` vs `tests/test_peak_value_model.py` | Regression risk in working tree |
| G10 | ML dependencies missing | `torch`, `lightgbm`, `xgboost` not installed locally | Artefacts not reproducible on this host |
| G11 | Unconsolidated research branches | `research/high-confidence-opportunity-v1-ec2`, `research/blm-3b-specialist` not merged | Work risks being lost; also `/home/ubuntu/blm/ml/best_under_v3/qwen_reasoner.py` exists outside git |
| G12 | Corrupt/missing documentation | NUL-filled handover doc; missing window-counts doc; wrong ONNX path in 70–80 report | Audit trail unreliable |
| G13 | Statistical-intelligence concepts missing in code | injury/rotation volatility, blowout distortion, team-total mismatches have no implementation | Planned intelligence incomplete |

## 2. Technical problems to resolve first

1. Restore safe access to `blm-stage-cpt` and verify its real state
   (`/home/ubuntu/blm`, branch `wip/ledger-step1`, dirty tree per prior audit).
2. Free disk space (approved reclaim candidates exist in
   `EC2_RECLAIM_PLAN_2026-12-20.md`) and repair the torn raw DB.
3. Restore collector (operator-gated) so clean data keeps flowing.
4. Complete the missing 90-day window counts and data-quality checks.
5. Resolve the uncommitted `peak_value_model.py` rewrite (owner of that change
   must finish tests or revert; do not overwrite it blindly).
6. Retrieve TCN checkpoints from EC2 and the untracked reasoner file into the
   repo (or record their location).
7. Rebuild `rag/blm_context.db` after consolidation.

## 3. Next five highest-priority actions

1. **Restore EC2 access and reconcile the two checkouts.** Establish the real
   git root, branch, and uncommitted work on `blm-stage-cpt`; do not merge or
   deploy without approval.
2. **Fix storage and the torn raw DB** (operator approval; need ≥80 GB free),
   then restart collection and confirm raw + clean rows persist.
3. **Finish the 90-day data-readiness audit**: write
   `BLM_90_DAY_WINDOW_COUNTS.md`, add market-line validity, duplicate, replay,
   clock and provenance checks; tag post-2026-12-18 rows as partial provenance.
4. **Evaluate Opportunity Engine v1 on the real window** with chronological
   splits, and produce the missing backtest, selective-intelligence and
   historical-discovery reports — including ROI/CLV on the settled subset with
   explicit coverage caveats.
5. **Consolidate research branches and artefacts**: merge the two research
   branches, deduplicate the logistic models, repair the corrupt handover doc,
   and record every disposition in `BLM_RESEARCH_CONSOLIDATION.md`.

## 4. What not to do yet

- Do not train expensive LLM models.
- Do not retrain peak/runmin models without a specific research justification.
- Do not promote any model (all remain AWAITING_QA / research only).
- Do not tune thresholds on the final test set or report accuracy as ROI.
- Do not delete databases, branches, tests, or historical experiment results.
- Do not change betting limits, kill switch, alert rule, or weights.
