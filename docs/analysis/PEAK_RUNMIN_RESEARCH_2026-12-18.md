# Peak & Running-Minimum Band Research — v1 (UNREVIEWED — NOT APPROVED)

- Generated: 2026-12-18T05:53:24.167010+00:00
- Git base SHA: `2ce6fe52dd0ccc1cff038962adb4ba961ee88156`
- Label version: `peak-runmin-v1`
- Model version: `peak-runmin-logreg-v1`
- QA state: **AWAITING_QA** (independent DeepSeek review unavailable)
- Production status: research only — NOT promoted, NOT wired into decision logic

## H0 — Data inventory (read-only snapshot)
- clean_games: 87804
- games with final_total: 162
- classifications: {'BETUAL_NBA': 84332, 'CYBER_2K26': 3472}
- deterministic sample: 11251 games (limit=12000, seed=42)
- examples (decision checkpoints): 84725

## H3 — Versioned label definitions
- Target series: market total line (`live_total_line`), not score, not projected total.
- `peak` / `running_min`: max / min `live_total_line` over the whole game; ties keep the EARLIEST row.
- `peak_band` / `runmin_band`: progress decile 0..9 of that extremum, floor(progress_pct/10) clamped to 0..9.
- `peak_done` / `runmin_done` at decision row i: 1 iff no later row makes a new extremum (strictly higher/lower); ties count as done.
- Decision checkpoints: first valid row at/after progress decile 10..90. Features use only rows up to that row.
- Terminal rows excluded; rows with NULL live_total_line excluded.

## H6 — Chronological game-level split
- games: train=7875, val=1687, test=1689
- rows: {'train': 57970, 'val': 12816, 'test': 13939}
- Games are assigned wholly to one split by first timestamp; no game spans splits.

## H2/H5 — Results

### `peak_done` (binary)

| set / model | n | acc | AUC | Brier | log loss |
|---|---:|---:|---:|---:|---:|
| train (model) | 57970 | 0.7668 | 0.8507 | 0.1571 | 0.476 |
| test (model) | 13939 | 0.7635 | 0.8465 | 0.1597 | 0.4841 |
| test baseline majority | 13939 | 0.5679 | 0.5 | 0.2458 | 0.6847 |
| test baseline progress-only | 13939 | 0.6966 | 0.7688 | 0.1957 | 0.5737 |

Per-competition (test):

| competition | n | acc | AUC | Brier | log loss |
|---|---:|---:|---:|---:|---:|
| BETUAL_NBA | 13691 | 0.7638 | 0.8475 | 0.1594 | 0.4825 |
| CYBER_2K26 | 248 | 0.75 | 0.8271 | 0.1754 | 0.5702 |

Calibration (test):

| pred bin | n | mean pred | observed |
|---|---:|---:|---:|
| 0.0-0.1 | 1000 | 0.079 | 0.136 |
| 0.1-0.2 | 1899 | 0.146 | 0.216 |
| 0.2-0.3 | 1343 | 0.249 | 0.299 |
| 0.3-0.4 | 1241 | 0.349 | 0.376 |
| 0.4-0.5 | 1168 | 0.45 | 0.467 |
| 0.5-0.6 | 1204 | 0.55 | 0.551 |
| 0.6-0.7 | 1203 | 0.651 | 0.65 |
| 0.7-0.8 | 1269 | 0.751 | 0.827 |
| 0.8-0.9 | 1556 | 0.85 | 0.924 |
| 0.9-1.0 | 2056 | 0.956 | 0.984 |

### `runmin_done` (binary)

| set / model | n | acc | AUC | Brier | log loss |
|---|---:|---:|---:|---:|---:|
| train (model) | 57970 | 0.7574 | 0.8394 | 0.1627 | 0.4902 |
| test (model) | 13939 | 0.755 | 0.8325 | 0.1658 | 0.4979 |
| test baseline majority | 13939 | 0.5569 | 0.5 | 0.2468 | 0.6867 |
| test baseline progress-only | 13939 | 0.6945 | 0.7657 | 0.1969 | 0.5763 |

