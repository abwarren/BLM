"""BLM LEDGER STEP 1 — the merged read model (directive 2026-11-23).

One row per ``(game_id, checkpoint)`` with four separately labelled blocks, and
the three truth rules that the live page violated:

    R3a  a verdict exists only for a VERIFIED final (game_results OK) — no
         observation fallback, so a game with no result row has
         ``final_total: null`` and verdict PENDING (game 31620086, which the
         old page showed as "Final 235.0")
    R3b  confirmed only with a provider receipt — SUBMITTED stays
         ``confirmed: false``
    R3c  ``ended_at`` comes from the result row (or the last observation) and
         is null when unknown — never a duration counted from now

Everything runs against three synthetic stores in ``tmp_path`` (poker, clean,
betting) because this clone has no production database: the stage box's
``blm_pokerbet.db`` is absent, and the directive makes prod read-only and asks
for the read-only path rather than an assumption.  Each requirement keeps its
LD0x name so the evidence lines up with the directive.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import sqlite3
import statistics
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from blm_v4 import ledger as ledger_mod
from blm_v4 import api as v4api
from blm_v4.betting.store import SCHEMA as BETTING_SCHEMA
from blm_v4.clean_metrics import _SCHEMA as CLEAN_SCHEMA
from blm_v4.result_reconciler import SCHEMA as RECON_SCHEMA
from blm_v4.scorecard import SCORECARD_SCHEMA
from blm_v4.storage import _SCHEMA as POKER_SCHEMA

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
DASH_STATIC = REPO / "blm_v4" / "dashboard" / "static"

NOW = datetime.now(timezone.utc).replace(microsecond=0)
UNTIL = NOW.strftime("%Y-%m-%dT%H:%M:%SZ")
BASE_COMMIT = "196aaa5"          # the commit before this work (LD08)


# ══════════════════════════════════════════════════════════════════════
# FIXTURE — three stores, the directive's sampled games + the edge rows
# ══════════════════════════════════════════════════════════════════════

def _ts(minutes_ago: float) -> str:
    return (NOW - timedelta(minutes=minutes_ago)).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ")


def _exec(conn: sqlite3.Connection, ddl: str) -> None:
    conn.executescript(ddl)


def _ensure_col(conn: sqlite3.Connection, table: str, col: str,
                decl: str = "TEXT") -> None:
    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    if col not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")


def _seed(poker: Path, clean: Path, betting: Path) -> dict:
    pconn = sqlite3.connect(poker)
    _exec(pconn, POKER_SCHEMA)
    _exec(pconn, SCORECARD_SCHEMA)
    _exec(pconn, RECON_SCHEMA)
    # the live schema adds this by migration at startup (scorecard, reconcile)
    _ensure_col(pconn, "game_results", "result_source")

    cconn = sqlite3.connect(clean)
    _exec(cconn, CLEAN_SCHEMA)

    bconn = sqlite3.connect(betting)
    _exec(bconn, BETTING_SCHEMA)
    _ensure_col(bconn, "bet_candidates", "dedupe_key", "TEXT")
    _ensure_col(bconn, "bet_candidates", "checkpoint")

    # ── (game, checkpoint) sources ────────────────────────────────────
    # GAMES: (id, line@trigger, final or None, result_ok?)
    games = [
        # the directive's four sampled games
        ("31660130", 164.5, 169, True),
        ("31658913", 212.5, 218, True),
        ("31621694", 214.5, 215, True),
        ("31620086", 225.5, None, False),   # no game_results row at all
        # execution states
        ("31650001", 190.5, None, False),   # SUBMITTED, no receipt
        ("31650002", 195.5, 181, True),     # receipted (PLACED)
    ]
    # 31650003 never reaches 75% → must produce NO row
    games.append(("31650003", 200.5, None, False))

    for i, (gid, line, final, ok) in enumerate(games):
        pconn.execute(
            """INSERT INTO games (id, source, source_game_id, competition_slug,
                   competition, game_family, classification, home_team,
                   away_team, status, first_seen_at, last_seen_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (i + 1, "PokerBet", gid, "betual-nba", "NBA", "basketball",
             "BETUAL_NBA", f"Home {gid}", f"Away {gid}", "ended",
             _ts(180), _ts(30)))
        # 75% boundary: 4th quarter, 10:00 left of a 10-minute quarter → 0.75
        rows = []
        if gid != "31650003":
            rows = [("Q1", 1, "10:00", 10, 12, line),
                    ("Q4", 4, "10:00", 78, 88, line)]
        else:
            rows = [("Q1", 1, "10:00", 10, 12, line)]
        for label, q, clock, h, a, tl in rows:
            pconn.execute(
                """INSERT INTO snapshots (game_id, source_game_id,
                       classification, captured_at, home_score, away_score,
                       period_label, quarter, clock, game_status, total_line)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (i + 1, gid, "BETUAL_NBA", _ts(120 - q * 10), h, a, label,
                 q, clock, "ended" if q == 4 else "live", tl))
        # terminal observation for 31620086: 235 total, and NO result row.
        # The ledger must never surface this as a "Final".
        if gid == "31620086":
            pconn.execute(
                """INSERT INTO snapshots (game_id, source_game_id,
                       classification, captured_at, home_score, away_score,
                       period_label, quarter, clock, game_status, total_line)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (i + 1, gid, "BETUAL_NBA", _ts(20), 118, 117, "Q4", 4,
                 "00:00", "ended", 225.5))
        if ok:
            pconn.execute(
                """INSERT INTO game_results (source_game_id, classification,
                       final_home, final_away, final_total, result_at,
                       final_result_status, result_source)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (gid, "BETUAL_NBA", final // 2, final - final // 2, final,
                 _ts(25), "OK", "RESULTS_PAGE"))
        # the canonical trigger-line store: the line in force at the boundary
        # is the one captured AT OR BEFORE it (here: 74.9%), and a later
        # capture (80%) carries a different value — the frozen line must be
        # the former, matching under_outcome.trigger_observation
        for j, (pct, pline) in enumerate([(50.0, line + 2.0),
                                          (74.9, line),
                                          (80.0, line + 2.0)]):
            cconn.execute(
                """INSERT INTO clean_projections (observation_id,
                       model_version, source_game_id, classification,
                       captured_at, progress_pct, live_total_line,
                       required_pts_per_min, actual_pts_per_min,
                       current_total_points, terminal, status, computed_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (i * 10 + j + 1, "v4-pace-1", gid, "BETUAL_NBA",
                 _ts(120 - j), pct, pline, 4.65, 3.10, 166, 0, "VALID",
                 _ts(120 - j)))

    # ── qualification + execution fixtures ───────────────────────────
    bconn.execute(
        """INSERT INTO bet_candidates (dedupe_key, at_utc, day_utc, game_id,
               checkpoint, line, price, progress_pct, required_pace,
               actual_pace, pace_ratio, total_points, attempt, outcome,
               reason, execution_id, updated_at_utc)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        ("31650001:75:0", _ts(40), NOW.strftime("%Y-%m-%d"), "31650001",
         "75", 190.5, 1.80, 76.0, 4.65, 3.10, 1.05, 166, 0, "PLACED",
         None, "bet-sub-1", _ts(40)))
    bconn.execute(
        """INSERT INTO bet_candidates (dedupe_key, at_utc, day_utc, game_id,
               checkpoint, line, price, progress_pct, required_pace,
               actual_pace, pace_ratio, total_points, attempt, outcome,
               reason, updated_at_utc)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        ("31650001:80:0", _ts(35), NOW.strftime("%Y-%m-%d"), "31650001",
         "75", 190.5, 1.80, 81.0, 4.10, 3.00, 0.95, 170, 0, "NOT_PLACED",
         "autobet_gate:pace_below_margin", _ts(35)))
    bconn.execute(
        """INSERT INTO bet_candidates (dedupe_key, at_utc, day_utc, game_id,
               checkpoint, line, price, progress_pct, required_pace,
               actual_pace, pace_ratio, total_points, attempt, outcome,
               reason, execution_id, updated_at_utc)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        ("31650002:75:0", _ts(40), NOW.strftime("%Y-%m-%d"), "31650002",
         "75", 195.5, 1.90, 75.5, 4.80, 3.20, 1.08, 168, 0, "PLACED",
         None, "bet-placed-1", _ts(40)))

    execs = [
        # (execution_id, key, game, checkpoint, status, provider_ref)
        ("bet-sub-1", "auto:31650001:75:0", "31650001", "75", "SUBMITTED",
         None),
        ("bet-placed-1", "auto:31650002:75:0", "31650002", "75", "ACCEPTED",
         "PB-9911"),
    ]
    for eid, idem, gid, cp, status, ref in execs:
        bconn.execute(
            """INSERT INTO bet_executions (execution_id, idempotency_key,
                   game_id, alert_id, checkpoint, selection, triggered_line,
                   price, stake_amount, status, provider_ref,
                   requested_at_utc, day_utc)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (eid, idem, gid, f"{gid}|75", cp, "UNDER", 190.5, 1.80, 40.0,
             status, ref, _ts(38), NOW.strftime("%Y-%m-%d")))
    bconn.execute(
        """INSERT INTO bet_audit (execution_id, idempotency_key, event,
               reason, details, at_utc)
           VALUES (?,?,?,?,?,?)""",
        ("bet-sub-1", "auto:31650001:75:0", "submit_attempt", None,
         json.dumps({"balance_before": 1234.5, "currency": "ZAR"}),
         _ts(38)))

    # unresolved cause for 31650001: the page never answered
    pconn.execute(
        """INSERT INTO result_reconciliation_state (source_game_id,
               classification, outcome, attempt, updated_at)
           VALUES (?,?,?,?,?)""",
        ("31650001", "BETUAL_NBA", "FAILED_ATTEMPT", 1, _ts(10)))
    pconn.execute(
        """INSERT INTO result_reconciliation (source_game_id, classification,
               attempt, outcome, checks_json, fetched_at)
           VALUES (?,?,?,?,?,?)""",
        ("31650001", "BETUAL_NBA", 1, "FAILED_ATTEMPT",
         json.dumps({"fetch_failed": True}), _ts(10)))

    for conn in (pconn, cconn, bconn):
        conn.commit()
        conn.close()
    return {"poker": poker, "clean": clean, "betting": betting}


@pytest.fixture()
def stores(tmp_path, monkeypatch):
    paths = {
        "poker": tmp_path / "blm_pokerbet.db",
        "clean": tmp_path / "blm_metrics_clean.db",
        "betting": tmp_path / "blm_betting.db",
    }
    _seed(paths["poker"], paths["clean"], paths["betting"])
    monkeypatch.setenv("BLM_POKERBET_DB", str(paths["poker"]))
    monkeypatch.setenv("BLM_CLEAN_DB", str(paths["clean"]))
    monkeypatch.setenv("BETTING_DB_PATH", str(paths["betting"]))
    monkeypatch.setenv("BLM_PACE_REF_WORKER", "0")
    return paths


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(v4api.router)
    return TestClient(app)


def _ledger(stores, **params) -> dict:
    params.setdefault("until", UNTIL)
    return _client().get(f"/api/v4/ledger?{urlencode(params)}").json()


def _find(body: dict, gid: str, cp="75") -> dict:
    for row in body["rows"]:
        if row["key"]["game_id"] == gid and str(row["key"]["checkpoint"]) == str(cp):
            return row
    raise AssertionError(f"no ledger row for {gid}/{cp}: "
                         f"{[(r['key']) for r in body['rows']]}")


# ══════════════════════════════════════════════════════════════════════
# LD01_KEYS — one row per (game, checkpoint), no orphans
# ══════════════════════════════════════════════════════════════════════

def test_LD01_KEYS_unique_keys_and_no_orphans(stores):
    body = _ledger(stores, window=24, limit=200)
    keys = [(r["key"]["game_id"], r["key"]["checkpoint"])
            for r in body["rows"]]
    assert keys, "fixture produced no ledger rows"
    assert len(keys) == len(set(keys)), f"duplicate keys: {keys}"
    assert all(r["alert"]["trigger_at"] for r in body["rows"])
    # the two checkpoint identities, nothing else
    assert {k[1] for k in keys} <= {75, "Q3_BREAK"}
    # a game that never reached 75% produces NO row (no row without a trigger)
    assert "31650003" not in {k[0] for k in keys}
    # one game can (and does) carry both checkpoints
    assert {k[1] for k in keys if k[0] == "31660130"} == {75, "Q3_BREAK"}


# ══════════════════════════════════════════════════════════════════════
# LD02_CONTRACT — four labelled blocks, provenance for cloned rows
# ══════════════════════════════════════════════════════════════════════

def test_LD02_CONTRACT_blocks_and_provenance(stores):
    body = _ledger(stores, window=24, limit=200)
    for row in body["rows"]:
        for block in ("alert", "qualify", "execution", "result"):
            assert block in row, (block, row["key"])
        assert set(row) >= {"key", "game", "alert", "qualify", "execution",
                            "result", "provenance"}
        assert row["alert"]["trigger_at"]
        assert row["provenance"]["trigger_captured_at"]
        if row["execution"]["execution_id"]:
            assert row["provenance"]["execution_row"] is not None
        if row["result"]["status"]:
            assert row["provenance"]["result_row"] is not None
    # the frozen line is a number for a triggered row, never a string
    assert isinstance(_find(body, "31660130")["alert"]["frozen_line"], float)


# ══════════════════════════════════════════════════════════════════════
# LD03_TRUTH — the three verdicts, and the phantom final that is now absent
# ══════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("gid", ["31660130", "31658913", "31621694"])
def test_LD03_TRUTH_settled_rows_are_over(stores, gid):
    row = _find(_ledger(stores, window=24, limit=200), gid)
    assert row["result"]["final_total"] > row["alert"]["frozen_line"]
    assert row["result"]["verdict"] == "OVER"


def test_LD03_TRUTH_no_result_row_means_no_final(stores):
    """31620086 has a 235 terminal observation and no game_results row.

    The old page printed "Final 235.0".  The ledger reports the absence: final
    null, verdict PENDING — and the number does not appear anywhere in the
    result block.
    """
    row = _find(_ledger(stores, window=24, limit=200), "31620086")
    assert row["result"]["final_total"] is None
    assert row["result"]["verdict"] == "PENDING"
    assert row["result"]["status"] is None
    assert "235" not in json.dumps(row["result"])


def test_LD03_TRUTH_submitted_is_not_placed(stores):
    sub = _find(_ledger(stores, window=24, limit=200), "31650001")
    assert sub["execution"]["status"] == "SUBMITTED"
    assert sub["execution"]["confirmed"] is False
    assert sub["execution"]["receipt"] is None
    # the gate row that PRODUCED the submission is the one reported — a later
    # re-evaluation that refused the same key must not say "not qualified"
    # beside a bet the gate qualified
    assert sub["qualify"]["ok"] is True
    assert sub["qualify"]["gates"]["outcome"] == "PLACED"
    assert "SUBMITTED" in sub["state_strip"]
    placed = _find(_ledger(stores, window=24, limit=200), "31650002")
    assert placed["execution"]["confirmed"] is True
    assert placed["execution"]["receipt"] == "PB-9911"


def test_LD03_TRUTH_ended_at_is_never_invented(stores):
    body = _ledger(stores, window=24, limit=200)
    for row in body["rows"]:
        ended = row["result"]["ended_at"]
        if ended is not None:               # when known it is a real stamp
            assert re.match(r"^\d{4}-\d{2}-\d{2}T", ended), ended


# ══════════════════════════════════════════════════════════════════════
# LD04_FILTERS — stable across calls and across pages, no duplicates
# ══════════════════════════════════════════════════════════════════════

def test_LD04_FILTERS_pagination_is_stable_and_complete(stores):
    full = _ledger(stores, window=24, limit=200)
    again = _ledger(stores, window=24, limit=200)
    assert json.dumps(full["rows"], sort_keys=True) == \
        json.dumps(again["rows"], sort_keys=True)

    seen, cursor, pages = [], None, 0
    while True:
        params = {"window": 24, "limit": 2}
        if cursor:
            params["cursor"] = cursor
        page = _ledger(stores, **params)
        pages += 1
        seen.extend((r["key"]["game_id"], r["key"]["checkpoint"])
                    for r in page["rows"])
        cursor = page["pagination"]["next_cursor"]
        if not cursor or pages > 20:
            break
    assert len(seen) == len(set(seen)), "a row appeared on two pages"
    assert sorted((str(a), str(b)) for a, b in seen) == sorted(
        (str(r["key"]["game_id"]), str(r["key"]["checkpoint"]))
        for r in full["rows"])


@pytest.mark.parametrize("state", ["qualified", "unconfirmed", "settled",
                                   "unresolved", "triggered"])
def test_LD04_FILTERS_state_filters_return_consistent_rows(stores, state):
    body = _ledger(stores, window=24, state=state, limit=200)
    for row in body["rows"]:
        if state == "qualified":
            assert row["qualify"]["ok"] is True
        elif state == "unconfirmed":
            assert row["execution"]["execution_id"]
            assert row["execution"]["confirmed"] is False
        elif state == "settled":
            assert row["result"]["verdict"] != "PENDING"
        elif state == "unresolved":
            assert row["result"]["verdict"] == "PENDING"
    assert body["filters"]["state"] == state


# ══════════════════════════════════════════════════════════════════════
# LD05_PERF — the projection lookup is an index seek, not a scan
# ══════════════════════════════════════════════════════════════════════

def test_LD05_PERF_trigger_lookup_uses_the_index(stores):
    conn = sqlite3.connect(f"file:{stores['clean']}?mode=ro", uri=True)
    try:
        plan = conn.execute(
            """EXPLAIN QUERY PLAN
               SELECT p.id, p.live_total_line FROM clean_projections p
               LEFT JOIN clean_observations o ON o.id = p.observation_id
               WHERE p.source_game_id = ?""", ("31660130",)).fetchall()
    finally:
        conn.close()
    text = " ".join(str(r[-1]) for r in plan)
    assert "idx_clean_proj_game_ts" in text, text
    assert "SCAN clean_projections" not in text, text


def _bulk_games(paths: dict, count: int) -> None:
    """Append ``count`` triggered games so the payload budget can be measured
    at the page size the directive names (200 rows)."""
    conn = sqlite3.connect(paths["poker"])
    cconn = sqlite3.connect(paths["clean"])
    try:
        for i in range(count):
            gid = f"9{i:07d}"
            conn.execute(
                """INSERT INTO games (id, source, source_game_id,
                       competition_slug, competition, game_family,
                       classification, home_team, away_team, status,
                       first_seen_at, last_seen_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (1000 + i, "PokerBet", gid, "betual-nba", "NBA",
                 "basketball", "BETUAL_NBA", f"H{i}", f"A{i}", "live",
                 _ts(180), _ts(30)))
            conn.execute(
                """INSERT INTO snapshots (game_id, source_game_id,
                       classification, captured_at, home_score, away_score,
                       period_label, quarter, clock, game_status, total_line)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (1000 + i, gid, "BETUAL_NBA", _ts(40), 70, 80, "Q4", 4,
                 "10:00", "ended", 180.5))
            cconn.execute(
                """INSERT INTO clean_projections (observation_id,
                       model_version, source_game_id, classification,
                       captured_at, progress_pct, live_total_line,
                       required_pts_per_min, actual_pts_per_min,
                       current_total_points, terminal, status, computed_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (50000 + i, "v4-pace-1", gid, "BETUAL_NBA", _ts(41), 74.9,
                 180.5, 4.65, 3.10, 150, 0, "VALID", _ts(41)))
        conn.commit()
        cconn.commit()
    finally:
        conn.close()
        cconn.close()


def test_LD05_PERF_payload_budget_at_the_page_size(stores):
    """200 rows must fit the directive's 250 KB list budget."""
    _bulk_games(stores, 200)
    res = _client().get(
        f"/api/v4/ledger?{urlencode({'window': 24, 'limit': 200, 'until': UNTIL})}")
    assert res.status_code == 200
    body = res.json()
    assert body["pagination"]["returned"] == 200, body["pagination"]
    size = len(res.content)
    print(f"LD05 payload {size} bytes for {body['pagination']['returned']} rows")
    assert size <= 250 * 1024, f"{size} bytes exceeds the 250 KB budget"


def test_LD05_PERF_reports_latency_on_the_fixture(stores):
    """20 sequential calls.  The fixture is not the one-week prod slice, so the
    numbers are a *floor*, not the directive's p95 claim — see the report."""
    times = []
    client = _client()
    for _ in range(20):
        t0 = time.perf_counter()
        r = client.get(f"/api/v4/ledger?{urlencode({'window': 24, 'until': UNTIL})}")
        times.append((time.perf_counter() - t0) * 1000.0)
        assert r.status_code == 200
    times.sort()
    p50 = statistics.median(times)
    p95 = times[int(math.ceil(0.95 * len(times))) - 1]
    print(f"LD05 fixture p50={p50:.1f}ms p95={p95:.1f}ms n={len(times)}")
    assert p95 < 300.0, f"p95 {p95:.1f}ms"


# ══════════════════════════════════════════════════════════════════════
# LD06_DETAIL — evidence, cause, no receipt for a submission
# ══════════════════════════════════════════════════════════════════════

def test_LD06_DETAIL_unresolved_returns_the_cause(stores):
    d = _client().get("/api/v4/ledger/31650001/75").json()
    assert d["result"]["verdict"] == "PENDING"
    assert d["result"]["reconciliation_cause"] == "fetch_failed"
    assert d["evidence"]["reconciliation"]["checks"] == {"fetch_failed": True}


def test_LD06_DETAIL_submitted_has_balance_evidence_and_no_receipt(stores):
    d = _client().get("/api/v4/ledger/31650001/75").json()
    assert d["execution"]["confirmed"] is False
    assert d["execution"]["receipt"] is None
    audit = d["evidence"]["execution_audit"]
    assert audit and audit[0]["event"] == "submit_attempt"
    assert audit[0]["details"]["balance_before"] == 1234.5


def test_LD06_DETAIL_unknown_key_is_404(stores):
    assert _client().get("/api/v4/ledger/nope/75").status_code == 404


def test_LD06_EMPTY_STORES_return_an_empty_ledger(tmp_path, monkeypatch):
    """No stores at all (a fresh box): an empty ledger, never a 500."""
    monkeypatch.setenv("BLM_POKERBET_DB", str(tmp_path / "absent.db"))
    monkeypatch.setenv("BLM_CLEAN_DB", str(tmp_path / "absent_clean.db"))
    monkeypatch.setenv("BETTING_DB_PATH", str(tmp_path / "absent_bet.db"))
    res = _client().get("/api/v4/ledger?window=24")
    assert res.status_code == 200
    assert res.json()["rows"] == []


# ══════════════════════════════════════════════════════════════════════
# LD07_PAGE — the page reads only the ledger, and derives nothing
# ══════════════════════════════════════════════════════════════════════

def test_LD07_PAGE_reads_only_the_two_ledger_endpoints():
    js = (DASH_STATIC / "ledger.js").read_text(encoding="utf-8")
    urls = set(re.findall(r'"(/api/[^"$]*)"', js))
    assert urls == {"/api/v4/ledger"}, urls
    # the detail request is built from the same base and nothing else
    assert js.count("API_LEDGER") >= 2
    assert "/api/v4/live" not in js and "alert-outcomes" not in js
    # and no second base path that could reach another surface
    assert js.count("fetch(") == 2, js.count("fetch(")


def test_LD07_PAGE_never_recomputes_a_verdict_or_a_final():
    js = (DASH_STATIC / "ledger.js").read_text(encoding="utf-8")
    # no comparison of a final against a line anywhere in the page
    assert not re.search(r"final_total\s*[<>]", js)
    assert not re.search(r"frozen_line\s*[<>]", js)
    assert not re.search(r"result\.verdict\s*=", js)


def test_LD07_PAGE_is_served_from_the_static_bundle():
    html = (DASH_STATIC / "ledger.html").read_text(encoding="utf-8")
    assert "/static/ledger.js" in html and "/static/ledger.css" in html
    for column in ("Frozen line", "Strength", "Qualified", "Final", "Verdict"):
        assert column in html


# ══════════════════════════════════════════════════════════════════════
# LD08_COMPAT — nothing that existed was edited
# ══════════════════════════════════════════════════════════════════════

def test_LD08_COMPAT_existing_endpoints_are_untouched(stores):
    """api.py == baseline + the inserted ledger block, byte for byte.

    Stronger than a golden-response diff and reproducible without a prod DB:
    excising exactly the region this work added must reproduce the file as it
    stood at the commit before the work, so no existing handler, import or
    response shape can have moved.
    """
    baseline = subprocess.run(
        ["git", "show", f"{BASE_COMMIT}:blm_v4/api.py"],
        cwd=str(REPO), capture_output=True, text=True, check=True).stdout
    current = (REPO / "blm_v4" / "api.py").read_text(encoding="utf-8")
    start = current.index("# ── BLM LEDGER STEP 1")
    end = current.index('@router.get("/trends")')
    assert current[:start] + current[end:] == baseline


# ══════════════════════════════════════════════════════════════════════
# LD09_AGREE — the merged row agrees with the legacy surfaces
# ══════════════════════════════════════════════════════════════════════

def test_LD09_AGREE_with_the_legacy_sources(stores):
    """The three comparable fields, compared against the legacy writers'
    own tables: alert.frozen_line vs under_outcome.trigger_observation,
    execution.status vs bet_executions, result.final_total vs game_results.

    The legacy *endpoints* themselves need the full /live and /alert-outcomes
    pipelines (projector rows, snapshots, workers); their underlying stores are
    the authority those endpoints read, so the check is against those.  On the
    stage DB the same comparison should be run against the endpoints — see the
    report for the two keys that need the prod path.
    """
    from blm_v4.live_analytics.under_outcome import trigger_market_total

    body = _ledger(stores, window=24, limit=200)
    poker = sqlite3.connect(f"file:{stores['poker']}?mode=ro", uri=True)
    betting = sqlite3.connect(f"file:{stores['betting']}?mode=ro", uri=True)
    checked = 0
    for row in body["rows"]:
        gid = row["key"]["game_id"]
        cur = poker.execute(
            "SELECT source_game_id, captured_at, home_score, away_score, "
            "period_label, quarter, clock, game_status, total_line, "
            "classification FROM snapshots WHERE source_game_id = ? "
            "ORDER BY captured_at", (gid,))
        cols = [c[0] for c in cur.description]
        srows = [dict(zip(cols, r)) for r in cur.fetchall()]
        legacy_line = trigger_market_total(srows, 75, "BETUAL_NBA")
        assert row["alert"]["frozen_line"] == legacy_line, (gid, row, legacy_line)
        # execution
        ex = betting.execute(
            "SELECT status FROM bet_executions WHERE game_id = ? "
            "AND checkpoint = ?", (gid, str(row["key"]["checkpoint"])))
        if row["execution"]["execution_id"]:
            legacy_status = ex.fetchone()[0]
            assert row["execution"]["status"] == legacy_status.upper(), gid
        # result
        gr = poker.execute(
            "SELECT final_total FROM game_results WHERE source_game_id = ? "
            "AND final_result_status = 'OK'", (gid,)).fetchone()
        if gr is None:
            assert row["result"]["final_total"] is None, gid
        else:
            assert row["result"]["final_total"] == int(gr[0]), gid
        checked += 1
    poker.close()
    betting.close()
    assert checked == len(body["rows"]) > 0
