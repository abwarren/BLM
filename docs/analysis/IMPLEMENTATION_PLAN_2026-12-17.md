# BLM Market Intelligence — Implementation Plan

Date: 2026-12-17
Principle: Work incrementally. Inspect before modifying. Preserve existing functionality. Test before deployment.

## Phase 0: Audit (COMPLETE)
- [x] Inspect database schemas (pokerbet, metrics_clean, ts)
- [x] Count records and coverage
- [x] Identify competitions and classifications
- [x] Check ML libraries (none installed)
- [x] Check computational resources (8 cores, 30GB RAM, no GPU, 2GB disk)
- [x] Check existing ML models (4 simple logreg JSON)
- [x] Produce audit report

## Phase 1: Environment Setup (ESTIMATED: 1 session)
- [ ] Install core ML stack: numpy, scipy, scikit-learn, pandas (pip, ~500MB)
- [ ] Verify installations work
- [ ] Check disk space after install
- [ ] Create a dedicated analysis directory: /home/ubuntu/blm/analysis/ml/

## Phase 2: Data Quality Audit (ESTIMATED: 1 session)
- [ ] Check for NULL values in key fields (live_total_line, progress_pct, captured_at, etc.)
- [ ] Check for duplicate (source_game_id, captured_at) pairs
- [ ] Check for inconsistent timestamps (captured_at ordering within games)
- [ ] Check for games with missing results
- [ ] Check for games with < 5 snapshots (insufficient data)
- [ ] Check for extreme outliers (line values, scores, pace)
- [ ] Produce data quality report

## Phase 3: League-Specific Statistical Profiles (ESTIMATED: 1 session)
- [ ] Build per-competition aggregation queries
- [ ] Calculate for each league: avg opening total, avg closing total, avg line movement, avg scoring total, avg pace, avg volatility, over/under frequency, prediction accuracy
- [ ] Store profiles in a new table or JSON file
- [ ] Validate against known BLM thresholds

## Phase 4: OLV/CLV Analysis (ESTIMATED: 1-2 sessions)
- [ ] Aggregate market_history by competition
- [ ] Calculate OLV edge distribution (actual_total - opening_total)
- [ ] Calculate CLV edge distribution (actual_total - closing_total)
- [ ] Identify which leagues show consistent OLV/CLV edges
- [ ] Build line movement pattern analysis (UP/DOWN/UNCHANGED frequencies)
- [ ] Identify opening-to-closing discrepancies
- [ ] Produce OLV/CLV report

## Phase 5: Peak/Trough Detection Enhancement (ESTIMATED: 2 sessions)
- [ ] Implement running max/min tracking per game (time-series)
- [ ] Implement local max/min detection
- [ ] Implement trend reversal detection
- [ ] Distinguish confirmed peaks/troughs from false ones
- [ ] Build peak/trough feature table
- [ ] Train improved peak/trough models (using sklearn)
- [ ] Walk-forward evaluation

## Phase 6: Historical Pattern Retrieval (ESTIMATED: 2 sessions)
- [ ] Build feature vector for each game state (line position, movement velocity, volatility, opening line, current line, time remaining, pace)
- [ ] Implement nearest-neighbor similarity search
- [ ] Rank similar historical situations by similarity + predictive relevance
- [ ] Measure whether similar situations produced repeatable results
- [ ] Build pattern retrieval API

## Phase 7: Walk-Forward Evaluation Framework (ESTIMATED: 1 session)
- [ ] Implement chronological train/test split
- [ ] Implement prediction logging with timestamps
- [ ] Implement performance metrics (accuracy, Brier score, log loss, calibration, EV, ROI, CLV)
- [ ] Implement per-league and per-condition breakdowns
- [ ] Compare new models against baseline

## Phase 8: Real-Time Prediction Integration (ESTIMATED: 2 sessions)
- [ ] Integrate pattern retrieval into live game pipeline
- [ ] Add OVER/UNDER/NO BET decision logic
- [ ] Add entry point identification
- [ ] Add invalidation conditions
- [ ] Test on live games (read-only, no betting)

## Phase 9: Knowledge Distillation (ESTIMATED: 2 sessions)
- [ ] Generate structured training examples from validated patterns
- [ ] Include source, timestamp, league, features, reasoning, prediction, outcome
- [ ] Create training dataset in JSONL format
- [ ] Fine-tune or create system prompt updates for blm-expert model
- [ ] Evaluate distilled knowledge

## Phase 10: Continuous Learning Loop (ESTIMATED: 3 sessions)
- [ ] Implement scheduled data collection
- [ ] Implement incremental feature updates
- [ ] Implement automated evaluation
- [ ] Implement model versioning
- [ ] Implement error recovery and monitoring
- [ ] Implement backup and recovery

## Milestones

| Milestone | Phase | Deliverable | Success Criteria |
|---|---|---|---|
| M1 | 1-2 | Environment + data quality | ML stack installed, data quality report |
| M2 | 3 | League profiles | Per-league statistical summary |
| M3 | 4 | OLV/CLV analysis | Report showing which leagues have edges |
| M4 | 5 | Enhanced peak/trough | Improved models with walk-forward eval |
| M5 | 6-7 | Pattern retrieval + evaluation | Working similarity search + metrics |
| M6 | 8 | Real-time prediction | OVER/UNDER/NO BET on live games |
| M7 | 9 | Knowledge distillation | Training dataset + updated model |
| M8 | 10 | Continuous learning | Automated pipeline running |

## Notes

- Data collection must continue to grow the dataset. 5 days is insufficient.
- All work must be read-only against production DBs.
- No production service restarts without authorization.
- Each phase must be tested before proceeding.
- Models must be versioned and reversible.
