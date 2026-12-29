# BLM 90-Day Window Counts

**Generated:** 2026-12-29
**Window:** 2026-09-25 00:00:00Z .. 2026-12-24 23:59:59.999999Z (90 calendar days)
**Database:** `blm_metrics_clean.db` (read-only: `mode=ro&immutable=1`, `PRAGMA query_only`)
**Companion:** `docs/analysis/BLM_90_DAY_DATA_READINESS_AUDIT.md`

## 1. clean_games counts (verified this session)

| Measure | Value |
|---|---:|
| Total clean_games (all time) | 90,205 |
| clean_games date range | 2026-09-05T05:40:48Z .. 2026-12-24T23:47:57Z |
| clean_meta start boundary | 2026-09-05T05:40:41.782315Z |
| Games in 90-day window | **69,179** |
| — BETUAL_NBA | 66,901 |
| — CYBER_2K26 | 2,278 |
| Games with `final_total` (all time) | 164 |
| Games with `final_total` (window) | **164** (0.24%) |
| Games with `first_seen_at` after torn raw cut-off (2026-12-18T09:42:39Z) | 2,186 |

## 2. Observation and projection counts (verified this session)

Read-only per-game aggregation over all 69,179 window games, completed
2026-12-29 (790 s). Counts are summed over the games whose `first_seen_at`
falls in the window.

| Measure | Value |
|---|---:|
| Games with at least one projection | 68,941 |
| Games with no projection rows | 238 |
| `clean_projections` rows | 11,535,204 |
| `clean_observations` rows | 13,260,784 |
| `clean_snapshots` rows | 13,260,784 |
| `clean_market_observations` rows | 8,205,375 |
| Projection rows with NULL `live_total_line` | 4,641,784 (40.2%) |
| Projection rows with `market_status` = MISSING | 4,641,784 |
| Projection rows with `market_status` = STALE | 92,584 (0.8%) |
| Projection rows with NULL `clock` | 0 |

Notes:
- `market_status` = MISSING matches NULL line exactly.
- Score-integrity (`total_points = home_score + away_score`) and replay /
abnormal-movement checks were **not** run in this pass; they remain pending.

## 3. Checks already covered by structure

- **Game identity:** `clean_games.source_game_id` primary key = `source +
  source_game_id`; `clean_projections.source_game_id` join key; no identity
  derived from display text.
- **Duplicate projections:** `clean_projections.observation_id` has a UNIQUE
  constraint, so duplicate projection rows for one observation are prevented
  by schema.
- **Timestamps:** ISO-8601 UTC strings (`first_seen_at`, `captured_at`).

## 4. Remaining checks (not run this session)

- Score integrity (`total_points = home_score + away_score`) mismatches.
- Replay / repeated-state observation counts.
- Per-classification breakdown of the row-level counts above.
- Abnormal-movement and stuck-line counts.
- Exact observation spacing / sampling cadence.

## 5. Data-quality decision

**APPROVED FOR RESEARCH WITH CAVEATS — NOT APPROVED FOR SETTLEMENT-BASED
TRAINING.** Known facts:

- Window is clean by construction (after the clean epoch).
- 68,941 of 69,179 window games (99.7%) have projection rows.
- 40.2% of projection rows have no live total line (market MISSING).
  Any feature or label that needs a market line must filter these rows.
- 0 projection rows have a NULL clock.
- Settlement coverage is very sparse: 164 of 69,179 games (0.24%).
- 2,186 window games are after the torn raw cut-off and have no raw parent
  (partial provenance) — flag them in any study.
- The dataset can be used for causal research where market lines exist.
  It cannot support a profitability or ROI study at this time.

## 6. Verification

- Counts in section 1 were obtained by direct SQL on the read-only database on
  2026-12-29.
- No database was written.
- No model was trained or promoted.
