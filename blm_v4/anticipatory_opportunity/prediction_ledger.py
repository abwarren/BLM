"""Append-only prediction experiment ledger for Opportunity Engine research.

Stores every prediction before its outcome is known. A prediction row is
never updated or deleted (SQLite triggers raise on UPDATE/DELETE). Outcomes
are appended to a separate table keyed by prediction_id, also append-only.

The ledger is a separate research database. It is never one of the
production databases, and reading it uses a read-only connection.
"""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

ROOT = os.environ.get("BLM_DATA_ROOT", str(Path(__file__).resolve().parents[2]))
DEFAULT_LEDGER_ENV = "BLM_OE_LEDGER_PATH"


def default_ledger_path() -> str:
    return os.environ.get(
        DEFAULT_LEDGER_ENV,
        os.path.join(ROOT, "ml", "research", "opportunity_engine_ledger.db"),
    )


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


SCHEMA = """
CREATE TABLE IF NOT EXISTS prediction_ledger (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    prediction_id           TEXT NOT NULL UNIQUE,
    recorded_at_utc         TEXT NOT NULL,
    experiment_id           TEXT NOT NULL,
    model_version           TEXT NOT NULL,
    cohort                  TEXT NOT NULL,
    split                   TEXT,
    source_game_id          TEXT NOT NULL,
    checkpoint_index        INTEGER,
    observation_timestamp   TEXT NOT NULL,
    predicted_peak_event    REAL,
    predicted_min_event     REAL,
    calibrated_peak_prob    REAL,
    calibrated_min_prob     REAL,
    predicted_peak_increment REAL,
    predicted_min_decrement REAL,
    predicted_peak_timing   REAL,
    predicted_min_timing    REAL,
    direction               TEXT,
    confidence              REAL,
    input_ref               TEXT,
    payload_json            TEXT
);

CREATE TRIGGER IF NOT EXISTS prediction_ledger_no_update
BEFORE UPDATE ON prediction_ledger
BEGIN
    SELECT RAISE(ABORT, 'prediction_ledger is append-only');
END;

CREATE TRIGGER IF NOT EXISTS prediction_ledger_no_delete
BEFORE DELETE ON prediction_ledger
BEGIN
    SELECT RAISE(ABORT, 'prediction_ledger is append-only');
END;

CREATE TABLE IF NOT EXISTS prediction_outcomes (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    prediction_id       TEXT NOT NULL UNIQUE
                        REFERENCES prediction_ledger(prediction_id),
    recorded_at_utc     TEXT NOT NULL,
    settlement_status   TEXT NOT NULL,   -- VERIFIED | UNVERIFIED | UNKNOWN
    final_total         INTEGER,
    outcome_type        TEXT,
    actual_peak_increment   REAL,
    actual_min_decrement    REAL,
    payload_json        TEXT
);

CREATE TRIGGER IF NOT EXISTS prediction_outcomes_no_update
BEFORE UPDATE ON prediction_outcomes
BEGIN
    SELECT RAISE(ABORT, 'prediction_outcomes is append-only');
END;

CREATE TRIGGER IF NOT EXISTS prediction_outcomes_no_delete
BEFORE DELETE ON prediction_outcomes
BEGIN
    SELECT RAISE(ABORT, 'prediction_outcomes is append-only');
END;
"""

REQUIRED_PREDICTION_FIELDS = (
    "experiment_id",
    "model_version",
    "cohort",
    "source_game_id",
    "observation_timestamp",
)

PREDICTION_FIELDS = (
    "prediction_id", "recorded_at_utc", "experiment_id", "model_version",
    "cohort", "split", "source_game_id", "checkpoint_index",
    "observation_timestamp", "predicted_peak_event", "predicted_min_event",
    "calibrated_peak_prob", "calibrated_min_prob", "predicted_peak_increment",
    "predicted_min_decrement", "predicted_peak_timing", "predicted_min_timing",
    "direction", "confidence", "input_ref", "payload_json",
)

OUTCOME_FIELDS = (
    "prediction_id", "recorded_at_utc", "settlement_status", "final_total",
    "outcome_type", "actual_peak_increment", "actual_min_decrement",
    "payload_json",
)


def connect_ledger(path: Optional[str] = None) -> sqlite3.Connection:
    """Open the research ledger for appends (creates parent dir + schema)."""
    p = path or default_ledger_path()
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p, timeout=30)
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript(SCHEMA)
    con.row_factory = sqlite3.Row
    return con


def connect_ledger_readonly(path: Optional[str] = None) -> sqlite3.Connection:
    p = path or default_ledger_path()
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    con.execute("PRAGMA query_only=1")
    con.row_factory = sqlite3.Row
    return con


