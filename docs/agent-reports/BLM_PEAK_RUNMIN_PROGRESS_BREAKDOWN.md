# BLM Peak / Running-Minimum — Progress Breakdown

**Date:** 2026-12-20
**Branch:** `fix/persistence-drop-window-2026-11-23`
**Base HEAD before this report:** `cbebee0` (prior reports: `672a80c`, `6bf8880`, `a0497c5`)
**Repository path:** `/home/ubuntu/BLM`
**Source rule:** every claim below comes from files, tests, reports or read-only checks
in this repository. Where something was not measured, it is marked as such.
**Scope:** assessment only. No development cycle started. No code, model, dataset,
service or boot setting was changed for this report.

---

## 1. What has been done?

### 1.1 Short answer

Two research versions of the Peak / Running-Minimum feature exist: **C0001 (v1)** and
**C0002 (v2)**. Both are small statistical models trained on samples of historical
games. Both have tests, model files and reports. Both are **not approved** and **not used
in production**. Nothing runs live yet.

### 1.2 Scripts created

| Script | Commit | What it does |
|---|---|---|
| `scripts/peak_runmin_research.py` | `a2eba4d` | v1 research pipeline. Reads `blm_metrics_clean.db` read-only. Replays each game's rows in time order. Builds causal features at decision checkpoints (progress deciles 10–90). Makes v1 labels on `live_total_line`: `peak_done`, `runmin_done`, `peak_band`, `runmin_band`. Splits games chronologically 70/15/15. Trains standardised logistic-regression models with numpy. Writes metrics and model cards. |
| `scripts/peak_runmin_research_v2.py` | `bd9dbb1` | v2 research pipeline. Reuses v1 labels. Adds value bands for game-wide and forward peak/min lines, movement bands, signed delta regressions with residual intervals, and price-aware entry screening. Writes model files, metadata and report. |

**Uncommitted draft (not part of v1/v2, not approved):**
`blm_v4/peak_model.py`, `scripts/train_peak_done_model.py`,
`scripts/train_peak_band_model.py`, `scripts/peak_*_2026_12_17.py`, and four model JSON
files `ml/models/peak_done_logreg.json`, `peak_band_logreg.json`,
`running_min_done_logreg.json`, `running_min_band_logreg.json`. It also has an
uncommitted API wiring in `blm_v4/api.py`. It uses a random split, has no baselines and
no tests. It is superseded and left untouched.

### 1.3 Model files created

**`ml/models/peak_runmin_v1/`** — 4 model JSON + metadata + model card:

| File | Target |
|---|---|
| `peak_done.json` | Probability the peak of `live_total_line` has already happened |
| `runmin_done.json` | Probability the running minimum has already happened |
| `peak_band.json` | 10-class progress-decile band (0–9) of the game peak |
| `runmin_band.json` | 10-class progress-decile band (0–9) of the game running minimum |
| `metadata.json` | Features, split sizes, train/test metrics, calibration, baselines |
| `MODEL_CARD.md` | Version, limits, QA state |

**`ml/models/peak_runmin_v2/`** — 8 model JSON + metadata + model card = 10 files:

| File | Target |
|---|---|
| `game_peak_value_band.json` | 10-class band of the game-wide maximum line value |
| `game_min_value_band.json` | 10-class band of the game-wide minimum line value |
| `future_peak_value_band.json` | 10-class band of the future maximum from decision row to end |
| `future_min_value_band.json` | 10-class band of the future minimum from decision row to end |
| `future_peak_delta_band.json` | 5-class movement-magnitude band for peak |
| `future_runmin_delta_band.json` | 5-class movement-magnitude band for minimum |
| `future_peak_delta.json` | Signed regression: future peak minus current line |
| `future_min_delta.json` | Signed regression: future minimum minus current line; residual quantile intervals |
| `metadata.json` | Value-band edges, all test metrics, per-classification results, entry screening |
| `MODEL_CARD.md` | Version and limits |

### 1.4 Features used

All models use the same 10 causal features, from rows up to the decision row only:
`progress_pct`, `live_total_line`, `olv`, `running_max`, `running_min`, `pace_gap`,
`projected_final_total`, `fair_total`, `peak_minus_olv`, `live_minus_olv`.
Target series is the market live total line (`live_total_line`), not the score and not
the projected final total. Terminal rows and rows with a NULL line are excluded.

### 1.5 What was actually tested

- **Tests run 2026-12-20:**
  `BLM_ALLOW_HEAVY_TESTS=1 python3 -m pytest tests/test_peak_runmin_research_2026_12_18.py tests/test_peak_runmin_research_v2_2026_12_18.py -q`
  → **23 passed in 0.75 s** (9 v1 + 14 v2).
- v1 tests cover: progress band floor/clamp, tie keeps earliest extremum, causal
  features (no future rows), tie counts as done, terminal/NULL exclusion, chronological
  split has no game overlap, metric helpers.
