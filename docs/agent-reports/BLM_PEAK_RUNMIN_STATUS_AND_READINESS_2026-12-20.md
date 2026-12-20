# BLM Peak / Running-Minimum — Status and Production Readiness Assessment

**Date:** 2026-12-20 (SAST)
**Branch:** `fix/persistence-drop-window-2026-11-23`
**Base commit:** `97700218bc3312084c8a8c0c7c5ec502da2fcd27` (`9770021`)
**Workspace:** `/home/ubuntu/BLM` (no separate `2424` directory exists on this host)
**Method:** read-only inspection; no code, model, database, service, or boot change.
This report does **not** start another implementation cycle. It records what exists,
what is verified, and what remains.

**Verdict in one line:** the research prototype exists and passes its own tests, but the
feature is **not** near a production release. No production code path uses it, no
prediction is logged, no outcome feedback loop exists, the production collector/server
are down, and the available data/QA/compute gates are not met.

---

## 1. Current development status

### 1.1 What is implemented (committed)

| Item | Evidence | State |
|---|---|---|
| v1 research pipeline | `scripts/peak_runmin_research.py`, commit `a2eba4d` | committed, tested, bounded sample |
| v1 model artefacts | `ml/models/peak_runmin_v1/` — `peak_done.json`, `runmin_done.json`, `peak_band.json`, `runmin_band.json`, `metadata.json`, `MODEL_CARD.md` | 4 model JSON + metadata + card, experimental |
| v1 report | `docs/analysis/PEAK_RUNMIN_RESEARCH_2026-12-18.md` | UNREVIEWED — NOT APPROVED |
| v2 research pipeline | `scripts/peak_runmin_research_v2.py`, commit `bd9dbb1` | committed, tested, bounded sample |
| v2 model artefacts | `ml/models/peak_runmin_v2/` — 8 model JSON (`game_*_value_band`, `future_*_value_band`, `future_*_delta_band`, `future_*_delta`), `metadata.json`, `MODEL_CARD.md` | 8 model JSON + metadata + card = 10 files, experimental |
| v2 report | `docs/analysis/PEAK_RUNMIN_RESEARCH_V2_2026-12-18.md` | UNREVIEWED — NOT APPROVED |
| Tests | `tests/test_peak_runmin_research_2026_12_18.py` (9), `tests/test_peak_runmin_research_v2_2026_12_18.py` (14) | **23 passed in 0.75 s** this session |
| Research standard | `docs/analysis/PEAK_DISTRIBUTION_CROSS_LEAGUE_RESEARCH_STANDARD.md` (2026-12-20) | standard only; deliverables pending |

**Draft (uncommitted, untrusted):** `blm_v4/peak_model.py`, `ml/models/peak_done_logreg.json`,
`ml/models/peak_band_logreg.json`, `ml/models/running_min_done_logreg.json`,
`ml/models/running_min_band_logreg.json`, `scripts/train_peak_*_model.py`, and the
API wiring in `blm_v4/api.py` (`_peak_prediction`, `_running_min_prediction`,
`_peak_band_prediction`, `_running_min_band_prediction`). It uses a random split, has no
baselines and no tests, and is explicitly superseded/unapproved per `STATUS.md` (2026-12-18).
These files are untracked/modified working-tree changes and were **not** staged or altered.

### 1.2 What works

- Both research scripts run a causal, game-level, chronological replay over
  `blm_metrics_clean.db` (read-only) on a bounded sample and produce JSON model files and
  a markdown report.
- The 23 targeted tests pass (label rules, tie handling, causality, terminal/NULL
  exclusion, chronological split, metric helpers, entry-research smoke test).
- The model JSON files load and the metadata carries split sizes, features, metrics and
  value-band edges.
- On the separate EC2 staging host, Ollama serves `blm-expert` and `blm-stage.service`
  is running (dashboard/API only — no collector, betting authority off).

### 1.3 What is partially complete

- Per-competition reporting exists only at **classification** level (`BETUAL_NBA`,
  `CYBER_2K26`), not per `competition_slug` as required by the research standard §5.1.
- Validation is a **single** 70/15/15 chronological split, not walk-forward.
- Entry research is a **screening** exercise on **sparse** settled outcomes, not an
  executable policy evaluation.
