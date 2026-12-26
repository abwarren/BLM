# Betting Opportunity Discovery — Research Run (V1)

- Date (UTC): 2026-12-25T09:32:45.749222+00:00
- Scope: research only. No production changes. No LLM/RAG.
- Code: `blm_v4/opportunity_discovery/` (engine, EV, probability, ranking, ledger).
- Market DB (odds/lines): /home/ubuntu/blm/blm_metrics_clean.db
- Settlement DB (settled projections): /srv/blm/data/blm_metrics_clean.db

## OPPORTUNITIES FOUND
None. FINAL DECISION: PASS.

## WHY (decision)
- Candidates evaluated: 21114 (real MatchTotal market observations with actual odds/lines).
- Bets selected: 0
- Rejected: 21114
- Backtestable settled candidates (actual odds+line+verified settlement): 0
- Profitability claim: NOT CALCULABLE

## BET DETAILS
No BET. No opportunity met validated criteria with verifiable settlement proof.

## RISK / DATA LIMITS (blocking proof)
- Market DB has odds/lines but no final settlement (`final_total`/`final_settled_total` null).
- Settlement DB has 794 settled projection rows (4 games) but no market odds/lines and no game overlap with market DB.
- Therefore no row has both (actual entry odds+line at checkpoint time) and (verified final settlement).
- Probability model was fit on 794 settled projection rows from 4 games only (cross-DB). This is too small and not market-matched; EV computed from it cannot be treated as validated betting probability.
- The engine enforces PASS when verified settlement proof is missing.

## REJECTED OPPORTUNITIES
All evaluated candidates were rejected. Main rejection reasons:
- (1570) Probability model sample size 38 < 100.
- (1201) Probability model sample size 62 < 100.
- (1024) Probability model sample size 56 < 100.
- (964) EV -1.0000 <= min_ev 0.0200.
- (454) No verified settled result for this game; cannot prove profitability.
- (212) No settled projection data available to estimate win probability; probability not fabricated.
- (125) Edge -0.4286 <= min_edge 0.0200.
- (109) Edge -0.5714 <= min_edge 0.0200.
- (103) EV -0.9999 <= min_ev 0.0200.
- (97) Edge -0.5561 <= min_edge 0.0200.

## BACKTEST (actual historical odds/lines + verified results)
- n=0, wins=0, losses=0, pushes=0, win_rate=None, net_profit_units=0, ROI/bet=None, avg_odds=None
- Only candidates with actual historical odds/line AND verified settlement are backtestable. No synthetic lines/odds used.

## WHAT THE ENGINE DOES (built)
- Reads actual market observations (line, over/under odds, timestamp) read-only.
- Joins nearest projection (<=120s) for projected total/current score/progress.
- Estimates OVER/UNDER/PUSH probability from settled projection residual distribution (no fabricated probability when missing).
- Removes bookmaker margin (two-way). Computes EV per unit for decimal odds.
- Ranks by EV/edge/sample/risk; rejects negative-EV or unproven candidates.
- Writes full ledger (every evaluated candidate, including rejected) and JSON report.
- Returns PASS when no validated opportunity exists.

## NEXT REQUIRED STEP (data)
- Provide/freeze one authoritative dataset that contains both market odds/lines at checkpoint time and verified final settlement for the same games. Then rerun walk-forward backtest and report ROI/drawdown by market/confidence bucket.