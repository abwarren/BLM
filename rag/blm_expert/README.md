# BLM Expert — RAG + Ollama

A RAG (Retrieval-Augmented Generation) setup that makes a 7B coder model a BLM expert.

## Components

- `SYSTEM_PROMPT.md` — Core BLM definitions and rules (baked into the model).
- `Modelfile` — Ollama Modelfile to create the `blm-expert` model.
- `blm_ask.py` — RAG query tool: retrieves context from `rag/blm_context.db` (FTS5) and queries Ollama.

## Usage

```bash
cd /home/ubuntu/blm

# Ask a question (RAG + model)
python3 rag/blm_expert/blm_ask.py "What is the under alert trigger condition?"

# Show retrieved sources
python3 rag/blm_expert/blm_ask.py --show-sources "explain rung"

# Filter by file type or path
python3 rag/blm_expert/blm_ask.py --kind py --path under_alert "trigger condition"

# Skip retrieval (model knowledge only)
python3 rag/blm_expert/blm_ask.py --no-rag "Define the traded cohort"

# Use a different model
python3 rag/blm_expert/blm_ask.py --model qwen2.5-coder:7b "question"

# Direct Ollama chat
ollama run blm-expert
```

## Model

- Base: qwen2.5-coder:7b (7.6B params, Q4_K_M quantization)
- Created as: blm-expert:latest
- Context: 8192 tokens
- Temperature: 0.2

## Requirements

- Ollama service running (systemd: ollama.service, enabled)
- rag/blm_context.db built (run `python3 rag/build_context.py`)
- Python 3.12+ (stdlib only, no extra packages)

## Rebuild index

```bash
python3 rag/build_context.py
```
