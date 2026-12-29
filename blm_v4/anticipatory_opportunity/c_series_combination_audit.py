from __future__ import annotations

import csv
import json
import random
import sqlite3
from bisect import bisect_left
from collections import defaultdict
from datetime import datetime
from pathlib import Path

DB = Path("blm_metrics_clean.db")
RAW_DB = Path("blm_pokerbet.db")
OUT_RESULTS = Path("analysis/c_series_combination_audit_results.json")
OUT_LEDGER = Path("analysis/c_series_combination_audit_ledger.csv")
OUT_REPORT = Path("docs/analysis/BLM_C_SERIES_COMBINATION_AUDIT.md")
TEST_START = "2026-12-12T04:48:00Z"
TEST_END = "2026-12-18T09:42:39Z"
N_BOOT = 1000
SEED = 42

from blm_v4.projection import duration_for


def reg_minutes(cls):
    q, full = duration_for(cls)
    return float(full or 0.0)


def parse(ts):
    if ts is None:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:
        return None


def load_verified_raw():
    found = {}
    try:
        raw = sqlite3.connect(f"file:{RAW_DB}?mode=ro&immutable=1", uri=True)
        raw.execute("PRAGMA query_only=ON")
        cur = raw.execute(
            "SELECT source_game_id, final_total, final_result_status FROM game_results ORDER BY id"
        )
        for row in cur:
            if row[0] not in found:
                found[row[0]] = {"total": row[1], "status": row[2]}
    except Exception:
        pass
    try:
        raw.close()
    except Exception:
        pass
    return found


def is_verified(gid, clean_final, raw_found):
    rr = raw_found.get(gid)
    if rr is None or rr.get("status") != "OK" or rr.get("total") is None:
        return False
    return int(rr["total"]) == int(clean_final)


def load_pace_prefix():
    """Per classification: sorted times + prefix sums of final_total/reg_minutes."""
    series = defaultdict(lambda: {"times": [], "prefix": [0.0], "mins_prefix": [0.0]})
    try:
        raw = sqlite3.connect(f"file:{RAW_DB}?mode=ro&immutable=1", uri=True)
        raw.execute("PRAGMA query_only=ON")
        cur = raw.execute(
            "SELECT g.classification, gr.final_total, "
            "       COALESCE(gr.result_at, g.first_seen_at) AS t "
            "FROM game_results gr JOIN games g ON g.source_game_id=gr.source_game_id "
            "WHERE gr.final_result_status='OK' AND gr.final_total IS NOT NULL "
            "  AND gr.final_total>0 AND g.classification IS NOT NULL "
        )
        rows = list(cur)
    except Exception:
        rows = []
    try:
        raw.close()
    except Exception:
        pass
    grouped = defaultdict(list)
    for cls, ft, t in rows:
        grouped[cls].append((t, float(ft), cls))
    for cls in grouped:
        grouped[cls].sort(key=lambda x: x[0])
        times = [x[0] for x in grouped[cls]]
        prefix = [0.0]
        mprefix = [0.0]
        for t, ft, c in grouped[cls]:
            mins = reg_minutes(c)
            if mins <= 0:
                mins = 1.0
            prefix.append(prefix[-1] + ft / mins)
            mprefix.append(mprefix[-1] + 1.0)
        series[cls]["times"] = times
        series[cls]["prefix"] = prefix
        series[cls]["mins_prefix"] = mprefix
    return series


def league_avg_at(series, cls, entry_time_str):
    d = series.get(cls)
    if not d or not d["times"]:
        return None
    times = d["times"]
    idx = bisect_left(times, entry_time_str)
    if idx == 0:
        return None
    total = d["prefix"][idx]
    n = d["mins_prefix"][idx]
    if n <= 0:
        return None
    return total / n


def bootstrap_ci(values):
    if not values or len(values) < 2:
        return None, None
    rng = random.Random(SEED)
    n = len(values)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n
                   for _ in range(N_BOOT))
    return means[int(0.025 * N_BOOT)], means[int(0.975 * N_BOOT)]


