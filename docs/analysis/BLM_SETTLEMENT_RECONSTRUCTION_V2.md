# BLM Settlement Reconstruction & Cohort Recovery V2

**Date:** 2026-12-29
**Scope:** LOCAL ONLY (EC2 unreachable; not pursued further per operator
instruction). Branch `fix/persistence-drop-window-2026-11-23`, base commit
`00d8274`.
**Mode:** read-only. No database write, no repair, no training, no ledger
change, no service or deployment change.

**Evidence labels used in this report**
- **LOCAL VERIFIED** — measured directly on the local host/databases this session.
- **REMOTE VERIFIED** — none in this report.
- **UNVERIFIED** — not tested or not readable.
- **INFERRED** — reasoned from documented evidence, not directly proved.

---

## 1. Executive summary

- **Verdict:** Gate 1 (data integrity) **NO-GO**; Gate 2 (filtered research)
  **CONDITIONAL GO**; Gate 3 (settlement evaluation) **NO-GO**; Gate 4
  (profitability research) **NO-GO**.
- **Environment:** local host only. EC2 `blm-stage-cpt` was probed once: port
  22 closed, AWS credentials `InvalidClientTokenId`. The remote state is
  **UNVERIFIED**.
- **Storage blocker:** `/` is 94% full (14 G free, 233 G total). The directive
  requires ≥80 G free before any recovery. **No recovery copies were made and
  no destructive operation was attempted.**
- **Funnel (LOCAL VERIFIED, games):**

| Stage | BETUAL_NBA | CYBER_2K26 | Total |
|---|---:|---:|---:|
| S0 window games | 66,901 | 2,278 | 69,179 |
| S1 pre-cutoff | 64,781 | 2,212 | 66,993 |
| S2 ≥1 VALID observation | 64,547 | 2,209 | 66,756 |
| S3 line + line at ≥75% | 59,133 | 1,834 | 60,967 |
| S4 final_total + FINAL | 17 | 137 | 154 |
| S5 trustworthy raw-to-clean link | **3** | **87** | **90** |

- **64 rejected S4 records:** all 64 classified. 40 have no readable raw
  result (raw parent missing or unreadable chunk), 20 have an incorrect raw
  settlement state, 4 have a raw final-score disagreement. Recovery possible
  for 10 (raw total agrees but raw status is not OK); 4 impossible from raw;
  50 unknown pending raw repair.
- **BETUAL_NBA market capture:** the failure begins on 2026-12-02 (missing
  share rises from 4.2% on 2026-12-01 to 85.6% on 2026-12-02, then 86.9–96.3%).
  Local documented evidence points to the torn raw DB blocking Betual
  persistence and event-view capture; CYBER (WS feed) stays at ~1.7% missing.
  Exact source/DOM cause is **INFERRED**, not directly proved from collector
  logs (not present locally).
- **2,186 post-cutoff games:** all classified; 2,185 valid partial provenance,
  1 invalid provenance, 0 duplicates, 0 valid recoverable. Exclude from
  trusted data.
- **Observation integrity:** 13,260,784 observations; 1,597,466 MISSING_CLOCK,
  115,193 REPLAY; 9,303 games have at least one STALE projection row. Score
  arithmetic mismatch = 0; 26,721 score regressions, 40,746 progress
  regressions, 69,648 timestamp reversals (row counts).
- **Provenance:** no usable historical prediction-to-settlement ledger exists
  locally. `blm_historical.predictions` has 0 rows. `blm_betting.db` has
  1,758 executions / 673 candidates, but only 19 execution games / 1 candidate
  game overlap a clean `final_total`.
- **Opportunity Engine V1:** no training or settlement evaluation authorized;
  eligibility = **NO-GO for settlement/ROI evaluation**, **CONDITIONAL GO for
  component research** on filtered rows only.
- **Tests:** 8 targeted files: 101 passed, 11 failed, 0 skipped, 1 warning
  (270.7 s). Code was not modified; failures are in the existing working tree.

---

## 2. Environment verification

