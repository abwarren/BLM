"""Read-only data loading from blm_metrics_clean.db for the opportunity engine.

No writes. Uses mode=ro + PRAGMA query_only.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Iterator, Optional

ROOT = os.environ.get("BLM_DATA_ROOT", str(Path(__file__).resolve().parents[2]))


def _connect(db_path: Optional[str] = None):
    p = db_path or os.path.join(ROOT, "blm_metrics_clean.db")
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    con.execute("PRAGMA query_only=1")
    con.row_factory = sqlite3.Row
    return con


def list_game_ids(
    classification: Optional[str] = None,
    limit: Optional[int] = None,
    min_rows: int = 20,
) -> list[tuple[str, str]]:
    """Return [(source_game_id, first_captured_at)] ordered chronologically.

    Filters to games with at least min_rows projection rows.
    """
    con = _connect()
    sql = (
        "SELECT g.source_game_id, g.first_seen_at "
        "FROM clean_games g "
        "WHERE EXISTS (SELECT 1 FROM clean_projections p "
        "              WHERE p.source_game_id=g.source_game_id) "
    )
    params = []
    if classification:
        sql += "AND g.classification=? "
        params.append(classification)
    sql += "ORDER BY g.first_seen_at"
    if limit:
        sql += " LIMIT ?"
        params.append(limit)
    rows = con.execute(sql, params).fetchall()
    con.close()
    out = []
    for r in rows:
        gid = r["source_game_id"]
        # quick row count check
        con2 = _connect()
        n = con2.execute(
            "SELECT COUNT(*) FROM clean_projections WHERE source_game_id=? AND live_total_line IS NOT NULL",
            (gid,),
        ).fetchone()[0]
        con2.close()
        if n >= min_rows:
            out.append((gid, r["first_seen_at"]))
    return out


def fetch_projection_rows(source_game_id: str) -> list[dict]:
    con = _connect()
    rows = con.execute(
        "SELECT source_game_id, captured_at, progress_pct, live_total_line, "
        "projected_final_total, fair_total, pace_gap, elapsed_game_minutes, "
        "recent_pace_1m, pace_acceleration, terminal, predictive_eligible "
        "FROM clean_projections WHERE source_game_id=? AND live_total_line IS NOT NULL "
        "ORDER BY captured_at",
        (source_game_id,),
    ).fetchall()
    con.close()
    out = []
    for r in rows:
        d = dict(r)
        if d.get("terminal"):
            continue
        out.append(d)
    return out


def sample_game_ids(
    classification: Optional[str] = None,
    limit: int = 200,
    seed: int = 42,
) -> list[tuple[str, str]]:
    """Sample game ids deterministically (by hash-like ordering) without full scan."""
    con = _connect()
    sql = (
        "SELECT source_game_id, first_seen_at, classification "
        "FROM clean_games WHERE first_seen_at IS NOT NULL "
    )
    params = []
    if classification:
        sql += "AND classification=? "
        params.append(classification)
    # deterministic pseudo-sample: order by source_game_id then limit*5 and pick by modulo
    sql += "ORDER BY source_game_id"
    rows = con.execute(sql, params).fetchall()
    con.close()
    # pick spread sample
    if not rows:
        return []
    n = len(rows)
    if n <= limit:
        return [(r["source_game_id"], r["first_seen_at"]) for r in rows]
    step = n / limit
    out = []
    seen = set()
    for i in range(limit):
        idx = int(i * step)
        gid = rows[idx]["source_game_id"]
        if gid in seen:
            continue
        seen.add(gid)
        out.append((gid, rows[idx]["first_seen_at"]))
    return out


def iter_games(
    classification: Optional[str] = None,
    limit: Optional[int] = None,
    min_rows: int = 20,
) -> Iterator[tuple[str, str, list[dict]]]:
    for gid, ts in list_game_ids(classification=classification, limit=limit, min_rows=min_rows):
        rows = fetch_projection_rows(gid)
        if len(rows) >= min_rows:
            yield gid, ts, rows


def iter_sampled_games(
    classification: Optional[str] = None,
    limit: int = 200,
    min_rows: int = 20,
) -> Iterator[tuple[str, str, list[dict]]]:
    for gid, ts in sample_game_ids(classification=classification, limit=limit):
        rows = fetch_projection_rows(gid)
        if len(rows) >= min_rows:
            yield gid, ts, rows