- Labels exist in two versions (`peak-runmin-v1`, `peak-runmin-v2`), but the standard's
  §3 eligibility/quarantine/coverage rules are not implemented.
- `blm_v4/api.py` has draft peak endpoints, but they are uncommitted and reference
  untracked draft models.

### 1.4 What has not started

- Full-population dataset build and coverage audit.
- Cross-league per-league profiles, similarity testing, pooled/hierarchical benchmark.
- Independent QA (DeepSeek) of C0001/C0002.
- Production integration of v1/v2 models (committed, tested, fail-closed endpoints).
- Immutable prediction logging with model/feature/version provenance.
- Verified-result reconciliation and feedback metrics.
- Scheduled retraining, champion/challenger evaluation, drift monitoring.
- Dashboard visibility, alerts, and 24/7 orchestration for this feature.

### 1.5 What blocks completion

See §7. The critical blockers are: storage 6.3 GB free (98% used); production
collector/server not running (units disabled/inactive); torn `blm_pokerbet.db` (62 GB);
final totals present for only 162 of 87,872 games; independent QA unavailable; no
16-vCPU/32 GB host (AWS quota request still `CASE_OPENED`); local 7B model unusable.

### 1.6 How close to an operational first release

Not close. Zero of the 12 minimum-operational-release gates are verified complete
(§5 Phase A). Five are partially demonstrated by research artefacts; seven are missing.
A realistic first operational (shadow-only, no betting authority) release is
**estimated at 6–8 weeks after the blockers in §7 are cleared**, including at least
2–4 weeks of stable shadow collection. That is an estimate, not a measured date.

### 1.7 C0001 — v1 research cycle (separate)

- **Evidence:** commit `a2eba4d`; report `docs/analysis/PEAK_RUNMIN_RESEARCH_2026-12-18.md`;
  `ml/models/peak_runmin_v1/`; tests 9 passed.
- **Dataset snapshot:** `clean_games` inventory 87,804 at the time; deterministic sample
  11,251 games (limit 12,000, seed 42); 84,725 decision-checkpoint examples.
  Split games 7,875 / 1,687 / 1,689; rows 57,970 / 12,816 / 13,939.
- **Labels:** `peak-runmin-v1` on `live_total_line`: `peak_done`, `runmin_done`,
  `peak_band`, `runmin_band` (progress deciles 0–9); causal features only.
- **Held-out test results:** `peak_done` AUC 0.8465 / acc 0.7635 / Brier 0.1597
  (progress-only baseline 0.7688 / 0.6966 / 0.1957); `runmin_done` AUC 0.8325 /
  acc 0.7550 / Brier 0.1658 (baseline 0.7657 / 0.6945 / 0.1969);
  `peak_band` acc 0.1726 / within-1 0.5050 (weak); `runmin_band` acc 0.1827 /
  within-1 0.4985 (weak).
- **QA:** DeepSeek unavailable → `AWAITING_QA`. Not promoted, not wired.
- **State:** register cycle C0001 `AWAITING_QA`.

### 1.8 C0002 — v2 research cycle (separate)

- **Evidence:** commit `bd9dbb1`; report `docs/analysis/PEAK_RUNMIN_RESEARCH_V2_2026-12-18.md`;
  `ml/models/peak_runmin_v2/`; tests 14 passed.
- **Dataset snapshot:** `clean_games` inventory 87,872 at the time; deterministic sample
  3,774 games (limit 4,000, seed 42); 28,176 examples. Split games 2,641 / 566 / 567;
  rows 19,177 / 4,362 / 4,637. Classification counts at the time: BETUAL_NBA 84,397,
  CYBER_2K26 3,475; games with final_total: **162**.
- **Added labels:** game/future value bands (decile edges from training split),
  movement bands (5-class), signed magnitude regression targets, residual-quantile
  uncertainty intervals, price-aware entry screening.
