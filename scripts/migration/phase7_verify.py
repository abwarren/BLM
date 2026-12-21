#!/usr/bin/env python3
"""PHASE 7.3/7.7 — read-only SQLite integrity and record-count verification.

Opens each database with mode=ro and PRAGMA query_only=1 (never writes).
Reports size, PRAGMA quick_check result and per-table row counts. Used on the
source (local laptop) and on the destination (EC2) to reconcile the migration.

Databases larger than --max-bytes (default 2 GiB) are NOT page-walked: the
EBS/USB storage makes a full quick_check take hours. For those, only the
schema (table names) and page count are read, and integrity relies on the
chunk-level SHA-256 verification done during transfer. The resulting status
reads SKIPPED_LARGE.

Usage:
    phase7_verify.py --root /home/ubuntu/BLM --local --out local_verify.json
    phase7_verify.py --root /srv/blm/data --out ec2_verify.json
"""
from __future__ import annotations

import argparse
import json
import signal
import sqlite3
import sys
import time
from pathlib import Path

# paths relative to --root (local repo root, or EC2 /srv/blm/data)
DATABASES = [
    "live/blm_metrics_clean.db.live_analytics.db",
    "live/blm_betting.db",
    "live/blm_auth.db",
    "live/blm_historical.db",
    "history/blm.db",
    "history/blm_ts.db",
    "history/blm_v2.db",
    "rag/blm_context.db",
    "live/blm_metrics_clean.db",
    "quarantine/pokerbet-2026-12-21/blm_pokerbet.db",
]

# local layout uses repo paths instead of the EC2 destination layout
LOCAL_MAP = {
    "live/blm_metrics_clean.db": "blm_metrics_clean.db",
    "live/blm_metrics_clean.db.live_analytics.db": "blm_metrics_clean.db.live_analytics.db",
    "live/blm_betting.db": "blm_betting.db",
    "live/blm_auth.db": "blm_auth.db",
    "live/blm_historical.db": "blm_historical.db",
    "history/blm.db": "blm.db",
    "history/blm_ts.db": "blm_ts.db",
    "history/blm_v2.db": "blm_v2.db",
    "rag/blm_context.db": "rag/blm_context.db",
    "quarantine/pokerbet-2026-12-21/blm_pokerbet.db": "blm_pokerbet.db",
}


class Timeout(Exception):
    pass


def _alarm(signum, frame):  # noqa: ARG001
    raise Timeout("query timeout")


def quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def check_one(path: Path, quick_check: bool, max_bytes: int, timeout_s: int) -> dict:
    res = {"path": str(path), "size_bytes": path.stat().st_size if path.exists() else None}
    if not path.exists():
        res["error"] = "missing"
        return res
    t0 = time.time()
    old = signal.signal(signal.SIGALRM, _alarm)
    try:
        signal.alarm(timeout_s)
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
        con.execute("PRAGMA query_only=1")
        large = res["size_bytes"] > max_bytes
        if large:
            res["integrity"] = ("SKIPPED_LARGE: full quick_check not run on this storage"
                                " (content verified by chunk-level SHA-256 at transfer)")
        elif quick_check:
            try:
                vals = [r[0] for r in con.execute("PRAGMA quick_check(3)").fetchall()]
                res["integrity"] = "ok" if vals == ["ok"] else "FAILED: " + "; ".join(str(v) for v in vals[:5])
            except sqlite3.DatabaseError as exc:
                res["integrity"] = f"ERROR: {exc}"
        try:
            res["page_count"] = con.execute("PRAGMA page_count").fetchone()[0]
        except sqlite3.DatabaseError as exc:
            res["page_count_error"] = str(exc)
        tables = {}
        try:
            names = [r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()]
        except sqlite3.DatabaseError as exc:
            names = []
            res["tables_error"] = str(exc)
        for name in names:
            if large:
                tables[name] = "not_counted_large_db"
                continue
            try:
                tables[name] = con.execute(f"SELECT COUNT(*) FROM {quote(name)}").fetchone()[0]
            except sqlite3.DatabaseError as exc:
                tables[name] = f"ERROR: {exc}"
        res["tables"] = tables
        con.close()
    except Timeout:
        res["error"] = f"timeout after {timeout_s}s"
    except Exception as exc:  # noqa: BLE001
        res["error"] = str(exc)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)
    res["elapsed_s"] = round(time.time() - t0, 1)
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--local", action="store_true", help="use the local repo path layout")
    ap.add_argument("--skip-quick-check", action="store_true")
    ap.add_argument("--max-bytes", type=int, default=2 * 1024 ** 3,
                    help="databases above this size are not page-walked")
    ap.add_argument("--timeout", type=int, default=900, help="per-database timeout in seconds")
    args = ap.parse_args()
    root = Path(args.root)
    out = []
    for rel in DATABASES:
        p = root / (LOCAL_MAP[rel] if args.local else rel)
        res = check_one(p, not args.skip_quick_check, args.max_bytes, args.timeout)
        res["label"] = rel
        out.append(res)
        print(f"{rel}: size={res.get('size_bytes')} integrity={res.get('integrity', res.get('error', ''))} "
              f"elapsed={res.get('elapsed_s')}s", file=sys.stderr)
    Path(args.out).write_text(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
