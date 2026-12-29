# BLM Opportunity Engine V1 — Local Research Pipeline & Eligibility Gate

**Date:** 2026-12-29
**Scope:** LOCAL ONLY. EC2 is unavailable and was not pursued.
**Mode:** read-only on `blm_metrics_clean.db` (`mode=ro`, `PRAGMA query_only=1`).
No database write, no raw-DB recovery, no training, no settlement evaluation,
no ledger change, no service or deployment change.

**Evidence labels**
- **LOCAL VERIFIED** — measured or tested directly on this host this session.
- **REMOTE VERIFIED** — none in this report.
- **UNVERIFIED** — not tested or not readable.
- **INFERRED** — reasoned from measured or documented evidence, not proved.

---

## 1. Operator direction and milestone

Per operator direction: do not spend the cycle trying to recover the raw
database with 14 GB free. First build a reliable research pipeline on valid
local data. The milestone is a working, independently testable Opportunity
Engine component that **refuses stale or invalid market information**.

This report covers that milestone. It does not train a model and does not
change any gate decision from `docs/analysis/BLM_SETTLEMENT_RECONSTRUCTION_V2.md`:
Gate 1 (data integrity) **NO-GO**, Gate 2 (filtered research) **CONDITIONAL GO**,
Gate 3 (settlement evaluation) **NO-GO**, Gate 4 (profitability research)
**NO-GO**.

---

## 2. What was built

### 2.1 Fail-closed eligibility gate
`blm_v4/anticipatory_opportunity/eligibility.py` (new)

Every row used as a prediction input must pass all checks. Any doubt about the
market is refused. The gate never substitutes an older line and never treats
an unrecognised status as live.

**Row-level checks (`row_eligibility`)**

| Check | Refusal reason(s) |
|---|---|
| Timestamp present, parseable, before cutoff `2026-12-18T09:42:39Z` | `TIMESTAMP_MISSING`, `TIMESTAMP_INVALID`, `POST_CUTOFF` |
| Market line present and > 0 | `MARKET_LINE_MISSING`, `MARKET_LINE_INVALID` |
| Market status provably `LIVE`; `STALE`, `MISSING`, unknown all refused | `MARKET_STALE`, `MARKET_STATUS_MISSING`, `MARKET_STATUS_UNKNOWN` |
| Market age known and <= 300 s (matches `pace_projector.FRESH_LINE_SECONDS`) | `MARKET_AGE_UNKNOWN`, `MARKET_AGE_ABOVE_LIMIT` |
| Observation status `VALID` (`REPLAY`, `MISSING_CLOCK`, others refused) | `OBS_STATUS_<STATUS>` |
| Not terminal | `TERMINAL_ROW` |
| `predictive_eligible` present and true | `NOT_PREDICTIVE_ELIGIBLE` |
| Progress present and in `[0, 100)` | `CLOCK_MISSING`, `PROGRESS_OUT_OF_RANGE` |
| Score fields consistent (`home + away == total`, non-negative) | `SCORE_MISSING`, `SCORE_NEGATIVE`, `SCORE_MISMATCH` |

**Sequence checks (`filter_eligible_rows`)** compare each row with the last
accepted row, so a refused row cannot reset the baseline:
`TIMESTAMP_REVERSAL`, `SCORE_REGRESSION`, `PROGRESS_REGRESSION`.

Rejected rows are always returned with reason codes; nothing is dropped
silently. `summarise_rejections` counts reasons (a row can have several).

**Market-age fallback:** when `market_status == LIVE` but
`market_age_seconds` is absent, age is derived from `captured_at` and
`market_captured_at` and still checked against the 300 s bound. Without both
timestamps the row is refused (`MARKET_AGE_UNKNOWN`). Unknown age on a
non-LIVE row is refused and not rescued.

### 2.2 Read-only research pipeline
`blm_v4/anticipatory_opportunity/research_pipeline.py` (new)

- Connects with `file:...?mode=ro` + `PRAGMA query_only=1`.
- Research window: `2026-09-25T00:00:00Z` to pre-cutoff `2026-12-18T09:42:39Z`.
- Per game: joins `clean_projections` with `clean_observations`, time-ordered
  by `captured_at, id`, then applies the eligibility gate.
- Chronological split boundaries over the pre-cutoff window (70 / 10 / 20):
  - train: `< 2026-12-03T19:12:00Z`
  - val: `2026-12-03T19:12:00Z .. 2026-12-12T04:48:00Z`
  - test: `2026-12-12T04:48:00Z .. 2026-12-18T09:42:39Z`
- `build_examples_from_rows` builds point-in-time features with existing
  `features_at` and labels with existing `build_labels` (labels use only rows
  after the prediction index).
- `pipeline_stats` returns counts plus rejection reasons; checkpoint example
  building is optional (`include_examples=True`) because it is slower.
- No settlement fields are read. No model training is performed.

CLI (read-only):
```
python -m blm_v4.anticipatory_opportunity.research_pipeline --stats \
    --classification CYBER_2K26 --min-rows 20
```
Options: `--split train|val|test`, `--sample-every N` (deterministic spread
sample across the window), `--max-games`, `--examples`.

---

## 3. Tests (LOCAL VERIFIED)

Command:
```
python3 -m pytest -q -p no:cacheprovider tests/anticipatory_opportunity/
```
Result: **42 passed**, 0 failed, in 6.00 s (final run after the last code edit;
the suite includes the existing label, calibration and forecast-snapshot tests).

