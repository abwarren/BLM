# BLM C-Series Fingerprint Inventory

**Scope:** LOCAL ONLY. Research-only. No production changes.

## Active fingerprints (FINGERPRINT_KEYS)

| Key | Exact condition (source code) | Thresholds/operators | Required inputs | Missing-data behaviour |
|---|---|---|---|---|
| C1 | 1.10 <= required_pts_per_min / league_average_pace < 1.20 | lower inclusive 1.10, upper exclusive 1.20 | required_pts_per_min, league_average_pace (competition-specific) | UNAVAILABLE (fail closed) |
| C2 | recent_pace_3m - actual_pts_per_min <= -0.5 | inclusive at -0.5 | recent_pace_3m, actual_pts_per_min | UNAVAILABLE if either missing |
| C3 | (required/league > 1.04) AND (q3_ratio < 1.00) | strict > and strict < | required_pts_per_min, league_average_pace, q3_ppm, q3_league_avg | UNAVAILABLE if any leg missing (conjunction) |
| C5 | (required/league > 1.10) AND (q3_ratio < 1.00) | strict > and strict < | required_pts_per_min, league_average_pace, q3_ppm, q3_league_avg | UNAVAILABLE if any leg missing |
| R2 | q3_ppm / q3_league_avg < 0.90 | strict < | q3_ppm, q3_league_avg | UNAVAILABLE |

## Retired / excluded

- C4 (C1 AND C2): retired composite, analysis-only.
- C6 (C2 AND q3_ratio < 1.00): retired composite, analysis-only.
- R1 (widened band [1.10,1.35)): excluded — below historical baseline (56.47% vs 59.71%).

## Evaluation timing

Fingerprints are evaluated at the UNDER alert context (point-in-time). They are
contextual labels, not independent alerts. Multiple fingerprints can apply to
one game. Fingerprint_count counts only TRUE.

## Historical performance claims (unverified)

From `analysis/oos_weekly_history.jsonl` (2026-09-21, settled triggers, read-only):
C1 N=17 (88.24%), C2 N=111 (74.77%), C3 N=147 (72.79%), C4 N=7 (100%),
C5 N=103 (76.70%), C6 N=75 (76.00%), R2 N=87 (78.16%).

These are historical rates, not independently verified profitability. Small samples.
Not reproduced on verified settlements. Not proof of profitability.

## Data dependencies

- C1/C3/C5/R2 require league_average_pace (competition-specific, from settled OK
  finals) and Q3 pace references (not stored in clean DB).
- C2 requires recent_pace_3m and actual_pts_per_min (available in clean_projections).

## Existing tests

`tests/test_under_fingerprints.py` — boundary values, fail-closed missing data,
no DB reads, R1 absence.

## Machine-readable

`analysis/c_series_frozen_configs.json`, `analysis/strategy_v2_configurations.json`.
"""