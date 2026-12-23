"""An unreadable archive must leave the cohort UNMEASURED, never half-settled.

``game_results`` raises ``database disk image is malformed`` on this box
(2026-12-01), part-way through any scan.  ``measure_z_archive`` documents that
it returns ``None`` when the archive is unavailable; the failure mode to rule
out is a PARTIAL read that settles only the games whose pages happened to be
intact and then reports a confident win rate off an under-settled sample.

There is no way to corrupt a page on purpose in a test, so a database whose
``game_results`` lacks the queried columns stands in for "cannot be read":
both are ``sqlite3.Error`` raised mid-scan, which is the branch under test.
"""
from __future__ import annotations

import sqlite3
import time
from datetime import datetime, timedelta, timezone

import pytest

from blm_v4.betting import class_perf


def _metrics(path):
    now = datetime.now(timezone.utc)
    conn = sqlite3.connect(path)
    conn.execute(
        """CREATE TABLE deviation_residuals (
               id INTEGER PRIMARY KEY, observation_id INTEGER,
               source_game_id TEXT, captured_at TEXT, z_score REAL,
               live_total_line REAL, progress_pct REAL)""")
    conn.execute(
        """CREATE TABLE clean_observations (
               id INTEGER PRIMARY KEY, under_price REAL, market_captured_at TEXT,
               total_points REAL)""")
    for i in range(1, 6):
        ts = (now - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%S")
        conn.execute("INSERT INTO clean_observations VALUES (?,?,?,?)",
                     (i, 1.90, ts, 120.0))
        conn.execute("INSERT INTO deviation_residuals VALUES (?,?,?,?,?,?,?)",
                     (i, i, f"90{i}", ts, 2.5, 210.5, 80.0))
    conn.commit()
    conn.close()


def test_missing_finals_table_leaves_the_cohort_unmeasured(tmp_path):
    metrics = tmp_path / "metrics.db"
    _metrics(metrics)

    pokerbet = tmp_path / "pokerbet.db"
    conn = sqlite3.connect(pokerbet)
    # deliberately NOT game_results: the read raises, as a malformed page does
    conn.execute("CREATE TABLE something_else (id INTEGER PRIMARY KEY)")
    conn.commit()
    conn.close()

    out = class_perf.measure_z_archive(str(metrics), str(pokerbet),
                                       window_days=30, basis="archive")
    assert out is None


def test_unreadable_finals_never_raise(tmp_path):
    metrics = tmp_path / "metrics.db"
    _metrics(metrics)
    pokerbet = tmp_path / "pokerbet.db"
    sqlite3.connect(pokerbet).close()   # empty file: no tables at all

    # must not propagate: refresh() would otherwise lose the ledger persist too
    assert class_perf.measure_z_archive(str(metrics), str(pokerbet),
                                        window_days=30) is None
