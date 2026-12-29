# BLM Strategy V2 Out-of-Sample Report — 2026-12-29
**Scope:** LOCAL ONLY. Research-only. No production changes.
**Mode:** read-only. No model training. No DB write.

## 1. Configs
- baseline: Existing UNDER 70% (progress>=70.0, filters={})
- A: UNDER 75% (progress>=75.0, filters={})
- B: UNDER 80% (progress>=80.0, filters={})
- C: UNDER 85% (progress>=85.0, filters={})
- D: Market and pace filters (progress>=70.0, filters={'pace_difference_max': 0.0, 'market_fair_difference_max': -5.0, 'market_age_max_seconds': 300, 'market_status_in': ['LIVE']})
- E: Combined high-confidence (progress>=75.0, filters={'pace_difference_max': 0.0, 'market_fair_difference_max': -5.0, 'market_age_max_seconds': 300, 'market_status_in': ['LIVE'], 'under_price_max': 2.0})

## 2. Results by config
| Config | Candidates | Accepted | Rejected | Verified | Win rate | ROI % | Avg CLV | n profit |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline | 5863 | 2829 | 3034 | 0 | None | None | None | 0 |
| A | 5863 | 3336 | 2527 | 0 | None | None | None | 0 |
| B | 5863 | 4186 | 1677 | 0 | None | None | None | 0 |
| C | 5863 | 4525 | 1338 | 0 | None | None | None | 0 |
| D | 5863 | 165 | 5698 | 0 | None | None | None | 0 |
| E | 5863 | 130 | 5733 | 0 | None | None | None | 0 |

## 3. Stop condition
Test split has 0 independently verified raw final outcomes.
Status: **PIPELINE READY — TEST SPLIT NOT SCORABLE**.
Blocker: **INDEPENDENT RAW OUTCOME RECOVERY AND VERIFICATION REQUIRED**.
No ROI, win rate or CLV claim is made. Rejected and accepted opportunities are recorded in the ledger to prevent selection bias.

## 4. Success gate
- Minimum 200 verified accepted: NOT MET (0).
- ROI CI width <= 10pp: NOT APPLICABLE (no verified outcomes).
- Positive CLV: NOT SCORABLE.
- Provider robustness: NOT SCORABLE.
- Segment robustness: NOT SCORABLE.
- Leakage audit: entry uses only entry-time fields; no closing price, settlement or future observations in entry decision.

## 5. Conclusion
Strategy V2 pipeline is implemented and frozen. Profitability cannot be scored on the test split until independently verified outcomes exist. The next blocker is raw DB repair / outcome verification, not model accuracy.

## 6. Files
- Spec: `docs/analysis/BLM_STRATEGY_V2_EXPERIMENT_SPEC.md`
- Configs: `analysis/strategy_v2_frozen_configs.json`
- Results: `analysis/strategy_v2_experiment_results.json`
- Ledger: `analysis/strategy_v2_opportunity_ledger.csv`
- Verified: `analysis/strategy_v2_verified_results.json`
- Unverified: `analysis/strategy_v2_unverified_results.json`