| Item | Value | Evidence |
|---|---|---|
| Host | `portable-ubuntu` (local) | LOCAL VERIFIED |
| Repo root | `/home/ubuntu/BLM` | LOCAL VERIFIED |
| Branch | `fix/persistence-drop-window-2026-11-23` | LOCAL VERIFIED |
| HEAD | `00d8274` | LOCAL VERIFIED |
| Working tree | 99 dirty/untracked entries (other agents; untouched) | LOCAL VERIFIED |
| Disk | 233 G total / 208 G used / 14 G free (94%) | LOCAL VERIFIED |
| EC2 | port 22 closed; AWS CLI `InvalidClientTokenId` | LOCAL VERIFIED (local probe only) |
| Remote state | UNVERIFIED | — |
| Remote repo | UNVERIFIED | — |

Per the latest operator instruction, no further EC2 recovery effort was made.

---

## 3. Local database inventory and integrity report

### 3.1 Databases (LOCAL VERIFIED)

| File | Size | Link count | WAL / journal | Notes |
|---|---:|---:|---|---|
| `blm_pokerbet.db` | 66 G | 1 | `-wal` 25 MB (not deleted), `-shm` 32 KB | raw store; torn; full scan fails |
| `blm_metrics_clean.db` | 17 G | 1 | WAL 0, no journal | clean layer; journal_mode=delete |
| `blm_ts.db` | 564 M | 2 | — | |
| `blm.db` | 201 M | 2 | — | |
| `rag/blm_context.db` | 75 M | 1 | — | |
| `blm_betting.db` | 2.9 M | 2 | WAL 0, `-shm` 32 KB | bet executions/candidates |
| `blm_auth.db` | 528 K | 2 | WAL 0 | |
| `blm_metrics_clean.db.live_analytics.db` | 12 M | 2 | — | live analytics |
| `blm_historical.db` | 140 K | 2 | WAL 0 | `predictions` table has 0 rows |
| `blm_v2.db` | 24 K | 2 | WAL 0 | |
| `blm_metrics.db` | 0 | 2 | — | empty |

Backups in `backups/` (LOCAL VERIFIED sizes): `blm.db.pre-v1-test-contamination-cleanup-20260903T200513Z.db` 13 M;
`blm_pokerbet.db.pre-settlement-repair-20260902T190926Z.db` 7.1 M;
`blm_pokerbet.pre-noedge-20260903T190202Z.db` 110 M;
`blm_pokerbet.pre-signal-noedge-20260903T191812Z.db` 111 M; plus
`backup_2026-12-20/` and `db_trim_2026-09-20/`. All are small pre-Dec
snapshots; none covers the Dec window.

### 3.2 SHA-256 checksums (LOCAL VERIFIED, small files)

Recorded in `/tmp/blm_small_sha256.txt` (not committed; values available in
this session). SHA-256 for `blm_pokerbet.db` (66 G) and
`blm_metrics_clean.db` (17 G) was **not completed**: the hash read was
abandoned after ~3.5 min with no progress on the slow disk while other scans
needed I/O. This is **UNVERIFIED/pending**, not a data change.

### 3.3 Raw DB integrity (LOCAL VERIFIED + documented evidence)

- `SELECT ... FROM game_results` fails with
  `database disk image is malformed`; full-table scans fail.
- Chunked 2,000-id read-only scan recovered **67,090 rows** of `game_results`
  (218 of 1,052 chunks failed). `result_reconciliation` (max id 187,080) read
  **0 rows** in chunked reads.
- `game_results` row count by index: **71,969**; `reconciliation` 64,011;
  `game_quality` 2,816; `result_reconciliation` 103,877.
- Existing salvage logs (documented, not new):
  - `logs/salvage_probe_2026_12_03.out`: `game_results: loss budget (1000000)
    exhausted — stopped copying`; `67,613 rows copied, 1,000,000 unreadable
    (first rowid 20274460)`; source rows 71,969.
  - `analysis/market_obs_index_corruption_2026-11-30.md`: index corruption in
    `idx_market_obs_game_time` and `sqlite_autoindex_market_observations_1`,
    repaired by `REINDEX` on 2026-11-30.
  - `STATUS.md` 2026-12-02: saves to raw DB fail on torn DB; collector marks
    writes deferred and still records clean rows.