- v2 tests cover: movement-band edges, quantile value edges, forward extrema, game-wide
  value-band inputs, split, regression/multiclass metrics, entry-research smoke test.
- Full test suite was **not** run: host is slow and the recorded baseline is 4
  pre-existing failures (AGENTS §5.3).

### 1.6 Model accuracy results (held-out test)

**v1 (C0001)** — test set 1,689 games / 13,939 rows:

| Target | Model | Progress-only baseline | Read |
|---|---|---|---|
| `peak_done` | AUC 0.8465, acc 0.7635, Brier 0.1597 | AUC 0.7688, acc 0.6966, Brier 0.1957 | Good gain |
| `runmin_done` | AUC 0.8325, acc 0.7550, Brier 0.1658 | AUC 0.7657, acc 0.6945, Brier 0.1969 | Good gain |
| `peak_band` | acc 0.1726, within-1 0.5050 | acc 0.1123, within-1 0.3423 | Weak |
| `runmin_band` | acc 0.1827, within-1 0.4985 | acc 0.1123, within-1 0.3310 | Weak |

Per class: BETUAL_NBA 13,691 rows; CYBER_2K26 248 rows. No per-competition (five
Betual leagues) breakdown was made.

**v2 (C0002)** — test set 567 games / 4,637 rows:

| Target | Model | Baseline / note |
|---|---|---|
| `game_peak_value_band` | acc 0.5320, within-1 0.9500 | progress-only acc 0.1210 |
| `game_min_value_band` | acc 0.5243, within-1 0.9388 | progress-only acc 0.0869 |
| `future_peak_value_band` | acc 0.5387, within-1 0.9336 | progress-only acc 0.1264 |
| `future_min_value_band` | acc 0.5197, within-1 0.9271 | progress-only acc 0.1225 |
| `future_peak_delta_band` | acc 0.4309, within-1 0.6828 | progress-only 0.4283 / 0.6685 — no real gain |
| `future_runmin_delta_band` | acc 0.4276, within-1 0.6862 | progress-only 0.4253 / 0.6795 — no real gain |
| `future_peak_delta` | MAE 4.048, RMSE 5.194, corr 0.4289, 80% coverage 0.7887 | — |
| `future_min_delta` | MAE 3.865, RMSE 5.062, corr 0.4233, 80% coverage 0.7861 | — |

**Entry research (screening only):** 927 OVER candidates (settled n=182, win 0.467, mean
price 1.86, break-even 0.5422) and 927 UNDER candidates (settled n=179, win 0.525, mean
price 1.863, break-even 0.5413). Both are below break-even. No profit claim is possible.

### 1.7 Data used and counts

- Inventory in v2 report (2026-12-18): `clean_games` **87,872**; games with
  `final_total` **162**; `BETUAL_NBA` **84,397**, `CYBER_2K26` **3,475**.
- v1 sample: **11,251 games** (from limit 12,000, seed 42), **84,725 examples**;
  split games 7,875 / 1,687 / 1,689; rows 57,970 / 12,816 / 13,939.
- v2 sample: **3,774 games** (limit 4,000, seed 42), **28,176 examples**; split games
  2,641 / 566 / 567; rows 19,177 / 4,362 / 4,637.
- `clean_observations` latest rowid: 14,092,480 (2026-12-20 freshness audit). Prior
  `clean_projections` estimate: ~11.53M rows (2026-12-17 audit). A fresh `COUNT(*)`
  could not finish in 90 s this session because the disk is slow.
- `blm_pokerbet.db`: `games` 74,598; `snapshots` 617,363 (2026-12-17) and 640,294 by
  `COUNT(*)` (2026-12-20 audit); `market_observations` 1,408,271; `game_results` 71,969.
- Latest live snapshot: 2026-12-18T09:42:39Z. Data is stale.

### 1.8 What has passed and what awaits QA

- **Passed (engineering tests only):** 23 targeted tests pass.
- **Not passed / awaiting QA:** C0001 and C0002 are both **AWAITING_QA**. No written
  independent QA verdict exists. No model is promoted. Milestones P0–P9 are not accepted
  (P0 IN_PROGRESS; P1–P9 NOT_STARTED). The two previous documents
  (`BLM_PEAK_RUNMIN_STATUS_AND_READINESS_2026-12-20.md`,
  `BLM_PEAK_RUNMIN_ALIGNMENT_2026-12-20.md`) are assessments, not QA approvals.

---

## 2. What still needs to be done?

### 2.1 Essential work (needed before a first working operational version)

