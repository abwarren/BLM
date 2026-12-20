# BLM Peak / Running-Minimum — Project Alignment and Outstanding Work

**Date:** 2026-12-20 (SAST)
**Branch:** `fix/persistence-drop-window-2026-11-23`
**HEAD at start:** `6bf88808378e893ebb333c01d8e88bef0f40b22f` (`6bf8880`)
**Repository:** `/home/ubuntu/BLM` (the directive's `2424` workspace does not exist on this host)
**Method:** read-only inspection. No implementation cycle started. No code, model,
database, service or boot change.

**Purpose:** confirm that the developer agent and the project owner share the same
understanding of the Peak / Running-Minimum feature, what exists, what is missing,
who is responsible for what, and what "success" means.

**Prior report:** `docs/agent-reports/BLM_PEAK_RUNMIN_STATUS_AND_READINESS_2026-12-20.md`
(commits `672a80c`, `6bf8880`). This document adds the alignment answers (A–G)
required by the follow-up directive.

---

## A. What has been done?

### A.1 C0001 — v1 research cycle (timing targets)

| Item | Evidence |
|---|---|
| Implementation commit | `a2eba4d67be1171d1910f80b1ec7cca1e681882e` (`a2eba4d`, 2026-12-18 08:01 +0200) |
| STATUS commit | `ea42953` ("Record peak/running-min v1 continuation point in STATUS") |
| Script | `scripts/peak_runmin_research.py` (651 lines) |
| Tests | `tests/test_peak_runmin_research_2026_12_18.py` — 9 tests (label tie/clamp, causality/no future leakage, terminal/NULL exclusion, chronological split, metrics) |
| Model files | `ml/models/peak_runmin_v1/`: `peak_done.json`, `runmin_done.json`, `peak_band.json`, `runmin_band.json`, `metadata.json`, `MODEL_CARD.md` |
| Report | `docs/analysis/PEAK_RUNMIN_RESEARCH_2026-12-18.md` |
| Register | `docs/BLM_MILESTONE_REGISTER.md` C0001 → `AWAITING_QA` |
| Data source | `blm_metrics_clean.db` read-only (`clean_games`, `clean_projections`) |
| Sample | `clean_games` inventory 87,804 at the time; deterministic sample **11,251 games** (limit 12,000, seed 42); **84,725 decision-checkpoint examples** |
| Split | games 7,875 / 1,687 / 1,689; rows 57,970 / 12,816 / 13,939 (train/val/test, chronological game-level) |
| Labels | `peak-runmin-v1` on `live_total_line`: `peak_done`, `runmin_done`, `peak_band`, `runmin_band` (progress deciles 0–9) |
| QA status | **AWAITING_QA** — DeepSeek unavailable; not promoted, not wired into production |

**v1 held-out test results:**

| Target | Model | Progress-only baseline |
|---|---|---|
| `peak_done` | AUC 0.8465, acc 0.7635, Brier 0.1597 | AUC 0.7688, acc 0.6966, Brier 0.1957 |
| `runmin_done` | AUC 0.8325, acc 0.7550, Brier 0.1658 | AUC 0.7657, acc 0.6945, Brier 0.1969 |
| `peak_band` | acc 0.1726, within-1 0.5050 | acc 0.1123, within-1 0.3423 |
| `runmin_band` | acc 0.1827, within-1 0.4985 | acc 0.1123, within-1 0.3310 |

Binary timing models beat the baseline clearly. Band models are weak in absolute terms.
Per-classification test: BETUAL_NBA 13,691 rows; CYBER_2K26 248 rows (small). Per-
`competition_slug` breakdown was not produced.

### A.2 C0002 — v2 research cycle (numerical value, magnitude, entry screening)

| Item | Evidence |
|---|---|
| Implementation commit | `bd9dbb14196ab8e9d7ec8e4396382228ae6e9431` (`bd9dbb1`, 2026-12-18 09:09 +0200) |
| STATUS commit | `9579026` ("Record peak/running-min v2 continuation point in STATUS"); v2 commit also touched `STATUS.md` |
| Script | `scripts/peak_runmin_research_v2.py` (815 lines; reuses v1 label functions) |
| Tests | `tests/test_peak_runmin_research_v2_2026_12_18.py` — 14 tests (movement-band edges, decile edges, causal features, forward extrema, split, metrics, entry-research smoke) |
| Model files | `ml/models/peak_runmin_v2/`: 8 model JSON (`game_peak_value_band`, `game_min_value_band`, `future_peak_value_band`, `future_min_value_band`, `future_peak_delta_band`, `future_runmin_delta_band`, `future_peak_delta`, `future_min_delta`), `metadata.json`, `MODEL_CARD.md` = 10 files |
| Report | `docs/analysis/PEAK_RUNMIN_RESEARCH_V2_2026-12-18.md` |
| Register | C0002 → `AWAITING_QA`; C0001 not superseded |
| Data source | `blm_metrics_clean.db` read-only: `clean_projections` joined with `clean_observations`; outcome cache `analysis/zscore_finals_window_2026-12-08.json` for entry settlement |
| Sample | `clean_games` inventory 87,872 at the time; deterministic sample **3,774 games** (limit 4,000, seed 42); **28,176 examples**; split games 2,641 / 566 / 567; rows 19,177 / 4,362 / 4,637 |
| Inventory at the time | `final_total` populated for **162** games; classifications `BETUAL_NBA` 84,397, `CYBER_2K26` 3,475 |
| QA status | **AWAITING_QA** — DeepSeek unavailable; not promoted, not wired into production |

**v2 held-out test results (selected):**

| Target | Model | Baseline / note |
|---|---|---|
| `game_peak_value_band` (10-class) | acc 0.5320, within-1 0.9500, macro F1 0.4457 | progress-only acc 0.1210 |
| `game_min_value_band` | acc 0.5243, within-1 0.9388 | progress-only acc 0.0869 |
| `future_peak_value_band` | acc 0.5387, within-1 0.9336 | progress-only acc 0.1264 |
| `future_min_value_band` | acc 0.5197, within-1 0.9271 | progress-only acc 0.1225 |
| `future_peak_delta_band` (5-class) | acc 0.4309, within-1 0.6828 | progress-only 0.4283 / 0.6685 — no real gain |
| `future_runmin_delta_band` | acc 0.4276, within-1 0.6862 | progress-only 0.4253 / 0.6795 — no real gain |
| `future_peak_delta` regression | MAE 4.048, RMSE 5.194, bias 0.905, corr 0.4289, 80% coverage 0.7887 | — |
| `future_min_delta` regression | MAE 3.865, RMSE 5.062, bias −0.546, corr 0.4233, 80% coverage 0.7861 | — |
| Entry screening (OVER) | 927 candidates, settlement n=182, win 0.467, mean over price 1.86, break-even 0.5422 | below break-even |
| Entry screening (UNDER) | 927 candidates, settlement n=179, win 0.525, mean under price 1.863, break-even 0.5413 | below break-even |

No EV or profitability claim is supportable from this sample.

### A.3 Historical datasets and actual counts

Verified from repository reports and audits (no write):

| Store | Count / fact | Source date |
|---|---|---|
| `blm_metrics_clean.db` → `clean_games` | 87,872 | 2026-12-18 v2 report |
| `clean_games` → `final_total` not null | **162** | 2026-12-18 v2 report |
| `clean_games` classifications | BETUAL_NBA 84,397; CYBER_2K26 3,475 | 2026-12-18 v2 report |
| `clean_observations` latest rowid | 14,092,480 (rowid is not a count; prior audit estimated ~13.66M rows) | 2026-12-20 freshness audit; `docs/analysis/CLEAN_OBSERVATIONS_FRESHNESS_2026-12-20.md` |
| `clean_projections` | prior audit estimate ~11.53M rows (count not re-measured) | `docs/analysis/REPO_RECOVERY_AND_REAUDIT_2026-12-17.md` |
| `blm_pokerbet.db` → `games` | 74,598 | 2026-12-17 audit |
| `blm_pokerbet.db` → `snapshots` | 617,363 at 2026-12-17; `COUNT(*)` 640,294 at 2026-12-20 audit | audits |
| `blm_pokerbet.db` → `market_observations` | 1,408,271 | 2026-12-17 audit |
| `blm_pokerbet.db` → `game_results` | 71,969 (column scans raise malformed) | 2026-12-17 audit |
| Latest pokerbet snapshot | 2026-12-18T09:42:39Z | 2026-12-20 audit |

A fresh `COUNT(*)` on the 16 GB `blm_metrics_clean.db` timed out after 90 s under current
I/O load; the counts above are the verified historical inventory, not a new count.

### A.4 Tests completed and QA status

- **Tests run this session (2026-12-20):**
  `BLM_ALLOW_HEAVY_TESTS=1 python3 -m pytest tests/test_peak_runmin_research_2026_12_18.py tests/test_peak_runmin_research_v2_2026_12_18.py -q`
  → **23 passed in 0.75 s** (9 + 14).
- Full suite not run: host is CPU/I/O constrained and the known baseline is 4
  pre-existing failures (AGENTS §5.3).
- **QA status:** C0001 and C0002 remain **AWAITING_QA**. No written DeepSeek PASS/FAIL
  exists. Milestones P0–P9 are not accepted (P0 IN_PROGRESS; P1–P9 NOT_STARTED).
  This report and the prior readiness report are assessments, not QA approvals.

### A.5 Other files and draft (not part of v1/v2)

- Uncommitted/untracked and unapproved draft (left untouched):
  `blm_v4/peak_model.py`, `ml/models/peak_done_logreg.json`, `peak_band_logreg.json`,
  `running_min_done_logreg.json`, `running_min_band_logreg.json`,
  `scripts/train_peak_*_model.py` / `train_*running*`, `scripts/peak_*_2026_12_17.py`,
  `analysis/...`, and modified `blm_v4/api.py` peak endpoint wiring. It uses a random
  split, has no baselines/tests, and is superseded by v1/v2.
- This session's reports: `docs/agent-reports/BLM_PEAK_RUNMIN_STATUS_AND_READINESS_2026-12-20.md`
  (`672a80c`), STATUS update (`6bf8880`), and this alignment report (new commit).
- No other production files were changed by the Peak/Run-Min work.

---

## B. What remains outstanding?

### B.1 Data and pipeline (blockers)

| ID | Task / blocker | Why it blocks |
|---|---|---|
| B1 | Free disk space on `portable-ubuntu` (6.3 GB free, 98% used) | blocks DB rebuild, full dataset builds, backups, full-population research |
| B2 | Restore `blm-server` / `blm-collector` user units (disabled/inactive; port 2262 down; last pokerbet snapshot 2026-12-18T09:42:39Z) | no live input for continuous predictions; operator-gated |
| B3 | Repair/rebuild torn `blm_pokerbet.db` (62 GB; needs ≥62 GB free) | blocks canonical live data and reliable result/odds linkage |
| B4 | Outcome/settlement scarcity: `final_total` populated for only 162 of 87,872 games; entry settlement n≈180 per side; results pipeline currently not advancing | blocks honest accuracy/EV evaluation and feedback learning |
| B5 | Independent QA unavailable (no DeepSeek verdict/credential) | C0001/C0002 stay `AWAITING_QA`; no promotion possible |
| B6 | Target compute absent: no 16-vCPU host; AWS quota request `CASE_OPENED`; no GPU anywhere | blocks heavy full-population training/tuning and LLM training |
| B7 | Local LLM unusable for research: `qwen2.5:7b` measured 0.79 tok/s generation on this laptop; `blm-expert` only on staging | blocks LLM-assisted research on local host |
| B8 | No committed production integration: prediction endpoint, immutable log, reconciliation, feedback, dashboard, retraining | feature cannot operate continuously |
| B9 | Research standard `docs/analysis/PEAK_DISTRIBUTION_CROSS_LEAGUE_RESEARCH_STANDARD.md` not executed | per-league, walk-forward, eligibility/coverage, entry-policy work missing |

### B.2 Outstanding research/engineering tasks before operational use

1. Read-only coverage audit of `blm_metrics_clean.db` and `blm_pokerbet.db`: raw / unique /
   eligible / excluded / adequate-coverage / verified-final-score counts; observation
   cadence, gaps, stale quotes, market identity; dedupe/quarantine rules per standard §3.
2. Full-population event-time replay dataset builder; separate code paths for
   retrospective labels and causal features; versioned dataset snapshot with manifest.
3. Per-`competition_slug` profiles (never by `classification` alone), similarity tests,
   league-specific vs pooled vs hierarchical model comparison; chronological walk-forward
   evaluation and untouched holdout.
4. Reconcile existing v1/v2 labels with the research standard; document any
   incompatibility rather than silently relabelling.
5. Fix/strengthen weak targets: timing bands (accuracy ~0.17–0.18, within-1 ~0.50),
   movement bands (no gain over progress-only), regression error (MAE ~4 points);
   add calibration and uncertainty intervals for probabilities.
6. Add missing causal features allowed by the protocol (lagged line values, rolling
   slope/velocity/acceleration, volatility/range, market age/freshness, game clock/
   period/score state, competition priors) — v1/v2 used 10 fixed features.
7. Line-chart diagnostics for representative historical replays (protocol §5). None
   exist in the repo for peak/run-min yet.
8. Separate price-aware OVER / UNDER / NO BET entry-policy evaluation with realistic
   prices, latency, limits, voids, missing-price handling; report win/loss/push, ROI,
   drawdown, uncertainty on identical eligible opportunities.
9. Independent QA (DeepSeek or owner-appointed substitute) on exact artefacts; then
   full-population rerun and QA verdict.
10. Production integration: committed, tested, fail-closed prediction API; immutable
    prediction log (prediction ID, game, timestamp/checkpoint, market line and prices,
    outputs, feature snapshot, model/code/data version); settlement reconciliation from
    authoritative results; dashboard; service supervision; alerts.
11. Continuous-learning loop: scheduled prediction logging, error analysis by segment,
    drift detection, versioned challenger training, champion/challenger comparison,
    preserved failed candidates, promotion gate with owner approval.
12. Infrastructure: unblock quota/provision target host (or explicitly decide to use
    staging/local), configure monitoring/alarms and backups, verify restore test;
    decide LLM hosting/training plan.
13. Owner decisions and authorizations: storage cleanup, DB repair, service restore,
    compute spend, QA substitute/appointment, production promotion.

**What must happen before the feature can become operational (minimum order):**
owner approvals on B1/B2/B3 → healthy DB + verified backup/restore + running collector/
server + results reconciliation working → full-population dataset/coverage audit →
walk-forward validation + baselines + per-league evaluation → independent QA PASS →
committed prediction endpoint + immutable logging + shadow operation for 2–4 weeks →
owner release authorization. No betting logic or stake change is part of this feature
until separately approved.

---

## C. Demonstrate understanding (plain English)

**What the Peak Band predicts.** The Peak Band predicts *when* the highest live market
total line of a game most likely occurs, measured in game progress. Progress 0% is tip-off
and 100% is the end. The band is a 10-class label 0–9: band 0 = peak in 0–10% progress,
band 1 = 10–20%, … band 9 = 90–100%. It is not an exact clock minute. It is calculated
from `live_total_line` (the bookmaker live total line), not from the score. The underlying
`peak_done` model predicts the probability that the peak has already happened. The
related *value* band (v2) predicts the level of the peak line: deciles of the absolute
line value, with edges learned from the training split only.

**What the Running-Minimum Band predicts.** The same for the lowest live total line of
the game so far: the progress-decile band where the running minimum most likely occurs
(`runmin_band`), the probability the running minimum is already in place (`runmin_done`),
and the decile band of the minimum line value (`game_min_value_band` /
`future_min_value_band`). Ties keep the earliest row. “Done” means no later row strictly
extends the running extremum; ties count as done.

**How the numerical peak and minimum are predicted.** Two ways, both statistical:
1. **Value bands:** 10-class softmax models predict which decile band the game-wide or
   forward peak/min line falls into. Band edges are deciles from the training split only.
2. **Movement regression:** a standardised linear regression predicts the signed delta
   from the current line to the future peak (`future_peak_delta`, ≥0) or future minimum
   (`future_min_delta`, ≤0). Adding the delta to the decision-time line gives an estimate
   of the forward extreme. Residual quantiles from the training split give uncertainty
   intervals. Reported test coverage is 78.9% (peak) and 78.6% (minimum) for an 80%
   interval. This is a probabilistic band/estimate, not a deterministic promise.

**How historical graphs and data are used.** Each game's ordered rows from
`clean_projections` / `clean_observations` are replayed in event-time order. Features
use only rows up to and including the decision row: progress %, live total line, OLV,
running max/min, pace gap, projected final total, fair total, peak minus OLV, live minus
OLV. Decision checkpoints are the first valid row at progress deciles 10–90. Terminal
rows and rows with a NULL line are excluded. Games are split 70/15/15 chronologically by
first timestamp, whole games in one split. Retrospective labels may use future rows; live
features may not. Historical prices and the finals cache
(`analysis/zscore_finals_window_2026-12-08.json`) are used only in the separate entry
screening. Line-chart diagnostics required by the protocol are **not yet produced**.

**How the models contribute to BLM decisions.** They are intended as decision-support
inputs: probability the peak/min is near or done, likely timing band, likely peak/min
value band, expected movement with uncertainty, and later an OVER/UNDER/NO BET entry
signal at the current price. They must **not** change existing alerts, stakes or betting
execution by themselves. No model is wired into production today; the only wiring is an
uncommitted, unapproved draft. No EV claim is supported.

**How predictions are evaluated.** Held-out test metrics vs simple baselines:
- binary: accuracy, AUC, Brier, log loss, calibration table, per-competition breakdown;
- multi-class: accuracy, within-1-band accuracy, macro F1, log loss, per-competition;
- regression: MAE, RMSE, bias, correlation, residual-quantile coverage;
- entry screening: candidate count, favourable/adverse movement, win rate on settled
  rows, average prices vs price-implied break-even.

For the finished system the standard additionally requires walk-forward evaluation,
league-specific results, calibration, confidence intervals, abstention rate and a
separate executable entry-policy evaluation.

**How continuous learning will work.** Approved architecture only (nothing implemented):
log every prediction immutably → reconcile against the verified authoritative result →
calculate error, bias, calibration and segment metrics → analyse the largest error
categories → propose a hypothesis and pre-register it → build a new versioned
challenger from approved training partitions only → evaluate on validation and the
protected holdout → independent QA → promote only on PASS plus owner approval; otherwise
keep the champion and record the failed experiment. Prior versions, datasets, reports,
failures and QA findings are never overwritten. No model self-modifies or deploys
itself. LLM distillation (turning validated findings into Qwen/BLM-Expert training
examples) is separate and also versioned and QA-gated.

---

## D. Cloud infrastructure and local model

### D.1 Local laptop — NOT EC2

| Item | Measured (2026-12-20) |
|---|---|
| Host | `portable-ubuntu`, HP EliteBook 820 G2, bare metal (`systemd-detect-virt` = `none`; no IMDS response) |
| CPU | Intel Core i7-5600U, 2 cores / 4 threads @ 2.60 GHz |
| RAM | 15 GiB total (~8.5 GiB available), 11 GiB swap |
| GPU / VRAM | None usable: Intel HD 5500 only; `nvidia-smi` fails; no `/dev/nvidia*` |
| Disk | 233 GB root, 215 GB used, **6.3 GB free (98%)** |
| OS | Ubuntu 24.04.5 LTS, kernel 6.8.0-155-generic |
| Role | current BLM production/data host per repo records AND local development machine; not the target cloud instance |
| Ollama | 0.40.23 installed; service active/enabled; listens 127.0.0.1:11434; **no model loaded** |
| Models | `qwen2.5:7b` — 7.6B params, Q4_K_M, 4.68 GB, context 32768, tools capability; `qwen2.5:0.5b` — 494M, Q4_K_M, 0.4 GB, context 32768 |
| Inference | Earlier same-day benchmark: cold load 184.1 s; prompt 1.53 tok/s; generation 0.79 tok/s; 214 s for 4 tokens. Not usable. |
| Repo/data access | LLM itself cannot read files or DB. No agent/tool bridge is wired to Ollama. `rag/blm_context.db` (77 MB, built 2026-09-26) exists but is not connected. |
| BLM services | `blm-server` and `blm-collector` user units disabled/inactive; port 2262 down; last pokerbet snapshot 2026-12-18T09:42:39Z |

### D.2 AWS EC2 — verified via AWS CLI (`capetown`, `af-south-1`) and SSM

| Item | `blm-stage-cpt` | `blm-windows-t3-medium` |
|---|---|---|
| Instance ID | `i-0d6c4d01114f52bf4` | `i-08829344dcbd17e0c` |
| Type | t3.2xlarge — 8 vCPU, 30 GiB usable RAM (32 GB nominal) | t3.medium — 2 vCPU, 4 GB |
| State | running | running (legacy; do not terminate) |
| AZ / launch | af-south-1a, 2026-12-17T16:55:58Z | af-south-1a, 2026-12-15T01:06:13Z |
| GPU / VRAM | **None** | None |
| OS | Ubuntu 24.04.5 LTS | Windows |
| Storage | 200 GB gp3 encrypted (`vol-07e854ea322adb1a5`); root 29 GB, 85% used, 4.3 GB free; `/srv/blm/data` 167 GB, 5.6 GB used, 160 GB free | 50 GB gp3 unencrypted (`vol-036c2ea832af62549`) |
| Ollama | Active/enabled | Not observed |
| Installed models | `blm-expert:latest` 4.7 GB; `qwen2.5-coder:7b` 4.7 GB; `qwen2.5:0.5b` 397 MB | None observed |
| Quantisation | 7B models at Q4-class size; exact quant level of `blm-expert` not re-checked this session | — |
| Services | `ollama.service` active; `blm-stage.service` active (dashboard/API only — no collector, betting authority off) | RDP security group |
| DB files | `/srv/blm/data` holds `blm.db`, `blm_betting.db`, `blm_historical.db`, `blm_metrics_clean.db` (+ WAL/SHM); no authoritative production writer verified | — |
| Monitoring | No CloudWatch alarms found | same |
| Backup | No AWS Backup plans found; EBS DeleteOnTermination=false on staging; no verified DB restore test | volume DeleteOnTermination=true |
| IAM / SSM | `blm-stage-s3-profile` (S3 + SSM); SSM Online, last ping 2026-12-20T21:23+02:00 | no instance profile |

- Only these two EC2 instances exist in af-south-1 under this account.
- vCPU quota: 16 standard; 10 used (8+2). Increase request
  `98f46ca161554b3baab81f7970a2b141cZKf18eM` (`L-1216C47A`, desired 48) is
  **CASE_OPENED**; the intended 16-vCPU/32–64 GB host does not exist.
- Staging is the only host serving `blm-expert` and is **not** a production collector /
  betting authority.

### D.3 Can DeepSeek access the machine and train models?

- **Access verified this session:** local shell on `portable-ubuntu` (repository and
  read-only DB access); AWS CLI profile `capetown` and SSM on staging EC2 (read-only
  commands executed successfully). I can read code/data and write repository
  documentation on the local host.
- **Separate hosted LLM (DeepSeek API):** no credential is configured in this
  environment, so I cannot call an external DeepSeek API. If “DeepSeek” in the plan means
  that API, independent LLM QA is unavailable until the owner provides access or
  appoints a substitute.
- **Statistical model training:** can run on CPU from tabular data (v1/v2 train in
  seconds/minutes on small samples). Full-population training is limited by the 6.3 GB
  free disk, slow I/O, DB size and load, not by GPU.
- **LLM training/fine-tuning:** not possible/verified on either host as configured:
  laptop has no GPU and 15 GiB RAM with 6.3 GB free disk; staging is CPU-only 8 vCPU
  with 30 GiB RAM. Running a 7B model for inference works on staging; fine-tuning it is
  not tested and not planned without a GPU host and owner approval.
- **Role conflict to resolve:** `docs/BLM_EXPERT_PLAN.md` §8A.1 assigns implementation to
  Qwen and independent QA to DeepSeek, and forbids one agent both modifying and
  approving the same change. This directive assigns DeepSeek research/development/training.
  That is compatible only if independent QA is performed by a separate reviewer (or
  owner-appointed substitute). I will not self-approve my own artefacts as QA.

---

## E. My responsibilities as research/development agent

These are commitments for future work, not claims of completed work. Independent QA
remains a separate role per §8A.1.

1. **Research historical data.** Run read-only audits of canonical tables; document
   eligibility, exclusions, coverage, cadence, gaps, stale quotes and settlement
   provenance before any modelling. Never edit source data. Cut by `competition_slug`
   (and classification where valid), never mix populations.
2. **Develop predictive models.** Start from the protocol: event-time replay, baselines,
   versioned labels, causal-only features. Investigate separate outputs (done
   probability, timing band, value band, magnitude with uncertainty, reversal/continuation,
   entry timing) and compare simple models before complex ones. Preserve every failed
   experiment.
3. **Train and evaluate specialised prediction models.** Train on approved training
   partitions only; select on validation; evaluate once on the protected holdout;
   report metrics vs baselines, calibration, uncertainty, per-league results and error
   analyses. This is statistical/ML training on tabular data, not LLM training.
4. **Use the local quantised model as part of the research architecture.** Use
   `blm-expert` / Qwen-family models for research assistance only where they add value:
   summarising reports, proposing hypotheses, drafting code/documentation, analysing
   error categories, with the RAG/knowledge base as retrieval context. They never produce
   the authoritative numerical forecast. Any LLM change is a versioned candidate and
   goes through regression + independent QA. On the laptop the 7B is too slow; practical
   use requires staging EC2 or better compute.
5. **Run automated prediction evaluation.** Once the feature is in shadow, schedule
   prediction generation, immutable logging and settlement reconciliation; compute daily
   and segment metrics (MAE/RMSE/bias, calibration, band accuracy, coverage,
   abstention), and flag missing or unverified outcomes separately from model errors.
6. **Identify prediction errors.** Analyse the largest verified error categories by
   competition, checkpoint/progress, market state, price, staleness and model version;
   separate data failures from model failures; record hypotheses before experiments.
7. **Develop challenger models.** Build a new versioned candidate from approved data
   with one documented hypothesis; never overwrite the champion; train only on
   approved training partitions; preserve artefacts, seeds, code and dataset manifests.
8. **Validate improvements.** Compare challenger vs champion and simple baselines on
   validation and the untouched holdout using pre-declared metrics; test leakage,
   reproducibility, calibration, uncertainty and per-league stability; submit the exact
   evidence package to independent QA; remediate findings and retest.
9. **Maintain model versions and training records.** Keep model registry states
   (`EXPERIMENTAL`, `UNREVIEWED`, `QA_APPROVED`, `RELEASE_CANDIDATE`, `PRODUCTION`),
   model cards, metadata (features, split counts, metrics, band edges, code SHA, seed),
   dataset snapshots, experiment register, QA reports and promotion/rollback records.
   Nothing is promoted without QA PASS and owner authorization.

---

## F. Definition of success (measurable)

The finished system must do all of the following. Thresholds marked “proposed” are for
owner agreement and must be pre-registered before final evaluation; they are not
measured results.

1. **Predict peak and minimum timing.** For every eligible game checkpoint, log
   `peak_done` probability, `runmin_done` probability, `peak_band`, `runmin_band` (and
   later a calibrated timing window). Proposed gate: beat progress-only baseline AUC on
   the untouched holdout by ≥0.03 for binary timing; timing band within-1 accuracy
   ≥0.65 (current v1 ≈0.50) with calibration error (ECE) ≤0.05.
2. **Predict numerical peak and minimum values.** Log value bands and forward deltas
   with uncertainty intervals. Proposed gate: peak/min value band within-1 accuracy
   ≥0.85 (v2 already ~0.93 on the bounded sample, must hold on full population per
   competition); regression MAE ≤3.5 points (v2 ≈3.9–4.0) with nominal interval coverage
   within ±0.05.
3. **Operate continuously on cloud infrastructure.** Collector, prediction service,
   reconciliation and reporting run under supervision with restart policy and resource
   limits; ≥99% service availability over 30 consecutive days; last snapshot age
   ≤2 minutes during live hours; predictions produced on schedule without manual action.
4. **Record every prediction.** Immutable prediction record per checkpoint: unique
   prediction ID, game identity (`source + source_game_id`), competition, timestamp,
   checkpoint, market line, available prices, outputs, feature snapshot, model version,
   dataset/code SHA, settlement state. Completeness ≥95% of eligible checkpoints.
5. **Compare predictions against actual outcomes.** Automated reconciliation from the
   authoritative results source, distinguishing verified from pending/unsettled/disputed;
   ≥95% of predictions with an available verified outcome reconciled within one day;
   error, bias, calibration and directional metrics stored by model version and segment.
6. **Learn from errors.** Documented error-analysis reports per cycle; at least one
   verified error category addressed per challenger cycle; drift and data-quality
   monitors alert on deterioration; data failures separated from model failures.
7. **Demonstrate measurable improvement over baselines.** Each accepted challenger
   beats the current champion and simple baselines on pre-declared metrics on an
   untouched chronological holdout, with adequate sample size and confidence intervals,
   no material per-league regression, and no leakage findings.
8. **Preserve independent validation.** Chronological game-level walk-forward splits;
   protected final holdout never used for tuning; reproducibility from recorded commands,
   seeds and data snapshots; independent QA (not the implementer) reviews exact commit,
   dataset and model versions and records PASS/FAIL with evidence. Self-review never
   counts as QA.
9. **Never promote an unvalidated model.** Promotion requires QA PASS + owner written
   authorization; failed candidates are retained and the champion stays; no model
   self-modifies, auto-deploys, changes live signals/stakes, or bypasses release gates.

**Successful completion (research candidate):** all protocol §9 acceptance criteria
satisfied on the full eligible population with independent QA PASS for exact artefacts.
**Successful completion (operational feature):** the above plus shadow operation,
logging, reconciliation, monitoring and 30-day stability demonstrated, owner-authorized,
and still no production betting change unless separately approved.

---

## G. Final assessment

### G.1 What is complete
- v1 and v2 research pipelines exist, are committed, and run read-only on bounded
  samples (`scripts/peak_runmin_research.py`, `scripts/peak_runmin_research_v2.py`).
- 23 targeted tests pass (0.75 s).
- Versioned labels (`peak-runmin-v1`, `peak-runmin-v2`), model files, metadata and model
  cards are preserved under `ml/models/peak_runmin_v1/` and `ml/models/peak_runmin_v2/`.
- Two reports exist: `docs/analysis/PEAK_RUNMIN_RESEARCH_2026-12-18.md` and
  `docs/analysis/PEAK_RUNMIN_RESEARCH_V2_2026-12-18.md`.
- A written research standard exists: `docs/analysis/PEAK_DISTRIBUTION_CROSS_LEAGUE_RESEARCH_STANDARD.md`.
- Staging EC2 serves Ollama with `blm-expert` and runs a dashboard-only `blm-stage` service.
- Local Ollama has `qwen2.5:7b` and `qwen2.5:0.5b` installed and running as a service.

### G.2 What is partially complete
- Timing targets: binary done models good (AUC ≈0.83–0.85); band models weak (~0.17–0.18
  exact, ~0.50 within-1); only classification-level breakdowns, not per competition.
- Numerical targets: value bands moderate-good (~0.52–0.54 exact, ~0.93–0.95 within-1 on
  bounded sample); movement bands perform like the simple baseline; regression MAE ≈4
  points with ~79% coverage for 80% intervals.
- Entry screening: implemented as research only on a sparse settled subset; both OVER and
  UNDER candidate win rates are below price-implied break-even; not a policy evaluation.
- Validation: single chronological split; walk-forward, per-league and hierarchical
  comparisons are not done.
- Production draft wiring (`blm_v4/api.py` + `blm_v4/peak_model.py`) exists only as
  uncommitted, untested, superseded code; it must not be deployed.

### G.3 What has not started
- Full-population dataset/coverage audit and versioned dataset manifests.
- Cross-league profiles, transfer testing, pooled/hierarchical comparison.
- Line-chart diagnostics.
- Immutable prediction log, settlement feedback engine, dashboards, drift monitoring.
- Committed production prediction endpoint and service integration.
- Automated challenger training, champion/challenger cycle, promotion records.
- Independent QA for any Peak/Run-Min artefact.
- LLM tool/RAG bridge, LLM fine-tuning/distillation (proposed only).
- Monitoring alarms, backup plans and verified restore tests.

### G.4 What is blocked
- Disk (6.3 GB free) blocks DB repair, full-population run, backups.
- Torn `blm_pokerbet.db` blocks canonical live data/odds/results integration.
- Settlement scarcity (162 final totals) blocks honest outcome evaluation.
- Production services are disabled/inactive; data stale since 2026-12-18.
- Independent QA unavailable (no DeepSeek credential/verdict).
- Target 16-vCPU host absent (AWS quota `CASE_OPENED`); no GPU for LLM training.
- Local 7B unusable (0.79 tok/s); `blm-expert` is staging-only.
- Role separation unresolved: repo plan makes DeepSeek independent QA, while this
  directive asks DeepSeek to implement/train. A separate reviewer is needed for
  independent QA.

### G.5 What I believe the project owner expects
- The owner wants a working Peak / Running-Min prediction system in operation, then
  steady measured improvement. The owner expects honest status, evidence, no
  overclaiming, and a feature that forecasts when the market total peaks/bottoms and
  what levels it reaches, to support better UNDER (and later OVER) entry timing.
- The owner expects all work to be versioned, causal, leak-free, tested, validated on
  untouched data, independently QA-reviewed, and never promoted without approval.
- The owner expects continuous operation: log every prediction, compare with real
  outcomes, analyse errors, train challengers, and keep improving without self-modifying
  production.
- The owner expects agents not to confuse language-model work (assistant/training text)
  with the statistical prediction models that actually forecast numbers.

### G.6 Proposed execution sequence
1. Owner resolves blockers: disk/DB/service restore decisions, QA reviewer appointment,
   compute decision (staging vs new host), backup/restore gate. (Operator-gated; no
   workarounds.)
2. Read-only data/coverage audit per research standard §3; reconcile existing labels
   with the standard; publish counts and exclusions.
3. Full-population event-time replay dataset; chronological walk-forward splits; simple
   baselines; add approved causal features; reproduce v1/v2 on full data for comparison.
4. Per-`competition_slug` analysis, league-specific vs pooled vs hierarchical models;
   calibration and uncertainty; error analysis; line-chart diagnostics.
5. Separate executable entry-policy evaluation (OVER/UNDER/NO BET) with real prices,
   latency/limits/voids and uncertainty; no profitability claim without it.
6. Independent QA package for exact commits/artefacts; remediate until PASS or record
   FAIL; never self-approve.
7. Commit production prediction endpoint (fail-closed), immutable prediction log,
   settlement reconciliation, health/dashboard, service supervision.
8. Shadow operation for ≥2–4 weeks; monitor coverage/calibration/errors; then owner
   authorizes (or rejects) limited decision-support exposure.
9. Continuous loop: scheduled retraining/challenger evaluation with preserved versions,
   QA and owner approval; monitoring, drift alerts, backups and recovery drills.

### G.7 Definition of successful completion
- Operational system: continuously ingesting data, producing logged predictions at each
  eligible checkpoint on cloud infrastructure, reconciling ≥95% against verified
  outcomes, with documented metrics, monitors and backup/restore proof.
- Validated performance: beats simple baselines and prior champion on pre-declared
  metrics on untouched chronological holdout, with calibration, uncertainty and
  per-league evidence; independent QA PASS; owner approval.
- Governed learning: every cycle versioned, failed candidates kept, no leakage, no
  unvalidated promotion, no self-modification, no production betting change without
  separate authorization.

---

## The whole project in plain English

BLM watches live basketball betting markets. The bookmaker publishes a live total line
for each game: the expected combined score. That line moves up and down as the game
unfolds. At the end of the game the real combined score settles the market.

BLM collects snapshots of the live line and the game state many times per game. From
that history it studies the shape of each game's line: where the highest point (the
peak) happens, where the lowest point (the running minimum) happens, and how big the
future moves are. The idea being tested is whether the line's behaviour before and after
those turning points can tell us when an UNDER or OVER entry is favourable. A high peak
that later falls below the final score is useful only if it can be predicted *before* it
happens and traded at a real price.