- **Held-out test results:** `future_peak_value_band` acc 0.5387 / within-1 0.9336;
  `future_min_value_band` acc 0.5197 / within-1 0.9271; `future_peak_delta_band`
  acc 0.4309 / within-1 0.6828 (progress-only 0.4283 / 0.6685 — essentially no gain);
  `future_runmin_delta_band` acc 0.4276 / within-1 0.6862 (baseline 0.4253 / 0.6795);
  `future_peak_delta` MAE 4.048 / RMSE 5.194 / corr 0.4289 / 80% coverage 0.7887;
  `future_min_delta` MAE 3.865 / RMSE 5.062 / corr 0.4233 / 80% coverage 0.7861.
  Entry research: 927 OVER candidates (settlement n=182, win 0.467, mean over price 1.86),
  927 UNDER candidates (settlement n=179, win 0.525, mean under price 1.863); both below
  the price-implied break-even (~0.541–0.542). No profitability claim is supported.
- **QA:** DeepSeek unavailable → `AWAITING_QA`. Not promoted, not wired.
- **State:** register cycle C0002 `AWAITING_QA`. C0001 is not superseded.

### 1.9 Current database note

A fresh `COUNT(*)` on `blm_metrics_clean.db` (16 GB) timed out after 90 s under current
I/O load this session; it was not run to completion. The verified counts above are from
the 2026-12-18 research reports. `clean_meta` earliest clean metric:
`clean_metrics_start_at = 2026-09-05T05:40:41.782315Z`. Last confirmed freshness from the
2026-12-20 audit: last `clean_observations` 2026-12-19T22:16:52Z; the freshness anomaly
was later explained as a hand-started collector writing 68 rows with no raw parent
(`docs/analysis/CLEAN_OBSERVATIONS_FRESHNESS_2026-12-20.md`).

---

## 2. Existing AI model on this machine

| Question | Answer (measured this session, except where marked) |
|---|---|
| Host | `portable-ubuntu` — HP EliteBook 820 G2 laptop, bare metal (`systemd-detect-virt` = `none`) |
| Is this the intended AWS EC2 instance? | **No.** No IMDS response; AWS lists only two other instances in af-south-1. The `2424` workspace does not exist; repo is `/home/ubuntu/BLM`. It is also the current BLM *production* host per repo records. |
| OS | Ubuntu 24.04.5 LTS, kernel 6.8.0-155-generic, x86_64 |
| CPU | Intel Core i7-5600U, 2 cores / 4 threads @ 2.60 GHz |
| RAM | 15 GiB total (≈8.5 GiB available), 11 GiB swap; load 5.35 / 13.30 / 13.89 |
| Disk | 233 GB root, 215 GB used, **6.3 GB free (98%)** |
| GPU / VRAM | **None usable.** Intel HD Graphics 5500 only; `nvidia-smi` fails; no `/dev/nvidia*`. |
| Ollama installed? | Yes — `/usr/local/bin/ollama`, version 0.40.23 |
| Ollama running? | Service `ollama.service` active and enabled since 2026-12-20 06:32:44; listening 127.0.0.1:11434. **No model is loaded** (`ollama ps` empty). |
| Model 1 (installed) | `qwen2.5:7b` — Qwen2 architecture, **7.6B parameters**, **Q4_K_M** quantisation, **4.68 GB**, context **32768**, embedding 3584; supports completion + tools |
| Model 2 (installed) | `qwen2.5:0.5b` — Qwen2, **494.03M parameters**, Q4_K_M, 0.4 GB, context 32768 |
| `blm-expert` on this host? | No (staging EC2 only) |
| Inference performance | Measured earlier on 2026-12-20 (same host, load ≈16; not re-measured this session because the 7B cold load alone took 184 s): cold load 184.1 s; prompt 36 tokens in 23.55 s = **1.53 tok/s**; generation 4 tokens in 5.07 s = **0.79 tok/s**; 214 s for a 4-token reply. Unusable for research. |
| Can the model access the BLM repo/datasets? | Not by itself. Ollama is a local API; the LLM has tools capability but **no agent harness or tool bridge is configured** in BLM for it. `rag/blm_context.db` exists (77 MB, built 2026-09-26) but is not connected to Ollama. File/DB access needs an agent/tool layer (see `docs/architecture/BLM_AUTONOMOUS_AI_ARCHITECTURE.md`, proposed only). |

**Conclusion:** this laptop is the local development/production machine, not the intended
EC2 machine. Its only installed models are the generic Qwen 2.5 7B/0.5B; neither is a
BLM-trained model, and the 7B is too slow on this host for useful assistance.

