#!/usr/bin/env python3
"""Read-only: does a z-score gate on the residual beat the live UNDER price?

The 2026-12-08 z-score report measured plain UNDER hit rates per z band and
never compared them to the price.  The 2026-12-09 price report binned the raw
residual, which means "16 points below the line" is a different event in CBA
than in the NBA.  This script closes both gaps:

    z  = (live line - our number) standardised per competition x checkpoint
    EV = U%*(price-1) - (1-U%)      at the live under_price of the same row

Reporting:
  1. EV by z band, per competition, pooled across checkpoints
  2. z threshold ladder (z >= cut) with the share of rows the gate keeps
  3. the same ladder per checkpoint, pooled across competitions
  4. walk-forward: mu/sd from the first half applied to the second half only

A band is only called an EDGE when EV is positive overall, its Wilson 95%
lower bound stays above zero, and EV is positive in both date halves.

The graded rows are cached (gzip JSON) so re-runs are seconds, not minutes.

READ-ONLY: blm_metrics_clean.db opened mode=ro + PRAGMA query_only.
Finals come from analysis/zscore_finals_window_<end>.json (eu-swarm feed).
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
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
BANDS = ((-99.0, -2.0, "z<-2"), (-2.0, -1.0, "-2..-1"),
         (-1.0, 0.0, "-1..0"), (0.0, 1.0, "0..1"),
         (1.0, 2.0, "1..2"), (2.0, 99.0, "z>2"))
CUTS = (0.0, 0.5, 1.0, 1.5, 2.0)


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
    for (gid, cls, ts, prog, line, proj, fair, cur_pts, op, up) in cur:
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
    be = 1.0 / price if price else 0.0
    lo, hi = wilson(wins, n)
    return {"n": n, "wins": wins, "rate": rate, "price": price, "be": be,
            "ev": ev(rate, price), "ev_lo": ev(lo, price),
            "lo": lo, "hi": hi}


def halves(rows: list[dict], mid: str) -> tuple[list[dict], list[dict]]:
    return [r for r in rows if r["date"] < mid], [r for r in rows if r["date"] >= mid]


def fmt_cell(c: dict) -> str:
    if not c or not c["n"]:
        return "—"
    return (f"{100 * c['rate']:.1f}% ({c['n']}) · {c['price']:.3f} · "
            f"BE {100 * c['be']:.1f}% · EV {100 * c['ev']:+.1f}%")


def verdict(c: dict, h1: dict, h2: dict) -> str:
    if c["n"] < MIN_N:
        return f"thin (n<{MIN_N})"
    stable = h1.get("ev", -1) > 0 and h2.get("ev", -1) > 0
    if c["ev"] > 0 and c["ev_lo"] > 0 and stable:
        return "EDGE"
    if c["ev"] > 0 and stable:
        return "EDGE (weak)"
    if c["ev"] > 0:
        return "UNSTABLE"
    return "—"


def standardise(rows: list[dict], key: str) -> None:
    """z per competition x checkpoint, in-sample over this window."""
    groups: dict[tuple, list[float]] = {}
    for r in rows:
        if r[key] is not None:
            groups.setdefault((r["comp"], r["cp"]), []).append(r[key])
    params = {}
    for k, vals in groups.items():
        mu = statistics.fmean(vals)
        sd = statistics.pstdev(vals) if len(vals) > 1 else 0.0
        params[k] = (mu, sd)
    for r in rows:
        mu, sd = params.get((r["comp"], r["cp"]), (None, 0.0))
        r["z_" + key] = ((r[key] - mu) / sd
                         if r[key] is not None and mu is not None and sd > 0
                         else None)


def load_or_build_rows(args, start: dt.date, end: dt.date) -> tuple[list[dict], int]:
    cache = ROOT / "analysis" / f"under_edges_rows_{end}_{args.days}d.json.gz"
    if args.use_cache and cache.exists():
        with gzip.open(cache, "rt") as fh:
            payload = json.load(fh)
        print(f"rows from cache {cache} ({len(payload['rows'])})")
        return payload["rows"], payload["games"]
    finals_path = ROOT / "analysis" / f"zscore_finals_window_{end}.json"
    if not finals_path.exists():
        raise SystemExit(f"missing cached finals {finals_path}")
    finals = load_finals(finals_path)
    print(f"window {start} .. {end}; cached finals: {len(finals)}")
    picks = stream_picks(start.strftime("%Y-%m-%dT00:00:00"), set(finals))
    rows, dropped = [], 0
    for gid, slot in picks.items():
        fin = finals[gid]
        comp = fin.get("competition") or slot.get("classification") or "?"
        for cp in CHECKPOINTS:
            p = slot.get(cp)
            if not p:
                continue
            prog, ts, line, proj, fair, op, up = p
            if fin["final_total"] == line:
                continue
            if not (_finite(op) and _finite(up)) or op <= 1.01 or up <= 1.01:
                dropped += 1
                continue
            u, o = 1.0 / up, 1.0 / op
            rows.append({
                "gid": gid, "comp": comp, "cp": cp,
                "date": fin.get("fixture_date") or ts[:10],
                "line": line, "final": fin["final_total"],
                "under": 1 if fin["final_total"] < line else 0,
                "price": up, "novig": u / (u + o),
                "pace_r": line - proj if proj is not None else None,
                "fair_r": line - fair if fair is not None else None,
            })
    games = len({r["gid"] for r in rows})
    print(f"graded rows {len(rows)} over {games} games (dropped {dropped})")
    cache.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(cache, "wt") as fh:
        json.dump({"rows": rows, "games": games}, fh)
    print(f"cached rows -> {cache}")
    return rows, games


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--end", default="2026-12-08")
    ap.add_argument("--key", default="pace", choices=("pace", "fair", "both"))
    ap.add_argument("--use-cache", dest="use_cache", action="store_true",
                    default=True)
    ap.add_argument("--no-cache", dest="use_cache", action="store_false")
    ap.add_argument("--out", default=str(
        ROOT / "analysis" / "under_edges_z_2026-12-09.md"))
    args = ap.parse_args()

    end = dt.date.fromisoformat(args.end)
    start = end - dt.timedelta(days=args.days - 1)
    rows, games = load_or_build_rows(args, start, end)
    if not rows:
        print("no graded rows", file=sys.stderr)
        return 1
    standardise(rows, "pace_r")
    standardise(rows, "fair_r")

    dates = sorted({r["date"] for r in rows})
    mid = dates[len(dates) // 2]
    comps = sorted({r["comp"] for r in rows})
    keys = [("PACE", "pace_r", "z_pace_r")] if args.key == "pace" else \
           [("FAIR", "fair_r", "z_fair_r")] if args.key == "fair" else \
           [("PACE", "pace_r", "z_pace_r"), ("FAIR", "fair_r", "z_fair_r")]

    out = ["# UNDER edges gated on the z-score, priced at the live line", "",
           f"Window: **{start} .. {end}** ({args.days} days). "
           f"Games graded: {games}; checkpoint rows: {len(rows)} "
           "(pushes excluded).", "",
           "`z` = (live line − our number) standardised per competition × "
           "checkpoint over this window. Positive z means the line sits "
           "ABOVE our number, i.e. UNDER is the live side. Each band is "
           "priced with the live `under_price` of its own rows, so EV is "
           "money-weighted and already pays the margin.", "",
           f"Halves split on fixture date at **{mid}**. A band is called an "
           "edge only if EV > 0 overall, the Wilson 95% lower bound stays "
           "above zero, and EV is positive in BOTH halves.", ""]
    ranked = []

    for label, res_key, z_key in keys:
        out += [f"# {label}: z = line − "
                + ("trajectory projection" if res_key == "pace_r"
                   else "fair total"), ""]

        # ---- 1. EV by z band, per competition, pooled checkpoints --------
        out += ["## 1. EV per z band (all checkpoints pooled)", "",
                "| segment | band | cell | n share | half 1 | half 2 | verdict |",
                "|---|---|---|---|---|---|---|"]
        for comp in comps + ["ALL"]:
            sub = [r for r in rows
                   if (comp == "ALL" or r["comp"] == comp) and r[z_key] is not None]
            if len(sub) < MIN_N:
                continue
            for lo, hi, name in BANDS:
                band = [r for r in sub if lo <= r[z_key] < hi]
                if not band:
                    continue
                c = cell(band)
                h1, h2 = (cell(h) if h else {} for h in halves(band, mid))
                v = verdict(c, h1, h2)
                share = len(band) / len(sub)
                out.append(f"| {comp} | {name} | {fmt_cell(c)} | "
                           f"{100 * share:.1f}% | {fmt_cell(h1)} | "
                           f"{fmt_cell(h2)} | {v} |")
                if v.startswith("EDGE"):
                    ranked.append((c["ev"], f"{comp} [{label}] z {name}",
                                   "pooled", c, v))
        out.append("")

        # ---- 2. threshold ladder, per competition ------------------------
        out += ["## 2. Threshold ladder (bet UNDER only when z ≥ cut)", "",
                "`keep` is the share of that segment's rows the gate keeps. "
                "This is the table a live rule would actually use.", "",
                "| segment | gate | keep | cell | half 1 | half 2 | verdict |",
                "|---|---|---|---|---|---|---|"]
        for comp in comps + ["ALL"]:
            sub = [r for r in rows
                   if (comp == "ALL" or r["comp"] == comp) and r[z_key] is not None]
            if len(sub) < MIN_N:
                continue
            for cut in CUTS:
                gate = [r for r in sub if r[z_key] >= cut]
                if not gate:
                    continue
                c = cell(gate)
                h1, h2 = (cell(h) if h else {} for h in halves(gate, mid))
                v = verdict(c, h1, h2)
                out.append(f"| {comp} | z≥{cut:g} | "
                           f"{100 * len(gate) / len(sub):.1f}% | {fmt_cell(c)} | "
                           f"{fmt_cell(h1)} | {fmt_cell(h2)} | {v} |")
                if v.startswith("EDGE"):
                    ranked.append((c["ev"], f"{comp} [{label}] gate z≥{cut:g}",
                                   "pooled", c, v))
        out.append("")

        # ---- 3. ladder per checkpoint, pooled ---------------------------
        out += ["## 3. Threshold ladder per checkpoint (all competitions)", "",
                "| cp | gate | keep | cell | half 1 | half 2 | verdict |",
                "|---|---|---|---|---|---|---|"]
        for cp in CHECKPOINTS:
            sub = [r for r in rows if r["cp"] == cp and r[z_key] is not None]
            if len(sub) < MIN_N:
                continue
            for cut in (0.0, 1.0, 2.0):
                gate = [r for r in sub if r[z_key] >= cut]
                if not gate:
                    continue
                c = cell(gate)
                h1, h2 = (cell(h) if h else {} for h in halves(gate, mid))
                v = verdict(c, h1, h2)
                out.append(f"| {cp}% | z≥{cut:g} | "
                           f"{100 * len(gate) / len(sub):.1f}% | {fmt_cell(c)} | "
                           f"{fmt_cell(h1)} | {fmt_cell(h2)} | {v} |")
                if v.startswith("EDGE"):
                    ranked.append((c["ev"], f"ALL [{label}] gate z≥{cut:g}",
                                   f"{cp}%", c, v))
        out.append("")

        # ---- 4. walk-forward: params from half 1, graded on half 2 ------
        out += ["## 4. Walk-forward (μ/σ fitted on the first half only)", "",
                "Fitting means the gate's thresholds are not chosen with the "
                "outcome data from the period being scored. Bands that survive "
                "this are the only honest candidates for a forward test.", "",
                "| segment | band | cell (half 2 only) | verdict vs n |",
                "|---|---|---|---|"]
        train, test = halves(rows, mid)
        params = {}
        for comp in comps:
            for cp in CHECKPOINTS:
                vals = [r[res_key] for r in train
                        if r["comp"] == comp and r["cp"] == cp
                        and r[res_key] is not None]
                if len(vals) > 1:
                    sd = statistics.pstdev(vals)
                    if sd > 0:
                        params[(comp, cp)] = (statistics.fmean(vals), sd)
        for comp in comps + ["ALL"]:
            sub = [r for r in test
                   if (comp == "ALL" or r["comp"] == comp)
                   and r[res_key] is not None
                   and (r["comp"], r["cp"]) in params]
            zz = [(r, (r[res_key] - params[(r["comp"], r["cp"])][0])
                   / params[(r["comp"], r["cp"])][1]) for r in sub]
            if not zz:
                continue
            for lo, hi, name in BANDS:
                band = [r for r, z in zz if lo <= z < hi]
                if not band:
                    continue
                c = cell(band)
                out.append(f"| {comp} | {name} | {fmt_cell(c)} | "
                           f"{'EDGE' if c['ev'] > 0 else '—'} |")
                if c["ev"] > 0 and c["n"] >= MIN_N:
                    ranked.append((c["ev"],
                                   f"{comp} [{label}] z {name} (walk-fwd)",
                                   "half 2", c, "EV>0"))
        out.append("")

        # ---- 5. is the tail a real edge or a stale line? ------------------
        # Late in the game the market line should sit close to the eventual
        # final.  If the winning rows win because the line never moved while
        # the game ran away, the row's price is an unfillable quote, not a
        # mispricing we can take.
        out += ["## 5. Is the late tail a real edge or a stale line?", "",
                "`gap` = live line − final. Late in the game a live line "
                "should sit near the final; a large gap with a normal price "
                "means the quote did not move with the score, and that price "
                "is likely unfillable rather than mispriced.", "",
                "| cp | gate | n | UNDER | median gap | share gap>15 | "
                "median price |", "|---|---|---|---|---|---|---|"]
        for cp in (70, 80, 85, 90):
            sub = [r for r in rows if r["cp"] == cp and r[z_key] is not None]
            if not sub:
                continue
            for cut in (1.0, 2.0):
                gate = [r for r in sub if r[z_key] >= cut]
                if not gate:
                    continue
                gaps = [r["line"] - r["final"] for r in gate]
                out.append(
                    f"| {cp}% | z≥{cut:g} | {len(gate)} | "
                    f"{100 * sum(r['under'] for r in gate) / len(gate):.1f}% | "
                    f"{statistics.median(gaps):+.1f} | "
                    f"{100 * sum(1 for g in gaps if g > 15) / len(gaps):.0f}% | "
                    f"{statistics.median(r['price'] for r in gate):.3f} |")
        out.append("")

    # ---- 6. ranked -------------------------------------------------------
    out += ["# Ranked candidates", ""]
    ranked.sort(key=lambda x: -x[0])
    if not ranked:
        out.append("Nothing cleared the bar: no z band or gate priced UNDER "
                   "with positive EV that also held in both halves.")
    else:
        out += ["| # | segment | scope | n | UNDER | price | BE | EV/unit | "
                "Wilson 95% | note |", "|---|---|---|---|---|---|---|---|---|---|"]
        for i, (e, seg, scope, c, v) in enumerate(ranked[:25], 1):
            out.append(f"| {i} | {seg} | {scope} | {c['n']} | "
                       f"{100 * c['rate']:.1f}% | {c['price']:.3f} | "
                       f"{100 * c['be']:.1f}% | {100 * e:+.1f}% | "
                       f"{100 * c['lo']:.1f}–{100 * c['hi']:.1f}% | {v} |")
    out += ["", "# Caveats", "",
            "- z is standardised in-sample (whole window), so bands learn the "
            "window's own mean/sd; section 4 is the out-of-sample check.",
            "- Prices are the live PokerBet prices at the checkpoint "
            "observation; a real stake may not fill there.",
            "- Many bands are tested, so even both-halves survivors are "
            "selection-biased. Treat these as forward-test candidates.",
            "- The pooled UNDER rate at every checkpoint in the 2026-12-09 "
            "price report was ~50% against a ~53% break-even, so any positive "
            "cell here has to be a conditional effect, not volume.", ""]

    Path(args.out).write_text("\n".join(out) + "\n")
    print(f"written -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
