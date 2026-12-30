# BLM — C-Series Expanded Validation

**Date:** 30 December 2026
**Mode:** research only, local, read-only.
**Rule:** no production change, no strategy/threshold change, no model
training, no database write or repair, no EC2 access.
**Evidence labels:** `LOCAL VERIFIED` reads; outcome results are
`LOCAL` (clean final totals) or `LOCAL VERIFIED` (strict raw-verified
subset). All verified outcomes are in the train split.

**Script:**
`blm_v4/anticipatory_opportunity/c_series_full_database_validation.py`
**Machine-readable outputs:**
- `analysis/c_series_expanded_validation_2026-12-30.json`
- `analysis/c_series_clean_boundary_games_2026-12-30.csv`
- `analysis/c_series_metrics_inventory_2026-12-30.json`

---

## 1. What was tested

- Database: `blm_metrics_clean.db` (read-only), 86,328 unique canonical
  cities? no — unique canonical **games** (`base_game_id`), 2026-09-05 ..
  2026-12-24.
- Boundary: first 75% eligible row per game (same selection as historical).
- Outcomes:
  - clean `clean_games.final_total` (164 boundary games; not independently
    raw-verified; `FINAL` 158, `UNKNOWN` 6);
  - strict raw-verified `verified_raw_ok_agree` (90 games; all train split).
- Chronological split assigned by the boundary row's `captured_at`. All
  observations of one game stay in one split (game-level grouping):
  - **train:** `< 2026-12-03T19:12:00Z`
  - **validation:** `2026-12-03T19:12:00Z` .. `< 2026-12-12T04:48:00Z`
  - **test:** `2026-12-12T04:48:00Z` .. `<= 2026-12-18T09:42:39Z`
  - **post-cutoff:** `> 2026-12-18T09:42:39Z` (reported separately, not
    part of the pre-registered test period)
- Evaluable strategy: **C2 only**. C1/C3/C5/R2 and the production trigger
  condition require per-competition league/Q3 references that the clean DB
  does not store. They are marked NOT EVALUABLE, not approximated.
- Outcome definition: UNDER classification (`final_total < boundary line`).
  For the verified subset, flat 1-unit ROI at the boundary entry
  `under_price`.

---

## 2. Chronological split results (C2, clean final_total subset)

| Split | Boundary games | C2 TRUE | C2 FALSE | C2 UNAVAIL | Outcomes available | Baseline UNDER (95% CI) | C2 TRUE with outcome | C2 UNDER (95% CI) | Precision | Recall | Diff vs baseline | Two-proportion p |
|---|---:|---:|---:|---:|---:|---|---:|---|---:|---:|---:|---:|
| **train** | 64,548 | 40,534 | 23,256 | 758 | 149 | 74/149 = 49.66% (41.7-57.6%) | 64 | 32/64 = 50.00% (38.1-61.9%) | 50.0% | 43.2% | +0.34 pp | 0.964 |
| **validation** | 7,911 | 5,478 | 2,399 | 34 | 6 | 1/6 = 16.67% (3.0-56.4%) | 4 | 0/4 = 0.00% (0.0-49.0%) | 0.0% | 0.0% | -16.67 pp | 0.389 |
| **test** | 5,635 | 3,889 | 1,734 | 12 | 7 | 3/7 = 42.86% (15.8-75.0%) | 4 | 2/4 = 50.00% (15.0-85.0%) | 50.0% | 66.7% | +7.14 pp | 0.819 |
| post_cutoff (not test) | 2,107 | 1,317 | 613 | 177 | 2 | 1/2 = 50.00% (9.5-90.5%) | 2 | 1/2 = 50.00% (9.5-90.5%) | 50.0% | 100% | 0.00 pp | 1.000 |

Key points:
- Only 149 train, 6 validation and 7 test boundary games have a clean
  final total. The validation and test outcome samples are far too small
  to validate any strategy.
- **Strict verified test settlements: 0.** The test-split outcome figures
  above come from unverified clean final totals. They are context only and
  are not a valid out-of-sample profitability result.
- In the train outcome sample, C2 under-rate is 50.00% vs baseline 49.66%
  (difference +0.34 pp, p=0.964). There is no classification edge here.
- Perfect/near-perfect numbers would be meaningless at n=4-7; no claim is
  made from validation/test cells.

### 2.1 By provider

| Provider | Boundary games | C2 TRUE | Outcomes available | Baseline UNDER | C2 TRUE with outcome | C2 UNDER | Precision | Recall | p |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| BETUAL_NBA | 77,684 | 50,279 | 21 | 8/21 = 38.10% | 14 | 4/14 = 28.57% | 28.6% | 50.0% | 0.561 |
| CYBER_2K26 | 2,517 | 939 | 143 | 71/143 = 49.65% | 60 | 31/60 = 51.67% | 51.7% | 43.7% | 0.793 |

