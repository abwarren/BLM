#!/usr/bin/env python3
"""Phase 1/5: select 100 positive + 100 negative training games and 1000 test games.

Read-only against blm_metrics_clean.db. Produces:
  data/peak_70_80_v1/game_index.csv   (one row per game, with peak + eligibility)
  data/peak_70_80_v1/training/positive_manifest.csv
  data/peak_70_80_v1/training/negative_manifest.csv
  data/peak_70_80_v1/test/test_manifest.csv
  data/peak_70_80_v1/split_info.json
"""
from __future__ import annotations

import argparse, csv, json, random, sqlite3, time
from pathlib import Path

DB = "/home/ubuntu/BLM/blm_metrics_clean.db"
OUT = Path("/home/ubuntu/BLM/data/peak_70_80_v1")
MIN_VALID = 3

def open_ro(path):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.execute("PRAGMA query_only=1")
    con.row_factory = sqlite3.Row
    return con

def game_peak(rows):
    valid = [r for r in rows if not r["terminal"] and r["live_total_line"] is not None]
    valid.sort(key=lambda r: (r["captured_at"] or "", r["id"]))
    peak_val = peak_pct = None
    for r in valid:
        v = float(r["live_total_line"])
        if peak_val is None or v > peak_val + 1e-9:
            peak_val = v
            peak_pct = r["progress_pct"]
    return peak_val, peak_pct, len(valid), len(rows)

def has_first_half_proj(rows):
    for r in rows:
        if (not r["terminal"]) and r["live_total_line"] is not None \
           and r["progress_pct"] is not None and float(r["progress_pct"]) <= 50.0:
            return True
    return False

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DB)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--n-pos", type=int, default=100)
    ap.add_argument("--n-neg", type=int, default=100)
    ap.add_argument("--n-test", type=int, default=1000)
    ap.add_argument("--n-val", type=int, default=100)
    args = ap.parse_args()

    con = open_ro(args.db)
    meta = {}
    for r in con.execute("SELECT source_game_id, classification, first_seen_at, final_total FROM clean_games"):
        meta[r["source_game_id"]] = {
            "classification": r["classification"],
            "first_seen_at": r["first_seen_at"],
            "final_total": r["final_total"],
        }

    # Build game index
    records = []
    t0 = time.time()
    for i, gid in enumerate(meta):
        m = meta[gid]
        rows = con.execute(
            "SELECT id, progress_pct, live_total_line, terminal, captured_at "
            "FROM clean_projections WHERE source_game_id=? ORDER BY captured_at, id",
            (gid,)).fetchall()
        rows = [dict(r) for r in rows]
        peak_val, peak_pct, n_valid, n_rows = game_peak(rows)
        adequate = (n_valid >= MIN_VALID) and (peak_pct is not None)
        peak_band = None
        if peak_pct is not None:
            peak_band = int(float(peak_pct) // 10)
            peak_band = max(0, min(9, peak_band))
        is_pos = adequate and (peak_band == 7)  # 70-80%
        is_neg = adequate and (peak_band is not None) and (peak_band != 7)
        hf_proj = has_first_half_proj(rows)
        records.append({
            "game_id": gid,
            "classification": m["classification"],
            "first_seen_at": m["first_seen_at"],
            "final_total": m["final_total"],
            "n_rows": n_rows,
            "n_valid": n_valid,
            "adequate": adequate,
            "peak_val": peak_val,
            "peak_pct": peak_pct,
            "peak_band": peak_band,
            "is_positive": is_pos,
            "is_negative": is_neg,
            "has_half_proj": hf_proj,
            # has_half_obs removed for speed; eligibility only requires projections data
            "eligible_test": adequate and hf_proj,
        })
        if (i + 1) % 5000 == 0:
            print(f"  indexed {i+1}/{len(meta)} in {time.time()-t0:.1f}s", flush=True)

    # Write game_index.csv
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "training").mkdir(parents=True, exist_ok=True)
    (OUT / "test").mkdir(parents=True, exist_ok=True)
    idx_path = OUT / "game_index.csv"
    fieldnames = list(records[0].keys())
    with open(idx_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in records:
            w.writerow(r)
    print(f"wrote {idx_path} ({len(records)} rows)")

    # Sort adequate+eligible by first_seen_at
    def key(r): return (r["first_seen_at"] or "", r["game_id"])
    elig = [r for r in records if r["eligible_test"]]
    elig.sort(key=key)
    print(f"eligible games: {len(elig)}")

    # Test set: latest n_test chronologically
    test = elig[-args.n_test:]
    test_ids = {r["game_id"] for r in test}
    # Remaining for train/val
    remaining = [r for r in elig if r["game_id"] not in test_ids]

    # Train/val: from remaining (older), select pos and neg
    pos_pool = [r for r in remaining if r["is_positive"]]
    neg_pool = [r for r in remaining if r["is_negative"]]
    pos_pool.sort(key=key)
    neg_pool.sort(key=key)

    def split_pool(pool, n_train, n_val):
        train = pool[:n_train]
        val = pool[n_train:n_train + n_val]
        return train, val

    pos_train, pos_val = split_pool(pos_pool, args.n_pos, args.n_val)
    neg_train, neg_val = split_pool(neg_pool, args.n_neg, args.n_val)

    def write_manifest(path, rows):
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["game_id", "classification", "first_seen_at", "peak_pct", "peak_val", "peak_band"])
            for r in rows:
                w.writerow([r["game_id"], r["classification"], r["first_seen_at"],
                            r["peak_pct"], r["peak_val"], r["peak_band"]])

    write_manifest(OUT / "training" / "positive_manifest.csv", pos_train)
    write_manifest(OUT / "training" / "negative_manifest.csv", neg_train)
    write_manifest(OUT / "training" / "positive_val_manifest.csv", pos_val)
    write_manifest(OUT / "training" / "negative_val_manifest.csv", neg_val)

    test_sorted = sorted(test, key=key)
    with open(OUT / "test" / "test_manifest.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["game_id", "classification", "first_seen_at", "peak_pct", "peak_val", "peak_band"])
        for r in test_sorted:
            w.writerow([r["game_id"], r["classification"], r["first_seen_at"],
                        r["peak_pct"], r["peak_val"], r["peak_band"]])

    split_info = {
        "seed": args.seed,
        "min_valid_rows": MIN_VALID,
        "positive_class_band": 7,
        "n_pos_train": len(pos_train),
        "n_neg_train": len(neg_train),
        "n_pos_val": len(pos_val),
        "n_neg_val": len(neg_val),
        "n_test": len(test),
        "train_pos_first": pos_train[0]["first_seen_at"] if pos_train else None,
        "train_pos_last": pos_train[-1]["first_seen_at"] if pos_train else None,
        "val_pos_first": pos_val[0]["first_seen_at"] if pos_val else None,
        "val_pos_last": pos_val[-1]["first_seen_at"] if pos_val else None,
        "test_first": test_sorted[0]["first_seen_at"] if test_sorted else None,
        "test_last": test_sorted[-1]["first_seen_at"] if test_sorted else None,
        "total_eligible": len(elig),
        "pos_pool_size": len(pos_pool),
        "neg_pool_size": len(neg_pool),
    }
    (OUT / "split_info.json").write_text(json.dumps(split_info, indent=2))
    print(json.dumps(split_info, indent=2))
    con.close()

if __name__ == "__main__":
    main()