# BLM — C-Series Full-Database Frequency

**Date:** 30 December 2026
**Mode:** research only, local, read-only.
**Rule:** no production change, no strategy/threshold change, no model
training, no database write or repair, no EC2 access.
**Evidence labels:** `LOCAL VERIFIED` reads on `blm_metrics_clean.db`.
Counts are exact; no synthetic or substituted reference values.

**Script:**
`blm_v4/anticipatory_opportunity/c_series_full_database_validation.py`
**Machine-readable outputs:**
- `analysis/c_series_full_database_frequency_2026-12-30.json`
- `analysis/c_series_overlap_matrix_2026-12-30.csv`
- `analysis/c_series_clean_boundary_games_2026-12-30.csv`
- `analysis/c_series_data_quality_exclusions_2026-12-30.json`

---

## 1. Database and date coverage

### 1.1 Which database was usable?

| Source | Usable for full scan? | Reason |
|---|---|---|
| `blm_metrics_clean.db` | **Yes** (read-only) | Largest clean local store of games, observations, projections and market observations. Used. |
| `blm_pokerbet.db` / recovery copy | **No** | Malformed pages; full scans fail with `database disk image is malformed`. Not repaired. Prior read-only audits recovered only the strict verified subset (90 games). |
| Historical CSV + shadow JSONL | **Yes, exported** | Used for the historical 281-game reconstruction and the overlap matrix. |
| Other research databases | No | Not needed for the C-series frequency question. |

### 1.2 Clean-database extent and identity

- Earliest game first-seen: **2026-09-05T05:40:48Z**
- Latest game last-seen: **2026-12-24T23:57:52Z**
- `clean_games` source rows: **90,205**
- Unique canonical games using `base_game_id`: **86,328**
- Suffix variants grouped into their base game: **3,877** source rows
  (for example `30692070`, `30692070#i1`, `30692070#i2` are one canonical
  game). Every count below uses **unique `base_game_id`**, never repeated
  checkpoints or suffix rows as independent games.

### 1.3 Data availability funnel (unique games)

| Stage | Games |
|---|---:|
| Total unique canonical games | 86,328 |
| With any observation | 86,198 |
| With a VALID observation | 86,052 |
| With a VALID line observation | 85,467 |
| With a VALID line + price observation | 85,455 |
| With sufficient time-series (\>=20 VALID observations) | 68,941 |
| With any market observation / market line | 85,615 |
| With `clean_games.final_total` | 164 |
| With strict raw-verified outcome | 90 |
| With a usable 75% boundary row | **80,201** |
| Boundary games that are CLEAN (not stale) | 76,841 |
| Boundary games with entry and closing-price proxy | 77,014 |
| Boundary games with \>=20 VALID observations | 66,891 |

**What is missing from the clean DB:** it does not store `competition_slug`
or the point-in-time per-competition league pace and Q3 pace references.
It also has `final_total` for only 164 games, and strict raw-verified
settlements for 90 games (all in the train split).

---

## 2. What can and cannot be evaluated on the clean DB

| Strategy / condition | Status | Reason |
|---|---|---|
| **C2** | **EVALUABLE** | Uses only `recent_pace_3m - actual_pts_per_min <= -0.5`, both stored with the boundary row. |
| **C1** | **UNAVAILABLE** | Needs `required_pts_per_min / league_average_pace`; per-competition league pace reference is not stored. |
| **C3** | **UNAVAILABLE** | Needs league pace and per-competition Q3 reference. |
| **C5** | **UNAVAILABLE** | Needs league pace and per-competition Q3 reference. |
| **R2** | **UNAVAILABLE** | Needs per-competition Q3 reference. |
| **Production trigger condition** | **UNAVAILABLE** | Needs `actual < league_avg` AND `required > league_avg * 1.04`; `league_avg` is not stored. |

No classification-level average was substituted for the missing
per-competition reference. `BETUAL_NBA` covers five competitions, so a
classification-level mean would change the definition.

Consequence: the C2 count below is evaluated on **all usable 75% boundary
games**, not on the production trigger subset. It is therefore **not
directly comparable** with the historical 39.5% C2 coverage (which was
computed on production triggers only).

---

## 3. C2 frequency on the clean DB

Boundary definition (same row selection as the historical analysis): first
`clean_projections` row per canonical game with `progress_pct >= 75` and
`< 100`, VALID, non-terminal, actual/required/live line present.

