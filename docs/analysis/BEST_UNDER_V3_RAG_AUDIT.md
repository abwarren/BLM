# Best UNDER V3 — RAG Audit and Rebuild (Phase 4)

Date: 2026-12-24
Code: `ml/best_under_v3/rag_v3.py`, `ml/best_under_v3/rag_eval_v3.py`,
`tests/best_under_v3/test_rag_v3.py`
New index: `rag/best_under_v3/best_under_v3_kb.db`
Archived old index: `rag/archive/second_half_peak_kb_173chunks_2026-12-24.db`
Evaluation JSON: `docs/analysis/BEST_UNDER_V3/rag_eval_v1.json`
Scope: research only.

## 1. Audit of the existing RAG index

The old Second-Half Peak V1 index is `rag/second_half_peak_kb.db`
(173 chunks: 137 methodology, 36 results). It was built by
`ml/second_half_peak/rag.py` from 13 `docs/analysis/*.md` files
(INFRASTRUCTURE_AUDIT 30 chunks, SECOND_HALF_PEAK_V1_RESULTS 18,
TCN_PHASE1_DATA_READINESS 17, IMPLEMENTATION_PLAN 15, TCN_PHASE8 13, etc.).

Defects found:
- **Retrieval returns nothing for natural-language questions.** The retriever
  quotes every token and lets SQLite FTS5 use AND semantics with no fallback.
  Tested queries that returned 0 chunks: "future peak market line",
  "what is the predicted future peak line", "future minimum market line",
  "expected value under", "peak timing".
- **No V3 target definitions exist in the index.** The index was built before
  V3 documents existed.
- **Obsolete V1 definition can be retrieved.** The index contains
  cumulative-`total_points` peak methodology from Second-Half Peak V1 and has no
  version or approval metadata to mark it superseded.
- **Missing metadata.** Schema has only `id, rel_path, kind, created_at, title,
  chunk_no, content`. There is no research version, target type, model version,
  document type, data source or approval status. `kind` is a filename heuristic
  (`methodology` vs `results`).
- **Fixed created_at** value `2026-12-24T00:00:00Z` for every chunk, so time
  filters are weak.
- The repository-wide `rag/blm_context.db` (21,404 chunks, built 2026-12-17)
  indexes code, schemas and commits. It is a code search index, not a V3
  knowledge base.

Decision: the old index is unsuitable for V3. It is preserved unchanged and
archived; V3 gets a new index.

## 2. New V3 knowledge base

`rag/best_under_v3/best_under_v3_kb.db` is built by `ml.best_under_v3.rag_v3`
from curated V3 documents, with section-level markdown chunks (target size
≤ 900 chars) and FTS5 BM25 search.

Metadata stored per chunk: `doc_id, rel_path, title, chunk_no, content,
doc_type, target_type, research_version, model_version, data_source,
approval_status, status, created_at`.
- Index size after adding the V3 report documents: 101 chunks from 8 documents.
- V3 current docs: `research_version = v3`, `approval_status = research_only`,
  `status = current`.
- Second-Half Peak V1 docs: `doc_type = legacy_v1`,
  `approval_status = superseded`, `status = superseded`,
  `model_version = second_half_peak_v1`.

Retrieval changes:
- Query tokens are OR-ed with prefix matching, so natural-language questions
  retrieve results.
- BM25 ranking plus a small boost for chunks whose `target_type` matches the
  question intent.
- Default filters: `status = current`, optional `doc_type`, `target_type`,
  `max_created_before`. Superseded V1 chunks are excluded unless
  `allow_superseded=True`. Obsolete cumulative-score peak text cannot silently
  override the future peak market line definition.
- RAG only explains; it does not compute numerical predictions.

## 3. Retrieval evaluation

36 representative questions cover: future peak market line, peak timing,
future minimum line, retracement, V1 failure, data availability, expected
value, waiting vs entering, causal features, approved model, limitations,
censoring, populations, settlement, push rules, checkpoints, leakage,
metrics, RAG metadata, LLM policy, training split and feedback loop.

Results (top-3 retrieval, default current-only filters):

| Metric | Result |
|---|---|
| Questions | 36 |
| Top-1 keyword hit | 30 / 36 (83.3%) |
| Top-3 keyword hit | 36 / 36 (100%) |
| Mean reciprocal rank | 0.9074 |
| Superseded V1 chunks in default top-3 | 0 |

Five questions hit at rank 2 only (broad/high-confidence populations,
verified final score count, leakage prevention, final-total vs market-peak
difference, chronological split). No question missed.

## 4. Reproduce

```
cd /home/ubuntu/blm
.venv/bin/python -m ml.best_under_v3.rag_v3 build \
  --db rag/best_under_v3/best_under_v3_kb.db
.venv/bin/python -m ml.best_under_v3.rag_eval_v3
.venv/bin/python -m pytest tests/best_under_v3/test_rag_v3.py -q
```

Rebuild the index whenever a V3 document changes or is added to `DOC_SPECS`.
