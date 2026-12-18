# Model Card — Peak / Running-Minimum v2

**State:** EXPERIMENTAL — UNREVIEWED — NOT APPROVED (AWAITING_QA)
**Version:** `peak-runmin-logreg-v2`
**Label version:** `peak-runmin-v2` (v1 preserved separately)
**Report:** `docs/analysis/PEAK_RUNMIN_RESEARCH_V2_2026-12-18.md`
**Pipeline:** `scripts/peak_runmin_research_v2.py`

## Targets (market total line `live_total_line`)
Inherited from v1: `peak_done`/`runmin_done`, `peak_band`/`runmin_band`.
New: `game_peak_value_band`, `game_min_value_band`, `future_peak_value_band`,
`future_min_value_band` (10-class absolute level deciles), `future_peak_delta_band`,
`future_runmin_delta_band` (5-class movement magnitude), plus regression
`future_peak_delta`, `future_min_delta` with residual uncertainty intervals.

## Inputs (causal only)
Same 10 features as v1. Prices are used in entry research, not as model features.

## Evaluation
See the report for held-out test metrics, per-competition tables, calibration,
regression uncertainty coverage and entry research.

## Limitations
- Bounded deterministic sample (limit=4000, seed 42); full-population rerun required.
- Settlement coverage sparse; settlement metrics reported only on overlapping subset.
- No independent QA -> AWAITING_QA. Not promoted.
