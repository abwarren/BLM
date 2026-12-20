"""Read-only host / service / database audit for BLM (P1 evidence).

Prints measured facts only: CPU, memory, disk, GPU, OS, systemd unit
presence, Ollama models and production database freshness.  It never
writes to a database (``mode=ro`` + ``PRAGMA query_only``), never starts
or stops a service, and never deletes anything.

Usage:
    python3 scripts/host_audit.py            # text report
    python3 scripts/host_audit.py --json     # machine-readable

The output is evidence for ``docs/EC2_EXECUTION_AUDIT_*.md`` and for the
milestone register.  Thresholds are advisory: they flag risk, they do not
change production behaviour.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]

# Units that the production runbook expects to exist (see AGENTS.md 5.2).
EXPECTED_BLM_UNITS = [
    "blm-collector.service",
    "blm-server.service",
    "blm-health-monitor.timer",
    "blm-wal-guard.timer",
    "blm-vacuum-rebuild.timer",
]

# (label, database file, table, timestamp column) — freshness probes.
DB_FRESHNESS = [
    ("pokerbet_snapshots", "blm_pokerbet.db", "snapshots", "captured_at"),
    ("clean_observations", "blm_metrics_clean.db", "clean_observations", "captured_at"),
]

DISK_RISK_PCT = 90.0
DISK_CRITICAL_PCT = 95.0


def run(cmd: List[str], timeout: int = 10) -> str:
    """Run a command and return stripped stdout, or '' on any failure."""
    try:
        out = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, check=False
        )
        return (out.stdout or "").strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def human_bytes(n: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(n) < 1024.0:
            return f"{n:.1f}{unit}"
        n /= 1024.0
    return f"{n:.1f}PiB"


def parse_meminfo(text: str) -> Dict[str, int]:
    """Parse /proc/meminfo into {key: bytes}."""
    out: Dict[str, int] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, _, rest = line.partition(":")
        parts = rest.split()
        if not parts:
            continue
        try:
            value = int(parts[0])
        except ValueError:
            continue
        if len(parts) > 1 and parts[1].lower() == "kb":
            value *= 1024
        out[key.strip()] = value
    return out


def read_text(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def disk_state(total: int, avail: int) -> str:
    if total <= 0:
        return "UNKNOWN"
    used_pct = used_percent(total, avail)
    if used_pct >= DISK_CRITICAL_PCT:
        return "CRITICAL"
    if used_pct >= DISK_RISK_PCT:
        return "RISK"
    return "OK"


def used_percent(total: int, avail: int) -> float:
    if total <= 0:
        return 0.0
    used = max(total - avail, 0)
    return round(used * 100.0 / total, 1)


def collect_host() -> Dict[str, Any]:
    mem = parse_meminfo(read_text("/proc/meminfo"))
    total = int(mem.get("MemTotal", 0))
    avail = int(mem.get("MemAvailable", 0))
    swap_total = int(mem.get("SwapTotal", 0))
    swap_free = int(mem.get("SwapFree", 0))
    try:
        load1, load5, load15 = os.getloadavg()
    except OSError:
        load1 = load5 = load15 = 0.0
    cpu_model = ""
    for line in read_text("/proc/cpuinfo").splitlines():
        if line.lower().startswith("model name"):
            cpu_model = line.split(":", 1)[1].strip()
            break
    try:
        du = shutil.disk_usage("/")
        disk = {
            "path": "/",
            "total_bytes": du.total,
            "used_bytes": du.used,
            "free_bytes": du.free,
            "used_percent": used_percent(du.total, du.free),
            "state": disk_state(du.total, du.free),
        }
    except OSError:
        disk = {"path": "/", "state": "UNKNOWN"}
    return {
        "hostname": os.uname().nodename,
        "product_name": read_text("/sys/devices/virtual/dmi/id/product_name"),
        "virtualisation": run(["systemd-detect-virt"]) or "unknown",
        "kernel": os.uname().release,
        "os": read_text("/etc/os-release").replace("\n", " | "),
        "cpu_model": cpu_model,
        "cpu_logical_count": os.cpu_count() or 0,
        "load_average": [round(load1, 2), round(load5, 2), round(load15, 2)],
        "memory": {
            "total_bytes": total,
            "available_bytes": avail,
            "swap_total_bytes": swap_total,
            "swap_free_bytes": swap_free,
        },
        "disk": disk,
        "gpu": run(["nvidia-smi", "-L"], timeout=8) or "none detected",
    }


def collect_services() -> Dict[str, Any]:
    present = []
    missing = []
    for unit in EXPECTED_BLM_UNITS:
        state = run(["systemctl", "is-enabled", unit], timeout=5)
        path = Path("/etc/systemd/system") / unit
        if path.exists() or state in {"enabled", "static", "alias"}:
            present.append({"unit": unit, "enabled": state or "unknown"})
        else:
            missing.append(unit)
    pids = matching_pids(("blm_v4.collector", "BLM/server.py"))
    return {
        "expected_units": EXPECTED_BLM_UNITS,
        "present_units": present,
        "missing_units": missing,
        "collector_running": any("blm_v4.collector" in c for c in pids),
        "api_server_running": any("BLM/server.py" in c for c in pids),
        "matched_processes": pids,
    }


def matching_pids(needles: tuple = ()) -> List[str]:
    """cmdlines of live processes containing a needle, excluding this process.

    Reads /proc directly so the audit command line cannot match itself.
    """
    found: List[str] = []
    own = os.getpid()
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit() or int(proc.name) == own:
            continue
        try:
            cmd = (proc / "cmdline").read_bytes().replace(
                b"\x00", b" "
            ).decode("utf-8", "replace").strip()
        except OSError:
            continue
        if cmd and any(needle in cmd for needle in needles):
            found.append(cmd)
    return found


def collect_ollama() -> Dict[str, Any]:
    listing = run(["ollama", "list"], timeout=15)
    models = []
    for line in listing.splitlines()[1:]:
        parts = line.split()
        if parts:
            models.append(parts[0])
    return {
        "service_active": run(["systemctl", "is-active", "ollama"], timeout=5),
        "models": models,
    }


def probe_db(path: Path, table: str, column: str, timeout: float = 8.0) -> Dict[str, Any]:
    """Return the newest timestamp in a table using the max rowid (index-free)."""
    info: Dict[str, Any] = {"path": str(path), "exists": path.exists()}
    if not path.exists():
        return info
    info["size_bytes"] = path.stat().st_size
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=timeout)
    except sqlite3.Error as exc:
        info["error"] = f"{type(exc).__name__}: {exc}"
        return info
    try:
        conn.execute("PRAGMA query_only=ON")
        row = conn.execute(
            f"SELECT {column} FROM {table} "
            f"WHERE rowid = (SELECT MAX(rowid) FROM {table})"
        ).fetchone()
        info["latest"] = row[0] if row else None
    except sqlite3.Error as exc:
        info["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        conn.close()
    return info


def collect_databases(root: Path) -> List[Dict[str, Any]]:
    return [
        dict(probe_db(root / name, table, column), label=label)
        for label, name, table, column in DB_FRESHNESS
    ]


def build_report(root: Path = REPO_ROOT) -> Dict[str, Any]:
    return {
        "host": collect_host(),
        "services": collect_services(),
        "ollama": collect_ollama(),
        "databases": collect_databases(root),
    }


def render_text(report: Dict[str, Any]) -> str:
    host = report["host"]
    mem = host["memory"]
    disk = host["disk"]
    svc = report["services"]
    lines = [
        f"BLM HOST AUDIT — {host['hostname']}",
        f"  product      : {host['product_name'] or 'unknown'}",
        f"  virtualisation: {host['virtualisation']}",
        f"  os/kernel    : {host['kernel']}",
        f"  cpu          : {host['cpu_model'] or 'unknown'} "
        f"({host['cpu_logical_count']} logical)",
        f"  load average : {host['load_average']}",
        f"  memory       : {human_bytes(mem['total_bytes'])} total, "
        f"{human_bytes(mem['available_bytes'])} available",
        f"  swap         : {human_bytes(mem['swap_total_bytes'])} total, "
        f"{human_bytes(mem['swap_free_bytes'])} free",
        f"  disk /       : {human_bytes(disk.get('free_bytes', 0))} free of "
        f"{human_bytes(disk.get('total_bytes', 0))} "
        f"({disk.get('used_percent', 0)}% used) — {disk.get('state', 'UNKNOWN')}",
        f"  gpu          : {host['gpu']}",
        "SERVICES",
        f"  collector running: {svc['collector_running']}",
        f"  api server running: {svc['api_server_running']}",
        f"  missing units     : {', '.join(svc['missing_units']) or 'none'}",
        "OLLAMA",
        f"  service: {report['ollama']['service_active'] or 'unknown'}",
        f"  models : {', '.join(report['ollama']['models']) or 'none'}",
        "DATABASES",
    ]
    for db in report["databases"]:
        state = db.get("latest") or db.get("error") or "not found"
        lines.append(
            f"  {db['label']:<20} {human_bytes(db.get('size_bytes', 0)):>10}  "
            f"latest={state}"
        )
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only BLM host audit")
    parser.add_argument("--json", action="store_true", help="emit JSON")
    parser.add_argument("--root", default=str(REPO_ROOT), help="repository root")
    args = parser.parse_args(argv)
    report = build_report(Path(args.root))
    print(json.dumps(report, indent=2) if args.json else render_text(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
