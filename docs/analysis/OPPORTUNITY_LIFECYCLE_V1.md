# Opportunity Lifecycle Manager — Step 1 (research only)
Research only. No production changes. No collector, executor or betting machine changes.
## States
CANDIDATE, CONFIRMED, ENTERED, EXPIRED, REJECTED, CANCELLED.
## Implementation
Module: `blm_v4/opportunity_lifecycle/` (manager.py, states.py, rules.py). Audit log: JSONL. Automated tests: /tmp/test_lifecycle.py (4 passed).
## Step 2 findings informing rules
Pre-drop pattern recognition found high base rates early in games and no strong single pattern. Model AUC 0.72-0.74 val/test with FPR ~0.40-0.45. Simple signals did not beat base rate. Therefore confirmation rules are conservative and mandatory; no single signal confirms.
## Simulation on V2 data (UNDER candidates)
created 1099, confirmed 577, rejected 505, expired 17, entered 577.
## Critical requirements
- Time-causal evidence only.
- Betual finals retained as outcome labels.
- No automatic model promotion.
- No production changes.
## Caveats
Simulation uses heuristic candidate creation and default rules; not a verified betting strategy. Requires out-of-sample validation.
