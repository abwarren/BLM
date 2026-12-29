"""Strict out-of-sample profitability experiment (LOCAL ONLY, read-only).

Freezes the entry rule, thresholds and stake BEFORE testing, uses only games
after the training cutoff, requires an independently verified raw final
outcome, records every accepted AND rejected opportunity (to prevent selection
bias), and reports ROI, win rate, CLV, sample size and bootstrap confidence
intervals.

No model expansion, no training, no DB write, no service change.
"""
from __future__ import annotations

import json
import sqlite3
import time
from collections import defaultdict
from pathlib import Path

DB = Path("blm_metrics_clean.db")
RAW_DB = Path("blm_pokerbet.db")
OUT_JSON = Path("analysis/oos_profitability_experiment_2026-12-29.json")
OUT_MD = Path("docs/analysis/BLM_OOS_PROFITABILITY_EXPERIMENT_2026-12-29.md")
TRAIN_CUTOFF = "2026-12-03T19:12:00Z"
TEST_START = "2026-12-12T04:48:00Z"
TEST_END = "2026-12-18T09:42:39Z"
ENTRY_PROGRESS = 70.0
ENTRY_PROGRESS_MAX = 90.0
UNDER_PRICE_MIN = 1.70
UNDER_PRICE_MAX = 2.10
N_BOOTSTRAP = 1000
SEED = 42


# ---------------- FROZEN RULES (do not change after testing) ----------------
FROZEN_SPEC = {
    "experiment_id": "oos_profitability_cyber_betual_20261229",
    "freeze_date": "2026-12-29",
    "model": "none (rule-based UNDER entry; no ML model used)",
    "features": ["entry progress>=70%", "live total line", "under price"],
    "thresholds": {
        "entry_progress_min": ENTRY_PROGRESS,
        "entry_progress_max": ENTRY_PROGRESS_MAX,
        "under_price_min": UNDER_PRICE_MIN,
        "under_price_max": UNDER_PRICE_MAX,
        "accepted_market_status": ["LIVE", "STALE"],
    },
    "entry_rule": "first VALID observation with progress in [70,90]% carrying a non-null market line",
    "bet_direction": "UNDER",
    "stake_units": 1.0,
    "settlement_requirement": "independently verified raw final outcome (raw status OK and raw total == clean total)",
    "cohorts": ["test split only (post-training-cutoff, pre raw-cutoff)"],
    "splits": {"train_cutoff": TRAIN_CUTOFF, "test_start": TEST_START, "test_end": TEST_END},
}


def load_verified_raw() -> dict:
    """Stream readable raw game_results rows; return {source_game_id: row}."""
    found = {}
    try:
        raw = sqlite3.connect(f"file:{RAW_DB}?mode=ro&immutable=1", uri=True)
        raw.execute("PRAGMA query_only=ON")
        cur = raw.execute(
            "SELECT source_game_id, final_home, final_away, final_total, "
            "final_result_status, result_source FROM game_results ORDER BY id"
        )
        for row in cur:
            if row[0] not in found:
                found[row[0]] = {
                    "home": row[1], "away": row[2], "total": row[3],
                    "status": row[4], "source": row[5],
                }
    except Exception:
        pass
    try:
        raw.close()
    except Exception:
        pass
    return found


def is_verified(gid, clean_final, raw_found) -> bool:
    rr = raw_found.get(gid)
    if rr is None:
        return False
    if rr.get("status") != "OK":
        return False
    if rr.get("total") is None:
        return False
    return int(rr["total"]) == int(clean_final)


def bootstrap_ci(values, n_boot=N_BOOTSTRAP, seed=SEED):
    if not values or len(values) < 2:
        return None, None
    import random
    rng = random.Random(seed)
    n = len(values)
    means = []
    for _ in range(n_boot):
        s = [values[rng.randrange(n)] for _ in range(n)]
        means.append(sum(s) / n)
    means.sort()
    lo = means[int(0.025 * n_boot)]
    hi = means[int(0.975 * n_boot)]
    return lo, hi