---

## 3. DeepSeek / agent responsibility and architecture status

### 3.1 Intended arrangement

- The research/development agent (in this directive, "DeepSeek") builds datasets,
  models, evaluation and reports, and uses the local/cloud LLM as an assistant.
- The quantised local LLM runs on the cloud machine (staging EC2 currently serves
  `blm-expert`).
- Specialised prediction models are trained and evaluated from historical data.
- The prediction system runs continuously, logs predictions, and is evaluated against
  actual outcomes; errors drive later retraining.

### 3.2 What is operational vs not

| Part | Status | Evidence |
|---|---|---|
| Historical research scripts (v1/v2) | Operational on bounded sample | `scripts/peak_runmin_research*.py`, 23 tests pass |
| LLM runtime (Ollama) | Operational locally and on staging | local service active; staging SSM probe: `ollama` active, `blm-expert` listed |
| LLM tool/RAG access to repo/data | **Not implemented** | no tool bridge; RAG index not wired; model cannot read DB |
| LLM fine-tuning / training | **Not started / not possible here** | no GPU, 15.5 GiB RAM; staging t3.2xlarge has no GPU |
| Continuous prediction generation | **Not implemented** | no production wiring; server inactive; no prediction rows |
| Immutable prediction memory | **Not implemented** | no schema/migration/service in use for peak predictions |
| Outcome reconciliation / feedback metrics | **Not implemented** | settlement sparse (162 final totals); no feedback engine |
| Automated retraining / 24-7 orchestration | **Not implemented** | architecture document is proposed only; no jobs/timers for peak |

### 3.3 Language-model training vs specialised statistical-model training

- **Language-model training:** adapting or fine-tuning `qwen2.5` / `blm-expert` on BLM
  text/code. Not done. It needs a GPU or a larger CPU budget; this host cannot do it
  practically. `blm-expert` exists on staging as an inference-ready model from earlier
  work; no LoRA/training run is recorded here.
- **Specialised statistical model training:** the actual Peak / Run-Min predictors. They
  are standardised logistic-regression / softmax / ridge-regression models trained with
  numpy gradient descent on tabular features. They train in seconds/minutes on CPU and
  are already reproducible in the research scripts. They do **not** use the LLM for
  numerical prediction.

**Architecture verdict:** the research layer and inference runtime exist. Prediction
memory, feedback, production integration, orchestration, monitoring and governance are
all still to be built.

---

## 4. Peak and minimum prediction — what the feature is

- **Target series:** the bookmaker live market total line (`live_total_line`), not the
  in-game score and not the projected final total.
- **Timing of the maximum (peak):** when, in game progress, the highest live total line
  of the game occurred. Current research labels: probability that the peak has already
  happened (`peak_done`), and the progress-decile band of the peak (`peak_band`). It is
  **not** an exact game-clock timestamp forecast.
- **Timing of the minimum (running minimum):** same, for the lowest live total line
  (`runmin_done`, `runmin_band`).
- **Numerical peak / minimum value:** absolute level bands (deciles) for the game-wide
  extrema and for the forward extrema from the decision row; plus signed movement
  delta = future extremum minus current line, with regression point estimate and
  residual-quantile uncertainty intervals (80% / 90% coverage tested).
- **Historical graphs and observations:** each game's ordered snapshot/projection rows
  (causal features only: `progress_pct`, `live_total_line`, `olv`, `running_max`,
  `running_min`, `pace_gap`, `projected_final_total`, `fair_total`, `peak_minus_olv`,
  `live_minus_olv`). Decision checkpoints are the first valid row at progress deciles
  10–90.
- **Repeatable patterns:** chronological game-level train/validation/test split;
  comparison against majority and progress-only baselines; per-classification tables;
  calibration tables; movement-band edges; price-aware entry screening.
- **Accuracy measurement:** binary AUC/accuracy/Brier/log-loss; 10-class accuracy,
  within-1-band accuracy, macro F1, log loss; regression MAE/RMSE/bias/correlation;
  interval coverage; per-competition breakdown; baseline deltas.
