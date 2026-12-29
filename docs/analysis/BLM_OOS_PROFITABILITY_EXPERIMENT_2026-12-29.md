# Strict Out-of-Sample Profitability Experiment — 2026-12-29
**Scope:** LOCAL ONLY. EC2 unavailable.
**Mode:** read-only. No model expansion, no training, no DB write.

## 1. Frozen rules (locked before testing)
- Entry: first VALID observation with progress in [70.0, 90.0]% carrying a non-null market line.
- Bet direction: UNDER. Stake: 1.0 unit flat.
- Acceptance: under price in [1.7, 2.1], market status in {LIVE, STALE}.
- Settlement: independently verified raw final outcome (raw status OK and raw total == clean total).
- Cohort: test split only (2026-12-12T04:48:00Z .. 2026-12-18T09:42:39Z).

## 2. Sample
- Candidate games (test split): 5863
- Opportunities recorded (accepted + rejected): 5863
- Accepted: 2831; Rejected: 3032
- Rejected reasons: {'under_price_out_of_range': 2824, 'no_entry_price': 208}
- Accepted with verified outcome: 0
- Accepted but unverified: 2831

## 3. Result (verified outcomes only)
- **No accepted opportunity has an independently verified final outcome.**
- ROI, win rate, CLV and confidence intervals are **not computable** on this cohort.
- The experiment pipeline is implemented and frozen; it will produce numbers once raw repair or an independent result source supplies verified outcomes for held-out games.

## 4. Breakdown by classification (verified only)
- none.

## 5. Conclusion
The strict out-of-sample profitability experiment cannot be scored today: the test split has 0 CYBER and 7 BETUAL settled games, none with an independently verified raw final outcome. The pipeline (frozen rules, rejected+accepted recording, bootstrap CIs) is implemented and ready. The next blocker is raw DB repair or an independent result source, not model accuracy.

## 6. Files
- Spec/config: frozen in this script and report.
- Runner: `blm_v4/anticipatory_opportunity/oos_profitability_experiment.py`
- Output: `analysis/oos_profitability_experiment_2026-12-29.json`
