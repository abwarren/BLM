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

## 2b. V2 reconstruction update (2026-12-29, local only)

See `BLM_SETTLEMENT_RECONSTRUCTION_V2.md`:

- G18 — All 64 rejected settlement links classified (40 missing/unreadable raw,
  20 incorrect raw state, 4 score disagreement); only 10 are immediately
  recoverable candidates. Raw recovery blocked by free space (14 G < 80 G).
- G19 — BETUAL_NBA market failure starts 2026-12-02 and persists (86.9–96.3%
  missing daily); root cause evidence points to torn raw DB + Betual
  event-view capture; exact upstream trigger INFERRED.
- G20 — Stale rows affect 9,303 games (8,846 BETUAL, 457 CYBER). A
  fail-closed eligibility gate and read-only research pipeline now refuse
  stale/invalid market rows for OE research (2026-12-29; see
  `BLM_OPPORTUNITY_ENGINE_V1_LOCAL_PIPELINE.md`). `train.py` still does not
  use the gate. No prediction ledger exists (`blm_historical.predictions` = 0
  rows).
- G21 — Post-cutoff tail: 2,185 VALID PARTIAL PROVENANCE, 1 INVALID; keep
  excluded from trusted data.
- Gates: Gate 1 NO-GO, Gate 2 CONDITIONAL GO, Gate 3 NO-GO, Gate 4 NO-GO.

## 2a. Settlement readiness update (2026-12-29)

See `BLM_SETTLEMENT_READINESS_AUDIT_V1.md`. New gaps confirmed by evidence:

- G14 — Settlement link stalled: raw-readable OK results exist for 40,319
  window games, but clean `final_total` exists for only 164; strict
  trustworthy prediction-to-settlement sample = 90 games (3 BETUAL, 87 CYBER).
- G15 — BETUAL_NBA market-line collapse from 2026-12-02: 85–96% of daily
  BETUAL projection rows lack a live line to window end (CYBER ~1.7%).
- G16 — Clean-vs-raw total disagreement: 16 of 121 overlap cases fail the
  link; raw `game_results` full scan is malformed and `result_reconciliation`
  is unreadable in chunked reads.
- G17 — Post-cutoff provenance: 2,186 games after 2026-12-18T09:42:39Z with
  no raw parent; exclude until raw DB is repaired.

**Decision:** NO-GO for profitability training / settlement-based evaluation;
CONDITIONAL GO for research using pre-cutoff `VALID` observations and `LIVE`
market lines only.

## 3. Next five highest-priority actions

1. **Restore EC2 access and reconcile the two checkouts.** Establish the real
   git root, branch, and uncommitted work on `blm-stage-cpt`; do not merge or
   deploy without approval.
2. **Fix storage and the torn raw DB** (operator approval; need ≥80 GB free),
   then re-link settlement for the ~40.3k raw-OK window games and confirm raw
   + clean rows persist.
3. **Fix BETUAL_NBA market-line capture** (regression starts on 2026-12-02)
   and measure daily missing rate after the fix.
4. **Re-run the Settlement Readiness audit on the repaired remote environment**
   and issue a new GO / NO-GO with the S0–S5 funnel per cohort.
5. **Evaluate Opportunity Engine v1 only on filtered rows** (pre-cutoff,
   `VALID` observations, `LIVE` market lines) and produce the missing
   backtest, selective-intelligence and historical-discovery reports with
   explicit coverage caveats — no profitability claims.
6. **Consolidate research branches and artefacts**: merge the two research
   branches, deduplicate the logistic models, repair the corrupt handover doc,
   and record every disposition in `BLM_RESEARCH_CONSOLIDATION.md`.

## 4. What not to do yet

- Do not train expensive LLM models.
- Do not retrain peak/runmin models without a specific research justification.
- Do not promote any model (all remain AWAITING_QA / research only).
- Do not tune thresholds on the final test set or report accuracy as ROI.
- Do not delete databases, branches, tests, or historical experiment results.
- Do not change betting limits, kill switch, alert rule, or weights.