New tests:
- `tests/anticipatory_opportunity/test_eligibility.py` — valid LIVE row
  accepted; age exactly at 300 s accepted; stale line refused; LIVE status
  with age > 300 s refused; missing/unknown status refused (fail closed);
  missing/invalid line refused; unknown age refused; timestamp fallback only
  for LIVE status; REPLAY and MISSING_CLOCK refused; post-cutoff and exact
  cutoff refused; terminal and non-predictive rows refused; score mismatch
  refused; sequence reversals/regressions refused; a stale row does not reset
  the sequence baseline; rejection summary counts.
- `tests/anticipatory_opportunity/test_research_pipeline.py` — temp SQLite
  fixture: post-cutoff game excluded from window list; stale DB row excluded
  end-to-end; stats keep only eligible rows; chronological splits; examples
  use only rows up to the checkpoint.

No existing test was edited, weakened or removed.

---

## 4. Local pipeline runs (LOCAL VERIFIED; read-only)

### 4.1 CYBER_2K26 — full pre-cutoff window

Command: `--stats --classification CYBER_2K26 --min-rows 20`

| Metric | Value |
|---|---:|
| Games scanned | 2,212 |
| Games with >= 20 eligible rows | 2,112 |
| Raw projection rows | 747,895 |
| Eligible rows in qualifying games | 710,178 |
| Rejected rows | 37,183 |
| Accepted rows in games below 20 rows | 534 |

Rejection reasons (a row can have several):

| Reason | Rows |
|---|---:|
| `PROGRESS_REGRESSION` | 14,033 |
| `MARKET_LINE_MISSING` | 11,168 |
| `MARKET_STATUS_*` for missing line | 11,168 |
| `MARKET_STALE` | 9,347 |
| `MARKET_AGE_ABOVE_LIMIT` | 9,347 |
| `NOT_PREDICTIVE_ELIGIBLE` | 3,036 |
| `PROGRESS_OUT_OF_RANGE` | 3,036 |
| `TERMINAL_ROW` | 3,036 |
| `SCORE_MISSING` | 187 |
| `SCORE_REGRESSION` | 24 |
| `POST_CUTOFF` | 1 |

Note: the full CYBER run started before the last label fix, so the 11,168
missing-line rows were labelled `MARKET_STATUS_UNKNOWN`. Current code labels
the stored status `MISSING` as `MARKET_STATUS_MISSING`. The row count is
unchanged.

### 4.2 BETUAL_NBA — deterministic spread sample

The full BETUAL scan is slow on this host because of random disk I/O on the
17 GB clean DB. A deterministic spread sample was used instead: every 216th
pre-cutoff BETUAL game, capped at 300 games (about 0.46% of the pre-cutoff
BETUAL cohort of 64,781 games).

Command: `--stats --classification BETUAL_NBA --min-rows 20 --sample-every 216 --max-games 300`

| Metric | Value |
|---|---:|
| Games scanned | 300 |
| Games with >= 20 eligible rows | 211 |
| Raw projection rows | 43,683 |
| Eligible rows in qualifying games | 25,528 |
| Rejected rows | 17,286 |
| Accepted rows in games below 20 rows | 869 |

Rejection reasons:

| Reason | Rows |
|---|---:|
| `MARKET_LINE_MISSING` | 17,092 |
| `MARKET_STATUS_MISSING` | 17,092 |
| `MARKET_STALE` | 165 |
| `MARKET_AGE_ABOVE_LIMIT` | 165 |
| `PROGRESS_REGRESSION` | 26 |
| `SCORE_MISSING` | 2 |
| `SCORE_REGRESSION` | 1 |

The BETUAL sample is dominated by missing market lines (17,092 of 43,683 raw
rows, 39.1%), consistent with the documented BETUAL market-capture regression
from 2026-12-02 in the V2 audit. The sample is **INFERRED** to represent the
full BETUAL cohort; it is not a full-cohort measurement.

### 4.3 What the runs show

- The gate works end-to-end on real clean rows: it accepts fresh LIVE rows and
  refuses stale, missing-line, terminal, non-predictive and sequence-regression
  rows with explicit reasons.
- Missing market information is refused, not filled from an older line: the
  BETUAL spread sample refuses 39.1% of its raw rows for missing lines.
- Eligible rows exist for both cohorts: CYBER has 710,178 eligible rows in
  2,112 qualifying pre-cutoff games; the BETUAL sample has 25,528 eligible
  rows in 211 qualifying games. These rows are available for component
  research under Gate 2 (CONDITIONAL GO).
- No settlement-based evaluation is possible or attempted: the strict
  trustworthy settlement sample remains 90 games (3 BETUAL, 87 CYBER).

---

## 5. Gate and research status

- Gate 1 (data integrity): **NO-GO** (unchanged; raw DB torn, partial
  provenance, no prediction ledger).
- Gate 2 (filtered research): **CONDITIONAL GO** (unchanged; this pipeline
  provides the filtered local dataset).
- Gate 3 (settlement evaluation): **NO-GO** (unchanged).
- Gate 4 (profitability research): **NO-GO** (unchanged).
- Opportunity Engine V1: research pipeline and refusal gate are now
  **IMPLEMENTED AND TESTED LOCALLY**. No model was trained or promoted. No
  accuracy, win-rate, ROI or profitability claim is made.

---

## 6. Next actions

1. If an authoritative full BETUAL row count is needed, run the full scan
   when disk I/O is available; the deterministic sample estimate is stated as
   INFERRED until then.
2. Fix the BETUAL market-capture regression from 2026-12-02 in a separate,
   authorized change; do not backfill historical lines.
3. Improve settlement recovery only when >= 80 GB free is available.
4. Build an append-only prediction ledger before any model training or
   profitability claim.
5. Component research (feature/label analysis, calibration and selectivity on
   the filtered rows) can continue under Gate 2, with cohorts kept separate
   and chronological splits preserved.