def main():
    conn = sqlite3.connect(f"file:{DB}?mode=ro&immutable=1", uri=True)
    conn.execute("PRAGMA query_only=ON")
    conn.row_factory = sqlite3.Row
    raw_found = load_verified_raw()
    pace_series = load_pace_prefix()
    games = conn.execute(
        "SELECT source_game_id, classification, first_seen_at, final_total "
        "FROM clean_games WHERE first_seen_at >= ? AND first_seen_at <= ?",
        (TEST_START, TEST_END),
    ).fetchall()

    # Precompute base entry + fingerprints for all games once
    base_entries = {}  # gid -> base dict or None (with reason)
    base_reasons = {}
    for g in games:
        gid = g["source_game_id"]
        cls = g["classification"]
        rows = conn.execute(
            """SELECT o.captured_at, o.progress_pct, o.live_total_line, o.over_price,
                      o.under_price, o.market_captured_at, o.actual_pts_per_min,
                      o.required_pts_per_min, p.recent_pace_3m
               FROM clean_observations o
               LEFT JOIN clean_projections p ON p.observation_id = o.id
               WHERE o.source_game_id=? AND o.status='VALID'
               ORDER BY o.captured_at ASC""",
            (gid,),
        ).fetchall()
        entry = None
        for o in rows:
            if (o["progress_pct"] is not None
                    and 70.0 <= float(o["progress_pct"]) <= 90.0
                    and o["live_total_line"] is not None):
                entry = o
                break
        if entry is None:
            base_entries[gid] = None
            base_reasons[gid] = "no_entry_price"
            continue
        line = float(entry["live_total_line"])
        up = entry["under_price"]
        progress = float(entry["progress_pct"])
        t = parse(entry["captured_at"])
        m = parse(entry["market_captured_at"])
        age = None if (t is None or m is None) else max(0.0, (t - m).total_seconds())
        mstatus = "MISSING" if age is None else ("LIVE" if age <= 300 else "STALE")
        if up is None:
            base_entries[gid] = None
            base_reasons[gid] = "missing_under_price"
            continue
        if not (1.70 <= float(up) <= 2.10):
            base_entries[gid] = None
            base_reasons[gid] = "under_price_out_of_range"
            continue
        if mstatus not in ("LIVE", "STALE"):
            base_entries[gid] = None
            base_reasons[gid] = "market_status_rejected"
            continue
        if age is not None and age > 300:
            base_entries[gid] = None
            base_reasons[gid] = "market_too_old"
            continue
        # closing line
        closing = None
        for o in reversed(rows):
            if o["live_total_line"] is not None:
                closing = float(o["live_total_line"])
                break
        clv = (line - closing) if closing is not None else None
        # C1
        league_avg = league_avg_at(pace_series, cls, entry["captured_at"])
        req = entry["required_pts_per_min"]
        c1_fired = None
        if req is not None and league_avg is not None and league_avg > 0:
            ratio = float(req) / float(league_avg)
            c1_fired = (1.10 <= ratio < 1.20)
        # C2
        rp3 = entry["recent_pace_3m"]
        ap = entry["actual_pts_per_min"]
        c2_fired = None
        if rp3 is not None and ap is not None:
            c2_fired = (float(rp3) - float(ap) <= -0.5)
        base_entries[gid] = {
            "progress": progress, "line": line, "under_price": up,
            "over_price": entry["over_price"], "captured_at": entry["captured_at"],
            "market_age": age, "market_status": mstatus,
            "closing_line": closing, "clv": clv,
            "c1_fired": c1_fired, "c2_fired": c2_fired,
        }

    strategies = {
        "baseline_70": lambda b: True,
        "alert_75": lambda b: (b["progress"] >= 75.0),
        "C1": lambda b: (b["c1_fired"] is True),
        "C2": lambda b: (b["c2_fired"] is True),
        "C1_AND_C2": lambda b: (b["c1_fired"] is True and b["c2_fired"] is True),
    }

    results = {}
    all_opps = []
    for name, pred in strategies.items():
        opps = []
        for g in games:
            gid = g["source_game_id"]
            final_total = g["final_total"]
            verified = (final_total is not None and is_verified(gid, final_total, raw_found))
            base = base_entries[gid]
            reason = base_reasons.get(gid, "fingerprint_failed") if base is None else None
            accepted = False
            if base is not None:
                if pred(base):
                    accepted = True
                else:
                    # distinguish unavailable vs failed
                    if name.startswith("C1") and base["c1_fired"] is None:
                        reason = "c1_unavailable"
                    elif name.startswith("C2") and base["c2_fired"] is None:
                        reason = "c2_unavailable"
                    elif name == "C1_AND_C2":
                        if base["c1_fired"] is None:
                            reason = "c1_unavailable"
                        elif base["c2_fired"] is None:
                            reason = "c2_unavailable"
                        else:
                            reason = "fingerprint_failed"
                    else:
                        reason = "fingerprint_failed"
            if accepted:
                reason = "accepted"
            outcome = None
            profit = None
            if accepted and verified and final_total is not None:
                ft = int(final_total)
                if ft < base["line"]:
                    outcome = "win"
                elif ft > base["line"]:
                    outcome = "loss"
                else:
                    outcome = "push"
                if outcome == "win":
                    profit = float(base["under_price"]) - 1.0
                elif outcome == "loss":
                    profit = -1.0
                else:
                    profit = 0.0
            opp = {
                "game_id": gid, "provider": g["classification"],
                "first_seen_at": g["first_seen_at"], "strategy": name,
                "progress": (base["progress"] if base else None),
                "entry_line": (base["line"] if base else None),
                "under_price": (base["under_price"] if base else None),
                "over_price": (base["over_price"] if base else None),
                "stake": (1.0 if accepted else 0.0),
                "market_age": (base["market_age"] if base else None),
                "market_status": (base["market_status"] if base else None),
                "closing_line": (base["closing_line"] if base else None),
                "clv": (base["clv"] if base else None),
                "c1_fired": (base["c1_fired"] if base else None),
                "c2_fired": (base["c2_fired"] if base else None),
                "settlement_status": "verified" if verified else "unverified",
                "final_total": (int(final_total) if final_total is not None else None),
                "outcome": outcome, "profit": profit,
                "decision": "ACCEPT" if accepted else "REJECT",
                "reason": reason,
            }
            opps.append(opp)
        all_opps.extend(opps)
        # summarize inline
        acc_ver = [o for o in opps if o["decision"] == "ACCEPT" and o["settlement_status"] == "verified"]
        profits = [o["profit"] for o in acc_ver if o["profit"] is not None]
        clvs = [o["clv"] for o in acc_ver if o["clv"] is not None]
        wins = sum(1 for o in acc_ver if o["outcome"] == "win")
        losses = sum(1 for o in acc_ver if o["outcome"] == "loss")
        pushes = sum(1 for o in acc_ver if o["outcome"] == "push")
        roi_ci = bootstrap_ci(profits) if profits else (None, None)
        clv_ci = bootstrap_ci(clvs) if clvs else (None, None)
        wr_ci = bootstrap_ci([1.0 if o["outcome"] == "win" else 0.0 for o in acc_ver]) if acc_ver else (None, None)
        rr = defaultdict(int)
        for o in opps:
            if o["decision"] == "REJECT":
                rr[o["reason"]] += 1
        results[name] = {
            "candidates": len(opps),
            "accepted": sum(1 for o in opps if o["decision"] == "ACCEPT"),
            "rejected": sum(1 for o in opps if o["decision"] == "REJECT"),
            "rejected_reasons": dict(rr),
            "accepted_verified": len(acc_ver),
            "accepted_unverified": sum(1 for o in opps if o["decision"] == "ACCEPT" and o["settlement_status"] == "unverified"),
            "wins": wins, "losses": losses, "pushes": pushes,
            "win_rate": (wins / (wins + losses)) if (wins + losses) else None,
            "win_rate_ci_95": list(wr_ci) if wr_ci and wr_ci[0] is not None else None,
            "total_profit": (sum(profits) if profits else None),
            "roi_pct": ((sum(profits) / len(profits) * 100.0) if profits else None),
            "roi_ci_95_pct": ([x * 100.0 if x is not None else None for x in roi_ci] if roi_ci and roi_ci[0] is not None else None),
            "avg_clv": (sum(clvs) / len(clvs)) if clvs else None,
            "clv_ci_95": list(clv_ci) if clv_ci and clv_ci[0] is not None else None,
            "n_profit": len(profits),
        }

    OUT_RESULTS.write_text(json.dumps({"results": results}, indent=2, default=str))
    fields = ["game_id", "provider", "first_seen_at", "strategy", "progress",
              "entry_line", "under_price", "over_price", "stake", "market_age",
              "market_status", "closing_line", "clv", "c1_fired", "c2_fired",
              "settlement_status", "final_total", "outcome", "profit", "decision", "reason"]
    with OUT_LEDGER.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for o in all_opps:
            w.writerow({k: o.get(k) for k in fields})

    lines = ["# BLM C-Series Combination Audit — 2026-12-29\n",
             "**Scope:** LOCAL ONLY. Research-only. No production changes.\n",
             "**Mode:** read-only. No model training. No DB write.\n\n",
             "## 1. Evaluated combinations (computable subset)\n",
             "- baseline_70: 70% UNDER entry, no fingerprint filter.\n",
             "- alert_75: 75% progress entry (production alert benchmark).\n",
             "- C1: baseline_70 + C1 (req_ratio in [1.10,1.20)), using point-in-time classification-level league pace.\n",
             "- C2: baseline_70 + C2 (recent_pace_3m - actual <= -0.5).\n",
             "- C1_AND_C2: baseline_70 + both.\n",
             "C3/C5/R2 and their combinations are NOT evaluable: require Q3 pace references\n",
             "not present in the clean DB.\n\n",
             "## 2. Results\n"]
    lines.append("| Strategy | Candidates | Accepted | Rejected | Verified | Win rate | ROI % | Avg CLV | n |\n")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|\n")
    for name, r in results.items():
        lines.append(f"| {name} | {r['candidates']} | {r['accepted']} | {r['rejected']} | "
                     f"{r['accepted_verified']} | {r['win_rate']} | {r['roi_pct']} | "
                     f"{r['avg_clv']} | {r['n_profit']} |\n")
    lines.append("\n## 3. Stop condition\n")
    if all(r["accepted_verified"] == 0 for r in results.values()):
        lines.append("Test split has 0 independently verified raw final outcomes.\n")
        lines.append("Status: **EXISTING STRATEGIES INVENTORIED AND FROZEN — PROFITABILITY NOT SCORABLE**.\n")
    lines.append("\n## 4. Files\n")
    lines.append("- Results: `analysis/c_series_combination_audit_results.json`\n")
    lines.append("- Ledger: `analysis/c_series_combination_audit_ledger.csv`\n")
    OUT_REPORT.write_text("".join(lines))
    print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk in ("candidates", "accepted", "rejected", "accepted_verified")} for k, v in results.items()}, indent=2, default=str))
    conn.close()


if __name__ == "__main__":
    main()
