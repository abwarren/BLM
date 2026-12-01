"""The vacuum swap gate must not reject a correct copy.

2026-12-01: the gate compared the copy against a row count taken BEFORE
``VACUUM INTO`` started.  The source read 1,777,802 rows at snapshot time and
1,773,089 at swap time (same ``max(id)``) — a retention sweep had deleted rows
while the units were down — so a perfectly good copy would have been refused.

The gate now reads the source again immediately before the swap and requires
COVERAGE, not equality:

  * no row that exists in the source may be missing from the copy;
  * the copy may hold more rows (rows deleted after the snapshot);
  * the source may not have GROWN (a writer survived the stop).

These tests run the real script against a small throwaway database with
services skipped.  They do not touch production and never touch the real
``blm_pokerbet.db``.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "rebuild_pokerbet_vacuum.sh"
ROWS = 120_000


def _make_db(path: Path, rows: int = ROWS) -> None:
    conn = sqlite3.connect(path)
    # production runs WAL: a concurrent writer must not block the vacuum's
    # read snapshot, which is exactly the condition under test here
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(
        """CREATE TABLE market_observations (
               id INTEGER PRIMARY KEY, source_game_id TEXT, captured_at TEXT,
               payload TEXT)""")
    conn.executemany(
        "INSERT INTO market_observations (id, source_game_id, captured_at, payload)"
        " VALUES (?,?,?,?)",
        ((i, "g", "2026-12-01T00:00:00Z", "x" * 200) for i in range(1, rows + 1)))
    conn.commit()
    conn.close()


def _env(tmp: Path) -> dict:
    env = dict(os.environ)
    env.update(
        BLM_VACUUM_DB=str(tmp / "pokerbet.db"),
        BLM_VACUUM_SKIP_SERVICES="1",
        BLM_VACUUM_FORCE="1",
        BLM_VACUUM_QUIET_HOURS_UTC=time.strftime("%-H", time.gmtime()),
        BLM_VACUUM_MIN_FREE_GB="0",
        BLM_VACUUM_MAX_SECS="900",
        BLM_VACUUM_LOG_DIR=str(tmp / "logs"),
        BLM_VACUUM_MARKER=str(tmp / "vacuum.done"),
    )
    return env


def _run(tmp: Path, deleter_delay: float | None = None) -> tuple[int, str]:
    proc = subprocess.Popen(["bash", str(SCRIPT)], env=_env(tmp),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True)
    if deleter_delay is not None:
        time.sleep(deleter_delay)
        conn = sqlite3.connect(tmp / "pokerbet.db")
        conn.execute("DELETE FROM market_observations WHERE id > ?", (ROWS - 5_000,))
        conn.commit()
        conn.close()
    out, _ = proc.communicate(timeout=900)
    return proc.returncode, out


@pytest.fixture()
def workdir(tmp_path):
    if not shutil.which("sqlite3"):
        pytest.skip("sqlite3 CLI not available")
    d = tmp_path / "vac"
    d.mkdir()
    _make_db(d / "pokerbet.db")
    return d


def test_clean_copy_is_swapped(workdir):
    rc, out = _run(workdir)
    assert rc == 0, out[-3000:]
    assert (workdir / "vacuum.done").exists()
    conn = sqlite3.connect(workdir / "pokerbet.db")
    assert conn.execute("SELECT count(*) FROM market_observations").fetchone()[0] == ROWS
    conn.close()
    assert "source rows missing from the copy: 0" in out


def test_deletions_during_the_vacuum_do_not_reject_a_correct_copy(workdir):
    """The 2026-12-01 regression: a smaller source at swap time is fine."""
    rc, out = _run(workdir, deleter_delay=1.2)
    assert rc == 0, out[-3000:]
    assert (workdir / "vacuum.done").exists()

    snapshot = re.search(r"source market_observations: rows=(\d+)", out)
    swap = re.search(r"source at swap time: rows=(\d+)", out)
    assert snapshot and swap, out[-3000:]
    # the gate ran against the swap-time census, and the copy still held the
    # rows deleted after the snapshot
    assert int(snapshot.group(1)) >= int(swap.group(1))
    assert "source rows missing from the copy: 0" in out
    verdict = json.loads((workdir / "logs" / "vacuum_rebuild_last.json").read_text())
    assert verdict["status"] == "ok"