| Metric | Value |
|---|---:|
| Unique games in DB | 86,328 |
| Boundary games tested | 80,201 |
| C2 TRUE | **51,218** |
| C2 FALSE | 28,002 |
| C2 UNAVAILABLE | 981 |
| Trigger rate per 100 total games | **59.33** |
| Trigger rate per 1,000 total games | **593.30** |
| Trigger rate per 100 boundary games | **63.86** |
| Trigger rate per 1,000 boundary games | **638.62** |
| Average C2 triggers per total game | 0.5933 |
| Average C2 triggers per boundary game | 0.6386 |
| Clean-boundary subset C2 TRUE | 49,757 / 76,841 = **64.75%** |

C2 is **common, not rare**: it fires on about two thirds of boundary games
and on about 59% of all canonical games in the clean DB.

### 3.1 By provider

| Classification | Total games | Boundary games | C2 TRUE | Rate per 100 total games |
|---|---:|---:|---:|---:|
| BETUAL_NBA | 83,447 | 77,684 | 50,279 | 60.25 |
| CYBER_2K26 | 2,881 | 2,517 | 939 | 32.59 |

BETUAL_NBA dominates the database (96.7% of canonical games). C2 is much
more frequent on BETUAL_NBA boundary games.

### 3.2 Monthly and quarterly frequency

| Period | Boundary games | C2 TRUE | C2 rate per 100 boundary |
|---|---:|---:|---:|
| 2026-09 (from 5 Sep) | 19,125 | 9,905 | 51.79 |
| 2026-10 | 18,266 | 12,428 | 68.04 |
| 2026-11 | 24,688 | 16,693 | 67.62 |
| 2026-12 (to 24 Dec) | 18,122 | 12,192 | 67.28 |
| 2026-Q3 (partial) | 19,125 | 9,905 | 51.79 |
| 2026-Q4 | 61,076 | 41,313 | 67.64 |

### 3.3 Missing-data and exclusion breakdown

| Bucket | Games | Rate |
|---|---:|---:|
| Total unique games | 86,328 | 100% |
| No usable 75% boundary row | 6,127 | 7.10% of all games |
| Boundary but C2 metric unavailable | 981 | 1.22% of boundary games |
| Boundary, C2 condition not satisfied | 28,002 | 34.92% of boundary games |
| Boundary, C2 triggered | 51,218 | 63.86% of boundary games |
| Boundary but C1/C3/C5/R2 reference unavailable | 80,201 | 100% of boundary games |
| Boundary but production-trigger reference unavailable | 80,201 | 100% of boundary games |
| Stale boundary games (not CLEAN) | 3,360 | 4.19% of boundary games |

"No usable boundary row" includes games with no 75% VALID non-terminal
projection, or with missing actual pace, required pace or live line. The
clean DB does not allow a clean separation of every sub-reason without a
second full scan; the total is exact.

### 3.4 Opportunity quality (C2, 11 Sep-24 Dec span of boundary rows)

- Boundary date span: 111 days; active boundary days: 103.
- Average C2 triggers per active day: **~497**; per day with a C2 trigger:
  **~502**; per week: **~3,230**; per month: **~14,046**.
- Highest days: 2026-12-10 (906), 2026-11-09 (883), 2026-10-08 (877),
  2026-10-05 (876), 2026-12-14 (872).
- Lowest active days: 2026-09-26 (71), 2026-12-22 (100), 2026-09-30 (107),
  2026-10-02 (107), 2026-09-05 (116).
- Highest ISO weeks: 2026-W50 (4,468), 2026-W41 (4,429), 2026-W45 (4,252),
  2026-W49 (3,962), 2026-W46 (3,897).
- Lowest active ISO weeks: 2026-W36 (310, partial start), 2026-W40 (1,036),
  2026-W52 (1,317, partial end), 2026-W43 (1,423), 2026-W42 (2,413).

By progress band at the 75% boundary:

| Progress band | C2 TRUE |
|---|---:|
| 75-80% | 45,362 |
| 80-85% | 3,401 |
| 85-90% | 1,418 |
| 90-100% | 1,037 |

By live line band:

| Line band | C2 TRUE |
|---|---:|
| <140 | 1,580 |
| 140-160 | 7,318 |
| 160-180 | 12,706 |
| 180-200 | 9,816 |
| >=200 | 19,798 |

