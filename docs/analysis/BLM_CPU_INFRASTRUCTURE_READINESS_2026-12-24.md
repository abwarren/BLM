# BLM CPU Infrastructure Readiness Report (2026-12-24)

## 1. Instance and health
- Instance: `blm-stage-cpt`, `i-0d6c4d01114f52bf4`, type `t3.2xlarge`, zone `af-south-1a`.
- SSH works as `ubuntu` at `16.28.142.195`.
- CPU: 8 vCPU (Intel Xeon Platinum 8259CL), RAM: 30 GiB, swap: 0.
- `blm-stage.service` active; `server.py` running. Health OK.
- Ollama active.
- AWS quota: G/VT and P on-demand vCPU quota = 0. No new GPU instance is used or required.

## 2. Storage
- EBS volume `vol-07e854ea322adb1a5`: gp3, expanded from 200 GB to 400 GB, 3000 IOPS, 125 MB/s, encrypted, status `ok`, no events.
- Snapshot before expansion: `snap-0ba7f0a9b01e4ef2d` (completed).
- Filesystems:
  - `/` (root): 29 GB, 20 GB used, 8.7 GB free (69%).
  - `/srv/blm/data`: 364 GB, 90 GB used, 274 GB free (25%).
- Root pressure resolved by moving Ollama models (4.8 GB) to `/srv/blm/data/ollama/models` and setting `OLLAMA_MODELS` via systemd drop-in.
- I/O test on data disk: write about 163 MB/s, cached read 7.8 GB/s.
- Disk errors: no ATA, NVMe, or I/O errors in current or previous boot kernel logs. The only disk is the EBS NVMe volume. If errors return, enable `smartmontools`/`nvme-cli` monitoring and snapshot before changes.

## 3. Databases
- `blm_pokerbet.db` (17 MB): `quick_check` ok, 2768 games, 2768 results.
- `blm_metrics_clean.db` (275 MB): `quick_check` ok, 2760 games, 367,964 observations.
- Live TCN DB `/srv/blm/data/live/blm_metrics_clean.db` (16 GB): 88,021 games, 14,092,480 observations (audited).
- `blm_ts.db`, `blm.db`, `blm_historical.db`, `blm_betting.db`, `blm_auth.db`: `quick_check` ok.
- Backups exist under `/srv/blm/data/backups/local/`; no backup was deleted or overwritten.

## 4. Git protection
- Pre-existing working tree (123 files) protected in commit `75a89556c4f9d619df020827f8eef29a35966b64` on branch `research/blm-specialized-1b-agent`.
- Additional safety copies in `/srv/blm/data/backups/git-safe-2026-12-24/`: full refs bundle, working tree tar, uncommitted diff, status list.
- TCN run outputs under `ml/tcn/runs/` are excluded from commits.

## 5. Local 7B model
- Ollama 0.40.23 active.
- Model `blm-expert:latest` (Qwen2 7.6B, Q4_K_M), 8192 context, 100% CPU.
- Test result: 23.3 s cold response, about 5.5 GB RAM used.
- Model files are on the data disk. No GPU/CUDA dependency.

## 6. TCN and feedback loop
- Data-quality audit complete: 88,021 clean games, 88,021 observations, 0 duplicate groups; 80,978 label-valid games.
- Prediction ledger connected to multi-stage validation predictions. Smoke run wrote 400 rows.
- Larger CPU run started: 10,000 games, 8 epochs, 5 cutoffs, low priority (`nice -n 10`, 6 threads), log `ml/tcn/runs/multistage_10000.log`, output `ml/tcn/runs/multistage_10000/`, ledger `prediction_ledger.db`.

## 7. Remaining work
- Finish 10,000-game TCN run and verify ledger.
- Add live prediction feedback capture and scheduled retraining guard.
- Run full production verification tests.
- Monitor t3 CPU credit balance (currently 4608, max) and disk usage.
