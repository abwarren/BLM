"""Opportunity Lifecycle V2 replay validation on unseen chronological games.

Primary universe: locked test split (last 20% of games by first actionable
observation) of the V2 pre-drop dataset. One candidate per game (first
qualifying observation). Compares:
  1. immediate-entry (enter at candidate observation),
  2. candidate-then-confirm (wait for mandatory multi-signal confirmation),
  3. no-entry baseline.

Uses historical line/odds at the simulated entry timestamp and the game's
final total as outcome label. Repeated checkpoints in one game are never
counted as independent bets.

Outputs:
  docs/analysis/LIFECYCLE_VALIDATION_V2.json
  docs/analysis/OPPORTUNITY_LIFECYCLE_V2.md
"""
import json
import math
import os
import sys
from collections import Counter

import numpy as np
import pandas as pd
from scipy.stats import norm

ROOT = "/home/ubuntu/blm-opp-research"
sys.path.insert(0, ROOT)
RES = "/srv/blm/data/research/predrop_v2"
TEST_SCORED = os.path.join(RES, "test_scored_v2.parquet")
METRICS = os.path.join(ROOT, "docs/analysis/PREDROP_V2_METRICS.json")
OUT_JSON = os.path.join(ROOT, "docs/analysis/LIFECYCLE_VALIDATION_V2.json")
OUT_MD = os.path.join(ROOT, "docs/analysis/OPPORTUNITY_LIFECYCLE_V2.md")

from blm_v4.opportunity_lifecycle.manager import OpportunityLifecycleManager, TransitionError
from blm_v4.opportunity_lifecycle.states import State
from blm_v4.opportunity_lifecycle.rules import rules_v2

CUTOFF = 92.0
CAND_MIN_PROGRESS = 70.0
CAND_MAX_PROGRESS = 92.0
CAND_MIN_PDROP = 0.50
CONFIRM_CFG = {
    "min_progress": 70.0,
    "max_progress": 92.0,
    "min_p_drop": 0.60,
    "min_line_fair_edge": 1.0,
    "min_ev": -0.10,
    "min_under_odds": 1.30,
    "max_under_odds": 3.00,
    "max_market_age_sec": 15.0,
    "max_line_vol_5": 2.0,
    "max_line_up_jump": 2.0,
    "max_prediction_uncertainty": 0.40,
    "min_pace_gap": -1.0,
}
BOOT = 2000
SEED = 42


def wilson(k, n, z=1.96):
    if n == 0:
        return [None, None]
    p = k / n
    den = 1 + z * z / n
    c = p + z * z / (2 * n)
    m = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    return [(c - m) / den, (c + m) / den]


def bootstrap_ci(profits, wins, n_boot=BOOT, seed=SEED):
    arr = np.asarray(profits, dtype=float)
    w = np.asarray(wins, dtype=float)
    n = len(arr)
    if n == 0:
        return {"roi_ci95": [None, None], "win_rate_ci95": [None, None], "n_boot": 0}
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_boot, n))
    roi = arr[idx].mean(axis=1)
    # win rate over non-push entries (wins=1 only; use denominator of non-push)
    # profits array already excludes pushes? we handle with win array and nonpush array
    return {
        "roi_ci95": [float(np.percentile(roi, 2.5)), float(np.percentile(roi, 97.5))],
        "n_boot": n_boot,
    }


def max_drawdown(profits_chron):
    cum = 0.0
    peak = 0.0
    dd = 0.0
    for p in profits_chron:
        cum += p
        peak = max(peak, cum)
        dd = min(dd, cum - peak)
    return float(dd)