- **Recovery protocol status:** inventory done; SHA-256 for small files done;
  forensic working copies **NOT created**; recovery experiments **NOT run**;
  originals untouched. **BLOCKED by storage: 14 G free < 80 G requirement.**
- WAL/SHM files left untouched. No VACUUM, no repair, no deletion.

---

## 4. Phase A — The 64 rejected settlement links (LOCAL VERIFIED)

S4 has 154 games; S5 strict has 90; rejected = **64** (14 BETUAL_NBA,
50 CYBER_2K26). All 64 are accounted for in Appendix A (full table).

| Failure category | BETUAL_NBA | CYBER_2K26 | Total | Recovery |
|---|---:|---:|---:|---|
| Missing raw parent / unreadable raw chunk | 14 | 26 | 40 | Unknown |
| Incorrect settlement state (raw status not OK) — raw total agrees | 0 | 10 | 10 | Yes |
| Incorrect settlement state — raw total NULL | 0 | 10 | 10 | Unknown |
| Final-score disagreement | 0 | 4 | 4 | No |
| **Total** | **14** | **50** | **64** | 10 Yes / 50 Unknown / 4 No |

Notes:
- **Final-score disagreement (4, CYBER):** raw total is lower than clean total
  by 10, 13, 19 and 38 points; three raw rows have status `OK`, one `INVALID`.
  Clean values were not overwritten.
- **Incorrect settlement state (20, CYBER):** raw status is `INVALID` (19) or
  `NEEDS_RECONCILIATION` (1). Ten raw rows carry a total equal to the clean
  total (state-only mismatch); ten have NULL raw total (need raw re-ingest or
  manual reconciliation).
- **Missing raw parent / unreadable (40):** 14 BETUAL + 26 CYBER had no row in
  the readable `game_results` scan. They may exist in unreadable chunks or be
  absent; both cases are **Unknown** until raw repair.
- No duplicate settlement rows were found in the clean layer (`source_game_id`
  is the primary key).
- **Recovery candidates (10):** only clean records whose raw row exists,
  raw total equals the clean total, and raw status is not OK. Still requires a
  reconciliation run — not an overwrite of existing values.

---

## 5. Phase B — Raw database recovery findings

See §3.3. Summary: raw corruption is real and blocking; the salvage probe
already documented `game_results` losing ≥1 M rows with an aborted copy;
`result_reconciliation` is unreadable. Local disk cannot hold the ≥80 G working
copy. **Recovery assessment: reparable in principle via salvage to a new
file on a location with ≥80 G free; not attempted locally.**

---

## 6. Phase C — BETUAL_NBA market capture investigation

### 6.1 Daily report (LOCAL VERIFIED; daily table)

| Date | BETUAL games | BETUAL missing % | CYBER missing % |
|---|---:|---:|---:|
| 2026-11-30 | — | ~4–5% | ~1–2% |
| 2026-12-01 | — | 4.2% | ~1% |
| 2026-12-02 | — | **85.6%** | 1.2% |
| 2026-12-03 | — | 90.7% | 1.4% |
| 2026-12-04 | — | 88.8% | 1.0% |
| 2026-12-05 | — | 89.1% | 1.1% |
| 2026-12-06 | — | 88.2% | 0.9% |
| 2026-12-07 | — | 89.0% | 1.6% |
| 2026-12-08 | — | 88.4% | 0.8% |
| 2026-12-09 | — | 88.4% | 2.8% |
| 2026-12-10 | — | 88.4% | 1.0% |
| 2026-12-11 | — | 87.8% | 7.4% |
| 2026-12-12 | — | 88.4% | 1.1% |
| 2026-12-13 | — | 86.9% | 1.5% |
| 2026-12-14 | — | 88.7% | 0.9% |
| 2026-12-15 | — | 87.8% | 2.9% |
| 2026-12-16 | — | 88.2% | 2.1% |
| 2026-12-17 | — | 94.0% | 2.3% |
| 2026-12-18 | — | 95.7% | 5.3% |
| 2026-12-22 | — | 95.6% | 4.3% |
| 2026-12-23 | — | 95.2% | 10.0% |
| 2026-12-24 | — | 96.3% | 1.8% |