def append_prediction(
    path: Optional[str],
    record: dict[str, Any],
    *,
    conn: Optional[sqlite3.Connection] = None,
) -> str:
    """Append one prediction. Returns its prediction_id.

    The caller must pass ``path`` (the research ledger file). A missing
    ``prediction_id`` is generated; a missing ``recorded_at_utc`` is stamped
    with the current UTC time. Existing predictions can never be changed.
    """
    rec = dict(record)
    for key in REQUIRED_PREDICTION_FIELDS:
        if rec.get(key) is None or str(rec.get(key)).strip() == "":
            raise ValueError(f"missing required ledger field: {key}")
    rec.setdefault("prediction_id", str(uuid.uuid4()))
    rec.setdefault("recorded_at_utc", _now_utc())
    if rec.get("payload_json") is not None and not isinstance(rec["payload_json"], str):
        rec["payload_json"] = json.dumps(rec["payload_json"], sort_keys=True)
    if rec.get("input_ref") is not None and not isinstance(rec["input_ref"], str):
        rec["input_ref"] = json.dumps(rec["input_ref"], sort_keys=True)

    own = conn is None
    con = conn or connect_ledger(path)
    try:
        cols = [c for c in PREDICTION_FIELDS if c in rec]
        marks = ", ".join("?" for _ in cols)
        con.execute(
            f"INSERT INTO prediction_ledger ({', '.join(cols)}) VALUES ({marks})",
            [rec[c] for c in cols],
        )
        con.commit()
        return rec["prediction_id"]
    finally:
        if own:
            con.close()


def append_predictions(
    path: Optional[str],
    records: Iterable[dict[str, Any]],
) -> int:
    """Append many predictions in one transaction. Returns rows inserted."""
    con = connect_ledger(path)
    n = 0
    try:
        for record in records:
            rec = dict(record)
            for key in REQUIRED_PREDICTION_FIELDS:
                if rec.get(key) is None or str(rec.get(key)).strip() == "":
                    raise ValueError(f"missing required ledger field: {key}")
            rec.setdefault("prediction_id", str(uuid.uuid4()))
            rec.setdefault("recorded_at_utc", _now_utc())
            if rec.get("payload_json") is not None and not isinstance(rec["payload_json"], str):
                rec["payload_json"] = json.dumps(rec["payload_json"], sort_keys=True)
            if rec.get("input_ref") is not None and not isinstance(rec["input_ref"], str):
                rec["input_ref"] = json.dumps(rec["input_ref"], sort_keys=True)
            cols = [c for c in PREDICTION_FIELDS if c in rec]
            marks = ", ".join("?" for _ in cols)
            con.execute(
                f"INSERT INTO prediction_ledger ({', '.join(cols)}) VALUES ({marks})",
                [rec[c] for c in cols],
            )
            n += 1
        con.commit()
        return n
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def append_outcome(
    path: Optional[str],
    record: dict[str, Any],
    *,
    conn: Optional[sqlite3.Connection] = None,
) -> None:
    """Append an outcome for an already-recorded prediction."""
    rec = dict(record)
    for key in ("prediction_id", "settlement_status"):
        if not rec.get(key):
            raise ValueError(f"missing required outcome field: {key}")
    rec.setdefault("recorded_at_utc", _now_utc())
    if rec.get("payload_json") is not None and not isinstance(rec["payload_json"], str):
        rec["payload_json"] = json.dumps(rec["payload_json"], sort_keys=True)
    own = conn is None
    con = conn or connect_ledger(path)
    try:
        cols = [c for c in OUTCOME_FIELDS if c in rec]
        marks = ", ".join("?" for _ in cols)
        con.execute(
            f"INSERT INTO prediction_outcomes ({', '.join(cols)}) VALUES ({marks})",
            [rec[c] for c in cols],
        )
        con.commit()
    finally:
        if own:
            con.close()


def read_predictions(
    path: Optional[str] = None,
    *,
    experiment_id: Optional[str] = None,
    cohort: Optional[str] = None,
    limit: Optional[int] = None,
) -> list[dict[str, Any]]:
    p = path or default_ledger_path()
    con = connect_ledger_readonly(p)
    try:
        sql = "SELECT * FROM prediction_ledger"
        where: list[str] = []
        params: list[Any] = []
        if experiment_id:
            where.append("experiment_id = ?")
            params.append(experiment_id)
        if cohort:
            where.append("cohort = ?")
            params.append(cohort)
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY id"
        if limit:
            sql += " LIMIT ?"
            params.append(int(limit))
        return [dict(r) for r in con.execute(sql, params).fetchall()]
    finally:
        con.close()
