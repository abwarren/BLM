# BLM Market Intelligence — Infrastructure Audit

Date: 2026-12-17
Scope: Audit of existing infrastructure, databases, schemas, BLM implementation, and computational resources per MASTER DIRECTIVE.

## 1. Computational Resources (EC2: blm-stage-cpt)

| Resource | Value |
|---|---|
| CPU | 8 cores (x86_64) |
| RAM | 30 GB (24 GB available) |
| Disk | 29 GB total, ~2.1 GB free |
| GPU | None (CPU-only) |
| Python | 3.12.3 (system); venv has no ML packages |
| Ollama | 0.40.23, running via systemd, 3 models (7B, 7B-coder, 0.5B) |
| Inference speed | ~60s per 7B query (CPU) |

## 2. Database Inventory

| Database | Location | Size | Tables |
|---|---|---|---|
| blm_pokerbet.db | /srv/blm/data/ | 761 MB | games, snapshots, market_observations, market_history, game_results, predictions, clean_* |
| blm_metrics_clean.db | /srv/blm/data/ | 275 MB | clean_games, clean_observations, clean_projections, clean_snapshots |
| blm_ts.db | /srv/blm/incoming/ | 564 MB | snapshots_v2, line_analysis |
| blm.db | /srv/blm/data/ | 36 KB | (small) |
| blm_historical.db | /srv/blm/data/ | 140 KB | (small) |
| blm_betting.db | /srv/blm/data/ | 108 KB | (small) |
| blm_ts.db | /srv/blm/data/ | 40 KB | (small) |

## 3. Data Volume and Coverage

| Metric | Value |
|---|---|
| Total games (pokerbet) | 2,768 |
| Games with results | 2,768 (100%) |
| Market history records | 1,529 |
| Snapshots | 370,724 |
| Market observations | 396,160 |
| Clean observations | 367,964 |
| Clean projections | 318,483 |
| Snapshots (ts.db) | 90,249 |
| Line analysis (ts.db) | 90,112 |
| **Total records** | **~1.1 million** (not 11.2 million as stated in directive) |
| Date range | 2026-11-18 to 2026-11-23 (~5 days) |
| Competitions | 9 (5 BETUAL_NBA leagues + CYBER_2K26 + small) |

### Competition breakdown (pokerbet.db)
| Competition | Games |
|---|---|
| betual-nba | 740 |
| betual-euroleague | 650 |
| betual-tbsl | 562 |
| betual-kbl | 374 |
| betual-cba | 351 |
| cyber-basketball-2k26-matches | 71 |
| aba-league | 15 |
| kbl | 3 |
| nba | 2 |

## 4. Key Schema Summary

### games (pokerbet.db)
- PK: id (autoincrement)
- Identity: source + source_game_id (UNIQUE)
- Fields: competition_id, competition_slug, competition, region, game_family, classification, sport, home_team, away_team, status, first_seen_at, last_seen_at
- Classifications: CYBER_2K26 (71 games), BETUAL_NBA (2,697 games across 5 leagues)

### snapshots (pokerbet.db)
- PK: id (autoincrement)
- FK: game_id -> games(id)
- Fields: captured_at, scores, period, clock, game_status, odds (w1, w2, spread, total), lines (total, home_total, away_total), markets_json, raw_json, quarter scores (q1-q4 home/away)
- UNIQUE: (game_id, captured_at)

### market_observations (pokerbet.db)
- PK: id (autoincrement)
- FK: game_id -> games(id)
- Fields: captured_at, market_type, market_name, line_value, over_price, under_price, scores, period, clock, raw_json
- UNIQUE: (source_game_id, market_type, line_value, captured_at)

### market_history (pokerbet.db)
- PK: source_game_id
- Fields: classification, competition, teams, started_at (UTC), analytics_tz, started_hour, started_dow, started_date, duration_min, opening_total (OLV), closing_total (CLV), opening_spread, closing_spread, total_line_move, spread_line_move, market_move (UP/DOWN/UNCHANGED), final scores, outcome_olvc, outcome_clv, opening_total_edge, closing_total_edge, model_versions, recorded_at
- This table directly supports OLV/CLV analysis.

### game_results (pokerbet.db)
- PK: id (autoincrement)
- Fields: source_game_id, classification, final_home, final_away, final_total, result_at, final_result_status (OK/UNKNOWN), result_source
- UNIQUE: (source_game_id)

### clean_observations (blm_metrics_clean.db)
- PK: id (autoincrement)
- Fields: source_game_id, snapshot_id, captured_at, classification, scores, game time (total/elapsed/remaining minutes, progress_pct 0-100), pace (actual/required pts per min, pace_difference), market (live_total_line, over/under price, market_captured_at, market_source), model output (projected_final_total, fair_total, market_fair_difference), quality gate (status, reason), terminal, predictive_eligible

### clean_projections (blm_metrics_clean.db)
- PK: id (autoincrement)
- FK: observation_id -> clean_observations(id) (UNIQUE)
- Fields: source_game_id, classification, captured_at, period, clock, elapsed/remaining minutes, progress_pct, current_total_points, market (live_total_line, market_captured_at, market_age_seconds, market_status LIVE/STALE/MISSING), pace metrics (actual/required/pace_gap), acceleration/deceleration, trajectory_state (A/B/C/D), subsequent observation linkage, final_settled_total, status, computed_at, terminal, predictive_eligible

### clean_games (blm_metrics_clean.db)
- PK: source_game_id
- Fields: base_game_id, classification, home_team, away_team, status, first_seen_at, last_seen_at, final scores, final_result_status, finalized_at

