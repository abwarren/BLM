# BLM — Final Score Database Reconciliation

**Date:** 30 December 2026
**Mode:** research only, local, read-only.
**Rule:** no production code change, no strategy/threshold change, no model
training, no database write or repair, no EC2 access, no service restart.

**Reproducible script:**
`blm_v4/anticipatory_opportunity/c_series_final_score_reconciliation.py`
**Machine-readable output:**
`analysis/c_series_final_score_reconciliation_2026-12-30.json`
**Independent tests:**
`tests/anticipatory_opportunity/test_c_series_final_score_reconciliation.py`

---

## 1. Where final results are stored

### 1.1 `blm_metrics_clean.db` (clean layer)

Table `clean_games`:

- 90,205 source rows, 86,328 unique canonical (`base_game_id`) games.
- Columns: `source_game_id`, `base_game_id`, `classification`, `home_team`,
  `away_team`, `status`, `first_seen_at`, `last_seen_at`, `final_home`,
  `final_away`, `final_total`, `final_result_status`, `finalized_at`.
- `final_result_status` distribution: `UNKNOWN` 86,222; blank 3,825; `FINAL` 158.
- `final_total` non-null: 164 (158 `FINAL` + 6 `UNKNOWN`).
- By classification: `BETUAL_NBA` 21, `CYBER_2K26` 143.

The clean layer only records finals for games settled after ~2026-10-03.
It has **no** final for any of the 281 historical C-series triggers
(2026-09-05 .. 2026-09-21), although the game rows themselves are present
(final_total NULL, final_result_status UNKNOWN).

### 1.2 `blm_pokerbet.db` (raw layer)

Table `game_results`:

- ~71,969 rows (full scan is blocked by malformed pages; readable rows
  61,278: OK 55,411 / NEEDS_RECONCILIATION 3,761 / INVALID 2,106).
- Schema: `source_game_id` (UNIQUE), `classification`, `final_home`,
  `final_away`, `final_total`, `result_at`, `final_result_status`,
  `result_source`.
- This is the authoritative source of final scores for the historical games.

Other raw tables (`result_reconciliation`, `result_conflicts`,
`result_reconciliation_state`, `betual_game_ends`, `reconciliation`,
`game_quality`) contain no rows for the 281 trigger games.

### 1.3 Other databases

| Database | Final scores? | Notes |
|---|---|---|
| `blm.db` | No | snapshots have running scores but no final marker; 746 games, Sept 2-29. |
| `blm_ts.db` | No | line analysis only. |
| `blm_historical.db` | No | 0 games. |
| `blm_v2.db` | No | 0 games. |
| `blm_auth.db` | No | auth only. |
| `blm_betting.db` | No | betting executions only. |
| `blm_metrics.db` | No | empty. |
| `blm_metrics_clean.db.live_analytics.db` | No | pace benchmarks only. |

---

## 2. Total final-result coverage

| Source | Games with final_total | Notes |
|---|---:|---|
| `blm_metrics_clean.db` (`clean_games`) | 164 | 21 BETUAL + 143 CYBER; games from ~2026-10-03 onward. |
| `blm_pokerbet.db` (`game_results`, readable) | 55,411 OK | covers 2026-09 onward; includes all 281 historical triggers. |

---

## 3. Game-ID reconciliation (Phase 3)

Historical trigger population: 281 CLEAN triggers, 281 unique canonical games
(2026-09-05 .. 2026-09-21; BETUAL_NBA 236, CYBER_2K26 45).

| Check | Result |
|---|---:|
| Original trigger count | 281 |
| Unique canonical game count | 281 |
| Exact ID matches in `blm_pokerbet.db.game_results` | 281 (100%) |
| Matches requiring normalization (suffix strip) | 0 |
| Unmatched games | 0 |
| Duplicate `game_results` rows (UNIQUE source_game_id) | 0 |
| Classification mismatches vs trigger provider | 0 |
| Non-OK status among triggers | 0 |
| Null final_total among triggers | 0 |

The historical trigger IDs are already canonical 8-digit `source_game_id`
values. No suffix normalization was needed for this population.

Cross-check against `blm_metrics_clean.db`: all 281 trigger games are present
in `clean_games` (as source_game_id / base_game_id), but every one has
`final_total IS NULL` and `final_result_status = UNKNOWN`. This is why the
previous validation reported 0 outcomes for the historical triggers.

---

## 4. C-series outcome tables (raw final_total)

Outcome definition: `final_total < trigger line` → UNDER,
`final_total > trigger line` → OVER. No pushes occurred.

