# BLM — C-Series CLV and Market Movement

**Date:** 30 December 2026
**Mode:** research only, local, read-only.
**Rule:** no production change, no strategy/threshold change, no model
training, no database write or repair, no EC2 access.
**Evidence labels:** `LOCAL VERIFIED` for read-only calculations on the
clean DB and historical resolved dataset. The historical sample is
**in-sample**; final totals are **not independently raw-verified**.

**Scripts:**
- `blm_v4/anticipatory_opportunity/c_series_forensic_reconstruction.py`
- `blm_v4/anticipatory_opportunity/c_series_clv_supplement.py`
**Outputs:**
- `analysis/c_series_clv_market_movement_2026-12-30.json`
- `analysis/c_series_clv_supplement_2026-12-30.json`
- `analysis/c_series_clv_per_game_2026-12-30.csv`

---

## 1. Method and data

For every historical 75% boundary game in the resolved 2026-09-21 dataset
(10,819 games; 281 CLEAN production triggers and 8,328 CLEAN non-trigger
boundary games), the market timeline was rebuilt from
`blm_metrics_clean.db.clean_observations` (read-only):

- **Entry line:** frozen 75% trigger line from the historical dataset.
- **Entry under price:** `under_price` at the exact trigger observation.
- **Last observed live total:** last `VALID` observation strictly after the
  trigger with a non-null `live_total_line`. This is a **closing proxy**;
  the clean DB does not store a separate authoritative closing line.
- **Last observed under price:** last `VALID` observation after the trigger
  with both a line and `under_price`, used as closing-price proxy.
- **Line CLV:** `entry_total - last_observed_live_total`. For an UNDER
  position, a positive value means the line moved DOWN (favourable).
- **Price CLV (probability points):**
  `(1 / closing_under_price - 1 / entry_under_price) * 100`.
  Positive means the market's implied UNDER probability rose, i.e. moved
  toward UNDER. This is a clearly defined odds-probability measure, not a
  profitability claim.
- **Classification:** FAVOURABLE if line CLV > 0; UNFAVOURABLE if < 0;
  NO_MOVEMENT if 0; INSUFFICIENT_MARKET_OBSERVATIONS if no post-trigger
  line is readable.

The outcome label (final total vs entry line) comes from the historical
dataset. It is **not** independently raw-verified for these 281 games; the
current clean layer has `final_total` for 0 of them.

Coverage:
- 10,819 resolved boundary games; all have readable clean observations.
- 8,609 CLEAN boundary games; 281 CLEAN production triggers.
- Entry price readable: 281 / 281 triggers.
- Post-trigger line (closing proxy) readable: 270 / 281 triggers (11 have
  insufficient market observations).

---

## 2. Overall results

### 2.1 Baseline and control

| Population | n games | n with line CLV | Mean line CLV (95% CI) | Median line CLV | Favourable | Unfavourable | No movement | Insufficient |
|---|---:|---:|---|---:|---:|---:|---:|---:|
| All resolved boundary games | 10,819 | 10,796 | -0.53 (-0.64 to -0.43) | 0 | 3,374 (31.3%) | 4,019 | 3,403 | 23 |
| CLEAN boundary games | 8,609 | 8,598 | -0.56 (-0.68 to -0.44) | 0 | 3,040 (35.4%) | 3,589 | 1,969 | 11 |
| CLEAN production triggers (281 baseline) | 281 | 270 | -0.19 (-0.97 to +0.59) | 0 | 81 (30.0%) | 79 | 110 | 11 |
| CLEAN non-trigger boundary (control) | 8,328 | 8,328 | -0.57 (-0.69 to -0.45) | 0 | 2,959 (35.5%) | 3,510 | 1,859 | 0 |

On average, 75% boundary games moved slightly **toward OVER** (negative
line CLV), and only about one third had favourable UNDER line movement.
Production triggers as a group had a **lower** favourable percentage than
non-trigger boundary games (30.0% vs 35.5%), with a near-zero mean line CLV.