| # | Task | Why it is necessary |
|---|---|---|
| E1 | Free disk space on the production laptop (currently 6.3 GB free, 98% used) | Without space we cannot repair databases, build full datasets, or back up safely |
| E2 | Repair/rebuild torn `blm_pokerbet.db` (62 GB; needs ≥62 GB free) | Column scans fail; live data and results cannot be trusted while it is torn |
| E3 | Restore `blm-server` and `blm-collector` user services (currently disabled/inactive; port 2262 down) | The feature needs a live data feed and API host |
| E4 | Repair result/settlement input: only 162 of 87,872 games have `final_total`; verify the authoritative results feed | Predictions cannot be scored against real outcomes without verified results |
| E5 | Full-population data audit and coverage report (raw/unique/eligible/excluded/coverage/results) | v1/v2 used small samples; we need to know the real dataset and its gaps |
| E6 | Run the research standard: per-`competition_slug` profiles, league-specific vs pooled vs hierarchical comparison, chronological walk-forward splits, untouched holdout | Current work only splits by `classification` and uses one 70/15/15 split; AGENTS §5.4 requires cutting by competition, not just classification |
| E7 | Rebuild labels/features per the standard (eligibility, quarantine, stale quotes, versioning) and reproduce v1/v2 on full data | Need a fair baseline on the real data before improving |
| E8 | Commit a tested, fail-closed prediction endpoint using the approved models (not the superseded draft) | Nothing in production can use the models yet |
| E9 | Add immutable prediction log (ID, game, time, checkpoint, line, prices, outputs, model/data version) | The system must record every prediction |
| E10 | Add automatic outcome reconciliation and accuracy metrics | The system must compare predictions with actual outcomes |
| E11 | Independent QA PASS for exact commits/models/datasets; owner approval | The plan forbids promotion without independent QA and owner sign-off |
| E12 | Shadow run for at least 2–4 weeks with live predictions and logged outcomes | Proves reliability and accuracy on unseen live data before use |

### 2.2 Unfinished features and technical problems

- Weak timing-band models (within-1 ≈0.50) and movement-band models (no gain over simple
  baseline). Regression error is about 4 points with ~79% coverage on 80% intervals.
- Only 10 basic features. Protocol-allowed features are missing: lagged line values,
  rolling slope/velocity/acceleration, volatility/range, market age/staleness, game
  clock/period/score state, competition priors.
- No line-chart diagnostics (protocol §5): none exist for peak/run-min.
- No per-league analysis (five Betual competitions: EuroLeague, NBA, TBSL, KBL, CBA; plus
  Cyber 2K26). `BETUAL_NBA` is one classification for all five Betual leagues.
- Entry research is a screen, not an executable policy test (no full latency, limits,
  void, missing-price handling; settled rows only ~180 per side).
- No calendar-independent certainty: a new method or feature needs pre-registered tests.
- Production draft in `blm_v4/api.py` + `blm_v4/peak_model.py` is uncommitted, untested,
  uses a random split, and references untracked old model files. It must not be used.
- No prediction log, no feedback engine, no dashboard, no retraining job, no drift
  monitor, no backup/restore test for the databases.
- Current tests are unit-level only; no integration test runs the full pipeline on a full
  database or a live server.

### 2.3 Things blocking progress right now

| Blocker | Evidence |
|---|---|
| Disk almost full | `/` 233 GB, 215 GB used, 6.3 GB free (98%) |
| Torn live DB | `blm_pokerbet.db` 62 GB; column scans raise malformed |
| Live pipeline down | `blm-server` and `blm-collector` user units inactive; port 2262 not listening |
| Results missing | `final_total` populated for 162 games; latest snapshot 2026-12-18T09:42:39Z |
| Independent QA unavailable | No DeepSeek credential or verdict recorded |
| Target compute absent | 16-vCPU host does not exist; AWS quota request `CASE_OPENED`; no GPU |
| Local LLM too slow | `qwen2.5:7b` measured 0.79 tok/s generation on this laptop |
| No production wiring | Only an unapproved uncommitted draft exists |

### 2.4 Future improvements (after the first operational version)

- Better models (richer causal features, calibrated probabilities, richer uncertainty,
  per-league/hierarchical modelling, walk-forward retraining).
- Separate executable entry-policy testing and monitoring against real prices/odds.
- Line-chart diagnostic tooling and a research dashboard.
- LLM-assisted error analysis, RAG/tool access, and (with a GPU host and approval)
  distillation/fine-tuning of the specialist language model.
- Automated challenger retraining, champion/challenger comparison dashboards, drift
  alerts, and deeper monitoring/backup automation.
- Cross-league transfer research once league samples are adequate.

---

## 3. What is happening with the AI model?

### 3.1 Installed on this machine (local laptop)

| Item | Fact |
|---|---|
| Runtime | Ollama 0.40.23 installed at `/usr/local/bin/ollama`; service active/enabled; listens on 127.0.0.1:11434 |
| Models | `qwen2.5:7b` and `qwen2.5:0.5b` |
| 7B details | Qwen2 architecture; 7.6B parameters; Q4_K_M quantisation; 4.68 GB; context 32768; completion + tools capability |
| 0.5B details | Qwen2; 494.03M parameters; Q4_K_M; 0.4 GB; context 32768 |
| Running? | The Ollama service is running, but **no model is loaded** right now (`ollama ps` is empty). |
| Speed | Earlier same-day measurement: cold load 184.1 s; prompt 1.53 tokens/s; generation 0.79 tokens/s; 214 s for a 4-token answer. Not usable for research on this host. |
| Access to repo/data | The model itself cannot read files or databases. No tool/RAG bridge is wired to Ollama. `rag/blm_context.db` (77 MB, built 2026-09-26) exists but is not connected. |

