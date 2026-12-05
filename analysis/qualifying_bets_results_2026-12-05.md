# Qualifying bets — consolidated results (2026-12-05)

Single consolidated answer to "what did the qualifying bets actually produce?".
Supersedes, and replaces as the working reference, the earlier
`qualifying_bets_consolidated_2026-12-02.md` and
`qualifying_bets_ledger_memo_2026-12-03.md` (kept unedited as dated evidence).

Read-only. Sources:

- `/home/ubuntu/BLM/blm_betting.db` — `bet_candidates`, `bet_executions`,
  `bet_audit` (`mode=ro`, `PRAGMA query_only=1`).
- `/home/ubuntu/BLM/blm_metrics_clean.db` — `clean_games`, `clean_snapshots`
  (`mode=ro`, `PRAGMA query_only=1`), used only to grade the signals against
  actual game totals.

No writes, no service restarts, no config changes.

---

## 1. Answer in one line

**Zero qualifying bets were really placed**, but the signals themselves were
right most of the time: graded against actual finals at the qualifying line,
the UNDER-only qualifying population went **445 won / 197 lost (69.3 %)**
across 642 settled games. The execution pipeline — not the signal — is what
produced 0 fills.

---

## 2. Two different "results" — do not conflate them

| Question | Answer | Source |
|---|---|---|
| How many qualifying bets were placed? | **0** real fills | `bet_executions` |
| How did the qualifying signals grade vs finals? | **69.3 % won** (642 settled) | ledger × clean metrics |
| How much stake was attempted? | 617 attempts / 568 games / 634.41 units / R15,930.41 | `bet_candidates` |
| How much of that converted? | 0 units (40 ACCEPTED rows are `dryrun-*`) | `bet_executions` |

### 2.1 The ledger view (execution results)

- `bet_candidates`: **1,573 moments / 673 games**, 2026-11-02 … 2026-11-30.
  - 109 `outcome='PLACED'`, 1,464 `NOT_PLACED`.
  - **All 109 PLACED rows carry `execution_state='SUBMITTED'` and link to an
    execution with `status='SUBMITTED'`** — not one ACCEPTED. `PLACED` is set
    at candidate time, before the provider resolves. It is a submission
    marker, not a fill. This remains the most misread field in the ledger.
  - 617 stake-bearing attempts / 568 games / 634.4058 units / R15,930.41.
    Of those attempts, **0 reached ACCEPTED**.
- `bet_executions`: **1,758 rows / 1,529 games**, 2026-10-06 … 2026-11-30.

| Status | Rows | Games | Units | Nominal |
|---|---|---|---|---|
| FAILED | 796 | 761 | 673.02 | R28,912.24 |
| SUBMITTED (unresolved) | 447 | 447 | 499.63 | R24,192.63 |
| BLOCKED | 314 | 201 | 354.27 | R5,200.72 |
| UNKNOWN | 161 | 124 | 192.28 | R6,109.84 |
| ACCEPTED | 40 | 40 | 44.83 | R212.64 |

- ACCEPTED rows: **all 40 have `provider_ref LIKE 'dryrun-%'`**, all 40 have
  `simulated_amount` set and `accepted_amount` NULL. There is no non-dryrun
  `provider_ref` anywhere in the table. **No real-money fill exists in this
  database.** 38 of the 40 are 2026-10-06; 2 are 2026-11-16 (both graded WIN,
  see §3.4).
- Resolution gaps: all 447 SUBMITTED rows have `resolved_at_utc IS NULL`;
  UNKNOWN splits 87 `ORPHANED_BY_RESTART` / 74 `PROVIDER_AMBIGUOUS`;
  `reconciliation_state` NULL on every row.
- Top execution errors: `SUBMIT_CONTROL_UNAVAILABLE` 395,
  `ACCOUNT_MISMATCH` 313, `EVENT_NOT_FOUND` 217,
  `BETSLIP_NOT_UPDATED` 53, `REVALIDATION_PACE_BELOW_EXECUTION_THRESHOLD` 30,
  `PROVIDER_UNAVAILABLE` 23, `POSITION_NOT_FOUND` 21, `REVALIDATION_STALE` 19.

### 2.2 Candidate refusal reasons (1,464 NOT_PLACED)

