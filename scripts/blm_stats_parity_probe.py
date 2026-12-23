#!/usr/bin/env python3
"""Standalone parity probe for the bounded ``compute_stats``.

Runs the BEHIND-THE-SCENES scan (YYYYYYYYY EC-CYBER) against a read-only
production + metrics DB, prints the cohort head and league standings, and
writes a snapshot JSON to ``scripts/blm_stats_parity_snapshot.json`` for
offline comparison.

Used to confirm the bounded scan does NOT change the reported numbers vs
today's published cohort.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SNAPSHOT = Path(__file__).resolve().parent / "blm_stats_parity_snapshot.json"
METRICS = Path("/home/ubuntu/BLM/blm_metrics_clean.db")
PROD = Path("/home/ubuntu/BLM/blm_pokerbet.db")
COHORT_SINCE_UTC = "2026-10-09T00:43:02"


def probe_prod_okcount(prod_db):
    conn = sqlite3.connect(str(prod_db))
    conn.execute("PRAGMA query_only=ON")
    row = conn.execute(
        "SELECT COUNT(*) FROM game_results "
        "WHERE final_result_status='OK' "
        "  AND final_total IS NOT NULL AND final_total>0"
    ).fetchone()
    conn.close()
    return int(row[0])


def run_scan(prod_db, clean_db):
    sys.path.insert(0, str(Path("/home/ubuntu/blm-fix-price-mapping").resolve()))
    from blm_v4.live_analytics.fingerprint_stats import get_stats

    t0 = time.monotonic()
    stats = get_stats(prod_db, clean_db, force=True, ttl_s=0.0)
    return time.monotonic() - t0, stats


def main(prod_db=PROD, clean_db=METRICS):
    print(f"Snapshot target: {SNAPSHOT}")
    print(f"Prod: {prod_db} (exists={prod_db.exists()})")
    print(f"Clean: {clean_db} (exists={clean_db.exists()})")
    print(f"COHORT_SINCE_UTC={COHORT_SINCE_UTC}")
    print("=" * 70)

    print(f"path={prod_db}")
    print(f"SQLite={sqlite3.sqlite_version} python={sys.version.split()[0]}")
    print(f"COHORT_SINCE_UTC={COHORT_SINCE_UTC}")

    ok = probe_prod_okcount(prod_db)
    print(f"PROD game_results OK+: {ok}", file=sys.stderr, flush=True)

    scan_s, stats = run_scan(prod_db, clean_db)
    print(f"scan duration (compute_stats wall): {scan_s:.2f}s")

    print("\n---SCAN KEYS---")
    print(sorted(stats.keys()))

    for top_key in ["cohort", "league_standings"]:
        if top_key not in stats:
            continue
        print(f"\n### {top_key} ###")
        payload = stats[top_key]
        if isinstance(payload, dict):
            print(json.dumps(payload, indent=2, default=str))
        elif isinstance(payload, list):
            print(json.dumps(payload, indent=2, default=str))
        else:
            print(repr(payload))

    if "fingerprint_summary" in stats:
        print("\n### fingerprint_summary ###")
        print(json.dumps(stats["fingerprint_summary"], indent=2, default=str))

    snapshot = {}
    if "cohort" in stats:
        c = stats["cohort"]
        snapshot["cohort"] = {
            "n": c.get("n"),
            "under_pct": c.get("under_pct"),
            "settled": c.get("settled"),
            "under_raw": [c.get("under_total"), c.get("under_count"), c.get("n")],
        }
    if "league_standings" in stats:
        snapshot["league_standings"] = stats["league_standings"]
    if "fingerprint_summary" in stats:
        snapshot["fingerprint_summary"] = stats["fingerprint_summary"]

    snapshot["_meta"] = {
        "scan_s": scan_s,
        "sqlite_version": sqlite3.sqlite_version,
        "python_version": sys.version.split()[0],
        "COHORT_SINCE_UTC": COHORT_SINCE_UTC,
        "prod_ok_count": ok,
        "run_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    SNAPSHOT.write_text(json.dumps(snapshot, indent=2, default=str), encoding="utf-8")
    print(f"\nSnapshot written: {SNAPSHOT}")

    if SNAPSHOT.exists():
        prior = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
        if prior != snapshot:
            print("\n!!! SNAPSHOT DRIFT vs prior snapshot !!!")
            print("Prior was:")
            print(json.dumps(prior, indent=2))
        else:
            print("\nNo drift vs prior snapshot.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--prod-db", default=str(PROD))
    ap.add_argument("--clean-db", default=str(METRICS))
    opts = ap.parse_args()
    main(prod_db=Path(opts.prod_db).expanduser(),
         clean_db=Path(opts.clean_db).expanduser())