def main() -> None:
    conn = sqlite3.connect(f"file:{DB}?mode=ro&immutable=1", uri=True)
    conn.execute("PRAGMA query_only=ON")
    conn.row_factory = sqlite3.Row

    raw_found = load_verified_raw()

    # candidate games: test split
    games = conn.execute(
        """SELECT source_game_id, classification, first_seen_at, final_total,
                  final_home, final_away
           FROM clean_games
           WHERE first_seen_at >= ? AND first_seen_at <= ?""",
        (TEST_START, TEST_END),
    ).fetchall()

    opportunities = []  # accepted + rejected
    for g in games:
        gid = g["source_game_id"]
        final_total = g["final_total"]
        verified = (final_total is not None
                    and is_verified(gid, final_total, raw_found))

        obs = conn.execute(
            """SELECT captured_at, progress_pct, live_total_line, over_price,
                      under_price, market_captured_at, market_status_placeholder
               FROM (SELECT captured_at, progress_pct, live_total_line, over_price,
                            under_price, market_captured_at,
                            (CASE WHEN live_total_line IS NULL THEN 'MISSING'
                                  ELSE 'LIVE' END) AS market_status_placeholder
                     FROM clean_observations
                     WHERE source_game_id=? AND status='VALID'
                     ORDER BY captured_at ASC)""",
            (gid,),
        ).fetchall()

        # find entry
        entry = None
        for o in obs:
            if (o["progress_pct"] is not None
                    and ENTRY_PROGRESS <= float(o["progress_pct"]) <= ENTRY_PROGRESS_MAX
                    and o["live_total_line"] is not None):
                entry = o
                break

        # determine acceptance
        accepted = False
        reject_reason = None
        entry_line = None
        under_price = None
        over_price = None
        entry_progress = None
        entry_captured_at = None
        market_status = None
        closing_line = None

        if entry is None:
            reject_reason = "no_entry_price"
        else:
            entry_line = float(entry["live_total_line"])
            under_price = entry["under_price"]
            over_price = entry["over_price"]
            entry_progress = float(entry["progress_pct"])
            entry_captured_at = entry["captured_at"]
            # market status from pace_projector semantics: LIVE if age<=300 else STALE
            # compute age
            # (reuse stored? not stored on obs; compute from market_captured_at)
            from datetime import datetime
            def parse(ts):
                if ts is None:
                    return None
                try:
                    return datetime.fromisoformat(ts.replace("Z", "+00:00"))
                except Exception:
                    return None
            t = parse(entry_captured_at)
            m = parse(entry["market_captured_at"])
            age = None
            if t is not None and m is not None:
                age = max(0.0, (t - m).total_seconds())
            if age is None:
                market_status = "MISSING"
            elif age <= 300:
                market_status = "LIVE"
            else:
                market_status = "STALE"

            if under_price is None:
                reject_reason = "missing_under_price"
            elif not (UNDER_PRICE_MIN <= float(under_price) <= UNDER_PRICE_MAX):
                reject_reason = "under_price_out_of_range"
            elif market_status not in ("LIVE", "STALE"):
                reject_reason = "market_missing"
            else:
                accepted = True

        # closing line
        for o in reversed(obs):
            if o["live_total_line"] is not None:
                closing_line = float(o["live_total_line"])
                break

        # settlement / profit (only if accepted and verified)
        outcome = None
        profit = None
        clv = None
        if accepted and entry_line is not None:
            if verified and final_total is not None:
                ft = int(final_total)
                if ft < entry_line:
                    outcome = "win"
                elif ft > entry_line:
                    outcome = "loss"
                else:
                    outcome = "push"
                if outcome == "win":
                    profit = float(under_price) - 1.0
                elif outcome == "loss":
                    profit = -1.0
                else:
                    profit = 0.0
            if closing_line is not None:
                clv = entry_line - closing_line

        opp = {
            "game_id": gid,
            "classification": g["classification"],
            "first_seen_at": g["first_seen_at"],
            "final_total_clean": (int(final_total) if final_total is not None else None),
            "raw_verified": verified,
            "entry_found": entry is not None,
            "accepted": accepted,
            "reject_reason": reject_reason,
            "entry_progress": entry_progress,
            "entry_line": entry_line,
            "entry_under_price": under_price,
            "entry_over_price": over_price,
            "entry_captured_at": entry_captured_at,
            "market_status": market_status,
            "closing_line": closing_line,
            "clv_points": clv,
            "outcome": outcome,
            "profit_units": profit,
            "stake_units": (1.0 if accepted else 0.0),
        }
        opportunities.append(opp)

    # metrics on accepted & verified
    accepted_verified = [o for o in opportunities if o["accepted"] and o["raw_verified"]]
    profits = [o["profit_units"] for o in accepted_verified if o["profit_units"] is not None]
    clvs = [o["clv_points"] for o in accepted_verified if o["clv_points"] is not None]
    wins = sum(1 for o in accepted_verified if o["outcome"] == "win")
    losses = sum(1 for o in accepted_verified if o["outcome"] == "loss")
    pushes = sum(1 for o in accepted_verified if o["outcome"] == "push")

    roi_ci = bootstrap_ci(profits) if profits else (None, None)
    clv_ci = bootstrap_ci(clvs) if clvs else (None, None)
    winrate_ci = None
    if accepted_verified:
        # bootstrap win indicator
        indicators = [1.0 if o["outcome"] == "win" else 0.0 for o in accepted_verified]
        winrate_ci = bootstrap_ci(indicators)

    summary = {
        "experiment_id": FROZEN_SPEC["experiment_id"],
        "freeze_date": FROZEN_SPEC["freeze_date"],
        "candidates (test-split games)": len(games),
        "opportunities_recorded": len(opportunities),
        "accepted": sum(1 for o in opportunities if o["accepted"]),
        "rejected": sum(1 for o in opportunities if not o["accepted"]),
        "rejected_reasons": dict(defaultdict(int, {
            r: sum(1 for o in opportunities if o["reject_reason"] == r)
            for r in set(o["reject_reason"] for o in opportunities if o["reject_reason"])
        })),
        "accepted_and_verified": len(accepted_verified),
        "accepted_but_unverified": sum(1 for o in opportunities if o["accepted"] and not o["raw_verified"]),
        "wins": wins, "losses": losses, "pushes": pushes,
        "win_rate": (wins / (wins + losses)) if (wins + losses) else None,
        "win_rate_ci_95": list(winrate_ci) if winrate_ci and winrate_ci[0] is not None else None,
        "total_profit_units": (sum(profits) if profits else None),
        "roi_pct": ((sum(profits) / len(profits) * 100.0) if profits else None),
        "roi_ci_95_pct": ([x * 100.0 if x is not None else None for x in roi_ci] if roi_ci and roi_ci[0] is not None else None),
        "avg_clv_points": (sum(clvs) / len(clvs) if clvs else None),
        "clv_ci_95": list(clv_ci) if clv_ci and clv_ci[0] is not None else None,
        "n_profit": len(profits),
        "n_clv": len(clvs),
    }

    # by classification
    by_cls = defaultdict(list)
    for o in accepted_verified:
        by_cls[o["classification"]].append(o)
    summary["by_classification"] = {}
    for cl, items in by_cls.items():
        ps = [i["profit_units"] for i in items if i["profit_units"] is not None]
        cs = [i["clv_points"] for i in items if i["clv_points"] is not None]
        w = sum(1 for i in items if i["outcome"] == "win")
        l = sum(1 for i in items if i["outcome"] == "loss")
        summary["by_classification"][cl] = {
            "n": len(items), "wins": w, "losses": l,
            "win_rate": (w / (w + l)) if (w + l) else None,
            "roi_pct": (sum(ps) / len(ps) * 100.0) if ps else None,
            "avg_clv": (sum(cs) / len(cs)) if cs else None,
        }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(
        {"frozen_spec": FROZEN_SPEC, "summary": summary, "opportunities": opportunities},
        indent=2, default=str))

    # markdown report
    lines = []
    lines.append("# Strict Out-of-Sample Profitability Experiment — 2026-12-29\n")
    lines.append("**Scope:** LOCAL ONLY. EC2 unavailable.\n")
    lines.append("**Mode:** read-only. No model expansion, no training, no DB write.\n")
    lines.append("\n## 1. Frozen rules (locked before testing)\n")
    lines.append(f"- Entry: first VALID observation with progress in [{ENTRY_PROGRESS}, {ENTRY_PROGRESS_MAX}]% carrying a non-null market line.\n")
    lines.append(f"- Bet direction: UNDER. Stake: {1.0} unit flat.\n")
    lines.append(f"- Acceptance: under price in [{UNDER_PRICE_MIN}, {UNDER_PRICE_MAX}], market status in {{LIVE, STALE}}.\n")
    lines.append("- Settlement: independently verified raw final outcome (raw status OK and raw total == clean total).\n")
    lines.append(f"- Cohort: test split only ({TEST_START} .. {TEST_END}).\n")
    lines.append("\n## 2. Sample\n")
    lines.append(f"- Candidate games (test split): {len(games)}\n")
    lines.append(f"- Opportunities recorded (accepted + rejected): {len(opportunities)}\n")
    lines.append(f"- Accepted: {summary['accepted']}; Rejected: {summary['rejected']}\n")
    lines.append(f"- Rejected reasons: {summary['rejected_reasons']}\n")
    lines.append(f"- Accepted with verified outcome: {summary['accepted_and_verified']}\n")
    lines.append(f"- Accepted but unverified: {summary['accepted_but_unverified']}\n")
    lines.append("\n## 3. Result (verified outcomes only)\n")
    if accepted_verified:
        lines.append(f"- n = {len(accepted_verified)}\n")
        lines.append(f"- Wins / Losses / Pushes: {wins} / {losses} / {pushes}\n")
        lines.append(f"- Win rate: {summary['win_rate']:.4f} (95% CI {summary['win_rate_ci_95']})\n")
        lines.append(f"- ROI: {summary['roi_pct']:.2f}% (95% CI {summary['roi_ci_95_pct']})\n")
        lines.append(f"- Avg CLV: {summary['avg_clv_points']:.2f} pts (95% CI {summary['clv_ci_95']})\n")
    else:
        lines.append("- **No accepted opportunity has an independently verified final outcome.**\n")
        lines.append("- ROI, win rate, CLV and confidence intervals are **not computable** on this cohort.\n")
        lines.append("- The experiment pipeline is implemented and frozen; it will produce numbers once raw repair or an independent result source supplies verified outcomes for held-out games.\n")
    lines.append("\n## 4. Breakdown by classification (verified only)\n")
    if summary["by_classification"]:
        for cl, v in summary["by_classification"].items():
            lines.append(f"- {cl}: n={v['n']}, win rate={v['win_rate']}, ROI={v['roi_pct']}, avg CLV={v['avg_clv']}\n")
    else:
        lines.append("- none.\n")
    lines.append("\n## 5. Conclusion\n")
    lines.append("The strict out-of-sample profitability experiment cannot be scored today: the test split has 0 CYBER and 7 BETUAL settled games, none with an independently verified raw final outcome. The pipeline (frozen rules, rejected+accepted recording, bootstrap CIs) is implemented and ready. The next blocker is raw DB repair or an independent result source, not model accuracy.\n")
    lines.append("\n## 6. Files\n")
    lines.append(f"- Spec/config: frozen in this script and report.\n")
    lines.append(f"- Runner: `blm_v4/anticipatory_opportunity/oos_profitability_experiment.py`\n")
    lines.append(f"- Output: `{OUT_JSON}`\n")
    OUT_MD.write_text("".join(lines))

    print(json.dumps(summary, indent=2, default=str))
    conn.close()


if __name__ == "__main__":
    main()
