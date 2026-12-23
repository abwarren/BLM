#!/usr/bin/env python3
"""BLM Expert RAG query tool.

Usage:
    python3 rag/blm_expert/blm_ask.py "What is the under alert trigger condition?"
    python3 rag/blm_expert/blm_ask.py --top 8 --model qwen2.5-coder:7b "explain rung"
    python3 rag/blm_expert/blm_ask.py --no-rag "What is BLM?"

Retrieves relevant chunks from rag/blm_context.db (FTS5), builds a prompt with
the BLM system prompt + retrieved context + question, and queries Ollama.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DB_PATH = REPO_ROOT / "rag" / "blm_context.db"
SYSTEM_PROMPT_PATH = Path(__file__).resolve().parent / "SYSTEM_PROMPT.md"
OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
DEFAULT_MODEL = "qwen2.5-coder:7b"


def fts_quote(query: str) -> str:
    return " ".join('"' + t.replace('"', '""') + '"' for t in query.split())


def retrieve(query: str, top: int = 6, kind: str | None = None,
            path_filter: str | None = None) -> list[dict]:
    if not DB_PATH.exists():
        return []
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        conds = ["chunks_fts MATCH ?"]
        args: list = [fts_quote(query)]
        if kind:
            conds.append("c.kind = ?")
            args.append(kind)
        if path_filter:
            conds.append("c.rel_path LIKE ?")
            args.append(f"%{path_filter}%")
        args.append(top)
        rows = con.execute(
            f"""SELECT c.rel_path, c.kind, c.title, c.content,
                       c.line_start, c.line_end, c.symbol
                FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid
                WHERE {" AND ".join(conds)}
                ORDER BY bm25(chunks_fts) LIMIT ?""",
            args,
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        con.close()


def build_context_block(chunks: list[dict]) -> str:
    if not chunks:
        return "(no retrieved context)"
    parts = []
    for i, c in enumerate(chunks, 1):
        loc = c["rel_path"]
        if c.get("line_start"):
            loc += f":{c['line_start']}"
        if c.get("symbol"):
            loc += f" ({c['symbol']})"
        parts.append(f"--- Source {i}: {loc} ---\n{c['content']}")
    return "\n\n".join(parts)


def query_ollama(model: str, messages: list[dict]) -> str:
    payload = {"model": model, "messages": messages, "stream": False,
               "options": {"temperature": 0.2, "num_ctx": 8192}}
    data = json.dumps(payload).encode()
    req = urllib.request.Request(OLLAMA_URL, data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as resp:
        result = json.loads(resp.read())
    return result.get("message", {}).get("content", "")


def main() -> int:
    ap = argparse.ArgumentParser(description="BLM Expert RAG query")
    ap.add_argument("question", nargs="+", help="Question to ask")
    ap.add_argument("--top", type=int, default=6, help="Number of chunks to retrieve")
    ap.add_argument("--model", default=DEFAULT_MODEL, help="Ollama model name")
    ap.add_argument("--kind", default=None, help="Filter by kind (py, md, ...)")
    ap.add_argument("--path", default=None, help="Filter by path substring")
    ap.add_argument("--no-rag", action="store_true", help="Skip retrieval")
    ap.add_argument("--show-sources", action="store_true", help="Print retrieved sources")
    args = ap.parse_args()

    question = " ".join(args.question)

    system_prompt = ""
    if SYSTEM_PROMPT_PATH.exists():
        system_prompt = SYSTEM_PROMPT_PATH.read_text()

    chunks = []
    if not args.no_rag:
        chunks = retrieve(question, top=args.top, kind=args.kind,
                          path_filter=args.path)

    context_block = build_context_block(chunks)

    user_msg = f"""Question: {question}

Retrieved context from BLM repository:
{context_block}

Answer the question using the retrieved context and your BLM knowledge. Cite sources as file::function or file:line. If the context is insufficient, say so."""

    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": user_msg})

    if args.show_sources:
        print("=== Retrieved sources ===")
        for c in chunks:
            print(f"  {c['rel_path']}:{c['line_start']} ({c['kind']}) - {c['title'][:60]}")
        print()

    print("=== Answer ===")
    answer = query_ollama(args.model, messages)
    print(answer)
    return 0


if __name__ == "__main__":
    sys.exit(main())