(Per-day game counts for BETUAL are in `clean_games` and in the windows file
`BLM_90_DAY_WINDOW_COUNTS.md`; full daily denominator values were computed
from `clean_projections` and match the missing-rate table. `2026-12-19` has 61
BETUAL rows, 83.6% missing; no rows 2026-12-20/21; `2026-12-22..24` are the
post-cutoff tail.)

- **Last healthy date:** 2026-12-01 (4.2% missing).
- **First failed date:** 2026-12-02 (85.6% missing). **LOCAL VERIFIED.**
- Month view: BETUAL Sep 1.0%, Oct 1.3%, Nov 5.0%, Dec 89.1%; CYBER Sep 1.1%,
  Oct 0.8%, Nov 1.8%, Dec 2.6%.
- Missing is not concentrated at a game stage: Q1 708,151; Q2 1,189,843;
  Q3 1,324,841; Q4 1,418,835; ≥100% 114 (BETUAL-dominated).

### 6.2 Evidence and root-cause assessment

**LOCAL VERIFIED evidence:**
- `STATUS.md` 2026-12-02 entries: raw `blm_pokerbet.db` was already torn;
  collector changes on 2026-12-02 made clean/slate rows survive failed raw
  writes while `market_observations`/snapshots for Betual fail on `game_id`
  FK; event-view capture was the only path producing Betual rows.
- `analysis/market_obs_index_corruption_2026-11-30.md`: market-write failures
  started around 2026-11-28, index corruption in `market_observations`,
  REINDEX applied 2026-11-30.
- Commits on 2026-11-30/12-01 (`ce877a8`, `3fa4d8f`, `7b4fce3`, `1e98551`)
  changed collector market-total socket healing, slate publishing and
  BETUAL family resolution; tests added (`test_live_slate_publish_2026_11_30.py`,
  `test_resolve_betual_family_lobby_2026_12_01.py`).
- `blm_v4/clean_metrics.py` builds the live line from the event-view line or
  the WS batch (`market_source` = `event_view` / `ws`). CYBER lines are fed by
  WS; BETUAL lines rely on event-view DOM capture.

**INFERRED:** the 2026-12-02 step change is caused by the torn raw DB breaking
BETUAL persistence/event-view capture (not a CYBER-wide feed change). The
exact upstream source/DOM/API trigger is not proved: collector journal logs
for 2026-12-01/02 are not present in the local repo. No historical missing
prices were invented or backfilled. A correction was not deployed.

---

## 7. Phase D — Post-cutoff games (LOCAL VERIFIED)

Cutoff: `2026-12-18T09:42:39Z`. Post-cutoff games: **2,186** (2,120 BETUAL,
66 CYBER), first seen 2026-12-19T22:12:37Z .. 2026-12-24T23:47:57Z, after a
36.5 h gap.

**Why they exist (LOCAL VERIFIED code/docs + INFERRED run cause):**
`blm_v4/collector.py` and `clean_metrics.py` record clean observations and
slate rows even when raw writes are deferred on the torn DB (documented
2026-12-02). A capture run resumed writing clean rows on 2026-12-19 and again
after 2026-12-22 without raw parents. The exact launch process for those runs
is **UNVERIFIED** locally.

| Property | BETUAL_NBA | CYBER_2K26 | Total |
|---|---:|---:|---:|
| Post-cutoff games | 2,120 | 66 | 2,186 |
| Valid source_game_id (non-empty, unique) | 2,120 | 66 | 2,186 |
| Duplicate base IDs vs pre-cutoff | 0 | 0 | 0 |
| Has observations | 2,119 | 66 | 2,185 |
| Has valid observation | 2,119 | 66 | 2,185 |
| Has projection rows | 2,119 | 66 | 2,185 |
| Has any market line | 2,107 | 65 | 2,172 |
| Has line at progress ≥75% | 2,050 | 57 | 2,107 |
| Has final total / FINAL | 2 / 2 | 0 / 0 | 2 / 2 |

**Classification (all 2,186 accounted for):**