### 2.2 By month

| Month | Boundary games | C2 TRUE | Outcomes available | Baseline UNDER | C2 TRUE with outcome | C2 UNDER | p |
|---|---:|---:|---:|---:|---:|---:|---:|
| 2026-09 | 19,125 | 9,905 | 0 | n/a | 0 | n/a | n/a |
| 2026-10 | 18,266 | 12,428 | 75 | 41/75 = 54.67% | 34 | 18/34 = 52.94% | 0.867 |
| 2026-11 | 24,688 | 16,693 | 68 | 32/68 = 47.06% | 28 | 13/28 = 46.43% | 0.955 |
| 2026-12 | 18,122 | 12,192 | 21 | 6/21 = 28.57% | 12 | 4/12 = 33.33% | 0.775 |

### 2.3 By progress band at the 75% boundary

| Progress band | Boundary games | C2 TRUE | Outcomes available | Baseline UNDER | C2 TRUE with outcome | C2 UNDER | p |
|---|---:|---:|---:|---:|---:|---:|---:|
| 75-80% | 67,937 | 45,362 | 157 | 75/157 = 47.77% | 71 | 34/71 = 47.89% | 0.987 |
| 80-85% | 6,725 | 3,401 | 3 | 2/3 = 66.67% | 2 | 1/2 = 50.00% | 0.709 |
| 85-90% | 3,145 | 1,418 | 2 | 0/2 = 0.00% | 1 | 0/1 = 0.00% | n/a |
| 90-100% | 2,394 | 1,037 | 2 | 2/2 = 100.00% | 0 | n/a | n/a |

---

## 3. Strict raw-verified subset at the 75% boundary

All verified games are in the **train** split. Flat 1-unit stake at the
boundary entry `under_price`; no pushes in this subset.

| Population | n | W / L | Win rate (95% CI) | Avg under price | ROI (95% CI) | Profit units |
|---|---:|---:|---|---:|---|---:|
| All strict verified with entry price | 90 | 52 / 38 | 57.78% (49.9-69.9%) | 1.889 | **+9.18%** (-10.3 to +28.6) | +8.26 |
| C2 TRUE strict verified | 45 | 24 / 21 | 53.33% (43.6-71.6%) | 1.911 | **+2.71%** (-25.7 to +31.2) | +1.22 |

- Both ROI confidence intervals cross zero.
- C2's verified win rate (53.33%) is **lower** than the verified baseline
  (57.78%) in the same train population.
- Test-split verified settlements: **0**. Out-of-sample profitability is
  **NOT EVALUABLE**.
- These figures are the same in-sample train population analysed in
  `docs/analysis/BLM_C_SERIES_FALSE_POSITIVE_RECONCILIATION.md` (the earlier
  report used 89 of the 90 verified games because one lacked an entry price
  at the 70% entry point; the 75% boundary entry price exists for all 90).

---

## 4. Does the historical result survive the larger sample?

- **Historical C-series classification rates** (C1 88.24%, C2 74.77%,
  C3 72.79%, C5 76.70%, R2 78.16%) came from 281 in-sample production
  triggers with unverified clean final totals and no odds.
- **On the larger clean database**, only C2 can be evaluated. On the subset
  with clean final totals, C2 does **not** beat the boundary baseline:
  - full clean-final sample: C2 47.30% (35/74) vs baseline 48.17% (79/164);
  - train outcomes: C2 50.00% (32/64) vs baseline 49.66% (74/149);
  - verified train: C2 53.33% (24/45) vs verified baseline 57.78%
    (52/90), ROI +2.71% with CI crossing zero.
- The smaller verification sample is also limited by raw DB integrity:
  the raw DB is malformed and only 90 strict-verified settlements are
  readable; all are in train.
- Therefore the historical classification rates do **not** survive as a
  demonstrated out-of-sample edge. C2 has no verified out-of-sample
  support. C1/C3/C5/R2 cannot be evaluated on the larger database, so
  their historical rates are unconfirmed and remain in-sample discovery
  observations.
- The only positive larger-sample evidence is historical **line-CLV** tilt
  for C3/C5/R2 (in-sample, median zero, not better price CLV than control,
  no odds/OOS). It is not a profitability claim.

**Strongest independently supported signal:** **none.** No C-series
strategy has independently verified out-of-sample profitability. On the
available larger sample C2 shows no classification edge; C3/C5/R2 have
only an in-sample line-movement tilt and cannot be tested on the full clean
DB without the missing per-competition references.

---

## 5. Existing metrics inventory (summary)

Full machine-readable inventory:
`analysis/c_series_metrics_inventory_2026-12-30.json`.

