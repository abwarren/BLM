# BLM — C-Series vs False-Positive Analysis Reconciliation

**Date:** 2026-12-30
**Mode:** research only, local, read-only.
**Rule:** no production change, no strategy change, no model training, no
database write or repair, no EC2 access.
**Evidence labels:** `LOCAL VERIFIED` for read-only calculations on local
files and the clean DB. All filter results are `EXPLORATORY` (in-sample).

**Script (reproducible):**
`blm_v4/anticipatory_opportunity/c_series_fp_reconciliation.py`
**Machine-readable output:**
`analysis/c_series_fp_reconciliation_2026-12-30.json`

---

## 0. Short answer

The new false-positive analysis does **not** show an improvement to the
existing C-series strategies.

It measures a **different and much smaller population**:

- Historical C-series results: **281** production 75% UNDER-alert trigger
  games from **2026-09-05 to 2026-09-21**, with outcomes as **UNDER
  classification** (final total against the frozen trigger line), **no entry
  odds**, and **no independent raw verification**. These are **in-sample**
  discovery results.
- New false-positive dataset: **89** strict raw-verified settlement games
  from **2026-10-03 to 2026-11-21**, with outcomes as **settled UNDER bets**
  at an entry line/price taken at the first VALID observation with
  `progress >= 70%` (only **7 of 89** entered at `progress >= 75%`).
  All 89 are in the train split. The test split has **0** verified
  settlements.

The two game sets have **0 common game identifiers**.

On the 89 strict verified games, only **C2** can be evaluated with the same
definition (`recent_pace_3m - actual_pts_per_min <= -0.5`):

| C2 evaluation on 89 strict verified games | n | W/L | Win rate (95% CI) | ROI (95% CI) |
|---|---|---|---|---|
| C2 at the 75% trigger, settled at the 75% trigger line/price | 45 | 24 / 21 | 53.3% (39.1–67.1%) | **+2.71%** (−25.7 to +31.2%) |
| C2 at the FP 70% entry point, settled at the FP entry line/price | 43 | 23 / 20 | 53.5% (38.9–67.5%) | **+1.37%** (−27.3 to +30.1%) |
| All 89 strict verified at 75% trigger line/price (baseline) | 89 | 51 / 38 | 57.3% (46.9–67.1%) | **+8.33%** (−11.3 to +27.9%) |
| All 89 as reported by the FP analysis (70% entry) | 89 | 49 / 40 | 55.1% (44.7–65.0%) | **+3.63%** (−16.0 to +23.2%) |

C1, C3, C5 and R2 cannot be evaluated on the 89 verified games: the clean
database has no point-in-time per-competition league pace reference and no
per-competition Q3 reference. The intersection of each historical C-series
population with the 89 verified games is **empty (0 games)**. The
chronological test split has **0** verified settlements, so out-of-sample
profitability is **NOT EVALUABLE**.

No filter is recommended or promoted.

---

## 1. Reconstructed original C-series results

### 1.1 Exact definitions (unchanged)

Source: `blm_v4/live_analytics/under_fingerprints.py` and
`blm_v4/live_analytics/fingerprint_c5.py`.

| Key | Frozen condition |
|---|---|
| C1 | `1.10 <= required_pts_per_min / league_average_pace < 1.20` |
| C2 | `recent_pace_3m - actual_pts_per_min <= -0.5` |
| C3 | `required/league_average_pace > 1.04 AND q3_ppm/q3_league_avg < 1.00` |
| C5 | `required/league_average_pace > 1.10 AND q3_ppm/q3_league_avg < 1.00` |
| R2 | `q3_ppm/q3_league_avg < 0.90` |

These are **labels on the production 75% UNDER alert**. They are not
standalone alert rules.

### 1.2 Exact source of the historical numbers

The quoted historical numbers come from:

1. `analysis/under_over_feature_dataset_2026-09-21.csv` — one row per
   game's 75% boundary (10,796 rows, 507 triggers, 270 CLEAN triggers).
2. `shadow_fingerprints_75.jsonl` — forward record (10,818 unique lines).
3. `analysis/oos_weekly_history.jsonl` and
   `analysis_oos_weekly_rolling_2026-09-21.md` — the resolved view used
   for the quoted totals.

