#!/usr/bin/env python3
"""Read-only: where does UNDER actually pay, measured against its own price?

WHY THIS IS NOT "UNDER% > 50"
-----------------------------
A total market is priced on both sides, so 50% is the wrong hurdle.  For every
graded row this script carries the live `under_price` / `over_price` that were
in force AT that observation (same observation row as the projection), and
computes:

    break-even      = 1 / under_price                  (the raw hurdle)
    no-vig implied  = (1/u) / (1/u + 1/o)              (the fair share)
    EV per unit     = U%*(u-1) - (1-U%)                (money-weighted edge)
    edge (pp)       = U% - break-even

A cell is only reported as an edge when the EV is positive AND stays positive
in BOTH halves of the window (split by fixture date) AND has enough rows.
Positive EV in one half only is reported as UNSTABLE, not as an edge.

METHOD
------
* window: last N days ending --end (default 2026-12-08, the cached-finals day).
* one row per game per checkpoint: the FIRST VALID, non-terminal, predictive
  projection at/after that progress with a live line and both prices.
* outcome = UNDER when final_total < line; pushes excluded.
* finals come from the cached eu-swarm results feed JSON
  (`analysis/zscore_finals_window_<end>.json`), the authoritative source.
  Nothing is pulled from the network and nothing is written to any database.

READ-ONLY: blm_metrics_clean.db opened mode=ro + PRAGMA query_only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import sqlite3
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_ROOT = Path(os.environ.get("BLM_DATA_ROOT", str(ROOT)))
METRICS_DB = Path(os.environ.get("BLM_METRICS_DB",
                                 str(DATA_ROOT / "blm_metrics_clean.db")))

CHECKPOINTS = (25, 40, 50, 60, 70, 80, 85, 90)
MIN_N = 100


def _finite(x) -> bool:
    return x is not None and isinstance(x, (int, float)) and math.isfinite(x)


def load_finals(path: Path) -> dict:
    payload = json.loads(path.read_text())
    out = {}
    for gid, row in (payload.get("finals") or {}).items():
        tot = row.get("final_total")
        if tot is None:
            continue
        out[str(gid)] = {"final_total": int(tot),
                         "competition": row.get("competition"),
                         "fixture_date": row.get("fixture_date")}
    return out


def stream_picks(start_iso: str, wanted: set[str]) -> dict:
    """First valid projection at/after each checkpoint, with its own prices."""
    conn = sqlite3.connect(f"file:{METRICS_DB}?mode=ro", uri=True, timeout=60)
    conn.execute("PRAGMA query_only=1")
    cur = conn.execute(
        "SELECT p.source_game_id, p.classification, p.captured_at,"
        " p.progress_pct, p.live_total_line, p.projected_final_total,"
        " p.fair_total, p.current_total_points,"
        " o.over_price, o.under_price"
        " FROM clean_projections p"
        " JOIN clean_observations o ON o.id = p.observation_id"
        " WHERE p.captured_at >= ? AND p.status = 'VALID'"
        "   AND p.terminal = 0 AND p.predictive_eligible = 1"
        "   AND p.live_total_line IS NOT NULL"
        "   AND p.progress_pct > 0 AND p.progress_pct <= 100",
        (start_iso,))
    picks: dict[str, dict] = {}
    seen = 0
    for (gid, cls, ts, prog, line, proj, fair, cur_pts,
         op, up) in cur:
        seen += 1
        base = gid.split("#")[0]
        if base not in wanted:
            continue
        if not cur_pts or cur_pts <= 0:
            continue
        if proj is not None and proj < cur_pts:
            continue
        slot = picks.setdefault(base, {"classification": cls})
        for cp in CHECKPOINTS:
            if prog + 1e-9 < cp:
                continue
            prev = slot.get(cp)
            if prev is None or prog < prev[0] or (prog == prev[0] and ts < prev[1]):
                slot[cp] = (prog, ts, line, proj, fair, op, up)
    conn.close()
    print(f"streamed {seen} projections over {len(picks)} wanted games")
    return picks


def ev(under_rate: float, price: float) -> float:
    """EV per unit staked on one side at `price` (decimal)."""
    return under_rate * (price - 1.0) - (1.0 - under_rate)


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (c - r) / d, (c + r) / d


def cell(rows: list[dict]) -> dict:
    n = len(rows)
    wins = sum(r["under"] for r in rows)
    rate = wins / n if n else 0.0
    price = statistics.fmean(r["price"] for r in rows) if n else 0.0
    novig = statistics.fmean(r["novig"] for r in rows) if n else 0.0
    be = 1.0 / price if price else 0.0
    lo, hi = wilson(wins, n)
    e = ev(rate, price)
    # money-weighted EV lower bound (Wilson floor at the same average price)
    e_lo = ev(lo, price)
    return {"n": n, "wins": wins, "rate": rate, "price": price,
            "be": be, "novig": novig, "ev": e, "ev_lo": e_lo,
            "edge_pp": 100 * (rate - be), "lo": lo, "hi": hi}


def halves(rows: list[dict]) -> tuple[dict, dict]:
    dates = sorted({r["date"] for r in rows})
    if len(dates) < 2:
        return {}, {}
    mid = dates[len(dates) // 2]
    a = [r for r in rows if r["date"] < mid]
    b = [r for r in rows if r["date"] >= mid]
    return (cell(a) if a else {}), (cell(b) if b else {})


def fmt_cell(c: dict) -> str:
    if not c or not c["n"]:
        return "—"
    return (f"{100 * c['rate']:.1f}% ({c['n']}) · BE {100 * c['be']:.1f}% · "
            f"EV {100 * c['ev']:+.1f}%")


def verdict(c: dict, h1: dict, h2: dict) -> str:
    if c["n"] < MIN_N:
        return f"thin (n<{MIN_N})"
    stable = (h1.get("ev", -1) > 0 and h2.get("ev", -1) > 0)
    if c["ev"] > 0 and c["ev_lo"] > 0 and stable:
        return "EDGE"
    if c["ev"] > 0 and stable:
        return "EDGE (weak)"
    if c["ev"] > 0:
        return "UNSTABLE"
    return "—"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--end", default="2026-12-08")
    ap.add_argument("--out", default=str(
        ROOT / "analysis" / "under_edges_2026-12-09.md"))
    args = ap.parse_args()

    end = dt.date.fromisoformat(args.end)
    start = end - dt.timedelta(days=args.days - 1)
    finals_path = ROOT / "analysis" / f"zscore_finals_window_{end}.json"
    if not finals_path.exists():
        print(f"missing cached finals {finals_path}", file=sys.stderr)
        return 1
    finals = load_finals(finals_path)
    print(f"window {start} .. {end}; cached finals: {len(finals)}")

    picks = stream_picks(start.strftime("%Y-%m-%dT00:00:00"), set(finals))

    rows = []
    price_missing = 0
    for gid, slot in picks.items():
        fin = finals[gid]
        comp = fin.get("competition") or slot.get("classification") or "?"
        for cp in CHECKPOINTS:
            p = slot.get(cp)
            if not p:
                continue
            prog, ts, line, proj, fair, op, up = p
            if fin["final_total"] == line:
                continue          # push: no bet settles
            if not (_finite(op) and _finite(up)) or op <= 1.01 or up <= 1.01:
                price_missing += 1
                continue
            u = 1.0 / up
            o = 1.0 / op
            rows.append({
                "gid": gid, "comp": comp, "cp": cp,
                "date": fin.get("fixture_date") or ts[:10],
                "line": line, "final": fin["final_total"],
                "under": 1 if fin["final_total"] < line else 0,
                "price": up, "novig": u / (u + o),
                "pace_r": line - proj if proj is not None else None,
                "fair_r": line - fair if fair is not None else None,
            })
    graded = len({r["gid"] for r in rows})
    print(f"graded checkpoint rows: {len(rows)} over {graded} games "
          f"(dropped {price_missing} for missing/absurd prices)")
    if not rows:
        print("no graded rows", file=sys.stderr)
        return 1

    comps = sorted({r["comp"] for r in rows})
    out = ["# UNDER edges measured against the live price", "",
           f"Window: **{start} .. {end}** ({args.days} days). "
           f"Games graded: {graded}; checkpoint rows: {len(rows)} "
           "(pushes excluded).", "",
           "Edge is only claimed when EV per unit is positive on the whole "
           "window, its Wilson 95% lower bound stays above zero, and the EV "
           "is positive in BOTH halves (split on fixture date).", ""]

    # ---- 1. competition x checkpoint -------------------------------------
    out += ["## 1. UNDER by competition × checkpoint", "",
            "`BE` is the average break-even (1/under_price) of the rows in the "
            "cell; `EV` is money-weighted per unit.", "",
            "| competition | cp | cell | half 1 | half 2 | verdict |",
            "|---|---|---|---|---|---|"]
    ranked = []
    for comp in comps:
        for cp in CHECKPOINTS:
            sub = [r for r in rows if r["comp"] == comp and r["cp"] == cp]
            if len(sub) < 30:
                continue
            c = cell(sub)
            h1, h2 = halves(sub)
            v = verdict(c, h1, h2)
            out.append(f"| {comp} | {cp}% | {fmt_cell(c)} | "
                       f"{fmt_cell(h1)} | {fmt_cell(h2)} | {v} |")
            if v.startswith("EDGE"):
                ranked.append((c["ev"], comp, f"{cp}%", c, v))
    out.append("")

    # ---- 2. pooled by checkpoint ----------------------------------------
    out += ["## 2. Pooled across all competitions", "",
            "| cp | cell | half 1 | half 2 | verdict |", "|---|---|---|---|---|"]
    for cp in CHECKPOINTS:
        sub = [r for r in rows if r["cp"] == cp]
        c = cell(sub)
        h1, h2 = halves(sub)
        v = verdict(c, h1, h2)
        out.append(f"| {cp}% | {fmt_cell(c)} | {fmt_cell(h1)} | "
                   f"{fmt_cell(h2)} | {v} |")
        if v.startswith("EDGE"):
            ranked.append((c["ev"], "ALL", f"{cp}%", c, v))
    out.append("")

    # ---- 3. residual-conditioned ----------------------------------------
    # A cell is the market line minus our own number; a positive residual
    # means the line sits above our projection, i.e. UNDER is the live side.
    out += ["## 3. Conditioned on our number vs the line", "",
            "`res` = live line − (pace projection / fair total), the row's own "
            "value. Bins are fixed widths of 4 points so a cell means the same "
            "thing in every competition. Only cells with n ≥ 100 are shown.",
            ""]
    for label, key in (("PACE (line − trajectory projection)", "pace_r"),
                       ("FAIR (line − fair total)", "fair_r")):
        out += [f"### {label}", "",
                "| competition | cp | res bin | cell | half 1 | half 2 | verdict |",
                "|---|---|---|---|---|---|---|"]
        for comp in comps + ["ALL"]:
            for cp in (50, 70, 85):
                subs = [r for r in rows
                        if (comp == "ALL" or r["comp"] == comp)
                        and r["cp"] == cp and r[key] is not None]
                if len(subs) < MIN_N:
                    continue
                lo = math.floor(min(r[key] for r in subs) / 4) * 4
                hi = math.ceil(max(r[key] for r in subs) / 4) * 4
                edges = []
                b = lo
                while b < hi:
                    band = [r for r in subs if b <= r[key] < b + 4]
                    if band:
                        c = cell(band)
                        h1, h2 = halves(band)
                        v = verdict(c, h1, h2)
                        edges.append(f"{b:+d}..{b + 4:+d}")
                        out.append(f"| {comp} | {cp}% | {b:+d}..{b + 4:+d} | "
                                   f"{fmt_cell(c)} | {fmt_cell(h1)} | "
                                   f"{fmt_cell(h2)} | {v} |")
                        if v.startswith("EDGE"):
                            ranked.append((c["ev"], f"{comp} [{key} {b:+d}.."
                                           f"{b + 4:+d}]", f"{cp}%", c, v))
                    b += 4
        out.append("")

    # ---- 4. ranked summary ----------------------------------------------
    out += ["## 4. Ranked edges", ""]
    ranked.sort(key=lambda x: -x[0])
    if not ranked:
        out.append("No cell met the edge bar (positive EV overall, positive "
                   "Wilson lower bound, positive in both halves, n ≥ "
                   f"{MIN_N}).")
    else:
        out += ["| # | segment | cp | n | UNDER | avg price | BE | EV/unit | "
                "Wilson 95% | strength |", "|---|---|---|---|---|---|---|---|---|---|"]
        for i, (e, seg, cp, c, v) in enumerate(ranked[:25], 1):
            out.append(f"| {i} | {seg} | {cp} | {c['n']} | "
                       f"{100 * c['rate']:.1f}% | {c['price']:.3f} | "
                       f"{100 * c['be']:.1f}% | {100 * e:+.1f}% | "
                       f"{100 * c['lo']:.1f}–{100 * c['hi']:.1f}% | {v} |")
    out.append("")
    out += ["## Caveats", "",
            "- In-sample selection: the best cells out of ~hundreds are "
            "upward-biased even with the both-halves test. Treat these as "
            "candidates to forward-test, not as settled edges.",
            "- Prices are the live PokerBet prices at the checkpoint "
            "observation; a real stake may not fill at that price.",
            "- Checkpoints are the first projection at/after the percentage, "
            "so progress varies slightly within a cell.",
            "- Finals are the eu-swarm feed; pushes are excluded from both "
            "numerator and denominator.", ""]

    text = "\n".join(out) + "\n"
    Path(args.out).write_text(text)
    print(f"written -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
