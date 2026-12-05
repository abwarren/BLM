# Qualifying bets — UNDER/OVER results by placement status (2026-12-05)

Direct answer to: **did each qualifying bet finish UNDER or OVER, whether or
not it was placed?** Read-only; companion to
`qualifying_bets_results_2026-12-05.md` (which covers the execution ledger
and the projection/accuracy view).

Sources, both `mode=ro` + `PRAGMA query_only=1`:

- `/home/ubuntu/BLM/blm_betting.db` — `bet_candidates`, `bet_executions`.
- `/home/ubuntu/BLM/blm_metrics_clean.db` — `clean_games`,
  `clean_snapshots`.

Per-game artefact: `analysis/qualifying_bets_under_over_2026-12-05.csv`
(673 rows: game, day, attempts, PLACED marker, line, final, UNDER/OVER,
game status, execution statuses, units).

---

## 1. Headline

| Population | Games | Ended UNDER | Ended OVER | Under % |
|---|---|---|---|---|
| All qualifying games | 673 | **474** | **199** | **70.4 %** |
| Settled only (`clean_games.status='ended'`) | 642 | 446 | 196 | 69.5 % |
| Still live at cut-off (provisional) | 31 | 28 | 3 | 90.3 % |

Every qualifying moment is `TOTAL / UNDER`, so "UNDER" = the bet would have
won, "OVER" = it would have lost. No pushes occurred (no final total landed
exactly on a qualifying line).

---

## 2. The split the question asks for — placed vs not placed

Two different meanings of "placed" exist in this ledger; both are shown.

### 2.1 Ledger `outcome` marker

`outcome='PLACED'` is written at candidate time, before the provider
resolves. All 109 such rows are actually `SUBMITTED`; it is a submission
marker, not a fill.

| Group | Games | UNDER | OVER | Under % |
|---|---|---|---|---|
| `PLACED` marker | 109 | 79 | 30 | **72.5 %** |
| Not placed | 564 | 395 | 169 | **70.0 %** |
| `PLACED` marker, settled | 101 | 72 | 29 | 71.3 % |
| Not placed, settled | 541 | 374 | 167 | 69.1 % |

### 2.2 Real fill (ACCEPTED execution)

**Zero of the 673 qualifying games ever reached ACCEPTED.** The only
ACCEPTED executions in the database are two `dryrun-*` rows (games 31582709
and 31583198, 2026-11-16), and neither game has a `bet_candidates` row.
So the placed-versus-not distinction above is marker-level only: the
complete real-fill subset is empty.

### 2.3 By execution outcome actually reached

| Execution rollup | Games | UNDER | OVER | Under % |
|---|---|---|---|---|
| FAILED | 243 | 188 | 55 | 77.4 % |
| BLOCKED | 198 | 123 | 75 | 62.1 % |
| SUBMITTED (unresolved) | 125 | 93 | 32 | 74.4 % |
| No execution row | 105 | 69 | 36 | 65.7 % |
| UNKNOWN | 2 | 1 | 1 | 50.0 % |
| ACCEPTED | 0 | — | — | — |

Units attempted, grouped by result: **481.0 units finished UNDER, 153.4
finished OVER** (of 634.41 attempted; the rest were on the 31 provisional
games). Marker-`PLACED` units: 117.6 UNDER / 37.9 OVER.

---

## 3. At the moment level (1,573 qualifying attempts)

Each attempt graded against its own recorded line:

| Population | Attempts | UNDER | OVER | Under % |
|---|---|---|---|---|
| All attempts | 1,573 | 1,061 | 512 | 67.5 % |
| Settled games | 1,514 | 1,007 | 507 | 66.5 % |
| `PLACED` marker attempts | 109 | 79 | 30 | 72.5 % |
| Not placed attempts | 1,464 | 982 | 482 | 67.1 % |

Attempt-level percentages are lower than game-level because multiple
attempts on the same game are correlated and re-arm at drifted lines.

---

## 4. The visible 18-game panel (2026-11-30)

Same rows the dashboard shows, graded:

| game | attempts | placed marker | line | final | result | execution |
|---|---|---|---|---|---|---|
| 31746321 | 2 | no | 283.5 | 282 | **UNDER** | — |
| 31746241 | 7 | no | 222.5 | 218 | **UNDER** | — |
| 31746047 | 5 | no | 195.5 | 199 | OVER | BLOCKED |
| 31745839 | 3 | no | 184.5 | 191 | OVER | — |
| 31745324 | 2 | no | 189.5 | 171 | **UNDER** | BLOCKED |
| 31744961 | 7 | no | 240.5 | 249 | OVER | — |
| 31744964 | 4 | no | 218.5 | 224 | OVER | — |
| 31743587 | 4 | no | 150.5 | 134 | **UNDER** | BLOCKED |
| 31744735 | 3 | no | 190.5 | 202 | OVER | BLOCKED |
| 31743969 | 3 | no | 199.5 | 208 | OVER | — |
| 31743820 | 2 | no | 268.5 | 266 | **UNDER** | — |
| 31743339 | 2 | no | 189.5 | 203 | OVER | BLOCKED |
| 31745242 | 1 | no | 193.5 | 204 | OVER | BLOCKED |
| 31744133 | 1 | no | 193.5 | 186 | **UNDER** | — |
| 31743842 | 1 | no | 185.5 | 182 | **UNDER** | — |
| 31743811 | 1 | no | 213.5 | 209 | **UNDER** | BLOCKED |
| 31743735 | 1 | no | 188.5 | 184 | **UNDER** | — |
| 31743338 | 1 | no | 205.5 | 198 | **UNDER** | — |
| **total** | **50** | **0** | — | — | **10 UNDER / 8 OVER** | 7 BLOCKED, 0 accepted |

No panel game carried a `PLACED` marker, despite 8 stake attempt rows across
7 games — those attempts were submitted but every execution came back
BLOCKED. The panel's displayed line can differ by a point from the ledger's
last attempt line for a handful of games (for example 31746047 shows 194.5
on the board at the stake attempt vs 195.5 at the last re-arm); the grading
uses the last attempt line so it is consistent with the companion results
file.

---

## 5. Daily results (29 qualifying days, 2026-11-02 … 11-30)

| Day | Games | UNDER | OVER |
|---|---|---|---|
| 2026-11-21 | 34 | 22 | 12 |
| 2026-11-22 | 17 | 10 | 7 |
| 2026-11-23 | 72 | 47 | 25 |
| 2026-11-24 | 61 | 45 | 16 |
| 2026-11-25 | 41 | 25 | 16 |
| 2026-11-26 | 38 | 28 | 10 |
| 2026-11-27 | 31 | 20 | 11 |
| 2026-11-28 | 19 | 11 | 8 |
| 2026-11-29 | 24 | 18 | 6 |
| 2026-11-30 | 35 | 20 | 15 |

The full 29-day breakdown and every game are in the CSV. Early November
(11-02 … 11-06) was 100 % UNDER on small samples (4–22 games/day); the rate
settles into the 57–79 % range once volume picks up from 11-12 onward.

---

## 6. Method and sensitivity

- **Line:** the last qualifying attempt's `line`. **Final:** the last
  non-null `total_points` for that game (`clean_games.final_total` exists on
  only one of these games). UNDER if `final < line`, OVER if `final > line`.
- **Selection:** all 1,573 attempts are `TOTAL / UNDER`; there is no OVER
  qualifying population in the ledger.
- **Line drift sensitivity:** grading at the first qualifying line instead
  gives 463 UNDER / 210 OVER (68.8 %) — 52 of 673 games flip, so the
  headline is stable to within ~1.6 pp. Grading only at stake-attempt lines
  gives 397 UNDER / 171 OVER (same as last-line for stake games).
- **Provisional:** 31 games are still `status='live'`; they are counted
  separately and are 28 UNDER / 3 OVER.
- **One-row cross-file difference:** the companion results file reports
  445 UNDER / 197 OVER on 642 settled games; this file reports 446 / 196.
  The cause is a single game with two attempts at the same `at_utc`, where
  the two queries pick different rows of the tie. All-time and attempt-level
  totals agree.
- **Not P&L:** no odds are applied. The result is direction against the
  line, not money won.

---

## 7. One-line answer

Of 673 qualifying games, **474 finished UNDER (70.4 %) and 199 finished OVER
(29.6 %)**. Split by the ledger's placement marker: **79 UNDER / 30 OVER for
the 109 "PLACED" games (72.5 %)** versus **395 UNDER / 169 OVER for the 564
not placed (70.0 %)** — but **none of them was actually placed with the
provider**; every real execution was BLOCKED, FAILED or left unresolved.