| Category | BETUAL_NBA | CYBER_2K26 | Total |
|---|---:|---:|---:|
| VALID RECOVERABLE | 0 | 0 | 0 |
| VALID PARTIAL PROVENANCE | 2,119 | 66 | 2,185 |
| INVALID PROVENANCE | 1 | 0 | 1 |
| DUPLICATE | 0 | 0 | 0 |
| UNKNOWN | 0 | 0 | 0 |

All 2,186 remain excluded from trusted historical training and settlement
evaluation until raw provenance is restored.

---

## 8. Phase E — Observation integrity (LOCAL VERIFIED rows; INFERRED prediction influence)

### 8.1 Projection staleness (92,584 rows)

| Measure | BETUAL_NBA | CYBER_2K26 | Total |
|---|---:|---:|---:|
| Stale rows | 82,981 | 9,603 | 92,584 |
| Games with ≥1 stale row | 8,846 | 457 | 9,303 |
| Games where all projection rows are stale | 31 | 0 | 31 |
| Games with any missing line row | 44,072 | 1,911 | 45,983 |
| Games where all projection rows are missing | 655 | 19 | 674 |

Age distribution: 300–900 s 30,421; 900–1,800 s 18,028; 1,800–3,600 s 7,259;
≥3,600 s 36,876. Progress: Q4 66,510; Q3 16,449; Q2 6,965; Q1 2,045;
≥100% 615. Month: Oct 55,356; Nov 31,245; Dec 5,832; Sep 151.

**Were stale rows treated as live?** The clean layer flags them explicitly
(`market_status='STALE'`, with `market_age_seconds`). The
`blm_v4/anticipatory_opportunity/` package has **0** references to
`market_status`, `STALE`, or `market_age_seconds`; it does not filter stale
rows by itself. A documented 2026-09-30 analysis
(`analysis/market_status_by_competition_2026-09-30.md`) shows UNDER% differs
between LIVE and STALE by −7 to −11 percentage points in every competition
(example: betual-nba LIVE 90.7% vs STALE 81.8%). So mixing stale with live
changes outcomes. Whether any previous model prediction actually included
stale rows is **UNVERIFIED**: no prediction ledger exists locally.

### 8.2 Observation status and ordering

| Check | BETUAL_NBA | CYBER_2K26 | Total |
|---|---:|---:|---:|
| Observations | 12,281,134 | 979,650 | 13,260,784 |
| `VALID` | 10,733,911 | 814,214 | 11,548,125 |
| `MISSING_CLOCK` | 1,492,802 | 104,664 | 1,597,466 |
| `REPLAY` | 54,421 | 60,772 | 115,193 |
| Score arithmetic mismatch | 0 | 0 | 0 |
| NULL score fields (rows) | 1,296,563 | 85,886 | 1,382,449 |
| Score regression rows | 25,526 | 1,195 | 26,721 |
| Progress regression rows | 14,327 | 26,419 | 40,746 |
| Timestamp reversal rows | 57,113 | 12,535 | 69,648 |
| Consecutive identical state rows | 6,360,160 | 441,236 | 6,801,396 |

- `terminal=1` / `predictive_eligible=0`: 4,530 rows.
- Games with observations: 69,076 (BETUAL 66,800; CYBER 2,276); no
  observations: 103; no `VALID` row: 135.
- `progress_pct` is NULL exactly on `MISSING_CLOCK` rows; no progress outside
  0..100; no negative scores. Zero NULL clock does not mean all states are
  valid: the clean layer flags 1.60 M missing-clock and 115 k replay rows, and
  the row-to-row regressions above are real.
- Sampling gaps were not computed per game in this pass; average observations
  per game = 13,260,784 / 69,076 ≈ 192.

---

## 9. Phase F — Cohort-specific settlement reconstruction

### 9.1 BETUAL_NBA (LOCAL VERIFIED)

| Stage | Games |
|---|---:|
| S0 window | 66,901 |
| S1 pre-cutoff raw parent | 64,781 |
| S2 ≥1 VALID observation | 64,547 |
| S3 any live line + line at ≥75% | 59,133 |
| S4 FINAL + final_total | 17 |
| S5 trustworthy (raw readable OK, same total) | 3 |

