# High-Confidence Opportunity Detection Engine V1 — EC2 bounded run

- Date: 2026-12-25
- Host: blm-stage-cpt (EC2, Ubuntu 24.04, 8 vCPU, 30Gi RAM, no GPU)
- Repo: /home/ubuntu/blm-opp-research (worktree)
- Branch: research/high-confidence-opportunity-v1
- Base commit: 1f65dd0

## Data on this EC2
- blm_metrics_clean.db: 118M (symlink to /home/ubuntu/blm/blm_metrics_clean.db)
- clean_games: 447
- clean_projections: 82,225

This is much smaller than the local laptop dataset (90,205 games, 17G) used for the earlier local prototype. The EC2 result is not a full historical validation.

## Verification (executed on EC2)
- Tests: 19 passed in 1.40s (`pytest --noconftest`)
- Bounded train: 50 sampled games, 447-game DB, chronological split, min movement 3.0 pts.

## Bounded EC2 confidence-bucket report (peak event, calibrated)
- AUC raw 0.812, Brier(cal) 0.164
- Precision at coverage: threshold >=0.8 => coverage 15.9%, precision 88.7%, avg prob 0.867 (n=265/1670). No 0.90+ bucket produced.
- 60-69 bucket: predicted 0.691, observed 0.780 (gap +0.089)
- 85-89 bucket: predicted 0.867, observed 0.887 (gap +0.020)

## Min event (calibrated)
- AUC raw 0.671. No 90%+ bucket. 80-84 bucket observed 74.9% vs predicted 84.8% (overconfident).

## Three targets (separate)
- Prediction accuracy: MAE reported (peak mag 4.81, peak timing 13.78 progress pts).
- Confidence reliability: bucket report above (primary).
- Opportunity profitability: NOT measured.

## Blockers
- EC2 does not contain the full 90k-game historical clean DB (only 447 games). Full 90-day / 88k audit cannot be run on EC2 without the data.
- No xgboost installed. No GPU.
- EC2 disk 77% used (6.5G free).

## Next actions
- Sync/copy the authoritative clean dataset to EC2 (or provide access) before full training.
- Run full chronological train/val/test and produce the confidence-bucket report.
- Compare isotonic vs Platt; add abstention/quality gate evaluation.
