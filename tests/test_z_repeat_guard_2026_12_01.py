"""A z that is not per-game must never qualify a cohort.

Measured 2026-12-01: 1,413 of 1,573 ``bet_candidates`` rows carried the single
value ``4.988`` -- one game's 2026-11-02 snapshot -- with no ``z_source``.  It
cleared every floor in the system (Z1+ > 1, Z2+ > 2, Z2+TC-X > 2), so the z
gate silently stopped gating while looking like it was on.

These tests pin the invariant: a bucket-standardised z is a continuous
quantity, so the same exact value serving many different games is a copied
value, and a copied value is ``None`` with a reason -- never a number.
"""
from __future__ import annotations

import sqlite3

import pytest

from blm_v4.betting import live_z, z_cohort
from blm_v4.betting.store import BettingStore as Store


@pytest.fixture(autouse=True)
def _clean_registry():
    live_z.clear_repeat_state()
    yield
    live_z.clear_repeat_state()


# ── the guard itself ────────────────────────────────────────────────────
def test_same_game_may_reread_its_own_z():
    for _ in range(50):
        assert live_z.is_repeated(4.988, "31439446") is False


def test_a_value_serving_many_games_is_rejected():
    assert live_z.is_repeated(4.988, "111") is False
    assert live_z.is_repeated(4.988, "222") is False
    assert live_z.is_repeated(4.988, "333") is False
    # fourth distinct game: by now the value is demonstrably not per-game
    assert live_z.is_repeated(4.988, "444") is True


def test_distinct_values_are_never_rejected():
    for i in range(200):
        assert live_z.is_repeated(1.0 + i / 1000.0, f"game{i}") is False


def test_limit_is_configurable(monkeypatch):
    monkeypatch.setattr(live_z, "Z_REPEAT_LIMIT", 1)
    live_z.clear_repeat_state()
    assert live_z.is_repeated(-0.5, "a") is False
    assert live_z.is_repeated(-0.5, "b") is True


def test_none_is_never_rejected():
    assert live_z.is_repeated(None, "a") is False


# ── the stored-z path ───────────────────────────────────────────────────
def _metrics_db(path, rows):
    conn = sqlite3.connect(path)
    conn.execute(
        """CREATE TABLE deviation_residuals (
               id INTEGER PRIMARY KEY,
               source_game_id TEXT, captured_at TEXT, z_score REAL)""")
    conn.executemany(
        "INSERT INTO deviation_residuals (id, source_game_id, captured_at, z_score)"
        " VALUES (?,?,?,?)", rows)
    conn.commit()
    conn.close()


def test_stored_z_for_many_games_stops_qualifying(tmp_path):
    db = tmp_path / "metrics.db"
    games = ["111", "222", "333", "444", "555"]
    _metrics_db(db, [(i + 1, g, "2026-11-02T22:21:39Z", 4.988)
                     for i, g in enumerate(games)])
    conn = sqlite3.connect(db)
    results = [z_cohort._stored_z(conn, g) for g in games]
    conn.close()

    assert [r["z"] for r in results[:3]] == [4.988] * 3
    assert results[3]["z"] is None
    assert results[3]["reason"] == z_cohort.DEGENERATE_Z
    assert results[4]["z"] is None
    assert results[4]["reason"] == z_cohort.DEGENERATE_Z


def test_stored_z_single_game_is_unaffected(tmp_path):
    db = tmp_path / "metrics.db"
    _metrics_db(db, [(1, "7001", "2026-11-20T10:00:00Z", -1.234)])
    conn = sqlite3.connect(db)
    out = z_cohort._stored_z(conn, "7001")
    conn.close()
    assert out["z"] == pytest.approx(-1.234)
    assert out["reason"] is None


# ── provenance on the ledger row ────────────────────────────────────────
def test_candidate_row_records_z_source(tmp_path):
    store = Store(str(tmp_path / "betting.db"))
    store.record_candidate(dict(
        dedupe_key="g1:50:0", game_id="g1", line=210.5, price=1.75,
        progress_pct=50.0, outcome="NOT_PLACED", z_score=1.87,
        z_source="live_fair", z_band="Z1"))
    row = sqlite3.connect(str(tmp_path / "betting.db")).execute(
        "SELECT z_score, z_source FROM bet_candidates WHERE dedupe_key='g1:50:0'"
    ).fetchone()
    assert row == (1.87, "live_fair")


def test_refresh_does_not_erase_a_recorded_source(tmp_path):
    store = Store(str(tmp_path / "betting.db"))
    base = dict(dedupe_key="g2:50:0", game_id="g2", line=200.0, price=1.70,
                progress_pct=50.0, outcome="NOT_PLACED", z_score=2.10,
                z_source="live_fair")
    store.record_candidate(base)
    store.record_candidate(dict(base, z_score=None, z_source=None))
    row = sqlite3.connect(str(tmp_path / "betting.db")).execute(
        "SELECT z_score, z_source FROM bet_candidates WHERE dedupe_key='g2:50:0'"
    ).fetchone()
    assert row == (2.10, "live_fair")