- **How BLM would use the outputs:** as decision-support inputs for UNDER entry
  timing and line selection — e.g. probability the peak is near/done, likely peak/min
  progress band, likely peak line and movement magnitude with uncertainty. They would
  feed shadow evaluation and later (with approval + validation) alert/decision logic.
  They must **not** change existing signals, stake rules, or place bets on their own.
  No EV/profitability claim is supported by the current v2 entry screening.

---

## 5. Production readiness — phased approach and acceptance criteria

### Phase A — Minimum viable operational release (shadow only, no betting authority)

Must work reliably before production use:

1. Production collector and server running under supervision; 24 h continuous with
   last snapshot ≤ 2 minutes old; API port 2262 healthy.
2. Canonical databases healthy; verified backup and restore test passed.
3. Full-population reproducible dataset build from `clean_projections`; coverage report
   (raw / unique / eligible / excluded / adequate-coverage / verified-final-score counts);
   canonical game identity; versioned labels.
4. Chronological game-level validation with leakage tests; baselines; per-competition
   reporting; calibration and uncertainty reported.
5. Committed, tested, fail-closed prediction endpoint producing: P(peak done),
   P(runmin done), peak/min progress band, peak/min value band, peak/min forward delta
   with uncertainty interval. No input → abstain.
6. Durable immutable prediction log per prediction (ID, game, timestamp, checkpoint,
   market line/prices, outputs, feature snapshot, model version, data/code SHA).
7. Outcome reconciliation from the authoritative results source; missing/unsettled
   outcomes stay explicitly unresolved; does not count unverified outcomes as truth.
8. Dashboard/health view of predictions generated, settled, outstanding, MAE/RMSE/bias,
   calibration, per-competition breakdown.
9. Service supervision (restart, resource limits) and no interference with collector.
10. Independent QA PASS on the exact commit/artefacts.
11. At least 2–4 weeks of stable shadow predictions with logged, reconciled outcomes.
12. Owner approval to expose the feature (still no automatic betting).

**Measurable gate:** all 12 items verified with evidence; ≥95% of games have a complete
prediction log; ≥95% of settled predictions reconciled; calibration error and metrics
within pre-declared bounds; QA PASS recorded; zero leakage-test failures.

### Phase B — Accuracy improvement

- Execute `PEAK_DISTRIBUTION_CROSS_LEAGUE_RESEARCH_STANDARD.md`: per-`competition_slug`
  profiles; league-specific vs pooled vs hierarchical models; chronological walk-forward;
  multiple-comparison control; league transfer only if out-of-sample gain is proven.
- Systematic feature research (market/odds, pace, line movement, checkpoint/time
  interactions) with causal-only features and versioned experiments.
- Price-aware entry-policy evaluation using real odds at the decision timestamp,
  realistic latency/limits/void handling; report win/loss/push, ROI, drawdown,
  uncertainty — not just movement frequency.
- Improve weak targets: v1 peak/runmin bands (accuracy ~0.17–0.18, within-1 ~0.50),
  v2 movement bands (no gain over progress-only), regression error (MAE ≈4 points).

**Measurable gate:** challenger beats current champion and simple baselines on
pre-declared metrics on an untouched test set; calibration and coverage gates pass;
no material per-league regression; sufficient settled sample; independent QA PASS;
no leakage findings; documented decision record (promote or reject).

### Phase C — Autonomous operation (24/7 prediction, evaluation, controlled retraining)

- Scheduled prediction generation, settlement reconciliation, feedback metrics,
  drift detection and alerts.
- Automated challenger training when enough verified new data exists; champion/challenger
  comparison; failed candidates preserved; promoter still owner-approval-gated unless
  separately authorized.
- Service supervision/restart, durable job queue, idempotent jobs, resource isolation
  from collection, monitoring, backups, runbooks, recovery drills.
- Dashboard showing champion, coverage, error/calibration metrics, drift, research
  cycles and promotion history.
- Infrastructure: target compute with adequate RAM/disk (see §6), valid backups,
  monitoring/alerting (currently no CloudWatch alarms or AWS Backup plans).

**Measurable gate:** 30 days continuous operation without missed prediction/settlement
cycles; automated retraining produces a candidate and a recorded promote/reject decision;
alerting and recovery drills pass; independent QA of the loop; owner sign-off for any
promotion automation.

---

## 6. Infrastructure inventory (verified)

