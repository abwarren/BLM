# Peak / Running-Minimum Label Reconciliation — 2026-12-21

**Status:** Reconciliation note (read-only; no relabelling of prior results).
**Authority:** `docs/analysis/PEAK_DISTRIBUTION_CROSS_LEAGUE_RESEARCH_STANDARD.md` section 2 and 10.2.
**Prior cycles:** C0001 (`peak-runmin-v1`, commit `a2eba4d`), C0002 (`peak-runmin-v2`, commit `bd9dbb1`), both `AWAITING_QA`.

## 1. Canonical definitions (standard section 2)

- Observed peak line: `P_g = max_i L_{g,i}` over valid `live_total_line`.
- Peak timestamp: earliest timestamp at which `P_g` is observed (ties keep earliest).
- Running minimum: `R_g = min_i L_{g,i}`.
- Peak progress: elapsed game progress at the peak.
- Peak-to-final difference: `D_g = P_g - F_g` (only when final score `F_g` available).
- Below-peak indicator: `B_g = 1` when `F_g < P_g`; equality and above-peak separately counted.
- Target series is the bookmaker live total, never the accumulated score, projected total, or pre-game closing total.

## 2. Mapping v1 labels to canonical definitions

| v1 label | Canonical concept | Status |
|---|---|---|
| `peak` (game-wide max `live_total_line`) | `P_g` | Compatible |
| `running_min` (game-wide min `live_total_line`) | `R_g` | Compatible |
| `peak_band` = floor(peak progress / 10) clamped 0..9 | peak progress band | Compatible (decile band) |
| `runmin_band` = floor(runmin progress / 10) clamped 0..9 | runmin progress band | Compatible (decile band) |
| `peak_done` at row i = 1 iff no later row strictly exceeds running max | probability peak has already occurred | Compatible (prospective, point-in-time) |
| `runmin_done` at row i = 1 iff no later row strictly lowers running min | probability runmin has already occurred | Compatible (prospective, point-in-time) |
| tie handling (earliest retained) | ties keep earliest | Compatible |
| terminal / NULL-line rows excluded | eligibility (standard section 3) | Compatible |

## 3. Mapping v2 labels to canonical definitions

v2 inherits all v1 timing labels unchanged and adds:

| v2 label | Canonical concept | Status |
|---|---|---|
| `game_peak_value_band` / `game_min_value_band` | peak/runmin magnitude bands | Extension; not in canonical set but does not conflict |
| `future_peak_value_band` / `future_min_value_band` | prospective peak/runmin magnitude | Extension; point-in-time at decision row |
| `future_peak_delta_band` / `future_runmin_delta_band` | movement-magnitude bands | Extension; PLAN-005-style edges |
| `future_peak_delta` / `future_min_delta` | signed magnitude regression | Extension; residual-quantile intervals |
| price-aware entry research (OVER/UNDER/NO BET) | standard section 7 (separate task) | Compatible in scope; v2 reports win rate on a small settled subset |

## 4. Documented incompatibilities

1. **Peak-to-final difference `D_g` and below-peak indicator `B_g` are NOT computed in v1/v2.**
   `clean_games.final_total` is populated for only 162 of ~88,021 games (BETUAL_NBA 19, CYBER_2K26 143 in the audited 2,000-game sample; 162 total overall). v1/v2 therefore cannot report `D_g` distributions or the operator's ">95% below peak" hypothesis. This is a data-coverage limitation, not a labelling error. The new coverage audit (`scripts/peak_runmin_coverage_audit.py`) reports `peak_to_final_diff` and `below_peak` only where `final_total` is present and keeps missing games visible.

2. **Progress bands are deciles (0..9) of elapsed progress, not the fixed 0-10%..90-100% bands in standard section 4.**
   v1/v2 use floor(progress/10) clamped to 0..9. This matches the standard's "fixed elapsed-progress bands (0-10%, ..., 90-100%)" at the band level. No incompatibility; documented for clarity.

3. **v2 movement-magnitude edges [0, 2.5, 5, 10, 20, +inf] are PLAN-005-style, not preregistered in the standard.**
   The standard requires thresholds to be specified before final evaluation (section 8). These edges were chosen in v2 and must be treated as exploratory until preregistered and independently QA'd.

4. **v1/v2 use a bounded sample (11,251 / 3,774 games), not the full population.**
   Standard section 9 requires including every game meeting preregistered eligibility criteria. Full-population rerun is required before any conclusion.

5. **v1/v2 split is chronological game-level (70/15/15).**
   Compatible with standard section 5.3 and 6. No incompatibility.

6. **The unreviewed prior draft (`blm_v4/peak_model.py`, `scripts/train_*peak*`, `ml/models/*.json`, uncommitted `api.py` wiring) uses a random split and has no baselines/tests.**
   It is superseded by v1 and is NOT compatible with the standard (random split leaks game identity across splits). It remains uncommitted and unapproved; do not use it.

## 5. Reconciliation decision

No relabelling of prior results is performed. v1 and v2 labels are preserved as `peak-runmin-v1` and `peak-runmin-v2` under their versioned directories. The coverage audit adds a separate `peak-runmin-coverage-v1` record that reports `peak_to_final_diff` and `below_peak` where data permits, without altering v1/v2 artefacts. Any future label revision that changes canonical semantics must be a new versioned label with its own QA cycle.

## 6. Next steps (standard deliverables)

- Deliverable 3 (coverage audit): done — `scripts/peak_runmin_coverage_audit.py`, sample report committed.
- Deliverable 4 (per-league profiles + cross-league comparison): in progress — descriptive profile added in the audit; formal cross-league statistical comparison still pending.
- Deliverable 5 (league-specific / pooled / hierarchical models): pending.
- Deliverable 6 (chronological walk-forward with leakage checks): v1/v2 provide a first pass; full-population rerun pending.
- Deliverable 7 (entry-policy evaluation): v2 provides a first pass on a small settled subset; full evaluation pending.
- Deliverable 8 (targeted tests): v1/v2 tests (23) + coverage audit tests (11) pass.
- Deliverable 9 (STATUS / register / report): this note + STATUS update.
- Deliverable 10 (QA submission): pending independent DeepSeek review.
