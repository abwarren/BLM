# BLM Milestone Register

## M1 — Infrastructure and storage audit (2026-12-24) — COMPLETE
- EC2 t3.2xlarge audited. EBS gp3 expanded to 400 GB after snapshot.
- Root free space raised to 8.7 GB. DB integrity verified.

## M2 — Local 7B model (2026-12-24) — COMPLETE
- Ollama active. `blm-expert:latest` verified on CPU (8K context, 5.5 GB RAM).

## M3 — TCN and prediction ledger (2026-12-24) — COMPLETE
- Multi-stage TCN with prediction ledger wired.
- 10,000-game CPU run finished; 9,440 ledger rows; tests 4 passed.
- Report: docs/analysis/TCN_PHASE9_10000_GAME_RUN_2026-12-24.md.

## M4 — Live feedback loop and production verification — PENDING
- Capture live outcomes, evaluate errors, controlled retraining, full tests.

## M5 — Second-Half Peak V1 (2026-12-24) — COMPLETE (research only)
- 76,351 eligible games; LightGBM peak MAE 8.04 vs baseline 14.54.
- Immutable halftime prediction ledger and tests.
- Reports: SECOND_HALF_PEAK_V1_DATA_READINESS.md, SECOND_HALF_PEAK_V1_RESULTS.md.
- Not deployed.

## M6 — Second-Half Peak V2 knowledge layer + RAG (2026-12-24) — COMPLETE (research only)
- Time-aware statistics and comparable-game retrieval; RAG safety filters.
- Stable knowledge features: no material gain; raw global stats drift and hurt.
- Report: SECOND_HALF_PEAK_V2_KNOWLEDGE_LAYER.md. Tests: 15 passed.
- Not deployed.

## M7 — Second-Half Peak V1 statistical knowledge layer (2026-12-24) — COMPLETE (research only)
- Distributions, halftime-conditioned averages, Q1/Q2 patterns, comparable retrieval + RAG.
- Report: SECOND_HALF_PEAK_V1_KNOWLEDGE_RESULTS.md. Tests: 17 passed.
- Not deployed.
