# BLM Database Inventory

**Audit date:** 2026-12-29
**Method:** read-only SQLite (`file:...?mode=ro&immutable=1`, `PRAGMA query_only`)
on host `portable-ubuntu`, repo `/home/ubuntu/BLM`.
**Safety:** no database was written, merged, vacuumed, deleted or restructured.
Large-table `COUNT(*)` on the two multi-GB databases was **not** completed
(query timed out under I/O load); counts marked "reported" come from prior
recorded audits.

## 1. Authoritative database map

| Database | Size | Tables | Role | Health |
|---|---:|---:|---|---|
| `blm_pokerbet.db` | 70.2 GB (65.4 GiB) | 29 | Raw live collector store (snapshots, market, results, reconciliation, betting ops) | **TORN** — raw snapshots stop 2026-12-18T09:42:39Z (prior evidence) |
| `blm_metrics_clean.db` | 17.8 GB | 8 | Clean derived layer (authoritative research dataset) | Healthy; settlement sparse |
| `blm_metrics_clean.db.live_analytics.db` | 12.5 MB | 3 | Live analytics caches | Healthy |
| `blm_ts.db` | 590.5 MB | 3 | V2 time-series snapshots | Readable |
| `blm.db` | 210.5 MB | 4 | V1 research store | Readable (alerts 0) |
| `blm_betting.db` | 3.0 MB | 10 | Betting executions, candidates, config, cohort perf | Healthy, authoritative for betting config |
| `blm_auth.db` | 0.5 MB | 4 | Users/sessions | Healthy |
| `blm_historical.db` | 140 KB | 7 | V3 historical schema | **Empty** (all tables 0 rows) |
| `blm_v2.db` | 24 KB | 3 | V2 store | **Empty** |
| `blm_metrics.db` | 0 bytes | — | Legacy | **Empty file** |
| `rag/blm_context.db` | 77.7 MB | 11 | FTS5 repository RAG index | Healthy, derived (rebuildable) |
| `backups/*` | up to 482 MB | — | Sep 2026 snapshots + 2026-12-20 small-DB backup | Historical only |
| `test_env/*` | KB | — | Test fixtures | Test only |

## 2. Record counts observed this session

### `blm_betting.db`
| Table | Rows |
|---|---:|
| `bet_audit` | 4,090 |
| `bet_candidates` | 1,573 |
| `bet_executions` | 1,758 |
| `betting_config` | 20 |
| `cohort_perf` | 17 |
| `bet_class_ledger` | 0 |
| `bet_game_claims` | 0 |
| `bet_manual_authorizations` | 0 |
| `betting_game_controls` | 1 |

Key config values (preserved, unchanged): `unit_price=2.0`,
`auto_betting_enabled=true`, `bet_class_staking_enabled=True`,
`autobet_cohort_mode=STRENGTH`.

### `blm_auth.db`
`users` 5 · `sessions` 505 · `auth_audit` 597

### `blm_metrics_clean.db.live_analytics.db`
`competition_ledger` 74,619 · `pace_benchmark_cache` 19,180 ·
`historical_context_cache` 150

### `blm_ts.db`
`snapshots_v2` 90,249 · `line_analysis` 90,112

### `blm.db`
`games` 746 · `snapshots` 614,180 · `alerts` 0

### `rag/blm_context.db`
`files` 456 · `chunks` 21,404 · `commits` 115 · `schemas` 53

### `blm_pokerbet.db` schema (29 tables, row counts not re-counted)
`betual_*` (8 tables), `checkpoint_market`, `game_quality`, `game_results`,
`games`, `instance_splits`, `market_history`, `market_observations`,
`pokerbet_dom_market_observations`, `prediction_scores`, `predictions`,
`quarter_market_observations`, `quarter_score_observations`,
`quarter_validation_anomalies`, `reconciliation`, `result_conflicts`,
`result_reconciliation`, `result_reconciliation_state`, `scorecard_state`,
`snapshots`, `ws_raw_frames`.

Prior recorded counts (2026-12-22 STATUS, not re-verified here): `games`
74,619 on local pokerbet; `live_analytics.competition_ledger` matches 74,619.

### `blm_metrics_clean.db` schema (8 tables, row counts not re-counted)
`clean_games`, `clean_market_observations`, `clean_meta`, `clean_observations`,
`clean_projections`, `clean_snapshots`, `deviation_residuals`.

Prior recorded counts (2026-12-24 readiness audit, not re-verified):
`clean_games` ~90,056; range 2026-09-05..2026-12-24; `final_total` populated
for only ~164 games. Earlier 2026-12-21 figure: 88,021 games, 82,888 adequate,
8,879 positive (Peak 70–80).

## 3. Authoritative / duplicate / usability findings

| Question | Finding |
|---|---|
| Authoritative raw source | `blm_pokerbet.db` (append-only snapshots) — but torn since 2026-12-18 |
| Authoritative clean research source | `blm_metrics_clean.db` |
| Authoritative betting config/executions | `blm_betting.db` |
| Duplicate records | `blm.db` (V1) and `blm_ts.db` (V2) overlap older snapshots with the raw store; they are legacy, not duplicates to merge. `blm_pokerbet.db` and `blm_metrics_clean.db.live_analytics.db` both report 74,619 games (ledger vs raw) — consistent. No cross-DB row-level duplicate audit was run. |
| Verified historical outcomes | **Weak.** `final_total` only ~164 games. Settlement needs the `game_results` / reconciliation path, which depends on the torn raw DB. |
| Market observations | `market_observations`, `market_history`, `checkpoint_market`, `clean_market_observations`, `clean_projections.live_total_line`. |
| Suitable for training | `clean_projections` in the 90-day clean window (2026-09-25..2026-12-24), with the post-2026-12-18 partial-provenance caveat. |
| Suitable for independent evaluation | Chronological holdout of `clean_projections`; settlement-based evaluation limited by coverage. |
| Data leakage | No raw future timestamps found in causal feature definitions. Split risk: `train.py` still imports `train_test_split`. No settlement fields in features by design. |
| Timestamps / identifiers | ISO-8601 UTC; identity is `source + source_game_id`; classification carried per game/row. Exact window consistency checks were **not** re-run this session (the referenced `BLM_90_DAY_WINDOW_COUNTS.md` is missing). |

## 4. Data-quality caveats

1. `blm_pokerbet.db` is torn. Clean rows after 2026-12-18 have no raw parent.
2. Settlement coverage is ~0.2% of clean games.
3. Disk is at 95% (13 GB free) — the pokerbet repair needs ~80 GB free.
4. `blm_historical.db`, `blm_v2.db`, `blm_metrics.db` are empty placeholders.
5. `blm_metrics_clean.db` and `blm_pokerbet.db` last modified 2026-12-25T01:57;
   the local collector is inactive since then.

## 5. Recommendation

- Keep all databases as-is.
- Do not merge or delete.
- Repair the torn raw DB only after free space is available and with approval.
- Before any training, complete the missing window-counts document and tag
  post-2026-12-18 clean rows as `provenance = partial`.
