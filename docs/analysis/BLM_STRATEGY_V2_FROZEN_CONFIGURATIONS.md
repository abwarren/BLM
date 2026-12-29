# BLM Strategy V2 — Frozen Configurations

**Scope:** LOCAL ONLY. Research-only. No production changes.
**Freeze date:** 2026-12-29.

## Strategy V2 configurations (analysis/strategy_v2_frozen_configs.json)

| ID | Name | Entry progress | Filters |
|---|---|---|---|
| baseline | Existing UNDER 70% | >=70 | none |
| A | UNDER 75% | >=75 | none |
| B | UNDER 80% | >=80 | none |
| C | UNDER 85% | >=85 | none |
| D | Market and pace filters | >=70 | pace_difference <=0, market_fair_difference <=-5, market age <=300s, market status LIVE |
| E | Combined high-confidence | >=75 | D filters + under price <=2.00 |

Common: stake 1 unit flat, UNDER direction, under price 1.70-2.10 (base),
market status LIVE/STALE, entry progress max 90, market freshness 300s.

## C-series configurations (analysis/c_series_frozen_configs.json)

C1, C2, C3, C5, R2 (active fingerprints), C4, C6 (retired composites), R1 (excluded).
See BLM_C_SERIES_FINGERPRINT_INVENTORY.md for exact conditions.

## Combination audit configurations

baseline_70, alert_75, C1, C2, C1_AND_C2 (analysis/c_series_combination_audit_results.json).

## Frozen invariants

- Training cutoff: 2026-12-03T19:12:00Z.
- Test split: 2026-12-12T04:48:00Z .. 2026-12-18T09:42:39Z.
- Settlement: raw status OK and raw total == clean total (strict).
- Stake: 1 unit flat.
- No threshold changes after outcomes seen.

## Machine-readable

`analysis/strategy_v2_configurations.json` (this session's consolidated config file).
`analysis/strategy_v2_frozen_configs.json`, `analysis/c_series_frozen_configs.json`.
"""