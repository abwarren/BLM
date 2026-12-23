# TCN Phase 8 — Final Research Report

Date: 2026-12-23
Repository: /home/ubuntu/blm (EC2)
Database: /srv/blm/data/live/blm_metrics_clean.db

## 1. Architecture

Shared temporal encoder with two independent heads (Peak and RunMin).
- Causal 1D convolutions, dilated.
- Residual blocks, ReLU, dropout.
- Configurable kernel size, channels, dilations, dropout.
- Global masked average pooling.
- Peak head: 10-class band logits, timing regression, magnitude regression.
- RunMin head: 10-class band logits, timing regression, magnitude regression.

Initial config: kernel 3, channels [32, 64, 64], dilations [1,2,4,8,16], dropout 0.1.
Optimizer: AdamW (lr 1e-3, weight decay 1e-4).

## 2. Training run (medium)

- Games: 2,000 (train 1,171, val 266)
- Cutoff: 50% progress
- Max sequence length: 64
- Epochs: 5, batch size 64
- Best epoch: 5, best val loss: 3.9605

Validation metrics (TCN):
- Peak band: accuracy 0.2030, macro F1 0.1358, log loss 1.9311, Brier 0.8375
- RunMin band: accuracy 0.2143, macro F1 0.1326, log loss 1.9464, Brier 0.8291
- Peak timing MAE: 14.62 progress points
- RunMin timing MAE: 14.52 progress points
- Peak magnitude MAE: 10.81 total points
- RunMin magnitude MAE: 19.57 total points

## 3. Baseline comparison (validation)

LightGBM:
- Peak band accuracy 0.1975, macro F1 0.1726
- RunMin band accuracy 0.2469, macro F1 0.2084
- Peak timing MAE 22.39, magnitude MAE 5.59
- RunMin timing MAE 21.56, magnitude MAE 4.78

XGBoost:
- Peak band accuracy 0.2099, macro F1 0.1772
- RunMin band accuracy 0.2531, macro F1 0.2380
- Peak timing MAE 22.44, magnitude MAE 5.89
- RunMin timing MAE 21.94, magnitude MAE 5.19

Observations:
- Baselines have slightly better band macro F1 and much better magnitude MAE.
- TCN has better timing MAE (14.6 vs 22.4) and comparable band accuracy.
- No model is clearly superior; TCN timing advantage is the main signal.

## 4. Resource utilization

- CPU: 8 vCPU, no GPU.
- RAM: 30 GiB; medium run used small fraction.
- Disk: 29 GiB total, ~4 GiB free after installs.
- Medium run time: 28.7 seconds for 2,000 games, 5 epochs.
- No GPU acceleration available.

## 5. Tests

- ml/tcn/tests/test_model.py: 1 passed
- ml/tcn/tests/test_data.py: 1 passed
- Total: 2 passed

## 6. Checkpoints

- /home/ubuntu/blm/ml/tcn/runs/smoke/best_checkpoint.pt
- /home/ubuntu/blm/ml/tcn/runs/medium/best_checkpoint.pt
- /home/ubuntu/blm/ml/tcn/runs/benchmark/benchmark_results.json
- /home/ubuntu/blm/ml/tcn/runs/medium/metrics.json

## 7. Recommendations

1. Keep the TCN as a research implementation only; do not promote to production.
2. The TCN shows better timing prediction than tabular baselines; investigate
   whether this holds on a larger population and with calibration.
3. Baselines remain stronger for magnitude; consider hybrid or feature
   engineering rather than replacing them.
4. Run a larger population experiment (all 88,021 games) with more epochs once
   disk and time allow.
5. Add probability calibration and threshold tuning on a separate validation set
   before any test-set evaluation.
6. Preserve the untouched final test split; no test-set evaluation was performed.

## 8. Restrictions honored

- Qwen 7B not modified.
- Existing production models not replaced.
- No training on future information (cutoff enforced).
- No model promoted based on training accuracy.
- Historical data and existing checkpoints not deleted.