Resolved view: 10,819 unique records, 521 triggers, **281 CLEAN settled
triggers** (281 unique games, no duplicate game ids). The 281 = 270 CSV
CLEAN triggers + 11 JSONL-only records (all 11 are UNDER). The earlier
discovery report (270 CSV CLEAN triggers) gave C2=99, C3=122, C5=97; the
weekly rolling history (281 resolved) gave the quoted C2=111, C3=147,
C5=103, R2=87. This report uses the **281 resolved** population, because
that is the source of the numbers quoted in the C-series inventory and
code docstrings.

### 1.3 Reconstructed population and per-strategy results

Population definition:

- First 75% boundary per game, production alert trigger condition
  (`actual < league_average_pace` AND
  `required > league_average_pace * 1.04`, strict).
- CLEAN means the trigger line is fresh (`market_status LIVE`, age <= 300 s).
- Outcome = `final_total` against the frozen trigger line: UNDER if final
  total is lower, OVER if higher.
- Settled set: 281 CLEAN trigger games, all in
  `2026-09-05T08:21:54Z .. 2026-09-21T20:23:56Z`.
- Provider mix: 236 BETUAL_NBA (84.0%), 45 CYBER_2K26 (16.0%).
- League mix: EuroLeague 121, TBSL 86, CYBER 45, NBA 12, KBL 10, CBA 7.
- All rows are unique games. There are no duplicate game identifiers.
- The historical dataset has **no entry odds column** and **no stake**.

| Strategy | Exact denominator (games) | n | UNDER (W) | OVER (L) | UNDER rate (95% CI) | Coverage of 281 | Outcome type | Verified? | Sample |
|---|---|---|---|---|---|---|---|---|---|
| Trigger baseline | 281 | 281 | 170 | 111 | 60.50% (54.7–66.0%) | 100% | UNDER classification | No | in-sample |
| C1 | 281 | 17 | 15 | 2 | 88.24% (65.7–96.7%) | 6.0% | UNDER classification | No | in-sample |
| C2 | 281 | 111 | 83 | 28 | 74.77% (66.0–81.9%) | 39.5% | UNDER classification | No | in-sample |
| C3 | 281 | 147 | 107 | 40 | 72.79% (65.1–79.3%) | 52.3% | UNDER classification | No | in-sample |
| C5 | 281 | 103 | 79 | 24 | 76.70% (67.7–83.8%) | 36.7% | UNDER classification | No | in-sample |
| R2 | 281 | 87 | 68 | 19 | 78.16% (68.4–85.5%) | 31.0% | UNDER classification | No | in-sample |

Important points:

- These results are **UNDER classification rates**, not settled-bet win
  rates. There are no entry odds and no stake, so ROI is **not computable**
  from this source.
- Settlements came from the clean-DB final total in the 2026-09-21
  dataset. They were **not independently raw-verified**.
- The dataset was used to discover and freeze the rules. The 2026-09-21
  discovery report's own holdout test did not meet its pre-stated bar.
  Therefore these are **in-sample** observations, not out-of-sample
  validation.
- Provider mix for each strategy is skewed to BETUAL_NBA: C1 14/17,
  C2 92/111, C3 115/147, C5 101/103, R2 67/87.

---

## 2. Dataset reconciliation

### 2.1 Head-to-head

| Property | Historical C-series population (2026-09-21) | New false-positive dataset (2026-12-30) |
|---|---|---|
| Game count | 281 (clean triggers); 10,819 boundary records | 89 |
| Unique game ids | 281 | 89 |
| Duplicate game ids | 0 | 0 |
| Dates (trigger/entry) | 2026-09-05 .. 2026-09-21 | 2026-10-03 .. 2026-11-21 |
| Providers | BETUAL_NBA 236, CYBER_2K26 45 | CYBER_2K26 86, BETUAL_NBA 3 |
| Outcome type | UNDER classification | settled UNDER bet |
| Entry odds | none stored | `under_price` for 89/89 |
| Outcome wins/losses | 170 under / 111 over | 49 wins / 40 losses |
| Missing outcome | 0 | 0 |
| Settlement source | clean-DB final total | raw `game_results` strict verified |
| Missing final total in current clean layer | 281 / 281 | 0 / 89 |
| Split | in-sample (discovery) | all 89 train; 0 val; 0 test |
| Sample size limit | 281 clean triggers / 521 all triggers | 89 strict verified with entry |

### 2.2 Membership comparison

