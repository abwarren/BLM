# BLM C-Series Out-of-Sample Report — 2026-12-29
**Scope:** LOCAL ONLY. Research-only. No production changes.
**Mode:** read-only. No model training. No DB write.

## 1. Evaluated strategies
- baseline_70: existing 70% UNDER entry (no fingerprint filter).
- C2: baseline_70 + C2 deceleration filter (recent_pace_3m - actual_pts_per_min <= -0.5).
C1/C3/C5/R2 are not evaluable on the clean DB (need competition pace + Q3 refs).

## 2. Results
| Strategy | Candidates | Accepted | Rejected | Verified | Win rate | ROI % | Avg CLV | n |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline_70 | 5863 | 2829 | 3034 | 0 | None | None | None | 0 |
| C2 | 5863 | 1819 | 4044 | 0 | None | None | None | 0 |

## 3. Stop condition
Test split has 0 independently verified raw final outcomes.
Status: **EXISTING STRATEGIES INVENTORIED AND FROZEN — PROFITABILITY NOT SCORABLE**.
Blocker: INDEPENDENT RAW OUTCOME RECOVERY AND VERIFICATION REQUIRED.

## 4. Files
- Inventory: `docs/analysis/BLM_C_SERIES_PACE_STRATEGY_INVENTORY.md`
- Frozen configs: `analysis/c_series_frozen_configs.json`
- Results: `analysis/c_series_experiment_results.json`
- Ledger: `analysis/c_series_opportunity_ledger.csv`
