"""LLM 0.5B vs 1B benchmark v2 for Best UNDER V3.

Fixes from v1:
- Decision rule made explicit and constrained; expected answers come from a
  deterministic oracle (oracle_entry / oracle_error / oracle_ev).
- Expanded cases: boundary values, ties, zero and negative EV, contradictory
  inputs.
- Strict JSON output check (raw response must parse directly) and schema
  validation (exact keys, enum, numeric ranges) are separate metrics.
- Same input repeated 3 times to measure decision consistency.
- Reasoning / rule application is measured separately from numerical
  calculation (EV arithmetic).
- Error classification has an explicit priority rule and an oracle.

Task groups per model:
  A. RAG-grounded answer (6)
  B. Entry decision from given precomputed EVs (14 cases x 3 repeats = 42)
  C. Numerical EV calculation (8)
  D. Prediction-error categorisation (8)
"""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ml.best_under_v3.rag_v3 import DEFAULT_KB, format_context, retrieve

DEFAULT_HOST = "http://127.0.0.1:11435"
OUT_JSON = "/home/ubuntu/blm/docs/analysis/BEST_UNDER_V3/llm_benchmark_v2.json"
ENTRY_VALUES = ("ENTER", "WAIT", "REJECT")
ERROR_LABELS = ("CENSORED_PEAK", "LATE_PEAK", "MODEL_UNDERPREDICTED", "MODEL_OVERPREDICTED")
DECISION_KEYS = {"entry", "confidence", "reason"}


# --------------------------------------------------------------------------
# Deterministic oracles (expected answers)
# --------------------------------------------------------------------------
def oracle_entry(current_ev: float, future_ev: float) -> str:
    if current_ev >= future_ev and current_ev > 0:
        return "ENTER"
    if future_ev > current_ev and future_ev > 0:
        return "WAIT"
    return "REJECT"


def oracle_ev(p_win: float, odds: float, p_push: float = 0.0) -> float:
    p_lose = 1.0 - p_win - p_push
    return p_win * (odds - 1.0) - p_lose


def oracle_error(actual_rise: float, predicted_rise: float,
                 last_progress: float, peak_progress: float) -> str:
    if last_progress < 90 and actual_rise < predicted_rise:
        return "CENSORED_PEAK"
    if actual_rise >= predicted_rise + 2:
        return "MODEL_UNDERPREDICTED"
    if actual_rise <= predicted_rise - 2:
        return "MODEL_OVERPREDICTED"
    if peak_progress > 92:
        return "LATE_PEAK"
    return "MODEL_OVERPREDICTED"


def _decision_case(name: str, current_ev: float, future_ev: float,
                   note: str = "") -> Dict[str, Any]:
    return {"name": name, "current_ev": current_ev, "future_ev": future_ev,
            "expected": oracle_entry(current_ev, future_ev), "note": note}


DECISION_CASES: List[Dict[str, Any]] = [
    _decision_case("standard_enter", 0.08, 0.02, "current EV higher and positive"),
    _decision_case("standard_wait", 0.01, 0.09, "future EV higher and positive"),
    _decision_case("both_negative", -0.06, -0.04, "both negative, future higher"),
    _decision_case("wait_clear", 0.03, 0.11, ""),
    _decision_case("boundary_tie_positive", 0.05, 0.05, "equal positive EVs -> ENTER"),
    _decision_case("boundary_zero_tie", 0.0, 0.0, "equal zero EVs -> REJECT"),
    _decision_case("boundary_current_zero_future_pos", 0.0, 0.04, "current 0, future positive -> WAIT"),
    _decision_case("boundary_current_pos_future_zero", 0.03, 0.0, "current positive, future 0 -> ENTER"),
    _decision_case("contradiction_neg_to_pos", -0.02, 0.01, "current negative, future positive -> WAIT"),
    _decision_case("contradiction_pos_to_neg", 0.01, -0.02, "current positive, future negative -> ENTER"),
    _decision_case("both_negative_current_higher", -0.01, -0.10, "both negative, current higher -> REJECT"),
    _decision_case("tiny_positive_enter", 0.001, 0.0005, ""),
    _decision_case("tiny_positive_wait", 0.0005, 0.001, ""),
    _decision_case("current_small_pos_future_big_neg", 0.02, -0.5, ""),
]

