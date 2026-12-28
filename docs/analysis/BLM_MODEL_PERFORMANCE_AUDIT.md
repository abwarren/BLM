# BLM Model Performance Audit

**Audit date:** 2026-12-29
**Status:** COMPLETE for recorded artefacts; full-population retest NOT RUN
**Rule:** prediction accuracy is never presented as betting profitability.

## 1. Metric requirement table

| Model / version | Sample | MAE | RMSE | Bias | Accuracy | Precision | Recall | F1 | ROI | CLV | Source |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Peak/RunMin v1 `peak_done` | 1,689 test games / 13,939 rows | n/a | n/a | n/a | 0.7635 | n/a | n/a | n/a | not evaluated | not evaluated | `PEAK_RUNMIN_RESEARCH_2026-12-18.md` |
| Peak/RunMin v1 `runmin_done` | same | n/a | n/a | n/a | 0.7550 | n/a | n/a | n/a | not evaluated | not evaluated | same |
| Peak/RunMin v1 `peak_band` | same | n/a | n/a | n/a | 0.1726 (within-1 0.5050) | n/a | n/a | n/a | not evaluated | not evaluated | same |
| Peak/RunMin v1 `runmin_band` | same | n/a | n/a | n/a | 0.1827 (within-1 0.4985) | n/a | n/a | n/a | not evaluated | not evaluated | same |
| Peak/RunMin v2 future delta | 3,774 games / 28,176 rows; 567 test games | 4.048 (peak) / 3.865 (min) | 5.194 / 5.062 | not reported | n/a | n/a | n/a | n/a | not evaluated | not evaluated | `PEAK_RUNMIN_RESEARCH_V2_2026-12-18.md` |
| Peak/RunMin v2 value bands | 4,637 test rows | n/a | n/a | n/a | 0.5387 / 0.5197 (within-1 0.9336 / 0.9271) | n/a | n/a | n/a | not evaluated | not evaluated | same |
| Peak/RunMin v2 entry research | 4,637 eligible; settlement n=182 OVER / 179 UNDER | n/a | n/a | n/a | win rate 0.467 / 0.525 | n/a | n/a | n/a | **NOT DEMONSTRATED** (below break-even) | not reported | same |
| Peak Value live models (2026-12-24 eval) | 744 games; 113 test games; 900 rows | peak val 6.881 (base 8.598); min val 6.521 (base 8.468) | 9.3 / 8.527 | not reported | timing band acc 0.1156 / 0.1078 (majority 0.1367 / 0.1889) | n/a | n/a | n/a | not evaluated | not evaluated | `PEAK_VALUE_ACCURACY_EVAL_2026-12-24.md` |
| Peak Value retrained probe (2026-12-24) | 743 games; 112 test games; 871 rows | peak val 5.014 (base 7.45); min val 4.855 (base 7.39) | 6.465 / 5.991 | not reported | timing band acc 0.1792 / 0.1683 (base 0.1482 / 0.1344) | n/a | n/a | n/a | not evaluated | not evaluated | `PROBE_PEAK_RUNMIN_V2_DRIVE_2026-12-24.md` |
| Peak 70–80 band V1 (LightGBM) | 1,000 test games (94 pos) | n/a | n/a | n/a | 0.891 (misleading) | 0.222 | 0.064 | 0.099 | not evaluated | not evaluated | `PEAK_70_80_V1_REPORT.md` |
| TCN medium run | 2,000 games (1,171 train / 266 val) | timing 14.62 / 14.52 prog pts; magnitude 10.81 / 19.57 pts | n/a | n/a | band acc 0.2030 / 0.2143; macro F1 0.1358 / 0.1326 | n/a | n/a | n/a | not evaluated | not evaluated | `TCN_PHASE8_REPORT.md` (EC2) |
| TCN baselines LightGBM | same val | timing 22.39 / 21.56; magnitude 5.59 / 4.78 | n/a | n/a | band acc 0.1975 / 0.2469 | n/a | n/a | macro F1 0.1726 / 0.2084 | not evaluated | not evaluated | same |
| TCN baselines XGBoost | same val | timing 22.44 / 21.94; magnitude 5.89 / 5.19 | n/a | n/a | band acc 0.2099 / 0.2531 | n/a | n/a | macro F1 0.1772 / 0.2380 | not evaluated | not evaluated | same |
| Opportunity Engine v1 (6 LightGBM + 2 calibrators) | 50 games, 3,155 examples (train 2,209 / val 315 / test 631) | **no report found** | — | — | — | — | — | — | not evaluated | not evaluated | `ml/models/opportunity_engine_v1/metadata.json` |

## 2. The four separated questions

1. **Numerical prediction accuracy** — only Peak Value (value MAE below current-line
   baseline: ~5.0 vs 7.45 points on a 743-game probe; correlation ~0.98) and
   v1 done-classifiers (AUC ~0.83–0.85) show signal. Timing band accuracy stays
   near 0.17 (10 classes), far from usable as a selector.
2. **Opportunity classification accuracy** — Peak 70–80 V1 fails (F1 0.099,
   AUC 0.545). Opportunity Engine v1 has no evaluation report. High-confidence
   opportunity v1 has no consolidated evaluation report in this checkout.
3. **Decision quality** — no decision-quality, ablation, variance or lifecycle
   study found on the main branch. `BLM_OPPORTUNITY_BACKTEST_REPORT.md`,
   `BLM_SELECTIVE_INTELLIGENCE_EVALUATION.md`, `BLM_HISTORICAL_OPPORTUNITY_DISCOVERY.md`
   are explicit "not started" notes.
4. **Actual betting profitability** — **no validated ROI/CLV result exists for any
   research model.** v2 entry screening (n≈180 settled rows) is below break-even.
   Peak/runmin labels do not even require final results. The 90% profitable
   decision objective is **NOT demonstrated**.

## 3. Leakage and split audit

- Chronological game-level splits are documented and enforced in v1, v2,
  Peak 70–80 V1, TCN medium, and the Peak Value probe (70/15/15 by first
  timestamp, no game overlap).
- Peak Value module inputs are causal (rows up to the decision checkpoint).
- **Risk found:** `blm_v4/anticipatory_opportunity/train.py` imports
  `scikit-learn train_test_split` (import present) although the docstring says
  chronological splits. The two split mechanisms coexist in the file. This must
  be checked before the next training run.
- **Risk found:** `scripts/train_peak_done_model.py` (old draft) used random
  split; superseded by v1 and not approved.
- **Data caveat:** clean rows after 2026-12-18 have no raw parent (torn
  `blm_pokerbet.db`); `final_total` exists for only ~162–164 of ~88k–90k games.
  Any evaluation using settlement is on a tiny subset.

## 4. Disposition recommendation (detail in `BLM_RESEARCH_CONSOLIDATION.md`)

- RETAIN as research: v1/v2 peak-runmin, Peak Value four-target module, TCN
  timing finding, RAG tooling.
- IMPROVE: Peak Value timing + calibration; Opportunity Engine evaluation;
  settlement coverage.
- MERGE: four duplicate logistic artefacts (`ml/models/peak_*logreg.json` vs
  `ml/models/peak_runmin_v1/`); TCN copies on EC2 vs repo.
- RETIRE: nothing deleted; the old random-split draft `blm_v4/peak_model.py`
  and `scripts/train_*peak*` remain archived as superseded.
- RESEARCH ONLY: everything above — **no numerical model is approved for
  production decisions.**

## 5. Verification status

- Results above are **quoted from recorded reports** and were not re-run on the
  full population this session.
- Targeted test suites: 58 passed, 1 failed (see `BLM_TESTING_AND_VALIDATION.md`).