### 6.1 AWS EC2 — verified via AWS CLI (`capetown`, `af-south-1`) and SSM

| Item | `blm-stage-cpt` | `blm-windows-t3-medium` |
|---|---|---|
| Instance ID | `i-0d6c4d01114f52bf4` | `i-08829344dcbd17e0c` |
| Type | t3.2xlarge — 8 vCPU, ~30 GiB usable RAM (32 GB nominal) | t3.medium — 2 vCPU, 4 GB |
| State | running | running (legacy, do not terminate) |
| AZ / launch | af-south-1a, 2026-12-17T16:55:58Z | af-south-1a, 2026-12-15T01:06:13Z |
| GPU / VRAM | **None** | None |
| OS | Ubuntu 24.04.5 LTS | Windows |
| Storage | 200 GB gp3 encrypted (EBS `vol-07e854ea322adb1a5`); root `/` 29 GB, 24 GB used, 4.3 GB free (85%); `/srv/blm/data` 167 GB, 5.6 GB used, 160 GB free (4%) | 50 GB gp3 unencrypted (`vol-036c2ea832af62549`) |
| Installed models | `blm-expert:latest` 4.7 GB, `qwen2.5-coder:7b` 4.7 GB, `qwen2.5:0.5b` 397 MB | none observed |
| Running services | `ollama.service` active/enabled; `blm-stage.service` active (dashboard/API only — no collector, betting authority off) | RDP security group |
| DB connectivity | `/srv/blm/data` holds `blm.db`, `blm_betting.db`, `blm_historical.db`, `blm_metrics_clean.db` (+ WAL/SHM); no authoritative production writer verified; no SQLite/PostgreSQL service needed for files | not applicable |
| Monitoring | **No CloudWatch alarms found** (empty list) | same |
| Backup | **No AWS Backup plans found**; EBS DeleteOnTermination=false on staging; no verified DB restore test | 50 GB volume DeleteOnTermination=true |
| IAM | instance profile `blm-stage-s3-profile` (S3 on overflow bucket + SSM) | none |
| SSM | Online, agent 3.3.4793.0, last ping 2026-12-20T21:23:49+02:00 | — |

**Other AWS facts:**
- Only these two EC2 instances exist in af-south-1 under this account.
- vCPU quota: 16 standard vCPUs; currently 10 used (8 + 2). Increase request
  `98f46ca161554b3baab81f7970a2b141cZKf18eM` (quota `L-1216C47A`, desired 48) has
  status **CASE_OPENED** — the 16-vCPU/32–64 GB target instance does not exist.
- **Missing for the intended production layout:** the target 16-vCPU host (blocked on
  quota), production services migrated/restored, verified backup/restore, monitoring
  alarms, backup plans, and a GPU host if LLM fine-tuning is ever required.
- Staging is the only EC2 host serving the BLM-tuned LLM (`blm-expert`) and is not a
  production collector / betting authority.

### 6.2 Local host (not EC2)

See §2: `portable-ubuntu`, HP EliteBook 820 G2, 4 logical CPUs, 15 GiB RAM, no GPU,
233 GB root with 6.3 GB free. `blm-server.service` and `blm-collector.service` user
units are disabled and inactive; port 2262 not listening; latest pokerbet snapshot
2026-12-18T09:42:39Z.

---

## 7. Direct assessment: how close are we?

Percentages below are **explicit unweighted checklists**. They are not revenue or
schedule estimates. A partial item counts 0.5 only where noted.

### 7.1 Percentage of the required feature implemented

Scope: the 12 Phase A minimum-operational-release gates in §5.

| Result | Count |
|---|---|
| Fully verified complete | **0 / 12** |
| Partial (research evidence only) | **5 / 12** (labels/features, validation, timing model, value/magnitude model, entry screening) |
| Not started / missing | **7 / 12** |

- **Release-ready percentage: 0% (0/12 gates verified).**
- **Partial-credit progress (complete=1, partial=0.5): 2.5 / 12 = 20.8%.**

### 7.2 Percentage of research completed

Scope: the 10 required deliverables in the research standard §10.

- **2 / 10 fully met = 20%** (existing-artefact audit; this dated report).
- **6 / 10 partial** (label reconciliation, dataset/coverage audit, chronological
  validation, entry-policy evaluation, targeted tests, QA submission).
