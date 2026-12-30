# BLM — C-Series Forensic Reconstruction

**Date:** 30 December 2026
**Mode:** research only, local, read-only.
**Rule:** no production code change, no strategy/threshold change, no model
training, no database write or repair, no EC2 access.
**Evidence labels:** `LOCAL VERIFIED` for read-only calculations on local
files and the clean DB. All historical and filter results are in-sample.

**Reproducible script:**
`blm_v4/anticipatory_opportunity/c_series_forensic_reconstruction.py`
**Machine-readable outputs:**
- `analysis/c_series_forensic_definitions_2026-12-30.json`
- `analysis/c_series_per_game_triggers_2026-12-30.csv`
- `analysis/c_series_clv_market_movement_2026-12-30.json`
- `analysis/c_series_clv_per_game_2026-12-30.csv`

---

## 1. What exactly are C1, C2, C3, C5 and R2?

The C-series is a set of **labels (fingerprints)** attached to an existing
production UNDER alert. It is **not** a standalone betting system and it
does not create an alert by itself.

Frozen source of truth:
- `blm_v4/live_analytics/under_fingerprints.py` (all thresholds and
  three-state logic).
- `blm_v4/live_analytics/fingerprint_c5.py` (C5 threshold and Q3 reference).
- `blm_v4/live_analytics/under_alert.py` (`REQUIRED_MARGIN = 1.04`).

### 1.1 Frozen conditions

| Key | Exact condition | Threshold constants |
|---|---|---|
| **C1** | `1.10 <= required_pts_per_min / league_average_pace < 1.20` | lower inclusive, upper exclusive |
| **C2** | `recent_pace_3m - actual_pts_per_min <= -0.5` | inclusive |
| **C3** | `required/league_average_pace > 1.04` AND `q3_ppm/q3_league_avg < 1.00` | both strict |
| **C5** | `required/league_average_pace > 1.10` AND `q3_ppm/q3_league_avg < 1.00` | both strict |
| **R2** | `q3_ppm/q3_league_avg < 0.90` | strict |

These conditions were evaluated **on top of the production 75% UNDER-alert
trigger**:

- first `clean_projections` row per game with `progress_pct >= 75` and
  `< 100`, `status = VALID`, non-terminal;
- `actual_pts_per_min`, `required_pts_per_min` and `live_total_line` all
  present;
- production trigger: `actual_pts_per_min < league_average_pace` AND
  `required_pts_per_min > league_average_pace * 1.04` (strict);
- `league_average_pace` = point-in-time mean realized pace of settled-OK
  games of the **same competition** with `result_at` strictly before the
  trigger;
- CLEAN = the trigger line is fresh (`market_status LIVE`, market age
  <= 300 seconds).

Three-state semantics are fail-closed: `TRUE`, `FALSE` or `UNAVAILABLE`.
Missing data is never `TRUE`. A composite (C3/C5) is `UNAVAILABLE` if either
leg is unavailable.

### 1.2 Exact operands

| Operand | Calculation | Source |
|---|---|---|
| `required_pts_per_min` | `(live_total_line - current_total_points) / remaining_game_minutes` | `clean_projections` at trigger |
| `actual_pts_per_min` | `current_total_points / elapsed_game_minutes` | `clean_projections` at trigger |
| `league_average_pace` | mean realized pace of settled-OK games of the same competition strictly before trigger | `competition_pace` point-in-time reference |
| `recent_pace_3m` | trailing 3-minute scoring pace | `clean_projections.recent_pace_3m` |
| `q3_ppm` | `(Q3-end cumulative total - Q2-end cumulative total) / quarter_minutes` (12 minutes Cyber, 10 minutes other) | `snapshots` Q1-Q3 segment ends |
| `q3_league_avg` | point-in-time mean Q3 pace of settled-OK games of the same competition strictly before trigger | `fingerprint_c5.q3_pace_reference` |

### 1.3 Does each strategy use these inputs?