By entry under-price band:

| Under price | C2 TRUE |
|---|---:|
| <1.70 | 6,261 |
| 1.70-1.85 | 11,199 |
| 1.85-2.00 | 20,260 |
| >=2.00 | 13,487 |

Rarity interpretation:
- C2 is **not selective** on the clean DB: it triggers on 63.9% of boundary
  games and generates hundreds of opportunities per day.
- C1/C3/C5/R2 cannot be classified as rare selective signals from the
  clean DB, because their required input references are **missing**; their
  historical rarity (6.0%-52.3% of triggers) is historical only.

---

## 4. Success rate by outcome definition (clean DB)

Only 164 boundary games have a clean `clean_games.final_total`; 90 of those
are strict raw-verified. All 90 verified are in the train split.

| Population | n | UNDER | OVER | UNDER rate (95% CI) |
|---|---:|---:|---:|---|
| All boundary games with clean final_total | 164 | 79 | 85 | 48.17% (41.8-56.9%) |
| C2 TRUE with clean final_total | 74 | 35 | 39 | 47.30% (38.8-61.0%) |
| Strict raw-verified boundary games | 90 | 52 | 38 | 57.78% (49.9-69.9%) |
| C2 TRUE + strict raw-verified | 45 | 24 | 21 | 53.33% (43.6-71.6%) |

Flat-stake 1-unit ROI is computable only on the strict verified subset at
the 75% boundary entry price (see the expanded validation report):
all 90 verified: +9.18% (95% CI -10.3 to +28.6); C2 TRUE verified (45):
+2.71% (95% CI -25.7 to +31.2). Both intervals cross zero and both are
in-sample train-split results.

---

## 5. Strategy overlap

### 5.1 Historical 281 resolved CLEAN triggers (all five evaluable)

Pairwise counts (number of games where both are TRUE):

| | C1 | C2 | C3 | C5 | R2 |
|---|---:|---:|---:|---:|---:|
| **C1** | 17 | 7 | 9 | 9 | 6 |
| **C2** | 7 | 111 | 75 | 53 | 50 |
| **C3** | 9 | 75 | 147 | 103 | 87 |
| **C5** | 9 | 53 | 103 | 103 | 60 |
| **R2** | 6 | 50 | 87 | 60 | 87 |

Number of C-series strategies firing on the same trigger game:

| Number firing | Games |
|---:|---:|
| 0 | 92 |
| 1 | 49 |
| 2 | 47 |
| 3 | 54 |
| 4 | 35 |
| 5 | 4 |
| Total | 281 |

Structure notes:
- C5 is a strict subset of C3 in this sample (C3 and C5 co-occur on all 103
  C5 games).
- R2 co-occurs with C3 on all 87 R2 games (R2 is contained in C3 here).
- C1 is small (17) and overlaps C3/C5 on 9 games each.
- 92 of the 281 production triggers have no C-series fingerprint at all.

### 5.2 Clean DB partial overlap

On the clean DB only C2 is evaluable (51,218 TRUE / 28,002 FALSE / 981
UNAVAILABLE across 80,201 boundary games). C1/C3/C5/R2 are UNAVAILABLE for
all 80,201 boundary games, so the full clean-database overlap matrix cannot
be built without the missing competition references.

---

## 6. Data-quality classification

| Dataset / result | Quality | Reason |
|---|---|---|
| Clean DB C2 frequency | **LOCAL VERIFIED counts** | Read-only scan of 86,328 canonical games; missing reference metrics not approximated. |
| Clean DB C2 classification rate on 164 final totals | **LOCAL, unverified outcomes** | `clean_games.final_total` only; not raw-verified for all; partial. |
| Clean DB strict verified 90 | **LOCAL VERIFIED settlements, in-sample train** | `verified_raw_ok_agree`; all train split. |
| Clean DB C1/C3/C5/R2 frequency | **NOT EVALUABLE** | Missing per-competition league/Q3 references. |
| Historical overlap matrix | **LOCAL, unverified settlements, in-sample** | Resolved 2026-09-21 dataset. |
| Full historical frequency in clean DB date range | **NOT COMPARABLE** | Historical population is production-trigger-gated; clean DB cannot reproduce the trigger gate. |
| Out-of-sample test profitability | **NOT EVALUABLE** | 0 strict-verified settlements in the test split. |
