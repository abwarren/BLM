# Cohort key — TC-* (as at 2026-11-26 15:40 SAST / 13:40 UTC)

Status marker: this file dates the cohort documentation. It is the written record
of what the table means, what the deployed engine actually runs, and where the two
have drifted apart.

Sources of truth, in order:
1. `blm_v4/trade_cohorts.py` — `COHORTS`, `COHORT_ORDER`, `cohort_legs()`, `resolve_cohort()`
2. the systemd drop-ins in `~/.config/systemd/user/blm-server.service.d/` (last filename wins per key)
3. this file — the human-readable key, dated

## The table, as published in the UI

Every alert carries the code of the tightest cohort it satisfies. Legs:
pace = required pts/min ÷ league-average pace (**strict >**) ·
shortfall = required − actual pts/min (**≥**) ·
price = UNDER price floor (**≥**).

| Code | Name | Pace | Shortfall | Price | Meaning |
|---|---|---|---|---|---|
| TC-X | ELITE | >1.16 | ≥−0.50 | ≥1.60 | 16 % over league pace — tightest pace rung, ~8 bets/day |
| TC-E | EDGE | >1.12 | ≥−0.50 | ≥1.60 | 12 % over league pace, ~13/day |
| TC-S | SHARP | >1.08 | ≥−0.50 | ≥1.60 | 8 % over league pace, ~25/day |
| TC-C | CORE | >1.04 | ≥−0.50 | ≥1.60 | the old alert-era pace bar, ~50/day |
| TC-W | WIDE | >1.00 | ≥−0.50 | ≥1.60 | the live gate — everything the engine will take, ~88/day |
| TC-D | DEEP | >1.00 | ≥0.50 | ≥1.60 | shortfall route: half a point/min under the required rate |
| TC-C+ | CORE+ | >1.04 | ≥0.25 | ≥1.80 | CORE pace + shortfall + a price floor |

Every cohort also requires progress 75–92 %, scored points ≥ 70, and excludes the
Cyber 2K26 simulated feed (the line-move leg is OFF).

The cohorts nest (TC-X ⊂ TC-E ⊂ TC-S ⊂ TC-C ⊂ TC-W), so a game is tagged with the
tightest one it satisfies and the tooltip lists every cohort that holds.

## Added since that table: TC-Z

| Code | Name | Pace | Shortfall | Price | Extra leg | Meaning |
|---|---|---|---|---|---|---|
| TC-Z | ZONE | >1.04 | ≥−0.50 | ≥1.60 | z ≥ 2.0, band 75–92 | fair-vs-market deviation, side route (2026-11-26) |

TC-Z is a SIDE route like TC-D: its own dimension, its own late band. It is not in
the UI table yet because that table is a static block in `index.html`.

## Deployed vs documented — two live discrepancies

1. **The band.** The table and the paragraph say progress 75–92 %. The deployed
   engine reads **60–92 %**: `99zzzz-trade-band-60.conf` sets
   `TRADE_MIN_PROGRESS_PCT=60`, and the fast-lane pass log shows candidates admitted
   from 60 %. Either the drop-in goes back to 75 or the table is wrong — as of this
   date the RUNNING value is 60, so the table under-describes what is traded.
2. **The volume figures** (`~8/13/25/50/88 bets/day`) are from the original
   measurement date, not today. The 30-day ledger holds 542 candidate games across
   all cohorts ≈ 18–22/day in total, so the per-rung numbers should be re-measured
   before anyone quotes them again.

## What each cohort is worth, measured (30-day ledger, first decision per game)

`cohort_perf`, basis `marginal` — each game credited to the strictest cohort it
clears, settled against OK finals. Sanity label, not a forecast. TC-Z is the one
exception: the ledger never captured z historically, so its row is measured from
the ARCHIVE (`deviation_residuals`, same games, same settlement) under basis
`archive`; its live/marginal count is 0 until candidate rows start carrying z.

| Code | n | WR | 95 % lower bound | bracket | units |
|---|---|---|---|---|---|
| TC-X | 117 | 88.9 % | 81.9 | PREMIUM | 2.5 |
| TC-E | 55 | 65.5 % | 52.3 | BASE | 1.0 |
| TC-S | 163 | 58.3 % | 50.6 | BASE (NO_BET at runtime: below 62.5 % break-even at 1.60) | 1.0 |
| TC-C+ | 7 | 85.7 % | 48.7 | BASE (sample floor, n<100) | 1.0 |
| TC-C | 6 | 83.3 % | 43.6 | BASE (sample floor) | 1.0 |
| TC-D | 0 | — | — | BASE (shortfall leg is OFF in prod) | 1.0 |
| TC-W | 0 | — | — | BASE (no games unique to it) | 1.0 |
| TC-Z | 29 (archive basis) | 96.6 % | 82.8 | BASE (sample floor) | 1.0 |

Brackets (operator directive 2026-11-26): PREMIUM ≥85 % → 2.5u,
PREMIUM+ (two cohorts each PREMIUM) → 3.5u, STANDARD ≥70 % → 2.0u, BASE → 1.0u,
with a 100-bet sample floor and a price-specific break-even floor.

## Resolution order (how a game gets its tag)

`COHORT_ORDER` is derived, not hand-written: sorted by pace desc, then shortfall
desc, then price desc, then z desc. `resolve_cohort()` returns `code` (the first /
strictest that holds) and `codes` (every one that holds, same order). A missing
input fails that leg closed, so an unprovable pace can never be named.

## Fingerprint

Recorded so a later reader can tell whether this doc still describes the tree:

    trade_cohorts.py   (COHORTS has 8 entries incl. TC-Z)
    index.html         table block + tooltip as quoted above
    drop-ins           TRADE_MIN_PACE_RATIO=1.08 (99zzz), band 60-92 (99zzzz),
                       SHORTFALL_ENABLED=0 (99-gate-b-shortfall-off),
                       EXEC_MIN_PRICE=1.60, MAX_LINE_AGE_S=15, MOVE off, CYBER excluded
