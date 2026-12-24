# Best UNDER V3 — Local LLM 0.5B vs 1B Benchmark v2 (corrected evaluation)

Date: 2026-12-24
Host: EC2 `blm-stage-cpt`, CPU only (8 vCPU, no GPU)
Code: `ml/best_under_v3/llm_benchmark.py`
Tests: `tests/best_under_v3/test_llm_benchmark.py` (11 passed)
Results JSON: `docs/analysis/BEST_UNDER_V3/llm_benchmark_v2.json`
Models: `qwen2.5:0.5b` (494M) and `llama3.2:1b` (1.2B), via Ollama on port 11435.
Temperature 0, seed 42.

## 1. What was wrong in v1 and what changed

v1 had an unconstrained prompt, a small case set with assumed expected labels,
no schema check, no consistency check, and mixed rule reasoning with arithmetic.
v2 fixes the evaluation:

- **Expected answers come from deterministic oracles** (`oracle_entry`,
  `oracle_error`, `oracle_ev`). A unit test verifies every expected label and
  EV equals the oracle before the benchmark runs.
- **Rules are explicit and constrained.** Decision rule:
  1. `current_ev >= future_ev` and `current_ev > 0` -> ENTER
  2. else `future_ev > current_ev` and `future_ev > 0` -> WAIT
  3. else -> REJECT.
  A worked example is included. The model is told not to recalculate.
- **Expanded cases.** Decision: 14 cases (was 4), each repeated 3 times
  (42 runs). EV calculation: 8 cases. Error classification: 9 cases (was 4).
  RAG answers: 6. Total 65 calls per model.
- **Boundary and contradictory inputs.** Equal positive EVs (-> ENTER), equal
  zero EVs (-> REJECT), current 0 / future positive, current positive / future 0,
  negative-to-positive and positive-to-negative transitions, both negative,
  tiny values; error rules tested at exact +2 / -2 boundaries, `last_progress`
  exactly 90 (not censored), and conflicting conditions.
- **Strict JSON vs schema.** `strict_json` requires the raw response to parse
  directly as a JSON object. `lenient_json` allows markdown fences or prose.
  Schema checks require exact keys: decision `{entry, confidence, reason}` with
  `entry` in ENTER/WAIT/REJECT and confidence in [0,1]; EV `{ev}` numeric.
- **Consistency.** Each decision case runs 3 times; consistency counts cases
  with the same entry in all 3 runs.
- **Separated metrics.** Rule application (decision from given EVs), numerical
  calculation (EV arithmetic), error categorisation and RAG grounding are scored
  separately.

## 2. Results

| Metric | qwen2.5:0.5b | llama3.2:1b |
|---|---|---|
| Latency median / p95 (s) | 0.94 / 2.38 | 1.68 / 6.02 |
| Latency mean / max (s) | 1.07 / 4.73 | 2.59 / 8.82 |
| Tokens per second (median) | 50.0 | 21.4 |
| Loaded model RAM (MB) | 486 | 1,524 |
| RAG grounded | 6 / 6 | 6 / 6 |
| Decision correct (first run, 14 cases) | 5 / 14 (35.7%) | 5 / 14 (35.7%) |
| Decision correct in any of 3 runs | 5 / 14 | 5 / 14 |
| Decision consistency across 3 runs | 13 / 14 (92.9%) | 14 / 14 (100%) |
| Decision strict JSON (raw parses) | 0% | 100% |
| Decision lenient JSON (fences allowed) | 100% | 100% |
| Decision schema valid | 42 / 42 | 42 / 42 |
| EV calculation correct (tol 0.01) | 1 / 8 (12.5%) | 0 / 8 (0%) |
| EV strict JSON | 0% | 0% |
| EV schema valid | 8 / 8 | 1 / 8 |
| Error category correct (9 cases) | 3 / 9 (33.3%) | 1 / 9 (11.1%) |

## 3. Diagnostic: simple comparison and arithmetic

A minimal 5-prompt diagnostic was run to separate number comparison from rule
logic. Both models answered "Yes" to "Is 0.03 greater than 0.11?" (correct
answer: No). They also failed simple EV arithmetic
(`0.55 * 0.9 - 0.45`; 0.5B replied 0.5). So the decision failures start at
basic decimal comparison and arithmetic, not only at the multi-branch rule.

## 4. Conclusions

- The corrected evaluation shows the same result as v1 for rule decisions:
  both 0.5B and 1B apply the entry rule correctly in only 5 of 14 cases and
  fail 64% of entry tests, even with precomputed EVs, explicit rules and no
  arithmetic required. They are also consistently wrong (92.9% / 100%
  consistency), so repeated sampling does not fix it.
- **These results do not prove that every 1B model cannot work.** They show
  that these two models, as served by Ollama with this prompt protocol, fail
  numerical comparison, EV arithmetic and multi-branch rule application.
- **What 0.5B and 1B do well:** short RAG-grounded answers (6/6), valid JSON
  after fence handling (100%), and fast low-RAM execution.
- **Decision:** do not move to a 7B model for decision logic. The ENTER / WAIT /
  REJECT decision and all EV calculations must run in deterministic code.
  0.5B is sufficient for short grounded explanations of decisions the numerical
  engine has already made. Prediction-error labels should also come from
  deterministic rules; the LLM may only write the explanation.
- Future LLM tests, if any, should split tasks into simple boolean sub-questions
  with tool calling, or use function calling where the model only selects an
  action and the host computes the comparison.

## 5. Limitations

- Small task set (65 calls per model), single seed, CPU only, one host.
- 1B model runs in a user-space Ollama store on port 11435 because the system
  Ollama service could not write its key file. The system service (11434) was
  not changed.
- Results apply to these two models and this prompt protocol.
