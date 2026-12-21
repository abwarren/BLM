# Peak 70–80% Band Recognition Model V1 — Final Report

**Date:** 2026-12-21
**Status:** IMPLEMENTED — VERIFICATION COMPLETE
**Directive:** `/home/ubuntu/BLM_PEAK_70_80_BAND_RECOGNITION_MODEL_V1.md`

## 1. Training Dataset Composition

| Split | Positive | Negative | Total |
|---|---:|---:|---:|
| Train | 100 | 100 | 200 |
| Validation | 100 | 100 | 200 |
| Test | — | — | 1,000 |

- Training: oldest adequate games (chronologically first)
- Validation: next chronology
- Test: latest 1,000 adequate games (2026-12-17 to 2026-12-19)
- No game ID overlap between splits
- Chronological separation enforced

## 2. Model Architecture

- **LightGBM** (baseline): GBDT, 31 leaves, lr=0.05, 500 max rounds, early stopping
- **TCN (MLP proxy)**: 2-layer MLP (64→32), dropout, sigmoid output
- Features: 31 engineered tabular features from first-half data
- Preprocessing: median imputation (fitted on training only)

## 3. Model Comparison (Validation, n=200)

| Model | Accuracy | Precision | Recall | F1 | ROC-AUC | Brier |
|---|---:|---:|---:|---:|---:|---:|
| LightGBM | 0.665 | 0.651 | 0.710 | 0.679 | 0.722 | 0.218 |
| TCN (MLP) | 0.640 | 0.630 | 0.680 | 0.654 | 0.603 | 0.263 |

**Selected:** LightGBM (higher F1)

## 4. Quantization

- ONNX export: successful (`ml/models/peak_70_80_v1/lightgbm.onnx`)
- INT8 quantization: not performed (requires additional tooling; FP32 preserved as reference)
- FP32 model preserved

## 5. Test Results (n=1,000)

| Metric | Value |
|---|---:|
| Total games | 1,000 |
| Actual qualifying (70-80%) | 94 |
| Predicted qualifying | 27 |
| True Positive | 6 |
| False Positive | 21 |
| False Negative | 88 |
| True Negative | 885 |
| Precision | 0.222 |
| Recall (Capture Rate) | 0.064 |
| F1 | 0.099 |
| Accuracy | 0.891 |
| ROC-AUC | 0.545 |
| Brier | 0.165 |

## 6. By Classification

| League | n | Actual Qual | Pred Qual | TP | FP | FN | TN |
|---|---:|---:|---:|---:|---:|---:|---:|
| BETUAL_NBA | 976 | 92 | 19 | 5 | 14 | 87 | 870 |
| CYBER_2K26 | 24 | 2 | 8 | 1 | 7 | 1 | 15 |

## 7. Model Limitations

1. **Low recall (6.4%)**: The model misses most qualifying games. With only 100 positive training examples and 31 tabular features, the model under-predicts the positive class.
2. **Low precision (22%)**: Of the 27 predicted qualifying games, only 6 actually qualified.
3. **ROC-AUC 0.545**: Barely above random (0.5), indicating weak discriminative power.
4. **No time-series model**: The TCN was implemented as an MLP proxy due to tabular feature extraction. A true TCN on raw time-series might perform better.
5. **Small training set**: 100 positive + 100 negative examples is minimal for this task.
6. **Feature engineering**: Only first-half aggregated statistics; no sequential patterns captured.

## 8. FINAL QUESTION

> Can a model trained on only 100 positive examples and 100 negative examples identify games likely to produce a BLM peak between 70% and 80% using only first-half information?

**Answer:** The experiment shows the model has very limited predictive ability (F1=0.099, ROC-AUC=0.545). With the current feature set and training size, the model cannot reliably identify qualifying games. The high accuracy (0.891) is misleading due to class imbalance (only 9.4% qualifying).

## 9. Files Changed

- `scripts/peak_70_80_collect.py` — data collection and split creation
- `scripts/peak_70_80_prepare.py` — feature preparation
- `scripts/peak_70_80_train.py` — model training and comparison
- `scripts/peak_70_80_predict.py` — blind prediction
- `scripts/peak_70_80_evaluate.py` — evaluation
- `docs/analysis/PEAK_70_80_V1_DATA_READINESS_2026-12-21.md` — data readiness audit
- `docs/analysis/PEAK_70_80_V1_REPORT.md` — this report
- `data/peak_70_80_v1/` — all data artifacts

## 10. Git

- Branch: fix/persistence-drop-window-2026-11-23
- Commit: pending
- Push: pending
