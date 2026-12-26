# Opportunity Backtest V2 (Walk-Forward)

- Date: 2026-12-25
- Scope: research only. No production changes.
- Data: joined dataset (see `VALIDATED_OPPORTUNITY_DATASET_AUDIT.md`).
- Settlement label: `betual_game_ends.final_total` (end_evidence=disappeared, NOT reconciled VERIFIED).

## Method
- Chronological split by game time: 285 train / 95 val / 96 test games (no shuffle).
- Probability model: normal residual model `final_total - projected_final_total` fit on TRAIN rows only; progress-decile std when sample >=30.
- For each test/val row, computed P(OVER), P(UNDER), P(PUSH), removed two-way bookmaker margin, computed EV per 1-unit stake using actual odds.
- Selection rule for "BET candidate": EV > threshold AND edge > threshold.
- Backtest used actual historical odds/lines and final total labels. No synthetic odds/lines.

## Test results (locked test period, 96 games)

### Selection: EV>0 & edge>0
| Metric | Value |
|---|---:|
| n | 18325 |
| wins | 7667 |
| losses | 10658 |
| pushes | 0 |
| win_rate | 0.41839 |
| net_profit_units | -3752.27 |
| roi_per_bet | -0.204762 |
| avg_odds | 1.936374 |
| avg_ev | 0.407872 |
| max_drawdown_units | -3752.27 |

### Selection: EV>0.02 & edge>0.02
| Metric | Value |
|---|---:|
| n | 17817 |
| wins | 7428 |
| losses | 10389 |
| pushes | 0 |
| win_rate | 0.416905 |
| net_profit_units | -3680.6 |
| roi_per_bet | -0.206578 |
| avg_odds | 1.938889 |
| avg_ev | 0.419217 |
| max_drawdown_units | -3680.6 |

### Selection: EV>0.05 & edge>0.02
| Metric | Value |
|---|---:|
| n | 17052 |
| wins | 7091 |
| losses | 9961 |
| pushes | 0 |
| win_rate | 0.415846 |
| net_profit_units | -3541.08 |
| roi_per_bet | -0.207664 |
| avg_odds | 1.942548 |
| avg_ev | 0.43647 |
| max_drawdown_units | -3541.08 |

## Validation results (for comparison only, not final proof)
### EV>0.02 & edge>0.02
- n=20061, win_rate=0.419072, net_profit_units=-4020.57, ROI=-0.200417, max_dd=-4034.04

## Interpretation (honest)
- The model-estimated EV was positive on many rows, but realized results were negative on the locked test period (ROI about -20.7% for EV>0.02 selection).
- This means this simple probability model is miscalibrated for betting decisions. Model EV did not translate to real profit.
- This is NOT evidence of a profitable strategy. It is evidence that the join works and that naive projection-residual EV is not sufficient.
- Settlement labels are end-capture (`disappeared`), not reconciled VERIFIED. That adds label-quality risk.

## Can BLM connect prices to results for same games?
Yes for 476 games / 107,691 MatchTotal observations (exact source_game_id join, odds+line+projection+end total). No for VERIFIED-reconciliation overlap on current EC2 data. Profitability backtest is mechanically possible; current naive model is not profitable.