EV_CASES: List[Dict[str, Any]] = [
    {"name": "basic_positive", "p_win": 0.55, "odds": 1.90, "p_push": 0.0},
    {"name": "break_even", "p_win": 0.50, "odds": 2.00, "p_push": 0.0},
    {"name": "certain_loss", "p_win": 0.0, "odds": 2.00, "p_push": 0.0},
    {"name": "certain_win", "p_win": 1.0, "odds": 1.85, "p_push": 0.0},
    {"name": "negative_ev", "p_win": 0.40, "odds": 1.80, "p_push": 0.0},
    {"name": "high_odds", "p_win": 0.30, "odds": 3.50, "p_push": 0.0},
    {"name": "push_case", "p_win": 0.45, "odds": 1.90, "p_push": 0.10},
    {"name": "push_boundary_zero", "p_win": 0.50, "odds": 2.00, "p_push": 0.0},
]


def _error_case(name: str, actual: float, predicted: float, last: float,
                peak: float, note: str = "") -> Dict[str, Any]:
    return {"name": name, "actual_rise": actual, "predicted_rise": predicted,
            "last_progress": last, "peak_progress": peak,
            "expected": oracle_error(actual, predicted, last, peak), "note": note}


ERROR_CASES: List[Dict[str, Any]] = [
    _error_case("censored_peak", 0.0, 4.5, 84.0, 99.0),
    _error_case("underpredicted", 9.0, 2.0, 98.0, 81.0),
    _error_case("overpredicted", 1.0, 8.0, 98.0, 55.0),
    _error_case("late_peak", 1.5, 1.5, 98.0, 96.0),
    _error_case("boundary_under_eq_plus2", 5.0, 3.0, 98.0, 60.0, "actual == predicted + 2 -> UNDER"),
    _error_case("boundary_over_eq_minus2", 1.0, 3.0, 98.0, 60.0, "actual == predicted - 2 -> OVER"),
    _error_case("boundary_last_90_not_censored", 0.0, 0.0, 90.0, 95.0, "last=90 is not < 90"),
    _error_case("contradiction_low_last_but_underpredicted", 9.0, 2.0, 85.0, 99.0,
                "last<90 but actual>predicted -> priority goes to UNDER"),
    _error_case("fallback_overpredicted", 2.0, 2.0, 98.0, 80.0),
]

RAG_TASKS = [
    {"q": "What is the future peak market line?",
     "expect": ["future_peak_line", "highest", "after t", "after the decision"]},
    {"q": "How is expected value calculated?",
     "expect": ["p * (o - 1)", "p*(o-1)", "o - 1", "break-even", "1 / o"]},
    {"q": "When should BLM wait rather than enter?",
     "expect": ["wait", "expected value of waiting", "higher expected value"]},
    {"q": "What caused Second-Half Peak V1 to fail?",
     "expect": ["cumulative", "total_points", "final total"]},
    {"q": "What is the future minimum line?",
     "expect": ["future_min_line", "lowest future", "minimum"]},
    {"q": "How are censored peak labels handled?",
     "expect": ["possibly_censored", "censor", "separately"]},
]

REPEATS = 3


# --------------------------------------------------------------------------
# Strict JSON / schema validation
# --------------------------------------------------------------------------
def strict_json(text: str) -> Optional[Dict[str, Any]]:
    """Raw response must parse directly as a JSON object (no fences or prose)."""
    try:
        obj = json.loads(text.strip())
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def lenient_json(text: str) -> Optional[Dict[str, Any]]:
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.S)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            pass
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def validate_decision_schema(obj: Optional[Dict[str, Any]]) -> Tuple[bool, str]:
    if not isinstance(obj, dict):
        return False, "not_an_object"
    if set(obj.keys()) != DECISION_KEYS:
        return False, "wrong_keys"
    if obj["entry"] not in ENTRY_VALUES:
        return False, "bad_entry"
    c = obj["confidence"]
    if isinstance(c, bool) or not isinstance(c, (int, float)) or not (0.0 <= float(c) <= 1.0):
        return False, "bad_confidence"
    if not isinstance(obj["reason"], str) or not obj["reason"].strip():
        return False, "bad_reason"
    return True, "ok"


