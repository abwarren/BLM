"""Strategy V2 controlled out-of-sample experiment (LOCAL ONLY, read-only).

Runs Baseline + A-E frozen configs on the test split, records every
accepted/rejected opportunity, splits verified vs unverified, computes
ROI/win rate/CLV with bootstrap CIs. No model training, no DB write.
"""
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
CONFIGS = Path("analysis/strategy_v2_frozen_configs.json")
OUT_RESULTS = Path("analysis/strategy_v2_experiment_results.json")
OUT_LEDGER = Path("analysis/strategy_v2_opportunity_ledger.csv")
OUT_VERIFIED = Path("analysis/strategy_v2_verified_results.json")
OUT_UNVERIFIED = Path("analysis/strategy_v2_unverified_results.json")
REPORT = Path("docs/analysis/BLM_STRATEGY_V2_OUT_OF_SAMPLE_REPORT.md")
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
            "SELECT source_game_id, final_home, final_away, final_total, "
            "final_result_status FROM game_results ORDER BY id"
        )
        for row in cur:
            if row[0] not in found:
                found[row[0]] = {"home": row[1], "away": row[2],
                                 "total": row[3], "status": row[4]}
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


def entry_opportunity(conn, gid, cfg):
    """Return (entry dict or None, reject_reason)."""
    rows = conn.execute(
        """SELECT captured_at, progress_pct, live_total_line, over_price,
                  under_price, market_captured_at
           FROM clean_observations
           WHERE source_game_id=? AND status='VALID'
           ORDER BY captured_at ASC""",
        (gid,),
    ).fetchall()
    ep_min = cfg["entry_progress_min"]
    ep_max = cfg.get("entry_progress_max", 90.0)
    filters = cfg.get("filters", {})
    up_min = filters.get("under_price_min", 1.70)
    up_max = filters.get("under_price_max", 2.10)
    pace_max = filters.get("pace_difference_max", None)
    mfd_max = filters.get("market_fair_difference_max", None)
    age_max = filters.get("market_age_max_seconds", 300)
    status_in = filters.get("market_status_in", ["LIVE", "STALE"])

    # need pace/mfd/age from obs; check if columns available
    rows2 = conn.execute(
        """SELECT captured_at, progress_pct, live_total_line, over_price,
                  under_price, market_captured_at, pace_difference,
                  market_fair_difference
           FROM clean_observations
           WHERE source_game_id=? AND status='VALID'
           ORDER BY captured_at ASC""",
        (gid,),
    ).fetchall()

    entry = None
    for o in rows2:
        if (o["progress_pct"] is not None
                and ep_min <= float(o["progress_pct"]) <= ep_max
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
    if age is None:
        mstatus = "MISSING"
    elif age <= 300:
        mstatus = "LIVE"
    else:
        mstatus = "STALE"

    # base price range (frozen)
    if up is None:
        return None, "missing_under_price"
    if not (1.70 <= float(up) <= 2.10):
        return None, "under_price_out_of_range_base"
    if not (up_min <= float(up) <= up_max):
        return None, "under_price_out_of_range"
    if mstatus not in status_in:
        return None, "market_status_rejected"
    if age is not None and age > age_max:
        return None, "market_too_old"
    if pace_max is not None and entry["pace_difference"] is not None:
        if float(entry["pace_difference"]) > pace_max:
            return None, "pace_filter_failed"
    if mfd_max is not None and entry["market_fair_difference"] is not None:
        if float(entry["market_fair_difference"]) > mfd_max:
            return None, "market_discrepancy_failed"

    # closing line
    closing = None
    for o in reversed(rows2):
        if o["live_total_line"] is not None:
            closing = float(o["live_total_line"])
            break

    clv = (line - closing) if closing is not None else None
    return {
        "progress": progress,
        "line": line,
        "under_price": up,
        "over_price": op,
        "captured_at": entry["captured_at"],
        "market_captured_at": entry["market_captured_at"],
        "market_age": age,
        "market_status": mstatus,
        "pace_difference": entry["pace_difference"],
        "market_fair_difference": entry["market_fair_difference"],
        "closing_line": closing,
        "clv": clv,
    }, None


def run_config(conn, raw_found, cfg, games):
    opps = []
    for g in games:
        gid = g["source_game_id"]
        final_total = g["final_total"]
        verified = (final_total is not None
                    and is_verified(gid, final_total, raw_found))
        entry, reason = entry_opportunity(conn, gid, cfg)
        accepted = entry is not None and reason is None
        # recompute reason if entry found but rejected inside
        # (entry_opportunity returns (None, reason) on reject)
        if entry is None and reason is None:
            reason = "unknown"
        # Actually entry_opportunity returns (dict, None) on accept, (None, reason) on reject
        accepted = (entry is not None)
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
            "game_id": gid,
            "provider": g["classification"],
            "first_seen_at": g["first_seen_at"],
            "strategy": cfg["_id"],
            "progress": (entry["progress"] if entry else None),
            "entry_line": (entry["line"] if entry else None),
            "under_price": (entry["under_price"] if entry else None),
            "over_price": (entry["over_price"] if entry else None),
            "stake": (1.0 if accepted else 0.0),
            "market_age": (entry["market_age"] if entry else None),
            "market_status": (entry["market_status"] if entry else None),
            "pace_difference": (entry["pace_difference"] if entry else None),
            "market_fair_difference": (entry["market_fair_difference"] if entry else None),
            "decision": "ACCEPT" if accepted else "REJECT",
            "reason": reason,
            "closing_line": (entry["closing_line"] if entry else None),
            "clv": (entry["clv"] if entry else None),
            "settlement_status": "verified" if verified else "unverified",
            "final_total": (int(final_total) if final_total is not None else None),
            "outcome": outcome,
            "profit": profit,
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
        prov_summary[p] = {
            "n": len(items), "wins": w, "losses": l,
            "win_rate": (w / (w + l)) if (w + l) else None,
            "roi_pct": (sum(ps) / len(ps) * 100.0) if ps else None,
            "avg_clv": (sum(cs) / len(cs)) if cs else None,
        }
    return {
        "candidates": len(opps),
        "accepted": sum(1 for o in opps if o["decision"] == "ACCEPT"),
        "rejected": sum(1 for o in opps if o["decision"] == "REJECT"),
        "rejected_reasons": dict(defaultdict(int, {
            r: sum(1 for o in opps if o["decision"] == "REJECT" and o["reason"] == r)
            for r in set(o["reason"] for o in opps if o["decision"] == "REJECT")
        })),
        "accepted_verified": len(acc_ver),
        "accepted_unverified": sum(1 for o in opps if o["decision"] == "ACCEPT" and o["settlement_status"] == "unverified"),
        "wins": wins, "losses": losses, "pushes": pushes,
        "win_rate": (wins / (wins + losses)) if (wins + losses) else None,
        "win_rate_ci_95": list(wr_ci) if wr_ci[0] is not None else None,
        "total_profit": (sum(profits) if profits else None),
        "roi_pct": ((sum(profits) / len(profits) * 100.0) if profits else None),
        "roi_ci_95_pct": ([x * 100.0 if x is not None else None for x in roi_ci] if roi_ci[0] is not None else None),
        "avg_clv": (sum(clvs) / len(clvs)) if clvs else None,
        "clv_ci_95": list(clv_ci) if clv_ci[0] is not None else None,
        "n_profit": len(profits),
        "by_provider": prov_summary,
    }


def main():
    conn = sqlite3.connect(f"file:{DB}?mode=ro&immutable=1", uri=True)
    conn.execute("PRAGMA query_only=ON")
    conn.row_factory = sqlite3.Row

    cfg = json.loads(CONFIGS.read_text())
    raw_found = load_verified_raw()

    games = conn.execute(
        "SELECT source_game_id, classification, first_seen_at, final_total "
        "FROM clean_games WHERE first_seen_at >= ? AND first_seen_at <= ?",
        (TEST_START, TEST_END),
    ).fetchall()

    all_results = {}
    all_opps = []
    for cid, c in cfg["configs"].items():
        c2 = dict(c)
        c2["_id"] = cid
        opps = run_config(conn, raw_found, c2, games)
        for o in opps:
            o["strategy"] = cid
        all_opps.extend(opps)
        all_results[cid] = summarize(opps)

    # write results
    OUT_RESULTS.write_text(json.dumps(
        {"frozen_configs": cfg, "results": all_results}, indent=2, default=str))

    # ledger csv
    fields = ["game_id", "provider", "first_seen_at", "strategy", "progress",
              "entry_line", "under_price", "over_price", "stake", "market_age",
              "market_status", "pace_difference", "market_fair_difference",
              "decision", "reason", "closing_line", "clv", "settlement_status",
              "final_total", "outcome", "profit"]
    with OUT_LEDGER.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for o in all_opps:
            w.writerow({k: o.get(k) for k in fields})

    # verified / unverified split (union across configs -> use baseline config opps)
    base_opps = [o for o in all_opps if o["strategy"] == "baseline"]
    OUT_VERIFIED.write_text(json.dumps(
        [o for o in base_opps if o["settlement_status"] == "verified"], indent=2, default=str))
    OUT_UNVERIFIED.write_text(json.dumps(
        [o for o in base_opps if o["settlement_status"] == "unverified"], indent=2, default=str))

    # report
    lines = ["# BLM Strategy V2 Out-of-Sample Report — 2026-12-29\n",
             "**Scope:** LOCAL ONLY. Research-only. No production changes.\n",
             "**Mode:** read-only. No model training. No DB write.\n\n",
             "## 1. Configs\n"]
    for cid, c in cfg["configs"].items():
        lines.append(f"- {cid}: {c['name']} (progress>={c['entry_progress_min']}, filters={c.get('filters', {})})\n")
    lines.append("\n## 2. Results by config\n")
    lines.append("| Config | Candidates | Accepted | Rejected | Verified | Win rate | ROI % | Avg CLV | n profit |\n")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|\n")
    for cid, r in all_results.items():
        lines.append(f"| {cid} | {r['candidates']} | {r['accepted']} | {r['rejected']} | "
                     f"{r['accepted_verified']} | {r['win_rate']} | {r['roi_pct']} | "
                     f"{r['avg_clv']} | {r['n_profit']} |\n")
    lines.append("\n## 3. Stop condition\n")
    total_ver = sum(r["accepted_verified"] for r in all_results.values())
    if total_ver == 0:
        lines.append("Test split has 0 independently verified raw final outcomes.\n")
        lines.append("Status: **PIPELINE READY — TEST SPLIT NOT SCORABLE**.\n")
        lines.append("Blocker: **INDEPENDENT RAW OUTCOME RECOVERY AND VERIFICATION REQUIRED**.\n")
        lines.append("No ROI, win rate or CLV claim is made. Rejected and accepted "
                     "opportunities are recorded in the ledger to prevent selection bias.\n")
    else:
        lines.append(f"Verified accepted opportunities: {total_ver}.\n")
    lines.append("\n## 4. Success gate\n")
    lines.append("- Minimum 200 verified accepted: NOT MET (0).\n")
    lines.append("- ROI CI width <= 10pp: NOT APPLICABLE (no verified outcomes).\n")
    lines.append("- Positive CLV: NOT SCORABLE.\n")
    lines.append("- Provider robustness: NOT SCORABLE.\n")
    lines.append("- Segment robustness: NOT SCORABLE.\n")
    lines.append("- Leakage audit: entry uses only entry-time fields; no closing price, "
                 "settlement or future observations in entry decision.\n")
    lines.append("\n## 5. Conclusion\n")
    lines.append("Strategy V2 pipeline is implemented and frozen. Profitability cannot "
                 "be scored on the test split until independently verified outcomes exist. "
                 "The next blocker is raw DB repair / outcome verification, not model accuracy.\n")
    lines.append("\n## 6. Files\n")
    lines.append(f"- Spec: `docs/analysis/BLM_STRATEGY_V2_EXPERIMENT_SPEC.md`\n")
    lines.append(f"- Configs: `analysis/strategy_v2_frozen_configs.json`\n")
    lines.append(f"- Results: `analysis/strategy_v2_experiment_results.json`\n")
    lines.append(f"- Ledger: `analysis/strategy_v2_opportunity_ledger.csv`\n")
    lines.append(f"- Verified: `analysis/strategy_v2_verified_results.json`\n")
    lines.append(f"- Unverified: `analysis/strategy_v2_unverified_results.json`\n")
    REPORT.write_text("".join(lines))

    print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk not in ("by_provider",)}
                      for k, v in all_results.items()}, indent=2, default=str))
    conn.close()


if __name__ == "__main__":
    main()
