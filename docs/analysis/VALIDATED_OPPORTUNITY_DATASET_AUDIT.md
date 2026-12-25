# Validated Opportunity Dataset Audit (V2)

- Date: 2026-12-25
- Built read-only from: `/home/ubuntu/blm/blm_pokerbet.db` + `/home/ubuntu/blm/blm_metrics_clean.db`
- Output dataset: `docs/analysis/validated_opportunity_dataset_v2.csv` (27,596,445 bytes, 107,705 rows)
- No source DB copied. No production changes.

## Join rules
- Exact `source_game_id` match between market_observations and betual_game_ends.
- Market row must have: `market_type=MatchTotal`, non-null line, non-null over_price, non-null under_price.
- Projection join: nearest `clean_projections` row for same game within 120 seconds of market `captured_at`.
- Final result: latest `betual_game_ends.final_total` for the game.
- No future information used in features (projection row is at/before match window; final total used only as label/outcome).

## Counts
| Metric | Count |
|---|---:|
| Joined rows (market obs + projection + final total) | 107,705 |
| Unique games | 476 |
| Games with any projection match | 476 |
| Market obs with matching projection <=120s | 107,691 |
| Market obs without matching projection | 1,798 |
| Market type | MatchTotal only |
| Competition/class | BETUAL_NBA (107,705 rows) |
| Train/val/test games (chronological) | 285 / 95 / 96 |
| Train rows | 65,676 |

## Data quality / caveats
- `end_evidence=disappeared`, `settlement_state=NULL` for all end rows used. Not reconciled VERIFIED.
- 0 games with home+away != final_total mismatch.
- Only MatchTotal market type has odds+line data on this EC2 source. No first-half/quarter/team-total market odds found.
- This is a research dataset. It is not production.