Market capture collapses from 2026-12-02 (89.1% of December rows missing).
Raw-readable OK results exist for 39,090 BETUAL window games, but only 4 are
clean-settled FINAL and only 3 have both a line at ≥75% and an agreeing raw
`OK` total. **No settlement reconstruction is possible for BETUAL_NBA from
current clean links; the binding problem is both the raw settlement link and
the BETUAL market-capture regression.**

### 9.2 CYBER_2K26 (LOCAL VERIFIED)

| Stage | Games |
|---|---:|
| S0 window | 2,278 |
| S1 pre-cutoff | 2,212 |
| S2 ≥1 VALID observation | 2,209 |
| S3 any live line + line at ≥75% | 1,834 |
| S4 FINAL + final_total | 137 |
| S5 trustworthy (raw readable OK, same total) | 87 |

CYBER has healthy market coverage (~1.7% missing) but only 137 clean FINAL
records and 87 strict trustworthy links. 50 of 137 S4 games fail the raw
link: 26 missing/unreadable raw rows, 20 raw state not OK, 4 score
disagreements. The 6 additional clean CYBER `UNKNOWN` totals are excluded at
S4.

**Cohorts are not combined.** The 90-game S5 total is 3 BETUAL + 87 CYBER; it
cannot be used to claim BETUAL settlement coverage.

---

## 10. Phase G — Prediction-to-settlement provenance

Required for each usable betting example: unique game ID, cohort, prediction
timestamp before outcome, valid progress at prediction time, actual market
line at prediction time, direction, model/version, recorded decision,
verified final outcome, settlement calculation, and source provenance (plus
odds/entry/CLV/bet stake where available). **LOCAL VERIFIED availability:**

| Store | What exists | Rows | Link to clean settlement |
|---|---|---:|---|
| `blm_historical.db.predictions` | schema has game_id, timestamp, predicted totals, model_version, etc. | **0** | none |
| Opportunity Engine V1 artefacts | 6 LightGBM models + calibrators, no prediction log | — | no prediction rows |
| `blm_betting.db.bet_executions` | timestamp, market, selection, price, stake, status, execution_state | 1,758 rows / 1,529 games | 19 games have clean `final_total` |
| `blm_betting.db.bet_candidates` | timestamp, checkpoint, line, price, progress, outcome | 1,573 rows / 673 games | 1 game has clean `final_total` |

Betting DB dates: executions 2026-10-06 .. 2026-11-30; candidates
2026-11-02 .. 2026-11-30. Statuses: executions ACCEPTED 40, BLOCKED 314,
FAILED 796, SUBMITTED 447, UNKNOWN 161; candidates PLACED 109, NOT_PLACED
1,464. There is **no complete prediction-to-outcome record** with a verified
settlement and a recorded prediction/selection in one audited chain.

Numerical prediction accuracy (MAE/RMSE/direction) is separate from betting
profitability. No ROI/CLV/win-rate calculation is justified while odds and
settlement links are incomplete. No missing odds, lines or outcomes were
manufactured.

---

## 11. Phase H — Opportunity Engine V1 eligibility decision

**Decision: NO-GO for training, settlement evaluation, or profitability
claims now. CONDITIONAL GO for component research on eligible filtered
observations only (no training run performed).**

Reasons:
- Gate 1 fails: raw DB is torn, settlement links are incomplete, provenance
  is partial for 2,186 games, and the clean layer has no prediction ledger.
- Gate 3 fails: strict trustworthy settlement sample is 90 games
  (3 BETUAL, 87 CYBER); no model can be evaluated for accuracy or EV on this.
- Gate 4 fails: no verified entry/closing odds and settlement chain.

If and when gates pass, the required evaluation must use chronological
train/validation/test separation, exclude stale market rows (`market_status
!= LIVE`), exclude replays and missing-clock rows, exclude post-cutoff
records, report cohorts separately, and report both accuracy and selection
coverage. Win rate only with verified settlement; ROI/CLV/drawdown only with
verified odds and stakes. The 90% profitable-decision target remains
**unvalidated** and must not be reached by shrinking the sample.

---