| Condition | Triggers | UNDER | OVER | Push | UNDER % |
|---|---:|---:|---:|---:|---:|
| C1 | 17 | 15 | 2 | 0 | 88.24 |
| C2 | 111 | 77 | 34 | 0 | 69.37 |
| C3 | 147 | 104 | 43 | 0 | 70.75 |
| C5 | 103 | 76 | 27 | 0 | 73.79 |
| R2 | 87 | 67 | 20 | 0 | 77.01 |

Overall: 281 triggers → 162 UNDER (57.65%), 119 OVER.

---

## 5. Reconciliation against previous sample counts

Previous validation reported:

- BETUAL: 21 outcomes.
- CYBER: 143 outcomes.

Those counts came from `blm_metrics_clean.db.clean_games.final_total`
(21 BETUAL + 143 CYBER = 164 total). That query only sees games the clean
collector recorded as `FINAL`. The historical C-series triggers (2026-09-05
.. 2026-09-21) were never marked `FINAL` in the clean layer, so they
contributed 0 outcomes even though their rows exist in `clean_games`.

Additional valid outcomes recovered from the raw database:
**281** (all historical triggers), raising coverage from 0/281 to 281/281.

---

## 6. Conflicts: raw final_total vs frozen shadow artifact

16 of the 281 triggers have a `final_total` in `blm_pokerbet.db.game_results`
that differs from the `ft` value frozen in `shadow_fingerprints_75.jsonl`
(and in `analysis/under_over_feature_dataset_2026-09-21.csv`):

- 4 triggers present in the CSV (30819218-30819221).
- 11 triggers that were JSONL-only (30823651, 30824171, 30824676,
  30844298, 30863209, 30868298, 30869122, 30916603, 30916604,
  30926829, 30927846).
- 1 additional trigger (30915895).

In every case the shadow `ft` equals the running score at the trigger instant
(a partial in-progress total), while `game_results.final_total` is the
post-game final. The raw value is authoritative: the game's `status` is
`ended` and `last_seen_at` is after the trigger.

Impact: 8 triggers flip from UNDER (shadow) to OVER (raw). This changes the
C-series under-percentages from the originally reported values:

| Condition | Shadow (original) | Raw (reconciled) |
|---|---:|---:|
| C1 | 88.24 | 88.24 |
| C2 | 74.77 | 69.37 |
| C3 | 72.79 | 70.75 |
| C5 | 76.70 | 73.79 |
| R2 | 78.16 | 77.01 |

---

## 7. Missing-data explanation

- The clean collector never recorded finals for games before ~2026-10-03.
- The historical triggers (Sept 2026) exist in `clean_games` but with
  `final_total NULL` / `final_result_status UNKNOWN`.
- The raw collector DID record finals for all 281 historical games
  (`final_result_status = OK`).
- Previous reports queried only the clean layer, so they reported 0
  outcomes for the historical trigger population.

---

## 8. Remaining limitations

- The raw database is torn/malformed: 132 of ~171 id-ranges (500k) are
  unreadable; full-table scans fail. Per-ID lookups work for the 281
  triggers (all readable).
- `result_source` is NULL for all 281 trigger games; provenance is
  limited to `final_result_status = OK`.
- 16 conflicts vs the frozen shadow artifact are documented; the raw value
  is used as authoritative, but an independent results-feed check (eu-swarm)
  was not available for these historical games.
- No odds, prices, CLV or ROI are included (out of scope).

---

## 9. Reproducible SQL

Join historical triggers to raw finals:

```sql
SELECT gr.source_game_id, gr.classification,
       gr.final_home, gr.final_away, gr.final_total,
       gr.result_at, gr.final_result_status
FROM game_results gr
WHERE gr.source_game_id = :gid;
```

Clean-layer cross-check:

```sql
SELECT source_game_id, base_game_id, classification,
       final_total, final_result_status
FROM clean_games
WHERE source_game_id = :gid;
```

Clean-layer final totals by classification:

```sql
SELECT classification, COUNT(*)
FROM clean_games
WHERE final_total IS NOT NULL
GROUP BY classification;
```

---

## 10. Independent validation tests

`tests/anticipatory_opportunity/test_c_series_final_score_reconciliation.py`
(7 tests, all passing):

1. Trigger population size (281) and uniqueness.
2. All 281 triggers present in raw `game_results` with status `OK`.
3. Raw final totals non-null and classifications match trigger providers.
4. Clean DB has all 281 triggers but all with null final totals.
5. C2 raw outcome counts (77 under / 34 over).
6. Conflict count raw vs shadow = 16.
7. Clean final totals by classification (21 BETUAL / 143 CYBER).