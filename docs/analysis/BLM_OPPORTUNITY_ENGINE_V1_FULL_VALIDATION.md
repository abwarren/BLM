# BLM Opportunity Engine V1 — Full Chronological Validation

**Date:** 2026-12-29
**Scope:** LOCAL ONLY. EC2 is unavailable and was not contacted.
**Mode:** read-only on production/clean databases; new research-only
validation code; predictions appended to the separate research ledger. No
production DB write, no raw recovery, no model promotion, no deployment.

**Evidence labels**
- **LOCAL VERIFIED** — measured or tested directly on this host this session.
- **REMOTE VERIFIED** — none in this report.
- **UNVERIFIED** — not tested or not readable.
- **INFERRED** — reasoned from measured or documented evidence, not proved.

---

## 1. Verdict

**The apparent CYBER_2K26 signal does NOT survive full chronological game-level
validation.**

- On the untouched test split (2026-12-12T04:48Z .. 2026-12-18T09:42:39Z), a
  fresh model trained on the train split only reaches **peak-event AUC 0.583**
  (game-level, 95% CI 0.478–0.684) and **min-event AUC 0.485** (95% CI
  0.382–0.589). Both intervals include 0.50 (no discrimination).
- The existing OE V1 artefacts score **AUC 0.548 / 0.541** on the same 140
  test games. Those artefacts are also contaminated: their 50-game training
  sample included 3 test-split games.
- Earlier row-level metrics (AUC ~0.70, top-1% precision 0.95) were inflated
  by treating many correlated checkpoints from the same game as independent
  rows. At one pre-declared checkpoint per game, the signal disappears.
- **Profitability / ROI cannot be measured on the untouched test split.**
  There are **0** CYBER test games with a final total, and the 7 BETUAL test
  games with a final total have no readable raw `game_results` row. Market
  prices exist, but without settled outcomes no ROI is computable.

**Gate status:** Gate 1 NO-GO; Gate 2 CONDITIONAL GO (filtered research only);
Gate 3 NO-GO; Gate 4 NO-GO. The 90% profitable-decision target remains
**unvalidated**.

---

## 2. Strict prediction-time information boundary

- Window: 2026-09-25T00:00Z .. pre-cutoff 2026-12-18T09:42:39Z.
- Chronological splits (unchanged): train `< 2026-12-03T19:12Z`;
  val `2026-12-03T19:12Z .. 2026-12-12T04:48Z`; test
  `2026-12-12T04:48Z .. 2026-12-18T09:42:39Z`.
- All rows pass the fail-closed eligibility gate (`eligibility.py`): LIVE
  market status, line > 0, age ≤ 300 s, VALID observation, non-terminal,
  predictive-eligible, clock/progress, score consistency, pre-cutoff, plus
  sequence checks.
- Features use only rows at or before the checkpoint (`features_at`,
  verified by test). Labels use only rows after the checkpoint
  (`build_labels`, verified by test). No settlement field is a feature.
- **Game-level decision rule (pre-declared, no test tuning):** one prediction
  per game at the first eligible row with progress ≥ 70% that still has at
  least 3 future eligible rows. 140 of 156 CYBER test games qualify (155 have
  ≥ 20 eligible rows; 15 have no eligible checkpoint ≥ 70% with enough future
  rows).
- Pre-declared probability thresholds: 0.50, 0.70, 0.80, 0.90. No threshold
  was selected or tuned on test.

---

## 3. Existing artefact contamination (LOCAL VERIFIED)

`sample_game_ids(limit=50)` (used by the earlier OE V1 training run) returns
50 games spread across the full clean database:

- 29 train split, 5 val split, **3 test split**, 13 outside the research window.
- Date range 2026-09-07 .. 2026-12-23; the 3 test-split games are
  `31896171`, `31913125#i1`, `31935091`.

Therefore the existing artifacts' test metrics are diagnostic only. The
primary result below comes from a fresh model trained only on the train split.

---

## 4. Fresh strict model — training and calibration

Module: `blm_v4/anticipatory_opportunity/full_validation.py` (run with the
project venv).

| Step | Data |
|---|---|
| Train split | every 8th CYBER train game, capped at 250 scanned: 237 scanned, 227 with ≥ 20 eligible rows, 70,893 eligible rows, 70,212 checkpoint examples |
| Val split | all 166 CYBER val games: 158 qualifying, 62,154 eligible rows, 61,680 examples |
| Test split | all 156 CYBER test games: 155 qualifying, 82,255 eligible rows, 140 game-level examples |

- Same LightGBM binary classifier settings as `train.py` (300 rounds max,
  early stopping 30 on val AUC) for peak-event and min-event.
- Isotonic calibrator fitted on validation predictions.
- No model file was saved or promoted. Test game-level predictions (140 rows)
  were appended to the research ledger as experiment
  `oe_strict_validation_cyber_20261229`.

