from __future__ import annotations

import csv
import json
import random
import sqlite3
from collections import defaultdict
from datetime import datetime
from pathlib import Path

DB = Path("blm_metrics_clean.db")
RAW_DB = Path("blm_pokerbet.db")
OUT_RESULTS = Path("analysis/c_series_experiment_results.json")
OUT_LEDGER = Path("analysis/c_series_opportunity_ledger.csv")
OUT_REPORT = Path("docs/analysis/BLM_C_SERIES_OUT_OF_SAMPLE_REPORT.md")
TEST_START = "2026-12-12T04:48:00Z"
TEST_END = "2026-12-18T09:42:39Z"
N_BOOT = 1000
SEED = 42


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


def bootstrap_ci(values):
    if not values or len(values) < 2:
        return None, None
    rng = random.Random(SEED)
    n = len(values)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n
                   for _ in range(N_BOOT))
    return means[int(0.025 * N_BOOT)], means[int(0.975 * N_BOOT)]


def entry_with_c2(conn, gid, require_c2):
    rows = conn.execute(
        """SELECT o.captured_at, o.progress_pct, o.live_total_line, o.over_price,
                  o.under_price, o.market_captured_at, o.actual_pts_per_min,
                  p.recent_pace_3m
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
        return None, "no_entry_price"
    line = float(entry["live_total_line"])
    up = entry["under_price"]
    op = entry["over_price"]
    progress = float(entry["progress_pct"])
    t = parse(entry["captured_at"])
    m = parse(entry["market_captured_at"])
    age = None if (t is None or m is None) else max(0.0, (t - m).total_seconds())
    mstatus = "MISSING" if age is None else ("LIVE" if age <= 300 else "STALE")

    if up is None:
        return None, "missing_under_price"
    if not (1.70 <= float(up) <= 2.10):
        return None, "under_price_out_of_range"
    if mstatus not in ("LIVE", "STALE"):
        return None, "market_status_rejected"
    if age is not None and age > 300:
        return None, "market_too_old"

    # C2 condition
    if require_c2:
        rp3 = entry["recent_pace_3m"]
        ap = entry["actual_pts_per_min"]
        if rp3 is None or ap is None:
            return None, "c2_unavailable"
        offset = float(rp3) - float(ap)
        if offset > -0.5:
            return None, "c2_failed"

    closing = None
    for o in reversed(rows):
        if o["live_total_line"] is not None:
            closing = float(o["live_total_line"])
            break
    clv = (line - closing) if closing is not None else None
    return {
        "progress": progress, "line": line, "under_price": up, "over_price": op,
        "captured_at": entry["captured_at"], "market_age": age,
        "market_status": mstatus, "closing_line": closing, "clv": clv,
        "recent_pace_3m": entry["recent_pace_3m"],
        "actual_pts_per_min": entry["actual_pts_per_min"],
    }, None


def run_config(conn, raw_found, games, require_c2, label):
    opps = []
    for g in games:
        gid = g["source_game_id"]
        final_total = g["final_total"]
        verified = (final_total is not None and is_verified(gid, final_total, raw_found))
        entry, reason = entry_with_c2(conn, gid, require_c2)
        accepted = entry is not None
        if accepted:
            reason = "accepted"
        outcome = None
        profit = None
        if accepted and verified and final_total is not None:
            ft = int(final_total)
            if ft < entry["line"]:
                outcome = "win"
            elif ft > entry["line"]:
                outcome = "loss"
            else:
                outcome = "push"
            if outcome == "win":
                profit = float(entry["under_price"]) - 1.0
            elif outcome == "loss":
                profit = -1.0
            else:
                profit = 0.0
        opp = {
            "game_id": gid, "provider": g["classification"],
            "first_seen_at": g["first_seen_at"], "strategy": label,
            "progress": (entry["progress"] if entry else None),
            "entry_line": (entry["line"] if entry else None),
            "under_price": (entry["under_price"] if entry else None),
            "over_price": (entry["over_price"] if entry else None),
            "stake": (1.0 if accepted else 0.0),
            "market_age": (entry["market_age"] if entry else None),
            "market_status": (entry["market_status"] if entry else None),
            "closing_line": (entry["closing_line"] if entry else None),
            "clv": (entry["clv"] if entry else None),
            "settlement_status": "verified" if verified else "unverified",
            "final_total": (int(final_total) if final_total is not None else None),
            "outcome": outcome, "profit": profit,
            "decision": "ACCEPT" if accepted else "REJECT",
            "reason": reason,
        }
        opps.append(opp)
    return opps


def summarize(opps):
    acc_ver = [o for o in opps if o["decision"] == "ACCEPT" and o["settlement_status"] == "verified"]
    profits = [o["profit"] for o in acc_ver if o["profit"] is not None]
    clvs = [o["clv"] for o in acc_ver if o["clv"] is not None]
    wins = sum(1 for o in acc_ver if o["outcome"] == "win")
    losses = sum(1 for o in acc_ver if o["outcome"] == "loss")
    pushes = sum(1 for o in acc_ver if o["outcome"] == "push")
    roi_ci = bootstrap_ci(profits) if profits else (None, None)
    clv_ci = bootstrap_ci(clvs) if clvs else (None, None)
    wr_ci = bootstrap_ci([1.0 if o["outcome"] == "win" else 0.0 for o in acc_ver]) if acc_ver else (None, None)
    by_prov = defaultdict(list)
    for o in acc_ver:
        by_prov[o["provider"]].append(o)
    prov_summary = {}
    for p, items in by_prov.items():
        ps = [i["profit"] for i in items if i["profit"] is not None]
        cs = [i["clv"] for i in items if i["clv"] is not None]
        w = sum(1 for i in items if i["outcome"] == "win")
        l = sum(1 for i in items if i["outcome"] == "loss")
        prov_summary[p] = {"n": len(items), "wins": w, "losses": l,
                           "win_rate": (w / (w + l)) if (w + l) else None,
                           "roi_pct": (sum(ps) / len(ps) * 100.0) if ps else None,
                           "avg_clv": (sum(cs) / len(cs)) if cs else None}
    rr = defaultdict(int)
    for o in opps:
        if o["decision"] == "REJECT":
            rr[o["reason"]] += 1
    return {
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
        "by_provider": prov_summary,
    }


def main():
    conn = sqlite3.connect(f"file:{DB}?mode=ro&immutable=1", uri=True)
    conn.execute("PRAGMA query_only=ON")
    conn.row_factory = sqlite3.Row
    raw_found = load_verified_raw()
    games = conn.execute(
        "SELECT source_game_id, classification, first_seen_at, final_total "
        "FROM clean_games WHERE first_seen_at >= ? AND first_seen_at <= ?",
        (TEST_START, TEST_END),
    ).fetchall()

    results = {}
    all_opps = []
    for label, require_c2 in [("baseline_70", False), ("C2", True)]:
        opps = run_config(conn, raw_found, games, require_c2, label)
        all_opps.extend(opps)
        results[label] = summarize(opps)

    OUT_RESULTS.write_text(json.dumps({"results": results}, indent=2, default=str))
    fields = ["game_id", "provider", "first_seen_at", "strategy", "progress",
              "entry_line", "under_price", "over_price", "stake", "market_age",
              "market_status", "closing_line", "clv", "settlement_status",
              "final_total", "outcome", "profit", "decision", "reason"]
    with OUT_LEDGER.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for o in all_opps:
            w.writerow({k: o.get(k) for k in fields})

    lines = ["# BLM C-Series Out-of-Sample Report — 2026-12-29\n",
             "**Scope:** LOCAL ONLY. Research-only. No production changes.\n",
             "**Mode:** read-only. No model training. No DB write.\n\n",
             "## 1. Evaluated strategies\n",
             "- baseline_70: existing 70% UNDER entry (no fingerprint filter).\n",
             "- C2: baseline_70 + C2 deceleration filter (recent_pace_3m - actual_pts_per_min <= -0.5).\n",
             "C1/C3/C5/R2 are not evaluable on the clean DB (need competition pace + Q3 refs).\n\n",
             "## 2. Results\n"]
    lines.append("| Strategy | Candidates | Accepted | Rejected | Verified | Win rate | ROI % | Avg CLV | n |\n")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|\n")
    for label, r in results.items():
        lines.append(f"| {label} | {r['candidates']} | {r['accepted']} | {r['rejected']} | "
                     f"{r['accepted_verified']} | {r['win_rate']} | {r['roi_pct']} | "
                     f"{r['avg_clv']} | {r['n_profit']} |\n")
    lines.append("\n## 3. Stop condition\n")
    if all(r["accepted_verified"] == 0 for r in results.values()):
        lines.append("Test split has 0 independently verified raw final outcomes.\n")
        lines.append("Status: **EXISTING STRATEGIES INVENTORIED AND FROZEN — PROFITABILITY NOT SCORABLE**.\n")
        lines.append("Blocker: INDEPENDENT RAW OUTCOME RECOVERY AND VERIFICATION REQUIRED.\n")
    lines.append("\n## 4. Files\n")
    lines.append("- Inventory: `docs/analysis/BLM_C_SERIES_PACE_STRATEGY_INVENTORY.md`\n")
    lines.append("- Frozen configs: `analysis/c_series_frozen_configs.json`\n")
    lines.append("- Results: `analysis/c_series_experiment_results.json`\n")
    lines.append("- Ledger: `analysis/c_series_opportunity_ledger.csv`\n")
    OUT_REPORT.write_text("".join(lines))
    print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk in ("candidates", "accepted", "rejected", "accepted_verified", "rejected_reasons")} for k, v in results.items()}, indent=2, default=str))
    conn.close()


if __name__ == "__main__":
    main()
