"""Retrieval evaluation for the Best UNDER V3 knowledge base.

Runs 36 representative questions against the V3 RAG index and reports
top-1 and top-3 keyword hit rates and mean reciprocal rank. Also checks that
no superseded V1 chunk appears in default retrieval.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Dict, List

from ml.best_under_v3.rag_v3 import DEFAULT_KB, retrieve

# (question, any-of keywords that must appear in the retrieved chunk content)
QUESTIONS: List[Dict[str, object]] = [
    {"q": "What is the future peak market line?", "kw": ["future_peak_line(T) = max", "highest actual bookmaker live total line"]},
    {"q": "How is peak timing calculated?", "kw": ["peak_timing_progress", "captured_at at the future peak"]},
    {"q": "What is the future minimum line?", "kw": ["future_min_line(T) = min", "lowest future live market total"]},
    {"q": "What caused Second-Half Peak V1 to fail?", "kw": ["total_points is cumulative", "99.94%"]},
    {"q": "What data is available for market-line training?", "kw": ["75,714", "63,832"]},
    {"q": "How is expected value calculated?", "kw": ["p * (O - 1)", "EV = p"]},
    {"q": "When should BLM wait rather than enter?", "kw": ["expected value of waiting", "BLM waits only when"]},
    {"q": "Which features are causal?", "kw": ["known at T", "never features"]},
    {"q": "Which model is currently approved?", "kw": ["No model is currently approved", "research_only"]},
    {"q": "What are the known limitations?", "kw": ["147 eligible games", "right-censored"]},
    {"q": "What is future peak rise?", "kw": ["future_peak_rise"]},
    {"q": "How is retracement defined?", "kw": ["peak-to-trough", "line_retracement"]},
    {"q": "How are censored peak labels handled?", "kw": ["possibly_censored", "game_censor_tier"]},
    {"q": "What are the broad and high-confidence populations?", "kw": ["Broad dataset", "High-confidence dataset"]},
    {"q": "How many games have verified final scores?", "kw": ["147 games"]},
    {"q": "How are pushes settled on whole-point lines?", "kw": ["push"]},
    {"q": "What is the break-even probability?", "kw": ["p_break_even = 1 / O", "1 / O"]},
    {"q": "What are the decision checkpoints and progress bands?", "kw": ["40-50", "90-95"]},
    {"q": "How is future-data leakage prevented?", "kw": ["never features", "prevents future-data leakage"]},
    {"q": "Which metrics evaluate the UNDER decision engine?", "kw": ["Brier score"]},
    {"q": "What is the role of the local LLM?", "kw": ["must not replace", "never changes numerical"]},
    {"q": "Which local LLM models are benchmarked?", "kw": ["qwen2.5:0.5b", "llama3.2:1b"]},
    {"q": "What metadata does the RAG knowledge base store?", "kw": ["research_version", "approval_status"]},
    {"q": "Can superseded V1 chunks be retrieved by default?", "kw": ["allow_superseded", "excluded by default"]},
    {"q": "How is the scoring velocity peak defined?", "kw": ["scoring_velocity_peak"]},
    {"q": "How do the final total and market peak targets differ?", "kw": ["cumulative_score_peak", "NOT a market-line target"]},
    {"q": "What are the settlement rules for ROI?", "kw": ["FINAL-verified", "verified final-score"]},
    {"q": "How are overtime games handled?", "kw": ["21", "overtime"]},
    {"q": "What are the incomplete and abandoned game rules?", "kw": ["below 90%", "abandoned"]},
    {"q": "How is the opening total defined?", "kw": ["earliest observed line"]},
    {"q": "What does the UNDER probability target predict?", "kw": ["probability that the game final total settles below"]},
    {"q": "How is the training data split chronologically?", "kw": ["53,445"]},
    {"q": "Why is high final-total accuracy not sufficient?", "kw": ["must identify better UNDER opportunities"]},
    {"q": "What is the plan for LightGBM versus TCN?", "kw": ["Do not assume TCN is superior"]},
    {"q": "What is the training approval gate?", "kw": ["requires explicit approval", "Production promotion requires explicit approval"]},
    {"q": "What is the continuous feedback loop?", "kw": ["controlled schedule", "No automatic deployment"]},
]


def evaluate(db_path: str = DEFAULT_KB, top_k: int = 3) -> Dict[str, object]:
    results = []
    top1 = 0
    top3 = 0
    rr_sum = 0.0
    superseded_leaks = 0
    for item in QUESTIONS:
        q = str(item["q"])
        kws = [k.lower() for k in item["kw"]]
        hits = retrieve(db_path, q, top_k=top_k)
        rank = None
        for i, h in enumerate(hits, 1):
            text = f"{h['title']}\n{h['content']}".lower()
            if any(k in text for k in kws):
                rank = i
                break
        leaked = [h["doc_id"] for h in hits if h.get("status") == "superseded"]
        superseded_leaks += len(leaked)
        if rank == 1:
            top1 += 1
        if rank is not None:
            top3 += 1
            rr_sum += 1.0 / rank
        results.append({
            "question": q,
            "hit_rank": rank,
            "top_doc": hits[0]["doc_id"] if hits else None,
            "top_title": hits[0]["title"] if hits else None,
            "superseded_in_top": leaked,
        })
    n = len(QUESTIONS)
    return {
        "db": db_path,
        "questions": n,
        "top1_hits": top1,
        "top1_rate": round(top1 / n, 4),
        "top3_hits": top3,
        "top3_rate": round(top3 / n, 4),
        "mrr": round(rr_sum / n, 4),
        "superseded_leaks": superseded_leaks,
        "results": results,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DEFAULT_KB)
    ap.add_argument("--out", default="/home/ubuntu/blm/docs/analysis/BEST_UNDER_V3/rag_eval_v1.json")
    args = ap.parse_args()
    res = evaluate(args.db)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(res, indent=2))
    print(json.dumps({k: v for k, v in res.items() if k != "results"}, indent=2))
    for r in res["results"]:
        if r["hit_rank"] is None:
            print("MISS:", r["question"], "| top:", r["top_doc"], r["top_title"])


if __name__ == "__main__":
    main()