- **2 / 10 not started** (per-league profiles; league/pooled/hierarchical benchmark).
- Partial-credit progress: (2 + 6×0.5) / 10 = **50%**.
- **Important:** v1/v2 used bounded samples (11,251 and 3,774 games), not the full
  population; the 2026-12-20 standard has not yet been executed.

### 7.3 Percentage of infrastructure completed

Scope: 8 infrastructure requirements for the intended architecture.

| Item | Status |
|---|---|
| Adequate production compute (16 vCPU / 32+ GB) | No |
| Production collector/server running | No |
| Storage headroom (≥25 GB) + verified backup/restore | No |
| Canonical DB integrity | No (torn `blm_pokerbet.db`, 62 GB) |
| EC2 staging host online | Yes |
| LLM runtime installed/running (Ollama) | Yes (local + staging) |
| Monitoring alarms / backup plans | No |
| Quota for target instance | No (`CASE_OPENED`) |

- **Completed: 2 / 8 = 25%.**

### 7.4 Percentage of model development completed

Scope: 8 model-delivery items.

| Item | Status |
|---|---|
| v1 timing models (bounded sample) | Yes |
| v2 value/magnitude/entry research models (bounded sample) | Yes |
| Full-population training | No |
| Cross-league/walk-forward validation | No |
| Independent QA PASS | No |
| Production inference integration | No |
| Outcome feedback evaluation engine | No |
| Automated retraining / champion–challenger | No |

- **Completed: 2 / 8 = 25%.**

### 7.5 Remaining critical blockers

1. **B1 storage:** 6.3 GB free on `portable-ubuntu` (98% used). Blocks DB repair, full
   dataset builds, backups and full research.
2. **B2 production pipeline down:** `blm-server` and `blm-collector` user units disabled
   and inactive; no listening API on 2262; data ~2 days stale at last check.
3. **B3 torn database:** `blm_pokerbet.db` (62 GB) is malformed on column scans; a
   rebuild needs ≥62 GB free.
4. **B4 outcome scarcity:** `final_total` populated for only 162 of 87,872 games; entry
   settlement metrics rest on ~179–182 settled rows per side; no verified authoritative
   settlement feed wired for peak predictions.
5. **B5 independent QA unavailable:** no DeepSeek credential/verdict; C0001/C0002 and all
   artefacts remain `AWAITING_QA`; P0–P9 are not accepted.
6. **B6 no target compute:** 16-vCPU host does not exist; AWS quota request
   `CASE_OPENED`; staging is 8 vCPU CPU-only; no GPU anywhere.
7. **B7 local LLM unusable:** `qwen2.5:7b` measured 0.79 tok/s generation (0.40 GB
   model is too weak for serious research); `blm-expert` is only on staging.
8. **B8 no production wiring:** no committed, tested endpoint; no immutable prediction
   log; no feedback/retraining loop. The uncommitted `api.py` / `peak_model.py` draft is
   superseded and must not be deployed.
9. **B9 research standard not executed:** no per-`competition_slug` profiles, no
   league-specific/pooled/hierarchical benchmark, no walk-forward test, no
   eligibility/coverage audit, no separate bankroll/odds policy evaluation.

### 7.6 Estimated remaining work (measured vs estimated)

**Measured (git/test evidence):**
- 2 research cycles (commits `a2eba4d`, `bd9dbb1`) produced on 2026-12-18.
- 23 targeted tests pass in 0.75 s.
- Bounded samples: v1 11,251 games / 84,725 examples; v2 3,774 games / 28,176 examples.
- Current gate status: 0/12 MVP gates complete, 2.5/12 partial credit.

**Estimated effort (judgement, not measured):**
- Phase A after blockers clear: **3–6 engineering weeks** — DB repair/backup and
  collection restore (days, once storage permits); full-population dataset + coverage
  audit (3–5 days); committed prediction endpoint + immutable logging + reconciliation
  (1–2 weeks); tests + independent QA (≈1 week); then **2–4 weeks calendar** shadow run.
- Phase B: **4–8 weeks** research/validation effort, gated on adequate settled data
  and clean full-population splits.
- Phase C: **2–4 weeks** engineering for 24/7 orchestration, monitoring, backups and
  controlled retraining, after B1–B9 are resolved.
