# BLM Settlement Readiness & Data Integrity Audit V1

**Date:** 2026-12-29
**Window:** 2026-09-25 00:00:00Z .. 2026-12-24 23:59:59.999999Z (90 days)
**Databases (read-only):** `blm_metrics_clean.db` (`mode=ro&immutable=1`,
`PRAGMA query_only`), `blm_pokerbet.db` (`mode=ro&immutable=1`,
`PRAGMA query_only`).
**Status:** COMPLETE on the local audit host; **remote EC2 state unverified**.

> **Operational blocker (unchanged):** EC2 `blm-stage-cpt` (16.28.142.195)
> port 22 is closed; AWS CLI credentials return `InvalidClientTokenId`.
> This audit does not verify the current remote environment. It applies to
> the local checkout `/home/ubuntu/BLM` only.

**Preservation:** no database was written; no model was trained; no research
ledger or historical prediction was changed; no service was started or
stopped.

---

## 1. Headline decision

| Decision | Result |
|---|---|
| Profitability training / ROI / EV claims | **NO-GO** |
| Settlement-based accuracy evaluation across the full window | **NO-GO** |
| Feature/label research on filtered clean rows | **CONDITIONAL GO** |
| Full window as a training set | **NO-GO** |

**69,179 games is the discovery population, not the usable training set.**
The strict prediction-to-settlement sample that survives all audited gates is
**90 games** (3 BETUAL_NBA, 87 CYBER_2K26). A wider research sample with
market lines exists, but it has no trustworthy settlement link.

---

## 2. Reconciliation table: games surviving each stage

Stages are sequential. A game must pass a stage to enter the next one.

| Stage | Gate | BETUAL_NBA | CYBER_2K26 | Total |
|---|---|---:|---:|---:|
| S0 | Games in 90-day window | 66,901 | 2,278 | 69,179 |
| S1 | Raw-data integrity: pre-cutoff (`first_seen <= 2026-12-18T09:42:39Z`) | 64,781 | 2,212 | 66,993 |
| S2 | Observation integrity: ≥1 observation with `status='VALID'` | 64,547 | 2,209 | 66,756 |
| S3 | Market integrity: ≥1 live total line + a line at `progress_pct >= 75` | 59,133 | 1,834 | 60,967 |
| S4 | Settlement integrity: S3 + `final_total` present + `final_result_status='FINAL'` | 17 | 137 | 154 |
| S5 | Trustworthy link: S4 + readable raw `game_results` with status `OK` and the same total | **3** | **87** | **90** |

Supporting counts outside the sequential funnel:
- S3 with a fresh `LIVE` line at `progress_pct >= 75`: 60,417 (BETUAL 58,592,
  CYBER 1,825).
- Pre-cutoff games with `final_total` + `FINAL` (no S3 filter): 156 (19 / 137).
- Clean-settled games with raw-readable agreeing total (any status): 94 (4 / 90).
- Raw-readable `OK` results for window games: 40,319 (39,090 / 1,229). Only
  94 of these are settled in the clean layer.
- Games with no observations: 103 (101 / 2). Games with observations but zero
  `VALID` rows: 135 (134 / 1). Games with no projection rows: 238.

---

## 3. Stage 1 — Raw-data integrity (2,186 post-cutoff games)

| Measure | Value |
|---|---:|
| Games after raw cutoff | 2,186 |
| — BETUAL_NBA | 2,120 |
| — CYBER_2K26 | 66 |
| First `first_seen_at` after cutoff | 2026-12-19T22:12:37Z |
| Last `first_seen_at` | 2026-12-24T23:47:57Z |
| Last pre-cutoff `first_seen_at` | 2026-12-18T09:41:45Z |
| Last pre-cutoff `last_seen_at` | 2026-12-18T09:42:39Z (raw cut-off) |
| Games starting in the 36.5 h gap (12-18T09:42 .. 12-19T22:12) | 0 |
| Status: ended / live | 2,153 / 33 |
| Settled (`final_total` present) | 2 (both BETUAL, `FINAL`) |
| Projection rows | 863,970 |
| — `LIVE` / `MISSING` / `STALE` | 94,425 / 769,289 / 256 |
| Games with any line / line at `progress_pct >= 75` | 2,172 / 2,107 |

