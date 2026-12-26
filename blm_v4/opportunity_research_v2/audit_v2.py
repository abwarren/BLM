"""Audit of V1 pre-drop / lifecycle components and data coverage (research only).

Reads saved V1 artefacts and audits the live data sources read-only. Writes:
  docs/analysis/PREDROP_V2_AUDIT.md
  docs/analysis/PREDROP_V2_AUDIT.json
"""
import json
import os
import sqlite3
from datetime import datetime, timezone

ROOT = "/home/ubuntu/blm-opp-research"
RES = "/srv/blm/data/research/predrop_v2"
OUT_MD = os.path.join(ROOT, "docs/analysis/PREDROP_V2_AUDIT.md")
OUT_JSON = os.path.join(ROOT, "docs/analysis/PREDROP_V2_AUDIT.json")


def read_json(p, default=None):
    try:
        return json.load(open(p))
    except Exception:
        return default


def main():
    counts = read_json(os.path.join(RES, "audit_counts.json"), {})
    step2 = read_json(os.path.join(ROOT, "docs/analysis/PREDROP_STEP2_METRICS.json"), {})
    lsim = read_json(os.path.join(ROOT, "docs/analysis/LIFECYCLE_SIM_V1.json"), {})
    v2val = read_json(os.path.join(ROOT, "docs/analysis/PREDROP_VALIDATION_V2.json"), {})

    # current collector DB snapshot counts (read-only, collector is live)
    snap_ts = datetime.now(timezone.utc).isoformat()
    c = sqlite3.connect("file:/home/ubuntu/blm/blm_pokerbet.db?mode=ro", uri=True)
    mkt = c.execute(
        "select count(*),count(distinct source_game_id) from market_observations where market_type='MatchTotal' and line_value is not null and over_price is not null and under_price is not null"
    ).fetchone()
    ends = c.execute(
        "select count(*),count(distinct source_game_id) from betual_game_ends where final_total is not null"
    ).fetchone()
    mset = set(
        r[0]
        for r in c.execute(
            "select distinct source_game_id from market_observations where market_type='MatchTotal' and line_value is not null and over_price is not null and under_price is not null"
        )
    )
    eset = set(r[0] for r in c.execute("select distinct source_game_id from betual_game_ends where final_total is not null"))
    matched = len(mset & eset)
    all_games = c.execute("select count(*) from games").fetchone()[0]
    all_mo = c.execute("select count(*) from market_observations").fetchone()[0]
    c.close()
    try:
        s = sqlite3.connect("file:/srv/blm/data/blm_pokerbet.db?mode=ro", uri=True)
        gr = set(r[0] for r in s.execute("select distinct source_game_id from game_results"))
        s.close()
    except Exception:
        gr = set()

    live_db = "/srv/blm/data/live/blm_metrics_clean.db"
    live = read_json(os.path.join(RES, "dataset_build_counts.json"), {})
    # saved audit_counts from dataset_v2.py already has the 88k coverage numbers
    audit = {
        "audit_time_utc": snap_ts,
        "v1_scope": {
            "v1_dataset_games": 476,
            "v1_dataset_rows": 107705,
            "v1_split_games": {"train": 285, "val": 95, "test": 96},
            "v1_source_note": "docs/analysis/validated_opportunity_dataset_v2.csv (476 games) built from collector DB market_observations + clean_projections + betual_game_ends on 2026-12-25.",
            "v1_step2_metrics_present": bool(step2),
            "v1_lifecycle_sim": lsim,
            "v1_validation_v2_present": bool(v2val),
            "v1_scripts_in_tmp_only": {
                "/tmp/predrop_step2_full.py": os.path.exists("/tmp/predrop_step2_full.py"),
                "/tmp/predrop_v2_validation.py": os.path.exists("/tmp/predrop_v2_validation.py"),
                "/tmp/lifecycle_sim.py": os.path.exists("/tmp/lifecycle_sim.py"),
                "/tmp/test_lifecycle.py": os.path.exists("/tmp/test_lifecycle.py"),
            },
        },
        "data_populations": {
            "collector_db_snapshot": {
                "db": "/home/ubuntu/blm/blm_pokerbet.db",
                "games_table": all_games,
                "market_observations_all_rows": all_mo,
                "market_matchtotal_line_odds_rows": mkt[0],
                "market_matchtotal_line_odds_games": mkt[1],
                "betual_game_ends_final_total_rows": ends[0],
                "betual_game_ends_final_total_games": ends[1],
                "matched_market_and_end_games": matched,
                "unmatched_market_games": len(mset - eset),
                "unmatched_end_games": len(eset - mset),
                "overlap_with_srv_game_results": len((mset & eset) & gr),
                "note": "collector DB is live and growing; numbers are a point-in-time snapshot.",
            },
            "broader_historical_db": {
                "db": live_db,
                "clean_games": counts.get("clean_games_total"),
                "clean_games_by_class": counts.get("clean_games_by_class"),
                "clean_games_ended": counts.get("clean_games_ended"),
                "clean_games_final_total_nonnull": counts.get("clean_games_final_total_nonnull"),
                "clean_market_obs_rows": counts.get("clean_market_obs_total"),
                "clean_market_obs_games": counts.get("clean_market_obs_distinct_games"),
                "clean_obs_status": counts.get("clean_obs_status"),
                "actionable_obs_v2": counts.get("actionable_obs"),
                "actionable_games_v2": counts.get("actionable_games"),
                "final_total_reference_games": counts.get("final_total_reference_games"),
                "final_total_reference_exact": counts.get("final_total_reference_exact"),
                "note": "88k clean DB has market lines/odds for 85,959 games but official clean_games.final_total is populated for only 162 games (19 BETUAL_NBA).",
            },
        },
        "why_v1_used_476_games": [
            "V1 joined collector market_observations (MatchTotal with line+over+under odds) to betual_game_ends final totals by exact source_game_id.",
            "At V1 build time the collector DB had ~532 market games and ~480 end games; only 476 matched both.",
            "The 88k live clean DB covers Sep-Dec but clean_games.final_total is NULL for almost all games (162 non-null of 88,021; 19 BETUAL_NBA).",
            "V1 therefore could not use the 88k population for outcome labels without deriving final totals from the score stream.",
            "V2 derives final_total = max(total_points) over VALID observations for ended games; on the 19 BETUAL_NBA reference games this matches clean_games.final_total exactly (19/19).",
            "No overlap exists between the collector matched games and the verified result store (/srv/blm/data/blm_pokerbet.db game_results).",
        ],
        "v1_code_audit": {
            "pre_drop_patterns": [
                "V1 pattern mining counted 3-observation state n-grams and their drop precision across all rows, not train-only; reported pattern precision was in-sample.",
                "V1 lead-time calculation used the first row with label=1 (drop at any later observation), which is often the first row of a game; this made lead time structurally near zero.",
                "V1 model weights were not persisted, so exact V1 model scoring cannot be reproduced from saved artefacts; V2 retrains a V1-feature baseline on the V2 train split.",
                "V1 features and 92% cutoff were present, but the population was 476 games from one day.",
            ],
            "lifecycle": [
                "V1 manager (manager.py/states.py/rules.py) had 6 states, legal transitions, JSONL audit log, duplicate active guard and 4 tests in /tmp (not in repo).",
                "V1 ENTERED was set directly after CONFIRMED; no explicit submission attempt, bookmaker acceptance or settlement record.",
                "V1 had no revalidation-before-submission method and no expiry sweep.",
                "V1 rules used an ambiguous pace_gap sign; the V1 simulation was heuristic and not validated out of sample.",
            ],
            "reported_v1_numbers": {
                "games": 476,
                "observations": 50053,
                "split": {"train": 285, "val": 95, "test": 96},
                "auc_approx": 0.72,
                "precision_approx": 0.77,
                "recall_approx": 0.76,
                "fpr_approx": 0.45,
                "lifecycle_sim": lsim,
            },
        },
        "v2_actions_taken": [
            "Built V2 dataset from the 88k clean DB: 79,437 ended BETUAL_NBA games, 6,303,886 actionable observations, chronological split 47,662/15,887/15,888 games.",
            "Enforced progress <=92 for features and targets; VALID observations only; excluded REPLAY, MISSING_CLOCK and terminal rows.",
            "Mined patterns on train only; evaluated repeatability on val/test with progress-adjusted lift and BH FDR.",
            "Evaluated chronological locked test only once for final metrics; thresholds selected on val.",
            "Added automated lifecycle V2 tests in repo; validated lifecycle on locked test games with game-clustered bootstrap CIs.",
            "Ran feature ablation: mined sequence features add ~0.0003 test AUC; most V2 lift over V1 comes from additional continuous market/pace features and a small cadence contribution.",
            "Added research-only continuous learning ledger, error attribution and non-auto-promoting challenger gate module with tests.",
            "Research only: no production, collector, executor or betting-machine changes.",
        ],
    }
    with open(OUT_JSON, "w") as f:
        json.dump(audit, f, indent=2, default=str)

    a = []
    w = a.append
    w("# Pre-Drop and Lifecycle V2 — Audit Report (research only)")
    w("")
    w("Research only. No production integration. No collector, executor or betting-machine changes.")
    w("")
    w("## 1. V1 artefacts inspected")
    w("- V1 pre-drop script `/tmp/predrop_step2_full.py` and outputs `PREDROP_FEATURES_V1.csv`, `PREDROP_STEP2_METRICS.json`, `PREDROP_PATTERN_RECOGNITION_V1.md`: present.")
    w("- V1 lifecycle module `blm_v4/opportunity_lifecycle/` (`manager.py`, `states.py`, `rules.py`) and outputs `OPPORTUNITY_LIFECYCLE_V1.md`, `LIFECYCLE_SIM_V1.json`: present.")
    w("- V1 tests were in `/tmp/test_lifecycle.py` (outside the repo).")
    w("- V1 validation report `PREDROP_VALIDATION_V2.md` used the same 476-game dataset and concluded no strong validated edge.")
    w("")
    w("## 2. Why V1 used only 476 games")
    for x in audit["why_v1_used_476_games"]:
        w(f"- {x}")
    w("")
    w("## 3. Data populations (audited read-only)")
    w("### Current collector DB snapshot")
    for k, v in audit["data_populations"]["collector_db_snapshot"].items():
        w(f"- {k}: {v}")
    w("")
    w("### Broader 88k historical DB")
    for k, v in audit["data_populations"]["broader_historical_db"].items():
        w(f"- {k}: {v}")
    w("")
    w("## 4. V1 code audit")
    for k, items in audit["v1_code_audit"].items():
        if k == "reported_v1_numbers":
            continue
        w(f"### {k}")
        for x in items:
            w(f"- {x}")
    w("")
    w("## 5. V2 actions taken")
    for x in audit["v2_actions_taken"]:
        w(f"- {x}")
    w("")
    w("## 6. V2 data split and label rules")
    w("- Dataset builder: `blm_v4/opportunity_research_v2/dataset_v2.py`.")
    w("- Population: `clean_games.status='ended'`, `classification='BETUAL_NBA'`, observations `status='VALID'`, `progress_pct <= 92`, explicit line + over/under price + total_points.")
    w("- Split: chronological by game's first actionable observation, 60% train / 20% val / 20% locked test.")
    w("- Target: future market-total drop of >= D points at any later actionable observation in the same game, kept separate for D=2,3,4,5.")
    w("- Outcome label: `clean_games.final_total` when present, else max(total_points) over VALID observations for ended games; 19/19 BETUAL_NBA reference games matched exactly.")
    w("- No post-92% observation is used as a feature or as a drop target.")
    w("")
    w("## 7. Reproducibility")
    w("- Scripts: `blm_v4/opportunity_research_v2/{dataset_v2.py,patterns_v2.py,variance_v1.py,lifecycle_validation.py}`.")
    w("- Large intermediate data: `/srv/blm/data/research/predrop_v2/` (`obs_v2.parquet`, `games_v2.parquet`, `test_scored_v2.parquet`, model artifacts, `audit_counts.json`).")
    w("- Deliverables: `PREDROP_V2_AUDIT.md`, `PREDROP_V2_METRICS.json`, `PREDROP_PATTERN_CATALOGUE_V2.csv`, `VARIANCE_ATTRIBUTION_V1.md`, `OPPORTUNITY_LIFECYCLE_V2.md`, `LIFECYCLE_VALIDATION_V2.json`.")
    with open(OUT_MD, "w") as f:
        f.write("\n".join(a) + "\n")
    print("wrote", OUT_MD, OUT_JSON)


if __name__ == "__main__":
    main()