On the staging EC2, Ollama is active and holds `blm-expert:latest` (BLM-tuned 7B, 4.7 GB),
`qwen2.5-coder:7b` (4.7 GB) and `qwen2.5:0.5b` (397 MB). The exact quantisation of
`blm-expert` was not re-checked this session.

### 3.2 Purpose and capabilities

The language model is a **research assistant**, not the forecaster. It can assist with
reading reports, summarising, drafting code/docs, critiquing hypotheses and analysing
error categories if a controlled tool layer is built. It does not compute the Peak / Run-Min
probabilities. The protocol only allows validated, provenance-backed findings to enter
distillation/training; no self-modification.

### 3.3 Is DeepSeek using it?

No. In this session the development agent works through shell/tool calls, not through the
local Ollama model. No DeepSeek API credential is configured here. Nothing in the
repository automatically calls Ollama for Peak/Run-Min research. `blm_v4/peak_model.py`
(the unapproved draft) loads JSON models and does not call an LLM.

### 3.4 How specialised Peak / Running-Minimum models will be developed, trained, evaluated

1. Audit data and coverage; define eligible games and versioned labels.
2. Build event-time replay datasets with causal features only.
3. Train statistical models (logistic/softmax classification for done probabilities,
   timing/value/movement bands; linear regression for signed deltas with residual
   quantiles) on training partitions only.
4. Select using validation data; test once on the untouched chronological holdout.
5. Measure accuracy, AUC, Brier, calibration, band within-1, MAE/RMSE, coverage, and
   per-competition results against simple baselines.
6. Submit exact code/data/model versions to independent QA; only PASS plus owner approval
   allows promotion.
7. Keep the champion and all failed candidates; build challengers from documented error
   categories.

This is classical statistical training on tabular data, not language-model training.

### 3.5 Continuous learning / self-correction

**Not implemented.** Only a proposed architecture exists
(`docs/architecture/BLM_AUTONOMOUS_AI_ARCHITECTURE.md`). There is no live prediction log,
no automatic outcome reconciliation, no error-driven retraining, and no
champion/challenger automation. No self-correction or automatic promotion exists (and
none is authorised).

---

## 4. What is happening with the infrastructure?

### 4.1 Actual machine being used

`portable-ubuntu` is a **bare-metal HP EliteBook 820 G2 laptop**, not an AWS EC2
instance. `systemd-detect-virt` returns `none`; the AWS metadata service does not answer.
It is the machine that holds the repository at `/home/ubuntu/BLM` and the primary BLM
databases. The directive's `2424` workspace does not exist.

| Resource | Measured |
|---|---|
| CPU | Intel Core i7-5600U, 2 cores / 4 threads @ 2.60 GHz |
| RAM | 15 GiB total (~8.5 GiB available), 11 GiB swap |
| GPU / VRAM | None usable. Intel HD Graphics 5500 only; `nvidia-smi` fails; no `/dev/nvidia*` |
| Disk | `/dev/sda3` 233 GB, 215 GB used, **6.3 GB free (98%)** |
| OS | Ubuntu 24.04.5 LTS, kernel 6.8.0-155-generic |
| Load | Load average was 5–14 during audits (4 logical CPUs) |

### 4.2 AWS EC2 environment — exists and is accessible

Verified via AWS CLI (profile `capetown`, region `af-south-1`) and SSM:

| Item | `blm-stage-cpt` | `blm-windows-t3-medium` |
|---|---|---|
| Instance ID | `i-0d6c4d01114f52bf4` | `i-08829344dcbd17e0c` |
| Type | t3.2xlarge — 8 vCPU, ~30 GiB RAM (32 GB nominal) | t3.medium — 2 vCPU, 4 GB |
| State | running | running (legacy; do not terminate) |
| AZ / launch | af-south-1a, 2026-12-17 | af-south-1a, 2026-12-15 |
| OS | Ubuntu 24.04.5 LTS | Windows |
| GPU / VRAM | None | None |
| Storage | 200 GB gp3 encrypted; root 29 GB, 85% used, 4.3 GB free; `/srv/blm/data` 167 GB, 4% used, 160 GB free | 50 GB gp3 unencrypted |
| IAM / SSM | `blm-stage-s3-profile` (S3 + SSM); SSM Online | no instance profile |

- The intended 16-vCPU/32–64 GB host **does not exist**. Account vCPU quota is 16;
  10 are used (8 + 2). Increase request
  `98f46ca161554b3baab81f7970a2b141cZKf18eM` (`L-1216C47A`, desired 48) is
  **CASE_OPENED**.