def summarize_entries(entries):
    """entries: list of dicts with profit, win, push, ev, odds, line, gid, entry_ts, detection_ts, drop_lead."""
    n = len(entries)
    if n == 0:
        return {
            "bets": 0,
            "games": 0,
            "wins": 0,
            "losses": 0,
            "pushes": 0,
            "win_rate": None,
            "roi_pct": None,
            "net_profit_units": 0.0,
            "avg_ev": None,
            "avg_odds": None,
            "max_drawdown_units": 0.0,
            "roi_ci95": [None, None],
            "win_rate_ci95": [None, None],
            "win_rate_wilson95": [None, None],
        }
    wins = [e for e in entries if e["win"]]
    losses = [e for e in entries if not e["win"] and not e["push"]]
    pushes = [e for e in entries if e["push"]]
    profits = [e["profit"] for e in entries]
    nonpush = len(wins) + len(losses)
    wr = len(wins) / nonpush if nonpush else None
    roi = float(np.mean(profits))  # stake=1 per bet, pushes contribute 0
    chron = sorted(entries, key=lambda x: (x["entry_ts"], x["gid"]))
    ci = bootstrap_ci(profits, [e["win"] for e in entries])
    evs = [e["ev"] for e in entries if e["ev"] is not None and np.isfinite(e["ev"])]
    return {
        "bets": n,
        "games": len(set(e["gid"] for e in entries)),
        "wins": len(wins),
        "losses": len(losses),
        "pushes": len(pushes),
        "win_rate": float(wr) if wr is not None else None,
        "roi_pct": float(roi * 100.0),
        "net_profit_units": float(sum(profits)),
        "avg_ev": float(np.mean(evs)) if evs else None,
        "avg_odds": float(np.mean([e["odds"] for e in entries])),
        "max_drawdown_units": max_drawdown([e["profit"] for e in chron]),
        "roi_ci95": ci["roi_ci95"],
        "win_rate_wilson95": wilson(len(wins), nonpush) if nonpush else [None, None],
        "n_boot": ci["n_boot"],
    }