**Explanation.** Raw snapshot writes stop at 2026-12-18T09:42:39Z (torn
`blm_pokerbet.db`). The clean layer has no games starting for 36.5 h, then
records 2,186 games from 2026-12-19T22:12Z to 2026-12-24T23:47Z with no raw
parent. In this tail, 89.1% of projection rows have no market line. These
records have partial provenance. Exclude them from any raw-verified dataset
until the raw DB is repaired. (The 2 post-cutoff settled games also fail S4
because they have no S3 line/observation history in the funnel.)

---

## 4. Stage 2 — Market integrity (the 40.2% missing rate explained)

### 4.1 Overall

| Measure | BETUAL_NBA | CYBER_2K26 | Total |
|---|---:|---:|---:|
| Projection rows | 10,723,276 | 811,928 | 11,535,204 |
| `LIVE` (fresh line) | 6,012,379 | 788,457 | 6,801,836 |
| `STALE` (old line carried) | 82,981 | 9,603 | 92,584 |
| `MISSING` (line is NULL) | 4,627,916 | 13,868 | 4,641,784 |
| MISSING share | 43.2% | 1.7% | 40.2% |
| STALE share | 0.8% | 1.2% | 0.8% |

Missing rows have `live_total_line IS NULL`, `market_status='MISSING'`, and
`market_age_seconds IS NULL`. When a line exists, `market_captured_at` is
always present (0 rows with line but no market timestamp).

### 4.2 Cause: BETUAL market-line capture collapsed on 2026-12-02

MISSING share by month:

| Month | BETUAL_NBA | CYBER_2K26 |
|---|---:|---:|
| 2026-09 | 1.0% | 1.1% |
| 2026-10 | 1.3% | 0.8% |
| 2026-11 | 5.0% | 1.8% |
| 2026-12 | **89.1%** | 2.6% |

Daily step (BETUAL): 2026-12-01 = 4.2% missing; 2026-12-02 = **85.6%**;
2026-12-03 = 90.7%; 2026-12-04 = 88.8%; 2026-12-05 = 89.1%;
2026-12-06 = 88.2%; 2026-12-07 = 89.0%; 2026-12-08 = 88.4%;
2026-12-09 = 88.4%; 2026-12-10 = 88.4%; 2026-12-11 = 87.8%;
2026-12-12 = 88.4%; 2026-12-13 = 86.9%; 2026-12-14 = 88.7%;
2026-12-15 = 87.8%; 2026-12-16 = 88.2%; 2026-12-17 = 94.0%;
2026-12-18 = 95.7%; 2026-12-22 = 95.6%; 2026-12-23 = 95.2%;
2026-12-24 = 96.3%. CYBER stays at 0.8–7.4% on the same days.

Missing is **not** a start-of-game or end-of-game effect. By progress band:
`<25` 708,151; `25–50` 1,189,843; `50–75` 1,324,841; `75–100` 1,418,835;
`>=100` 114. By period: 1st Q 708,181; 2nd Q 1,189,848; 3rd Q 1,322,822;
4th Q 1,418,932; Half End 2,001.

**Conclusion.** The 40.2% rate is almost entirely a BETUAL_NBA market capture
failure that starts on 2026-12-02 and persists to the window end. 99.7% of all
missing rows are BETUAL. The existing `STATUS.md` entry for 2026-12-14 20:55
records a related known issue (Betual event-view rotation and
`MARKET_REFRESH_S = 240`, plus a book-quote fallback that does not re-derive
required pace). This audit proves the timing and size of the failure; it does
not prove the exact code cause. CYBER market capture is healthy.

---

## 5. Stage 3 — Observation integrity (stale, replay, duplicates)

### 5.1 Stale projections: 92,584 rows

| Classification | Rows | Share of stale |
|---|---:|---:|
| BETUAL_NBA | 82,981 | 89.6% |
| CYBER_2K26 | 9,603 | 10.4% |

By `market_age_seconds`: 300–900 s = 30,421; 900–1,800 s = 18,028;
1,800–3,600 s = 7,259; `>=3600 s` = 36,876. No stale row is below 300 s.

By progress: 4th Q 66,510 (71.8%); 3rd Q 16,449; 2nd Q 6,965; 1st Q 2,045;
`>=100` 615. By month: 2026-10 55,356; 2026-11 31,245; 2026-12 5,832;
2026-09 151. Post-cutoff rows: 256 only.

**Class:** stale rows carry a real number that is carried forward from an old
market capture. They are not corrupt; they are old prices. Treat them as a
separate, age-flagged class. Do not use them as fresh opportunity prices.
Filter to `market_status='LIVE'` for price-accurate work; if STALE rows are
used, cap `market_age_seconds` explicitly.

### 5.2 Observation rows: 13,260,784 (BETUAL 12,281,134; CYBER 979,650)

