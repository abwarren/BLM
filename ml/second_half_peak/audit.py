from __future__ import annotations
import json, sqlite3, time
from pathlib import Path

DB = "/srv/blm/data/live/blm_metrics_clean.db"
OUT = Path("/home/ubuntu/blm/ml/second_half_peak/runs/audit.json")

def main():
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    res = {"db": DB, "started": time.time()}
    t0 = time.time()
    res["clean_games"] = con.execute("select count(*) from clean_games").fetchone()[0]
    res["clean_observations"] = con.execute("select count(*) from clean_observations").fetchone()[0]
    res["clean_snapshots"] = con.execute("select count(*) from clean_snapshots").fetchone()[0]
    res["count_seconds"] = round(time.time()-t0, 1)
    t0 = time.time()
    res["status_counts"] = dict(con.execute("select status, count(*) from clean_observations group by status").fetchall())
    res["terminal_counts"] = dict(con.execute("select terminal, count(*) from clean_observations group by terminal").fetchall())
    res["obs_with_snapshot_id"] = con.execute("select count(*) from clean_observations where snapshot_id is not null").fetchone()[0]
    res["obs_with_null_progress"] = con.execute("select count(*) from clean_observations where progress_pct is null").fetchone()[0]
    res["obs_with_null_elapsed"] = con.execute("select count(*) from clean_observations where elapsed_game_minutes is null").fetchone()[0]
    res["obs_seconds"] = round(time.time()-t0, 1)
    t0 = time.time()
    res["period_label_counts"] = dict(con.execute("select period_label, count(*) from clean_snapshots group by period_label").fetchall())
    res["snap_clock_nonnull"] = con.execute("select count(*) from clean_snapshots where clock is not null").fetchone()[0]
    res["snap_quarter_nonnull"] = con.execute("select count(*) from clean_snapshots where quarter is not null").fetchone()[0]
    res["snap_seconds"] = round(time.time()-t0, 1)
    t0 = time.time()
    res["game_classifications"] = dict(con.execute("select classification, count(*) from clean_games group by classification").fetchall())
    res["games_by_final_status"] = dict(con.execute("select final_result_status, count(*) from clean_games group by final_result_status").fetchall())
    res["games_seconds"] = round(time.time()-t0, 1)
    # Sample halftime coverage on first 3000 games by first_seen_at
    t0 = time.time()
    gids = [r[0] for r in con.execute("select source_game_id from clean_games order by first_seen_at limit 3000")]
    q = """select o.source_game_id, o.status, o.terminal, o.progress_pct, o.elapsed_game_minutes,
                  o.total_game_minutes, o.total_points, s.period_label, s.clock
           from clean_observations o left join clean_snapshots s on s.id=o.snapshot_id
           where o.source_game_id=? and o.captured_at is not null
           order by o.captured_at, o.id"""
    q1 = q2 = half_label = q3 = q4 = ot = 0
    no_period=0
    for gid in gids:
        rows = con.execute(q, (gid,)).fetchall()
        labels = set()
        for r in rows:
            if r[1] != 'VALID' or r[2] == 1 or r[3] is None:
                continue
            lab = (r[7] or '').strip().lower()
            if lab: labels.add(lab)
            else: no_period += 1
        if any('1st' in l for l in labels): q1 += 1
        if any('2nd' in l for l in labels): q2 += 1
        if any('half' in l for l in labels): half_label += 1
        if any('3rd' in l for l in labels): q3 += 1
        if any('4th' in l for l in labels): q4 += 1
        if any('ot' in l or 'overtime' in l for l in labels): ot += 1
    res["sample_games"] = len(gids)
    res["sample_has_q1"] = q1
    res["sample_has_q2"] = q2
    res["sample_has_halftime_label"] = half_label
    res["sample_has_q3"] = q3
    res["sample_has_q4"] = q4
    res["sample_has_ot"] = ot
    res["sample_valid_rows_without_period"] = no_period
    res["sample_seconds"] = round(time.time()-t0, 1)
    res["finished"] = time.time()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, indent=2, default=str))
    print(json.dumps(res, indent=2, default=str))

if __name__ == "__main__":
    main()
