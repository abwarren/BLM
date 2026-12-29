# BLM Opportunity Engine Data Validity V1

**Date:** 2026-12-29
**Scope:** LOCAL ONLY. EC2 is unavailable and was not contacted.
**Mode:** read-only on production/clean databases; new research-only code and
a new separate append-only research ledger file. No production DB write, no
raw recovery, no training, no settlement/ROI claims, no service or deployment
change.

**Evidence labels**
- **LOCAL VERIFIED** — measured or tested directly on this host this session.
- **REMOTE VERIFIED** — none in this report.
- **UNVERIFIED** — not tested or not readable.
- **INFERRED** — reasoned from measured or documented evidence, not proved.

---

## 1. Summary

| Work package | Status | Result |
|---|---|---|
| P0 audit all 11 test failures | COMPLETE | 11 failures classified into 5 root causes; no test or production rule changed |
| P0 research-only stale-market exclusion | COMPLETE | Existing gate confirmed; tests pass |
| P0 validate market freshness at prediction time | COMPLETE | Gate refuses non-LIVE/unknown/over-age rows; 48 tests pass |
| P1 investigate 10 recoverable settlements | COMPLETE | All 10 raw rows are readable, totals agree, raw status `INVALID` |
| P1 audit execution-to-game settlement matching | COMPLETE | 1,758 execution rows, 1,529 games, all found in clean; 19 games settled |
| P1 why historical predictions are not persisted | COMPLETE | Clean/legacy tables empty; raw `predictions` has 32,381 rows from 2026-09-02..05 only; scorecard prediction freeze is on by default |
| P1 append-only prediction experiment ledger | COMPLETE | New module + tests; 101,989 evaluation predictions recorded, 0 outcomes |
| P2 evaluate OE V1 on eligible observations | COMPLETE (full CYBER test split; 200-game BETUAL test sample) | Metrics below; no profitability claim |
| P2 measure selection coverage and performance | COMPLETE | Coverage/precision and calibration reported; samples are small |

**Gates unchanged:** Gate 1 NO-GO; Gate 2 CONDITIONAL GO; Gate 3 NO-GO;
Gate 4 NO-GO. The 90% profitable-decision target remains an unvalidated
research objective.

---

## 2. P0 — Audit of the 11 existing test failures (LOCAL VERIFIED)

Command:
```
python3 -m pytest -q -p no:cacheprovider \
  tests/test_predictive_settlement_separation.py \
  tests/test_live_market_gate.py \
  tests/test_m009_market_freshness.py \
  tests/test_settle_worker.py
```
Result: **11 failed, 26 passed**, 1 warning, 284.36 s. No test was edited,
weakened or removed by this session.

| # | Failing test | Measured cause | Root-cause class |
|---:|---|---|---|
| 1 | `test_predictive_settlement_separation.py::test_terminal_row_absent_from_predictive_checkpoints` | `G-SEP` has `pct10..pct90`, `q2..q4`, `final`, but no `q1`. The first fixture frame is quarter 1 with 0-0 score and zero elapsed; it cannot be projected, so `_record_game` skips it. The test still expects `q1`. | Stale fixture expectation |
| 2 | `test_live_market_gate.py::test_ineligible_market_suppresses_an_otherwise_true_condition` | `under_alert_state` now returns extra keys `market_age_s`, `under_price`, `profile` (working-tree alert profile change). Test asserts an exact older key set. | Response schema drift (test not updated) |
| 3 | `test_live_market_gate.py::test_every_served_game_carries_an_explicit_eligibility_reason` | Same extra keys in `under_alert` on the served payload. | Response schema drift (test not updated) |
| 4 | `test_live_market_gate.py::test_api_active_flag_follows_the_gate` | No quantitatively qualifying, state-fresh game exists in the test payload to exercise the gate. | Fixture/environment dependence |
| 5 | `test_live_market_gate.py::test_opening_line_is_never_substituted_for_a_stale_live_line` | The source-slice test finds the substring `total_line` in a comment (`market.total_line`) inside the gate block. No opening-line fallback is present. | Brittle substring assertion |
| 6 | `test_live_market_gate.py::test_stale_market_lifecycle` | Node `ReferenceError: fmtDateTime is not defined`. The test extracts only `STORE_BEGIN..STORE_END` from `dashboard.js`; the working-tree change added `fmtDateTime` outside that block and calls it inside history rows. | Test stub missing new helper |
| 7 | `test_settle_worker.py::test_valid_verdicts_reach_the_frontend_with_the_correct_colour` | Same `fmtDateTime` ReferenceError. | Same as #6 |
| 8 | `test_settle_worker.py::test_no_line_remains_no_line_and_never_coloured` | Same `fmtDateTime` ReferenceError. | Same as #6 |
| 9 | `test_settle_worker.py::test_no_final_remains_no_final_and_never_coloured` | Same `fmtDateTime` ReferenceError. | Same as #6 |
| 10 | `test_settle_worker.py::test_pending_remains_pending_and_never_coloured` | Same `fmtDateTime` ReferenceError. | Same as #6 |
| 11 | `test_m009_market_freshness.py::test_blm_market_diff_sign` | Measured `G-MIX` pct10: `live_market_line=172.0`, `blm_fair_value=165.5`, `market_vs_fair=+6.5`. The test expects fair ≈182.4 and `market_vs_fair < 0`. The sign relation (`live - fair`) is intact; the expected fair value is stale. | Stale model/fixture expectation |

