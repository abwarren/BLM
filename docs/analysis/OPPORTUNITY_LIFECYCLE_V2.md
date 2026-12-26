# Opportunity Lifecycle Manager V2 and Validation (research only)

Research only. No production integration. No collector, executor or betting-machine changes.

## 1. Audit of V1 lifecycle manager
- V1 module `blm_v4/opportunity_lifecycle/` had 6 states, legal-transition map, JSONL audit log, duplicate active-candidate guard, and 4 tests in `/tmp/test_lifecycle.py` (outside the repo).
- V1 did not record full candidate fields required by the directive (detection timestamp, line, odds, progress, prediction, signals, model version, reason).
- V1 conflated confirmation with entry: ENTERED was set directly after CONFIRMED without a submission attempt, bookmaker acceptance or settlement record.
- V1 had no explicit pre-submission revalidation, no expiry sweep, and no deterministic clock for replay.
- V1 confirmation rules were heuristic; the pace-gap sign comment was ambiguous and could reject UNDER-supportive pace.
- V1 simulation output (1,099 candidates, 577 confirmed, 505 rejected, 17 expired) is a heuristic research simulation, not a validated strategy.

## 2. V2 changes
- Candidate stores game ID, detection timestamp, market line, odds, progress, prediction, supporting signals, model version and creation reason.
- Confirmation requires ALL mandatory multi-signal rules (no single signal confirms): progress window, data freshness, predictive evidence, market price edge, expected value, reasonable odds, scoring pace supporting UNDER, no sharp line up-spike, volatility limit, prediction uncertainty limit.
- Revalidation immediately before submission; failure rejects the candidate.
- Submission attempts are recorded separately; ENTERED only on bookmaker acceptance.
- Settlement is recorded on ENTERED opportunities without changing lifecycle state.
- Expiry sweep (`expire_due`) for passed entry windows; duplicate entry guard covers active and ENTERED candidates.
- Deterministic clock injection for historical replay; every transition has timestamp, reason, previous state, new state and evidence.
- Automated tests: `tests/test_opportunity_lifecycle_v2.py` (13 tests, all passed).

## 3. Replay validation on locked test games
- Universe: 15888 test games, 414554 observations.
- One candidate per game (first qualifying observation): progress 70-92, p_drop3 >= 0.5, line >= fair.
- Candidates: 5562; ENTERED/CONFIRMED: 26; REJECTED: 5471; EXPIRED: 65; CANCELLED: 0.
- Confirmation rate: 0.0047; rejection rate: 0.9836; expiry rate: 0.0117.
- Val-selected confirmation thresholds: p_drop>=0.60, line-fair>=1.0, ev>-0.10, pace_gap>-1.0, market_age<=15s, line_vol_5<=2.0, line_delta_1<=2.0, uncertainty<=0.40, odds 1.30-3.00, progress 70-92. Val candidate-row pass share 13.9%.

| Strategy | Bets (games) | Wins | Losses | Pushes | Win rate | ROI % | ROI 95% CI | Net units | Max DD units | Avg EV |
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|
| Immediate entry | 5562 (5562) | 3242 | 2320 | 0 | 0.583 | -5.56 | [-7.61, -3.42] | -309.28 | -321.51 | -0.1223 |
| Candidate then confirm | 26 (26) | 17 | 9 | 0 | 0.654 | 14.12 | [-20.54, 47.01] | 3.67 | -2.00 | 0.4906 |
| No entry | 0 | 0 | 0 | 0 | n/a | 0.00 | n/a | 0.00 | 0.00 | n/a |

### Waiting time and warning
- Average waiting time candidate->entry: 0.40 min (median 0.25).
- Confirmed entries with a future >=3 point line drop: 20; median warning time candidate->drop: 1.35 min.
- Price effect at confirmation vs candidate line: mean change 0.31, lower 0.115, higher 0.385.

## 4. Verdict
- INSUFFICIENT SAMPLE: fewer than 30 confirmed entries on locked test.
- NO PROVEN PROFITABLE EDGE: confirmed ROI 95% CI includes zero (or insufficient sample).
- CONFIRMATION ROI > IMMEDIATE on this test (14.12% vs -5.56%), but check CIs and sample.
- NOT PRODUCTION-READY. No production integration, no automatic promotion.

## 5. Limits
- One candidate per game; repeated checkpoints from one game are not independent bets.
- Bootstrap CIs resample game-clustered entries with replacement (2000 draws, seed 42).
- Confirmation thresholds were selected on the val split only (val candidate-row pass share 13.9%); not tuned on the locked test.
- Betual final totals remain the trusted label; the 88k V2 dataset uses derived max(total_points), validated 19/19 on reference games.
- Research only. No production, collector, executor or betting-machine changes.
- Input distribution shifted from val to test (candidate-row line-fair median 22.0 on val vs 2.5 on test; median EV +0.42 on val vs -0.21 on test), so the val-selected confirmation config confirmed only 26 of 5,562 test candidates.
