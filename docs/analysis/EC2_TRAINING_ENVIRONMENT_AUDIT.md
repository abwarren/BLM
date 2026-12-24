# EC2 Training Environment Audit (Best UNDER V3, Phase 0)

Date: 2026-12-24
Host: `blm-stage-cpt` (16.28.142.195), SSH alias `blm-stage-cpt`
Repository on EC2: `/home/ubuntu/blm`
Remote: `git@github.com:abwarren/BLM.git`

## 1. Instance and OS (verified on host)

- Kernel: Linux 7.0.0-1021-aws, Ubuntu 24.04.
- CPU: 8 vCPU (Intel Xeon Platinum 8259CL, 4 cores / 8 threads).
- RAM: 30 GiB total; ~29 GiB available at audit time.
- GPU: none (`nvidia-smi` not present).
- Disk: single Amazon EBS volume `nvme0n1` 400 GiB (ROTA=0). No separate HDD.
  - `/` 29 GiB, 70% used, 8.6 GiB free.
  - `/srv/blm/data` (`nvme0n1p17`) 364 GiB, 25% used, 274 GiB free.
- No ATA errors or degraded HDD were found on this host; the earlier disk
  pressure reports refer to the old data layout. Current free space on
  `/srv/blm/data` is 274 GiB.

## 2. Python environment

- `/home/ubuntu/blm/.venv`, Python 3.12.3.
- Installed: numpy 2.5.4, pandas 3.1.0, lightgbm 4.7.0, scikit-learn 1.10.0,
  scipy 1.18.1, torch 2.16.0+cpu, joblib 1.6.0, pytest 9.1.1.
- CPU-only PyTorch; no CUDA.

## 3. Local LLM

- Ollama service is running.
- Installed models include `blm-expert:latest` (qwen2.5-coder 7.6B, Q4_K_M),
  `qwen2.5-coder:7b`, and `qwen2.5:0.5b`.
- No 1B model is installed yet; `qwen2.5:0.5b` is the smallest present.
  Full 1B suitability benchmark is Phase 10.

## 4. BLM services on EC2

- `blm-stage.service` is active (dashboard/API only; collector disabled,
  betting authority off).
- `ollama.service` is active.
- No collector runs on EC2. EC2 is not collecting live data.

## 5. Data storage on EC2 (`/srv/blm/data`)

- `live/blm_metrics_clean.db`: clean tables used for research.
  - `clean_games` 88,021; `clean_observations` 14,092,480;
    `clean_market_observations` 9,700,757; `clean_projections` 11,941,892.
- `resilience`: read-only connections with `model=ro` are used for audits.
- Research artefacts are written under `/srv/blm/data/research/best_under_v3/`.
- Models and checkpoints: `/srv/blm/data/models/` (light, checkpoints fit
  easily in 274 GiB free).

## 6. Repository state

- Branch at audit start: `research/blm-specialized-1b-agent` (clean tree),
  HEAD `3b711bf`.
- New research branch created: `research/best-under-opportunity-v3`.
- Existing research preserved: Second-Half Peak V1/V2, TCN package, 70–80%
  band model. No existing files were changed except `STATUS.md`.
- EC2 has no GitHub SSH key (`git@github.com` permission denied). Pushing is
  done by transferring the branch to the operator workstation, which has the
  repository remote and push access.

## 7. Training recommendation

- Use `/srv/blm/data/research/best_under_v3/` for datasets and checkpoints.
- CPU training only; keep experiments sequential with 8 vCPU.
- LightGBM and quantile baselines fit within hours on the 264k-row train split.
- No infrastructure change or resize is needed.
