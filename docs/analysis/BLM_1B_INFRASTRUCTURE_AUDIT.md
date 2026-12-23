# BLM 1B Infrastructure Audit (2026-12-23)

Repository: `/home/ubuntu/blm` (existing EC2)
Branch: `research/blm-specialized-1b-agent`
Commit base: `7fb895c46bfe7fc4a5d14d2822f8e2782d04df8a`

## 1. EC2 instance

- Instance type: `t3.2xlarge` (from prior metadata; IMDS query returned empty in this session).
- Region/zone: `af-south-1a`.
- Account: `243047261878`.
- CPU: 8 vCPU, Intel Xeon Platinum 8259CL @ 2.50 GHz, 4 cores / 2 threads per core, 1 socket.
- RAM: 30 GiB total, 5.7 GiB used, 25 GiB available, no swap.
- GPU: none (`nvidia-smi` not installed).
- Disk root (`/`): 29 GiB total, 25 GiB used, 4.0 GiB free, 86% used.
- Disk data (`/srv/blm/data`): 167 GiB total, 85 GiB used, 82 GiB free, 52% used.
- Disk health: `smartctl` not available; no SMART check performed. Free space is the limiting factor on root.

## 2. Ollama and models

- Ollama: 0.40.23, service active.
- Models present:
  - `blm-expert:latest` — qwen2, 7.6B params, Q4_K_M, context 32768, 4.7 GB. This is the existing 7B BLM model. System prompt defines BLM Expert.
  - `qwen2.5-coder:7b` — 7B, 4.7 GB.
  - `qwen2.5:0.5b` — 494M params, Q4_K_M, context 32768, 397 MB.
- No model currently loaded (`ollama ps` empty).
- Ollama supports tool calling (capability listed for 7B). The 0.5B model lists only completion.

## 3. Existing BLM agent and RAG

- RAG: `rag/blm_expert/blm_ask.py` uses SQLite FTS5 (`rag/blm_context.db`) + Ollama chat. Default model `qwen2.5-coder:7b`.
- Assistant code: `blm_v4/assistant/agent.py`, `tools.py`, `api.py`.
- Tool-calling interfaces exist in `blm_v4` (tools.py).
- No dedicated orchestration service for 1B; the 7B is the primary assistant.

## 4. Databases and storage

- PostgreSQL: not installed / inactive.
- SQLite databases: `blm.db`, `blm_v2.db`, `blm_historical.db`, `/srv/blm/data/live/blm_metrics_clean.db` (88,021 games, 14,092,480 observations).
- Historical data is large; do not load into LLM context. Use retrieval.

## 5. Python / ML dependencies

- Python 3.12.3 in `/home/ubuntu/blm/.venv`.
- PyTorch 2.16 CPU, LightGBM 4.7, XGBoost 3.5, scikit-learn 1.10, pandas 3.1, numpy.
- `transformers`, `peft`, `trl`, `datasets`, `accelerate` are NOT installed.
- No GPU libraries.

## 6. Resource constraints

- Root disk has only 4.0 GiB free. Installing training frameworks and downloading 1B models may exceed this.
- No GPU; all inference/training is CPU.
- 30 GiB RAM is enough for 1B inference and small fine-tuning, but not for large batch training alongside prediction services.

## 7. Risks and blockers

- Training frameworks must be installed on the data disk or a new volume to avoid filling root.
- No PostgreSQL; persistent memory must use SQLite or a new install.
- 0.5B model is below the 1B target; a 1B-class model must be pulled (for example Qwen2.5-1.5B or Qwen3-1.7B).
- The 7B model must remain untouched as fallback.

## 8. Conclusion

Infrastructure is sufficient for research and small fine-tuning, but storage and dependency gaps must be resolved before training. No large training jobs should start until these are addressed.