| Comparison | Count |
|---|---|
| Games common to both populations (FP 89 vs historical 281) | **0** |
| Games common to FP 89 vs all historical boundary games (10,819) | **0** |
| Games common to FP 89 vs historical CSV boundary games (10,796) | **0** |
| FP 89 games absent from the historical dataset | **89** |
| Historical clean-trigger games absent from FP 89 | **281** |

Per-strategy membership:

| Strategy | Historical n | Common with FP 89 | Historical games absent from FP 89 | FP 89 games absent from strategy |
|---|---|---|---|---|
| C1 | 17 | 0 | 17 | 89 |
| C2 | 111 | 0 | 111 | 89 |
| C3 | 147 | 0 | 147 | 89 |
| C5 | 103 | 0 | 103 | 89 |
| R2 | 87 | 0 | 87 | 89 |

### 2.3 Missing data

- All 281 historical trigger games are present in current `clean_games`,
  but **0 of 281** have `final_total`. The current clean layer has
  `final_total` for only **164 of 90,205** games, all dated
  `2026-10-03T06:31:34Z .. 2026-12-24T11:28:25Z`. This is why the historical
  games cannot enter the verified settlement population.
- All 89 FP games have a final total, an outcome, an entry line and an
  `under_price`. There is no missing entry price in the FP dataset.
- Of the 90 strict verified games, 1 has no entry price and is excluded
  from the 89-row analysis dataset.
- Of the 156 clean-settled pre-cutoff games, verification is: 90
  `verified_raw_ok_agree`, 43 `no_raw_row_readable`, 10
  `raw_agree_but_status_not_ok`, 9 `raw_total_null`, 4
  `score_disagreement`.
- Historical analysis has **no odds column at all**. It used a fixed
  breakeven reference of 54.05% (odds 1.85) for context, but it never
  calculated ROI.

---

## 3. Apples-to-apples comparison

Four populations are required:

- **A.** Complete original historical population.
- **B.** 89-game strict verified settlement population.
- **C.** Intersection of strategy and verified settlement population.
- **D.** Independently verified chronological test population.

To keep outcomes identical in **B**, the strategy condition is evaluated at
the first production-style 75% VALID observation, and the UNDER bet is
settled at that observation's line and `under_price`, using the strict
raw-verified final total. Flat 1-unit stake. One game counts once.

| Strategy | A. Historical population | B. 89 strict verified (at 75%) | C. Intersection | D. Verified test split |
|---|---|---|---|---|
| C1 | n=17, 15W/2L, 88.24% (65.7–96.7%), ROI n/a | **NOT EVALUABLE**: no per-competition league pace reference | **0 games** | **0 verified** |
| C2 | n=111, 83W/28L, 74.77% (66.0–81.9%), ROI n/a | **n=45, 24W/21L, 53.3% (39.1–67.1%), ROI +2.71% (−25.7 to +31.2%)** | **0 games** | **0 verified** |
| C3 | n=147, 107W/40L, 72.79% (65.1–79.3%), ROI n/a | **NOT EVALUABLE**: no league pace or per-competition Q3 reference | **0 games** | **0 verified** |
| C5 | n=103, 79W/24L, 76.70% (67.7–83.8%), ROI n/a | **NOT EVALUABLE**: no league pace or per-competition Q3 reference | **0 games** | **0 verified** |
| R2 | n=87, 68W/19L, 78.16% (68.4–85.5%), ROI n/a | **NOT EVALUABLE**: no per-competition Q3 reference | **0 games** | **0 verified** |

Reference rows for population B (all 89 verified games):

| Evaluation | n | W/L | Win rate (95% CI) | ROI (95% CI) |
|---|---|---|---|---|
| All 89, settled at 75% trigger line/price | 89 | 51 / 38 | 57.3% (46.9–67.1%) | +8.33% (−11.3 to +27.9%) |
| All 89, FP 70% entry line/price (the FP headline) | 89 | 49 / 40 | 55.1% (44.7–65.0%) | +3.63% (−16.0 to +23.2%) |
| C2 condition at 75% trigger, FP 70% entry outcome | 45 | 27 / 18 | 60.0% (45.5–73.0%) | +14.47% (−13.2 to +42.2%) |
| C2 condition at FP 70% entry, FP entry outcome | 43 | 23 / 20 | 53.5% (38.9–67.5%) | +1.37% (−27.3 to +30.1%) |

Notes:

- The FP entry line differs from the 75% trigger line in **75 of 89**
  games. The win/loss result differs in **10 of 89** games (79 agree,
  10 differ).
- C2 evaluation at 75% uses 45 games (24W/21L, +2.71%). C2 at the FP 70%
  entry uses 43 games (23W/20L, +1.37%). The third reference row uses the
  C2 condition at 75% but the FP 70% entry outcome (45 games, 27W/18L,
  +14.47%). The spread between +1.37%, +2.71% and +14.47% shows how much
  the entry timing and population choice change the result.
- In all cases the ROI confidence interval crosses zero. None is a
  demonstrated edge.
- **D** is not evaluable: the test split has 7 clean-settled games and
  0 strict-verified settlements.

### 3.1 Exact sample membership for C2 on population B

C2 at the 75% trigger on the 89 strict verified games: n=45
(42 CYBER_2K26, 3 BETUAL_NBA). Game ids:

```
31104511 31113330 31115146 31122354 31123052 31134322 31135632 31136338#i1
31136395 31145994 31157359 31157377 31169258 31189867 31200597#i1 31200602
31213592 31223989 31332705 31345713 31366970 31367020 31378345 31400836
31400842 31400844 31421929 31421931 31444738#i4 31456296 31456358
31456419#i1 31465222 31489360 31507039 31521485 31530478 31530485#i1
31553880 31560620 31584210 31595613 31595684 31620468#i1 31632437
```

Full membership lists for all historical strategies and for C2 are in
`analysis/c_series_fp_reconciliation_2026-12-30.json`
(`membership_game_ids`).

---

## 4. False-positive filters compared with the C-series baseline

The only C-series strategy that can be evaluated on the same fields and
outcomes as the FP filters is **C2**. The baseline below is C2 evaluated at
the FP 70% entry point on the 89 strict verified games:

- **C2 baseline:** n=43, 23W/20L, win rate 53.5%, ROI **+1.37%**
  (95% CI −27.3 to +30.1%), profit +0.59 units. Coverage = 43/89 = 48.3%
  of the FP dataset; 100% of the C2 baseline.

All filters below are applied to the C2 subset. The outcome is the FP
settled outcome (flat 1 unit). "Winners retained" is out of 23 C2 winners;
"losers rejected" is out of 20 C2 losers; "profit discarded" is the sum of
`profit_units` of the rejected C2 winners.

| Filter (at FP entry) | n | W/L | Win rate | ROI (95% CI) | Coverage of C2 | Winners retained | Losers rejected | Profit discarded |
|---|---|---|---|---|---|---|---|---|
| C2 baseline | 43 | 23 / 20 | 53.5% | +1.37% (−27.3 to +30.1%) | 100% | 23/23 | 0/20 | 0.00 |
| `pace_acceleration <= -3.0` | 7 | 5 / 2 | 71.4% | +39.86% (−31.0 to +110.8%) | 16.3% | 5/23 | 18/20 | 15.80 |
| `under_price >= 2.0` | 11 | 7 / 4 | 63.6% | +28.55% (−31.7 to +88.8%) | 25.6% | 7/23 | 16/20 | 13.45 |
| `recent_pace_3m <= 3.0` | 22 | 14 / 8 | 63.6% | +21.36% (−18.0 to +60.7%) | 51.2% | 14/23 | 12/20 | 7.89 |
| `recent_pace_3m <= 2.0` | 11 | 7 / 4 | 63.6% | +22.36% (−35.2 to +79.9%) | 25.6% | 7/23 | 16/20 | 14.13 |
| `pace_acceleration >= 1.0` | 11 | 7 / 4 | 63.6% | +19.27% (−36.8 to +75.3%) | 25.6% | 7/23 | 16/20 | 14.47 |
| `required_to_actual_ratio <= 1.0` | 14 | 8 / 6 | 57.1% | +8.14% (−43.0 to +59.2%) | 32.6% | 8/23 | 14/20 | 13.45 |
| `z_score >= 0.0` | 16 | 8 / 8 | 50.0% | **−5.56%** (−53.5 to +42.4%) | 37.2% | 8/23 | 12/20 | 13.48 |
| `entry_progress >= 75` | 5 | 2 / 3 | 40.0% | **−21.60%** (−115.8 to +72.6%) | 11.6% | 2/23 | 17/20 | 18.67 |
| `pace_difference <= 0.0` | 29 | 15 / 14 | 51.7% | **−1.90%** (−37.1 to +33.3%) | 67.4% | 15/23 | 6/20 | 7.14 |
| `price_discrepancy >= 0.0` | 0 | 0 / 0 | n/a | n/a | 0.0% | 0/23 | 20/20 | 20.59 |

