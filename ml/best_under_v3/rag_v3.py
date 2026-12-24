"""Best UNDER V3 knowledge base (RAG) — FTS5 with metadata and version control.

Design:
- Section-level markdown chunks (heading + paragraphs, <= ~900 chars).
- Metadata per chunk: doc_id, rel_path, title, doc_type, target_type,
  research_version, model_version, data_source, approval_status, status,
  created_at.
- Default retrieval returns status='current' chunks only. Superseded V1
  cumulative-score-peak documents are excluded unless allow_superseded=True.
- Query: OR of prefix tokens (fixes the old AND-only retriever that returned
  nothing for natural-language questions), BM25 ranking plus a small boost for
  chunks whose target_type matches the question intent.
- RAG only explains; it never computes numerical predictions.

Build:
  .venv/bin/python -m ml.best_under_v3.rag_v3 build \
      --db rag/best_under_v3/best_under_v3_kb.db
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

REPO_ROOT = Path("/home/ubuntu/blm")
DEFAULT_KB = "/home/ubuntu/blm/rag/best_under_v3/best_under_v3_kb.db"
OLD_KB = "/home/ubuntu/blm/rag/second_half_peak_kb.db"
ARCHIVE_DIR = "/home/ubuntu/blm/rag/archive"

# Document registry. Add new V3 docs here and rebuild.
DOC_SPECS: List[Dict[str, str]] = [
    {
        "rel_path": "docs/analysis/BEST_UNDER_V3/BEST_UNDER_V3_KNOWLEDGE.md",
        "doc_id": "best_under_v3_knowledge", "doc_type": "methodology",
        "default_target": "methodology", "model_version": "none",
        "data_source": "clean_observations+clean_market_observations",
        "approval_status": "research_only", "status": "current",
        "created_at": "2026-12-24",
    },
    {
        "rel_path": "docs/analysis/PEAK_MARKET_LINE_TARGET_DEFINITION.md",
        "doc_id": "peak_market_line_target_definition", "doc_type": "target_definition",
        "default_target": "future_peak_line", "model_version": "none",
        "data_source": "clean_observations",
        "approval_status": "research_only", "status": "current",
        "created_at": "2026-12-24",
    },
    {
        "rel_path": "docs/analysis/PEAK_LABEL_CENSORING_AND_SETTLEMENT_AUDIT.md",
        "doc_id": "censoring_settlement_audit", "doc_type": "data_audit",
        "default_target": "data_quality", "model_version": "none",
        "data_source": "clean_observations+clean_snapshots+clean_games",
        "approval_status": "research_only", "status": "current",
        "created_at": "2026-12-24",
    },
    {
        "rel_path": "docs/analysis/EC2_TRAINING_ENVIRONMENT_AUDIT.md",
        "doc_id": "ec2_environment_audit", "doc_type": "infrastructure_audit",
        "default_target": "infrastructure", "model_version": "none",
        "data_source": "ec2 host + /srv/blm/data",
        "approval_status": "research_only", "status": "current",
        "created_at": "2026-12-24",
    },
    {
        "rel_path": "docs/analysis/BEST_UNDER_V3_RAG_AUDIT.md",
        "doc_id": "best_under_v3_rag_audit", "doc_type": "rag_audit",
        "default_target": "rag", "model_version": "none",
        "data_source": "repo docs",
        "approval_status": "research_only", "status": "current",
        "created_at": "2026-12-24",
    },
    {
        "rel_path": "docs/analysis/BEST_UNDER_V3_LLM_BENCHMARK.md",
        "doc_id": "best_under_v3_llm_benchmark", "doc_type": "llm_benchmark",
        "default_target": "llm_policy", "model_version": "none",
        "data_source": "ollama local models",
        "approval_status": "research_only", "status": "current",
        "created_at": "2026-12-24",
    },
    {
        "rel_path": "docs/analysis/SECOND_HALF_PEAK_V1_RESULTS.md",
        "doc_id": "second_half_peak_v1_results", "doc_type": "legacy_v1",
        "default_target": "legacy_v1", "model_version": "second_half_peak_v1",
        "data_source": "clean_observations",
        "approval_status": "superseded", "status": "superseded",
        "created_at": "2026-12-23",
    },
    {
        "rel_path": "docs/analysis/SECOND_HALF_PEAK_V1_KNOWLEDGE_RESULTS.md",
        "doc_id": "second_half_peak_v1_knowledge", "doc_type": "legacy_v1",
        "default_target": "legacy_v1", "model_version": "second_half_peak_v1",
        "data_source": "clean_observations",
        "approval_status": "superseded", "status": "superseded",
        "created_at": "2026-12-23",
    },
]

TARGET_KEYWORDS = {
    "future_peak_line": ["future peak", "peak line", "peak rise", "peak market"],
    "future_min_line": ["future minimum", "minimum line", "min line", "retracement", "retrace"],
    "peak_timing": ["peak timing", "timing", "time to peak", "when is the peak"],
    "final_total": ["final total", "final-total", "settled score", "final score"],
    "under_probability": ["under probability", "probability of finishing", "calibration", "brier"],
    "expected_value": ["expected value", "break-even", "breakeven", "odds", "roi"],
    "decision_policy": ["wait", "enter now", "opportunity", "recommend", "reject"],
    "feature_definition": ["feature", "causal", "leakage"],
    "data_quality": ["censor", "settlement", "coverage", "duplicate", "terminal", "abandoned"],
    "model_evaluation": ["evaluation", "validation", "split", "mae", "backtest", "metric"],
    "llm_policy": ["llm", "language model", "1b", "0.5b", "local model"],
    "rag": ["rag", "retrieval", "knowledge base", "index"],
    "legacy_v1": ["v1", "second-half", "second half", "cumulative", "total_points"],
}

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does", "for",
    "from", "how", "in", "is", "it", "of", "on", "or", "should", "that", "the",
    "this", "to", "what", "when", "which", "who", "why", "will", "with", "we",
    "not", "if", "than", "then", "into", "before", "after", "use", "used",
}

INTENT_BOOST = {
    "future_peak_line": ["peak", "rise", "maximum"],
    "future_min_line": ["minimum", "retracement", "trough"],
    "peak_timing": ["timing", "time"],
    "final_total": ["final", "total"],
    "under_probability": ["probability", "calibration", "brier"],
    "expected_value": ["expected", "value", "ev", "odds", "break"],
    "decision_policy": ["wait", "enter", "decision", "opportunity"],
    "feature_definition": ["feature", "causal", "features"],
    "data_quality": ["censor", "censored", "settlement", "data"],
    "model_evaluation": ["evaluation", "metric", "metrics", "validate"],
    "llm_policy": ["llm", "model", "1b"],
    "rag": ["rag", "retrieval", "index"],
    "legacy_v1": ["v1", "fail", "failed", "cumulative"],
}

MIN_CHUNK_CHARS = 40
MAX_CHUNK_CHARS = 900


def _target_type_for(title: str, content: str, default: str) -> str:
    if default == "legacy_v1":
        return default
    text = f"{title}\n{content}".lower()
    scores: Dict[str, int] = {}
    for tgt, kws in TARGET_KEYWORDS.items():
        if tgt == "legacy_v1":
            continue
        s = sum(text.count(k) for k in kws)
        if s:
            scores[tgt] = s
    if not scores:
        return default
    return max(scores.items(), key=lambda kv: (kv[1], kv[0] == default))[0]


def chunk_markdown(text: str) -> List[Dict[str, Any]]:
    """Split markdown into section chunks (<= MAX_CHUNK_CHARS, headings kept)."""
    lines = text.splitlines()
    sections: List[Dict[str, Any]] = []
    title = ""
    body: List[str] = []

    def flush():
        nonlocal body
        if body:
            sections.append({"title": title, "text": "\n".join(body).strip()})
        body = []

    for ln in lines:
        if re.match(r"^#{1,3}\s+", ln):
            flush()
            title = re.sub(r"^#{1,3}\s+", "", ln).strip()
        else:
            body.append(ln)
    flush()

    chunks: List[Dict[str, Any]] = []
    for sec in sections:
        paras = [p.strip() for p in re.split(r"\n\s*\n", sec["text"]) if p.strip()]
        if not paras:
            continue
        cur = ""
        for p in paras:
            if cur and len(cur) + len(p) + 2 > MAX_CHUNK_CHARS:
                chunks.append({"title": sec["title"], "content": cur.strip()})
                cur = p
            else:
                cur = f"{cur}\n\n{p}" if cur else p
        if len(cur.strip()) >= MIN_CHUNK_CHARS:
            chunks.append({"title": sec["title"], "content": cur.strip()})
    return chunks


def build_kb(db_path: str = DEFAULT_KB, repo_root: str = str(REPO_ROOT),
             archive_old: bool = True) -> Dict[str, Any]:
    root = Path(repo_root)
    db = Path(db_path)
    db.parent.mkdir(parents=True, exist_ok=True)
    if archive_old and Path(OLD_KB).exists() and not Path(ARCHIVE_DIR).exists():
        Path(ARCHIVE_DIR).mkdir(parents=True, exist_ok=True)
        import shutil
        shutil.copy2(OLD_KB, Path(ARCHIVE_DIR) / "second_half_peak_kb_173chunks_2026-12-24.db")
    if db.exists():
        db.unlink()
    con = sqlite3.connect(db)
    con.execute("""CREATE TABLE chunks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        doc_id TEXT NOT NULL, rel_path TEXT NOT NULL, title TEXT,
        chunk_no INTEGER, content TEXT NOT NULL,
        doc_type TEXT NOT NULL, target_type TEXT NOT NULL,
        research_version TEXT NOT NULL, model_version TEXT NOT NULL,
        data_source TEXT NOT NULL, approval_status TEXT NOT NULL,
        status TEXT NOT NULL, created_at TEXT NOT NULL)""")
    con.execute("CREATE VIRTUAL TABLE chunks_fts USING fts5(content)")
    total = 0
    per_doc: Dict[str, int] = {}
    for spec in DOC_SPECS:
        p = root / spec["rel_path"]
        if not p.exists():
            continue
        chunks = chunk_markdown(p.read_text(errors="ignore"))
        for i, ch in enumerate(chunks):
            target = _target_type_for(ch["title"], ch["content"], spec["default_target"])
            cur = con.execute(
                "INSERT INTO chunks (doc_id, rel_path, title, chunk_no, content,"
                " doc_type, target_type, research_version, model_version,"
                " data_source, approval_status, status, created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (spec["doc_id"], spec["rel_path"], ch["title"], i, ch["content"],
                 spec["doc_type"], target, "v3", spec["model_version"],
                 spec["data_source"], spec["approval_status"], spec["status"],
                 spec["created_at"]))
            con.execute("INSERT INTO chunks_fts (rowid, content) VALUES (?,?)",
                        (cur.lastrowid, f"{ch['title']}\n{ch['content']}"))
            total += 1
        per_doc[spec["rel_path"]] = len(chunks)
    con.commit()
    con.close()
    return {"db": str(db), "chunks": total, "per_doc": per_doc}


def _tokens(query: str) -> List[str]:
    toks = re.findall(r"[a-z0-9_]+", query.lower())
    out = []
    for t in toks:
        if len(t) >= 2 and t not in STOPWORDS and t not in out:
            out.append(t)
    return out


def _intent_targets(query: str) -> List[str]:
    q = query.lower()
    hits = []
    for tgt, kws in INTENT_BOOST.items():
        if any(k in q for k in kws):
            hits.append(tgt)
    return hits


def retrieve(db_path: str, query: str, top_k: int = 5,
             status: str = "current", doc_type: Optional[str] = None,
             target_type: Optional[str] = None,
             allow_superseded: bool = False,
             max_created_before: Optional[str] = None) -> List[Dict[str, Any]]:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    toks = _tokens(query)
    if not toks:
        con.close()
        return []
    fts_q = " OR ".join(f"{t}*" for t in toks)
    conds = ["chunks_fts MATCH ?"]
    args: List[Any] = [fts_q]
    if not allow_superseded:
        conds.append("c.status = ?")
        args.append(status)
    if doc_type:
        conds.append("c.doc_type = ?")
        args.append(doc_type)
    if target_type:
        conds.append("c.target_type = ?")
        args.append(target_type)
    if max_created_before:
        conds.append("c.created_at <= ?")
        args.append(max_created_before)
    sql = f"""SELECT c.id, c.doc_id, c.rel_path, c.title, c.chunk_no, c.content,
                     c.doc_type, c.target_type, c.research_version, c.model_version,
                     c.data_source, c.approval_status, c.status, c.created_at,
                     bm25(chunks_fts) AS rank
              FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid
              WHERE {' AND '.join(conds)}
              ORDER BY rank LIMIT ?"""
    args.append(max(top_k * 6, 20))
    rows = [dict(r) for r in con.execute(sql, args).fetchall()]
    con.close()
    intents = _intent_targets(query)
    for r in rows:
        boost = 0.0
        if r["target_type"] in intents:
            boost += 1.5
        if r["doc_type"] == "target_definition":
            boost += 0.3
        if r["doc_type"] == "methodology":
            boost += 0.2
        r["score"] = -float(r["rank"]) + boost
    rows.sort(key=lambda r: r["score"], reverse=True)
    return rows[:top_k]


def format_context(chunks: Sequence[Dict[str, Any]]) -> str:
    out = []
    for c in chunks:
        out.append(f"[{c['doc_id']} | {c['doc_type']} | {c['title']}]\n{c['content']}")
    return "\n\n---\n\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--db", default=DEFAULT_KB)
    q = sub.add_parser("query")
    q.add_argument("query")
    q.add_argument("--db", default=DEFAULT_KB)
    q.add_argument("--top-k", type=int, default=5)
    q.add_argument("--doc-type", default=None)
    q.add_argument("--allow-superseded", action="store_true")
    args = ap.parse_args()
    if args.cmd == "build":
        print(json.dumps(build_kb(args.db), indent=2))
    else:
        for r in retrieve(args.db, args.query, args.top_k, doc_type=args.doc_type,
                          allow_superseded=args.allow_superseded):
            print(f"{r['score']:.3f} | {r['doc_id']} | {r['target_type']} | {r['title']}")
            print("   ", r["content"][:160].replace("\n", " "))


if __name__ == "__main__":
    main()