- No CloudWatch alarms and no AWS Backup plans were found.
- Staging is a staging host (tag `staging-no-betting`), not a production collector or
  betting authority.
- No GPU anywhere, so LLM training/fine-tuning is not available on either host.

### 4.3 Running services and databases

**Local laptop:**
- `ollama.service`: active/enabled (no model loaded).
- `blm-server.service` and `blm-collector.service`: user units **disabled and inactive**;
  port 2262 is not listening. Latest `blm_pokerbet.db` snapshot: 2026-12-18T09:42:39Z.
- `blm_metrics_clean.db`: 16 GB; healthy sidecar table for clean metrics;
  `clean_observations` latest rowid 14,092,480 (2026-12-20 freshness audit).
- `blm_pokerbet.db`: 62 GB; **torn** (column scans raise malformed). Latest raw snapshot
  2026-12-18T09:42:39Z.

**Staging EC2:** `ollama.service` active; `blm-stage.service` active (dashboard/API only,
no collector, betting authority off). `/srv/blm/data` contains `blm.db`,
`blm_betting.db`, `blm_historical.db`, `blm_metrics_clean.db` (+ WAL/SHM); no production
writer verified.

### 4.4 Infrastructure work that remains

- Free ≥25 GB (ideally ≥62 GB for the DB rebuild) on the production laptop; reclaim
  candidates were listed read-only in `docs/analysis/EC2_RECLAIM_PLAN_2026-12-20.md`
  (≈25–35 GB usable) but **nothing has been deleted**.
- Repair/rebuild the torn DB; verify backup and restore.
- Restore the collector/server with operator authorization (runbook exists:
  `docs/analysis/EC2_SERVICE_RECREATE_RUNBOOK_2026-12-20.md`, not executed). It warns
  that starting the server arms live betting (current config has `auto_betting_enabled`
  and live submit flags) — this is operator-gated.
- Decide compute: use staging or provision a new host when quota allows; migrate only
  after a verified backup/restore test.
- Configure monitoring alarms, metrics, and backups; test recovery.
- Decide where `blm-expert` / LLM inference runs (staging now) and whether an LLM
  tool/RAG layer is built.

---

## 5. What does completion look like?

A finished working system must:

1. **Predict when the market total peaks.** For each live game checkpoint, output the
   probability the peak is near/done and a timing estimate/band (currently a progress
   decile band 0–9; later a calibrated time window).
2. **Predict when the market total reaches its minimum.** Same outputs for the running
   minimum (`runmin_done`, `runmin_band`).
3. **Predict the numerical peak and minimum values.** Output value bands and/or estimated
   forward extreme with an uncertainty interval, plus expected movement magnitude.
4. **Measure its own prediction accuracy against actual outcomes.** Every prediction is
   stored immutably; the system reconciles it with the verified final result and stores
   accuracy, calibration, band error, MAE/RMSE and segment metrics.
5. **Use historical and live data to improve.** Error analysis drives versioned
   challenger models trained on approved data; better challengers pass independent QA and
   owner approval; the champion is kept if no challenger passes.
6. **Run reliably around the clock.** Supervised services, restart policy, health checks,
   monitoring, backups, and resource isolation from collection; predictions and
   reconciliations continue without manual clicks.

**Measured acceptance for the first version (proposed for owner agreement):**
- ≥99% service availability over 30 consecutive days; ≥95% of eligible checkpoints
  have a stored prediction; ≥95% of available outcomes reconciled within one day.
- Beats simple baselines and the current champion on pre-declared metrics on an untouched
  chronological holdout; calibration and uncertainty reported; no data leakage.
- Independent QA PASS for exact commit/dataset/model versions; owner written approval.
- No betting execution, stake or signal change by this feature without separate approval.

---

## 6. How close are we?

### 6.1 What is complete
- v1 and v2 research scripts, labels, model artefacts, reports and 23 passing tests.
- A written cross-league research standard and a proposed autonomous-AI architecture.
- Verified read-only audits of local host, AWS EC2, database state and model runtime.
- Staging EC2 serves Ollama with `blm-expert`; local Ollama is installed and active.

### 6.2 What is partially complete
- Timing targets: binary done models good (AUC ≈0.83–0.85); band models weak (~0.17–0.18
  exact, ~0.50 within-1).
- Value/magnitude targets: value bands moderate-good (~0.52–0.54 exact, ~0.93–0.95
  within-1 on bounded sample); movement bands no better than simple baseline; regression
  MAE ≈4 points with ~79% coverage on 80% intervals.
- Entry screening: implemented as research on sparse settled rows; below break-even;
  not an executable policy evaluation.
- Validation: single chronological split; no walk-forward, no per-competition analysis.
- Existing draft production wiring: uncommitted, untested, superseded; not usable.

