"""Read-only entry-price / settlement / ROI / CLV audit (LOCAL ONLY).

Computes, for every clean-settled game (``final_total`` present, ``FINAL``),
the UNDER entry price at the first VALID observation with progress >= 70%
that carries a market line, the settlement outcome, flat-stake ROI, win rate
and a simple line-movement CLV proxy. No DB writes. No model training.

This is a RESEARCH-ONLY, in-sample (mostly train-split) diagnostic. It is
NOT a held-out profitability claim: 0 CYBER games settle in the test split.
"""
from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from datetime import datetime
from pathlib import Path

DB = Path("blm_metrics_clean.db")
OUT = Path("analysis/entry_price_roi_audit_2026-12-29.json")
CUTOFF = "2026-12-18T09:42:39Z"
ENTRY_PROGRESS = 70.0


def split_of(first_seen: str) -> str:
    if first_seen < "2026-12-03T19:12:00Z":
        return "train"
    if first_seen < "2026-12-12T04:48:00Z":
        return "val"
    if first_seen <= CUTOFF:
        return "test"
    return "post_cutoff"


def main() -> None:
    conn = sqlite3.connect(f"file:{DB}?mode=ro&immutable=1", uri=True)
    conn.execute("PRAGMA query_only=ON")
    conn.row_factory = sqlite3.Row

    games = conn.execute(
        """SELECT source_game_id, classification, first_seen_at, final_total
           FROM clean_games
           WHERE final_total IS NOT NULL
             AND final_result_status='FINAL'
             AND first_seen_at <= ?""",
        (CUTOFF,),
    ).fetchall()

    rows_out = []
    for g in games:
        gid = g["source_game_id"]
        final_total = int(g["final_total"])
        obs = conn.execute(
            """SELECT captured_at, progress_pct, live_total_line, over_price,
                      under_price, market_captured_at
               FROM clean_observations
               WHERE source_game_id=? AND status='VALID'
               ORDER BY captured_at ASC""",
            (gid,),
        ).fetchall()

        entry = None
        for o in obs:
            if o["progress_pct"] is not None and float(o["progress_pct"]) >= ENTRY_PROGRESS \
               and o["live_total_line"] is not None:
                entry = o
                break

        closing = None
        for o in reversed(obs):
            if o["live_total_line"] is not None:
                closing = o
                break

        if entry is None:
            rows_out.append({
                "game_id": gid, "classification": g["classification"],
                "split": split_of(g["first_seen_at"]), "final_total": final_total,
                "entry": None, "result": "no_entry_price",
            })
            continue

        line = float(entry["live_total_line"])
        under_price = entry["under_price"]
        over_price = entry["over_price"]
        # UNDER bet
        if final_total < line:
            outcome = "win"
        elif final_total > line:
            outcome = "loss"
        else:
            outcome = "push"
        if outcome == "win":
            profit = (float(under_price) - 1.0) if under_price is not None else None
        elif outcome == "loss":
            profit = -1.0
        else:
            profit = 0.0

        clv_points = None
        if closing is not None and closing["live_total_line"] is not None:
            clv_points = line - float(closing["live_total_line"])

        rows_out.append({
            "game_id": gid, "classification": g["classification"],
            "split": split_of(g["first_seen_at"]), "final_total": final_total,
            "entry_progress": float(entry["progress_pct"]),
            "entry_line": line, "entry_under_price": under_price,
            "entry_over_price": over_price,
            "entry_captured_at": entry["captured_at"],
            "entry_market_captured_at": entry["market_captured_at"],
            "closing_line": (float(closing["live_total_line"]) if closing is not None and closing["live_total_line"] is not None else None),
            "clv_points": clv_points,
            "outcome": outcome, "profit_units": profit,
        })

    # Aggregates
    def agg(subset):
        wins = sum(1 for r in subset if r.get("outcome") == "win")
        losses = sum(1 for r in subset if r.get("outcome") == "loss")
        pushes = sum(1 for r in subset if r.get("outcome") == "push")
        profits = [r["profit_units"] for r in subset if r.get("profit_units") is not None]
        clvs = [r["clv_points"] for r in subset if r.get("clv_points") is not None]
        return {
            "n_games": len(subset),
            "n_with_entry_price": sum(1 for r in subset if r.get("entry") is not None or r.get("entry_line") is not None),
            "wins": wins, "losses": losses, "pushes": pushes,
            "win_rate": (wins / (wins + losses)) if (wins + losses) else None,
            "total_profit_units": (sum(profits) if profits else None),
            "roi_pct": ((sum(profits) / len(profits) * 100.0) if profits else None),
            "avg_clv_points": (sum(clvs) / len(clvs)) if clvs else None,
            "n_clv": len(clvs),
        }

    summary = {
        "total_settled_games": len(rows_out),
        "entry_progress_threshold": ENTRY_PROGRESS,
        "overall": agg(rows_out),
    }
    by_split_cls = defaultdict(list)
    for r in rows_out:
        by_split_cls[(r["split"], r["classification"])].append(r)
    summary["by_split_classification"] = {
        f"{s}|{cl}": agg(v) for (s, cl), v in sorted(by_split_cls.items())
    }
    by_cls = defaultdict(list)
    for r in rows_out:
        by_cls[r["classification"]].append(r)
    summary["by_classification"] = {cl: agg(v) for cl, v in sorted(by_cls.items())}

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"summary": summary, "games": rows_out}, indent=2, default=str))
    print(json.dumps(summary, indent=2, default=str))
    conn.close()


if __name__ == "__main__":
    main()
