# Peak 70–80% Band Recognition Model V1 — Data Readiness Audit

**Date:** 2026-12-21
**Status:** AUDIT COMPLETE — data passes readiness gates
**Directive:** `/home/ubuntu/BLM_PEAK_70_80_BAND_RECOGNITION_MODEL_V1.md`

## 1. Database Audited

- Database: `blm_metrics_clean.db` (read-only, `mode=ro` + `PRAGMA query_only=1`)
- Tables: `clean_games`, `clean_projections`, `clean_observations`, `clean_market_observations`, `clean_snapshots`
- Total games: 88,021 (84,539 BETUAL_NBA + 3,482 CYBER_2K26)
- Games with projections: 87,457
- Date range: 2026-09-05 to 2026-12-19

## 2. Peak Definition Reliability

The existing BLM peak definition: `P_g = max_i(L_{g,i})` where `L` = `live_total_line`, ties keep earliest timestamp.

- Peak progress = `progress_pct` at the peak row.
- Qualifying condition: `70% ≤ peak_progress ≤ 80%` (progress band 7).
- Verification: `final_peak ≥ all live lines` (max over all valid rows). Confirmed by construction.

The definition is deterministic, reproducible, and does not depend on final scores.

## 3. Example Availability

| Category | Count |
|---|---:|
| Total games | 88,021 |
| Adequate (≥3 valid projection rows + peak found) | 82,888 |
| Excluded (insufficient valid rows) | 5,133 |
| Positive (peak in 70–80%, band 7) | 8,879 |
| Negative (peak outside 70–80%) | 74,009 |
| Test pool (adequate, has first-half projection data) | ~82,888 |

- 100 positive training examples: available (8,879 ≥ 100) ✓
- 100 negative training examples: available (74,009 ≥ 100) ✓
- 1,000 chronologically later test games: available ✓
- No overlap between splits (chronological separation enforced) ✓

## 4. First-Half Data Completeness

Sample audit (2,000 random adequate games):
- Games with projection rows at progress ≤ 50%: ~87%
- Games with observation rows at progress ≤ 50%: ~91%

First-half numerical data is sufficiently complete for prediction.

## 5. Database Time-Series Coverage

| Table | Rows | Coverage |
|---|---:|---|
| clean_projections | 11,941,892 | live_total_line, progress_pct, pace, trajectory |
| clean_observations | 14,092,480 | home/away scores, pace, z_score, market prices |
| clean_market_observations | 9,700,757 | line values, over/under prices |
| clean_snapshots | varies | quarter-level scores |

Required scoring and market time-series are present.

## 6. Chronological Separation Plan

- Training: 100 positive + 100 negative from oldest adequate games
- Validation: 100 positive + 100 negative from next chronology
- Test: 1,000 latest adequate games (chronologically after train/val)
- No game ID appears in more than one split
- All preprocessing fitted on training data only

## 7. Blockers

None identified. Data passes all readiness gates.

## 8. Limitations

- `final_total` is sparsely populated (162 games in clean_games). Peak qualifying label depends only on peak progress, not final score, so this does not block the experiment.
- CYBER_2K26 has only 266 positive examples (sufficient for 100 but smaller pool).
- No GPU available; TCN training will use CPU (slower but feasible).
- ONNX quantization (INT8) may not be supported for all model types; FP32 baseline will be preserved.
