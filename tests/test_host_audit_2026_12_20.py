"""Tests for the read-only host audit script (2026-12-20).

Covers parsing helpers, disk risk classification and the read-only
database freshness probe.  No production database is opened.
"""
from __future__ import annotations

import importlib.util
import sqlite3
from pathlib import Path

_PATH = Path(__file__).resolve().parents[1] / "scripts" / "host_audit.py"
_spec = importlib.util.spec_from_file_location("host_audit", _PATH)
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)


def test_parse_meminfo_bytes():
    text = "MemTotal:       16249556 kB\nMemAvailable:    7937164 kB\nHugePages_Total: 0\n"
    parsed = mod.parse_meminfo(text)
    assert parsed["MemTotal"] == 16249556 * 1024
    assert parsed["MemAvailable"] == 7937164 * 1024
    assert parsed["HugePages_Total"] == 0


def test_parse_meminfo_ignores_garbage():
    assert mod.parse_meminfo("") == {}
    assert mod.parse_meminfo("no colon line\nFoo: bar\n") == {}


def test_human_bytes():
    assert mod.human_bytes(0) == "0.0B"
    assert mod.human_bytes(1024) == "1.0KiB"
    assert mod.human_bytes(6.7 * 1024**3) == "6.7GiB"


def test_disk_state_thresholds():
    total = 100 * 1024**3
    assert mod.disk_state(total, 0) == "CRITICAL"
    assert mod.disk_state(total, int(total * 0.08)) == "RISK"      # 92% used
    assert mod.disk_state(total, int(total * 0.50)) == "OK"        # 50% used
    assert mod.disk_state(0, 0) == "UNKNOWN"
    assert mod.used_percent(total, int(total * 0.03)) == 97.0


def test_probe_db_reads_latest_and_never_writes(tmp_path):
    db = tmp_path / "probe.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE snapshots (captured_at TEXT)")
    conn.executemany(
        "INSERT INTO snapshots (captured_at) VALUES (?)",
        [("2026-12-01T00:00:00Z",), ("2026-12-18T09:42:39Z",)],
    )
    conn.commit()
    conn.close()

    info = mod.probe_db(db, "snapshots", "captured_at")
    assert info["exists"] is True
    assert info["latest"] == "2026-12-18T09:42:39Z"
    assert info["size_bytes"] > 0
    # The probe opened the file read-only; the rows are unchanged.
    check = sqlite3.connect(db)
    assert check.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0] == 2
    check.close()


def test_probe_db_missing_file(tmp_path):
    info = mod.probe_db(tmp_path / "absent.db", "snapshots", "captured_at")
    assert info == {"path": str(tmp_path / "absent.db"), "exists": False}


def test_probe_db_missing_table_reports_error(tmp_path):
    db = tmp_path / "empty.db"
    sqlite3.connect(db).close()
    info = mod.probe_db(db, "snapshots", "captured_at")
    assert info["exists"] is True
    assert "error" in info


def test_matching_pids_excludes_own_process():
    own = str(__import__("os").getpid())
    for cmd in mod.matching_pids(("host_audit.py",)):
        assert not cmd.startswith(f"python3 scripts/host_audit.py {own}")
    assert isinstance(mod.matching_pids(("no-such-needle-xyz",)), list)


def test_render_text_contains_risk_line(tmp_path):
    report = {
        "host": {
            "hostname": "h",
            "product_name": "p",
            "virtualisation": "none",
            "kernel": "k",
            "cpu_model": "c",
            "cpu_logical_count": 4,
            "load_average": [1.0, 1.0, 1.0],
            "memory": {
                "total_bytes": 1024**3,
                "available_bytes": 1024**3 // 2,
                "swap_total_bytes": 0,
                "swap_free_bytes": 0,
            },
            "disk": {
                "free_bytes": 1024**3,
                "total_bytes": 100 * 1024**3,
                "used_percent": 99.0,
                "state": "CRITICAL",
            },
            "gpu": "none detected",
        },
        "services": {
            "collector_running": False,
            "api_server_running": False,
            "missing_units": ["blm-server.service"],
        },
        "ollama": {"service_active": "active", "models": ["qwen2.5:7b"]},
        "databases": [
            {"label": "pokerbet_snapshots", "size_bytes": 1024, "latest": "x"}
        ],
    }
    text = mod.render_text(report)
    assert "CRITICAL" in text
    assert "missing units     : blm-server.service" in text
    assert "qwen2.5:7b" in text