| Metric | Source | Available at trigger? | Used by | Consistent on large sample? |
|---|---|---|---|---|
| Required pace | `clean_projections.required_pts_per_min` | yes | C1, C3, C5 + base alert | yes |
| Actual pace | `clean_projections.actual_pts_per_min` | yes | C2 + base alert | yes |
| League-average pace (per competition, point-in-time) | not stored in clean DB | **no** | C1, C3, C5 + base trigger | **no** |
| `req_ratio` | derived | yes | C1, C3, C5 | no (needs league ref) |
| `recent_pace_3m` | `clean_projections` | yes | C2 | yes |
| `recent3_minus_act` | derived | yes | C2 | yes |
| Q3 pace (points/min) | Q1-Q3 snapshot segment ends | yes (partial coverage) | C3, C5, R2 | partial (reference missing) |
| `q3_league_avg` | not stored in clean DB | **no** | C3, C5, R2 | **no** |
| `q3_ratio` | derived | yes | C3, C5, R2 | no (needs Q3 ref) |
| Live total line | `clean_projections` / `clean_observations` / `clean_market_observations` | yes | base alert, CLV | yes |
| Opening line | historical CSV; clean market timeline | yes | historical feature, not frozen C-series | partial |
| Closing line / closing odds | not stored as authoritative closing; FP dataset / last observed clean timeline | **no** (true closing) | CLV only | partial |
| Under/over prices | `clean_observations` / `clean_market_observations` | yes | ROI / price CLV | partial (entry price common; true closing absent) |
| Market fair difference | `clean_projections.projection_vs_live_line` | yes | not in frozen C-series | yes |
| Z-score | `clean_observations.z_score`, `deviation_residuals` | yes | not in frozen C-series | partial (table exists) |
| Pace acceleration | `clean_projections.pace_acceleration` | yes | not in frozen C-series | yes |
| Recent pace 1m/2m/5m | `clean_projections` | yes | explored, not frozen C-series | yes |
| Pace difference | `clean_observations.pace_difference` | yes | not in frozen C-series | yes |
| Required/actual ratio | `clean_projections.required_to_actual_ratio` | yes | not in frozen C-series | yes |
| Projected final / fair total | `clean_projections` / `clean_observations` | yes | not in frozen C-series | yes |
| Progress %, current total, remaining minutes | `clean_projections` / `clean_observations` | yes | boundary + required pace | yes |
| Trajectory state | `clean_projections.trajectory_state` | yes | not in frozen C-series | yes |
| Score differential | historical CSV; snapshots/results | yes | R4/R6 historical only | partial |
| Final total / outcome | historical dataset; `clean_games.final_total` (164); verified 90 | **no** | outcome label only | **no** |

Which metrics appear most useful for explaining successful and unsuccessful
C-series triggers? Based on the evidence in this investigation:
1. **Post-trigger line movement** is the strongest in-sample correlate of
   the final result (favourable line move: 72/81 UNDER; unfavourable:
   22/79 UNDER), but it is not available at the trigger and is therefore
   not usable as a trigger filter.
2. At trigger time, the q3_ratio / req_ratio family (C3, C5, R2) has the
   clearest **in-sample line-CLV** tilt. C2's recent deceleration metric
   does not beat the baseline on classification in the verified/larger
   sample.
3. Earlier false-positive elimination found exploratory in-sample signal
   in `pace_acceleration`, `under_price`, `recent_pace_3m` and their
   interactions, but those scans were in-sample, multiple-tested and
   discarded large amounts of profit. No trigger-time metric has verified
   out-of-sample support. `z_score >= 0` actually lowered C2 ROI in that
   analysis, and `market_fair_difference`, opening line, market movement
   velocity etc. are not part of the frozen C-series and have not been
   validated as improvements.

---

## 6. Final answers

1. **Which C-series strategy has the strongest independently supported
   signal?** None. C2 is the only strategy evaluable on the larger clean
   DB and shows no classification edge; C3/C5/R2 have only in-sample
   line-CLV tilt and cannot be tested on the full DB. C1 is very small.
2. **Do the original historical results survive a much larger sample?**
   No demonstrated survival. C2's larger/verified classification rates
   are at or below baseline. C1/C3/C5/R2 cannot be tested on the larger
   database.
3. **Does performance survive chronological out-of-sample testing?** **No
   valid test is possible yet:** 0 strict-verified settlements in the test
   split; only 7 unverified clean final totals exist there. Profitability
   is NOT EVALUABLE.
4. **What information is missing for actual betting profitability?**
   Independently verified final scores for most games (raw DB malformed;
   only 90 verified, all train), true closing line and closing odds, and
   complete entry-price / stake data. Without them, ROI cannot be
   calculated on the larger or out-of-sample populations.
5. **Are the newer false-positive filters improving the original
   C-series, or measuring a different population?** They are measuring a
   different, smaller population (0 common games); they do not show an
   improvement to the original C-series (see the reconciliation report).
