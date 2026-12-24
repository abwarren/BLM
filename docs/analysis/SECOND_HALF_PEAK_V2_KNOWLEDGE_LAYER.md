# Second-Half Peak V2 — Statistical Knowledge Layer and Leakage-Safe RAG (2026-12-24)

## 1. Goal
Connect three layers for the Second-Half Peak model:
1. What BLM knows: time-aware historical statistics.
2. What BLM has learned: research findings and validated patterns.
3. What BLM predicts: the second-half peak for the current game.

RAG is used for explanation and knowledge retrieval. It is not used to calculate
averages or replace the numerical model.

## 2. Architecture

FIRST-HALF DATA (Q1 + Q2 + halftime snapshot)
  -> Statistical Knowledge Layer (SQL/Python, time-aware)
  -> RAG retrieval (research knowledge, explanation, comparable context)
  -> Second-Half Peak model (LightGBM / linear / random forest / XGBoost)
  -> Prediction: peak, increment, interval, confidence, model version

## 3. Statistical Knowledge Layer (`ml/second_half_peak/knowledge.py`)
- Uses only reference games that ended before the query game started:
  `last_seen_at < first_seen_at`.
- Running global statistics: count, mean, std, distribution quantiles (rolling
  pool of prior games), peak-progress mean, halftime-total mean, volatility mean.
- Halftime-total bucket statistics (<80, 80-100, 100-120, >=120): count, mean,
  std of second-half peak increment.
- Comparable-game retrieval: k = 25 nearest prior games in a rolling pool of
  the last 500 eligible games, using halftime total, first-half rate, recent
  momentum, imbalance, volatility and halftime market line. Returns mean
  increment and mean peak progress of prior comparable games.
- Features computed: 15 knowledge features (`KNOWLEDGE_FEATURES`).
- Model features selected: 7 stable features (`MODEL_KNOWLEDGE_FEATURES`):
  comparable increment mean, comparable peak-progress mean, bucket increment
  mean/std, increment median, peak-progress mean, halftime-total mean.

### Important finding: global historical statistics drift over time
Raw global features such as total prior-game count and global increment std
change slowly over the dataset. In the chronological test set, the global std
was 20.54–20.90, below the training 25th percentile (20.99). Tree models cannot
extrapolate. With all 15 knowledge features, LightGBM peak MAE rose from 8.04
(V1) to **22.56**, with bias **-21.90**. The model was predicting about 22 points
too low.
- The cause is covariate shift in slowly changing history statistics.
- Fix: exclude time-drifting global stats from model inputs. Keep them for
  reporting/explanation only. Use stable/relative features (bucket stats,
  comparable-game stats).

## 4. RAG layer (`ml/second_half_peak/rag.py`)
- SQLite FTS5 index over `docs/analysis/*.md` (136 chunks from 12 documents).
- Document kinds: `methodology` and `results`.
- Safety rules:
  - Default retrieval returns only `methodology` chunks. `results` chunks are
    excluded for historical training because they contain post-hoc outcomes.
  - Optional `allow_results=True` is for live explanation after the fact.
  - Optional `max_created_before` excludes documents created after the game time.
  - Optional `exclude_game_id` removes chunks that mention the target game id.
- The RAG index is not committed (`*.db`); rebuild with:
  `python -m ml.second_half_peak.rag --build`.
- Example query: `python -m ml.second_half_peak.rag --query "halftime"` returns
  methodology chunks about feature availability and halftime boundary.

## 5. V1 vs V2 out-of-sample results (LightGBM, test set, n = 11,454)

| Target / metric | V1 (no knowledge) | V2 all 15 knowledge features | V2 stable 7 knowledge features |
|---|---:|---:|---:|
| Peak MAE | 8.0385 | 22.5645 | 8.0614 |
| Peak RMSE | 10.9535 | 25.3531 | 10.9990 |
| Peak within 10 | 0.7029 | 0.1360 | 0.7035 |
| Peak 80% interval coverage | 0.8425 | 0.5647 | 0.8377 |
| Increment MAE | 8.0132 | 25.1923 | 7.9937 |
| Increment within 10 | 0.7060 | 0.1285 | 0.7094 |
| Increment 90% interval coverage | 0.9364 | 0.6932 | 0.9366 |

V2 stable results by model (test, target = increment):
- Linear: MAE 8.26; random forest 8.18; LightGBM **7.99**; XGBoost 8.02.
- Historical mean baseline: MAE 14.54.

## 6. Interpretation
- The statistical knowledge layer is implemented and leakage-safe, but with
  the current stable feature set it gives **no material improvement** over V1
  (increment MAE 7.99 vs 8.01; peak MAE 8.06 vs 8.04).
- Raw global historical averages do not transfer across time in tree models.
- First-half features in V1 already capture most of the usable signal.
- RAG is useful for explanation and retrieval, not for numerical gains here.
- Knowledge features may help more for targets that are not almost equal to
  final total, or when the model needs uncertainty/explanation context.
- Do not deploy an unvalidated model. No production promotion.

## 7. Tests
`ml/second_half_peak/tests`: 15 passed, including:
- Knowledge features use only games with `last_seen_at < first_seen_at`.
- Target game's own outcome does not change its knowledge features.
- Prior game outcome changes affect later game features as expected.
- RAG default excludes results documents.
- RAG `exclude_game_id` and `max_created_before` filters work.
- Existing boundary, leakage, target, split, metrics, ledger tests still pass.

## 8. Reproduce
- Build dataset with last_seen_at: `python -m ml.second_half_peak.data --max-games 0 --out <csv>`
- Build knowledge features: `python -m ml.second_half_peak.knowledge --data <csv> --out <v2csv>`
- Run V1: `python -m ml.second_half_peak.run_eval --data <csv> --out <dir>`
- Run V2 stable: `python -m ml.second_half_peak.run_eval_v2 --data <v2csv> --feature-set stable --out <dir>`
- Run V2 all features: `python -m ml.second_half_peak.run_eval_v2 --data <v2csv> --feature-set all --out <dir>`
- Build RAG index: `python -m ml.second_half_peak.rag --build`
