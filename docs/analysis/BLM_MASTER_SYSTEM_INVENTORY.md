# BLM Master System Inventory

**Audit date:** 2026-12-29
**Directive:** BLM MASTER DIRECTIVE — CONSOLIDATE ALL EXISTING WORK ON EC2
**Status:** COMPLETE (read-only inventory)

## 0. Environment finding — read first

The directive names `blm-stage-cpt` (EC2, `/home/ubuntu/blm`) as the target.
The host reachable from this session is **not** that EC2 instance:

| Item | Observed |
|---|---|
| Host name | `portable-ubuntu` (HP EliteBook laptop) |
| CPU / RAM | 4 vCPU / 15 GiB |
| Root disk | 233 GB, 13 GB free (95% used) |
| Git root | `/home/ubuntu/BLM` |
| Branch / HEAD | `fix/persistence-drop-window-2026-11-23` / `32dc658` |
| `/home/ubuntu/blm` | Exists, **not** a git repo; contains only `ml/best_under_v3/qwen_reasoner.py` |
| `/srv/blm` | Missing |
| EC2 SSH (`blm-stage-cpt`, 16.28.142.195:22) | **Timed out** — no EC2 access this session |

Therefore this audit covers the local production/research checkout
`/home/ubuntu/BLM` only. EC2 state is taken from prior recorded evidence in
`STATUS.md` (2026-12-20..22) and is marked "unverified this session".

## 1. Git state

