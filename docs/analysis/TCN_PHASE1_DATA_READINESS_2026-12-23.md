# TCN Phase 1 — Data Readiness Report

Date: 2026-12-23
Repository: /home/ubuntu/blm (EC2)
Git commit: a57c0a8
Database audited: /srv/blm/data/live/blm_metrics_clean.db (read-only)

## 1. Source tables and counts

- clean_games: 88,021 (BETUAL_NBA 84,539; CYBER_2K26 3,482)
- clean_observations: 14,092,480 rows across 87,888 games
  - VALID: 11,955,100
  - MISSING_CLOCK: 2,010,525
  - REPLAY: 126,855
- clean_projections: 11,941,892
- clean_market_observations: 9,700,757 (prior audit)
- clean_snapshots: present; counts vary by game

Game status: ended 83,727 (83,569 UNKNOWN final result, 155 FINAL, 3 empty);
live 4,287; halftime 7.

Date range: 2026-09-05 to 2026-12-19.

## 2. Chronological progression

Observations are keyed by source_game_id and captured_at.
Index: idx_clean_obs_game_ts (source_game_id, captured_at).
Sample game 29211182 shows rows ordered by captured_at with progress_pct 0.0 to 2.96
and live_total_line 218.5 to 211.5. No future values are needed to read a row.

Rule used for the TCN: sort each game by captured_at ascending; use only rows
with captured_at <= prediction cutoff.

## 3. Target labels (existing BLM definition)

Target series: live_total_line (market total line), not score or projected total.

- peak: max live_total_line over the whole game; ties keep the earliest row.
- running_min: min live_total_line over the whole game; ties keep the earliest row.
- peak_progress / runmin_progress: progress_pct at that extremum.
- peak_band / runmin_band: floor(progress_pct / 10), clamped 0..9 (10 bands).
- peak_done / runmin_done at decision row i: 1 iff no later row makes a strictly
  new extremum (ties count as done).
- Decision checkpoints: first valid row at/after progress deciles 10..90.
- Terminal rows and rows with NULL live_total_line are excluded.

Positive 70-80% band label: 70 <= peak_progress <= 80 (band 7).
Negative label: verified game with peak_progress outside 70-80%.

Final score is sparse (162 games with final_total), but the peak/runmin labels do
not depend on final score, so this does not block training.

## 4. Missing-data handling

- Rows with status MISSING_CLOCK lack progress_pct and scores but may still carry
  live_total_line and fair_total. They must not be used for progress-based labels
  unless progress can be derived without future data.
- Terminal rows are excluded from peak/runmin labels.
- Rows with NULL live_total_line are excluded.
- Missing values must be recorded; imputation, if used, is fit on training data only.

## 5. Chronological split (game level)

- Games are assigned wholly to one split by first timestamp.
- No game spans splits; no snapshot from one game may appear in two splits.
- Existing research uses train/val/test by first timestamp with 7,875 / 1,687 / 1,689 games.

## 6. Available resources on EC2

- CPU: 8 vCPU, Intel Xeon Platinum 8259CL @ 2.50 GHz
- RAM: 30 GiB (about 28 GiB available)
- GPU: none (nvidia-smi not available)
- Disk: 29 GiB total, about 5.5 GiB free on /
- Python: 3.12.3 in /home/ubuntu/blm/.venv
- Installed ML libraries: numpy 2.5.4, pandas 3.1.0
- Not installed: torch, lightgbm, xgboost, scikit-learn

## 7. Existing research implementations

- ml/peak_runmin_directive.md: defines peak/runmin tracking rules.
- ml/concepts/under_fingerprints.yaml: concept definitions.
- Local (not on EC2): peak/runmin logistic-regression models and a 70-80%
  LightGBM/MLP proxy script. EC2 has no LightGBM, XGBoost, or TCN models.
- No existing TCN implementation exists in the repository.

## 8. Readiness conclusion

Data passes the readiness gates for a TCN experiment:
- 88,021 games available.
- 87,888 games have observations.
- Target labels are deterministic and reproducible from live_total_line.
- Chronological game-level split is supported.
- Missing data is documented and handleable.

Blockers for model training (not data):
- PyTorch, LightGBM, XGBoost, and scikit-learn are not installed.
- Disk space is limited (5.5 GiB free); a CPU-only PyTorch install is feasible
  but must be checked against available space.
- No GPU; training will be CPU-only.

Next step: install required libraries, then implement the TCN package under ml/tcn/.
EOF