- **Earliest realistic minimum viable operation:** no earlier than **6–8 weeks after
  B1–B6 are cleared**, including the shadow observation window. No start date exists
  today because B1–B6 are unresolved. Estimates exclude time waiting for owner approvals,
  AWS quota, and independent QA.

---

## 8. Final summary in simple English

**What we have**
- Two research versions (C0001, C0002) with scripts, model files, reports and 23
  passing tests on bounded samples.
- Working ideas: peak/running-min timing probabilities, value bands, movement sizes,
  and a first price-aware entry screen.
- Ollama running locally with `qwen2.5:7b` and `qwen2.5:0.5b`; staging EC2 running
  `blm-expert` (BLM-tuned 7B) and a dashboard/API.

**What we still need**
- A healthy, backed-up database and a running collector/server so live predictions
  have real input and real outcomes.
- Full-population dataset with coverage/eligibility audit; per-league (competition)
  and walk-forward validation; independent QA.
- Committed production prediction endpoint that fails closed; immutable prediction
  log; settlement reconciliation; dashboard; 24/7 monitoring and controlled retraining.
- A proper compute host and verified backups; currently 6.3 GB disk free, no target
  EC2 host, no GPU.

**What the installed model can do**
- Local `qwen2.5:7b` can answer short prompts only — about 0.79 tokens/s on this
  laptop; unusable for real research. It cannot read the repo or datasets by itself.
- Staging `blm-expert` runs on EC2 and can assist with BLM questions, but it is not the
  numerical prediction model and has no automatic data access.

**What the research agent must still build and train**
- Full-population, leakage-tested datasets; stronger models; league-aware validation;
  price-aware entry testing with real odds and settling.
- Production integration and logging; outcome feedback; drift/error monitoring;
  automatic challenger training (promotion stays owner-gated).
- The LLM is not the predictor; the statistical models are. LLM fine-tuning is not
  possible on this laptop (no GPU, limited RAM).

**Are we close to a first operational release?**
- **No.** Research prototypes exist, but no production gate is complete. It is
  realistically 6–8 weeks after the hard blockers are cleared, including a shadow
  observation window. No code has been promoted and no betting behavior changes.

**What happens immediately after this report**
1. Operator decisions on storage cleanup, DB repair, restoring collector/server, and
   provisioning/using EC2 compute.
2. Resolve quota/QA access and run full-population dataset/coverage audit.
3. Commit only reviewed production wiring (not the superseded draft), then shadow-run
   and evaluate. Until a gate passes, the feature remains research only.

---

## Evidence index

- `scripts/peak_runmin_research.py` (commit `a2eba4d`)
- `scripts/peak_runmin_research_v2.py` (commit `bd9dbb1`)
- `tests/test_peak_runmin_research_2026_12_18.py`, `tests/test_peak_runmin_research_v2_2026_12_18.py`
  — **23 passed in 0.75 s** (`BLM_ALLOW_HEAVY_TESTS=1 python3 -m pytest ... -q`, 2026-12-20)
- `ml/models/peak_runmin_v1/`, `ml/models/peak_runmin_v2/`
- `docs/analysis/PEAK_RUNMIN_RESEARCH_2026-12-18.md`,
  `docs/analysis/PEAK_RUNMIN_RESEARCH_V2_2026-12-18.md`,
  `docs/analysis/PEAK_DISTRIBUTION_CROSS_LEAGUE_RESEARCH_STANDARD.md`
- `docs/BLM_MILESTONE_REGISTER.md` (C0001/C0002 `AWAITING_QA`)
- `docs/EC2_EXECUTION_AUDIT_2026-12-20.md` and its addenda
- `docs/analysis/EC2_UPGRADE_DISCOVERY_2026-12-17.md`
- `docs/architecture/BLM_AUTONOMOUS_AI_ARCHITECTURE.md` (proposed)
- `STATUS.md` entries 2026-12-17 → 2026-12-20

**State of this assessment:** assessment only, no feature promotion. C0001 and C0002
remain `AWAITING_QA`; P0–P9 are not accepted. No code, DB, service or boot change was
made for this report other than adding this document and updating `STATUS.md` and the
milestone register.
