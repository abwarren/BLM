# TCN Phase 1 Data Quality Audit (2026-12-23)

Database: `/srv/blm/data/live/blm_metrics_clean.db` (read-only audit)
Code: `ml/tcn/data_quality.py`

## Counts (confirmed)

- clean_games rows: 88,021
- clean_observations rows: 14,092,480
- Distinct games in observations: 87,888

### Observation status
- VALID: 11,955,100
- MISSING_CLOCK: 2,010,525
- REPLAY: 126,855

### Missing / null
- progress_pct NULL: 2,010,525 (matches MISSING_CLOCK count)
- captured_at NULL: 0
- live_total_line NULL: 4,177,267
- source_game_id NULL/empty: 0

### Post-filter counts (feature-eligible rows)
- VALID + progress_pct not null + captured_at not null: 11,955,100
- Same, non-terminal: 11,828,245
- Same, non-terminal, live_total_line not null: 9,781,547

## Exclusion rules (explicit; no silent removal)

- EXCLUDE_ROW: status in {MISSING_CLOCK, REPLAY} for feature input (kept in raw table).
- EXCLUDE_ROW: progress_pct IS NULL for feature/label input.
- EXCLUDE_ROW: captured_at IS NULL for sequence ordering.
- EXCLUDE_ROW: terminal == 1 for feature input (terminal rows not used as live state).
- EXCLUDE_GAME_LABEL: fewer than 3 valid (non-null progress, non-null line, non-terminal) rows.
- EXCLUDE_GAME_LABEL: max progress < 50 (incomplete game; full-game peak/runmin label not trusted).
- EXCLUDE_GAME_LABEL: progress out of [0, 100.5] or NaN line/progress.
- EXCLUDE_SNAPSHOT: cutoff snapshot has fewer than min_valid_rows rows at or before cutoff.
- DEDUP_RULE: when duplicate observation groups exist, keep earliest row by id (documented; not applied to raw table).
- ORDER_RULE: sort by captured_at then id within game; flag non-monotonic captured_at games in report.
- NO_IMPUTE: missing values are not invented; numeric NaNs remain NaN and are masked/filled with 0 only at tensor normalization step (documented).
- LEAKAGE_RULE: feature rows must have progress_pct <= cutoff*100; labels computed from full valid game rows but never used as features.

## Reconstruction rules

- Sort observations by captured_at ascending, then id ascending.
- For each game, compute peak/runmin labels from valid non-terminal rows with non-null progress and line.
- For each cutoff, keep only rows with progress_pct <= cutoff_percent.
- If duplicate rows exist for same (game,captured_at,progress,line,score), keep first by id for training snapshot.
- No missing value invention; normalization uses train-set mean/std and fills NaN with 0 after normalization.

## Code change applied

`ml/tcn/data.py` now loads only `status='VALID'` rows with non-null `captured_at`, orders by `captured_at, id`, and drops duplicate observation snapshots by (captured_at, progress_pct, live_total_line, home_score, away_score), keeping first.

## Pending (long-running scan)

A full audit run is in progress (`ml/tcn/data_quality.py`) to compute:
- duplicate observation group count,
- games with non-monotonic captured_at,
- sampling-interval distribution (p50/p90/p99/max, non-positive, >30 min),
- label-valid/invalid game counts and reasons.

The JSON output will be written to `ml/tcn/runs/data_quality_audit.json` when the scan completes. This report should be updated with those numbers.

## Notes

- No raw records were deleted or changed.
- No missing values were invented.
- MISSING_CLOCK rows are excluded from training input because progress_pct is null.
- REPLAY rows are excluded from training input by status filter.