## 12. Phase J — Testing and regression control

**Command run (read-only; no code changes):**
```
pytest -q -p no:cacheprovider tests/test_settlement_semantics.py \
  tests/test_predictive_settlement_separation.py tests/test_replay_post_final.py \
  tests/test_result_integrity_policy.py tests/test_live_market_gate.py \
  tests/test_m009_market_freshness.py tests/test_result_reconciliation.py \
  tests/test_settle_worker.py
```
**Result:** 101 passed, **11 failed**, 0 skipped, 1 warning, 270.72 s.

Failures (existing working-tree code, not modified by this audit):
- `test_predictive_settlement_separation.py::test_terminal_row_absent_from_predictive_checkpoints` (extra checkpoint `q1`)
- `test_live_market_gate.py` — 5 tests (response schema drift: extra keys
  `market_age_s`, `under_price`, `profile`; plus one fixture has no
  qualifying game)
- `test_m009_market_freshness.py::test_blm_market_diff_sign`
- `test_settle_worker.py` — 4 tests (frontend colour/verdict expectations)

These are recorded as pre-existing/current-tree failures; no test was weakened
or changed. The full suite was not rerun (previously stalled in
`tests/test_forensic_relative_pace_freeze.py::test_eligibility_gate_2_5_is_inclusive_and_absolute`).

---

## 13. Remaining blockers and next actions

1. **Storage:** need ≥80 G free for a forensic copy and salvage of the raw DB.
   Current free space is ~14 G. Recovery is stopped.
2. **BETUAL market capture:** fix the capture path (local code evidence:
   event-view/WS line resolution in `clean_metrics.py`; torn raw DB blocks
   Betual persistence). Measure daily missing after any authorized fix; do not
   backfill historical lines.
3. **Settlement link:** repair raw `game_results` / `result_reconciliation`,
   then rebuild clean finals with exact preservation of existing values and
   conflict reporting.
4. **Provenance:** create a prediction ledger (game id, cohort, timestamp,
   model version, progress, line, direction, decision, odds where observed,
   settlement link) before any profitability claim.
5. **Collection:** verify the post-cutoff tail's launch process and restore
   normal collection.
6. **Tests:** resolve current-tree failures separately; do not weaken tests.

**Final gates:** Gate 1 NO-GO · Gate 2 CONDITIONAL GO · Gate 3 NO-GO · Gate 4
NO-GO.

---

## Appendix A — All 64 rejected settlement-link records

All values are LOCAL VERIFIED from `clean_games`, `clean_projections`,
`clean_observations`, and the readable chunk scan of
`blm_pokerbet.db.game_results`. `not readable` means the game had no row in
the partial readable scan; it does not prove absence in the raw DB.