**Interpretation:** five failures are caused by the test harness or test
expectations not keeping up with working-tree changes (alert profile keys and
`fmtDateTime`); four are one missing helper in the JS test stub; one is a
brittle source-substring check; one is a fixture with no qualifying game; one
is a stale projected-fair expectation. None proves a settlement-link or
market-safety regression. None was fixed here because the directive forbids
changing production behaviour in this package and several touched files
belong to other uncommitted work.

---

## 3. P0 — Stale-market exclusion and prediction-time freshness (LOCAL VERIFIED)

The fail-closed gate from the previous milestone
(`blm_v4/anticipatory_opportunity/eligibility.py`) is confirmed:

- A row is refused if the line is missing or invalid; if `market_status` is
  not exactly `LIVE` (missing/unknown/stale all refused); if market age is
  unknown or above 300 s; if the observation status is not `VALID`; if it is
  terminal, non-predictive, post-cutoff, has a missing/invalid clock, score
  mismatch, or breaks sequence order.
- Age is evaluated at the prediction row (`captured_at - market_captured_at`
  / stored `market_age_seconds`). A stale line is never replaced by an older
  line.
- Rejected rows are returned with explicit reason codes.

Tests:
```
python3 -m pytest -q -p no:cacheprovider tests/anticipatory_opportunity/
```
**48 passed**, 0 failed (42 earlier + 6 new prediction-ledger tests).

---

## 4. P1 — The 10 potentially recoverable settlements (LOCAL VERIFIED)

All 10 are `CYBER_2K26`. Raw rows were read directly from
`blm_pokerbet.db.game_results` (read-only). All 10 have the same raw and clean
score, `final_result_status='INVALID'`, `result_source=None`, and a clean row
with `FINAL` status and matching `final_total`. Timestamps differ by
0.18–1.95 s.

| Game ID | Raw home-away (total) | Raw status | Clean status | Clean total | Raw-vs-clean time diff |
|---|---|---:|---|---:|---:|
| 31114190 | 108-100 (208) | INVALID | FINAL | 208 | 0.287 s |
| 31115147 | 97-107 (204) | INVALID | FINAL | 204 | 0.179 s |
| 31123123 | 104-103 (207) | INVALID | FINAL | 207 | 0.738 s |
| 31146045 | 115-108 (223) | INVALID | FINAL | 223 | 1.017 s |
| 31180498 | 117-109 (226) | INVALID | FINAL | 226 | 0.340 s |
| 31180523 | 102-100 (202) | INVALID | FINAL | 202 | 0.461 s |
| 31206342 | 117-123 (240) | INVALID | FINAL | 240 | 0.265 s |
| 31212737 | 105-98 (203) | INVALID | FINAL | 203 | 1.244 s |
| 31223926#i1 | 126-146 (272) | INVALID | FINAL | 272 | 0.430 s |
| 31317830 | 112-104 (216) | INVALID | FINAL | 216 | 1.947 s |

**Assessment:** all 10 are recovery candidates: the raw row is readable and the
score agrees with the clean row; only the raw result status is `INVALID`. A
future authorized migration should reconcile the status while preserving the
existing rows and reporting conflicts. **No database row was changed this
session.**

---

## 5. P1 — Execution-to-game settlement matching (LOCAL VERIFIED)

Read-only join of `blm_betting.db.bet_executions` to
`blm_metrics_clean.db.clean_games`:

- Execution rows: **1,758**; distinct games: **1,529**.
- All 1,529 game IDs exist in `clean_games`.
- Games with `final_result_status='FINAL'` and non-null `final_total`:
  **19** (18 `CYBER_2K26`, 1 `BETUAL_NBA`).

| Execution status | Rows | Distinct games | Games in clean | Games with FINAL total |
|---|---:|---:|---:|---:|
| ACCEPTED | 40 | 40 | 40 | 1 |
| BLOCKED | 314 | 201 | 201 | 1 |
| FAILED | 796 | 761 | 761 | 11 |
| SUBMITTED | 447 | 447 | 447 | 4 |
| UNKNOWN | 161 | 124 | 124 | 2 |

