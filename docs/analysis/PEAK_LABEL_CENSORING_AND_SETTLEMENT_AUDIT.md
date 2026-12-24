# Peak-Label Censoring, Populations and Settlement Verification (Best UNDER V3 Phases 4.1/4.2)

Date: 2026-12-24
Database: `/srv/blm/data/live/blm_metrics_clean.db` (read-only)
Code: `ml/best_under_v3/censoring_settlement_audit.py`
Artefacts: `/srv/blm/data/research/best_under_v3/checkpoints_v2.parquet`
JSON: `docs/analysis/BEST_UNDER_V3/censoring_settlement_audit_v1.json`
Scope: research only. No training, no production change.

The label universe is the 368,914 checkpoint labels (74,342 games) from
`checkpoints_v1.parquet`. Each label already carries the new targets:
`future_peak_line`, `future_min_line`, `future_peak_progress`, `retracement`,
`peak_timing_progress`, `peak_timing_seconds`, and the primary movement
target `peak_minus_current` = future peak line − current line.

---

## 1. Issue A — Future peaks may be censored

A peak label can be too low when market-line collection stops before the true
market peak. `checkpoints_v2.parquet` now carries a censoring tier per label.

Tier definition (strongest first):
1. `terminal_market_line`: a terminal observation exists and it has a market line.
2. `terminal_observed_no_line`: a terminal observation exists but no line.
3. `late_line_covered`: no terminal observation, but the last line row is at
   ≥ 97.5% game progress.
4. `possibly_censored`: no terminal observation and the last line row is below
   97.5% progress.

Overall tier counts (labels / games / share):

| Tier | Labels | Games | Share |
|---|---:|---:|---:|
| terminal_market_line | 11,742 | 2,016 | 3.18% |
| terminal_observed_no_line | 1,476 | 331 | 0.40% |
| late_line_covered | 242,212 | 42,999 | 65.66% |
| possibly_censored | 113,484 | 28,996 | 30.76% |

So **30.8% of labels come from games whose market-line collection stops
before 97.5% progress**. Only 3.6% of labels have a verified game end.

Per-band censoring and the effect on peak rise:

| Band | Labels | Ends verified | Peak is last observed row | Mean peak rise, full end | Mean peak rise, possibly censored |
|---|---:|---:|---:|---:|---:|
| 40–50 | 67,669 | 3.15% | 5.73% | +9.52 | +5.71 |
| 50–60 | 67,800 | 3.49% | 6.21% | +8.25 | +5.05 |
| 60–70 | 67,302 | 3.52% | 6.84% | +7.09 | +4.18 |
| 70–80 | 64,502 | 3.67% | 6.86% | +5.87 | +3.41 |
| 80–90 | 56,191 | 4.06% | 5.52% | +4.34 | +2.46 |
| 90–95 | 45,450 | 4.76% | 1.79% | +1.85 | +1.27 |

The effect is large and in the expected direction: in possibly censored games
the observed future peak is 25–40% lower. Censoring understates the peak and
would bias wait decisions if left unflagged.

### Censoring rules (for training and evaluation)

- Every label must keep its `game_censor_tier` and `end_verified` flag.
- Primary peak-rise evaluation uses the end-covered subset (tiers 1–3,
  `late_line_covered` or terminal observed): 255,430 labels.
- Possibly censored labels (113,484) are reported separately. They may be
  used in training only with a censor flag and sample weight, never mixed
  silently with end-covered labels.
- `peak_is_last_observed` (5.7% of all labels) is a direct clip-risk flag.

## 2. Issue B — Sufficiency rule selection bias; two populations

The v1 sufficiency rule required at least 2 distinct line values (the line
must have moved). That excludes stable-line games, which can be real UNDER
opportunities. Two populations are kept and both must be trained and evaluated:

| Population | Games | Labels | Definition |
|---|---:|---:|---|
| Broad | 74,342 | 368,914 | All games with at least one labelled checkpoint. Line movement NOT required. |
| High-confidence | 63,832 | 341,903 | Strict v1 sufficiency rule: ≥ 8 line rows, start ≤ 50%, end ≥ 85%, ≥ 4 bands, ≥ 2 distinct line values, ≥ 3 checkpoints. |