### 2.2 By C-series strategy (281 CLEAN triggers)

| Strategy | n | n line CLV | Mean line CLV | Median (Q1-Q3) | Favourable | Unfavourable | No move | Insufficient | Favourable % (95% CI) | Mean line CLV vs non-trigger control (p) | Mean price CLV (prob pp) | Price CLV vs control (p) |
|---|---:|---:|---:|---|---:|---:|---:|---:|---|---|---:|---|
| C1 | 17 | 17 | +2.18 | 0 (0 to 0) | 4 | 3 | 10 | 0 | 23.5% (9.6-47.3) | +2.75 (p=0.066) | +1.29 | -1.59 (p=0.158) |
| C2 | 111 | 100 | +0.76 | 0 (0 to 3) | 37 | 23 | 40 | 11 | 37.0% (28.2-46.8) | +1.33 (p=0.046) | +2.31 | -0.58 (p=0.343) |
| C3 | 147 | 141 | +1.18 | 0 (0 to 4) | 50 | 32 | 59 | 6 | 35.5% (28.0-43.6) | +1.76 (p=0.0008) | +1.82 | -1.07 (p=0.019) |
| C5 | 103 | 97 | +1.77 | 0 (0 to 3) | 32 | 16 | 49 | 6 | 33.0% (24.4-42.8) | +2.34 (p<0.0001) | +3.07 | +0.19 (p=0.726) |
| R2 | 87 | 84 | +1.75 | 0 (0 to 5.25) | 33 | 20 | 31 | 3 | 39.3% (29.5-50.0) | +2.32 (p=0.0012) | +2.12 | -0.76 (p=0.219) |

Notes:
- **Median line CLV is 0 for every strategy.** The positive means are driven
  by a minority of large favourable moves (for example C5 max +17 points,
  C3 max +17) against unfavourable tails (C2 min -18, C3 min -18).
- C3, C5 and R2 have mean line CLV clearly above the non-trigger control,
  and C5/R2 also above the trigger baseline (C5 p=0.004; R2 p=0.018;
  C3 vs baseline p=0.036). These are **in-sample** tests on the same data
  that discovered the rules; no multiple-testing or out-of-sample
  confirmation exists.
- **Favourable percentage is not higher than control** for any strategy
  (all differences non-significant; C1 even lower by 12.0 pp).
- **Price CLV is not better than control** for C2, C3 or R2 (C3 is
  significantly worse, p=0.019); C5 is flat vs control (p=0.726). The
  overall positive price CLV is also present in the non-trigger control
  (+2.88 pp), so it is a general odds-drift effect, not a C-series edge.
- All 81 favourable line moves on the 281 triggers were at least 1 point;
  69 were at least 2 points. Favourable moves are therefore not "0.5-point
  noise" in this sample.

---

## 3. Market movement and final score

Cross-tab on the 281 CLEAN triggers:

| Line movement | Final UNDER | Final OVER | Total |
|---|---:|---:|---:|
| Favourable (line fell) | 72 | 9 | 81 |
| No movement | 65 | 45 | 110 |
| Unfavourable (line rose) | 22 | 57 | 79 |
| Insufficient post-trigger observations | 11 | 0 | 11 |

- 9 games moved favourably (market moved toward UNDER after the trigger) but
  finished **OVER** against the trigger line.
- 22 games moved unfavourably but finished **UNDER**.
- Among games with a favourable move, 72/81 (88.9%) finished UNDER vs
  22/79 (27.8%) among unfavourable moves. This association is strong in
  this in-sample dataset, but it describes the historical outcome label
  and is not a held-out betting result.

By strategy (favourable line move followed by final OVER):
C1 0 of 4; C2 3 of 37; C3 4 of 50; C5 4 of 32; R2 2 of 33.

---

## 4. Timing of movement