- The 1 settled `BETUAL_NBA` game (`31560620`) has a `BLOCKED` execution.
- Only one `ACCEPTED` execution game (`31123206#i1`) has a clean `FINAL`
  total. `ACCEPTED` is a submission state, not proof of a winning bet.
- `bet_executions` has no outcome/result column; settlement would require the
  verified final total, selection and triggered line, and still only 19 of
  1,529 games have that. No win-rate or ROI calculation is justified.

---

## 6. P1 — Why historical predictions are not persisted (LOCAL VERIFIED)

| Store | Table | Rows |
|---|---|---:|
| `blm_historical.db` | `games`, `snapshots`, `signals`, `market_events`, `predictions` | **0 each** |
| `blm_pokerbet.db` (raw) | `predictions` | **32,381** |
| `blm_pokerbet.db` (raw) | `prediction_scores` | **27,336** |

Raw `predictions` contents:

- Model version: `v4-pace-1` (all rows).
- Date range: `2026-09-02T15:27:21Z` to `2026-09-05T10:07:39Z` only.
- Cohorts: BETUAL_NBA 30,377; CYBER_2K26 2,004.
- Checkpoints: q1–q4, pct10–pct90, final.
- `prediction_scores`: BETUAL_NBA 26,247 (1,971 games); CYBER_2K26 1,089
  (110 games), same 2026-09-02..05 range.