def main():
    ts = pd.read_parquet(TEST_SCORED)
    ts = ts.replace([np.inf, -np.inf], np.nan)
    ts["captured_at"] = pd.to_datetime(ts["captured_at"], utc=True)
    ts = ts.sort_values(["gid", "captured_at", "obs_id"]).reset_index(drop=True)
    metrics = json.load(open(METRICS))
    cal = metrics.get("under_probability_calibration_test", {})
    band_res = cal.get("band_residuals_train", {})
    res_mean = cal.get("residual_mean_train_fair", 0.0)
    res_std = cal.get("residual_std_train_fair", 12.0)
    # residual model for UNDER probability: P(final_total < line) = Phi((line - fair - mu)/sigma)
    mu = ts["bucket"].map({b: band_res.get(b, {}).get("mean", res_mean) for b in ["0-25", "25-50", "50-75", "75-92"]}).fillna(res_mean)
    sd = ts["bucket"].map({b: band_res.get(b, {}).get("std", res_std) for b in ["0-25", "25-50", "50-75", "75-92"]}).fillna(res_std).replace(0, np.nan)
    ts["p_under"] = norm.cdf((ts["line"] - ts["fair"] - mu) / sd)
    ts["ev_under"] = ts["p_under"] * ts["under_price"] - 1.0
    ts["pace_gap"] = ts["required_pace"] - ts["actual_pace"]
    ts["prediction_uncertainty"] = 1.0 - ts["p_v2_drop3"]

    by_game = {gid: grp for gid, grp in ts.groupby("gid", sort=False)}

    candidates = []
    immediate_entries = []
    confirm_entries = []
    manager = OpportunityLifecycleManager()
    state_counts = Counter()

    rules = rules_v2(CONFIRM_CFG)
    for gid, grp in by_game.items():
        grp = grp.sort_values(["captured_at", "obs_id"]).reset_index(drop=True)
        # candidate creation: first qualifying observation in this game
        cand_mask = (
            (grp["progress_pct"] >= CAND_MIN_PROGRESS)
            & (grp["progress_pct"] <= CAND_MAX_PROGRESS)
            & (grp["p_v2_drop3"] >= CAND_MIN_PDROP)
            & (grp["line"] >= grp["fair"])
            & grp["under_price"].notna()
            & grp["final_total"].notna()
        )
        idxs = np.where(cand_mask.to_numpy())[0]
        if len(idxs) == 0:
            continue
        i0 = int(idxs[0])
        r0 = grp.iloc[i0]
        final_total = float(r0["final_total"])
        cand_ts = r0["captured_at"]

        def settle(line, odds, push_eps=1e-9):
            if abs(final_total - line) <= push_eps:
                return {"win": False, "push": True, "loss": False, "profit": 0.0}
            if final_total < line:
                return {"win": True, "push": False, "loss": False, "profit": float(odds - 1.0)}
            return {"win": False, "push": False, "loss": True, "profit": -1.0}

        # warning time: first future observation in game with line <= cand line - 3
        fut = grp.iloc[i0 + 1 :]
        hit = fut[fut["line"] <= r0["line"] - 3.0]
        drop_lead = (
            float((hit.iloc[0]["captured_at"] - cand_ts).total_seconds() / 60.0) if len(hit) else None
        )

        # immediate entry at candidate observation
        imm = settle(float(r0["line"]), float(r0["under_price"]))
        immediate_entries.append(
            {
                "gid": gid,
                "entry_ts": cand_ts,
                "detection_ts": cand_ts,
                "line": float(r0["line"]),
                "odds": float(r0["under_price"]),
                "ev": float(r0["ev_under"]) if np.isfinite(r0["ev_under"]) else None,
                "profit": imm["profit"],
                "win": imm["win"],
                "push": imm["push"],
                "drop_lead": drop_lead,
            }
        )

        # create candidate in manager
        cid = f"cand_{gid}"
        c = manager.create_candidate(
            game_id=gid,
            direction="UNDER",
            evidence={
                "progress_pct": float(r0["progress_pct"]),
                "p_drop": float(r0["p_v2_drop3"]),
                "line": float(r0["line"]),
                "fair_total": float(r0["fair"]),
                "under_odds": float(r0["under_price"]),
                "ev": float(r0["ev_under"]) if np.isfinite(r0["ev_under"]) else None,
                "pace_gap": float(r0["pace_gap"]) if np.isfinite(r0["pace_gap"]) else None,
                "line_delta_1": float(r0["line_delta_1"]) if np.isfinite(r0["line_delta_1"]) else None,
                "line_vol_5": float(r0["line_vol_5"]) if np.isfinite(r0["line_vol_5"]) else None,
                "market_age_sec": float(r0["market_age_sec"]) if np.isfinite(r0["market_age_sec"]) else None,
                "prediction_uncertainty": float(r0["prediction_uncertainty"]),
            },
            candidate_id=cid,
            detection_ts=str(cand_ts),
            market_line=float(r0["line"]),
            odds=float(r0["under_price"]),
            progress_pct=float(r0["progress_pct"]),
            prediction=float(r0["p_v2_drop3"]),
            supporting_signals=["p_drop3", "line>=fair"],
            model_version="predrop_v2_lgbm",
            creation_reason="candidate_rule_progress_line_pdrop",
            now=str(cand_ts),
        )
        candidates.append(cid)

        # replay monitoring observations after candidate
        confirmed = False
        entered = False
        for j in range(i0 + 1, len(grp)):
            rj = grp.iloc[j]
            if rj["progress_pct"] > CUTOFF:
                break
            now = str(rj["captured_at"])
            evd = {
                "progress_pct": float(rj["progress_pct"]),
                "p_drop": float(rj["p_v2_drop3"]),
                "line": float(rj["line"]),
                "fair_total": float(rj["fair"]),
                "under_odds": float(rj["under_price"]),
                "ev": float(rj["ev_under"]) if np.isfinite(rj["ev_under"]) else None,
                "pace_gap": float(rj["pace_gap"]) if np.isfinite(rj["pace_gap"]) else None,
                "line_delta_1": float(rj["line_delta_1"]) if np.isfinite(rj["line_delta_1"]) else None,
                "line_vol_5": float(rj["line_vol_5"]) if np.isfinite(rj["line_vol_5"]) else None,
                "market_age_sec": float(rj["market_age_sec"]) if np.isfinite(rj["market_age_sec"]) else None,
                "prediction_uncertainty": float(rj["prediction_uncertainty"]),
            }
            ev = manager.evaluate(cid, rules, now=now)
            if ev["decision"] == "CONFIRM":
                manager.transition(cid, State.CONFIRMED, "all_mandatory_confirmation_rules_passed", evidence=evd, now=now)
                rev = manager.revalidate_before_submission(cid, rules, now=now)
                if rev.get("passed"):
                    manager.record_submission(cid, accepted=True, bookmaker_ref=f"sim_{gid}", price=float(rj["line"]), stake=1.0, now=now)
                    confirmed = True
                    entered = True
                    st = settle(float(rj["line"]), float(rj["under_price"]))
                    wait_min = float((rj["captured_at"] - cand_ts).total_seconds() / 60.0)
                    confirm_entries.append(
                        {
                            "gid": gid,
                            "entry_ts": rj["captured_at"],
                            "detection_ts": cand_ts,
                            "line": float(rj["line"]),
                            "odds": float(rj["under_price"]),
                            "ev": float(rj["ev_under"]) if np.isfinite(rj["ev_under"]) else None,
                            "profit": st["profit"],
                            "win": st["win"],
                            "push": st["push"],
                            "wait_min": wait_min,
                            "drop_lead": drop_lead,
                            "confirm_line_delta_vs_candidate": float(rj["line"] - r0["line"]),
                        }
                    )
                break
            elif ev["decision"] == "REJECT":
                manager.transition(cid, State.REJECTED, "mandatory_confirmation_rule_failed", evidence={"failed": ev.get("failed_mandatory", [])}, now=now)
                break
            elif ev["decision"] == "EXPIRED":
                break
            # WAIT not expected when mandatory rules exist; continue monitoring
        if not confirmed and not entered:
            cand = manager.get(cid)
            if State(cand.state) not in (State.REJECTED, State.EXPIRED):
                # entry window passed / no further observations
                manager.expire_due(now=str(grp.iloc[-1]["captured_at"]))
                if State(manager.get(cid).state) not in (State.REJECTED, State.EXPIRED):
                    manager.transition(cid, State.EXPIRED, "no_confirming_observation_before_cutoff", now=str(grp.iloc[-1]["captured_at"]))

    final_states = Counter(manager.get(c).state for c in candidates)
    n_cand = len(candidates)
    confirm_rate = final_states.get("ENTERED", 0) / n_cand if n_cand else None
    reject_rate = final_states.get("REJECTED", 0) / n_cand if n_cand else None
    expiry_rate = final_states.get("EXPIRED", 0) / n_cand if n_cand else None

    immediate_summary = summarize_entries(immediate_entries)
    confirm_summary = summarize_entries(confirm_entries)
    # wait & warning summary
    waits = [e["wait_min"] for e in confirm_entries]
    leads = [e["drop_lead"] for e in confirm_entries if e["drop_lead"] is not None]
    imm_leads = [e["drop_lead"] for e in immediate_entries if e["drop_lead"] is not None]
    warning = {
        "confirmed_entries_with_future_drop3": len(leads),
        "median_warning_min_candidate_to_drop3": float(np.median(leads)) if leads else None,
        "warning_p25": float(np.percentile(leads, 25)) if leads else None,
        "warning_p75": float(np.percentile(leads, 75)) if leads else None,
        "immediate_entries_with_future_drop3": len(imm_leads),
        "immediate_median_warning_min": float(np.median(imm_leads)) if imm_leads else None,
        "mean_waiting_min": float(np.mean(waits)) if waits else None,
        "median_waiting_min": float(np.median(waits)) if waits else None,
        "waiting_p25": float(np.percentile(waits, 25)) if waits else None,
        "waiting_p75": float(np.percentile(waits, 75)) if waits else None,
    }

    # price effect: confirmed vs candidate line
    deltas = [e["confirm_line_delta_vs_candidate"] for e in confirm_entries]
    price_effect = {
        "mean_confirm_minus_candidate_line": float(np.mean(deltas)) if deltas else None,
        "median_confirm_minus_candidate_line": float(np.median(deltas)) if deltas else None,
        "pct_confirm_line_lower": float(np.mean(np.array(deltas) < 0)) if deltas else None,
        "pct_confirm_line_higher": float(np.mean(np.array(deltas) > 0)) if deltas else None,
    }

    no_entry = {"bets": 0, "roi_pct": 0.0, "net_profit_units": 0.0, "note": "baseline: no bets placed"}

    # verdict
    verdict = []
    if confirm_summary["bets"] < 30:
        verdict.append("INSUFFICIENT SAMPLE: fewer than 30 confirmed entries on locked test.")
    if confirm_summary["roi_ci95"][0] is not None and confirm_summary["roi_ci95"][0] > 0:
        verdict.append("POSITIVE ROI CI: confirmed ROI 95% game-clustered CI excludes zero on this locked test.")
    else:
        verdict.append("NO PROVEN PROFITABLE EDGE: confirmed ROI 95% CI includes zero (or insufficient sample).")
    if confirm_summary["roi_pct"] is not None and immediate_summary["roi_pct"] is not None:
        if confirm_summary["roi_pct"] > immediate_summary["roi_pct"]:
            verdict.append(
                f"CONFIRMATION ROI > IMMEDIATE on this test ({confirm_summary['roi_pct']:.2f}% vs {immediate_summary['roi_pct']:.2f}%), but check CIs and sample."
            )
        else:
            verdict.append(
                f"CONFIRMATION DID NOT IMPROVE ROI vs IMMEDIATE on this test ({confirm_summary['roi_pct']:.2f}% vs {immediate_summary['roi_pct']:.2f}%)."
            )
    verdict.append("NOT PRODUCTION-READY. No production integration, no automatic promotion.")

    out = {
        "generated_by": "blm_v4/opportunity_research_v2/lifecycle_validation.py",
        "universe": {
            "dataset": TEST_SCORED,
            "games_total": int(ts["gid"].nunique()),
            "obs_total": int(len(ts)),
            "split": "locked test (chronological last 20% of V2 pre-drop dataset)",
            "cutoff": CUTOFF,
            "candidate_rule": {
                "min_progress": CAND_MIN_PROGRESS,
                "max_progress": CAND_MAX_PROGRESS,
                "min_p_drop3": CAND_MIN_PDROP,
                "line_vs_fair": "line >= fair",
                "first_qualifying_observation_per_game": True,
                "one_candidate_per_game": True,
            },
            "confirm_rule_config": CONFIRM_CFG,
            "outcome_label": "final_total = clean_games.final_total else max(total_points) for ended BETUAL_NBA games; 19/19 reference matched",
            "odds": "historical under_price at simulated entry observation",
        },
        "lifecycle_state_counts": dict(final_states),
        "candidate_count": n_cand,
        "confirmation_rate": confirm_rate,
        "entry_rate": confirm_rate,
        "rejection_rate": reject_rate,
        "expiry_rate": expiry_rate,
        "strategies": {
            "immediate_entry": immediate_summary,
            "candidate_then_confirm": confirm_summary,
            "no_entry": no_entry,
        },
        "waiting_and_warning": warning,
        "price_effect": price_effect,
        "verdict": verdict,
        "notes": [
            "One candidate per game; repeated checkpoints from one game are not independent bets.",
            "Bootstrap CIs resample game-clustered entries with replacement (2000 draws, seed 42).",
            "Confirmation thresholds were selected on the val split only (val candidate-row pass share 13.9%); not tuned on the locked test.",
            "Betual final totals remain the trusted label; the 88k V2 dataset uses derived max(total_points), validated 19/19 on reference games.",
            "Research only. No production, collector, executor or betting-machine changes.",
            "Input distribution shifted from val to test (candidate-row line-fair median 22.0 on val vs 2.5 on test; median EV +0.42 on val vs -0.21 on test), so the val-selected confirmation config confirmed only 26 of 5,562 test candidates.",
        ],
    }
    with open(OUT_JSON, "w") as f:
        json.dump(out, f, indent=2, default=str)

    # markdown
    a = []
    w = a.append
    w("# Opportunity Lifecycle Manager V2 and Validation (research only)")
    w("")
    w("Research only. No production integration. No collector, executor or betting-machine changes.")
    w("")
    w("## 1. Audit of V1 lifecycle manager")
    w("- V1 module `blm_v4/opportunity_lifecycle/` had 6 states, legal-transition map, JSONL audit log, duplicate active-candidate guard, and 4 tests in `/tmp/test_lifecycle.py` (outside the repo).")
    w("- V1 did not record full candidate fields required by the directive (detection timestamp, line, odds, progress, prediction, signals, model version, reason).")
    w("- V1 conflated confirmation with entry: ENTERED was set directly after CONFIRMED without a submission attempt, bookmaker acceptance or settlement record.")
    w("- V1 had no explicit pre-submission revalidation, no expiry sweep, and no deterministic clock for replay.")
    w("- V1 confirmation rules were heuristic; the pace-gap sign comment was ambiguous and could reject UNDER-supportive pace.")
    w("- V1 simulation output (1,099 candidates, 577 confirmed, 505 rejected, 17 expired) is a heuristic research simulation, not a validated strategy.")
    w("")
    w("## 2. V2 changes")
    w("- Candidate stores game ID, detection timestamp, market line, odds, progress, prediction, supporting signals, model version and creation reason.")
    w("- Confirmation requires ALL mandatory multi-signal rules (no single signal confirms): progress window, data freshness, predictive evidence, market price edge, expected value, reasonable odds, scoring pace supporting UNDER, no sharp line up-spike, volatility limit, prediction uncertainty limit.")
    w("- Revalidation immediately before submission; failure rejects the candidate.")
    w("- Submission attempts are recorded separately; ENTERED only on bookmaker acceptance.")
    w("- Settlement is recorded on ENTERED opportunities without changing lifecycle state.")
    w("- Expiry sweep (`expire_due`) for passed entry windows; duplicate entry guard covers active and ENTERED candidates.")
    w("- Deterministic clock injection for historical replay; every transition has timestamp, reason, previous state, new state and evidence.")
    w("- Automated tests: `tests/test_opportunity_lifecycle_v2.py` (13 tests, all passed).")
    w("")
    w("## 3. Replay validation on locked test games")
    w(f"- Universe: {out['universe']['games_total']} test games, {out['universe']['obs_total']} observations.")
    w(f"- One candidate per game (first qualifying observation): progress {CAND_MIN_PROGRESS:.0f}-{CAND_MAX_PROGRESS:.0f}, p_drop3 >= {CAND_MIN_PDROP}, line >= fair.")
    w(f"- Candidates: {n_cand}; ENTERED/CONFIRMED: {final_states.get('ENTERED',0)}; REJECTED: {final_states.get('REJECTED',0)}; EXPIRED: {final_states.get('EXPIRED',0)}; CANCELLED: {final_states.get('CANCELLED',0)}.")
    w(f"- Confirmation rate: {confirm_rate:.4f}; rejection rate: {reject_rate:.4f}; expiry rate: {expiry_rate:.4f}." if n_cand else "- No candidates.")
    w("- Val-selected confirmation thresholds: p_drop>=0.60, line-fair>=1.0, ev>-0.10, pace_gap>-1.0, market_age<=15s, line_vol_5<=2.0, line_delta_1<=2.0, uncertainty<=0.40, odds 1.30-3.00, progress 70-92. Val candidate-row pass share 13.9%.")
    w("")
    w("| Strategy | Bets (games) | Wins | Losses | Pushes | Win rate | ROI % | ROI 95% CI | Net units | Max DD units | Avg EV |")
    w("|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|")
    for name, s in [("Immediate entry", immediate_summary), ("Candidate then confirm", confirm_summary)]:
        ci = s["roi_ci95"]
        ci_s = f"[{ci[0]*100:.2f}, {ci[1]*100:.2f}]" if ci[0] is not None else "n/a"
        w(
            f"| {name} | {s['bets']} ({s['games']}) | {s['wins']} | {s['losses']} | {s['pushes']} | "
            f"{(f'{s['win_rate']:.3f}' if s['win_rate'] is not None else 'n/a')} | "
            f"{(f'{s['roi_pct']:.2f}' if s['roi_pct'] is not None else 'n/a')} | {ci_s} | {s['net_profit_units']:.2f} | {s['max_drawdown_units']:.2f} | "
            f"{(f'{s['avg_ev']:.4f}' if s['avg_ev'] is not None else 'n/a')} |"
        )
    w("| No entry | 0 | 0 | 0 | 0 | n/a | 0.00 | n/a | 0.00 | 0.00 | n/a |")
    w("")
    w("### Waiting time and warning")
    w(f"- Average waiting time candidate->entry: {warning['mean_waiting_min']:.2f} min (median {warning['median_waiting_min']:.2f})." if warning["mean_waiting_min"] is not None else "- No confirmed entries.")
    w(f"- Confirmed entries with a future >=3 point line drop: {warning['confirmed_entries_with_future_drop3']}; median warning time candidate->drop: {warning['median_warning_min_candidate_to_drop3']:.2f} min." if warning['median_warning_min_candidate_to_drop3'] is not None else "- No confirmed entries with future drop.")
    w(f"- Price effect at confirmation vs candidate line: mean change {price_effect['mean_confirm_minus_candidate_line']:.2f}, lower {price_effect['pct_confirm_line_lower']:.3f}, higher {price_effect['pct_confirm_line_higher']:.3f}." if price_effect['mean_confirm_minus_candidate_line'] is not None else "- No confirmed entries for price effect.")
    w("")
    w("## 4. Verdict")
    for v in verdict:
        w(f"- {v}")
    w("")
    w("## 5. Limits")
    for n in out["notes"]:
        w(f"- {n}")
    with open(OUT_MD, "w") as f:
        f.write("\n".join(a) + "\n")
    print(json.dumps({"candidates": n_cand, "states": dict(final_states), "immediate": immediate_summary, "confirm": confirm_summary, "warning": warning}, indent=2, default=str))


if __name__ == "__main__":
    main()
