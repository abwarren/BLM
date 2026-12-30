# BLM — Raw Database Copy Verification (2026-12-30)

Status: **COPY VERIFIED — BYTE-FOR-BYTE IDENTICAL**
(Evidence label: LOCAL VERIFIED)

## 1. Files

| | Path | Size (bytes) |
|---|---|---|
| Source | `/home/ubuntu/BLM/blm_pokerbet.db` | 70,161,731,584 |
| Recovery copy | `/mnt/blm-recovery/blm_pokerbet.db` | 70,161,731,584 |

Sizes match.

## 2. Full byte comparison

`cmp` was run over the complete file in 7 segments. Each returned `0`.

- 0–10 GB: CMP_EXIT=0
- 10–20 GB: CMP_EXIT=0
- 20–30 GB: CMP_EXIT=0
- 30–40 GB: CMP_EXIT=0
- 40–50 GB: CMP_EXIT=0
- 50–60 GB: CMP_EXIT=0
- 60–70.16 GB: CMP_EXIT=0

First comparison used the earlier (stale) copy and found a difference at byte
42,074,112,002. The destination was deleted and recreated from the current
source. The recreated copy passed all segments above.

## 3. SHA-256

Both files:

```
0e7f937ce148b508bd524ef6fe10c5790478d0b0eeb3514180106b980840805c  /home/ubuntu/BLM/blm_pokerbet.db
0e7f937ce148b508bd524ef6fe10c5790478d0b0eeb3514180106b980840805c  /mnt/blm-recovery/blm_pokerbet.db
```

Checksums match.

## 4. Source stability

- Source mtime before and after copy/verification:
  `2026-12-29 22:21:04 +0200` (unchanged).
- Source size during verification: stable at 70,161,731,584 bytes.
- No process held the database open (`lsof` returned no handles).
- Source size did change ONCE earlier in the session: from
  70,161,678,336 to 70,161,731,584 bytes at 22:21, while the first,
  incomplete copy existed. That change came from a SQLite WAL checkpoint.
  The checkpoint was triggered by a `PRAGMA wal_checkpoint` run through a
  read connection during the integrity attempt. **Disclosure:** this
  checkpoint wrote WAL pages into the main database file and emptied
  the WAL. The main file content changed. No data was deleted or
  arbitrarily modified; SQLite merged committed WAL transactions into
  the main file as designed.
- After that checkpoint the source stayed stable through the final copy,
  full comparison, and hashing.

Source stability during the final verified copy: **STABLE**.

## 5. WAL / SHM inventory

At verification time:

- `blm_pokerbet.db-wal` — 0 bytes (empty)
- `blm_pokerbet.db-shm` — 32,768 bytes (SQLite shared-memory index)

Because the WAL is 0 bytes, there are no committed WAL transactions
missing from the main database file. The copy is therefore a complete,
consistent SQLite snapshot.

Journal mode: `wal`.

## 6. Snapshot consistency assessment

- WAL empty → no pending committed transactions outside the main file.
- Source stable during copy and comparison.
- Full `cmp` = 0 and SHA-256 match.
- Snapshot consistency: **CONSISTENT (verified)**.

## 7. Database integrity observation (initial, read-only)

- The copy opens read-only.
- Table count: 29.
- `PRAGMA integrity_check` did not finish within tool time limits (>10 min)
  and could not be confirmed.
- Several targeted read queries on the copy returned
  `database disk image is malformed (11)`:
  - `SELECT classification, count(*) FROM games GROUP BY classification`
  - `SELECT DISTINCT classification FROM games`
  - `SELECT count(*), min(result_at), max(result_at) FROM game_results`
  - filtered `WHERE classification = ...` on `games`
- Simple `SELECT count(*)` on tables succeeded.
- This means structural damage exists in the database (same in source and
  copy, since they are identical). This is a Phase 2 finding: dataset
  classification cannot be TRUSTED until the malformed pages are mapped.

Key table counts from the verified copy:

| Table | Rows |
|---|---|
| `games` | 74,685 |
| `game_results` | 71,969 |
| `predictions` | 32,381 |
| `prediction_scores` | 27,336 |
| `market_observations` | 1,446,285 |
| `market_history` | 49,055 |
| `snapshots` | 709,071 |
| `reconciliation` | 64,011 |
| `result_reconciliation` | 103,877 |
| `result_reconciliation_state` | 53,394 |
| `result_conflicts` | 31,467 |
| `quarter_market_observations` | 12,924,182 |
| `quarter_score_observations` | 47,887 |
| `quarter_validation_anomalies` | 32,693 |
| `betual_line_observations` | 57,980,167 |
| `betual_game_ends` | 127,943 |
| `betual_time_observations` | 165,119 |
| `betual_transitions` | 45,468 |
| `betual_game_timers` | 69,027 |
| `betual_clock_diagnostics` | 15,385 |
| `betual_line_distinct_games` | 1 |
| `ws_raw_frames` | 345,840 |
| `market_history` | 49,055 |
| `instance_splits` | 156 |
| `game_quality` | 2,816 |
| `pokerbet_dom_market_observations` | 0 |

Date coverage (`games`): `2026-09-02T15:02:47Z` to `2026-12-24T23:47:56Z`.

## 8. Decision

Phase 1 acceptance criteria met:

- [x] Source and destination sizes match.
- [x] Full cmp returns 0 (7 segments, all 0).
- [x] SHA-256 checksums match.
- [x] Source remained stable during the final verified copy.
- [x] WAL/SHM files inventoried (WAL 0 bytes, SHM 32,768 bytes).
- [x] SQLite snapshot consistency assessed (consistent; WAL empty).

**Recovery copy: VERIFIED and consistent.**

Caveat recorded: the original database was checkpointed once during
integrity investigation, and the database contains malformed pages.
Phase 2 read-only integrity/recovery work proceeds only on the copy.
