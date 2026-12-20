# Why `clean_observations` is newer than the last PokerBet snapshot (2026-12-20)

**Branch:** `fix/persistence-drop-window-2026-11-23`
**Method:** read-only SQL (`mode=ro` + `PRAGMA query_only`), `journalctl`,
`stat`, `find`. No write to any database. No service started or stopped.

---

## 1. The observation

| Source | Newest row / mtime |
|---|---|
| `blm_pokerbet.db` → `snapshots` | `2026-12-18T09:42:39.105344Z` (rowid 9,719,005) |
| `blm_metrics_clean.db` → `clean_observations` | `2026-12-19T22:16:52.856247Z` (rowid 14,092,480) |
| `blm_metrics_clean.db` file mtime | `2026-12-20 00:16:52 +0200` |
| `blm_pokerbet.db` file mtime | `2026-12-20 00:17:00 +0200` |

Both database files were written within 8 seconds of each other. So a writer
existed; the question was which path wrote what.

## 2. Answer in one line

A collector process ran from **22:11:54Z to 22:17Z**, wrote clean metrics to the
healthy sidecar database, and its raw `snapshots` insert into the **torn**
`blm_pokerbet.db` was **deferred**. Clean rows were therefore produced while
zero raw snapshots were stored. This is the documented fail-soft behaviour, not
silent corruption.

## 3. Evidence chain

**3.1 The writer was a collector, not a systemd unit.**

`blm_v4/state/collector_state.json`:

```
"tick": 28, "status": "running",
"started_at":      "2026-12-19T22:11:54.275383Z",
"last_tick_at":    "2026-12-19T22:16:52.997973Z",
"last_success_at": "2026-12-19T22:16:52.997973Z",
"games_tracked": 5, "snapshots_total": 0
```

Journal, same window:

```
00:11:54 python3[6979] blm_v4.collector: clean metrics db ready:
                    /home/ubuntu/BLM/blm_metrics_clean.db
```

The process ran from `/home/ubuntu/blm-fix-price-mapping` (its sibling server
process `python3[1765]` logs tracebacks from that path). It was a hand-started
process: no `blm-collector.service` was active, and the unit is `disabled`.

**3.2 The collector reported zero snapshots on every tick.**

```
00:11:41 fast tick 21 done in 13.05s: tracked=31 snapshots=0 errors=0
00:11:42 fast tick 22 done in 0.38s: tracked=31 snapshots=0 errors=0
00:16:03 fast tick 23 done in 0.97s: tracked=5  snapshots=0 errors=0
00:16:13 fast tick 24 done in 0.87s: tracked=5  snapshots=0 errors=0
```

`snapshots_total` in the state file stayed `0`.

**3.3 The reason is the torn database, and it was logged.**

```
00:12:36 WARNING blm_v4.collector: DB write deferred (torn DB): 31963992
00:12:37 WARNING blm_v4.collector: quarter score observation deferred (no games row yet): 31963992
00:12:45 WARNING blm_v4.collector: ws market observation deferred (no games row yet): 31963992
00:12:45 WARNING blm_v4.collector: quarter market observation deferred (no games row yet): 31963992
00:12:54 ERROR   settle_worker_pass_failed: sqlite3.DatabaseError: database disk image is malformed
```

`_safe_upsert_game` (`blm_v4/collector.py:6598-6610`) is the fail-soft wrapper.
It catches the malformed error, logs `DB write deferred (torn DB)`, and does not
cache the row. Without a `games` row there is no FK parent, so the `snapshots`
insert is skipped (`collector.py:5571`, `5030`).

Confirmed on the database: `select count(*) from games where
source_game_id='31963992'` returns **0**.

**3.4 The clean writer is a different, healthy database.**

`blm_metrics_clean.db` opened fine (`clean metrics db ready`). It recorded:

```
last 5 clean_observations:
14092476  '2026-12-19T22:16:32.755334Z'  game 31963993  VALID
14092477  '2026-12-19T22:16:51.786753Z'  game 31963992  VALID
14092478  '2026-12-19T22:16:51.942565Z'  game 31963993  VALID
14092479  '2026-12-19T22:16:52.759726Z'  game 31963992  VALID
14092480  '2026-12-19T22:16:52.856247Z'  game 31963993  VALID
```

`clean_snapshots` has the same 5 newest rows
(`4th Quarter`, clock `09:00`, source `PokerBet`).

**3.5 Measured gap.**

| Measure | Value |
|---|---|
| Clean rows newer than the last raw snapshot | **68** |
| Distinct `clean_snapshots` in that set | 68 |
| Distinct games | **2** (`31963992`, `31963993`) |
| First row of the set | `2026-12-19T22:12:37.319329Z` |
| Raw `snapshots` rows after `2026-12-18T09:42:39Z` | **0** |

So 68 clean observations exist for 2 games that have **no raw snapshot parent**
and **no `games` row**.

**3.6 The process ended and did not come back.**

- Last tick 22:16:52Z; WAL files written until `00:22:07 +0200`.
- `pgrep -af 'blm_v4.collector'` → empty.
- Health recorded it: `collection:yellow` opened at **22:12:19Z** with detail
  `"ticking but snapshots_total is flat for 180s"` — 25 s after the start.

## 4. What this is not

- **Not** a clock or timezone fault. All timestamps are UTC `Z` and agree with
  the differing file modification times (SAST = UTC+2).
- **Not** a second writer. `fuser` shows no holder now; the journal shows one
  collector pid writing clean metrics.
- **Not** the WAL hiding rows. Both `.db-wal` files are **0 bytes**, so no
  uncheckpointed data exists.
- **Not** a successful collection. `snapshots_total: 0` is the alert that fired.

## 5. Consequence for data quality

The 68 clean rows are computed from live game state but have no raw snapshot
lineage. Any analysis that joins `clean_observations.snapshot_id` to
`blm_pokerbet.db.snapshots` will find **no parent** for these rows. They must be
treated as **clean-only, unlinked observations**, and any population statistics
must exclude or flag them.

## 6. Exact next action

The cause is blocker B3 (torn `blm_pokerbet.db`). Until it is rebuilt:

1. Do not start the collector expecting snapshots — it will defer again, and
   the `collection:yellow` alert will fire within 3 minutes.
2. Record the 68 unlinked rows in the continuation notes so no later study
   mistakes them for linked data.
3. After the rebuild, confirm recovery by SM3 in
   `EC2_SERVICE_RECREATE_RUNBOOK_2026-12-20.md`:
   `collector_state.json` → `snapshots_total` **rises**. That is the signal that
   failed here.
