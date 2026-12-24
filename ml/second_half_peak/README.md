# Second-Half Peak V1 (research only)

Predicts the maximum game-total progression reached after halftime using only
first-half information.

## Scripts
- `audit.py` — data audit (period labels, status counts, half-time coverage).
- `data.py` — builds halftime features and second-half targets.
  - `python -m ml.second_half_peak.data --max-games 0 --out <dataset.csv>`
- `run_eval.py` — chronological train/validation/test evaluation, intervals, baseline comparison, threshold analysis, model saving, and ledger writing.
  - `python -m ml.second_half_peak.run_eval --data <dataset.csv> --out <eval_dir>`
- `predict_halftime.py` — live-style halftime prediction writer; uses first-half rows only.
  - `python -m ml.second_half_peak.predict_halftime --game-id <id> --model-dir <dir> --ledger <db>`
- `ledger.py` — immutable prediction and outcome tables.

## Important limitation
`total_points` is cumulative, so the second-half peak equals the final total in
99.94% of eligible games. See `docs/analysis/SECOND_HALF_PEAK_V1_RESULTS.md`.

## Statistical knowledge report
- `stats_knowledge.py` — data-driven distributions, conditional averages, Q1/Q2 patterns and comparable demo.
- Report: `docs/analysis/SECOND_HALF_PEAK_V1_KNOWLEDGE_RESULTS.md`.
- Comparable retrieval: `python -m ml.second_half_peak.knowledge --retrieve-game-id <game_id> --k 10`.

## Knowledge layer and RAG
- `knowledge.py` — time-aware historical statistics and comparable games.
- `rag.py` — FTS5 knowledge retrieval with leakage-safety filters.
- `run_eval_v2.py` — V2 comparison (stable vs all knowledge features).
- Model version `second-half-peak-v2-knowledge-stable-lgbm`. Artifacts in `ml/models/second_half_peak_v2/`.

## Model version
V1: `second-half-peak-v1-lgbm`. Artifacts in `ml/models/second_half_peak_v1/`.
Not deployed to production.
