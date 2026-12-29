# BLM C-Series Pace Strategy Inventory

**Execution mode:** LOCAL ONLY. Research-only. No production changes.

## 1. Phase 1 — Strategy inventory

The "C-series pace strategies" in this repository are the **historical
under-fingerprint conditions** implemented in `blm_v4/live_analytics/`.
They are enrichment labels on the UNDER alert, not standalone betting
strategies. The production alert decision remains `under_alert_state(...)`.

Implementation: `blm_v4/live_analytics/under_fingerprints.py`
(`evaluate_fingerprints`) and `blm_v4/live_analytics/fingerprint_c5.py`
(`fingerprint_c5`).

Active fingerprints (FINGERPRINT_KEYS): C1, C2, C3, C5, R2.
Retired composites (analysis-only): C4 (C1 AND C2), C6 (C2 AND q3<avg).
Explicitly excluded: R1 (widened band [1.10,1.35), below baseline).

### Exact definitions

| Key | Condition | Thresholds (frozen) |
|---|---|---|
| C1 | required_pts_per_min / league_average_pace in [1.10, 1.20) | min 1.10 inclusive, max 1.20 exclusive |
| C2 | recent_pace_3m - actual_pts_per_min <= -0.5 | inclusive at -0.5 |
| C3 | required_pts_per_min / league_average_pace > 1.04 AND q3_ppm / q3_league_avg < 1.00 | strict |
| C5 | required_pts_per_min / league_average_pace > 1.10 AND q3_ppm / q3_league_avg < 1.00 | strict |
| R2 | q3_ppm / q3_league_avg < 0.90 | strict |
| C4 | C1 AND C2 | retired composite |
| C6 | C2 AND q3_ratio < 1.00 | retired composite |
| R1 | required_pts_per_min / league_average_pace in [1.10, 1.35) | excluded (below baseline) |

### Data requirements

- C1/C3/C5/R2 need `league_average_pace` (competition-specific, from
  settled OK finals via `competition_pace.py`) and `q3_ppm`/`q3_league_avg`
  (Q3 pace reference).
- C2 needs `recent_pace_3m` and `actual_pts_per_min` (available in
  `clean_projections`).

### Existing tests

`tests/test_under_fingerprints.py` (boundary values, fail-closed missing
data, no DB reads, R1 absence).

### Data-quality dependencies

- `league_average_pace` is competition-specific (not global). The clean DB
  stores only classification (CYBER_2K26, BETUAL_NBA), not competition_slug,
  so per-competition league averages cannot be computed from clean data
  alone. They require the raw DB (games.competition_slug + game_results).
- `q3_ppm`/`q3_league_avg` are not stored in the clean DB at all.
- Therefore C1, C3, C5, R2 are **not evaluable** on the clean DB without
  reconstructing competition pace references and Q3 references point-in-time.
  C2 is evaluable from `clean_projections`.

### Historical results (read-only analysis, not production accuracy)

From `analysis/oos_weekly_history.jsonl` (2026-09-21, settled triggers):
C1 N=17 (88.24%), C2 N=111 (74.77%), C3 N=147 (72.79%),
C4 N=7 (100%, tiny), C5 N=103 (76.70%), C6 N=75 (76.00%),
R2 N=87 (78.16%).

## 2. Phase 2 — Freeze

Frozen configs: `analysis/c_series_frozen_configs.json`. No rule changes.

## 3. Phase 3 — Comparative evaluation

C2 is evaluated on the test split using `clean_projections.recent_pace_3m`
and `actual_pts_per_min`. C1/C3/C5/R2 are not evaluable on the clean DB
(missing competition pace and Q3 references). C4/C6 depend on C1/C2/Q3.

Because the test split has 0 independently verified raw finals, no
profitability (ROI/win rate) is scorable for any strategy. The evaluation
records candidate/accepted/rejected counts and unverified outcomes only.

## 4. Phase 4/5

No controlled improvements or promotions. Test split not scorable.

## Final status

`EXISTING STRATEGIES INVENTORIED AND FROZEN — PROFITABILITY NOT SCORABLE`
"""