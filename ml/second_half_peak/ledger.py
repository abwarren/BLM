"""Immutable halftime prediction ledger for the Second-Half Peak V1 model."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

PRED_COLUMNS = [
    "game_id", "halftime_ts", "halftime_total", "predicted_second_half_peak",
    "predicted_peak_increment", "interval_low_80", "interval_high_80",
    "interval_low_90", "interval_high_90", "model_version", "target_mode",
    "confidence", "features_json", "created_at",
]
OUTCOME_COLUMNS = ["game_id", "model_version", "actual_second_half_peak",
                   "actual_peak_increment", "peak_period", "scored_at"]

CREATE_PRED = """
CREATE TABLE IF NOT EXISTS halftime_peak_predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id TEXT NOT NULL,
    halftime_ts TEXT,
    halftime_total REAL,
    predicted_second_half_peak REAL,
    predicted_peak_increment REAL,
    interval_low_80 REAL,
    interval_high_80 REAL,
    interval_low_90 REAL,
    interval_high_90 REAL,
    model_version TEXT NOT NULL,
    target_mode TEXT NOT NULL,
    confidence REAL,
    features_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(game_id, model_version, target_mode)
)
"""
CREATE_OUT = """
CREATE TABLE IF NOT EXISTS halftime_peak_outcomes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id TEXT NOT NULL,
    model_version TEXT NOT NULL,
    actual_second_half_peak REAL NOT NULL,
    actual_peak_increment REAL NOT NULL,
    peak_period TEXT,
    scored_at TEXT NOT NULL,
    UNIQUE(game_id, model_version)
)
"""


def connect(path: str) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.execute(CREATE_PRED)
    con.execute(CREATE_OUT)
    con.commit()
    return con


def persist_prediction(path: str, record: Dict[str, Any]) -> bool:
    """Insert prediction if absent. Never updates an existing prediction."""
    con = connect(path)
    now = datetime.now(timezone.utc).isoformat()
    rec = dict(record)
    rec.setdefault("created_at", now)
    cols = ",".join(PRED_COLUMNS)
    qs = ",".join("?" for _ in PRED_COLUMNS)
    vals = [rec.get(c) for c in PRED_COLUMNS]
    if isinstance(rec.get("features_json"), (dict, list)):
        vals[PRED_COLUMNS.index("features_json")] = json.dumps(rec["features_json"], sort_keys=True)
    try:
        con.execute(f"INSERT INTO halftime_peak_predictions ({cols}) VALUES ({qs})", vals)
        con.commit()
        inserted = True
    except sqlite3.IntegrityError:
        inserted = False
    con.close()
    return inserted


def score_prediction(path: str, game_id: str, model_version: str,
                     actual_second_half_peak: float, actual_peak_increment: float,
                     peak_period: Optional[str]) -> bool:
    con = connect(path)
    try:
        con.execute(
            "INSERT INTO halftime_peak_outcomes (game_id,model_version,actual_second_half_peak,actual_peak_increment,peak_period,scored_at) VALUES (?,?,?,?,?,?)",
            (game_id, model_version, actual_second_half_peak, actual_peak_increment,
             peak_period, datetime.now(timezone.utc).isoformat()))
        con.commit()
        ok = True
    except sqlite3.IntegrityError:
        ok = False
    con.close()
    return ok


def fetch_joined(path: str) -> List[Dict[str, Any]]:
    con = connect(path)
    con.row_factory = sqlite3.Row
    rows = con.execute("""
        SELECT p.*, o.actual_second_half_peak, o.actual_peak_increment, o.peak_period
        FROM halftime_peak_predictions p
        LEFT JOIN halftime_peak_outcomes o
          ON o.game_id=p.game_id AND o.model_version=p.model_version
    """).fetchall()
    con.close()
    return [dict(r) for r in rows]
