# TCN Multi-Stage 10,000-Game CPU Run (2026-12-24)

## Configuration
- DB: `/srv/blm/data/live/blm_metrics_clean.db`
- Games: 10,000 (chronological split; test set untouched)
- Cutoffs: 10%, 30%, 50%, 70%, 90%
- Epochs: 8, batch size 64, max sequence length 64
- CPU only, 6 threads, `nice -n 10`
- Output: `ml/tcn/runs/multistage_10000/`
- Ledger: `ml/tcn/runs/multistage_10000/prediction_ledger.db` (9,440 rows)

## TCN validation results

| Cutoff | Peak F1 | Peak Acc | Peak Time MAE | RunMin F1 | RunMin Acc | RunMin Time MAE |
|---|---:|---:|---:|---:|---:|---:|
| 10% | 0.0614 | 0.190 | 27.96 | 0.0690 | 0.183 | 26.42 |
| 30% | 0.1282 | 0.245 | 26.95 | 0.1392 | 0.262 | 25.32 |
| 50% | 0.1275 | 0.216 | 25.57 | 0.1180 | 0.197 | 21.87 |
| 70% | 0.1721 | 0.238 | 22.63 | 0.2017 | 0.247 | 19.35 |
| 90% | 0.1810 | 0.275 | 23.86 | 0.1879 | 0.265 | 19.07 |

## Baselines
- LightGBM and XGBoost have higher band macro F1 at every cutoff (for example at 90%: XGBoost Peak F1 0.2177, RunMin F1 0.2465; LightGBM Peak F1 0.2134).
- LightGBM has lower magnitude MAE at every cutoff (0.83 at 90% vs TCN 26.07).
- TCN timing MAE is close to LightGBM at low cutoffs (10-30%) but worse at later cutoffs.

## Ledger
- 9,440 rows total (4,720 peak, 4,720 runmin).
- Each row stores game ID, timestamp, cutoff, model version, predicted band/timing/magnitude, actual values, and errors.
- This ledger is the base for the prediction feedback loop.

## Tests
- `ml/tcn/tests`: 4 passed.