### ts.db (blm_ts.db / incoming)
- Tables: snapshots_v2 (90,249 rows), line_analysis (90,112 rows)

## 5. Existing ML Infrastructure

| Component | Details |
|---|---|
| ML libraries installed | None (no numpy, sklearn, pandas, xgboost, lightgbm) |
| Existing models | 4 JSON logistic regression models: peak_band, peak_done, running_min_band, running_min_done |
| Model format | Hand-rolled JSON (features, mean, std, weights, bias, classes) |
| Training scripts | 4 scripts in scripts/: train_peak_band_model.py, train_peak_done_model.py, train_running_min_band_model.py, train_running_min_done_model.py |
| Training approach | Simple multiclass logistic regression via numpy (manual gradient descent, no framework) |
| Data source for training | blm_metrics_clean.db (clean_projections table) |
| Inference | None deployed; models are static JSON files |
| Peak/runmin directive | ml/peak_runmin_directive.md — defines peak/running-min detection task |

## 6. Existing BLM Codebase

- Language: Python 3.12
- Framework: Flask (server.py, app.py) + collector
- Storage: SQLite (multiple DBs)
- Services: blm-server.service, blm-collector.service (systemd, run from working tree)
- Test suite: ~1,538 tests (4 pre-existing failures)
- RAG: FTS5 index (rag/blm_context.db, 16,447 chunks)
- Ollama: 7B model (blm-expert) for Q&A
- Git: branch handoff-2026-09-07, multiple commits

## 7. Key Gaps vs. Directive Requirements

| Directive Requirement | Current State | Gap |
|---|---|---|
| 11.2M records | ~1.1M records | 10x shortfall |
| Months/years of data | ~5 days | Severe |
| League-specific profiles | Classifications exist, but no per-league statistical profiles | Missing |
| OLV/CLV analysis | market_history table has opening_total, closing_total, edges | Partial — needs aggregation |
| Peak/trough detection | 4 simple logreg models for peak/runmin band prediction | Basic, needs time-series |
| Historical pattern retrieval | FTS5 text search only | No vector similarity |
| ML models (XGBoost, LightGBM, etc.) | None installed | Need to install |
| Real-time prediction | BLM under_alert exists | Needs expansion |
| Continuous learning | Manual | Needs automation |
| Knowledge distillation | RAG + system prompt only | Needs training data gen |
| 24/7 autonomous operation | Collector + server running | Partial |
| Walk-forward evaluation | Not implemented | Missing |

## 8. Risk Assessment

1. **Data volume**: 5 days of data is insufficient for robust statistical patterns. Need months of collection.
2. **Disk space**: 2.1 GB free. Installing ML libraries (numpy, sklearn, xgboost, lightgbm) will consume ~500MB-1GB.
3. **No GPU**: All ML training and inference must be CPU-based. 7B model inference takes ~60s.
4. **No ML framework**: Must install numpy, scikit-learn, and optionally xgboost/lightgbm.
5. **Data quality**: Need to audit for missing/duplicated/inconsistent records.
6. **Production safety**: Services run from working tree. Any changes must be tested carefully.

## 9. Recommendations

1. Install core ML stack: numpy, scipy, scikit-learn, pandas (via pip, ~500MB).
2. Audit data quality: check for NULLs, duplicates, inconsistent timestamps.
3. Build league-specific statistical profiles from existing data.
4. Implement OLV/CLV aggregation and analysis.
5. Expand peak/trough detection with time-series methods.
6. Create walk-forward evaluation framework.
7. Generate training examples for knowledge distillation.
8. Only after validation, consider more advanced models (XGBoost, LightGBM).

## 10. Data Quality Findings (Quick Check)

### clean_observations (367,964 rows)
- NULL live_total_line: 10,315 (2.8%)
- NULL progress_pct: 46,635 (12.7%)
- Terminal: 134 (0.04%)
- Ineligible (predictive_eligible=0): 134

### clean_projections (318,483 rows)
- Status: all VALID
- Market status: LIVE 305,002 (95.8%), MISSING 10,256 (3.2%), STALE 3,225 (1.0%)

### market_history (1,529 rows)
- NULL opening_total: 0
- NULL closing_total: 0
- NULL final_total: 0
- Market movement: UP 742, DOWN 716, UNCHANGED 71

## 11. Production Data (portable-ubuntu) — Updated

### Volume
- Games: 74,598
- Game results: 71,969
- Market history: 49,055
- Snapshots: 617,363
- Market observations: 1,408,271
- Clean games: 87,243
- Clean observations: 13,658,055
- Clean projections: 11,532,012
- Total records: ~26 million (across all tables)
- Date range: 2026-09-02 to 2026-12-17 (~3.5 months)
- DB sizes: blm_pokerbet.db 60 GB, blm_metrics_clean.db 16 GB, blm.db 201 MB, blm_ts.db 564 MB

### Competitions (production)
- betual-nba: 19,881
- betual-euroleague: 17,188
- betual-tbsl: 15,163
- betual-kbl: 9,411
- betual-cba: 8,983
- cyber-basketball-2k26-matches: 3,535
- cyber-basketball-2k27-matches: 146
- nba: 50
- nba-preseason: 65
- kbl: 114
- euroleague: 13
- cba: 16
- kbl-cup: 2
- aba-league: 16
- club-friendlies: 5
- u20-european-youth-basketball-league: 1

### ML Stack Installed (2026-12-17)
- scipy 1.18.1
- scikit-learn 1.10.0
- (numpy 2.5.2 and pandas 3.0.5 were already installed)
- Disk freed: 640 MB (pip cache purge)
