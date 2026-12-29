"""Read-only research pipeline for Opportunity Engine V1.

Builds a filtered, chronological, point-in-time dataset from
``blm_metrics_clean.db`` using the fail-closed eligibility gate. Only
pre-cutoff rows with a fresh LIVE market line and a valid observation state
are used. No settlement outcomes are read, no model is trained, and no
database is written.

Run statistics (read-only):
    python -m blm_v4.anticipatory_opportunity.research_pipeline --stats \
        --classification CYBER_2K26 --max-games 50
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
from pathlib import Path
from typing import Any, Iterable, Iterator, Optional

from blm_v4.anticipatory_opportunity.eligibility import (
    DEFAULT_CUTOFF,
    filter_eligible_rows,
    summarise_rejections,
)
from blm_v4.anticipatory_opportunity.features import FEATURE_NAMES, features_at
from blm_v4.anticipatory_opportunity.labels import build_labels

ROOT = os.environ.get("BLM_DATA_ROOT", str(Path(__file__).resolve().parents[2]))

WINDOW_START = "2026-09-25T00:00:00Z"
WINDOW_END = "2026-12-24T23:59:59.999999Z"
CUTOFF = DEFAULT_CUTOFF

# Chronological split boundaries over the pre-cutoff window
# (2026-09-25T00:00Z .. 2026-12-18T09:42:39Z, 84.4 days):
# train 70% -> to 2026-12-03T19:12Z, val 10% -> to 2026-12-12T04:48Z.
SPLIT_BOUNDARIES = {
    "train": (WINDOW_START, "2026-12-03T19:12:00Z"),
    "val": ("2026-12-03T19:12:00Z", "2026-12-12T04:48:00Z"),
    "test": ("2026-12-12T04:48:00Z", CUTOFF),
}

PROJECTION_COLUMNS = (
    "p.id AS projection_id, p.observation_id, p.source_game_id, p.classification, "
    "p.captured_at, p.period_label, p.clock, p.elapsed_game_minutes, "
    "p.progress_pct, p.current_total_points, p.live_total_line, "
    "p.market_captured_at, p.market_age_seconds, p.market_status, "
    "p.pace_gap, p.projected_final_total, p.fair_total, "
    "p.recent_pace_1m, p.pace_acceleration, p.terminal, p.predictive_eligible, "
    "o.status, o.total_points, o.home_score, o.away_score"
)


def connect(db_path: Optional[str] = None) -> sqlite3.Connection:
    p = db_path or os.path.join(ROOT, "blm_metrics_clean.db")
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    con.execute("PRAGMA query_only=1")
    con.row_factory = sqlite3.Row
    return con


def list_window_games(
    con: sqlite3.Connection,
    classification: Optional[str] = None,
    *,
    start: str = WINDOW_START,
    cutoff: str = CUTOFF,
    max_games: Optional[int] = None,
    sample_every: int = 1,
) -> list[tuple[str, str, Optional[str]]]:
    """Pre-cutoff games in the research window, ordered chronologically.

    ``sample_every`` > 1 keeps every Nth game across the full window
    (deterministic spread sample); ``max_games`` then caps the result.
    """
    sql = (
        "SELECT source_game_id, first_seen_at, classification FROM clean_games "
        "WHERE first_seen_at >= ? AND first_seen_at < ?"
    )
    params: list[Any] = [start, cutoff]
    if classification:
        sql += " AND classification = ?"
        params.append(classification)
    sql += " ORDER BY first_seen_at, source_game_id"
    if max_games and sample_every <= 1:
        sql += " LIMIT ?"
        params.append(int(max_games))
    rows = [
        (r["source_game_id"], r["first_seen_at"], r["classification"])
        for r in con.execute(sql, params).fetchall()
    ]
    if sample_every > 1:
        rows = rows[:: int(sample_every)]
    if max_games:
        rows = rows[: int(max_games)]
    return rows


def fetch_game_rows(con: sqlite3.Connection, source_game_id: str) -> list[dict[str, Any]]:
    """All projection+observation rows for one game, time-ordered."""
    sql = (
        f"SELECT {PROJECTION_COLUMNS} "
        "FROM clean_projections p "
        "JOIN clean_observations o ON o.id = p.observation_id "
        "WHERE p.source_game_id = ? "
        "ORDER BY p.captured_at, p.id"
    )
    return [dict(r) for r in con.execute(sql, (source_game_id,)).fetchall()]


def fetch_games_rows(
    con: sqlite3.Connection, source_game_ids: Iterable[str],
) -> dict[str, list[dict[str, Any]]]:
    """Batched fetch: rows for several games, grouped and time-ordered."""
    ids = list(source_game_ids)
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    sql = (
        f"SELECT {PROJECTION_COLUMNS} "
        "FROM clean_projections p "
        "JOIN clean_observations o ON o.id = p.observation_id "
        f"WHERE p.source_game_id IN ({marks}) "
        "ORDER BY p.source_game_id, p.captured_at, p.id"
    )
    grouped: dict[str, list[dict[str, Any]]] = {gid: [] for gid in ids}
    for r in con.execute(sql, ids):
        grouped[r["source_game_id"]].append(dict(r))
    return grouped


def split_for_ts(ts: Optional[str], boundaries: Optional[dict[str, tuple[str, str]]] = None) -> Optional[str]:
    """Chronological split label for a game start timestamp."""
    if ts is None:
        return None
    b = boundaries or SPLIT_BOUNDARIES
    for name, (lo, hi) in b.items():
        if lo <= ts < hi:
            return name
    return None


def build_examples_from_rows(
    rows: list[dict[str, Any]],
    *,
    game_id: str,
    start_ts: Optional[str],
    classification: Optional[str],
    min_future: int = 3,
    min_movement: float = 3.0,
) -> list[dict[str, Any]]:
    """Point-in-time checkpoint examples from already-gated eligible rows."""
    out: list[dict[str, Any]] = []
    n = len(rows)
    for i in range(n):
        if (n - i - 1) < min_future:
            continue
        feats = features_at(rows, i)
        if feats is None:
            continue
        lab = build_labels(rows, i, game_identity=game_id, min_movement=min_movement)
        out.append({
            "game_id": game_id,
            "classification": classification,
            "start_ts": start_ts,
            "checkpoint_index": i,
            "features": feats,
            "current_total": lab.current_total,
            "future_peak": lab.future_peak,
            "future_min": lab.future_minimum,
            "peak_increment": lab.peak_increment,
            "min_decrement": lab.min_decrement,
            "peak_timing": lab.peak_timing_progress,
            "min_timing": lab.min_timing_progress,
            "peak_event": 1 if lab.has_future_peak else 0,
            "min_event": 1 if lab.has_future_min else 0,
        })
    return out


def iter_eligible_games(
    classification: Optional[str] = None,
    *,
    split: Optional[str] = None,
    max_games: Optional[int] = None,
    min_rows: int = 20,
    db_path: Optional[str] = None,
) -> Iterator[dict[str, Any]]:
    """Yield eligible per-game bundles in chronological order."""
    con = connect(db_path)
    try:
        games = list_window_games(con, classification=classification, max_games=None)
        if split:
            games = [g for g in games if split_for_ts(g[1]) == split]
        if max_games:
            games = games[: int(max_games)]
        for gid, start_ts, cls in games:
            raw = fetch_game_rows(con, gid)
            accepted, rejected = filter_eligible_rows(raw)
            if len(accepted) < min_rows:
                yield {
                    "game_id": gid, "start_ts": start_ts, "classification": cls,
                    "rows": accepted, "rejected": rejected, "raw_count": len(raw),
                }
                continue
            yield {
                "game_id": gid, "start_ts": start_ts, "classification": cls,
                "rows": accepted, "rejected": rejected, "raw_count": len(raw),
            }
    finally:
        con.close()


def pipeline_stats(
    classification: Optional[str] = None,
    *,
    split: Optional[str] = None,
    max_games: Optional[int] = None,
    min_rows: int = 20,
    min_future: int = 3,
    min_movement: float = 3.0,
    db_path: Optional[str] = None,
    batch_size: int = 100,
    include_examples: bool = False,
    sample_every: int = 1,
) -> dict[str, Any]:
    """Read-only counts for one cohort/split: eligible and refused rows.

    Set ``include_examples=True`` to also build checkpoint examples (slower:
    feature/label construction runs per checkpoint).
    """
    games_total = 0
    games_with_eligible = 0
    eligible_rows = 0
    raw_rows = 0
    rejected_rows = 0
    n_examples = 0
    reasons: dict[str, int] = {}
    con = connect(db_path)
    try:
        games = list_window_games(
            con, classification=classification, max_games=None,
            sample_every=sample_every,
        )
        if split:
            games = [g for g in games if split_for_ts(g[1]) == split]
        if max_games:
            games = games[: int(max_games)]
        for start in range(0, len(games), batch_size):
            batch = games[start:start + batch_size]
            grouped = fetch_games_rows(con, [g[0] for g in batch])
            for gid, start_ts, cls in batch:
                games_total += 1
                raw = grouped.get(gid, [])
                accepted, rejected = filter_eligible_rows(raw)
                raw_rows += len(raw)
                rejected_rows += len(rejected)
                for k, v in summarise_rejections(rejected).items():
                    reasons[k] = reasons.get(k, 0) + v
                if len(accepted) >= min_rows:
                    games_with_eligible += 1
                    eligible_rows += len(accepted)
                    if include_examples:
                        n_examples += len(build_examples_from_rows(
                            accepted, game_id=gid, start_ts=start_ts,
                            classification=cls,
                            min_future=min_future, min_movement=min_movement,
                        ))
    finally:
        con.close()
    return {
        "classification": classification,
        "split": split,
        "max_games": max_games,
        "sample_every": sample_every,
        "min_rows": min_rows,
        "games_scanned": games_total,
        "games_with_min_eligible_rows": games_with_eligible,
        "raw_rows": raw_rows,
        "eligible_rows": eligible_rows,
        "rejected_rows": rejected_rows,
        "rejection_reasons": dict(sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))),
        "examples": n_examples if include_examples else None,
        "min_movement": min_movement,
        "feature_names": FEATURE_NAMES,
        "cutoff": CUTOFF,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--classification", default=None)
    ap.add_argument("--split", choices=sorted(SPLIT_BOUNDARIES), default=None)
    ap.add_argument("--max-games", type=int, default=None)
    ap.add_argument("--sample-every", type=int, default=1,
                    help="Keep every Nth game across the window (spread sample).")
    ap.add_argument("--min-rows", type=int, default=20)
    ap.add_argument("--min-future", type=int, default=3)
    ap.add_argument("--min-movement", type=float, default=3.0)
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--examples", action="store_true",
                    help="Also build and count checkpoint examples (slower).")
    args = ap.parse_args()
    if args.stats:
        out = pipeline_stats(
            args.classification, split=args.split, max_games=args.max_games,
            min_rows=args.min_rows, min_future=args.min_future,
            min_movement=args.min_movement,
            include_examples=args.examples,
            sample_every=args.sample_every,
        )
        print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
