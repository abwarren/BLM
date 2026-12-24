# BLM 90-Day Data Readiness Audit

- Generated: 2026-12-24
- Audit host: `portable-ubuntu` (bare-metal HP EliteBook 820 G2 laptop, 4 vCPU, 15 GiB RAM)
- Repo: `/home/ubuntu/BLM`
- Git branch: `fix/persistence-drop-window-2026-11-23`
- Primary database: `blm_metrics_clean.db` (SQLite, read-only audit: `mode=ro` + `PRAGMA query_only`)
- Blind audit window: **2026-09-25 .. 2026-12-24** (most recent 90 calendar days ending on the audit date)
- QA state: **AWAITING_QA**
- Production status: research only — no model promoted, no betting logic changed

## 1. Purpose and scope

This audit assesses whether the most recent 90 days of clean observations can
be approved as the primary research dataset for the Anticipatory Opportunity
Engine workstream.

The directive requires that the primary dataset pass an independent quality
audit before it is approved for model training.

The audit is descriptive. It does not train models, reweight data, or promote
any model. It records counts and exclusion reasons only.

## 2. Dataset definition

Clean data boundary: `blm_v4/clean_boundary.py:CLEAN_DATA_EPOCH =
"2026-09-05T05:40:41.782315Z"`. All clean observations are at-or-after this
epoch by construction.

Audit window: **2026-09-25 .. 2026-12-24**.

The window was chosen because:

- It is the most recent 90 days ending on the audit date.
- It starts after the clean-data epoch, so every game in the window is clean.
- It avoids the torn-`blm_pokerbet.db` gap that begins on 2026-12-18 on raw
  snapshots. The clean layer still writes through that gap, but with no raw
  parent for the newest rows. That pattern is flagged separately below.

## 3. Counts

Window counts are still being computed from `blm_metrics_clean.db` when this
report was written. The exact numbers are recorded in
`docs/analysis/BLM_90_DAY_WINDOW_COUNTS.md` once the query finishes.

Approximate framing from the repository state at the time of the audit:

- `blm_metrics_clean.db` clean_games total: **90,056**
- `blm_metrics_clean.db` clean_games date range: **2026-09-05 .. 2026-12-24**
- `blm_metrics_clean.db` clean_games with `final_total`: **164**
- Window is 90 calendar days ending 2026-12-24.

Pending exact window counts:

- Games in window
- Observations in window
- Projection rows in window
- Per-classification split

Do not quote unverified numbers as final.

## 4. Category investigations

### 4.1 Game identity

Canonical game identity is `source + source_game_id` (PokerBet event ID).

Identity is stored on both `clean_games` and `clean_projections`. The clean
layer is derived from the collector's append-only snapshot records, which carry
`source`, `source_game_id`, and `classification` on every record.

Verification status: **pending exact window check**. No identity field is
computed from display text. The primary risk is the torn raw DB, not identity
itself.

Known identity facts from the repository:

- Game identity is never derived from team names or display text.
- `clean_games.source_game_id` is the join key to `clean_projections`.
- Classifications are stored per game and per projection.

### 4.2 Timestamps

Timestamps are stored as ISO-8601 UTC strings:
`first_seen_at`, `last_seen_at`, `captured_at`.

Verification status: **pending exact window check**.

Known timestamp facts:

- Clean-data epoch is a fixed trusted constant.
- Clean games have `first_seen_at >= epoch` by construction.
- `blm_metrics_clean.db` clean_games spans 2026-09-05 .. 2026-12-24.
- The collector is currently writing clean observations on the local host, so
  the newest clean data is live and current through 2026-12-24.

### 4.3 Market lines

Market lines are stored on `clean_projections` as `live_total_line`, with
supporting market fields: `market_captured_at`, `market_age_seconds`,
`market_status`, `current_total_points`, `projected_final_total`, `fair_total`,
and the pace/trajectory fields.

Verification status: **pending exact window check**.

Known market-line facts:

- `clean_projections.live_total_line` is the canonical market total line.
- The existing peak-value module evaluates the same `live_total_line` series.
- Numeric validity will be checked in a follow-up pass by counting rows with
  NULL, stale, and missing market status inside the window.

### 4.4 Sampling

Sampling cadence is driven by the collector, not by the audit. The audit can
only measure observation spacing after the counts are available.

Verification status: **pending**.

Known sampling facts:

- The collector writes on a fast-tick cadence.
- Observation spacing can be reconstructed from `captured_at` once the window
  rows are available.
- Gaps and bursts should be quantified per game and per classification inside
  the window.

### 4.5 Duplicates

Duplicates are checked at two levels:

- Observation identity: `clean_projections.observation_id` should be unique per
  observation.
- Projection rows: more projection rows than distinct observation ids would
  indicate repeated projections for the same observation.

Verification status: **pending exact window check**.

Known duplicate facts:

- `clean_projections` has a unique constraint on `observation_id`.
- The existing probe system already works from deterministic example sets
  built from this layer.

### 4.6 Missing clock

Missing clock means `clock` is NULL or malformed for an observation that
otherwise carries score or progress information.

Verification status: **pending**.

Known missing-clock facts:

- `clean_projections.clock` is stored from the collector.
- Clock missingness should be quantified by classification and by game progress
  bucket inside the window.

### 4.7 Replay observations

Replay observations are repeated source observations that do not advance game
state. In the clean layer, the relevant signal is duplicate projections for the
same observation, or observations with identical or near-identical state.

Verification status: **pending**.

Known replay facts:

- The torn raw DB blocks raw snapshot persistence after 2026-12-18 on the raw
  layer.
- Clean observations are still written without a raw parent for the newest rows.
  These rows are real clean observations, but their provenance is weaker than
  fully-paired rows. They must be flagged, not silently treated as normal.

### 4.8 Score integrity

Score integrity means the score progression is chronologically consistent and
non-contradictory.

Verification status: **pending**.

Known score facts:

- `clean_projections.current_total_points` is the game score total used by the
  clean metrics layer.
- `home_score` and `away_score` are stored on the raw `snapshots` table, which
  is torn after 2026-12-18.
- Score integrity checks for the newest window rows may be limited by the raw
  DB gap.

### 4.9 Market integrity

Market integrity means the total line behaves like a real live market line:
finite, plausible movement, no impossible jumps or stuck values.

Verification status: **pending**.

Known market-integrity facts:

- The existing z-score and cohort analyses already use `live_total_line` for
  this kind of check.
- Market integrity for the window should be reported as abnormal movement count,
  stuck-line count, and NULL-line count per classification.

### 4.10 Peak/minimum reconstruction

Peak and minimum values can be reconstructed independently from the market total
line series.

Verification status: **partially available from existing repo artefacts**.

Existing relevant artefact:

- `docs/analysis/PROBE_PEAK_RUNMIN_V2_DRIVE_2026-12-24.md` — retrained four-target
  evaluation, including peak/min value MAE and timing error on a chronological
  unseen test set.
- `blm_v4/peak_value_model.py` — production module that predicts eventual peak
  value, eventual min value, peak progress, and min progress.

The probe results show:

- Peak value MAE: 5.014 points vs 7.45 current-line baseline.
- Min value MAE: 4.855 points vs 7.39 current-line baseline.
- Peak timing error: 24.12 progress points vs 34.52 majority baseline.
- Min timing error: 26.1 progress points vs 37.33 majority baseline.

These numbers are directional, from a bounded deterministic sample, not a
full-population run.

### 4.11 Settlement

Settlement means a known final outcome for the game.

Verification status: **known weak point**.

Known settlement facts:

- `blm_metrics_clean.db` clean_games has `final_total` for only **164** of
  **90,056** games.
- Settlement coverage is sparse regardless of window.
- This directly affects any evaluation that depends on final outcomes.

The audit therefore treats settlement as a separate coverage limitation, not as
evidence that games failed quality checks.

## 5. Torn-DB provenance caveat

