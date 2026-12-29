# BLM Master Status

**Date:** 2026-12-29
**Directive:** Consolidate all existing work — audit, validate, organise.
**Verdict:** All existing BLM research and operational components are now
catalogued. **No model is validated for production decisions. No model was
promoted. No data, database, service, test or betting rule was changed.**

## 1. What is operational

- **Core V4 decision-support code** in `blm_v4/` (collector, storage,
  projection, under-alert rule, fingerprints, Trap Meter signals, dashboard/API,
  betting engine and execution safety gates).
- **Production alert rule** unchanged: progress ≥ 75 and required pace >
  league average × 1.04 (strict).
- **Betting safety controls** unchanged: R2,000 per-bet cap, daily limits,
  balance, kill switch, idempotency, no blind retry, server-side authority.
  Betting config in `blm_betting.db` untouched (`unit_price=2.0`,
  `auto_betting_enabled=true`, cohort mode `STRENGTH`).
- **RAG retrieval tooling** (`rag/` FTS5; 456 files, 21,404 chunks) works
  without external dependencies.
- **Betting database** has real history: 1,758 execution rows, 1,573
  candidates, 4,090 audit rows.

## 2. What is research-only (not approved)

- Peak/Running-Minimum v1 and v2 models (AWAITING_QA).
- Peak Value four-target module (`blm_v4/peak_value_model.py`) — good value
  accuracy on a bounded probe, weak timing; no QA; no settlement validation.
- Peak 70–80 Band Recognition V1 — documented negative result (F1 0.099).
- TCN temporal package (`ml/tcn/`) — timing signal on 2,000 games; not
  validated at scale; dependencies not installed locally.
- Opportunity Engine v1 (`anticipatory_opportunity`, `ml/models/opportunity_engine_v1`)
  — trained on only 50 games; no evaluation report.
- High-confidence opportunity v1 (branch
  `research/high-confidence-opportunity-v1-ec2`); Second-Half Peak V1/V2 and
  Best UNDER V3 (branch `research/blm-3b-specialist`; reasoner outside git).
- LLM/RAG knowledge layer and training scaffold — specification only, no
  fine-tuning.
- All `analysis/` and `scripts/*_2026_*` one-off studies.

## 3. What is incomplete

- ~~90-day data-readiness audit: exact window counts missing~~ → written
  `docs/analysis/BLM_90_DAY_WINDOW_COUNTS.md` (2026-12-29): 69,179 window games,
  11.5M projections, 40.2% projection rows without a live line, 164 settled.
  Remaining window checks: score integrity, replay, per-class breakdown.
- Backtest, selective intelligence evaluation, historical opportunity discovery:
  all "not started" notes.
- High-confidence opportunity v2: no artefact found.
- Injury/rotation volatility, blowout distortion, team-total mismatches: no
  implementation found.
- Pattern catalogue, cohort/variance/lifecycle/ablation/decision-quality
  studies: not consolidated.
- ROI and CLV tracking for research models: not implemented.
- `docs/analysis/PEAK_RUNMIN_TECHNICAL_AUDIT_HANDOVER_2026-12-24.md` is
  corrupt (NUL bytes) and must be rewritten.

## 4. What is broken

- **EC2 unavailable from this session.** SSH to `blm-stage-cpt`
  (16.28.142.195:22) timed out; port 22 closed; AWS CLI credentials
  (`default`, `capetown`) return `InvalidClientTokenId` / `AuthFailure`.
  Public IP matches the SG allowlist (196.61.103.3/32), so the instance is
  likely stopped or its IP changed. **Only the local checkout was audited.**
- **Local collector and server are inactive** (last DB write 2026-12-25T01:57;
  port 2262 closed).
- **`blm_pokerbet.db` is torn** (raw snapshots stop 2026-12-18T09:42:39Z).
- **Disk 95% full** (13 GB free); DB repair needs ~80 GB.
- **Settlement sparse** (~164 `final_total` rows of ~90k clean games).
- **Uncommitted rewrite of `blm_v4/peak_value_model.py` breaks
  `tests/test_peak_value_model.py::test_predict_all_four_targets`**
  (returned keys differ from the committed test).
- **ML dependencies missing locally**: `torch`, `lightgbm`, `xgboost`;
  `ml/tcn/tests` fails at import; LightGBM/TCN artefacts are not reproducible
  on this host.
- **Full test suite is not green and did not complete.** It stalled at
  ~40% (≈950 of 2,376 tests) and was killed by timeout; 51 failures were seen
  in that portion. **Stall located:**
  `tests/test_forensic_relative_pace_freeze.py::test_eligibility_gate_2_5_is_inclusive_and_absolute`
  hangs when run alone. See `BLM_TESTING_AND_VALIDATION.md`.

## 5. What has been validated

