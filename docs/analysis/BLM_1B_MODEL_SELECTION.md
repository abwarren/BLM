# BLM 1B Model Selection (2026-12-23)

## Candidates evaluated

| Model | Params | License | Ollama | Tool calling | Context | Notes |
|---|---|---|---|---|---|---|
| Qwen2.5-1.5B-Instruct | 1.5B | Apache 2.0 | Yes (qwen2.5:1.5b) | Yes (same family as 7B) | 32k | Same architecture family as existing blm-expert 7B; best fit for transfer of BLM system prompt and tool schemas. |
| Qwen3-1.7B | 1.7B | Apache 2.0 | Yes (qwen3:1.7b) | Yes | 32k | Newer generation; stronger reasoning but slightly larger and less tested in this repo. |
| Llama-3.2-1B-Instruct | 1B | Llama 3.2 Community | Yes (llama3.2:1b) | Limited | 128k | Very small; tool calling weaker; license has usage restrictions. |
| Gemma-2-2B-IT | 2B | Gemma Terms | Yes (gemma2:2b) | Limited | 8k | Larger than target; different family; less compatible with existing Qwen tooling. |
| Qwen2.5-0.5B-Instruct | 0.5B | Apache 2.0 | Yes (qwen2.5:0.5b) | Completion only | 32k | Already present; too small for reliable tool use; useful as lower bound baseline. |

## Selection

Primary candidate: **Qwen2.5-1.5B-Instruct** (`qwen2.5:1.5b`).

Reasons:
- Same Qwen2 family as the existing 7B `blm-expert`, so system prompts, tool schemas, and chat templates transfer directly.
- Apache 2.0 license, commercial use allowed.
- Ollama-ready with tool capability.
- 1.5B is close to the 1B target while retaining enough capacity for structured JSON and tool selection.
- Lower RAM and faster CPU inference than 7B.

Fallback candidate: **Qwen3-1.7B** if Qwen2.5-1.5B underperforms on tool calling.

Baseline lower bound: **Qwen2.5-0.5B** (already installed) for measuring the minimum viable size.

## Next steps

1. Pull `qwen2.5:1.5b` into Ollama (research only, no production change).
2. Build a BLM-specific benchmark of at least 100 tasks (Phase 5).
3. Measure base 1.5B vs 7B on those tasks before any fine-tuning.
4. Only fine-tune if the base model shows a clear gap that training data can close.

No model has been promoted. The 7B remains the active assistant.


## Evaluation priority (added 2026-12-23)

Tool execution reliability is more important than conversational intelligence.

The 1B model must reliably:
- Understand the task.
- Select the correct tool.
- Supply valid arguments.
- Interpret the result.
- Detect errors.
- Retry safely.
- Record what happened.
- Escalate when uncertain.

Benchmark tasks must score tool selection, argument validity, error detection, retry safety, and escalation. Conversational quality is secondary.

Models without tool-calling support (for example qwen2.5:0.5b) cannot pass this benchmark and must not be promoted, even if they score well on text tasks.