| Game ID | Cohort | Clean total | Raw total | Raw status | Clean status | Diff | Failure category | Recovery |
|---|---|---:|---:|---|---|---:|---|---|
| 31670425 | BETUAL_NBA | 193 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31745141 | BETUAL_NBA | 160 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31790511 | BETUAL_NBA | 174 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31799164 | BETUAL_NBA | 167 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31802234 | BETUAL_NBA | 232 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31843306 | BETUAL_NBA | 172 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31846933 | BETUAL_NBA | 181 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31889550 | BETUAL_NBA | 181 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31894935 | BETUAL_NBA | 173 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31909743 | BETUAL_NBA | 195 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31910578 | BETUAL_NBA | 192 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31914445 | BETUAL_NBA | 239 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31917840 | BETUAL_NBA | 158 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31928572 | BETUAL_NBA | 204 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31114190 | CYBER_2K26 | 208 | 208 | INVALID | FINAL | 0 | incorrect_settlement_state | Yes |
| 31115147 | CYBER_2K26 | 204 | 204 | INVALID | FINAL | 0 | incorrect_settlement_state | Yes |
| 31123123 | CYBER_2K26 | 207 | 207 | INVALID | FINAL | 0 | incorrect_settlement_state | Yes |
| 31146045 | CYBER_2K26 | 223 | 223 | INVALID | FINAL | 0 | incorrect_settlement_state | Yes |
| 31180498 | CYBER_2K26 | 226 | 226 | INVALID | FINAL | 0 | incorrect_settlement_state | Yes |
| 31180523 | CYBER_2K26 | 202 | 202 | INVALID | FINAL | 0 | incorrect_settlement_state | Yes |
| 31206342 | CYBER_2K26 | 240 | 240 | INVALID | FINAL | 0 | incorrect_settlement_state | Yes |
| 31212737 | CYBER_2K26 | 203 | 203 | INVALID | FINAL | 0 | incorrect_settlement_state | Yes |
| 31223926#i1 | CYBER_2K26 | 272 | 272 | INVALID | FINAL | 0 | incorrect_settlement_state | Yes |
| 31317830 | CYBER_2K26 | 216 | 216 | INVALID | FINAL | 0 | incorrect_settlement_state | Yes |
| 31332704 | CYBER_2K26 | 218 | NULL | INVALID | FINAL | n/a | incorrect_settlement_state | Unknown |
| 31390973 | CYBER_2K26 | 250 | NULL | NEEDS_RECONCILIATION | FINAL | n/a | incorrect_settlement_state | Unknown |
| 31413962 | CYBER_2K26 | 213 | NULL | INVALID | FINAL | n/a | incorrect_settlement_state | Unknown |
| 31444877 | CYBER_2K26 | 224 | NULL | INVALID | FINAL | n/a | incorrect_settlement_state | Unknown |
| 31477557 | CYBER_2K26 | 216 | NULL | INVALID | FINAL | n/a | incorrect_settlement_state | Unknown |
| 31478702 | CYBER_2K26 | 249 | NULL | INVALID | FINAL | n/a | incorrect_settlement_state | Unknown |
| 31497919 | CYBER_2K26 | 222 | NULL | INVALID | FINAL | n/a | incorrect_settlement_state | Unknown |
| 31530498#i1 | CYBER_2K26 | 241 | NULL | INVALID | FINAL | n/a | incorrect_settlement_state | Unknown |
| 31542576 | CYBER_2K26 | 233 | 223 | INVALID | FINAL | -10 | final_score_disagreement | No |
| 31562539 | CYBER_2K26 | 223 | 185 | OK | FINAL | -38 | final_score_disagreement | No |
| 31584285#i1 | CYBER_2K26 | 227 | NULL | INVALID | FINAL | n/a | incorrect_settlement_state | Unknown |
| 31584379 | CYBER_2K26 | 232 | 219 | OK | FINAL | -13 | final_score_disagreement | No |
| 31608267 | CYBER_2K26 | 221 | 202 | OK | FINAL | -19 | final_score_disagreement | No |
| 31653453 | CYBER_2K26 | 212 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31653454 | CYBER_2K26 | 211 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31653474 | CYBER_2K26 | 217 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31653475 | CYBER_2K26 | 197 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31662807 | CYBER_2K26 | 233 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31662809 | CYBER_2K26 | 260 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31662858 | CYBER_2K26 | 176 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31662868 | CYBER_2K26 | 213 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31662883 | CYBER_2K26 | 236 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31675988 | CYBER_2K26 | 230 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31676006 | CYBER_2K26 | 214 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31676049 | CYBER_2K26 | 244 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31686533 | CYBER_2K26 | 231 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31687248 | CYBER_2K26 | 202 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31688135#i1 | CYBER_2K26 | 207 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31709206 | CYBER_2K26 | 247 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31709214 | CYBER_2K26 | 195 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31709230 | CYBER_2K26 | 239 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31709255 | CYBER_2K26 | 234 | NULL | INVALID | FINAL | n/a | incorrect_settlement_state | Unknown |
| 31742398 | CYBER_2K26 | 203 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31742966 | CYBER_2K26 | 204 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31742971 | CYBER_2K26 | 219 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31742976 | CYBER_2K26 | 216 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31754625 | CYBER_2K26 | 239 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31754626 | CYBER_2K26 | 229 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31754696 | CYBER_2K26 | 219 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
| 31754702 | CYBER_2K26 | 201 | NULL | not readable | FINAL | n/a | missing_raw_parent_or_unreadable_chunk | Unknown |