Two kinds of software are involved, and they must not be confused. The first is small
statistical models (here: logistic/softmax/linear regressions) that learn from numeric
features and produce the actual forecasts. The second is a language model (Qwen/
BLM-Expert running locally with Ollama) used as a research assistant: reading reports,
summarising, helping write code and analysing errors. The language model is not the
forecaster and has no access to the data unless a controlled tool/RAG layer is built.

So far two research versions exist on samples of the data. v1 predicts whether the
peak/running-min has already happened and in which progress band it occurs. v2 adds
value bands, movement size with uncertainty, and a first price-aware entry screen. They
pass 23 tests, but they are not approved (AWAITING_QA), not wired into production, and
run on bounded samples, not the whole database. The entry screen is not profitable at
current prices.

The live pipeline is currently down: the collector and server units are inactive, the
main live database is damaged, the disk is 98% full, and almost no games have a stored
final score to check predictions against. There is no separate 16-vCPU cloud host yet;
the staging EC2 (t3.2xlarge, 8 vCPU, 32 GB, no GPU) serves the language model and a
dashboard, while this laptop is a 4-thread HP EliteBook with no usable GPU and is not
the intended cloud machine. No independent DeepSeek QA API is configured here.

To reach a working system we first need healthy data, working collection, verified
backups and enough disk and compute. Then we build the full-population dataset, test
models league by league with time-ordered splits, evaluate entry policies at real
prices, let an independent reviewer check exact artefacts, and only then put a
fail-closed prediction service into shadow operation. Every prediction would be logged,
matched to the real result, scored, and used to build a better versioned challenger.
The champion is replaced only after out-of-sample proof, independent QA and owner
approval. That is the path from research prototype to a continuously learning prediction
system — and today we are at the prototype stage, with the production gates still ahead.

