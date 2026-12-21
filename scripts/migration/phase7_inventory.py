#!/usr/bin/env python3
"""PHASE 7.1 — read-only local BLM data inventory + migration manifest.

Scans the explicit required-data set under the local BLM checkout and home
directory, records size / mtime / SHA-256 / SQLite integrity status and maps
each file to its EC2 destination.

Read-only: production databases are opened with mode=ro and query_only=1.
Nothing is written outside the manifest path given with --out.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import os
import stat
import sqlite3
import subprocess
import sys
from pathlib import Path

LOCAL_ROOT = Path("/home/ubuntu/BLM")
HOME = Path("/home/ubuntu")
DST_BASE = "/srv/blm/data"

# (source path, category, destination relative to DST_BASE, notes)
EXPLICIT = [
    ("blm_metrics_clean.db", "live_database", "live/blm_metrics_clean.db",
     "Healthy live/clean metrics database. WAL=0 bytes, no writer."),
    ("blm_metrics_clean.db-wal", "wal", "live/blm_metrics_clean.db-wal",
     "Empty WAL transferred beside its database snapshot."),
    ("blm_metrics_clean.db.live_analytics.db", "live_database",
     "live/blm_metrics_clean.db.live_analytics.db",
     "Live analytics cache DB (competition_ledger, pace cache)."),
    ("blm_betting.db", "live_database", "live/blm_betting.db",
     "Betting config/executions/audit. Healthy."),
    ("blm_auth.db", "live_database", "live/blm_auth.db",
     "Dashboard auth users/sessions/audit. Healthy."),
    ("blm_historical.db", "live_database", "live/blm_historical.db",
     "Historical snapshots/signals schema (empty). Healthy."),
    ("blm_pokerbet.db", "quarantine_database",
     "quarantine/pokerbet-2026-12-21/blm_pokerbet.db",
     "TORN database (database disk image is malformed). Preserved byte-for-byte in quarantine; NOT a repaired database."),
    ("blm_pokerbet.db-wal", "wal",
     "quarantine/pokerbet-2026-12-21/blm_pokerbet.db-wal",
     "Empty WAL transferred beside the quarantined original."),
    ("blm.db", "historical_database", "history/blm.db",
     "Legacy unified DB (games/snapshots/alerts). Healthy."),
    ("blm_ts.db", "historical_database", "history/blm_ts.db",
     "Time-series snapshots DB. Healthy."),
    ("blm_v2.db", "historical_database", "history/blm_v2.db",
     "Legacy v2 DB (empty tables). Healthy."),
    ("blm_betting.db.bak-orphanfix-20261102T030342Z", "backup",
     "backups/local/blm_betting.db.bak-orphanfix-20261102T030342Z",
     "Historical betting DB backup."),
    (".env", "config_secret", "config/blm.env",
     "Local BLM environment file. Contains secrets: transfer to 0600 file only, never commit."),
]

DIR_TREES = [
    ("backups", "backup", "backups/local"),
    ("rag", "rag", "rag"),
    ("ml", "model_artefact", "models"),
    ("health", "monitoring", "monitoring/health"),
    ("logs", "logs", "logs"),
    ("blm_v4/state", "collector_state", "state/collector"),
    ("deploy", "service_config", "config/local-systemd/deploy"),
    ("config-backups", "config_backup", "config/config-backups"),
    ("analysis", "research_artefact", "research/analysis"),
    ("blm-overflow", "tooling", "research/tools/blm-overflow"),
]

# Local systemd user units (effective production definitions on the laptop)
USER_UNIT_GLOBS = [
    "blm-*.service", "blm-*.timer", "blm-*.service.d/*",
]

EXTRA_FILES = [
    ("candidate_finals.json", "research_artefact", "research/candidate_finals.json",
     "Derived settled-finals sidecar."),
    ("reconcile_verify_report.json", "research_artefact", "research/reconcile_verify_report.json",
     "Verification report."),
    ("prospective_health_history.jsonl", "monitoring", "monitoring/prospective_health_history.jsonl",
     "Prospective health history."),
    ("shadow_fingerprints_75.jsonl", "research_artefact", "research/shadow_fingerprints_75.jsonl",
     "Shadow fingerprint research data."),
    ("shadow_p80_3d_triggers.jsonl", "research_artefact", "research/shadow_p80_3d_triggers.jsonl",
     "Shadow trigger research data."),
    ("shadow_momentum_spec_2026-09-18.json", "research_artefact",
     "research/shadow_momentum_spec_2026-09-18.json", "Shadow momentum spec."),
]

# Files that are deliberately NOT migrated, with the reason.
NOT_MIGRATED = [
    ("blm_metrics.db", "obsolete", "0-byte empty file (2026-10-07); not a database."),
    ("*.db-shm", "transient_sqlite_file",
     "SQLite shared-memory sidecar is rebuilt automatically on open; not transferred."),
    ("test_env/*", "test_fixture", "Test databases/fixtures; not production data."),
    ("blm.db?mode=ro&immutable=1", "stray_file",
     "Filesystem artifact from a misquoted sqlite URI; not a database."),
    ("blm_historical.db?mode=ro&immutable=1", "stray_file",
     "Filesystem artifact from a misquoted sqlite URI; not a database."),
    ("blm_metrics_clean.db?mode=ro&immutable=1", "stray_file",
     "Filesystem artifact from a misquoted sqlite URI; not a database."),
    ("venv/", "rebuildable", "Local Python environment; rebuilt on EC2."),
    ("__pycache__/", "rebuildable", "Compiled bytecode; regenerated."),
    ("betslip_dump.html", "debug_artifact", "62 MB debug HTML dump; obsolete."),
    ("/home/ubuntu/BLM_corrupt_backup", "corrupt_backup_outside_repo",
     "944 MB historical corrupt-DB backup tree on the laptop; kept local; not required on EC2."),
    ("/home/ubuntu/BLM-* (test checkouts)", "obsolete_checkout",
     "Old test checkouts (gameid/sqlite/ui/audit/analysis); code is in Git; kept local."),
    ("/home/ubuntu/blm-* (old working trees)", "obsolete_checkout",
     "Historical working trees (runtime/landing/parked/exec-gx etc.); code in Git; kept local."),
    ("/home/ubuntu/blm_mail_extraction", "unrelated_artifact",
     "Mail extraction output (457 MB); not BLM operational data."),
]

HASH_LIMIT = 64 * 1024 * 1024  # hash small files during inventory; large files are hashed at transfer time
STREAM_LIMIT = 2 * 1024 * 1024 * 1024  # files >= 2 GiB use resumable chunked zstd streaming


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sqlite_status(path: Path) -> str:
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        con.execute("PRAGMA query_only=1")
        rows = con.execute("PRAGMA quick_check(3)").fetchall()
        con.close()
        vals = [r[0] for r in rows]
        if vals == ["ok"]:
            return "ok"
        return "CHECK_FAILED: " + "; ".join(vals[:3])
    except Exception as exc:  # noqa: BLE001
        return f"ERROR: {exc}"


def is_db(name: str) -> bool:
    return name.endswith((".db", ".sqlite", ".sqlite3"))


def utc(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def rows_for() -> list[dict]:
    rows = []
    for src, cat, dst, note in EXPLICIT:
        p = LOCAL_ROOT / src
        if not p.exists():
            print(f"MISSING explicit source: {p}", file=sys.stderr)
            continue
        rows.append(make_row(p, src, cat, f"{DST_BASE}/{dst}", note))
    for src_tree, cat, dst_tree in DIR_TREES:
        base = LOCAL_ROOT / src_tree
        if not base.exists():
            print(f"MISSING tree: {base}", file=sys.stderr)
            continue
        if base.is_file():
            rows.append(make_row(base, src_tree, cat, f"{DST_BASE}/{dst_tree}", ""))
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
            for fn in sorted(filenames):
                p = Path(dirpath) / fn
                rel = p.relative_to(LOCAL_ROOT).as_posix()
                # skip transient sqlite sidecars in the transfer manifest
                if fn.endswith("-shm") or fn.endswith("-wal") and False:
                    continue
                dest_rel = dst_tree + "/" + p.relative_to(base).as_posix()
                rows.append(make_row(p, rel, cat, f"{DST_BASE}/{dest_rel}", ""))
    for pat in USER_UNIT_GLOBS:
        for p in sorted((HOME / ".config/systemd/user").glob(pat)):
            if p.is_dir():
                continue
            rel = p.relative_to(HOME).as_posix()
            dest = f"{DST_BASE}/config/local-systemd/user/{p.relative_to(HOME / '.config/systemd/user').as_posix()}"
            rows.append(make_row(p, f"~/{rel}", "service_config", dest,
                                 "Effective local systemd user unit / drop-in."))
    for src, cat, dst, note in EXTRA_FILES:
        p = LOCAL_ROOT / src
        if p.exists():
            rows.append(make_row(p, src, cat, f"{DST_BASE}/{dst}", note))
    return rows


def make_row(p: Path, src_label: str, cat: str, dest: str, note: str) -> dict:
    st = p.stat()
    size = st.st_size
    sha = ""
    if not is_db(p.name) and size <= HASH_LIMIT and p.is_file():
        sha = sha256_file(p)
    integrity = ""
    if is_db(p.name) and p.is_file():
        if size == 0:
            integrity = "empty_file"
        elif size > HASH_LIMIT:
            integrity = "PENDING (full check after transfer)"
        elif p.name == "blm_pokerbet.db":
            integrity = "KNOWN_TORN (database disk image is malformed)"
        else:
            integrity = sqlite_status(p)
    return {
        "source_path": src_label,
        "category": cat,
        "size_bytes": size,
        "mtime_utc": utc(st.st_mtime),
        "mode": oct(stat.S_IMODE(st.st_mode)),
        "sha256": sha,
        "integrity_status": integrity,
        "destination_path": dest,
        "transfer_method": "stream-zstd-chunked" if size >= STREAM_LIMIT else "rsync-ssh",
        "status": "PENDING",
        "notes": note,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(LOCAL_ROOT / "docs/migration/BLM_MIGRATION_MANIFEST.csv"))
    ap.add_argument("--not-migrated-out", default="")
    args = ap.parse_args()
    rows = rows_for()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    fields = ["source_path", "category", "size_bytes", "mtime_utc", "mode", "sha256",
              "integrity_status", "destination_path", "transfer_method", "status", "notes"]
    with out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    total = sum(r["size_bytes"] for r in rows)
    print(f"Wrote {len(rows)} rows, {total} bytes ({total/1024**3:.2f} GiB) to {out}")
    if args.not_migrated_out:
        nm = Path(args.not_migrated_out)
        nm.parent.mkdir(parents=True, exist_ok=True)
        with nm.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["path", "classification", "reason"])
            w.writerows(NOT_MIGRATED)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