### 6.3 What has not started
- Full-population coverage audit and dataset manifests.
- Per-league profiles, transfer testing, pooled/hierarchical comparison.
- Line-chart diagnostics and robust causal features beyond the 10 used.
- Immutable prediction log, outcome feedback engine, dashboard, drift monitoring.
- Committed production endpoint and service integration.
- Automated challenger training and champion/challenger cycle.
- Independent QA for any Peak/Run-Min artefact.
- LLM tool/RAG bridge and LLM fine-tuning/distillation.
- Monitoring alarms, backup plans, restore test.

### 6.4 Remaining critical tasks
1. Owner decisions and actions on storage, torn DB repair, and server/collector restore.
2. Restore verified results/settlement flow so predictions can be scored.
3. Full-population data/coverage audit and standard-compliant walk-forward, per-league
   validation.
4. Independent QA appointment/credential and PASS on exact artefacts.
5. Target compute/quota and monitoring/backups.
6. Production endpoint, immutable logging, reconciliation, shadow operation, owner approval.

### 6.5 Required for the first working operational version (shadow only)
- Healthy databases with backup/restore proof.
- Running collector and prediction service with supervision.
- Full-population validated models with baseline improvement and acceptable calibration.
- Immutable prediction log and automatic outcome reconciliation.
- Independent QA PASS and owner approval to run in shadow.
- 2–4 weeks of stable shadow predictions without manual intervention.

### 6.6 Improvements after the first version is running
- Stronger timing/value models, extra causal features, calibrated probabilities,
  per-league/hierarchical models, and walk-forward retraining.
- Executable entry-policy evaluation with realistic prices, latency, limits and voids.
- LLM-assisted error analysis, RAG/tool access, distillation with provenance.
- Automated challengers, dashboards, drift alerts, richer monitoring and backups.
- Cross-league transfer research and any later decision-support or betting integration
  (separate approval required).

### 6.7 Honest bottom line
We have a tested **research prototype on bounded samples**. We do **not** have a working
operational prediction system. Zero production gates are fully met. The estimate in the
prior readiness report remains: likely **6–8 weeks after the hard blockers are cleared**,
including a 2–4 week shadow window; that is an estimate, not a measured date. No further
modelling should start before the data, service, QA and compute blockers are resolved.

---

## 8. EC2 model and generation speed (measured 2026-12-20)

### 8.1 What is actually running

**Active AWS EC2 instance:** yes.

| Item | Fact |
|---|---|
| Instance | `i-0d6c4d01114f52bf4` (`blm-stage-cpt`), af-south-1a, running |
| Type | t3.2xlarge |
| CPU | 8 vCPU, Intel Xeon Platinum 8259CL @ 2.50 GHz |
| RAM | 30 GiB usable (32 GiB nominal); 29 GiB available before benchmark |
| GPU / VRAM | **None** (`nvidia-smi` not present) |
| OS | Ubuntu 24.04.5 LTS |
| Storage | 200 GB gp3 encrypted; root 29 GB, 85% used, 4.3 GB free; `/srv/blm/data` 167 GB, 5.6 GB used, 160 GB free |
| Ollama | **Installed and running** — version 0.40.23, systemd service active/enabled |
| Installed models | `blm-expert:latest` — 7.6B, **Q4_K_M**, 4.68 GB; `qwen2.5-coder:7b` — 7.6B, **Q4_K_M**, 4.68 GB; `qwen2.5:0.5b` — 494.03M, **Q4_K_M**, 0.4 GB |
| Model running at rest? | Before the benchmark `api/ps` was **empty** — no model was loaded. Models are served on EC2 when a request arrives. The benchmark requests were sent to EC2's local Ollama API over SSM and executed on EC2. After the benchmark two models were held loaded (keep-alive). |
| Legacy instance | `i-08829344dcbd17e0c` (`blm-windows-t3-medium`) t3.2xlarge? No — t3.medium, 2 vCPU, 4 GB RAM, Windows, running; no BLM Ollama observed |

**Local laptop is separate:** `portable-ubuntu` (HP EliteBook 820 G2, 4 threads, 15 GiB RAM, no GPU)
has Ollama active with `qwen2.5:7b` and `qwen2.5:0.5b`. Earlier measurement: cold load
184.1 s, prompt 1.53 tok/s, generation **0.79 tok/s**. It is not the EC2 host.

**No model is continuously busy on EC2.** Ollama is running 24/7 and the models are
installed, but the machine only runs inference when called.

### 8.2 Actual benchmark — method

- Hardware: staging EC2 t3.2xlarge (8 vCPU Xeon Platinum 8259CL, 30 GiB RAM, **no GPU**),
  Ollama 0.40.23.
- Method: direct `POST http://127.0.0.1:11434/api/generate` with `stream=false`,
  `temperature=0`, `num_ctx` 4096 or 8192, and `num_predict` 32–220. Metrics are taken
  from Ollama's own `eval_count` / `eval_duration`, `prompt_eval_count` /
  `prompt_eval_duration`, `load_duration` and `total_duration`.
