# BLM Strategy V2 — Data Quality Audit

**Scope:** LOCAL ONLY. Research-only. No production changes.

## 1. Settlement coverage

- Total clean-settled games: 156 (137 CYBER train, 19 BETUAL total).
- Strict raw-OK-agree (verified): 90 (86 CYBER, 4 BETUAL), all in train split.
- Raw DB readable: 65,600 of ~71,969 game_results rows before malformed page.
- Test split: 5,863 candidate games, 2,831 accepted by frozen rule, 0 independently verified raw finals.

## 2. Missing fields

- OE confidence: not stored for settled games. market_fair_difference is a proxy only,
  never reported as OE confidence.
- Foul/free-throw/overtime fields: absent from clean DB. Game-condition checks use
  only available fields (period, clock, progress, score, pace, projection, market).
- Q3 pace (q3_ppm, q3_league_avg): not stored in clean DB. Blocks C3/C5/R2 evaluation.
- Competition slug / league-average pace: not stored in clean DB (only classification).
  C1 evaluable only with raw-DB reconstruction (point-in-time), which returned
  unavailable for all test-split games in this audit.
- Closing odds: partially available; CLV uses line movement (entry_line - closing_line).

## 3. Settlement gates applied

Primary (scorable) population requires:
- Raw settlement source readable.
- Raw status OK.
- Raw final total == clean final total.
- Game in correct chronological split.
- Opportunity generated from entry-time information only.

Secondary (unverified) population: candidate/accepted opportunities without verified
outcome. Used for volume, acceptance rate, rejection reasons, market availability.
Never used to claim verified ROI.

## 4. Test-split limitation

Test split has 0 independently verified raw finals. All profitability metrics on
the test split are NOT SCORABLE. Unverified outcomes are reported separately and
labelled `UNVERIFIED — NOT INCLUDED IN PROFITABILITY SCORING`.

## 5. Raw DB recovery

Blocked: 14 GB free, 80 GB required. No repair attempted this session.

## 6. No data fabrication

No market prices, odds, outcomes, or settlements were fabricated. Missing values
reported as unavailable.
"""