- Active branch: `fix/persistence-drop-window-2026-11-23`, HEAD `32dc658`.
- Remote: `git@github.com:abwarren/BLM.git`.
- Local vs origin tracking ref: 0 ahead / 0 behind (no fetch performed).
- Versus `origin/main`: 46 behind / 209 ahead (branch diverged by design).
- Local branches + remote-tracking branches: 96 refs total.
- Working tree: **21 modified tracked files, 79 untracked entries** (other
  agents' work; left untouched). 21 modified files, 881 insertions / 131
  deletions.
- Notable branches:
  - `research/high-confidence-opportunity-v1-ec2` — HEAD `dfdb407` "Add
    high-confidence opportunity engine v1 scaffold and EC2 bounded run".
  - `research/blm-3b-specialist` — Second-Half Peak V1/V2, Best UNDER V3,
    censoring/settlement audits, corrected LLM benchmark.
  - `wip/prod-tree-2026-11-23`, `wip/collector-tree-2026-11-23`.
  - `code/z-autobet-cohort-2026-11-26`, `fix/z-repeat-guard-2026-12-01`,
    `voice/alerts-2026-11-28`, etc.
- Uncommitted tracked edits cover: `AGENTS.md`, `STATUS.md`, `api.py`,
  `collector.py`, `storage.py`, `models.py`, `pace_projector.py`,
  `peak_value_model.py`, `dashboard.js`, `live_analytics/*`, tests.
- Uncommitted code rewrite in `blm_v4/peak_value_model.py` **breaks**
  `tests/test_peak_value_model.py` (see `BLM_TESTING_AND_VALIDATION.md`).

## 2. Runtime services and jobs (this host)

| Item | State |
|---|---|
| `blm-collector` (user unit) | **inactive** |
| `blm-server` (user unit) | **inactive** |
| Collector/server processes | none |
| Port 2262 | not listening |
| Last DB file write | 2026-12-25T01:57 (collector stopped since then) |
| cron `prospective_health_daily.sh` | installed (05:15 daily) |
| Unrelated cron/timers | Hermes scripts, roulette timers (other project) |
| Ollama | not running on this host |

Prior STATUS evidence for EC2 (unverified this session): `blm-stage.service`
active (dashboard/API only, collector disabled); collector disabled on EC2;
`/srv/blm/data` migrated Phase 7 data present.

## 3. Code layout

| Path | Role | Size |
|---|---|---|
| `blm_v4/` | Current production package | 102 `.py` modules |
| `blm_v4/betting/` | Auto-bet engine, stake, executor, reconcile | 19 modules |
| `blm_v4/execution/` | Execution adapter, selection model, parlay, total executor | 11 modules |
| `blm_v4/live_analytics/` | Under alert, fingerprints, pace, league, benchmark | 17 modules |
| `blm_v4/anticipatory_opportunity/` | Opportunity engine research scaffold | 6 modules, 1,100 lines |
| `blm_v1/`, `blm_v2/`, `blm_v3/` | Legacy layers (research only) | — |
| `scripts/` | Research/evaluation scripts | 104 files |
| `tests/` | Test suite | 177 files, 2,376 tests collected |
| `ml/` | Model artefacts, TCN package, LLM datasets | 61 files |
| `docs/` | Documentation | 139 files (`docs/analysis`: 34) |
| `rag/` | FTS5 context index + tooling | `rag/blm_context.db` 78 MB |
| `deploy/` | Unit/timer files (some stale, `User=gdi`) | — |

## 4. Research initiatives discovered

### A. Peak / running-minimum

| Component | Location | State |
|---|---|---|
| v1 logistic research (timing/band/done) | `scripts/peak_runmin_research.py`, `ml/models/peak_runmin_v1/` (4 JSON) | AWAITING_QA |
| v2 value/magnitude/entry research | `scripts/peak_runmin_research_v2.py`, `ml/models/peak_runmin_v2/` (10 JSON) | AWAITING_QA |
| Coverage audit + label reconciliation | `scripts/peak_runmin_coverage_audit.py`, `ml/models/peak_runmin_coverage_v1/` | RESEARCH ONLY |
| Peak 70–80 band model V1 (LightGBM + MLP proxy) | `scripts/peak_70_80_*.py`, `data/peak_70_80_v1/models/` (ONNX, LightGBM txt, tcn.pt) | RESEARCH ONLY (F1 0.099) |
| TCN package (peak/runmin shared encoder) | `ml/tcn/` (code, tests, benchmark scripts) | RESEARCH ONLY; checkpoints on EC2 only; torch not installed locally |
| Production draft peak-done model | `blm_v4/peak_model.py` (untracked) | DRAFT, superseded, uncommitted |
| Four-target value/timing module | `blm_v4/peak_value_model.py` | Committed + uncommitted rewrite (test failing); EXPERIMENTAL, AWAITING_QA |
| API wiring | `blm_v4/api.py::_peak_value_prediction` | Uncommitted change; not verified this session |

### B. High-confidence opportunity engine

| Component | Location | State |
|---|---|---|
| Anticipatory opportunity package | `blm_v4/anticipatory_opportunity/` (`data_loader`, `features`, `labels`, `calibration`, `train`, `forecast_snapshot`) | Scaffold complete, bounded train exists |
| Opportunity engine v1 artefacts | `ml/models/opportunity_engine_v1/` (6 LightGBM `.txt`: peak/min event, magnitude, timing; 2 calibrators; metadata) | Trained on **50 games**, 3,155 examples; no evaluation report |
| Tests | `tests/anticipatory_opportunity/` (19 tests) | 19 passed |
| High-confidence v1 (EC2 run) | branch `research/high-confidence-opportunity-v1-ec2` commit `dfdb407` | RESEARCH ONLY, branch not merged |
| High-confidence v2 | not found in this checkout | MISSING / not consolidated |
| Backtest / selective intelligence / historical discovery | `docs/analysis/BLM_*` status notes | NOT STARTED |

### C. BLM statistical intelligence

| Concept | Implementation | State |
|---|---|---|
| Pace realism / projection | `blm_v4/projection.py`, `blm_v4/live_analytics/pace.py`, `pace_projector.py` | Operational code |
| Under alert (production rule) | `blm_v4/live_analytics/under_alert.py` — progress ≥ 75 and required > league_avg × 1.04 | Operational |
| Line movement anomalies | `blm_v4/deviation.py`, `deviation_analysis.py`, `trends.py`, scripts z-score/CLV | Research scripts |
| Trap Meter signals | `blm_v4/api.py::_detect_signals` — 7 signals (dead_market, false_momentum, bull_trap, bear_trap, reverse_bull_trap, late_trap, sharp_trap) | Descriptive only, gates nothing |
| Q3 Trap | Not a code term; Q3 leg exists as `q3_ratio` in fingerprints | Naming mismatch |
| Reverse Bull Trap | `reverse_bull_trap` signal | Implemented (descriptive) |
| Fingerprints C1,C2,C3,C5,R2 | `blm_v4/live_analytics/under_fingerprints.py`, `fingerprint_c5.py` | Authorized enrichment layer, gates nothing |
| Injury / rotation volatility | No implementation found | MISSING |
| Blowout distortion | No implementation found (doc mentions only) | MISSING |
| Team-total mismatch | No implementation found | MISSING |
| Weights / betting config | `blm_betting.db::betting_config` (20 rows: unit_price 2.0, auto_betting_enabled true, cohort mode STRENGTH) | PRESERVED untouched |

### D. Knowledge and LLM infrastructure

| Component | Location | State |
|---|---|---|
| FTS5 repo RAG | `rag/blm_context.db` (456 files, 21,404 chunks, 115 commits, 53 schemas), `build_context.py`, `query_context.py` | Operational tooling, dependency-free |
| Curated knowledge pack | `docs/rag/` (14 numbered topic docs + contradictions + decisions) | Documentation |
| LLM/training spec | `docs/BLM_MODEL_SPEC.md`, `ml/concepts/*.yaml`, `ml/datasets/*.jsonl`, `ml/training/*` | SCAFFOLDING ONLY; no fine-tuning |
| Second-half peak knowledge layer / comparable-game retriever | branch `research/blm-3b-specialist` (84d1519, 3b711bf) | RESEARCH ONLY on branch |
| Best UNDER V3 reasoner | `/home/ubuntu/blm/ml/best_under_v3/qwen_reasoner.py` (outside repo) | RESEARCH, outside git |
| Ollama models | EC2 only (`blm-expert`, `qwen2.5-coder:7b`, `qwen2.5:0.5b`); 5.1 tok/s on EC2 CPU | No GPU; no local model |

## 5. Databases (summary; detail in `BLM_DATABASE_INVENTORY.md`)

10 active SQLite databases plus backups. Sizes: `blm_pokerbet.db` 70.2 GB
(torn), `blm_metrics_clean.db` 17.8 GB, `blm_ts.db` 590 MB, `blm.db` 210 MB,
`rag/blm_context.db` 78 MB, `blm_metrics_clean.db.live_analytics.db` 12.5 MB,
`blm_betting.db` 3.0 MB, `blm_auth.db` 0.5 MB, `blm_historical.db` 140 KB
(empty), `blm_v2.db` 24 KB (empty), `blm_metrics.db` 0 bytes.

## 6. Documentation anomalies found

- `docs/analysis/PEAK_RUNMIN_TECHNICAL_AUDIT_HANDOVER_2026-12-24.md` is
  **16,238 NUL bytes** — corrupt, unreadable.
- `docs/analysis/BLM_90_DAY_WINDOW_COUNTS.md` was missing at inventory time;
  written 2026-12-29 as part of the consolidation (`69,179` window games).
- `docs/analysis/PEAK_70_80_V1_REPORT.md` lists ONNX at
  `ml/models/peak_70_80_v1/lightgbm.onnx`; actual location is
  `data/peak_70_80_v1/models/lightgbm.onnx`.
- `deploy/*.service` reference `User=gdi` / `/home/gdi/BLM` — stale.
- Several `docs/analysis/BLM_*` documents describe EC2 paths
  (`/home/ubuntu/blm`, `/srv/blm/data`) that do not exist on this host.
- `STATUS.md` is 9,683 lines and carries many stale entries; newest-first.

## 7. What this inventory did not do

- No EC2 access (SSH timeout).
- No database writes, no service start/stop, no retraining.
- No change to any existing model, config, test or betting rule.