| `status` | BETUAL_NBA | CYBER_2K26 | Total |
|---|---:|---:|---:|
| `VALID` | 10,733,911 | 814,214 | 11,548,125 |
| `MISSING_CLOCK` | 1,492,802 | 104,664 | 1,597,466 |
| `REPLAY` | 54,421 | 60,772 | 115,193 |

Reasons: missing period/quarter = 1,590,398; game-clock regression vs prior
row = 69,203; score regression vs prior row = 45,990; missing/invalid game
clock = 7,068. `terminal=1` and `predictive_eligible=0` for the same 4,530
rows.

Consecutive identical `(home, away, progress)` rows: 6,801,396 (BETUAL
6,360,160; CYBER 441,236) = 51.3% of observations. These are unchanged-state
ticks, not corrupt rows. They matter for training: dedupe or weight them so
long scoreless stretches do not dominate.

### 5.3 Timestamp and state ordering

Row-level anomalies (counts are rows, not distinct games; a distinct-game
count was not computed in this pass):

| Check | BETUAL_NBA | CYBER_2K26 | Total |
|---|---:|---:|---:|
| `captured_at` earlier than previous row of same game | 57,113 | 12,535 | 69,648 |
| Score lower than previous row | 25,526 | 1,195 | 26,721 |
| Progress lower than previous row (>0.01) | 14,327 | 26,419 | 40,746 |
| Projection `captured_at` before `first_seen_at` | — | — | 50 |
| Projection `captured_at` after `last_seen_at` | — | — | 36 |

---

## 6. Stage 4 — Score integrity

| Check | Result |
|---|---:|
| `total_points != home_score + away_score` | **0** |
| Negative scores | 0 |
| `progress_pct` NULL | 1,597,466 (= `MISSING_CLOCK`) |
| `progress_pct` outside 0..100 | 0 |
| Observations with NULL score fields | 1,382,449 (BETUAL 1,296,563; CYBER 85,886) |
| Score null + nonzero `VALID` mismatch | no arithmetic mismatch found |

Arithmetic score integrity passes. Score ordering fails on 26,721 row-to-row
comparisons and scores are NULL on 1.38 M rows. The clean layer already flags
the affected rows with `status='MISSING_CLOCK'` or `'REPLAY'`. Use only
`VALID` rows for score-derived features; any model must also reject
regressions (not just nulls).

Clean game state distribution at window end: `ended` 66,429; `live` 2,743;
`halftime` 7. The 2,743 `live` games have no confirmed final state.

---

## 7. Stage 5 — Settlement integrity

### 7.1 Clean layer (`blm_metrics_clean.db`)

| Measure | BETUAL_NBA | CYBER_2K26 | Total |
|---|---:|---:|---:|
| `final_total` present | 21 | 143 | 164 |
| `final_result_status='FINAL'` | 21 | 137 | 158 |
| `final_result_status='UNKNOWN'` with a total | 0 | 6 | 6 |
| `final_home + final_away != final_total` | 0 | 0 | 0 |
| Games with `final_settled_total` in projections | 21 | 142 | 163 |
| Projection rows with `final_settled_total` | — | — | 57,324 |

Settled by month (all classes): 2026-09 = 0; 2026-10 = 75; 2026-11 = 68;
2026-12 = 21. One settled game (`31115147`, CYBER) has no `final_settled_total`
rows in its 236 projections.

### 7.2 Raw layer (`blm_pokerbet.db`, torn)

`game_results` has 71,969 rows by index count, but a full scan fails with
`database disk image is malformed`. A chunked read-only scan (2,000-id chunks)
recovered **67,090 rows**; 218 of 1,052 chunks failed. This is a partial
recovery, not a count of all results.

Readable rows mapped to the window: **43,495 matched** (BETUAL 41,911;
CYBER 1,584); 25,684 unmatched. By raw status: `OK` 40,319 (39,090 / 1,229);
`INVALID` 1,313; `NEEDS_RECONCILIATION` 1,863. Matched rows with a total:
40,791. `result_reconciliation` (max id 187,080) could not be read in chunks
(0 rows readable).

### 7.3 Clean vs raw agreement

Of 164 clean-settled games, 43 were not found in the readable raw rows
(possible unreadable chunks). Of the 121 found in readable raw rows:
- 105 agree on the total (4 BETUAL + 101 CYBER). Raw status for these: 94 `OK`
  (4 BETUAL + 90 CYBER), 11 `INVALID` (CYBER).
