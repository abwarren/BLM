# Qualifying bets — PROVEN finals from the results feed (2026-12-05)

Operator asked why the QUALIFYING BETS panel showed no result for the listed
games.  Cause: **there was no stored final**, not a rendering bug.  This file
supersedes the UNDER/OVER percentages in
`qualifying_bets_under_over_2026-12-05.md` (that memo graded against the last
recorded snapshot total, which stops before the end of the game).

## Why the results were missing

- `blm_pokerbet.db` has a torn tail (`database disk image is malformed` from
  ~rowid 19.9 M of `game_results`).  The newest readable `game_results` row is
  2026-11-21; rows after that are on unreadable pages.
- The settle / reconcile / scorecard / stats workers fail on every pass with
  the same error, so nothing has been written since.
- Of the 673 qualifying games, `clean_games` holds `final_result_status =
  'UNKNOWN'` for 642 and a real `final_total` for exactly **1**.
- The panel correctly rendered `—` rather than implying a result it could not
  prove.

The salvage probe (`pokerbet_salvage_rebuild_2026-12-02.md`) already showed the
newest `game_results` rows are not recoverable from that file.  Repair of the
37 GB database remains an operator-gated decision.

## What was recovered, and how

The **eu-swarm results feed** is the same authority the PokerBet results page
uses (`get_result_games`, sport_id 3).  `scripts/backfill_candidate_finals.py`
reads the 673 qualifying ids read-only, asks the feed for each fixture day in
small batches, matches on the feed's exact `game_id`, and writes
`candidate_finals.json` (atomically, in the data root).  Result: **673 / 673**
games matched with a full final score line.

`GET /api/v4/betting/candidate-finals` serves those finals, with
`game_results` always taking precedence and the feed sidecar filling only the
games the store cannot prove.  The panel's result column now grades every
listed row, not just the newest 200.

## Corrected results — real finals vs each game's LAST qualifying line

| Population | Games | UNDER | OVER | Under % |
|---|---|---|---|---|
| All qualifying games | 673 | **399** | **274** | **59.3 %** |
| `PLACED` marker | 109 | 69 | 40 | 63.3 % |
| Not placed | 564 | 330 | 234 | 58.5 % |

Attempt level (1,573 rows, each graded against its own line): **933 UNDER /
640 OVER (59.3 %)**.  No pushes — no final landed exactly on a qualifying line.

The earlier 70.4 % UNDER figure was an artefact of grading against truncated
snapshots (the last snapshot is typically mid-Q4, below the true final).

## Caveats

- Feed finals are matched by exact `game_id`; no team-name inference.
- 48 games (all 2026-11-19) were silently dropped by a 31-day single-batch
  query and are recovered by the batched, retried implementation.
- The sidecar is a snapshot of the feed at 2026-12-05T18:21Z; re-run the
  script to refresh it.  It does not repair `game_results` and does not make
  the settle workers healthy again.
