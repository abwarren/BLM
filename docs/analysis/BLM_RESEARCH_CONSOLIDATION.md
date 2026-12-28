# BLM Research Consolidation

**Audit date:** 2026-12-29
**Scope:** disposition of every existing research area. Nothing was deleted,
retrained, merged or promoted.

## 1. Disposition table

| Research area | Components | Disposition | Reason |
|---|---|---|---|
| Peak / Running-Minimum v1 (timing, band, done) | `scripts/peak_runmin_research.py`, `ml/models/peak_runmin_v1/` | **RESEARCH ONLY** (AWAITING_QA) | Strong done-AUC (~0.85), weak band accuracy (~0.18); no price/EV evaluation; bounded sample |
| Peak / Running-Minimum v2 (value bands, delta regression, entry research) | `scripts/peak_runmin_research_v2.py`, `ml/models/peak_runmin_v2/` | **RESEARCH ONLY** (AWAITING_QA) | Value signal present (MAE ~4 pts), timing weak, entry screening below break-even |
| Peak Value four-target live module | `blm_v4/peak_value_model.py`, `blm_v4/api.py` wiring | **IMPROVE** | Good value MAE (5.0 vs 7.45 pts on probe); timing band accuracy ~0.17; uncommitted rewrite breaks its test |
| Coverage audit + label reconciliation | `scripts/peak_runmin_coverage_audit.py`, `ml/models/peak_runmin_coverage_v1/` | **RETAIN** | Read-only evidence base; 11 tests pass |
| Peak 70–80 Band Recognition V1 | `scripts/peak_70_80_*.py`, `data/peak_70_80_v1/` | **RESEARCH ONLY — negative result** | F1 0.099, AUC 0.545 on 1,000 test games; keep as documented failed experiment |
| TCN package | `ml/tcn/` | **RESEARCH ONLY** | Timing MAE better than tabular baselines on 2,000 games; magnitude worse; torch not installed locally; checkpoints only on EC2 |
| Old production draft peak model | `blm_v4/peak_model.py`, `scripts/train_*peak*`, 4 `ml/models/*_logreg.json` | **RETIRE (archive, do not delete)** | Superseded by v1/v2; random split; no baseline or tests; untracked |
| Duplicate logistic artefacts | `ml/models/peak_done_logreg.json` etc. vs `ml/models/peak_runmin_v1/*.json` | **MERGE / deduplicate later** | Same model family stored twice |
| High-Confidence Opportunity Engine v1 | `blm_v4/anticipatory_opportunity/`, `ml/models/opportunity_engine_v1/`, branch `research/high-confidence-opportunity-v1-ec2` | **IMPROVE** | Scaffold + 50-game bounded train exist; no evaluation report; split code needs review |
| High-Confidence Opportunity v2 | not present in this checkout | **MISSING** | No artefact found on main branch |
| Pattern catalogue, cohort, variance, lifecycle, ablation, decision-quality studies | analysis notes in `analysis/`, scripts under `scripts/analysis_*` | **PARTIAL / UNCONSOLIDATED** | Many dated one-off analyses; no single catalogue |
| BLM Statistical Intelligence — pace, alert rule, fingerprints, Trap Meter | `blm_v4/projection.py`, `blm_v4/live_analytics/*`, `blm_v4/api.py::_detect_signals` | **RETAIN** (operational) | Production alert condition unchanged; fingerprints/traps are descriptive and gate nothing |
| Injury/rotation volatility, blowout distortion, team-total mismatches | no implementation found | **MISSING** | Mentioned in plans only |
| RAG knowledge base | `rag/blm_context.db`, `rag/*.py`, `docs/rag/` | **RETAIN / IMPROVE** | Works, dependency-free; needs rebuild after major changes |
| LLM/training infrastructure | `docs/BLM_MODEL_SPEC.md`, `ml/concepts`, `ml/datasets`, `ml/training` | **RESEARCH ONLY** | Scaffolding only; no fine-tuning; no LLM training started |
| Second-Half Peak V1/V2 knowledge layer, Best UNDER V3, censoring/settlement audits, LLM benchmark | branch `research/blm-3b-specialist`; `/home/ubuntu/blm/ml/best_under_v3/qwen_reasoner.py` | **RESEARCH ONLY — needs branch consolidation** | Not on the active branch; one reasoner file lives outside git |

## 2. Best existing system (evidence-based)

- **Numerical value prediction:** Peak Value v2 (logistic value models), value
  MAE ~5.0 pts vs 7.45 current-line baseline on a 743-game chronological probe.
  This is the only component with a clear edge over a simple baseline **on value**.
- **Timing classification:** TCN shows the best timing MAE (14.6 vs 22.4
  progress points) on a small 2,000-game run. Not validated at scale.
- **Opportunity selection:** no model has demonstrated 90% (or even
  break-even) profitability. No selection engine is usable yet.
- **Best performing opportunity cohorts:** not established — no cohort study
  with settled outcomes and available odds has been completed.

## 3. Rules kept for the consolidated system

1. Numerical models produce predictions.
2. The deterministic opportunity engine evaluates and filters.
3. The LLM only explains evidence.
4. No model is promoted without independent QA and chronological test evidence.
5. `NO BET` / `NO_OPPORTUNITY` is a valid output.
6. Existing BLM weighting/betting config is preserved unchanged.

## 4. Duplicate implementations found

- Peak/runmin logistic models stored in two places (`ml/models/*.json` and
  `ml/models/peak_runmin_v1/`).
- Two peak modules: `blm_v4/peak_model.py` (draft) and
  `blm_v4/peak_value_model.py` (four-target).
- TCN exists in the repo (`ml/tcn/`) and on EC2 (`/home/ubuntu/blm/ml/tcn/`).
- Peak 70–80 "TCN" is an MLP proxy, not the TCN package — same name, different
  model.
- Peak/runmin label definitions exist in v1, v2, 70–80 V1 and coverage audit;
  reconciliation note exists (`PEAK_RUNMIN_LABEL_RECONCILIATION_2026-12-21.md`)
  but there is no single canonical label spec.
