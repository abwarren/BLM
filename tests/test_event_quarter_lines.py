"""Event-view quarter-total line collection (collection-only).

Covers the quarter-total section parser and the collector's event-view
persistence path added because the eu-swarm feed omits Q4 QuarterTotal
for most Cyber games.
"""
import json
import types

from blm_v4.event_parser import parse_event_view, parse_quarter_totals
from blm_v4.collector import PokerBetCollector
from blm_v4.models import PokerBetGame
from blm_v4.storage import PokerBetStore


EVENT_TEXT = """Cyber Basketball. 2K26 Matches
4th Quarter
09:46'
Oklahoma City Thunder Cyber
San Antonio Spurs Cyber
100 : 73, (32:22), (28:23), (33:22), (7:6) 09:46
Total Points
Over Under
216.5 1.70 2.02
1st Quarter Total Points
Over Under
54.5 1.70 2.02
55.5 1.90 1.80
4th Quarter Total Points
Over Under
50.5 1.75 1.95
51.5 1.80 1.90
Oklahoma City Thunder Cyber Total Points
Over Under
121.5 1.75 1.95"""


def test_event_parser_reads_quarter_total_sections():
    parsed = parse_event_view(EVENT_TEXT)
    q = parsed["quarters"]
    assert set(q) == {"Q1", "Q4"}
    assert q["Q1"]["market_name"] == "1st Quarter Total Points"
    assert q["Q1"]["first_line"] == 55.5
    assert q["Q1"]["ladder"][0]["line"] == 54.5
    assert len(q["Q1"]["ladder"]) == 2
    assert q["Q4"]["market_name"] == "4th Quarter Total Points"
    # ``first_line`` carries the selected line (same policy as the game total)
    assert q["Q4"]["first_line"] == 51.5
    assert q["Q4"]["ladder"][0]["line"] == 50.5
    assert (q["Q4"]["selected_side"], q["Q4"]["selected_price"]) == (
        "OVER", 1.80)
    # A quarter header must never be captured as a team total.
    assert "1st Quarter" not in parsed["team_totals"]
    assert "4th Quarter" not in parsed["team_totals"]
    assert json.loads(parsed["markets_json"])["quarters"]["Q4"]["first_line"] == 51.5


def test_parse_quarter_totals_reads_quarter_tab_text_only():
    q = parse_quarter_totals(EVENT_TEXT)
    assert sorted(q) == ["Q1", "Q4"]
    assert q["Q4"]["first_line"] == 51.5


def test_parse_quarter_totals_empty_without_quarter_sections():
    assert parse_quarter_totals("Total Points\nOver Under\n220.5 1.90 1.90") == {}


def test_read_quarters_tab_text_clicks_and_reads():
    calls = []

    class Page:
        def evaluate(self, js):
            calls.append("evaluate")
            return True

        def wait_for_timeout(self, ms):
            calls.append(("wait", ms))

        def inner_text(self, selector, timeout=0):
            calls.append(("inner_text", selector))
            return EVENT_TEXT

    stub = types.SimpleNamespace(
        _QUARTERS_TAB_JS=PokerBetCollector._QUARTERS_TAB_JS,
        _QUARTERS_TAB_WAIT_MS=0)
    assert PokerBetCollector._read_quarters_tab_text(stub, Page()) == EVENT_TEXT
    assert calls[0] == "evaluate"
    assert calls[1][0] == "wait"
    assert calls[2][0] == "inner_text"


def test_read_quarters_tab_text_fails_soft_without_tab_or_on_error():
    class NoTab:
        def evaluate(self, js):
            return False

    class Broken:
        def evaluate(self, js):
            raise RuntimeError("page closed")

    stub = types.SimpleNamespace(
        _QUARTERS_TAB_JS=PokerBetCollector._QUARTERS_TAB_JS,
        _QUARTERS_TAB_WAIT_MS=0)
    assert PokerBetCollector._read_quarters_tab_text(stub, NoTab()) is None
    assert PokerBetCollector._read_quarters_tab_text(stub, Broken()) is None
    assert PokerBetCollector._read_quarters_tab_text(stub, None) is None


def test_record_event_quarter_lines_persists_q4_rows(tmp_path):
    store = PokerBetStore(str(tmp_path / "q.db"))
    game = PokerBetGame(source_game_id="31947656",
                        classification="CYBER_2K26",
                        competition="Cyber Basketball 2K26")
    db_id = store.upsert_game(game)

    class Stub:
        pass

    stub = Stub()
    stub.store = store
    stub._game_db_id = lambda g: db_id
    stub._q_market_obs = 0
    stub._betual_line_telemetry = {"persisted": 0, "failed": 0}

    def enqueue(g, obs, period, qnum):
        PokerBetCollector._persist_quarter_observation(
            stub, g, obs, period, qnum)

    stub._enqueue_quarter_observation = enqueue

    quarters = parse_quarter_totals(EVENT_TEXT)
    PokerBetCollector._record_event_quarter_lines(
        stub, game, quarters, "2026-12-24T23:12:54.918554Z",
        "4th Quarter", "09:46'", 100, 73)

    rows = store._connect().execute(
        "SELECT source_game_id, classification, market_type, market_name, "
        "market_period, period_number, line_value, over_price, under_price, "
        "captured_at, raw_json FROM quarter_market_observations "
        "ORDER BY market_period, line_value").fetchall()
    rows = [dict(r) for r in rows]
    assert len(rows) == 4
    q4 = [r for r in rows if r["market_period"] == "Q4"]
    assert len(q4) == 2
    assert all(r["source_game_id"] == "31947656" for r in q4)
    assert all(r["classification"] == "CYBER_2K26" for r in q4)
    assert all(r["market_type"] == "QuarterTotal" for r in q4)
    assert all(r["market_name"] == "4th Quarter Total Points" for r in q4)
    assert all(r["period_number"] == 4 for r in q4)
    assert {r["line_value"] for r in q4} == {50.5, 51.5}
    raw = json.loads(q4[0]["raw_json"])
    assert raw["source"] == "event_view"
    assert raw["market_id"] == "event-view-Q4"
    assert len(raw["ladder"]) == 2


def test_record_event_quarter_lines_ignores_empty_or_bad_input(tmp_path):
    store = PokerBetStore(str(tmp_path / "q2.db"))
    game = PokerBetGame(source_game_id="31947657",
                        classification="CYBER_2K26")
    stub = types.SimpleNamespace(store=store, _game_db_id=lambda g: 1,
                                 _q_market_obs=0,
                                 _betual_line_telemetry={},
                                 _enqueue_quarter_observation=lambda *a: None)
    PokerBetCollector._record_event_quarter_lines(
        stub, game, None, "2026-12-24T23:12:54Z", "", None, None, None)
    PokerBetCollector._record_event_quarter_lines(
        stub, game, {"Q4": {"market_name": "x", "ladder": []}},
        "2026-12-24T23:12:54Z", "", None, None, None)
    count = store._connect().execute(
        "SELECT COUNT(*) FROM quarter_market_observations").fetchone()[0]
    assert count == 0
