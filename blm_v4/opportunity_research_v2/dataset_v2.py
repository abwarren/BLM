"""Build the V2 pre-drop research dataset (research only, read-only SQLite).

Source: /srv/blm/data/live/blm_metrics_clean.db (88k historical clean DB).
Population: ended BETUAL_NBA games, VALID observations, progress <= 92,
with MatchTotal line + over/under price + total_points.

Outcome label: clean_games.final_total when present; otherwise max(total_points)
over VALID observations for ended games (documented approximation, checked
against the games that do carry final_total).

Outputs (large, on /srv/blm/data/research/predrop_v2):
  obs_v2.parquet       observation-level time-causal features + drop targets
  games_v2.parquet     game-level metadata + split + outcome
  audit_counts.json    population / coverage counts
"""
import json
import os
import sqlite3
import time

import numpy as np
import pandas as pd

LIVE_DB = "/srv/blm/data/live/blm_metrics_clean.db"
OUT_DIR = "/srv/blm/data/research/predrop_v2"
os.makedirs(OUT_DIR, exist_ok=True)
CUTOFF = 92.0


def main():
    t0 = time.time()
    c = sqlite3.connect("file:" + LIVE_DB + "?mode=ro", uri=True)
    c.execute("pragma cache_size=-200000")

    counts = {}
    counts["clean_games_total"] = c.execute("select count(*) from clean_games").fetchone()[0]
    counts["clean_games_by_class"] = dict(
        c.execute("select classification,count(*) from clean_games group by classification").fetchall()
    )
    counts["clean_games_ended"] = c.execute("select count(*) from clean_games where status='ended'").fetchone()[0]
    counts["clean_games_final_total_nonnull"] = c.execute(
        "select count(*) from clean_games where final_total is not null"
    ).fetchone()[0]
    counts["clean_market_obs_total"] = c.execute("select count(*) from clean_market_observations").fetchone()[0]
    counts["clean_market_obs_distinct_games"] = c.execute(
        "select count(distinct source_game_id) from clean_market_observations"
    ).fetchone()[0]
    counts["clean_obs_status"] = dict(
        c.execute("select status,count(*) from clean_observations group by status").fetchall()
    )

    meta = pd.read_sql_query(
        """SELECT source_game_id AS gid, home_team, away_team, first_seen_at, last_seen_at,
                  final_total AS final_total_games
           FROM clean_games
           WHERE status='ended' AND classification='BETUAL_NBA'""",
        c,
    )
    fin = pd.read_sql_query(
        """SELECT source_game_id AS gid, MAX(total_points) AS final_total_derived,
                  MAX(progress_pct) AS max_progress, MIN(captured_at) AS first_ts_all,
                  MAX(captured_at) AS last_ts_all
           FROM clean_observations
           WHERE status='VALID'
           GROUP BY source_game_id""",
        c,
    )
    print("meta", len(meta), "fin", len(fin), "t", round(time.time() - t0, 1), flush=True)

    obs = pd.read_sql_query(
        """SELECT o.id AS obs_id, o.source_game_id AS gid, o.captured_at, o.progress_pct,
                  o.total_points, o.live_total_line AS line, o.over_price, o.under_price,
                  o.projected_final_total AS proj, o.fair_total AS fair,
                  o.market_fair_difference AS mfd, o.pace_difference,
                  o.actual_pts_per_min AS actual_pace, o.required_pts_per_min AS required_pace,
                  o.market_captured_at, o.market_source
           FROM clean_observations o
           JOIN clean_games g ON o.source_game_id = g.source_game_id
           WHERE g.status='ended' AND g.classification='BETUAL_NBA'
             AND o.status='VALID'
             AND o.progress_pct IS NOT NULL AND o.progress_pct <= ?
             AND o.live_total_line IS NOT NULL
             AND o.over_price IS NOT NULL AND o.under_price IS NOT NULL
             AND o.total_points IS NOT NULL
           ORDER BY o.source_game_id, o.captured_at, o.id""",
        c,
        params=(CUTOFF,),
    )
    c.close()
    print("obs loaded", len(obs), "t", round(time.time() - t0, 1), flush=True)

    counts["actionable_obs"] = int(len(obs))
    counts["actionable_games"] = int(obs["gid"].nunique())

    meta = meta.merge(fin, on="gid", how="inner")
    # final total: official when present, else derived score-stream max
    meta["final_total"] = meta["final_total_games"].where(
        meta["final_total_games"].notna(), meta["final_total_derived"]
    )
    meta["final_total_source"] = np.where(
        meta["final_total_games"].notna(), "clean_games.final_total", "derived_max_total_points"
    )

    # validation of derived label against games that have official final_total
    val = meta[meta["final_total_games"].notna()].copy()
    val["diff"] = (pd.to_numeric(val["final_total_derived"]) - pd.to_numeric(val["final_total_games"])).abs()
    counts["final_total_reference_games"] = int(len(val))
    counts["final_total_reference_exact"] = int((val["diff"] == 0).sum()) if len(val) else 0
    counts["final_total_reference_within_2"] = int((val["diff"] <= 2).sum()) if len(val) else 0
    counts["final_total_reference_mismatch_examples"] = (
        val.loc[val["diff"] > 0, ["gid", "final_total_games", "final_total_derived"]].head(10).to_dict("records")
    )

    # keep only games with actionable observations
    gids = set(obs["gid"].unique())
    meta = meta[meta["gid"].isin(gids)].reset_index(drop=True)
    meta = meta.sort_values("first_ts_all").reset_index(drop=True)

    # chronological game-level split 60/20/20 by first actionable observation
    first_action = obs.groupby("gid", sort=False)["captured_at"].min()
    meta["first_action_ts"] = meta["gid"].map(first_action)
    meta = meta.sort_values("first_action_ts").reset_index(drop=True)
    n = len(meta)
    n_train = int(n * 0.6)
    n_val = int(n * 0.2)
    split = np.array(["test"] * n, dtype=object)
    split[:n_train] = "train"
    split[n_train : n_train + n_val] = "val"
    meta["split"] = split
    counts["splits_games"] = meta["split"].value_counts().to_dict()
    counts["splits_date_range"] = {
        s: [str(meta.loc[meta.split == s, "first_action_ts"].min()), str(meta.loc[meta.split == s, "first_action_ts"].max())]
        for s in ["train", "val", "test"]
    }

    obs = obs.merge(
        meta[["gid", "split", "final_total", "max_progress", "final_total_source"]],
        on="gid",
        how="left",
    )
    obs["captured_at"] = pd.to_datetime(obs["captured_at"], utc=True)
    obs["market_captured_at"] = pd.to_datetime(obs["market_captured_at"], utc=True)
    obs = obs.sort_values(["gid", "captured_at", "obs_id"]).reset_index(drop=True)

    gid = obs["gid"]
    gb = obs.groupby("gid", sort=False)
    line = obs["line"].astype("float64")
    pts = obs["total_points"].astype("float64")

    obs["line_delta_1"] = line - gb["line"].shift(1)
    obs["line_delta_3"] = line - gb["line"].shift(3)
    obs["line_delta_5"] = line - gb["line"].shift(5)
    obs["pts_delta_1"] = pts - gb["total_points"].shift(1)
    obs["pts_delta_3"] = pts - gb["total_points"].shift(3)

    # rolling volatility (order inside group is contiguous and matches df order)
    obs["line_vol_5"] = gb["line"].rolling(5, min_periods=3).std().to_numpy()
    obs["pts_vol_5"] = gb["total_points"].rolling(5, min_periods=3).std().to_numpy()

    dl = obs["line_delta_1"]
    down = (dl < 0).astype("int8")
    up = (dl > 0).astype("int8")
    csd = down.groupby(gid, sort=False).cumsum()
    csu = up.groupby(gid, sort=False).cumsum()
    obs["downs_5"] = (csd - csd.groupby(gid, sort=False).shift(5).fillna(0)).astype("int16")
    obs["ups_5"] = (csu - csu.groupby(gid, sort=False).shift(5).fillna(0)).astype("int16")
    obs["last_down"] = (dl < 0).astype("int8")

    obs["run_max"] = gb["line"].cummax()
    obs["drawdown_from_max"] = line - obs["run_max"]
    obs["line_change_from_first"] = line - gb["line"].transform("first")
    obs["line_first"] = gb["line"].transform("first")

    obs["mins_since_start"] = (obs["captured_at"] - gb["captured_at"].transform("first")).dt.total_seconds() / 60.0
    obs["secs_since_prev"] = (obs["captured_at"] - gb["captured_at"].shift(1)).dt.total_seconds()
    obs["market_age_sec"] = (obs["captured_at"] - obs["market_captured_at"]).dt.total_seconds()

    obs["line_accel_1"] = dl - dl.groupby(gid, sort=False).shift(1)
    mins_prev = obs["secs_since_prev"] / 60.0
    obs["line_rate_1"] = np.where(mins_prev > 0, dl / mins_prev, np.nan)

    obs["over_delta_1"] = obs["over_price"] - gb["over_price"].shift(1)
    obs["under_delta_1"] = obs["under_price"] - gb["under_price"].shift(1)
    obs["proj_minus_line"] = obs["proj"] - line
    obs["fair_minus_line"] = obs["fair"] - line
    obs["pts_per_prog"] = pts / obs["progress_pct"]
    obs["quarter_idx"] = np.clip((obs["progress_pct"] // 25).astype("int8"), 0, 3)
    obs["n_prior_obs"] = gb.cumcount().astype("int32")
    obs["req_to_actual"] = obs["required_pace"] / obs["actual_pace"].replace(0, np.nan)

    # future minimum line within the actionable window (later observations only)
    rev = obs.iloc[::-1].groupby("gid", sort=False)["line"].cummin().reindex(obs.index)
    future_min = rev.groupby(gid, sort=False).shift(-1)
    obs["future_min_line"] = future_min
    obs["max_drop_rest"] = line - future_min
    for D in (2, 3, 4, 5):
        obs[f"drop_ge_{D}"] = (future_min <= line - D).fillna(False).astype("int8")
    obs["has_future_obs"] = future_min.notna().astype("int8")

    # progress bucket
    obs["bucket"] = pd.cut(
        obs["progress_pct"], bins=[0, 25, 50, 75, 92], labels=["0-25", "25-50", "50-75", "75-92"], include_lowest=True
    ).astype(str)

    # persist
    drop_cols = ["market_captured_at", "market_source"]
    obs_out = obs.drop(columns=[c for c in drop_cols if c in obs.columns])
    obs_out.to_parquet(os.path.join(OUT_DIR, "obs_v2.parquet"), index=False)
    meta.to_parquet(os.path.join(OUT_DIR, "games_v2.parquet"), index=False)
    with open(os.path.join(OUT_DIR, "audit_counts.json"), "w") as f:
        json.dump(counts, f, indent=2, default=str)
    print("saved", OUT_DIR, "t", round(time.time() - t0, 1), flush=True)
    print(json.dumps(counts, indent=2, default=str)[:3000])


if __name__ == "__main__":
    main()