**Cause (LOCAL VERIFIED from code):** `blm_v4/scorecard.py` has
`_prediction_freeze_active()` which returns `True` unless
`BLM_PREDICTION_FREEZE=0`. Both prediction writers return early when frozen
with `FREEZE_REASON` ("prediction generation frozen — clean-data accumulation
phase"). The default is frozen, the last raw prediction write is 2026-09-05,
and the 90-day clean window starts 2026-09-25; therefore no prediction rows
exist in the window. The `blm_historical.db` schema belongs to the older V3
collector and is completely empty. The raw database has been torn since
2026-12-18. The environment variable on the running service is **UNVERIFIED**
(no service inspection performed).

---

## 7. P1 — Append-only prediction experiment ledger (LOCAL VERIFIED)

New module: `blm_v4/anticipatory_opportunity/prediction_ledger.py`.

- Separate research SQLite file (default
  `ml/research/opportunity_engine_ledger.db`, overridable by
  `BLM_OE_LEDGER_PATH` or `path` argument). It is `*.db`-ignored by git and is
  not a production database.
- `prediction_ledger` records: prediction_id, recorded_at_utc, experiment_id,
  model_version, cohort, split, source_game_id, checkpoint_index,
  observation_timestamp, raw/calibrated peak and min probabilities, predicted
  magnitudes/timings, direction, confidence, input_ref, payload_json.
- `prediction_outcomes` is a separate table keyed by prediction_id with
  settlement_status, final_total, outcome_type, actual peak/min movements.
- SQLite triggers `BEFORE UPDATE` and `BEFORE DELETE` raise `ABORT` on both
  tables. Duplicate prediction_id is rejected. Outcome requires an existing
  prediction.
- Read path uses `mode=ro` + `PRAGMA query_only=1`.
- Tests: `tests/anticipatory_opportunity/test_prediction_ledger.py` — 6 passed
  (append/read, immutability, duplicate rejection, required field rejection,
  outcome append-only + link, missing prediction rejection).

Demonstration ledger (written by the evaluations below): **101,989** prediction
rows across four experiments, **0** outcome rows. These were recorded during a retrospective backtest;
the ledger's append-only rule is enforced, and future live use must call
`append_prediction` at prediction time before the outcome is known.

---

## 8. P2 — Opportunity Engine V1 evaluation on eligible observations (LOCAL VERIFIED)

New script: `blm_v4/anticipatory_opportunity/evaluate_v1.py`. It uses the
existing artefacts in `ml/models/opportunity_engine_v1/` without retraining,
applies the eligibility gate, uses the chronological `test` split
(2026-12-12T04:48Z .. 2026-12-18T09:42:39Z), keeps cohorts separate, uses
future market movements as labels only (no settlement data), and appends each
prediction to the ledger before metrics are reported. Because the scans are
bounded by local disk speed, deterministic spread samples were used.

### 8.1 CYBER_2K26 — full chronological test split (all 156 test games)

| Metric | Value |
|---|---:|
| Games scanned / with ≥20 eligible rows | 156 / 155 |
| Eligible rows | 82,255 |
| Checkpoint examples | 81,790 |
| Ledger rows appended | 81,790 |

| Target | Base rate | AUC raw | AUC calibrated | Brier raw | Brier calibrated |
|---|---:|---:|---:|---:|---:|
| Peak event | 0.7805 | 0.7150 | 0.7039 | 0.1565 | 0.1616 |
| Min event | 0.8062 | 0.7214 | 0.6925 | 0.1496 | 0.1555 |

Selection coverage (calibrated probability, top fraction):

| Target | Top 1% precision | Top 3% | Top 5% | Top 10% |
|---|---:|---:|---:|---:|
| Peak event | 0.952 | 0.942 | 0.884 | 0.892 |
| Min event | 0.954 | 0.964 | 0.922 | 0.914 |

Regression MAE: peak increment 6.36, min decrement 6.21, peak timing 17.04 pp,
min timing 22.46 pp.

Calibration note: peak 70–79 bucket: predicted 0.78 vs observed 0.83; 90–94:
predicted 0.92 vs observed 0.88. Min 50–59 bucket: predicted 0.53 vs observed
0.81 — poorly calibrated below 60; 95–100 bucket: predicted 1.00 vs observed
0.89.

### 8.2 BETUAL_NBA — test split sample (200 of 5,707 games, every 28th)

| Metric | Value |
|---|---:|
| Games scanned / with ≥20 eligible rows | 200 / 157 |
| Eligible rows | 5,381 |
| Checkpoint examples | 4,910 |
| Ledger rows appended | 4,910 |

| Target | Base rate | AUC raw | AUC calibrated | Brier raw | Brier calibrated |
|---|---:|---:|---:|---:|---:|
| Peak event | 0.6479 | 0.6501 | 0.6298 | 0.2244 | 0.2454 |
| Min event | 0.5951 | 0.5383 | 0.5328 | 0.2501 | 0.2474 |

Selection coverage (calibrated probability, top fraction):

| Target | Top 1% precision | Top 3% | Top 5% | Top 10% |
|---|---:|---:|---:|---:|
| Peak event | 0.776 | 0.789 | 0.764 | 0.741 |
| Min event | 0.571 | 0.571 | 0.528 | 0.607 |

Regression MAE: peak increment 5.06, min decrement 4.15, peak timing 14.97 pp,
min timing 18.86 pp.

### 8.3 Limits of these results

- The CYBER result covers the whole chronological test split (155 qualifying
  games). The BETUAL result is a 200-game deterministic spread sample, not the
  full 5,707-game test split; 43 of 200 sampled BETUAL games had fewer than 20
  eligible rows because of the market-capture regression.
- The earlier 30-game CYBER sample gave optimistically higher AUC (0.746/0.738)
  than the full test split (0.704/0.692). The small sample is superseded.
- Checkpoints within one game are correlated; selection precision is measured
  at checkpoint level, not independent game level.
- The existing artefacts were trained earlier on a 50-game mixed sample
  (`metadata.json`), not under the current filtered gate. They are being
  evaluated, not promoted.
- These metrics measure **prediction quality** (event probability, magnitude,
  timing) only. They do not measure **opportunity quality** or **profitability**.
  No win rate, ROI, CLV or drawdown is computed because no verified
  entry/exit prices and settlement chain exist.
- The 90% profitable-decision target remains **unvalidated**.

## 9. Files and next actions

**New files this session**
- `docs/analysis/BLM_OPPORTUNITY_ENGINE_DATA_VALIDITY_V1.md` (this report)
- `blm_v4/anticipatory_opportunity/prediction_ledger.py`
- `blm_v4/anticipatory_opportunity/evaluate_v1.py`
- `tests/anticipatory_opportunity/test_prediction_ledger.py`
- `ml/research/opportunity_engine_ledger.db` (research data, git-ignored)

**Modified**
- `blm_v4/anticipatory_opportunity/research_pipeline.py` (added `sample_every`
  to `iter_eligible_games`)
- `blm_v4/anticipatory_opportunity/README.md`, `STATUS.md`

**Next actions**
1. Fix or update the 11 failing tests in a separate, authorized change; do not
   weaken assertions. Priority: the `fmtDateTime` test stub and the alert
   profile key-set assertions, then the fixture q1 / fair expectations.
2. When storage ≥80 GB is available, reconcile the 10 recoverable settlement
   statuses in a copy first, then promote with conflict reporting.
3. Restore prediction persistence (decision needed on the prediction freeze)
   and write predictions to the append-only ledger at prediction time.
4. Re-run the OE evaluation on the full chronological test split when disk
   time permits; keep cohorts separate.
5. Fix the BETUAL market capture path separately; do not backfill prices.