Interactions from the FP report, applied to the C2 subset:

| Interaction | n | W/L | Win rate | ROI (95% CI) | Winners retained | Losers rejected | Profit discarded |
|---|---|---|---|---|---|---|---|
| `under_price >= 2.0 AND recent_pace_3m <= 3.0` | 6 | 5 / 1 | 83.3% | +68.33% (+2.3 to +134.3%) | 5/23 | 19/20 | 15.49 |
| `pace_acceleration >= 1.0 AND z_score >= 0.0` | 3 | 3 / 0 | 100% | +80.0% (+70.2 to +89.8%) | 3/23 | 20/20 | 18.19 |
| `z_score >= 0.0 AND under_price >= 2.0` | 5 | 3 / 2 | 60.0% | +21.20% (−75.8 to +118.2%) | 3/23 | 18/20 | 17.53 |
| `pace_acceleration >= 1.0 AND pace_difference <= 0` | 7 | 5 / 2 | 71.4% | +32.43% (−34.9 to +99.8%) | 5/23 | 18/20 | 16.32 |
| `z_score >= 0.0 AND pace_difference <= 0` | 15 | 8 / 7 | 53.3% | +0.73% (−48.8 to +50.3%) | 8/23 | 13/20 | 13.48 |

Findings:

1. **Higher headline ROI comes with heavy coverage loss and discarded
   profit.** The best-looking filters keep 5–14 of 23 C2 winners and throw
   away 7.9–18.7 units of profit. Coverage falls to 12–51%.
2. **Not every FP filter helps C2.** In the C2 subset, `z_score >= 0.0`
   lowers ROI from +1.37% to −5.56%; `entry_progress >= 75` lowers it to
   −21.60%; `pace_difference <= 0.0` lowers it to −1.90%. A filter that
   looks good on the full 89 games can fail inside the C-series population.
   This is evidence against a generic filter claim.
3. **Tiny-sample interactions are not evidence.** The two nominally
   significant intervals use n=6 and n=3. These come from a scan of many
   filters (89 in the FP threshold scan alone). They are in-sample and
   not corrected for multiple testing. There is no out-of-sample data to
   confirm them.
4. **No filter is recommended for promotion.**

Threshold scan summary: 89 filters (same metric/threshold grid as the
previous FP report). In the C2 subset, 72 filters retain at least 10 games;
37 have a higher in-sample ROI than the +1.37% baseline. Most of those
only remove one or two losers (for example, n=42, 23W/19L, +3.79%; profit
discarded 0.00). None survives multiple-testing correction or has
out-of-sample verification.

---

## 5. Why the 89 verified settlements differ from the historical populations

The causes, ranked by effect:

1. **Settlement availability in the clean layer.** The current clean
   database has `final_total` for only **164 of 90,205 games**, all dated
   **2026-10-03 .. 2026-12-24**. All 281 historical trigger games are
   present in `clean_games`, but **0 of 281** have `final_total`. The
   historical dataset therefore cannot join the strict verified settlement
   population.
2. **Date coverage.** Historical C-series population:
   2026-09-05 .. 2026-09-21. FP 89: 2026-10-03 .. 2026-11-21. The date
   ranges do not overlap, so game-id overlap is 0.
3. **Provider selection.** Historical clean triggers: 45 CYBER_2K26
   (16.0%) and 236 BETUAL_NBA (84.0%). FP 89: 86 CYBER_2K26 (96.6%) and
   3 BETUAL_NBA (3.4%). The FP population is almost all CYBER. The
   historical population is mostly BETUAL_NBA. Provider composition
   changed in the opposite direction.
4. **Entry-time / strategy eligibility.** The FP dataset enters at the
   first VALID observation with `progress >= 70%` (minimum 70.0%,
   maximum 85.7%). Only **7 of 89** enter at `progress >= 75%`; 82 of 89
   enter before 75%. The historical C-series population is the production
   75% alert trigger. The entry line differs from the 75% trigger line in
   **75 of 89** games.
