# BLM 1B Revised Directive (2026-12-23)

Scope narrowed to BLM operational competence only. General reasoning ambitions removed.

## Target
- A fine-tuned 1B model, quantized to 4-bit, as the permanent BLM agent.
- The 7B model stays available but unloaded during normal operation.

## Focus
The 1B must reliably perform BLM operations:
- Understand the task.
- Select the correct tool.
- Supply valid arguments.
- Interpret the result.
- Detect errors.
- Retry safely.
- Record what happened.
- Escalate when uncertain.

## Out of scope
- General conversation or broad reasoning.
- Replacing numerical prediction models (TCN, LightGBM, XGBoost).
- Automatic production promotion.
- Loading historical games into the model context.

## Validation
- Benchmark on real BLM tool tasks, not general benchmarks.
- Measure tool selection, argument validity, error detection, retry safety, escalation, latency, RAM.
- Keep the 7B as fallback until the 1B passes.

## Constraints
- No production replacement without approval.
- Preserve every model version.
- No training on unverified agent conclusions.