| Reason | Moments |
|---|---|
| duplicate_execution | 636 |
| already_placed | 202 |
| autobet_gate:Z_COHORT_BELOW_Z_FLOOR | 179 |
| FAILED | 153 |
| alert_stale | 130 |
| ACCOUNT_MISMATCH | 68 |
| autobet_gate:Z_COHORT_STALE_Z | 40 |
| autobet_gate:Z_COHORT_MISSING_Z | 25 |
| REVALIDATION_PACE_BELOW_EXECUTION_THRESHOLD | 9 |
| daily_exposure_reached | 7 |
| autobet_gate:TIER_C_Q3_UNAVAILABLE | 5 |
| autobet_gate:NO_FINGERPRINT | 4 |
| PROVIDER_AMBIGUOUS | 2 |
| REVALIDATION_AFTER_EXECUTION_WINDOW | 2 |
| REVALIDATION_LINE_STALE | 1 |
| autobet_off | 1 |

The two dominant reasons (838 of 1,464) are re-arms of the same game moment,
not new opportunities. The live blockers are account identity
(`ACCOUNT_MISMATCH`) and the execution-pace revalidation threshold.

---

## 3. Graded results — signal vs actual finals

Every qualifying moment is `TOTAL / UNDER`. Grading rule: take each game's
**last qualifying attempt** (its line, i.e. the line the board shows), take
the **last non-null observed total** from `clean_snapshots`, then
UNDER wins if `final < line`, push if equal, loses if `final > line`.

Sample: 673 games graded, 0 ungradable. Of those, 642 are `clean_games.status
= 'ended'` and 31 are still `live` (provisional — a late run can flip them).

| Population | Games | Won | Lost | Push | Win rate |
|---|---|---|---|---|---|
| Settled games (ended) | 642 | 445 | 197 | 0 | **69.3 %** |
| Provisional (still live) | 31 | 28 | 3 | 0 | 90.3 % |
| All graded | 673 | 473 | 200 | 0 | 70.3 % |
| Stake-bearing, settled | 539 | 377 | 162 | 0 | 69.9 % |

- Mean margin `final − line` = **−8.74** (final below line by 8.74 points on
  average); median −4.5.
- Units "on the right side" if the stake had filled: 428.0 won vs 154.9 lost
  (settled games). This is a hypothetical, not P&L — no prices are applied.
- The board's `205 games` is operator-side; the reproduced figures are
  **673 candidate games** all-time and **201 BLOCKED games** all-time.
  `16 unconfirmed` still has no single DB predicate (nearest: 12 unresolved
  games on 2026-11-30 → 0; unresolved backlog peaks at 2026-11-29).

### 3.1 By final execution status (settled games)

| Final status | Games | Won | Lost | Notes |
|---|---|---|---|---|
| FAILED | 241 | 167 | 74 | never reached the provider |
| BLOCKED | 163 | 99 | 64 | `ACCOUNT_MISMATCH` |
| SUBMITTED | 125 | 86 | 39 | unresolved, no fold back |
| UNKNOWN | 42 | 20 | 22 | orphaned / provider-ambiguous |
| No execution row | 100 | 57 | 43 | gate refusals only |
| ACCEPTED (dryrun) | 2 | 2 | 0 | see §3.4 |

### 3.2 By qualifying progress

| Progress at last attempt | Won | Lost | Win rate |
|---|---|---|---|
| 60–70 % | 132 | 79 | 62.6 % |
| 70–80 % | 113 | 48 | 70.2 % |
| 80–90 % | 118 | 51 | 69.8 % |
| 90 %+ | 110 | 22 | 83.3 % |

No qualifying attempt was below 60 % progress. Accuracy improves as the game
matures, which is expected — less remaining time means less variance.

### 3.3 2026-11-30 (last day with activity)

35 candidate games, 83 attempts, 12 stake games, 15.0 units / R150 nominal.
Settled result: **20 won / 15 lost**.

### 3.4 The only two ACCEPTED games

| Game | Line | Final | Result |
|---|---|---|---|
| 31582709 | 242.5 | 242 | WIN |
| 31583198 | 202.5 | 193 | WIN |

Both are `dryrun-*` on 2026-11-16. They are the only ACCEPTED rows that can be
graded; they cannot corroborate a real fill.

---

## 4. The board panel (2026-11-30 top 18 games, as displayed)

Attempts / stake / executions from the ledger, graded result from finals:

| game | attempts | stake | executions | board reason | line | final | result |
|---|---|---|---|---|---|---|---|
| 31746321 | 2 | — | — | Z_COHORT_BELOW_Z_FLOOR | 283.5 | 282 | **WIN** |
| 31746241 | 7 | — | — | Z_COHORT_BELOW_Z_FLOOR | 222.5 | 218 | **WIN** |
| 31746047 | 5 | 1.0u | BLOCKED ×3 | Z_COHORT_STALE_Z | 195.5 | 199 | LOSS |
| 31745839 | 3 | — | — | Z_COHORT_BELOW_Z_FLOOR | 184.5 | 191 | LOSS |
| 31745324 | 2 | 1.0u | BLOCKED ×6 | duplicate_execution | 189.5 | 171 | **WIN** |
| 31744961 | 7 | — | — | Z_COHORT_BELOW_Z_FLOOR | 240.5 | 249 | LOSS |
| 31744964 | 4 | — | — | Z_COHORT_BELOW_Z_FLOOR | 218.5 | 224 | LOSS |
| 31743587 | 4 | 2.0u | BLOCKED ×3 | duplicate_execution | 150.5 | 134 | **WIN** |
| 31744735 | 3 | 1.0u | BLOCKED ×3 | alert_stale | 190.5 | 202 | LOSS |
| 31743969 | 3 | — | — | Z_COHORT_BELOW_Z_FLOOR | 199.5 | 208 | LOSS |
| 31743820 | 2 | — | — | Z_COHORT_BELOW_Z_FLOOR | 268.5 | 266 | **WIN** |
| 31743339 | 2 | 2.0u | BLOCKED ×3 | Z_COHORT_STALE_Z | 189.5 | 203 | LOSS |
| 31745242 | 1 | 1.0u | BLOCKED ×2 | ACCOUNT_MISMATCH | 193.5 | 204 | LOSS |
| 31744133 | 1 | — | — | Z_COHORT_BELOW_Z_FLOOR | 193.5 | 186 | **WIN** |
| 31743842 | 1 | — | — | Z_COHORT_BELOW_Z_FLOOR | 185.5 | 182 | **WIN** |
| 31743811 | 1 | 2.0u | BLOCKED ×3 | alert_stale | 213.5 | 209 | **WIN** |
| 31743735 | 1 | — | — | Z_COHORT_BELOW_Z_FLOOR | 188.5 | 184 | **WIN** |
| 31743338 | 1 | — | — | Z_COHORT_BELOW_Z_FLOOR | 205.5 | 198 | **WIN** |
| **total** | **50** | **10.0u** | **23** | 7 blocked / 0 accepted | | | **10 W / 8 L** |

The panel is the top 18 games by last attempt on 2026-11-30; five stake games
(31740603, 31741075, 31741976, 31743092, 31743112) sit below it and account
for the rest of that day's 15.0 units.

---

## 5. Caveats on the grading (read before quoting 69 %)

1. **It is not a betting P&L.** No price/odds are applied; `price` is 1.9 on
   the panel but not stored consistently enough to compute ROI here. The
   69.3 % is signal accuracy at the line, not profit.
2. **Line provenance.** Graded at the last qualifying attempt's line. 269 of
   673 games had more than one distinct line across attempts; a fill would
   have used an earlier line. Earlier-line grading is a follow-up.
3. **Final total is the last observed snapshot**, not `clean_games.final_total`
   (populated on only 1 of these 673 games). 633 of 642 settled games end in
   the 4th quarter at 01:00, so up to ~1 minute of scoring is unobserved.
   31 games are still `live` and are reported separately.
4. **Population is conditional.** These are moments that already passed the
   BLM alert/qualification gate (TOTAL/UNDER, pace shortfall). The 69.3 % is
   the accuracy of that gate, not of the raw model.
5. **Selection is always UNDER** — there are no OVER qualifying moments in
   the ledger, so this says nothing about OVER accuracy.

---

## 6. Bottom line

- Execution result: **0 placed**, 634.41 units attempted, 0 converted; the
  only ACCEPTED rows are 44.83 simulated dry-run units.
- Signal result: **69.3 % of settled qualifying games finished under the
  qualifying line** (445/642), improving to 83.3 % at 90 %+ progress.
- The gap between those two lines is purely execution: account identity
  (`ACCOUNT_MISMATCH`), submit control (`SUBMIT_CONTROL_UNAVAILABLE`), event
  lookup (`EVENT_NOT_FOUND`) and pace revalidation — not price or line.

Files touched: this file only. Both source databases opened read-only.