---

## 5. Game-level results (untouched CYBER test split, 140 games)

Base event rates: peak 0.7429, min 0.7357.

| Model | Target | AUC raw | AUC calibrated | Brier raw | Brier calibrated |
|---|---|---:|---:|---:|---:|
| Fresh strict (train-only) | Peak event | 0.583 | 0.583 | 0.1940 | 0.1937 |
| Fresh strict (train-only) | Min event | 0.489 | 0.485 | 0.2282 | 0.2108 |
| Existing artefacts (contaminated) | Peak event | 0.588 | 0.548 | 0.1935 | 0.1993 |
| Existing artefacts (contaminated) | Min event | 0.544 | 0.541 | 0.1967 | 0.2093 |

Selection at pre-declared thresholds — fresh strict model:

| Target | Threshold | Selected | Coverage | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| Peak event | 0.50 | 134 | 95.7% | 0.754 | 0.971 |
| Peak event | 0.70 | 105 | 75.0% | 0.752 | 0.760 |
| Peak event | 0.80 | 37 | 26.4% | 0.838 | 0.298 |
| Peak event | 0.90 | 1 | 0.7% | 1.000 | 0.010 |
| Min event | 0.50 | 137 | 97.9% | 0.730 | 0.971 |
| Min event | 0.70 | 125 | 89.3% | 0.736 | 0.893 |
| Min event | 0.80 | 101 | 72.1% | 0.713 | 0.699 |
| Min event | 0.90 | 2 | 1.4% | 0.500 | 0.010 |

Game-level bootstrap (2,000 resamples):

| Target | AUC 95% CI | Brier 95% CI | Precision@0.80 95% CI |
|---|---|---|---|
| Peak event | 0.478 – 0.684 | 0.159 – 0.232 | 0.703 – 0.944 |
| Min event | 0.382 – 0.589 | 0.166 – 0.255 | 0.623 – 0.798 |

**Reading:** neither classifier is distinguishable from chance at game level.
Peak-event selection at 0.80 has 83.8% precision but covers only 26.4% of games
and captures 29.8% of peak events; the interval includes much lower values.
Min event has no useful ranking. The earlier high row-level metrics do not
survive independent-game evaluation.

---

## 6. Market prices and actual settlement outcomes (LOCAL VERIFIED)

| Check | Result |
|---|---|
| CYBER test games | 156 total; **0** with `final_total` |
| BETUAL test games | 5,707 total; 7 with `final_total` (`31889550`, `31894935`, `31909743`, `31910578`, `31914445`, `31917840`, `31928572`) |
| Raw `game_results` for those 7 BETUAL games | no readable row |
| Odds on CYBER test rows | present: sample of 5 test games had 99%+ of rows with both `over_price` and `under_price` |
| Strict trustworthy settlement (S5) across the window | 90 games (87 CYBER, 3 BETUAL), all before the test split |

- The untouched test split has no CYBER settlement outcomes. All 143 CYBER
  clean `FINAL` games fall in the train split.
- The 7 BETUAL test finals fail the raw link; they cannot support settlement
  either.
- **Profitability and ROI cannot be computed on an untouched chronological
  holdout with current data.** Calculating ROI on the train-split settlement
  games would leak outcomes into validation and is not a valid test.
- No win rate, ROI, CLV or drawdown is reported. No market price or outcome
  was fabricated.

---

## 7. Tests (LOCAL VERIFIED)

```
python3 -m pytest -q -p no:cacheprovider tests/anticipatory_opportunity/
```
**54 passed**, 0 failed (48 earlier + 6 new full-validation helper tests).

New tests cover: checkpoint selection at target progress, future-row
requirement, no-future-features boundary, threshold coverage/precision/recall,
bootstrap CI shape, and single-class AUC handling. No existing test was
changed.

---

## 8. Conclusion and next actions

1. **Do not expand OE V1 model complexity on the current data.** The apparent
   CYBER signal is not present at game level on the untouched test split.
2. **Profitability remains unvalidated** and cannot be tested until settled
   outcomes (and verified raw links) exist for held-out games. Recovery still
   needs ≥ 80 GB free; currently ~14 GB.
3. Keep reporting prediction quality, opportunity quality and profitability
   separately. The 90% profitable-decision target is unvalidated.
4. If the research continues: rebuild labels/features for game-level targets,
   obtain more settled outcomes, and fix the BETUAL market-capture regression
   before retraining.
5. Resolve the 11 failing targeted tests in a separate change (do not weaken
   them).

**Files changed this session**
- `docs/analysis/BLM_OPPORTUNITY_ENGINE_V1_FULL_VALIDATION.md` (new)
- `blm_v4/anticipatory_opportunity/full_validation.py` (new)
- `tests/anticipatory_opportunity/test_full_validation.py` (new)
- `blm_v4/anticipatory_opportunity/README.md`, `STATUS.md`
