# OPPORTUNITY DISCOVERY V2

Research only. No production changes. No collector interruption. No LLM/RAG.

## 0. Correction applied in this run

This run applies two corrections requested after the first V2 run:

1. Prediction cutoff at 92% game progress: only market observations with progress_pct <= 92 are actionable. Post-cutoff observations are excluded from prediction generation and strategy evaluation.
2. Betual final totals are retained as trusted outcome labels (end_evidence=disappeared, settlement_state=NULL). Finals are outcome labels, never prediction inputs. Score-consolidation rules are preserved; the existing FT verification pipeline is not modified.

Prior V2 evidence (first run, no cutoff) is preserved in `OPPORTUNITY_BACKTEST_V2.md` / `opportunity_backtest_v2_summary.json` (residual normal model: 41.69% win rate, -20.66% ROI on 17,817 test bets).

## 1. Prior V2 evidence (preserved)

The previous chronological MatchTotal backtest (residual normal model, no strategy filter) is preserved in `OPPORTUNITY_BACKTEST_V2.md` / `opportunity_backtest_v2_summary.json`.

## 2. Dataset and splits

- Source DB: `/home/ubuntu/blm/blm_pokerbet.db` (market_observations + betual_game_ends), joined by `source_game_id`.
- Total matched observations: 107,705 (476 games).
- Actionable observations after 92% cutoff: 106577 (excluded 1128 above cutoff).
- Chronological split by earliest captured_at per game: 285 train / 95 val / 96 test games.
- Outcome labels: Betual `final_total` (trusted source per BLM rules).

## 3. Phase 1 - Settlement quality

- 476 games matched between market_observations and betual_game_ends.
- All `end_evidence=disappeared`, `settlement_state=NULL`; final scores internally consistent (home+away==final_total for all).
- Betual finals are retained as trusted outcome labels per the BLM rule; they are not rejected because end_evidence=disappeared or settlement_state=NULL.
- Reconciliation with `/srv/blm/data/blm_pokerbet.db` (result_reconciliation VERIFIED) showed 0 overlap; this is a reconciliation gap, not proof that end captures are wrong.
- Recommendation: periodic reconciliation via the existing FT process (preserved, not modified).

## 4. Strategies tested

54 simple, pre-declared strategies (OVER and UNDER tested separately). Thresholds fixed before reading locked test.

## 5. Validation-gate-passing strategies (val ROI>0, val bets>=30, val games>=10)

| Strategy | Dir | Val ROI | Val bets | Val games | Test ROI | Test bets | Test games | Test net | Test WR 95% CI |
|---|---|---|---|---|---|---|---|---|---|
| S4_UNDER_line_moved_down_ge_2 | UNDER | +0.0959 | 8950 | 92 | +0.1092 | 8609 | 92 | +939.84 | [0.560,0.581] |
| S4_UNDER_line_moved_down_ge_4 | UNDER | +0.0873 | 6759 | 81 | +0.1173 | 6279 | 83 | +736.25 | [0.561,0.586] |
| S4_UNDER_line_moved_down_ge_6 | UNDER | +0.0722 | 4917 | 68 | +0.1548 | 4510 | 69 | +698.11 | [0.581,0.610] |
| S2_UNDER_pace_gap_le_neg3 | UNDER | +0.0428 | 1092 | 38 | +0.1080 | 508 | 26 | +54.87 | [0.541,0.627] |
| S3_UNDER_line_minus_fair_ge_5 | UNDER | +0.0312 | 4821 | 90 | +0.1680 | 5528 | 87 | +928.95 | [0.631,0.656] |

## 6. Top test ROI (informational only, not selection)

- S5_UNDER_late_line_minus_proj_ge_5: test ROI +0.5600, bets 4, games 1, net +2.24, val ROI +0.6533
- S2_UNDER_pace_gap_le_neg5: test ROI +0.3042, bets 179, games 15, net +54.46, val ROI -0.0367
- S10_UNDER_slow_recent_pace_proj10: test ROI +0.1920, bets 117, games 22, net +22.46, val ROI -0.3394
- S3_UNDER_line_minus_fair_ge_5: test ROI +0.1680, bets 5528, games 87, net +928.95, val ROI +0.0312
- S4_UNDER_line_moved_down_ge_6: test ROI +0.1548, bets 4510, games 69, net +698.11, val ROI +0.0722
- S6_UNDER_early_line_minus_proj_ge_15: test ROI +0.1545, bets 185, games 18, net +28.59, val ROI -0.3866
- S1_UNDER_line_minus_proj_ge_15: test ROI +0.1517, bets 190, games 18, net +28.82, val ROI -0.3866
- S3_UNDER_line_minus_fair_ge_10: test ROI +0.1323, bets 2904, games 73, net +384.29, val ROI -0.0914
- S1_UNDER_line_minus_proj_ge_10: test ROI +0.1175, bets 397, games 28, net +46.65, val ROI -0.3438
- S4_UNDER_line_moved_down_ge_4: test ROI +0.1173, bets 6279, games 83, net +736.25, val ROI +0.0873
- S4_UNDER_line_moved_down_ge_2: test ROI +0.1092, bets 8609, games 92, net +939.84, val ROI +0.0959
- S2_UNDER_pace_gap_le_neg3: test ROI +0.1080, bets 508, games 26, net +54.87, val ROI +0.0428

