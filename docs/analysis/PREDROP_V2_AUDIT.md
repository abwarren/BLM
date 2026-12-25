# Pre-Drop and Lifecycle V2 — Audit Report (research only)

Research only. No production integration. No collector, executor or betting-machine changes.

## 1. V1 artefacts inspected
- V1 pre-drop script `/tmp/predrop_step2_full.py` and outputs `PREDROP_FEATURES_V1.csv`, `PREDROP_STEP2_METRICS.json`, `PREDROP_PATTERN_RECOGNITION_V1.md`: present.
- V1 lifecycle module `blm_v4/opportunity_lifecycle/` (`manager.py`, `states.py`, `rules.py`) and outputs `OPPORTUNITY_LIFECYCLE_V1.md`, `LIFECYCLE_SIM_V1.json`: present.
- V1 tests were in `/tmp/test_lifecycle.py` (outside the repo).
- V1 validation report `PREDROP_VALIDATION_V2.md` used the same 476-game dataset and concluded no strong validated edge.

## 2. Why V1 used only 476 games
- V1 joined collector market_observations (MatchTotal with line+over+under odds) to betual_game_ends final totals by exact source_game_id.
- At V1 build time the collector DB had ~532 market games and ~480 end games; only 476 matched both.
- The 88k live clean DB covers Sep-Dec but clean_games.final_total is NULL for almost all games (162 non-null of 88,021; 19 BETUAL_NBA).
- V1 therefore could not use the 88k population for outcome labels without deriving final totals from the score stream.
- V2 derives final_total = max(total_points) over VALID observations for ended games; on the 19 BETUAL_NBA reference games this matches clean_games.final_total exactly (19/19).
- No overlap exists between the collector matched games and the verified result store (/srv/blm/data/blm_pokerbet.db game_results).

## 3. Data populations (audited read-only)
### Current collector DB snapshot
- db: /home/ubuntu/blm/blm_pokerbet.db
- games_table: 1040
- market_observations_all_rows: 251982
- market_matchtotal_line_odds_rows: 251705
- market_matchtotal_line_odds_games: 1035
- betual_game_ends_final_total_rows: 1449
- betual_game_ends_final_total_games: 958
- matched_market_and_end_games: 954
- unmatched_market_games: 81
- unmatched_end_games: 4
- overlap_with_srv_game_results: 0
- note: collector DB is live and growing; numbers are a point-in-time snapshot.

### Broader 88k historical DB
- db: /srv/blm/data/live/blm_metrics_clean.db
- clean_games: 88021
- clean_games_by_class: {'BETUAL_NBA': 84539, 'CYBER_2K26': 3482}
- clean_games_ended: 83727
- clean_games_final_total_nonnull: 162
- clean_market_obs_rows: 9700757
- clean_market_obs_games: 85959
- clean_obs_status: {'MISSING_CLOCK': 2010525, 'REPLAY': 126855, 'VALID': 11955100}
- actionable_obs_v2: 6303886
- actionable_games_v2: 79437
- final_total_reference_games: 19
- final_total_reference_exact: 19
- note: 88k clean DB has market lines/odds for 85,959 games but official clean_games.final_total is populated for only 162 games (19 BETUAL_NBA).

## 4. V1 code audit
### pre_drop_patterns
- V1 pattern mining counted 3-observation state n-grams and their drop precision across all rows, not train-only; reported pattern precision was in-sample.
- V1 lead-time calculation used the first row with label=1 (drop at any later observation), which is often the first row of a game; this made lead time structurally near zero.
- V1 model weights were not persisted, so exact V1 model scoring cannot be reproduced from saved artefacts; V2 retrains a V1-feature baseline on the V2 train split.
- V1 features and 92% cutoff were present, but the population was 476 games from one day.
### lifecycle
- V1 manager (manager.py/states.py/rules.py) had 6 states, legal transitions, JSONL audit log, duplicate active guard and 4 tests in /tmp (not in repo).
- V1 ENTERED was set directly after CONFIRMED; no explicit submission attempt, bookmaker acceptance or settlement record.
- V1 had no revalidation-before-submission method and no expiry sweep.
- V1 rules used an ambiguous pace_gap sign; the V1 simulation was heuristic and not validated out of sample.

## 5. V2 actions taken
- Built V2 dataset from the 88k clean DB: 79,437 ended BETUAL_NBA games, 6,303,886 actionable observations, chronological split 47,662/15,887/15,888 games.
- Enforced progress <=92 for features and targets; VALID observations only; excluded REPLAY, MISSING_CLOCK and terminal rows.
- Mined patterns on train only; evaluated repeatability on val/test with progress-adjusted lift and BH FDR.
- Evaluated chronological locked test only once for final metrics; thresholds selected on val.
- Added automated lifecycle V2 tests in repo; validated lifecycle on locked test games with game-clustered bootstrap CIs.
- Ran feature ablation: mined sequence features add ~0.0003 test AUC; most V2 lift over V1 comes from additional continuous market/pace features and a small cadence contribution.
- Added research-only continuous learning ledger, error attribution and non-auto-promoting challenger gate module with tests.
- Research only: no production, collector, executor or betting-machine changes.

## 6. V2 data split and label rules
- Dataset builder: `blm_v4/opportunity_research_v2/dataset_v2.py`.
- Population: `clean_games.status='ended'`, `classification='BETUAL_NBA'`, observations `status='VALID'`, `progress_pct <= 92`, explicit line + over/under price + total_points.
- Split: chronological by game's first actionable observation, 60% train / 20% val / 20% locked test.
- Target: future market-total drop of >= D points at any later actionable observation in the same game, kept separate for D=2,3,4,5.
- Outcome label: `clean_games.final_total` when present, else max(total_points) over VALID observations for ended games; 19/19 BETUAL_NBA reference games matched exactly.
- No post-92% observation is used as a feature or as a drop target.

## 7. Reproducibility
- Scripts: `blm_v4/opportunity_research_v2/{dataset_v2.py,patterns_v2.py,variance_v1.py,lifecycle_validation.py}`.
- Large intermediate data: `/srv/blm/data/research/predrop_v2/` (`obs_v2.parquet`, `games_v2.parquet`, `test_scored_v2.parquet`, model artifacts, `audit_counts.json`).
- Deliverables: `PREDROP_V2_AUDIT.md`, `PREDROP_V2_METRICS.json`, `PREDROP_PATTERN_CATALOGUE_V2.csv`, `VARIANCE_ATTRIBUTION_V1.md`, `OPPORTUNITY_LIFECYCLE_V2.md`, `LIFECYCLE_VALIDATION_V2.json`.