- Date: 2026-12-20, via AWS SSM read-only shell command.

| Model (quant) | Prompt / task | Ctx | Prompt tokens | Prompt speed | Generated tokens | Generation speed | Wall time | Notes |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `blm-expert:latest` (7.6B, Q4_K_M) | short Python function | 4096 | 344 | 26.35 tok/s | 16 | **6.07 tok/s** | 23.09 s | cold; load 7.39 s |
| `blm-expert:latest` (same) | same prompt, warm | 4096 | 344 | 1980 tok/s | 16 | **5.06 tok/s** | 3.34 s | load ~0 |
| `blm-expert:latest` (same) | 180-word explanation | 8192 | 364 | 22.45 tok/s | 220 | **5.09 tok/s** | 67.06 s | load 7.59 s |
| `qwen2.5-coder:7b` (7.6B, Q4_K_M) | short Python function | 4096 | 44 | 15.62 tok/s | 16 | **5.60 tok/s** | 5.77 s | load 0.07 s |
| `qwen2.5:0.5b` (494M, Q4_K_M) | short Python function | 4096 | 44 | 122.22 tok/s | 128 | **46.07 tok/s** | 6.03 s | load 2.89 s |

**Memory:** during/after generation Ollama reported `blm-expert:latest` using about
**5.07–5.47 GB system RAM** and **0 GB VRAM** (CPU-only); `qwen2.5:0.5b` about 0.49 GB
RAM. There is no GPU memory on the host.

**Can it sustain 20 tokens per second?**
- `blm-expert` 7B: **No** — ~5.1 tok/s, consistently below 20.
- `qwen2.5-coder:7b`: **No** — ~5.6 tok/s.
- `qwen2.5:0.5b`: **Yes** — 46.1 tok/s, but 494M parameters is far too small for
  serious coding/research work.
- Local laptop: **No** — 0.79 tok/s.

### 8.3 Model and hardware comparison for ≥20 tokens per second

Estimated requirements assume Q4_K_M weights plus KV cache/context overhead. Only the
t3.2xlarge CPU numbers are measured; GPU speeds and non-installed models are **estimates**
and must be verified on the chosen host before relying on them.

| Option | Params / quant | Weights | Est. RAM / VRAM | Est. speed | Hardware | EC2 cost (af-south-1 on-demand) | Verdict |
|---|---|---:|---|---|---|---|---|
| `qwen2.5:0.5b` | 494M Q4_K_M | 0.4 GB | ~0.5–1 GB RAM | **46 tok/s measured** (t3.2xlarge CPU) | current t3.2xlarge | $0.4339/hr ≈ **$317/mo** | Meets speed, too weak for coding/research |
| Small coder 1.5B Q4_K_M (e.g. Qwen2.5-Coder-1.5B) | 1.5B Q4_K_M | ~1.0 GB | ~1–2 GB RAM/VRAM | est. 15–25 tok/s on 8 CPU cores | current t3.2xlarge | existing | Maybe ~20 tok/s on CPU; limited capability; **not installed or measured** |
| `qwen2.5-coder:7b` | 7.6B Q4_K_M | 4.68 GB | ~6–8 GB RAM/VRAM at 4k–16k ctx | **5.6 tok/s measured** on t3.2xlarge CPU; est. 35–50+ tok/s on T4 GPU (unverified) | current t3.2xlarge / suggested g4dn.xlarge | $0.4339/hr now; g4dn.xlarge $0.698/hr ≈ **$510/mo** | Best practical coding assistant; needs GPU for 20+ tok/s |
| `blm-expert:latest` | 7.6B Q4_K_M | 4.68 GB | ~5.5 GB RAM measured CPU; ~6–8 GB VRAM | **5.1 tok/s measured** CPU; est. 35–50 tok/s on T4 GPU (unverified) | current t3.2xlarge / suggested g4dn.xlarge | same as above | Best BLM-domain assistant; needs GPU for 20+ tok/s |
| 14B coder/chat Q4_K_M (e.g. Qwen2.5-Coder-14B) | 14B Q4_K_M | ~9 GB | ~10–12 GB VRAM | est. 15–25 tok/s on T4 16 GB (unverified) | g4dn.xlarge (16 GB VRAM) | ~$510/mo | Better quality but tighter VRAM and speed not guaranteed; not installed |

**Hardware configurations (all af-south-1 on-demand prices fetched from AWS Price List today):**