- Inventory of code, branches, models, databases, services and docs (this audit).
- Commit history and divergence (0/0 vs origin branch; 46 behind / 209 ahead of
  `origin/main`).
- 58/59 targeted model tests pass; the one failure has a known cause.
- Database schemas and counts for all databases except `COUNT(*)` on the two
  largest tables.
- Prior performance numbers are recorded in reports; they were **not re-run**
  on the full population in this session.

## 6. What has NOT been validated

- Any model's predictive value on the full population with a clean holdout.
- Any model's profitability / ROI / CLV.
- The 90% profitable-decision objective (no evidence supports it yet).
- EC2 current state (unreachable: SSH timeout, port 22 closed, AWS CLI
  credentials invalid).
- Repaired raw-settlement integrity across the full window (raw DB torn).

## 6a. Settlement readiness (2026-12-29, local only)

- **V2 update (local only):** Gate 1 NO-GO · Gate 2 CONDITIONAL GO · Gate 3
  NO-GO · Gate 4 NO-GO. 64 rejected settlement links all classified; 2,186
  post-cutoff games classified (2,185 valid partial provenance, 1 invalid);
  92,584 stale rows across 9,303 games; BETUAL failure starts 2026-12-02.
  No training/evaluation authorized; raw DB recovery blocked by disk space
  (14 G free, need ≥80 G).
- **NO-GO** for profitability training and settlement-based evaluation;
  **CONDITIONAL GO** for research on filtered rows only.
- Strict trustworthy prediction-to-settlement sample: **90 games**
  (3 BETUAL_NBA, 87 CYBER_2K26); see the S0–S5 funnel in
  `BLM_SETTLEMENT_READINESS_AUDIT_V1.md`.
- Missing market lines (40.2%) come from a BETUAL_NBA collapse that starts on
  2026-12-02 (85–96% daily missing afterwards); CYBER is ~1.7%.
- 2,186 post-cutoff games have no raw parent; exclude until raw DB is repaired.

## 7. Strategic objective status

**90% profitable decisions among selected opportunities: NOT DEMONSTRATED.**
Measurement requires independently settled opportunities and odds. Settlement
currently covers ~0.2% of clean games, so no honest assessment is possible
until settlement coverage improves. `NO BET` remains a valid engine output.

## 8. What should happen next

See `BLM_GAPS_AND_RECOMMENDATIONS.md` §3. In order:

1. Restore EC2 access (instance state / IAM credentials) and reconcile the
   two checkouts safely.
2. Free disk and repair torn `blm_pokerbet.db` (operator approval).
3. Restore the collector and confirm raw + clean writes.
4. Complete settlement re-link after raw repair; then re-run
   `BLM_SETTLEMENT_READINESS_AUDIT_V1.md` on the remote environment.
5. Fix BETUAL_NBA market capture (regression on 2026-12-02).
6. Evaluate Opportunity Engine v1 only on filtered rows; no profitability
   claims until S5 is large and verified.
7. Consolidate research branches and deduplicate artefacts.

## 9. Deliverables index

| Document | Purpose |
|---|---|
| `BLM_MASTER_SYSTEM_INVENTORY.md` | Everything that exists and its state |
| `BLM_MODEL_PERFORMANCE_AUDIT.md` | Model metrics and their limits |
| `BLM_DATABASE_INVENTORY.md` | Databases, schemas, counts, quality |
| `BLM_RESEARCH_CONSOLIDATION.md` | Retain/improve/merge/retire dispositions |
| `BLM_UNIFIED_ARCHITECTURE.md` | Six-layer consolidated architecture |
| `BLM_TESTING_AND_VALIDATION.md` | Test results, failures, coverage gaps |
| `BLM_GAPS_AND_RECOMMENDATIONS.md` | Blockers and next five actions |
| `BLM_MASTER_STATUS.md` | This document |
| `BLM_90_DAY_WINDOW_COUNTS.md` | 90-day clean window counts (companion to readiness audit) |
| `BLM_SETTLEMENT_READINESS_AUDIT_V1.md` | Data-integrity & settlement-readiness audit; S0–S5 funnel; NO-GO / CONDITIONAL GO |
| `BLM_SETTLEMENT_RECONSTRUCTION_V2.md` | Local-only V2 reconstruction: 64 rejected links, post-cutoff classes, market failure, stale-games audit, provenance, 4-gate decision |

## 10. Git state (this session)

Branch: `fix/persistence-drop-window-2026-11-23`
Base commit: `32dc658`
Remote: `git@github.com:abwarren/BLM.git`
Push status: recorded in `STATUS.md` after commit
Working tree: other agents' 21 modified + 79 untracked entries left untouched
Files added by this session: the 8 documents in `docs/analysis/BLM_*.md`
listed above + this `STATUS.md` entry
