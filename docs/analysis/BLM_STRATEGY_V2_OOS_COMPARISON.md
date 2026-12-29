# BLM Strategy V2 — OOS Comparison

**Scope:** LOCAL ONLY. Research-only. No production changes.

## 1. Strategy V2 (analysis/strategy_v2_experiment_results.json)

| Config | Candidates | Accepted | Rejected | Verified | Win rate | ROI % | Avg CLV | n profit |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline (70%) | 5,863 | 2,829 | 3,034 | 0 | n/a | n/a | n/a | 0 |
| A (75%) | 5,863 | 3,336 | 2,527 | 0 | n/a | n/a | n/a | 0 |
| B (80%) | 5,863 | 4,186 | 1,677 | 0 | n/a | n/a | n/a | 0 |
| C (85%) | 5,863 | 4,525 | 1,338 | 0 | n/a | n/a | n/a | 0 |
| D (pace+market) | 5,863 | 165 | 5,698 | 0 | n/a | n/a | n/a | 0 |
| E (high-conf) | 5,863 | 130 | 5,733 | 0 | n/a | n/a | n/a | 0 |

## 2. C-series (analysis/c_series_experiment_results.json)

| Config | Candidates | Accepted | Rejected | Verified |
|---|---:|---:|---:|---:|
| baseline_70 | 5,863 | 2,829 | 3,034 | 0 |
| C2 (deceleration) | 5,863 | 1,819 | 4,044 | 0 |

C1/C3/C5/R2 not evaluable on clean DB (data gaps).

## 3. Combination audit (analysis/c_series_combination_audit_results.json)

| Config | Candidates | Accepted | Rejected | Verified |
|---|---:|---:|---:|---:|
| baseline_70 | 5,863 | 2,829 | 3,034 | 0 |
| alert_75 | 5,863 | 637 | 5,226 | 0 |
| C1 | 5,863 | 0 | 5,863 | 0 |
| C2 | 5,863 | 1,819 | 4,044 | 0 |
| C1_AND_C2 | 5,863 | 0 | 5,863 | 0 |

## 4. In-sample reference (train split, 90 verified games)

Overall 156 games: 47.4% win rate, -11.47% ROI. CYBER -8.37% (n=137),
BETUAL -36.47% (n=19). Verified-raw-only 90 games: 55.1% win rate, +3.63% ROI
(in-sample only, not a held-out claim).

## 5. Overlap

C2 selects a subset of baseline (1,819 of 2,829). C1 unavailable for all base
entries. Combinations involving C1 cannot be scored. No combination has been
shown to improve on baseline in verified terms (0 verified outcomes).

## 6. Provider

CYBER: 86 verified train games. BETUAL: 4 verified. Test split dominated by
BETUAL (5,707 of 5,863). Provider robustness not assessable on test split.

## 7. Conclusion

All configurations: 0 verified settled accepted opportunities on the test split.
ROI, win rate, CLV not computable. Status: NOT SCORABLE.
"""