"""Independent validation tests for C-series final-score reconciliation."""
from __future__ import annotations

import csv
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRIGGERS = ROOT / "analysis/c_series_per_game_triggers_2026-12-30.csv"
RAW_DB = ROOT / "blm_pokerbet.db"
CLEAN_DB = ROOT / "blm_metrics_clean.db"


def _triggers():
    return list(csv.DictReader(TRIGGERS.open()))


def test_trigger_population_size_and_uniqueness():
    rows = _triggers()
    assert len(rows) == 281
    ids = [r["gid"] for r in rows]
    assert len(set(ids)) == 281


def test_raw_db_has_all_triggers_with_ok_status():
    rows = _triggers()
    conn = sqlite3.connect(f"file:{RAW_DB}?mode=ro", uri=True)
    conn.execute("PRAGMA query_only=ON")
    missing = 0
    bad_status = 0
    for r in rows:
        rr = conn.execute(
            "SELECT final_result_status FROM game_results WHERE source_game_id=?",
            (r["gid"],),
        ).fetchone()
        if rr is None:
            missing += 1
            continue
        if rr[0] != "OK":
            bad_status += 1
    conn.close()
    assert missing == 0, f"{missing} triggers missing from raw game_results"
    assert bad_status == 0, f"{bad_status} triggers not OK in raw game_results"


def test_raw_final_totals_non_null_and_match_classification():
    rows = _triggers()
    conn = sqlite3.connect(f"file:{RAW_DB}?mode=ro", uri=True)
    conn.execute("PRAGMA query_only=ON")
    nulls = 0
    mismatches = 0
    for r in rows:
        rr = conn.execute(
            "SELECT classification, final_total FROM game_results WHERE source_game_id=?",
            (r["gid"],),
        ).fetchone()
        if rr[1] is None:
            nulls += 1
        if rr[0] != r["provider"]:
            mismatches += 1
    conn.close()
    assert nulls == 0
    assert mismatches == 0


def test_clean_db_has_triggers_but_no_final_totals():
    rows = _triggers()
    conn = sqlite3.connect(f"file:{CLEAN_DB}?mode=ro", uri=True)
    conn.execute("PRAGMA query_only=ON")
    present = 0
    null_finals = 0
    for r in rows:
        rr = conn.execute(
            "SELECT final_total FROM clean_games WHERE source_game_id=?",
            (r["gid"],),
        ).fetchone()
        if rr is not None:
            present += 1
            if rr[0] is None:
                null_finals += 1
    conn.close()
    assert present == 281
    assert null_finals == 281


def test_raw_outcome_counts():
    """C2 raw-based outcome count should be 77 under / 34 over."""
    import csv as _csv
    rows = _triggers()
    conn = sqlite3.connect(f"file:{RAW_DB}?mode=ro", uri=True)
    conn.execute("PRAGMA query_only=ON")

    def status(r):
        rr = float(r["req_ratio"]) if r["req_ratio"] not in ("", None) else None
        rec = float(r["recent3_minus_act"]) if r["recent3_minus_act"] not in ("", None) else None
        q3 = float(r["q3_ratio"]) if r["q3_ratio"] not in ("", None) else None
        if rec is None:
            return "UNAVAILABLE"
        return "TRUE" if rec <= -0.5 else "FALSE"

    c2_triggers = [r for r in rows if status(r) == "TRUE"]
    assert len(c2_triggers) == 111
    under = 0
    over = 0
    for r in c2_triggers:
        ft = conn.execute(
            "SELECT final_total FROM game_results WHERE source_game_id=?",
            (r["gid"],),
        ).fetchone()[0]
        line = float(r["line"])
        if ft < line:
            under += 1
        elif ft > line:
            over += 1
    conn.close()
    assert under == 77, f"expected 77 under, got {under}"
    assert over == 34, f"expected 34 over, got {over}"


def test_conflict_count_raw_vs_shadow():
    rows = _triggers()
    conn = sqlite3.connect(f"file:{RAW_DB}?mode=ro", uri=True)
    conn.execute("PRAGMA query_only=ON")
    conflicts = 0
    for r in rows:
        shadow_ft = r["ft"]
        if shadow_ft in ("", None):
            continue
        rr = conn.execute(
            "SELECT final_total FROM game_results WHERE source_game_id=?",
            (r["gid"],),
        ).fetchone()
        if rr is None:
            continue
        if int(float(shadow_ft)) != int(rr[0]):
            conflicts += 1
    conn.close()
    assert conflicts == 16, f"expected 16 conflicts, got {conflicts}"


def test_clean_final_totals_by_classification():
    conn = sqlite3.connect(f"file:{CLEAN_DB}?mode=ro", uri=True)
    conn.execute("PRAGMA query_only=ON")
    counts = dict(conn.execute(
        "SELECT classification, COUNT(*) FROM clean_games "
        "WHERE final_total IS NOT NULL GROUP BY classification",
    ).fetchall())
    conn.close()
    assert counts.get("BETUAL_NBA") == 21
    assert counts.get("CYBER_2K26") == 143