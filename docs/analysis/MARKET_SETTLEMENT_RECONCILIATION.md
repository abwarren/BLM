# Market-Settlement Reconciliation (EC2)

- Date: 2026-12-25
- Scope: read-only investigation. No production changes. No collector interruption. No FT verification changes.

## Sources inspected
- `/home/ubuntu/blm/blm_pokerbet.db` (2.0G, collector DB): tables include `games`, `market_observations`, `betual_game_ends`, `reconciliation` (empty), `snapshots`.
- `/srv/blm/data/blm_pokerbet.db` (17M): tables include `game_results`, `result_reconciliation` (VERIFIED/REJECTED/FAILED_ATTEMPT), `games`.
- `/home/ubuntu/blm/blm_metrics_clean.db` (clean projections/market observations).
- `/srv/blm/data/blm_metrics_clean.db` (clean projections, no market observations).

## Phase 1 findings
- Historical market observations (with line+over/under odds): `blm_pokerbet.db.market_observations` (124,054 rows; 532 games for MatchTotal with line+odds).
- Verified final scores (reconciliation process): `srv/blm/data/blm_pokerbet.db.game_results` + `result_reconciliation` (1,763 VERIFIED outcomes; 1,688 games with final_total in game_results). Different game population (older).
- Collector end-of-game captures: `blm_pokerbet.db.betual_game_ends` (1,208 rows; 480 games with final_total). `end_evidence=disappeared`, `settlement_state=NULL` for all rows. This is NOT the same as result_reconciliation VERIFIED.
- source_game_id is present in all relevant tables. Same ID format (e.g. `32015193`, `31866416#i2`).

## Phase 2 reconciliation (by exact source_game_id)
| Metric | Count |
|---|---:|
| MatchTotal games with line+over+under odds | 532 |
| Games with betual_game_ends final_total | 480 |
| Matching games (market + end, same source_game_id) | 476 |
| Market games unmatched to end | 56 |
| End games unmatched to market | 4 |
| Matched games also in srv game_results (reconciliation DB) | 0 |
| Matched games also VERIFIED in srv result_reconciliation | 0 |

Unmatched market games reason: 56 had no `betual_game_end` row (likely live/incomplete at capture time).

## Identity check
- Join key used: exact `source_game_id` (string equality). No timestamp-only join.
- Sanity check: 0 matched games where `final_home + final_away != final_total` (diff>1).
- Game metadata (classification/home/away/competition) comes from same `games` row by same `source_game_id`.

## Final answer (evidence)
**Yes, with an important caveat.**
- YES: 476 same games can be joined by exact `source_game_id` with actual MatchTotal line + OVER odds + UNDER odds + projection (107,691 market observations matched to projection within 120s) + final total from `betual_game_ends`.
- CAVEAT: those final totals are collector end captures (`end_evidence=disappeared`, `settlement_state=NULL`), not `result_reconciliation` VERIFIED records. The VERIFIED reconciliation store covers a different (older) game population with no market-observation overlap on this EC2 dataset.
- Therefore the dataset is backtestable for mechanics/EV calculations, but settlement truth quality is weaker than the established BLM reconciliation process. Before production use, matched games should be confirmed through the established FT/result reconciliation process.