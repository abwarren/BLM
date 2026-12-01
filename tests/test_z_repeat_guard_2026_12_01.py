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


def test_registry_survives_a_restart(tmp_path, monkeypatch):
    """In memory alone the guard resets on every restart; the sidecar holds."""
    monkeypatch.setattr(live_z, "REPEAT_STATE_PATH", str(tmp_path / "z.json"))
    live_z.clear_repeat_state()
    live_z._REPEAT_LOADED = False
    for g in ("111", "222", "333"):
        assert live_z.is_repeated(4.988, g) is False

    # a restart: process memory gone, the sidecar still on disk
    live_z.clear_repeat_state()
    live_z._REPEAT_LOADED = False
    assert live_z.is_repeated(4.988, "444") is True
    # a DIFFERENT value is unaffected by the reload
    assert live_z.is_repeated(-1.25, "444") is False


def test_expired_entries_do_not_haunt_the_gate(tmp_path, monkeypatch):
    import json as _json
    path = tmp_path / "z.json"
    monkeypatch.setattr(live_z, "REPEAT_STATE_PATH", str(path))
    path.write_text(_json.dumps({"values": {"4.988": [4.988, 0.0]}}))
    live_z.clear_repeat_state()
    live_z._REPEAT_LOADED = False
    # timestamp 0 is far past the TTL, so it must not be loaded
    assert live_z.is_repeated(4.988, "555") is False


def test_degenerate_is_counted_for_health():
    live_z.clear_repeat_state()
    assert live_z.degenerate_stats()["degenerate"] == 0
    live_z.note_degenerate(4.988, "31439446")
    st = live_z.degenerate_stats()
    assert st["degenerate"] == 1
    assert st["last_z"] == pytest.approx(4.988)
    assert st["last_game"] == "31439446"
    assert st["last_at"]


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


ROW = {"proj_line": 210.5, "live_total_line": 208.0, "proj_final": 205.0,
       "classification": "BETUAL_NBA", "progress_pct": 80.0,
       "proj_period": "4th Quarter", "period_label": "4th Quarter",
       "captured_at": "2026-12-01T03:10:00Z", "source_game_id": "123"}


def test_slate_z_is_the_model_the_runtime_grades(monkeypatch):
    """The board must show the trajectory z the ladder uses, not a cousin."""
    from blm_v4.betting import slate as _slate, live_z as _lz
    seen = {}

    def fake_z_for(db, **kw):
        seen.update(kw)
        return {"z": 1.73}

    monkeypatch.setattr(_lz, "z_for", fake_z_for)
    out = _slate._z_block("/tmp/x.db", ROW)
    assert out["z"] == 1.73
    assert out["z_source"] == "live_trajectory"
    assert out["z_band"] == "STANDARD"
    assert seen["fair"] is False
    assert seen["period_label"] == "4th Quarter"


def test_slate_z_hides_a_copied_value_and_says_why(monkeypatch):
    from blm_v4.betting import slate as _slate, live_z as _lz
    monkeypatch.setattr(_lz, "z_for", lambda db, **kw: {"z": 4.988})
    monkeypatch.setattr(_lz, "is_degenerate", lambda z, g: True)
    out = _slate._z_block("/tmp/x.db", ROW)
    assert out["z"] is None
    assert out["z_reason"] == "DEGENERATE_Z"


def test_slate_z_says_when_there_is_no_projection(monkeypatch):
    from blm_v4.betting import slate as _slate, live_z as _lz
    monkeypatch.setattr(_lz, "z_for", lambda db, **kw: None)
    out = _slate._z_block("/tmp/x.db", ROW)
    assert out["z"] is None and out["z_reason"] == "NO_PROJECTION"


def test_health_probe_counts_the_guard(tmp_path):
    from blm_v4.monitoring.health import probe_z_guard

    db = tmp_path / "betting.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE bet_candidates (updated_at_utc TEXT, z_source TEXT)")
    conn.executemany(
        "INSERT INTO bet_candidates VALUES (?,?)",
        [("2026-12-01T03:10:00", "live_trajectory")] * 3 +
        [("2026-12-01T03:11:00", "degenerate")] * 2 +
        [("2026-12-01T03:12:00", "archive")] +
        [("2026-12-01T03:13:00", None)])
    conn.commit()
    conn.close()

    out = probe_z_guard(str(db))
    assert out["live_trajectory"] == 3
    assert out["degenerate"] == 2
    assert out["archive"] == 1
    assert out["other"] == 1
    assert out["total"] == 7
    assert out["error"] is None

    missing = probe_z_guard(str(tmp_path / "nope.db"))
    assert missing["error"] == "no_db"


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
