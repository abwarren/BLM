"""Tests for the append-only Opportunity Engine prediction ledger."""

from __future__ import annotations

import sqlite3

import pytest

from blm_v4.anticipatory_opportunity.prediction_ledger import (
    append_outcome,
    append_prediction,
    connect_ledger,
    connect_ledger_readonly,
    read_predictions,
)


def _rec(**overrides):
    base = {
        "experiment_id": "oe_v1_eval_test",
        "model_version": "v4-pace-1",
        "cohort": "CYBER_2K26",
        "split": "test",
        "source_game_id": "G1",
        "checkpoint_index": 3,
        "observation_timestamp": "2026-12-13T10:00:00Z",
        "predicted_peak_event": 0.72,
        "predicted_min_event": 0.31,
    }
    base.update(overrides)
    return base


def test_append_and_read_prediction(tmp_path):
    db = str(tmp_path / "ledger.db")
    pid = append_prediction(db, _rec(prediction_id="p1"))
    assert pid == "p1"
    rows = read_predictions(db, cohort="CYBER_2K26")
    assert len(rows) == 1
    assert rows[0]["prediction_id"] == "p1"
    assert rows[0]["predicted_peak_event"] == 0.72
    assert rows[0]["recorded_at_utc"]


def test_prediction_rows_are_immutable(tmp_path):
    db = str(tmp_path / "ledger.db")
    append_prediction(db, _rec(prediction_id="p1"))
    con = connect_ledger(db)
    with pytest.raises(sqlite3.DatabaseError):
        con.execute("UPDATE prediction_ledger SET predicted_peak_event=0.99")
    with pytest.raises(sqlite3.DatabaseError):
        con.execute("DELETE FROM prediction_ledger")
    con.close()
    assert read_predictions(db)[0]["predicted_peak_event"] == 0.72


def test_duplicate_prediction_id_rejected(tmp_path):
    db = str(tmp_path / "ledger.db")
    append_prediction(db, _rec(prediction_id="p1"))
    with pytest.raises(sqlite3.IntegrityError):
        append_prediction(db, _rec(prediction_id="p1"))


def test_missing_required_field_rejected(tmp_path):
    db = str(tmp_path / "ledger.db")
    rec = _rec()
    rec.pop("model_version")
    with pytest.raises(ValueError):
        append_prediction(db, rec)


def test_outcome_is_append_only_and_linked(tmp_path):
    db = str(tmp_path / "ledger.db")
    append_prediction(db, _rec(prediction_id="p1"))
    append_outcome(db, {
        "prediction_id": "p1",
        "settlement_status": "UNVERIFIED",
        "final_total": None,
    })
    con = connect_ledger_readonly(db)
    rows = [dict(r) for r in con.execute("SELECT * FROM prediction_outcomes")]
    con.close()
    assert len(rows) == 1
    assert rows[0]["prediction_id"] == "p1"
    assert rows[0]["settlement_status"] == "UNVERIFIED"

    w = connect_ledger(db)
    with pytest.raises(sqlite3.DatabaseError):
        w.execute("UPDATE prediction_outcomes SET settlement_status='VERIFIED'")
    with pytest.raises(sqlite3.DatabaseError):
        w.execute("DELETE FROM prediction_outcomes")
    w.close()


def test_outcome_requires_existing_prediction(tmp_path):
    db = str(tmp_path / "ledger.db")
    connect_ledger(db).close()
    with pytest.raises(sqlite3.IntegrityError):
        append_outcome(db, {
            "prediction_id": "does-not-exist",
            "settlement_status": "VERIFIED",
        })