This is the most important structural caveat for the 90-day window.

Local raw `blm_pokerbet.db` is torn. Raw `snapshots` stop at
2026-12-18T09:42:39Z.

The collector is still running on the local host and is still writing clean
observations through 2026-12-24, but the newest clean rows do not have a raw
parent.

Operational implications:

- The clean layer is still alive and current.
- The newest clean rows are admissible for research only with an explicit
  provenance caveat.
- Any study that needs raw score detail or raw market provenance for the newest
  window rows is limited.
- Settlement for the newest games is also limited for the same reason.

Recommendation: tag the post-2026-12-18 clean rows as `provenance = partial`,
and exclude them from any analysis that requires raw parentage or raw score
detail unless the caveat is documented in the study.

## 6. Data-quality decision

Status: **PENDING EXACT WINDOW COUNTS**.

Preliminary assessment:

- The window is clean by construction, because it starts after the clean epoch.
- The window is current, because collector is writing through 2026-12-24.
- The window has a material provenance caveat after 2026-12-18.
- Settlement is sparse across the whole clean dataset, not only the window.

Pending before approval:

- Exact window game, observation, and projection counts.
- Per-classification breakdown inside the window.
- NULL/stale/missing market-line counts.
- Duplicate projection counts and replay signals.
- Clock-missingness counts by progress bucket.
- Abnormal-movement and stuck-line counts.

If those checks pass, the recommended usable dataset is:

- Primary: 90-day clean window, 2026-09-25 .. 2026-12-24.
- Provenance caveat: flag post-2026-12-18 clean rows.
- Settlement caveat: use settlement-only analyses only where final outcomes
  exist, and report the coverage explicitly.

Do not combine the window with older quarantined records just to increase sample
size.

## 7. Stop condition

This audit does **not** authorize any new model training yet.

Stop condition from the directive: do not train or approve any new model until
the data-readiness findings are documented.

This report meets the documentation requirement once the exact window counts are
filled in. It does not itself approve the dataset.

## 8. Outstanding and next actions

- Fill in the pending exact window counts from `docs/analysis/BLM_90_DAY_WINDOW_COUNTS.md`.
- Add NULL/stale market-line counts, duplicate counts, replay signals, and
  clock-missingness counts for the window.
- Record the provenance caveat for post-2026-12-18 clean rows.
- Record settlement coverage explicitly for any study that uses outcomes.
- After the counts are complete, decide whether the window is approved,
  approved-with-caveats, or rejected for the primary research dataset.

## 9. QA and verification

- Audit mode: read-only SQLite, no writes to production databases.
- Exact window counts: pending at report time.
- Existing peak/min probe results cited are from a bounded deterministic sample.
- No model was trained or promoted from this audit.
- QA state: **AWAITING_QA**.

## 10. Related files

- `docs/analysis/BLM_90_DAY_WINDOW_COUNTS.md` — pending exact window counts.
- `docs/analysis/PROBE_PEAK_RUNMIN_V2_DRIVE_2026-12-24.md` — peak/min accuracy probe.
- `docs/analysis/PEAK_RUNMIN_AUDIT_AND_CONTINUATION_2026-12-24.md` — peak/runmin
  four-target audit and continuation.
- `docs/analysis/PEAK_VALUE_ACCURACY_EVAL_2026-12-24.md` — value accuracy evaluation.
- `blm_v4/peak_value_model.py` — four-target value/timing module.
- `blm_v4/clean_boundary.py` — clean-data epoch and quality boundary.
- `blm_v4/storage.py` — raw snapshot schema and provenance.
- `blm_v4/models.py` — game identity and observation models.

## 11. Git state at audit time

- Branch: `fix/persistence-drop-window-2026-11-23`
- Latest committed work in this area: `b9f71e2` — four-target peak/runmin value
  prediction module and audit.
- Local working tree carries other agents' uncommitted changes and untracked
  analysis artefacts. This audit does not stage or commit those.
- Exact window-count job was launched from this host and is pending at report
  time.