---

## Evidence index

- `AGENTS.md`, `STATUS.md`, `DECISIONS.md`
- `docs/BLM_EXPERT_PLAN.md` §8A.1, §8A.2, §8A.3, §8A.10, §8A.11
- `docs/BLM_CONTINUOUS_LEARNING_PROTOCOL.md` §4, §5, §6, §9, §10
- `docs/analysis/PEAK_DISTRIBUTION_CROSS_LEAGUE_RESEARCH_STANDARD.md`
- `scripts/peak_runmin_research.py`, `scripts/peak_runmin_research_v2.py`
- `tests/test_peak_runmin_research_2026_12_18.py` (9), `tests/test_peak_runmin_research_v2_2026_12_18.py` (14)
- `ml/models/peak_runmin_v1/`, `ml/models/peak_runmin_v2/`
- `docs/analysis/PEAK_RUNMIN_RESEARCH_2026-12-18.md`, `docs/analysis/PEAK_RUNMIN_RESEARCH_V2_2026-12-18.md`
- `docs/BLM_MILESTONE_REGISTER.md`
- `docs/agent-reports/BLM_PEAK_RUNMIN_STATUS_AND_READINESS_2026-12-20.md`
- `docs/EC2_EXECUTION_AUDIT_2026-12-20.md`, `docs/analysis/EC2_UPGRADE_DISCOVERY_2026-12-17.md`
- `docs/analysis/REPO_RECOVERY_AND_REAUDIT_2026-12-17.md`
- `docs/analysis/CLEAN_OBSERVATIONS_FRESHNESS_2026-12-20.md`
- `docs/architecture/BLM_AUTONOMOUS_AI_ARCHITECTURE.md` (proposed only)
- Commits: `a2eba4d`, `ea42953` (C0001); `bd9dbb1`, `9579026` (C0002); `672a80c`, `6bf8880` (readiness report)

**Assessment only.** No production change, no promotion, no training run. C0001 and C0002
remain `AWAITING_QA`; P0–P9 are not accepted.
