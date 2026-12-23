# BLM TCN Research Package

Research-only. Does not modify or replace existing production models.

## Package contents

- config.py: TCNConfig dataclass (architecture, training, data, paths).
- model.py: CausalConv1d, ResidualBlock, TCNEncoder, PeakRunMinTCN with Peak and RunMin heads.
- data.py: chronological game-level dataset builder, labels, normalization, padding.
- train.py: training loop, checkpointing, early stopping, validation metrics.
- infer.py: TCNPredictor inference interface.
- baselines.py: LightGBM and XGBoost baseline wrappers.
- metrics.py: band and regression metrics.
- run_smoke.py, run_medium.py, run_benchmark.py: experiment entry points.

## Architecture

- Causal 1D convolutions with dilation.
- Residual blocks with ReLU and dropout.
- Configurable kernel size, channels, dilations, dropout.
- Shared temporal encoder with masked global average pooling.
- Two heads: Peak and RunMin, each with 10-class band logits, timing regression,
  and magnitude regression.

Initial config: kernel 3, channels [32, 64, 64], dilations [1,2,4,8,16], dropout 0.1.
Optimizer: AdamW.

## Targets

Target series: live_total_line.
- peak / running_min over the whole game; ties keep earliest row.
- peak_band / runmin_band: floor(progress/10), 0..9.
- peak_done / runmin_done at a decision row: no later strict extremum.
- Decision checkpoints: first valid row at/after progress deciles 10..90.
- Positive 70-80% band: 70 <= peak_progress <= 80.

## Training

Chronological game-level split (70/15/15 by first_seen_at).
Features use only rows with progress_pct <= cutoff (default 0.5).
Normalization fitted on training data only.
Variable-length sequences are padded; lengths are passed to the encoder.

## Checkpoints

Each run writes:
- best_checkpoint.pt
- config.json
- norm_mean.npy, norm_std.npy
- feature_cols.json
- history.json, metrics.json
- train_games.json, val_games.json

## Inference

```python
from ml.tcn.infer import TCNPredictor
pred = TCNPredictor("/home/ubuntu/blm/ml/tcn/runs/medium")
out = pred.predict_sequences([seq_raw])
```

Outputs are denormalized to original units (progress %, live total line).

## Tests

```bash
cd /home/ubuntu/blm
.venv/bin/python -m pytest ml/tcn/tests -q
```