- 16 fail the link: 12 with raw total NULL (raw status `INVALID` or
  `NEEDS_RECONCILIATION`) and 4 with a different raw total (3 CYBER raw `OK`,
  1 CYBER raw `INVALID`).

**Clean final totals are not independently trusted while the raw result
store is torn and 16 of 121 overlap cases do not match.** Only the 90 games
in S5 (raw `OK`, same total, `FINAL`, valid observation, line at ≥75%) meet
the strictest audited check.

**Pipeline gap:** raw-readable `OK` results exist for 40,319 window games
(39,090 BETUAL; 1,229 CYBER), but clean `final_total` exists for only 164.
The settlement link from raw results to the clean layer is stalled or broken
for ~40.3k games. Repairing the raw DB and re-running settlement is a
prerequisite for any settlement-based evaluation.

---

## 8. Stage 6 — Cohort separation

### BETUAL_NBA
- Discovery population: 66,901.
- Post-cutoff excluded: 2,120.
- Observation usable (pre-cutoff, valid obs): 64,547.
- Market usable (line + line at ≥75%): 59,133 (fresh LIVE at ≥75%: 58,592).
- Clean settled FINAL: 21. With line at ≥75%: 19.
- Raw-readable OK results: 39,090. Raw OK + clean settled: 4.
- **Strict trustworthy S5: 3.**
- Market coverage fails from 2026-12-02 onward (~89% missing). No settlement
  scale. **NO-GO for settlement/ROI training.**

### CYBER_2K26
- Discovery population: 2,278.
- Post-cutoff excluded: 66.
- Observation usable: 2,209.
- Market usable: 1,834 (fresh LIVE at ≥75%: 1,825).
- Clean settled FINAL: 137 (+6 UNKNOWN with a total). With line at ≥75%: 137.
- Raw-readable OK results: 1,229. Raw OK + clean settled FINAL: 90
  (87 exact + 3 different total, excluded from S5).
- **Strict trustworthy S5: 87.**
- Market coverage is healthy (~1.7% missing). Observation quality is good but
  has high `REPLAY` share (60,772 of 979,650 rows) and progress regressions
  (26,419 rows). **CONDITIONAL GO for research** with valid-observation and
  line filters. **NO-GO for profitability claims** (N = 87 strict settled).

---

## 9. Stage 7 — Readiness decision

**Overall: NO-GO for profitability training and settlement-based evaluation.
CONDITIONAL GO for data-integrity research.**

Research that may proceed now:
- Feature engineering and historical pattern research on pre-cutoff games
  with `status='VALID'` observations and `market_status='LIVE'` lines.
- Peak / running-minimum and temporal experiments on the same filtered set.
- Market coverage and observation-quality studies.
- Candidate opportunity identification where a valid market line exists.

Not permitted now:
- Any "90% profitable decisions" claim.
- Settlement-based accuracy or expected-value claims across the window.
- Training on the full 69,179-game window, post-cutoff rows, `MISSING` /
  `STALE` market rows, or unvalidated final totals.
- BETUAL_NBA December market-dependent work (coverage fails).

Mandatory filters for any approved research run:
1. `first_seen_at <= 2026-12-18T09:42:39Z`.
2. At least one observation with `status='VALID'`; use only `VALID` rows.
3. `clean_projections.market_status='LIVE'` (or an explicit age cap for STALE).
4. No profitability / ROI target until settlement is repaired and verified.

---

## 10. Data-quality checklist

- No database was written (read-only immutable connections).
- No model was trained, promoted, or deleted.
- No research ledger, historical prediction, or test was changed.
- No production service was restarted or stopped.
- Raw `blm_pokerbet.db` remains torn; repair needs ~80 GB and operator
  approval (disk is 95% full, ~13 GB free).
- `final_total` coverage is sparse (164 of 69,179).
- Raw result reconciliation is incomplete because the raw DB is corrupted.

## 11. Next actions (in order)

1. Restore EC2 access and verify remote DB/repo identity (SSH port 22 closed;
   AWS credentials invalid).
2. Free disk and salvage-rebuild `blm_pokerbet.db` (operator approval).
3. Recompute `clean_games.final_total` / `final_result_status` from repaired
   raw results; reconcile every game against `game_results` and
   `result_reconciliation`.
4. Fix the BETUAL_NBA market-line capture regression that started on
   2026-12-02; measure daily missing rate after fix.
5. Re-run this audit on the repaired, remote environment; produce S0–S5 per
   cohort and issue a new GO / NO-GO decision.
