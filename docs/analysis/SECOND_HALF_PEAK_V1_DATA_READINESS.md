# Second-Half Peak V1 — Data Readiness Report (2026-12-24)

Database: `/srv/blm/data/live/blm_metrics_clean.db` (read-only audit).

## 1. Data inventory
- `clean_games`: 88,021 games.
- `clean_observations`: 14,092,480 rows.
- `clean_snapshots`: 14,092,480 rows. Every observation has `snapshot_id`.
- Classifications: BETUAL_NBA 84,539; CYBER_2K26 3,482.
- Game status: ended 83,727; live 4,287; halftime 7.
- `final_result_status`: UNKNOWN 84,071; NULL 3,794; FINAL 156. Game completion uses `clean_games.status = 'ended'` and `final_total`.

## 2. Timestamping and ordering
- `captured_at` is UTC text in `clean_observations`. All rows are ordered by `captured_at`, then `id`.
- `market_captured_at` exists but is separate from observation time.
- 15,366 games have non-monotonic `captured_at` in the earlier TCN audit; ordering is still by timestamp and id.
- 0 duplicate observation groups were found in the earlier TCN audit. The builder also removes exact duplicate rows by `(captured_at, progress_pct, total_points, home_score, away_score)` within a game.

## 3. Period and clock identification
Period is in `clean_snapshots.period_label`, linked by `clean_observations.snapshot_id`.
- Label counts (all snapshots):
  - 1st Quarter: 1,966,706
  - 2nd Quarter: 3,341,022
  - 3rd Quarter: 3,304,929
  - 4th Quarter: 3,357,121
  - Half End: 112,650
  - Quarter End: 5,591
  - OT: 672
  - Finished: 1,172
  - 6th Set: 1
  - empty: 2,002,616
- `clock` is non-null for 12,622,645 snapshots (89.6%). `quarter` is only non-null for 1,659,030 snapshots (11.8%), so `period_label` is used instead of `quarter`.
- In a 3,000-game sample: 2,764 games have Q1, 2,776 Q2, 2,798 Q3, 2,799 Q4; 139 have a Half End label; 0 have OT; 0 valid rows lack a period label.

## 4. Running total and peaks
- `total_points = home_score + away_score` is a cumulative running game total.
- The old TCN target used peaks of `live_total_line` (market line). This V1 target uses `total_points` after halftime, as required.
- Important consequence: because total points are cumulative, the maximum after halftime is the final total in 99.94% of eligible games. The model is therefore mainly predicting final total from halftime data. This is reported as a limitation.
- First-half peak is kept as an input feature; it is never used as the target.

## 5. Halftime boundary
- Primary rule: use `period_label` ordinal from `clean_snapshots`. `1st Quarter`, `2nd Quarter`, `Half End` are first half. `3rd Quarter`, `4th Quarter`, `OT` are second half.
- If a label is missing, fall back to `elapsed_game_minutes` relative to half time (20 min for BETUAL_NBA 40-min games; 24 min for CYBER_2K26 48-min games). 50% progress is used only as a last tie-break, never as the only rule.
- A 3rd-quarter row at 50% progress is still second half because period label wins.
- Result: all 76,351 kept games used the `period_label` method. No kept game needed the elapsed fallback.

## 6. Missing data and exclusions
- Status counts: VALID 11,955,100; MISSING_CLOCK 2,010,525; REPLAY 126,855.
- Null progress: 2,010,525 rows. Null elapsed: 2,010,525 rows.
- Terminal rows: 4,829 rows, excluded from feature and target input.
- No value is imputed in the raw data. Numeric NaN remains NaN; models handle it (median imputer for linear/forest, native NaN for tree models).
- Exclusions from 88,021 games considered (first reason per game):
  - missing_halftime_first_half: 2,984
  - missing_second_half: 2,592
  - no_valid_rows: 556
  - insufficient_first_half_rows: 3,796
  - game_not_ended: 1,742
- Retained: **76,351 games**.
- Peak period distribution: Q4 74,758; Q3 1,593; OT 0.
- Halftime market line missing in 4.2% of kept games.
- Overtime label exists in raw snapshots (672), but no eligible game has a second-half peak in OT.

## 7. Target construction summary
For each eligible game:
- Halftime row = last first-half row.
- `SECOND_HALF_PEAK` = maximum `total_points` in second-half rows.
- `SECOND_HALF_PEAK_INCREMENT` = `SECOND_HALF_PEAK - HALFTIME_TOTAL`.
- Also recorded: peak period (Q3/Q4/OT), peak progress, peak elapsed minutes, final total, number of second-half rows.
- Example check: first-half peak is never the target. A game with first-half total 110 and second-half max 150 yields increment 40, not a first-half peak.

## 8. Feature availability at halftime
Available for all kept games: halftime total, Q1/Q2 points, first-half rate, recent momentum, home/away totals, imbalance, volatility, total game minutes, number of first-half rows.
- Halftime market line: present for 95.8% of kept games.
- Opening line proxy (earliest pre-halftime `live_total_line`): used as a feature; no pre-game total column exists in `clean_games`.
- All features are built from first-half rows only. No second-half rows, final scores or future peaks enter features.

## 9. Data readiness conclusion
The data is sufficient for a V1 halftime model: 76,351 eligible games, reliable period-based halftime boundary, and complete target records. Main limitations: cumulative total makes the target nearly equal to final total; Q3 peak anomalies exist; no OT peak samples; market line missing for 4.2% of games.

## 10. Statistical knowledge layer and comparable-game retrieval (methodology)

Historical second-half peak distributions, conditional averages by halftime
total, and Q1/Q2 scoring patterns are computed by reproducible SQL/Python from
the eligible dataset. Comparable prior games are retrieved by a time-aware
retriever. Only games with last_seen_at < first_seen_at of the query game are
eligible. The query game is excluded. The candidate pool is the most recent 500
eligible prior games. Similarity uses halftime total, first-half rate, recent
momentum, imbalance, volatility, and the halftime market total. The retriever
returns the nearest k games for explanation and context. RAG retrieves this
methodology text. RAG does not compute averages or predictions. Numerical
statistics and comparable-game averages come from reproducible Python/SQL.