## 7. Per-game (one qualifying checkpoint per game) control

To reduce checkpoint correlation, each strategy is also evaluated taking only the first qualifying checkpoint per game.

### S4_UNDER_line_moved_down_ge_2
- train: bets 262 (=games 262), WR 0.5115, ROI +0.0639, net +16.75, maxDD 20.67
- val: bets 92 (=games 92), WR 0.5543, ROI +0.1751, net +16.11, maxDD 5.00
- test: bets 92 (=games 92), WR 0.6196, ROI +0.2904, net +26.72, maxDD 5.96

### S4_UNDER_line_moved_down_ge_4
- train: bets 229 (=games 229), WR 0.5284, ROI +0.1295, net +29.66, maxDD 15.18
- val: bets 81 (=games 81), WR 0.5556, ROI +0.1886, net +15.28, maxDD 4.80
- test: bets 83 (=games 83), WR 0.5904, ROI +0.2696, net +22.38, maxDD 5.50

### S4_UNDER_line_moved_down_ge_6
- train: bets 199 (=games 199), WR 0.5126, ROI +0.1136, net +22.60, maxDD 10.90
- val: bets 68 (=games 68), WR 0.6029, ROI +0.3228, net +21.95, maxDD 4.00
- test: bets 69 (=games 69), WR 0.5797, ROI +0.2583, net +17.82, maxDD 4.00

### S2_UNDER_pace_gap_le_neg3
- train: bets 106 (=games 106), WR 0.4340, ROI -0.2005, net -21.25, maxDD 30.02
- val: bets 38 (=games 38), WR 0.5526, ROI +0.0513, net +1.95, maxDD 4.32
- test: bets 26 (=games 26), WR 0.4615, ROI -0.1223, net -3.18, maxDD 9.16

### S3_UNDER_line_minus_fair_ge_5
- train: bets 265 (=games 265), WR 0.5698, ROI +0.0040, net +1.05, maxDD 21.46
- val: bets 90 (=games 90), WR 0.5889, ROI +0.0384, net +3.46, maxDD 7.46
- test: bets 87 (=games 87), WR 0.6552, ROI +0.1520, net +13.22, maxDD 4.38

## 8. Phase 6 - Opportunity explanation

For every qualifying opportunity the system records: detected signal, OVER/UNDER reason, numerical drivers (line, first-observed line, line_move_from_open, fair_total, line_minus_fair, progress_pct, pace_gap, projected_final_total), bookmaker line and odds at observation time, model/market expectation, historical evidence (validation and locked-test tables), risks, and independently tested performance.

## 9. Phase 7 - Ranking

Best validation-selected strategy (by validation ROI, not test): **S4_UNDER_line_moved_down_ge_2**.
Locked-test (all bets): ROI +0.1092, net +939.84 units, bets 8609, games 92, WR 0.5707, 95% CI [0.560,0.581], max DD 118.73, avg odds 1.970.

Ranking caveat: best among tested simple rules under a small locked test (96 games) and Betual end labels used as outcomes. Candidate, not production betting proof.

## 10. Final decision

**No profitable strategy is established as verified.**

Evidence-backed candidate signals exist (UNDER after line moves down; UNDER when fair total is below line) with positive validation and positive locked-test ROI on this dataset under the 92% cutoff. But the result is not sufficient for a profitability claim because: (1) outcome labels are Betual end captures used as trusted outcomes but not re-verified via FT reconciliation (0 overlap with verified store), (2) locked test is 96 games / one recent period / BETUAL_NBA / MatchTotal only, (3) checkpoint observations are correlated, (4) one-per-game confidence intervals are wide, and (5) no independent out-of-period verified replication exists.

Required next step before any betting claim: reconcile these 476 games (or a larger set) through the existing FT/result reconciliation process to obtain VERIFIED finals, then re-run the same locked-split strategy comparison on verified outcomes.

## Files produced

- `docs/analysis/OPPORTUNITY_DISCOVERY_V2.md` (this report)
- `docs/analysis/STRATEGY_COMPARISON_V2.csv` (54 strategy rows, train/val/test metrics per checkpoint and per game)
- `docs/analysis/LOCKED_TEST_RESULTS_V2.json` (machine-readable results + one-per-game summary + phase 1 evidence)
- `docs/analysis/QUALIFIED_OPPORTUNITIES_V2.csv` (test-split rows for validation-gate-passing strategies)
