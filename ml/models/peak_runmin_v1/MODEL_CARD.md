# Model Card — Peak / Running-Minimum v1

**State:** EXPERIMENTAL — UNREVIEWED — NOT APPROVED (AWAITING_QA)
**Version:** `peak-runmin-logreg-v1`
**Label version:** `peak-runmin-v1`
**Report:** `docs/analysis/PEAK_RUNMIN_RESEARCH_2026-12-18.md`
**Pipeline:** `scripts/peak_runmin_research.py`

## Targets (market total line `live_total_line`)
- `peak_done` / `runmin_done`: binary — whether the game-wide peak / running
  minimum of `live_total_line` has already occurred at the decision row.
  No future row may strictly extend the running extremum; ties count as done.
- `peak_band` / `runmin_band`: 10-class — progress decile 0..9 of the
  game-wide extremum, `floor(progress_pct / 10)` clamped to 0..9.

## Inputs (causal only, at the decision row)
`progress_pct`, `live_total_line`, `olv`, `running_max`, `running_min`,
`pace_gap`, `projected_final_total`, `fair_total`, `peak_minus_olv`,
`live_minus_olv`. Only rows up to and including the decision row are used.
Terminal rows and rows with NULL `live_total_line` are excluded.

## Model
Standardised logistic regression (binary sigmoid / 10-class softmax) trained
with numpy gradient descent (L2 = 1e-3) on a chronological game-level split
(70/15/15 by each game's first timestamp). JSON format matches
`blm_v4/peak_model.py`.

## Evaluation (held-out test, 1,689 games / 13,939 rows)
| target | model AUC/acc | progress-only baseline |
|---|---|---|
| `peak_done` | AUC 0.8465, acc 0.7635, Brier 0.1597 | AUC 0.7688, acc 0.6966 |
| `runmin_done` | AUC 0.8325, acc 0.7550, Brier 0.1658 | AUC 0.7657, acc 0.6945 |
| `peak_band` | acc 0.1726, within-1 0.5050 | acc 0.1123, within-1 0.3423 |
| `runmin_band` | acc 0.1827, within-1 0.4985 | acc 0.1123, within-1 0.3310 |

Per-competition tables and binary calibration are in the report.

## Limitations / not done
- Bounded deterministic sample (12,000 scanned, 11,251 games used, seed 42);
  full-population rerun required.
- No price/odds awareness, no EV or profitability claim.
- Band models are weak in absolute terms; use only as research evidence.
- No independent QA (DeepSeek unavailable) → AWAITING_QA.
- Not wired into decision logic and not promoted.
- The earlier untracked draft (`ml/models/*.json`, `scripts/train_*peak*`,
  `blm_v4/peak_model.py`, uncommitted `api.py` wiring) uses a random split and
  has no baselines/tests; it is superseded by this version and remains
  unapproved.