| Metric | C1 | C2 | C3 | C5 | R2 |
|---|---:|---:|---:|---:|---:|
| Required pace | yes | no | yes | yes | no |
| Actual pace | base trigger only | yes | base trigger only | base trigger only | base trigger only |
| League-average pace (point-in-time, same competition) | yes | no | yes | yes | no |
| Pace deviation | no | no | no | no | no |
| Recent pace (3-minute) | no | yes | no | no | no |
| Pace acceleration / deceleration | no | yes (deceleration via 3m minus actual) | no | no | no |
| Z-score | no | no | no | no | no |
| Mean / standard deviation / variance | league mean only | no | league mean / Q3 mean only | league mean / Q3 mean only | Q3 mean only |
| Market fair difference | no | no | no | no | no |
| Live total | base trigger only | no | base trigger only | base trigger only | base trigger only |
| Opening total | no | no | no | no | no |
| Closing total | no | no | no | no | no |
| Market movement | no | no | no | no | no |
| Other | `req_ratio` | `recent3_minus_act` | `req_ratio`, `q3_ratio` | `req_ratio`, `q3_ratio` | `q3_ratio` |

Important: the C-series conditions themselves do **not** use the opening
line, closing line, market movement, fair value, z-score or volatility.
Those were explored in the original discovery but are not part of the
frozen C-series conditions. The production alert base condition uses the
live total line to derive required pace.

### 1.4 Observation / sequence / timing / outcome

- **Single observation or sequence:** each game contributes one trigger
  instant (the first 75% boundary row). Multiple checkpoints from one game
  are never counted as independent games.
- **Progress threshold:** 75% boundary (`>=75%` and `<100%`). Q3 uses only
  Q1-Q3 scores, all available at or before the 75% boundary.
- **Final score / closing line / both:** neither is a trigger input. The
  final score is used **only as the outcome label**. Closing lines are never
  used by the C-series.
- **What a C-series "success" means:** the final game total is **lower than
  the frozen 75% trigger line** (`final_total < live_total_line`), i.e. an
  **UNDER classification**. It is **not** settled-bet profitability, not
  CLV success, not closing-line movement, and not a verified bet win. The
  historical source has **no entry odds and no stake**.

### 1.5 Source-code and data-lineage explanation

1. The 2026-09-21 discovery script
   (`scripts/analyze_under_vs_over_patterns_2026-09-21.py`) built one 75%
   boundary signal per settled-OK game from `blm_pokerdb` and the clean DB,
   evaluated candidate conditions C1-C6, and wrote
   `analysis/under_over_feature_dataset_2026-09-21.csv`.
2. `scripts/oos_weekly_rolling_2026-09-21.py` loaded that CSV plus the
   forward `shadow_fingerprints_75.jsonl`, last-wins per
   `(game_id, captured_at)`, and evaluated pre-registered rules C1-C6 and
   R1-R8. Its append-only history is
   `analysis/oos_weekly_history.jsonl`; the last record matches the quoted
   figures.
3. The production fingerprint layer (`under_fingerprints.py`) froze exactly
   those conditions and thresholds. C4/C6 are absent from the production
   layer; R1 is deliberately excluded because its widened `[1.10, 1.35)`
   band measured below baseline in discovery.
4. C2 was restored as a recorded, non-gating fingerprint on 2026-10-04. The
   fingerprint layer itself opens no database and reads only the operands
   supplied by the alert and point-in-time references.

---

## 2. Independent reconstruction of the historical results

### 2.1 Source lineage

| Item | Count / value |
|---|---:|
| CSV rows (tier 75) | 10,796 |
| Shadow JSONL lines | 10,818 |
| Resolved unique records `(gid, captured_at)` | 10,819 |
| JSONL-only records | 23 (11 of them are CLEAN triggers, all UNDER) |
| All triggers | 521 |
| CLEAN triggers | 281 |
| Settled CLEAN triggers used for quoted figures | 281 |
| Unique games in the 281 set | 281 |
| Duplicate game identifiers | 0 |
| Excluded non-trigger boundary rows | 10,298 records (10,796 - 507 + 11 JSONL-only) |
| Excluded stale triggers | 240 |
| Excluded unsettled CLEAN triggers | 0 |
| Date range of the 281 triggers | 2026-09-05T08:21:54Z .. 2026-09-21T20:23:56Z |
| Provider mix | BETUAL_NBA 236 (84.0%), CYBER_2K26 45 (16.0%) |
| League mix | EuroLeague 121, TBSL 86, CYBER 45, NBA 12, KBL 10, CBA 7 |
| Outcome definition | final total vs frozen 75% trigger line |
| Outcome counts | UNDER 170 (60.50%, 95% CI 54.7-66.0%), OVER 111 |
| Entry odds / stake in source | none |