For the 281 CLEAN triggers:

- A first favourable line move was observed for **125 / 281** games.
- Median time to first favourable move: **79.7 seconds** (Q1 36.2 s,
  Q3 410.7 s, P90 673.1 s).
- Within 60 s: 51 games; within 5 minutes: 88 games; within 10 minutes:
  108 games.
- Any line change (favourable or unfavourable) occurred for 173 games;
  median time to first change: 95.2 s.
- 270 games had post-trigger line observations. The last observed line
  was a median 998 s (about 16.6 minutes) after the trigger; maximum
  1,200 s (20 minutes). All observed movements occur before the game's
  final observation, i.e. before game end.

---

## 5. Direct answers to the CLV questions

1. **Did C-series triggers consistently precede an UNDER market move?**
   **No — not consistently.** Only 23.5% (C1) to 39.3% (R2) of triggers ended
   with favourable line movement. The majority had no movement or
   unfavourable movement. C3/C5/R2 show a positive **mean** line CLV and
   fewer large unfavourable moves than the non-trigger control, but the
   median is zero and the favourable percentage is not higher than control.

2. **How large was the average subsequent line movement?**
   Mean line CLV on the 281 baseline: **-0.19 points** (slightly toward
   OVER). By strategy: C1 +2.18, C2 +0.76, C3 +1.18, C5 +1.77, R2 +1.75
   points (all means, median 0). Positive means mean the line fell
   (favourable for UNDER).

3. **What percentage of triggers experienced favourable movement?**
   C1 23.5%, C2 37.0%, C3 35.5%, C5 33.0%, R2 39.3%; baseline all triggers
   30.0%; non-trigger control 35.5%.

4. **How long after the trigger did the movement occur?**
   Where a first favourable move was observed (125 games), median 79.7 s;
   51 within 1 minute, 88 within 5 minutes, 108 within 10 minutes.

5. **Did the movement happen before the game ended?**
   Yes. All post-trigger observations in the clean DB occur before the
   game's final observation. The last observed line is at a median of
   ~998 s (max 1,200 s) after the trigger.

6. **Did the market move UNDER but the final score still finish OVER?**
   Yes: **9 of 81** favourable-move trigger games finished OVER.

7. **Did the market move UNDER without producing meaningful CLV?**
   The only "no move" group is the 110 unchanged games plus the 79
   unfavourable games and 11 with insufficient observations. For favourable
   moves, all 81 were >= 1 point and 69 were >= 2 points, so no favourable
   move was a tiny sub-point tick in this sample. Separately, price CLV
   often moved positive without a line move (overall price CLV is positive
   even in the non-trigger control), so price-based CLV alone is not
   evidence of a line edge.

8. **Can we calculate CLV without entry prices?**
   **Line-based CLV: yes**, using the entry line and later total lines
   only. It is available for 270 / 281 triggers. **Price-based CLV: no**,
   it needs entry and closing prices. We have an entry under-price for
   281/281 and a last-observed under-price proxy for 270/281, but no true
   closing odds/time series from the bookmaker.

9. **Which data fields are missing to calculate actual betting
   profitability?**
   - Independently verified final scores for all historical trigger games
     (current clean `final_total` is null for all 281; raw verification not
     done for them).
   - True closing line and closing odds with timestamps (current last
     observed live line/odds is a proxy).
   - Stake, commission and any stake-sizing rules.
   - Entry odds in the original historical source itself (the original
     dataset has no odds column; entry `under_price` was reconstructed from
     clean observations for this analysis).
   - Out-of-sample settled outcomes; the chronological test split has 0
     strict-verified settlements.

**Bottom line:** the historical C-series triggers do not show consistent
market follow-through. C3/C5/R2 have a small in-sample positive line-CLV
tilt (mean positive, median zero, not a higher hit percentage than
control), but price CLV is not better than control and there is no verified
out-of-sample profitability evidence.
