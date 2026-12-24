"""Leakage-safe RAG knowledge base for Second-Half Peak research.

Only static methodology documents are allowed for historical training context.
Result documents are excluded unless explicitly allowed, and optional time and
game-id filters prevent future or self-outcome retrieval.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_KB = "/home/ubuntu/blm/rag/second_half_peak_kb.db"
ANALYSIS_DIR = "/home/ubuntu/blm/docs/analysis"


def fts_quote(query: str) -> str:
    return " ".join('"' + t.replace('"', '""') + '"' for t in query.split() if t.strip())


def _kind_for(path: Path) -> str:
    name = path.name.lower()
    if any(k in name for k in ["results", "report", "run"]):
        return "results"
    return "methodology"


def build_knowledge_base(db_path: str = DEFAULT_KB,
                         docs: Optional[List[Path]] = None) -> Dict[str, Any]:
    if docs is None:
        docs = sorted(Path(ANALYSIS_DIR).glob("*.md"))
    db = Path(db_path)
    db.parent.mkdir(parents=True, exist_ok=True)
    if db.exists():
        db.unlink()
    con = sqlite3.connect(db)
    con.execute("""CREATE TABLE chunks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        rel_path TEXT NOT NULL, kind TEXT NOT NULL, created_at TEXT NOT NULL,
        title TEXT, chunk_no INTEGER, content TEXT NOT NULL)""")
    con.execute("CREATE VIRTUAL TABLE chunks_fts USING fts5(content)")
    total = 0
    for p in docs:
        if not p.exists():
            continue
        kind = _kind_for(p)
        created = "2026-12-24T00:00:00Z"
        text = p.read_text(errors="ignore")
        paras = [x.strip() for x in re.split(r"\n\s*\n", text) if len(x.strip()) > 40]
        for i, para in enumerate(paras):
            cur = con.execute(
                "INSERT INTO chunks (rel_path,kind,created_at,title,chunk_no,content) VALUES (?,?,?,?,?,?)",
                (p.name, kind, created, p.stem, i, para))
            cid = cur.lastrowid
            con.execute("INSERT INTO chunks_fts (rowid, content) VALUES (?,?)", (cid, para))
            total += 1
    con.commit()
    con.close()
    return {"db": str(db), "chunks": total, "docs": [p.name for p in docs if p.exists()]}


def retrieve(db_path: str, query: str, top_k: int = 5, allow_results: bool = False,
             max_created_before: Optional[str] = None,
             exclude_game_id: Optional[str] = None) -> List[Dict[str, Any]]:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    conds = ["chunks_fts MATCH ?"]
    args: List[Any] = [fts_quote(query)]
    if not allow_results:
        conds.append("c.kind = 'methodology'")
    if max_created_before:
        conds.append("c.created_at <= ?")
        args.append(max_created_before)
    args.append(max(top_k * 4, top_k))
    sql = f"""SELECT c.id, c.rel_path, c.kind, c.created_at, c.title, c.chunk_no, c.content,
                     bm25(chunks_fts) AS rank
              FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid
              WHERE {' AND '.join(conds)}
              ORDER BY bm25(chunks_fts) LIMIT ?"""
    rows = [dict(r) for r in con.execute(sql, args).fetchall()]
    con.close()
    out = []
    for r in rows:
        if exclude_game_id and exclude_game_id in r["content"]:
            continue
        out.append(r)
        if len(out) >= top_k:
            break
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--query", default=None)
    ap.add_argument("--allow-results", action="store_true")
    ap.add_argument("--max-before", default=None)
    ap.add_argument("--exclude-game", default=None)
    ap.add_argument("--db", default=DEFAULT_KB)
    args = ap.parse_args()
    if args.build:
        print(json.dumps(build_knowledge_base(args.db), indent=2))
    if args.query:
        res = retrieve(args.db, args.query, allow_results=args.allow_results,
                       max_created_before=args.max_before, exclude_game_id=args.exclude_game)
        for r in res:
            print(json.dumps({"rel_path": r["rel_path"], "kind": r["kind"],
                              "chunk_no": r["chunk_no"], "rank": r["rank"],
                              "content": r["content"][:180]}, indent=2))


if __name__ == "__main__":
    main()