5. **Raw verification funnel.** The 156 clean-settled pre-cutoff games
   yield only 90 strict raw-verified games. One more has no entry price.
   All 90 are in the train split. The test split has 0 verified
   settlements. So the verified sample is limited by the raw-link quality,
   not only by strategy eligibility.
6. **Different outcome definitions.** Historical results are UNDER
   classification rates (final total vs frozen 75% trigger line, no
   odds, no stake). FP results are settled UNDER bets (entry line and
   `under_price`, flat 1 unit, ROI). The two win conditions agree on
   79 of 89 FP games when the same games are viewed at the 75% trigger
   line; 10 differ. A classification rate must not be compared with a
   settled-bet win rate.
7. **Missing entry odds in the historical source.** The historical
   dataset has no odds column. It cannot produce ROI, CLV or stake-aware
   results.

---

## 6. Data-quality classification

| Dataset / evaluation | Data quality | Reason |
|---|---|---|
| Historical C-series (281 games, 2026-09-21) | **LOCAL — UNVERIFIED settlements, in-sample** | clean-DB final total; not raw-verified; no entry odds; used for discovery |
| FP 89 (2026-12-30) | **LOCAL VERIFIED settlements, in-sample** | strict raw-verified (`raw_status=OK`, totals agree); all 89 train split |
| C2 on 89 at 75% trigger | **LOCAL VERIFIED settlements, exploratory in-sample** | same 89 strict-verified finals; n=45; ROI CI crosses zero |
| C1 / C3 / C5 / R2 on 89 | **NOT EVALUABLE** | clean layer lacks per-competition league pace and Q3 references |
| Historical ∩ verified (C) | **EMPTY (0 games)** | no common game identifiers |
| Chronological test split (D) | **NOT EVALUABLE** | 0 strict-verified settlements in the test split |

---

## 7. Final question

> Does the new false-positive analysis actually improve the existing
> C-series strategies, or is it simply measuring a different and smaller
> population?

**It is measuring a different and smaller population. It does not show an
improvement to the existing C-series strategies.**

Reproducible evidence:

1. **Different population.** 0 of 89 FP games appear in the 281 historical
   clean-trigger games (and 0 in the 10,819 historical boundary records).
   Date ranges do not overlap (Sep 5–21 vs Oct 3–Nov 21). Provider mix is
   reversed (historical 84.0% BETUAL_NBA vs FP 96.6% CYBER_2K26).
2. **Different entry point and outcome definition.** 82 of 89 FP games
   enter before 75% progress; the historical C-series is defined on the
   75% production trigger. Historical numbers are UNDER classification
   rates with no odds; FP numbers are settled-bet ROI at entry odds.
   10 of 89 outcomes differ between the FP entry line and the 75% trigger
   line.
3. **Smaller verified sample.** 89 strict-verified games, all train split.
   Test split verified settlements = 0. Out-of-sample profitability is
   not evaluable.
4. **C2 on the verified population does not show a robust edge.** C2 gives
   n=45, 53.3% win rate, ROI +2.71% (95% CI −25.7 to +31.2%) when
   evaluated at 75% with the 75% line/price. At the FP 70% entry it gives
   n=43, 53.5%, ROI +1.37% (95% CI −27.3 to +30.1%). Both intervals cross
   zero and both are in-sample.
5. **The new filters do not reliably improve the C-series baseline.**
   They either keep only 12–51% of C2 opportunities while discarding
   7.9–18.7 units of profit, or they reduce ROI (z_score >= 0.0 gives
   −5.56%; entry_progress >= 75 gives −21.60% inside C2). No filter is
   promoted. C1, C3, C5 and R2 cannot be evaluated on 89 verified games
   at all.

Consequently, the lower win rate in the new analysis (55.1% settled-bet
win rate on 89 games vs 74.77% for C2 in the historical source) is
explained by population, timing, provider, outcome-definition and
verification differences. It is not evidence that the new analysis
improved the old strategy.

---

## 8. Reproduction

```
python3 blm_v4/anticipatory_opportunity/c_series_fp_reconciliation.py
```

The script:

- opens `blm_metrics_clean.db` read-only (`mode=ro&immutable=1`,
  `PRAGMA query_only=ON`);
- reads the historical CSV/JSONL, the FP dataset and the settlement JSON;
- writes only `analysis/c_series_fp_reconciliation_2026-12-30.json`.

No production code, database, threshold, model or service was changed.
