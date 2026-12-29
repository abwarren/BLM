# BLM C-Series Combination Audit — 2026-12-29
**Scope:** LOCAL ONLY. Research-only. No production changes.
**Mode:** read-only. No model training. No DB write.

## 1. Evaluated combinations (computable subset)
- baseline_70: 70% UNDER entry, no fingerprint filter.
- alert_75: 75% progress entry (production alert benchmark).
- C1: baseline_70 + C1 (req_ratio in [1.10,1.20)). NOT evaluable: league-average pace
  is unavailable for these games in the raw DB (c1_unavailable for all base entries).
- C2: baseline_70 + C2 (recent_pace_3m - actual <= -0.5).
- C1_AND_C2: baseline_70 + both.
C3/C5/R2 and their combinations are NOT evaluable: require Q3 pace references
not present in the clean DB.

## 2. Results
| Strategy | Candidates | Accepted | Rejected | Verified | Win rate | ROI % | Avg CLV | n |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline_70 | 5863 | 2829 | 3034 | 0 | None | None | None | 0 |
| alert_75 | 5863 | 637 | 5226 | 0 | None | None | None | 0 |
| C1 | 5863 | 0 | 5863 | 0 | None | None | None | 0 |
| C2 | 5863 | 1819 | 4044 | 0 | None | None | None | 0 |
| C1_AND_C2 | 5863 | 0 | 5863 | 0 | None | None | None | 0 |

## 3. Stop condition
Test split has 0 independently verified raw final outcomes.
Status: **EXISTING STRATEGIES INVENTORIED AND FROZEN — PROFITABILITY NOT SCORABLE**.

## 4. Files
- Results: `analysis/c_series_combination_audit_results.json`
- Ledger: `analysis/c_series_combination_audit_ledger.csv`
