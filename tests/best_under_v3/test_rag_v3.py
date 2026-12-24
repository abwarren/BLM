"""Retrieval tests for the Best UNDER V3 knowledge base (36 questions + rules)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from ml.best_under_v3.rag_eval_v3 import QUESTIONS
from ml.best_under_v3.rag_v3 import DOC_SPECS, REPO_ROOT, build_kb, retrieve

META_COLUMNS = {
    "doc_id", "rel_path", "title", "chunk_no", "content", "doc_type",
    "target_type", "research_version", "model_version", "data_source",
    "approval_status", "status", "created_at",
}


@pytest.fixture(scope="module")
def kb(tmp_path_factory):
    db = tmp_path_factory.mktemp("kb") / "v3_kb.db"
    info = build_kb(str(db), repo_root=str(REPO_ROOT), archive_old=False)
    assert info["chunks"] > 0
    return str(db)


@pytest.mark.parametrize("item", QUESTIONS, ids=[q["q"][:45] for q in QUESTIONS])
def test_question_retrieves_grounded_chunk(kb, item):
    hits = retrieve(kb, str(item["q"]), top_k=3)
    assert hits, f"no retrieval for: {item['q']}"
    kws = [k.lower() for k in item["kw"]]
    joined = " ".join(f"{h['title']}\n{h['content']}".lower() for h in hits)
    assert any(k in joined for k in kws), (
        f"expected one of {kws} in top-3 for: {item['q']} | got {[h['title'] for h in hits]}")


def test_default_retrieval_excludes_superseded_v1(kb):
    hits = retrieve(kb, "Second-Half Peak V1 cumulative total_points peak", top_k=10)
    assert hits
    assert all(h["status"] == "current" for h in hits)
    assert all(h["doc_type"] != "legacy_v1" for h in hits)


def test_superseded_retrievable_only_when_allowed(kb):
    hits = retrieve(kb, "Second-Half Peak V1 cumulative total_points peak", top_k=10,
                    allow_superseded=True, doc_type="legacy_v1")
    assert hits
    assert all(h["status"] == "superseded" for h in hits)
    assert all(h["approval_status"] == "superseded" for h in hits)


def test_v3_peak_definition_retrieved_over_v1(kb):
    hits = retrieve(kb, "What is the future peak market line?", top_k=3)
    joined = " ".join(h["content"] for h in hits).lower()
    assert "future_peak_line(t) = max" in joined
    assert all(h["research_version"] == "v3" for h in hits)


def test_metadata_columns_and_values(kb):
    con = sqlite3.connect(kb)
    cols = {r[1] for r in con.execute("pragma table_info(chunks)")}
    assert META_COLUMNS.issubset(cols)
    rows = con.execute(
        "select distinct doc_type, research_version, approval_status, status"
        " from chunks").fetchall()
    con.close()
    assert rows
    for doc_type, rv, approval, status in rows:
        assert rv == "v3"
        if status == "current":
            assert approval == "research_only"
        if doc_type == "legacy_v1":
            assert status == "superseded"


def test_metadata_filters_work(kb):
    hits = retrieve(kb, "expected value under odds", top_k=5, doc_type="target_definition")
    assert all(h["doc_type"] == "target_definition" for h in hits)
    hits2 = retrieve(kb, "settlement censored peak labels", top_k=5, target_type="data_quality")
    assert all(h["target_type"] == "data_quality" for h in hits2)


def test_all_registered_current_docs_exist():
    missing = [s["rel_path"] for s in DOC_SPECS if not (Path(REPO_ROOT) / s["rel_path"]).exists()]
    assert not missing, f"registered docs missing: {missing}"