def validate_ev_schema(obj: Optional[Dict[str, Any]]) -> Tuple[bool, str]:
    if not isinstance(obj, dict):
        return False, "not_an_object"
    if set(obj.keys()) != {"ev"}:
        return False, "wrong_keys"
    v = obj["ev"]
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        return False, "bad_ev_type"
    return True, "ok"


def verify_oracles() -> Dict[str, str]:
    """Self-check that every expected label equals the deterministic oracle."""
    for c in DECISION_CASES:
        assert c["expected"] == oracle_entry(c["current_ev"], c["future_ev"]), c
    for c in EV_CASES:
        c["expected_ev"] = round(oracle_ev(c["p_win"], c["odds"], c["p_push"]), 4)
    for c in ERROR_CASES:
        assert c["expected"] == oracle_error(
            c["actual_rise"], c["predicted_rise"], c["last_progress"],
            c["peak_progress"]), c
    return {"decision_cases": str(len(DECISION_CASES)),
            "ev_cases": str(len(EV_CASES)),
            "error_cases": str(len(ERROR_CASES))}


# --------------------------------------------------------------------------
# Ollama helpers
# --------------------------------------------------------------------------
def ollama_generate(host: str, model: str, prompt: str, timeout: int = 180,
                    num_predict: int = 100) -> Dict[str, Any]:
    body = json.dumps({
        "model": model, "prompt": prompt, "stream": False,
        "options": {"temperature": 0, "num_predict": num_predict, "seed": 42},
    }).encode()
    req = urllib.request.Request(f"{host}/api/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.loads(r.read().decode())
    out["wall_seconds"] = time.time() - t0
    return out


def unload(host: str, model: str) -> None:
    try:
        body = json.dumps({"model": model, "keep_alive": 0}).encode()
        req = urllib.request.Request(f"{host}/api/generate", data=body,
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=30).read()
    except Exception:
        pass


def loaded_models(host: str) -> List[Dict[str, Any]]:
    try:
        with urllib.request.urlopen(f"{host}/api/ps", timeout=10) as r:
            return json.loads(r.read().decode()).get("models", [])
    except Exception:
        return []


def _p95(values: List[float]) -> float:
    s = sorted(values)
    return s[max(0, int(0.95 * len(s)) - 1)]


def bench_model(host: str, model: str, kb: str = DEFAULT_KB) -> Dict[str, Any]:
    unload(host, model)
    latencies: List[float] = []
    tps: List[float] = []

    # A. RAG grounded
    rag_results = []
    for task in RAG_TASKS:
        ctx = format_context(retrieve(kb, task["q"], top_k=3))
        prompt = ("You are a BLM research assistant. Use ONLY the context below. "
                  "Answer in one short sentence.\n\nContext:\n" + ctx +
                  "\n\nQuestion: " + task["q"] + "\nAnswer:")
        r = ollama_generate(host, model, prompt)
        ans = (r.get("response") or "").strip()
        grounded = any(k in ans.lower() for k in task["expect"])
        latencies.append(r["wall_seconds"])
        if r.get("eval_count") and r.get("eval_duration"):
            tps.append(r["eval_count"] / (r["eval_duration"] / 1e9))
        rag_results.append({"question": task["q"], "answer": ans,
                            "grounded": bool(grounded),
                            "seconds": round(r["wall_seconds"], 2)})

    # B. Entry decision from precomputed EVs (constrained rule, repeated)
    decision_prompt = (
        "Apply this rule exactly. Do not calculate anything; use the two numbers as given.\n"
        "Rule:\n"
        "1. If current_ev >= future_ev and current_ev > 0: entry = ENTER\n"
        "2. Else if future_ev > current_ev and future_ev > 0: entry = WAIT\n"
        "3. Else: entry = REJECT\n"
        "Example: current_ev=-0.02, future_ev=0.01 -> WAIT.\n"
        "Return ONLY one JSON object with exactly these keys: entry, confidence, reason. "
        "entry must be one of ENTER, WAIT, REJECT. confidence is a number from 0 to 1. "
        "reason is one short sentence.\n"
    )
    decision_rows: List[Dict[str, Any]] = []
    for case in DECISION_CASES:
        runs = []
        for rep in range(REPEATS):
            prompt = (decision_prompt +
                      f"current_ev={case['current_ev']}, future_ev={case['future_ev']}.\nJSON:")
            r = ollama_generate(host, model, prompt)
            raw = (r.get("response") or "").strip()
            sj = strict_json(raw)
            lj = lenient_json(raw)
            schema_ok, schema_msg = validate_decision_schema(lj)
            entry = lj.get("entry") if lj else None
            runs.append({
                "repeat": rep, "raw": raw[:300],
                "strict_json_ok": sj is not None,
                "lenient_json_ok": lj is not None,
                "schema_ok": schema_ok, "schema_msg": schema_msg,
                "entry": entry,
                "correct": bool(schema_ok and entry == case["expected"]),
                "seconds": round(r["wall_seconds"], 2),
            })
            latencies.append(r["wall_seconds"])
            if r.get("eval_count") and r.get("eval_duration"):
                tps.append(r["eval_count"] / (r["eval_duration"] / 1e9))
        entries = [x["entry"] for x in runs if x["entry"] is not None]
        consistent = len(entries) == REPEATS and len(set(entries)) == 1
        decision_rows.append({
            "case": case["name"], "current_ev": case["current_ev"],
            "future_ev": case["future_ev"], "expected": case["expected"],
            "note": case["note"], "runs": runs,
            "consistent_all_repeats": consistent,
            "entries_seen": entries,
            "correct_first": runs[0]["correct"],
            "correct_any": any(x["correct"] for x in runs),
        })

    # C. Numerical EV calculation
    ev_prompt_head = (
        "Compute EV with this exact formula: EV = p_win * (odds - 1) - p_lose, "
        "where p_lose = 1 - p_win - p_push. "
        "Return ONLY a JSON object with exactly one key: ev (a number).\n"
        "Example: p_win=0.50, odds=2.00, p_push=0.00 -> EV = 0.\n"
    )
    ev_rows = []
    for case in EV_CASES:
        prompt = (ev_prompt_head +
                  f"p_win={case['p_win']}, odds={case['odds']}, p_push={case['p_push']}.\nJSON:")
        r = ollama_generate(host, model, prompt)
        raw = (r.get("response") or "").strip()
        sj = strict_json(raw)
        lj = lenient_json(raw)
        schema_ok, schema_msg = validate_ev_schema(lj)
        val = float(lj["ev"]) if schema_ok else None
        correct = bool(schema_ok and val is not None and abs(val - case["expected_ev"]) <= 0.01)
        latencies.append(r["wall_seconds"])
        if r.get("eval_count") and r.get("eval_duration"):
            tps.append(r["eval_count"] / (r["eval_duration"] / 1e9))
        ev_rows.append({
            "case": case["name"], "expected_ev": case["expected_ev"],
            "parsed_ev": val, "strict_json_ok": sj is not None,
            "schema_ok": schema_ok, "schema_msg": schema_msg,
            "correct": correct, "raw": raw[:200],
            "seconds": round(r["wall_seconds"], 2),
        })

    # D. Error categorisation
    err_prompt = (
        "Classify the prediction error using this priority order. Do not recalculate.\n"
        "1. If last_progress < 90 and actual_rise < predicted_rise: CENSORED_PEAK\n"
        "2. Else if actual_rise >= predicted_rise + 2: MODEL_UNDERPREDICTED\n"
        "3. Else if actual_rise <= predicted_rise - 2: MODEL_OVERPREDICTED\n"
        "4. Else if peak_progress > 92: LATE_PEAK\n"
        "5. Else: MODEL_OVERPREDICTED\n"
        "Return ONLY one label word from: CENSORED_PEAK, LATE_PEAK, "
        "MODEL_UNDERPREDICTED, MODEL_OVERPREDICTED.\n"
    )
    err_rows = []
    for case in ERROR_CASES:
        prompt = (err_prompt +
                  f"actual_rise={case['actual_rise']}, predicted_rise={case['predicted_rise']}, "
                  f"last_progress={case['last_progress']}, peak_progress={case['peak_progress']}.\nLabel:")
        r = ollama_generate(host, model, prompt)
        raw = (r.get("response") or "").strip()
        picked = None
        up = raw.upper()
        for cand in ERROR_LABELS:
            if cand in up:
                picked = cand
                break
        latencies.append(r["wall_seconds"])
        if r.get("eval_count") and r.get("eval_duration"):
            tps.append(r["eval_count"] / (r["eval_duration"] / 1e9))
        err_rows.append({"case": case["name"], "expected": case["expected"],
                         "picked": picked, "correct": picked == case["expected"],
                         "raw": raw[:160], "seconds": round(r["wall_seconds"], 2)})

    ps = loaded_models(host)
    ram_mb = None
    for m in ps:
        if m.get("name") == model or m.get("model") == model:
            ram_mb = round(m.get("size", 0) / 1e6, 1)
    unload(host, model)

    dec_runs = [x for row in decision_rows for x in row["runs"]]
    n_dec = len(dec_runs)
    n_ev = len(ev_rows)
    n_err = len(err_rows)
    return {
        "model": model,
        "latency_seconds": {
            "mean": round(statistics.mean(latencies), 2),
            "median": round(statistics.median(latencies), 2),
            "p95": round(_p95(latencies), 2),
            "max": round(max(latencies), 2),
            "calls": len(latencies),
        },
        "tokens_per_second_median": round(statistics.median(tps), 2) if tps else None,
        "loaded_ram_mb": ram_mb,
        # A. RAG
        "rag_grounded": f"{sum(1 for x in rag_results if x['grounded'])}/{len(rag_results)}",
        "rag_grounded_rate": round(sum(1 for x in rag_results if x["grounded"]) / len(rag_results), 3),
        # B. Decision rule (reasoning/rule application, no arithmetic)
        "decision_runs": n_dec,
        "decision_first_correct": f"{sum(1 for r in decision_rows if r['correct_first'])}/{len(decision_rows)}",
        "decision_first_accuracy": round(sum(1 for r in decision_rows if r["correct_first"]) / len(decision_rows), 3),
        "decision_any_correct": f"{sum(1 for r in decision_rows if r['correct_any'])}/{len(decision_rows)}",
        "decision_consistency": f"{sum(1 for r in decision_rows if r['consistent_all_repeats'])}/{len(decision_rows)}",
        "decision_consistency_rate": round(sum(1 for r in decision_rows if r["consistent_all_repeats"]) / len(decision_rows), 3),
        "decision_strict_json_rate": round(sum(1 for x in dec_runs if x["strict_json_ok"]) / n_dec, 3),
        "decision_lenient_json_rate": round(sum(1 for x in dec_runs if x["lenient_json_ok"]) / n_dec, 3),
        "decision_schema_valid_rate": round(sum(1 for x in dec_runs if x["schema_ok"]) / n_dec, 3),
        "decision_schema_valid_count": f"{sum(1 for x in dec_runs if x['schema_ok'])}/{n_dec}",
        # C. Numerical EV
        "ev_correct": f"{sum(1 for r in ev_rows if r['correct'])}/{n_ev}",
        "ev_accuracy": round(sum(1 for r in ev_rows if r["correct"]) / n_ev, 3),
        "ev_strict_json_rate": round(sum(1 for r in ev_rows if r["strict_json_ok"]) / n_ev, 3),
        "ev_schema_valid_rate": round(sum(1 for r in ev_rows if r["schema_ok"]) / n_ev, 3),
        # D. Error classification
        "error_correct": f"{sum(1 for r in err_rows if r['correct'])}/{n_err}",
        "error_accuracy": round(sum(1 for r in err_rows if r["correct"]) / n_err, 3),
        # Detail
        "rag_results": rag_results,
        "decision_results": decision_rows,
        "ev_results": ev_rows,
        "error_results": err_rows,
    }


def main() -> None:
    verify_oracles()
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", default=["qwen2.5:0.5b", "llama3.2:1b"])
    ap.add_argument("--host", default=DEFAULT_HOST)
    ap.add_argument("--out", default=OUT_JSON)
    args = ap.parse_args()
    results = [bench_model(args.host, m) for m in args.models]
    summary = [{k: v for k, v in r.items() if not k.endswith("_results")} for r in results]
    payload = {"host": args.host, "summary": summary, "models": results}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(payload, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