- Stable-line games (only one distinct line value): 2,170 games in Broad.
- Games excluded from High-confidence: 10,510 games, 27,011 labels.
- Naive baseline (peak = current line) MAE per band: Broad 7.21 / 6.52 / 5.59 /
  4.73 / 3.54 / 1.79; High-confidence 7.42 / 6.77 / 5.82 / 4.94 / 3.71 / 1.90.
  Both populations have useful target variation.
- `checkpoints_v2.parquet` carries `population_broad` and
  `population_high_confidence` flags.

## 3. Issue C — Settlement data is not yet verified at scale

Counts from the eligible pool of 76,351 games:

| Item | Count | Note |
|---|---:|---|
| Games with `final_result_status = 'FINAL'` in eligible pool | 147 | Whole DB has 156 |
| FINAL games whose last observed total equals `final_total` | 156 / 156 | 100% match; 0 missing |
| Games with a terminal observation (`terminal = 1`) | 2,347 | Whole DB 2,485 |
| Games with a terminal observation that has a market line | 2,016 | |
| Games with a `Finished`/ended snapshot | 1,062 | |
| Games with status `ended` | 76,351 | All eligible games |
| Last observed score available | 76,351 | 100% |
| Max line progress ≥ 97.5% | 45,016 | 59.0% |
| Max line progress 90–97.5% | 20,920 | |
| Max line progress 80–90% | 6,517 | |
| Max line progress < 80% | 3,261 | Possibly abandoned |
| Max line progress null | 637 | |
| Incomplete (< 90% progress) | 10,415 | |
| Overtime games | 21 | All ended, all in eligible pool |

Findings:
- **Verified final scores: 147 in the training pool (156 in the whole DB).**
  This is too few for ROI evaluation.
- **Verified terminal observations: 2,347 games in the eligible pool**
  (2,016 with a market line). Terminal rows always have progress 100%.
- **Last observed score equals final score: 156 of 156 where a verified
  final exists (100%).** This supports using the last observed score as a
  provisional outcome proxy, but it is not independent verification for the
  other ~76k games.
- **Abandoned/incomplete:** 10,415 games end below 90% observed progress and
  3,261 below 80%. These must be excluded from settlement-sensitive evaluation.
- **Overtime:** 21 games. MatchTotal settlement normally includes overtime.
  This rule needs confirmation before ROI; OT games are flagged.

### Settlement rules proposed

1. **ROI settlement (primary):** only the 147 FINAL-verified games until a
   larger verified final-score source is backfilled. Do not publish ROI on
   unverified last scores.
2. **Model evaluation target:** last observed total, flagged with
   `end_verified` / `end_covered`; never called verified settlement.
3. **Exclusions:** games with max observed progress < 90% are excluded from
   settlement-sensitive evaluation; < 80% reported separately as abandoned.
4. **Overtime:** flag the 21 OT games separately; default includes overtime
   points; confirm before ROI.
5. **Push settlement:** whole-point lines settle as push (stake returned)
   when final total equals the line; half-point lines never push. The UNDER
   engine must implement this before any EV/ROI calculation.

## 4. Issue D — Peak level vs peak opportunity

The strong 0.986 correlation between current line and future peak level is a
level anchor; it is not skill. The primary target is movement:

`future_peak_rise = future_peak_line − current_line` (field `peak_minus_current`).

A model is useful only if it beats the naive baseline "peak = current line"
on MAE for `future_peak_rise`, out of sample, in both populations and in the
end-covered subset. The comparison baseline ladder is:
1. Naive: future peak = current line (MAE above).
2. Current line + game progress.
3. All causal features (score, pace, market movement, timing).
4. LightGBM vs TCN comparison after baselines pass.

The three commercial questions the final model must answer:
1. How high will the market line rise from here? (`future_peak_rise`)
2. How much time remains before the peak? (`peak_timing_progress`,
   `peak_timing_seconds`)
3. Is entering UNDER now better than waiting? (UNDER probability + EV of
   current vs predicted future opportunity — Phase 8).

## 5. Next steps

- Phase 4 RAG audit and rebuild (`docs/analysis/BEST_UNDER_V3_RAG_AUDIT.md`).
- Phase 5: causal feature engineering on both populations and the
  end-covered subset.
- Phase 6–7: LightGBM/TCN comparison only after the above audits pass.