Per-competition (test):

| competition | n | acc | AUC | Brier | log loss |
|---|---:|---:|---:|---:|---:|
| BETUAL_NBA | 13691 | 0.7553 | 0.8337 | 0.1653 | 0.4963 |
| CYBER_2K26 | 248 | 0.7379 | 0.7803 | 0.1949 | 0.587 |

Calibration (test):

| pred bin | n | mean pred | observed |
|---|---:|---:|---:|
| 0.0-0.1 | 395 | 0.077 | 0.203 |
| 0.1-0.2 | 2113 | 0.152 | 0.192 |
| 0.2-0.3 | 1652 | 0.247 | 0.267 |
| 0.3-0.4 | 1322 | 0.348 | 0.365 |
| 0.4-0.5 | 1176 | 0.45 | 0.457 |
| 0.5-0.6 | 1160 | 0.549 | 0.574 |
| 0.6-0.7 | 1183 | 0.65 | 0.635 |
| 0.7-0.8 | 1297 | 0.751 | 0.742 |
| 0.8-0.9 | 1594 | 0.852 | 0.886 |
| 0.9-1.0 | 2047 | 0.951 | 0.988 |

### `peak_band` (10-class)

| set / model | n | acc | within-1 band | macro F1 | log loss |
|---|---:|---:|---:|---:|---:|
| train (model) | 57970 | 0.2088 | 0.4992 | 0.14 | 2.094 |
| test (model) | 13939 | 0.1726 | 0.505 | 0.1071 | 2.1204 |
| test baseline majority | 13939 | 0.1123 | 0.3423 | 0.0202 | 24.5288 |
| test baseline progress-only | 13939 | 0.1123 | 0.3423 | 0.0202 | 2.3273 |

Per-competition (test):

| competition | n | acc | within-1 | macro F1 | log loss |
|---|---:|---:|---:|---:|---:|
| BETUAL_NBA | 13691 | 0.1736 | 0.5059 | 0.1072 | 2.1171 |
| CYBER_2K26 | 248 | 0.1169 | 0.4556 | 0.0706 | 2.3015 |

### `runmin_band` (10-class)

| set / model | n | acc | within-1 band | macro F1 | log loss |
|---|---:|---:|---:|---:|---:|
| train (model) | 57970 | 0.2076 | 0.5022 | 0.1544 | 2.0824 |
| test (model) | 13939 | 0.1827 | 0.4985 | 0.1295 | 2.0901 |
| test baseline majority | 13939 | 0.1123 | 0.331 | 0.0202 | 24.5268 |
| test baseline progress-only | 13939 | 0.1123 | 0.331 | 0.0202 | 2.324 |

Per-competition (test):

| competition | n | acc | within-1 | macro F1 | log loss |
|---|---:|---:|---:|---:|---:|
| BETUAL_NBA | 13691 | 0.1838 | 0.501 | 0.1295 | 2.0855 |
| CYBER_2K26 | 248 | 0.1169 | 0.3629 | 0.0742 | 2.3461 |

## Interpretation and limitations
- Tests meet ONLY the declared v1 protocol gates: causal features, chronological game-level split, per-competition reporting, simple baselines.
- Class imbalance in the tail bands can make macro F1 low even when accuracy looks high; inspect the per-competition and calibration tables.
- The sample is deterministic and bounded, not the full population. Full-population rerun is required before any conclusion.
- No prices/odds are evaluated here; this measures peak/runmin timing, not EV or profitability.
- The unreviewed prior draft (`scripts/train_*peak*`, `ml/models/*.json`, `blm_v4/peak_model.py`, `api.py` wiring) uses a random split and has no baselines/tests; it is NOT used by this pipeline and remains unapproved.
- Next: independent QA (H7), then a full-population run and a price-aware entry-timing evaluation (H5) before any decision-support consideration.
