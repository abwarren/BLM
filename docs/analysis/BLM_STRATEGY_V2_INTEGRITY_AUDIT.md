# BLM Strategy V2 — Integrity and Reproducibility Audit

**Scope:** LOCAL ONLY. Research/audit. No production changes, no DB writes.
**Audit date:** 2026-12-29. **Commit audited:** 7231dc2 (branch fix/persistence-drop-window-2026-11-23).

## 1. Deliverables verification

All ten required deliverables exist at 7231dc2:
- docs/analysis/BLM_STRATEGY_V2_ARCHITECTURE_AUDIT.md — OK
- docs/analysis/BLM_C_SERIES_FINGERPRINT_INVENTORY.md — OK
- docs/analysis/BLM_STRATEGY_V2_FROZEN_CONFIGURATIONS.md — OK
- docs/analysis/BLM_STRATEGY_V2_DATA_QUALITY_AUDIT.md — OK
- docs/analysis/BLM_STRATEGY_V2_OOS_COMPARISON.md — OK
- docs/analysis/BLM_STRATEGY_V2_FINAL_FINDINGS.md — OK
- analysis/strategy_v2_configurations.json — OK
- analysis/strategy_v2_opportunity_dataset.csv — OK
- analysis/strategy_v2_results.json — OK (rebuilt; see §2)
- analysis/strategy_v2_overlap_matrix.csv — OK (rebuilt; see §3)

## 2. strategy_v2_results.json contents

The file now contains three sections: strategy_v2 (6 configs), c_series (2 configs),
combination_audit (5 configs). Each has candidates, accepted, rejected, verified
counts (all 0 verified), win_rate/roi/clv null where no verified bets.

Integrity issue found and fixed: the earlier committed copy of
strategy_v2_results.json contained only "baseline" under strategy_v2, while
the ledger contained baseline+A+B+C+D+E. Root cause: the combined file was
built from a stale partial results file. Rebuilt from the now-complete
strategy_v2_experiment_results.json (verified byte-for-byte equal frozen configs).
Accepted counts now match the ledger exactly: baseline 2829, A 3336, B 4186,
C 4525, D 165, E 130.

## 3. Overlap matrix

Rebuilt from c_series_combination_audit_ledger.csv using the "decision" field
(value ACCEPT). Strategies: baseline_70 (2829), alert_75 (637), C2 (1819),
C1 (0), C1_AND_C2 (0). C1 unavailable for all base entries. Overlap:
baseline_70 ∩ C2 = 1819 (C2 is a strict subset); baseline_70 ∩ alert_75 = 637.

## 4. C1/C3/C5/R2 reconciliation against source code

Source: blm_v4/live_analytics/under_fingerprints.py.
- C1: 1.10 <= req_ratio < 1.20 (lower inclusive, upper exclusive). Matches inventory. UNAVAILABLE if operands missing.
- C2: recent_pace_3m - actual_pts_per_min <= -0.5 (inclusive). Matches.
- C3: req_ratio > 1.04 AND q3_ratio < 1.00 (conjunction, UNAVAILABLE if any leg missing). Matches (REQUIRED_MARGIN=1.04).
- C5: req_ratio > 1.10 AND q3_ratio < 1.00. Matches.
- R2: q3_ratio < 0.90 (strict). Matches.
Fingerprints are enrichment labels on the production under_alert_state, not
independent alerts. C4 and C6 retired; R1 excluded (verified absent from
FINGERPRINT_KEYS). All consistent with inventory doc.

Data availability on clean DB: C1 unavailable for all test entries (league
average pace not stored). C3/C5/R2 not evaluable (Q3 references absent).
C2 evaluable (1819 accepted). Statuses consistent with data quality audit.

## 5. Frozen configuration hashes

No hash field exists in either frozen config file. Verification performed by
byte-for-byte equality: strategy_v2_frozen_configs.json == the frozen_configs
block embedded in strategy_v2_experiment_results.json. Result: EQUAL. The
configurations evaluated are identical to the frozen specification. Recommendation:
record a SHA-256 of each config file in a future change (not done here to
avoid touching frozen artifacts mid-audit).

## 6. ROI calculation verification

Formula (entry_price_roi_audit.py): win → profit = under_price - 1; loss → -1;
push → 0. ROI % = sum(profits)/n*100 (flat stake 1 unit). Verified against
the 156 settled games: overall 47.4% win rate, -11.47% ROI; CYBER (n=137)
48.9% / -8.37%; BETUAL (n=19) 35.3% / -36.47%. CLV +0.32 CYBER / -2.47
BETUAL. All match the published reports. The 90-game verified-raw subset
(+3.63% ROI, 55.1% win rate) is reported in the reconciliation report; per-bet
recomputation would require a raw scan and was not re-run in this audit.

All OOS configurations: 0 verified accepted bets → ROI/win rate/CLV null.
No profitability claim is supportable.

## 7. Test status

anticipatory_opportunity suite: 59 passed, 0 failed (run 2026-12-29).
git diff --check: clean.

## 8. Final internally consistent findings

- Pipeline works; outcomes unavailable. Status: NOT SCORABLE.
- No fingerprint has verified OOS profitability. C2 is the only evaluable one
  on clean data (1819 accepted, 0 verified).
- C1 unavailable for all base entries; C3/C5/R2 not evaluable (data gaps).
- In-sample: 156 games, -11.47% ROI; 90 verified-only +3.63% (in-sample,
  not held-out).
- No promotion, no production change, no DB write, EC2 not contacted.
- Blocker: raw DB recovery (80 GB needed, 14 GB free) + independent outcome
  verification for the test split.

## Git State
Branch: fix/persistence-drop-window-2026-11-23
Commit: 7231dc2 (pre-audit); audit changes uncommitted at time of writing.
Remote: git@github.com:abwarren/BLM.git
Push status: pending (will be pushed after commit)
Working tree: other agents' files untouched
Next agent should start from: docs/analysis/BLM_STRATEGY_V2_INTEGRITY_AUDIT.md
"""