The quoted numbers come from the **281 resolved CLEAN settled triggers**, not
from the smaller CSV-only view (270 CLEAN triggers). The 11 extra records come
from the shadow JSONL. The difference explains the small gap between the
original discovery report (270 CSV CLEAN triggers: C2=99, C3=122, C5=97) and
the quoted weekly/rolling history (281 resolved: C2=111, C3=147, C5=103,
R2=87). C1 is 17 in both views.

### 2.2 Per-strategy reconstruction (resolved 281 set)

| Strategy | n | UNDER (W) | OVER (L) | PUSH | UNDER rate (95% CI) | Coverage of 281 | Unavailable on 281 | BETUAL / CYBER | Date range |
|---|---:|---:|---:|---:|---|---:|---:|---|---|
| C1 | 17 | 15 | 2 | 0 | 88.24% (65.7-96.7%) | 6.0% | 0 | 14 / 3 | 2026-09-05 .. 2026-09-16 |
| C2 | 111 | 83 | 28 | 0 | 74.77% (66.0-81.9%) | 39.5% | 0 | 92 / 19 | 2026-09-05 .. 2026-09-21 |
| C3 | 147 | 107 | 40 | 0 | 72.79% (65.1-79.3%) | 52.3% | 1 | 115 / 32 | 2026-09-05 .. 2026-09-21 |
| C5 | 103 | 79 | 24 | 0 | 76.70% (67.7-83.8%) | 36.7% | 1 | 101 / 2 | 2026-09-05 .. 2026-09-21 |
| R2 | 87 | 68 | 19 | 0 | 78.16% (68.4-85.5%) | 31.0% | 1 | 67 / 20 | 2026-09-05 .. 2026-09-21 |

Trigger baseline: 170 UNDER / 111 OVER = 60.50% (95% CI 54.7-66.0%).

### 2.3 Are the original calculations reproducible?

**Yes — `LOCAL VERIFIED`.** Re-running the resolved loader reproduces the
quoted counts and percentages exactly:

- C1: 17, 15/2, 88.24%
- C2: 111, 83/28, 74.77%
- C3: 147, 107/40, 72.79%
- C5: 103, 79/24, 76.70%
- R2: 87, 68/19, 78.16%

The last record in `analysis/oos_weekly_history.jsonl` matches these figures
(281 settled clean triggers, baseline 60.4982%).

### 2.4 What the historical percentages mean and do not mean

- They are **UNDER classification rates**, not betting win rates.
- The trigger line is frozen at the 75% boundary. There is no entry price,
  no stake, no commission and no push handling in the quoted rates.
- Settlements came from the clean-DB `final_total` in the 2026-09-21
  dataset. They were **not independently raw-verified** against the raw
  `game_results` table.
- The same data was used to discover and freeze the rules. The original
  discovery script's own holdout test did not meet its pre-stated bar.
  These are therefore **in-sample observations**.
- No ROI, CLV or profitability claim can be made from these numbers.
- All C1-C5/R2 rates are above the 60.50% trigger baseline in this sample,
  but the confidence intervals are wide (C1 n=17 especially), the sample is
  small, and no independent out-of-sample settlement exists for these
  historical games in the current clean layer.

---

## 3. Answers to the reconstruction questions

1. **What is C1/C2/C3/C5/R2 based on?** See §1. All are conditions on
   required pace, actual pace, point-in-time league pace, trailing 3-minute
   pace, and Q3 pace relative to the competition's Q3 archive.
2. **What does a successful historical C-series result mean?** The final
   total finished below the frozen 75% trigger line (UNDER classification).
3. **Were the 88%, 75% and 73% figures based on final scores or market
   movement?** Final scores only. They are not market-movement or CLV
   results.
4. **Did the C-series use opening/closing lines or market movement?** No.
   The base alert uses the live line for required pace; closing lines were
   never used.
5. **Is the original calculation reproducible?** Yes, from the resolved CSV
   + shadow JSONL view (281 CLEAN triggers). The CSV-only view has 270 CLEAN
   triggers and differs for C2/C3/C5/R2; the 11 JSONL-only UNDER records
   explain the gap.

Detailed market-movement and CLV reconstruction is in
`docs/analysis/BLM_C_SERIES_CLV_AND_MARKET_MOVEMENT.md`.
Full-database frequency and chronological validation are in
`docs/analysis/BLM_C_SERIES_FULL_DATABASE_FREQUENCY.md` and
`docs/analysis/BLM_C_SERIES_EXPANDED_VALIDATION.md`.