| Instance | vCPU / RAM | GPU / VRAM | Storage | Hourly | Monthly (730 h) | 7B Q4 speed |
|---|---|---|---|---:|---:|---|
| t3.2xlarge (current staging) | 8 / 32 GiB | none | 200 GB gp3 (current) | $0.4339 | **$316.75** | **5.1–5.6 tok/s measured** |
| m7i.4xlarge | 16 / 64 GiB | none | EBS extra | $1.0668 | $778.76 | est. ~10–11 tok/s CPU scaling; below 20 |
| c7i.8xlarge | 32 / 64 GiB | none | EBS extra | $1.9152 | $1,398.10 | est. ~15–22 tok/s; uncertain, not measured |
| **g4dn.xlarge (recommended)** | 4 / 16 GiB | 1× NVIDIA T4, **16 GB VRAM** | 125 GB local NVMe + EBS optional | $0.6980 | **$509.54** | est. ≥35–50 tok/s for 7B Q4; **needs post-provision benchmark** |
| g4dn.2xlarge | 8 / 32 GiB | 1× NVIDIA T4, 16 GB VRAM | 225 GB local NVMe | $0.9980 | $728.54 | Same GPU as xlarge; extra CPU/RAM headroom |

- **g4dn.xlarge is offered in af-south-1** (verified with `describe-instance-type-offerings`).
- Storage for the model is ~5 GB for 7B Q4; the base 125 GB NVMe on g4dn.xlarge is enough
  for model weights and logs, and an EBS volume can be added for data.
- **Cheaper CPU route does not reliably meet 20 tok/s.** m7i.4xlarge has twice the vCPU
  of staging but still costs more and likely reaches only ~10 tok/s for 7B Q4.
- **Smallest practical upgrade to reach ≥20 tok/s with a good 7B coding/BLM model:**
  **g4dn.xlarge in af-south-1** (1× T4 16 GB VRAM, 4 vCPU, 16 GiB RAM, ~$0.698/hr ≈
  $510/month on-demand) running `qwen2.5-coder:7b` and/or `blm-expert` (Q4_K_M, ~4.7 GB)
  with Ollama supervised by systemd. Increment over current staging is about $193/month.
  The GPU speed claim is an estimate; no GPU instance currently exists to measure it.
- **24/7 reliability:** the existing staging host already runs Ollama as an enabled
  systemd service with automatic restart. A GPU host must be configured the same way.
  Keeping a 7B Q4 model resident needs ~6–8 GB VRAM, well inside the 16 GB T4.
- **What is not done:** no instance was provisioned or resized; no model was installed;
  no GPU benchmark was run. Provisioning spend needs explicit owner approval.

**Recommendation:** approve **one g4dn.xlarge** (af-south-1) for 24/7 Ollama serving with
`qwen2.5-coder:7b` (coding) and `blm-expert` (BLM domain). Benchmark it immediately after
first boot with the same `/api/generate` script; accept it only if generation is ≥20
tok/s at context 8192. If VRAM or speed is insufficient, the next step is g4dn.2xlarge
(same GPU, more CPU/RAM) or a g5/A10G-class GPU if offered in-region. Keep the current
t3.2xlarge as fallback. For a strict 20 tok/s on CPU only, `qwen2.5:0.5b` is proven but
not capable enough for serious development.

---

## Evidence index

- Commits: `a2eba4d` + `ea42953` (C0001); `bd9dbb1` + `9579026` (C0002); prior reports
  `672a80c`, `6bf8880` (readiness), `a0497c5`, `cbebee0` (alignment).
- `scripts/peak_runmin_research.py`, `scripts/peak_runmin_research_v2.py`
- `tests/test_peak_runmin_research_2026_12_18.py`, `tests/test_peak_runmin_research_v2_2026_12_18.py`
- `ml/models/peak_runmin_v1/`, `ml/models/peak_runmin_v2/`
- `docs/analysis/PEAK_RUNMIN_RESEARCH_2026-12-18.md`,
  `docs/analysis/PEAK_RUNMIN_RESEARCH_V2_2026-12-18.md`
- `docs/analysis/PEAK_DISTRIBUTION_CROSS_LEAGUE_RESEARCH_STANDARD.md`
- `docs/BLM_EXPERT_PLAN.md`, `docs/BLM_CONTINUOUS_LEARNING_PROTOCOL.md`,
  `docs/BLM_MILESTONE_REGISTER.md`
- `docs/EC2_EXECUTION_AUDIT_2026-12-20.md`, `docs/analysis/EC2_UPGRADE_DISCOVERY_2026-12-17.md`
- `docs/analysis/REPO_RECOVERY_AND_REAUDIT_2026-12-17.md`
- `docs/analysis/CLEAN_OBSERVATIONS_FRESHNESS_2026-12-20.md`
- `docs/analysis/EC2_RECLAIM_PLAN_2026-12-20.md`,
  `docs/analysis/EC2_SERVICE_RECREATE_RUNBOOK_2026-12-20.md`
- `docs/architecture/BLM_AUTONOMOUS_AI_ARCHITECTURE.md` (proposed only)
- `docs/agent-reports/BLM_PEAK_RUNMIN_STATUS_AND_READINESS_2026-12-20.md`
- `docs/agent-reports/BLM_PEAK_RUNMIN_ALIGNMENT_2026-12-20.md`

**Assessment only.** No production change, no model training, no promotion. C0001 and
C0002 remain `AWAITING_QA`; P0–P9 are not accepted.
