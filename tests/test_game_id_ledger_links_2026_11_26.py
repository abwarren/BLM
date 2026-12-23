"""Clickable GameIds in the betting panels (operator request 2026-11-26).

Every GameId the operator reads in the qualifying-bets panel, the execution
list and the execution history must open THAT fixture on PokerBet.

The link is the canonical URL the board recorded for the game
(``games.source_url``), joined server-side and shipped on the ledger row —
never a URL rebuilt from the numeric id: the competition path is part of the
URL, so a constructed link can silently open a DIFFERENT fixture.  A game
with no recorded URL renders as plain text; the panel never guesses.

These tests pin both halves: the server attach, and the shipped renderer
running the real ``gameIdLinkHTML``/``gameUrlFor`` code from dashboard.js.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from blm_v4.betting import api as betting_api
from tests.test_fixture_context import _deployment

HERE = Path(__file__).resolve().parent
DASH_JS = HERE.parent / "blm_v4" / "dashboard" / "static" / "dashboard.js"

URL = ("https://www.pokerbet.co.za/en/sports/live/event-view/Basketball/"
       "Virtual%20Matches/18296756-betual-nba/"
       "evt-1-denver-nuggets-virtual-cleveland-cavaliers-virtual")

node = pytest.mark.skipif(shutil.which("node") is None, reason="node not available")


def _cfg(root: Path):
    """Only ``db_path`` is read by the attach helper (its parent is ``root``)."""
    return SimpleNamespace(db_path=str(root / "blm_betting.db"))


# ── server: the canonical URL travels with the ledger row ──────────────────
def test_attach_source_urls_uses_board_url_and_never_guesses(tmp_path):
    root = _deployment(tmp_path)
    rows = [{"game_id": "evt-1"}, {"game_id": "evt-1#i2"},
            {"game_id": "evt-2"}, {"game_id": "manual:ui-1"},
            {"game_id": None}]
    betting_api._attach_source_urls(rows, _cfg(root))
    assert rows[0]["source_url"] == URL
    assert rows[1]["source_url"] == URL, "instance suffix resolves to the fixture"
    assert rows[2]["source_url"] is None
    assert rows[3]["source_url"] is None
    assert rows[4]["source_url"] is None


def test_attach_source_urls_never_fails_the_ledger(tmp_path):
    """Unreadable deployment dir: rows still render, just without links."""
    rows = [{"game_id": "evt-1"}]
    betting_api._attach_source_urls(rows, _cfg(tmp_path / "missing"))
    assert rows == [{"game_id": "evt-1", "source_url": None}]


def test_both_betting_endpoints_attach_the_url():
    """Wiring guard: the panels read the URL off the served row."""
    src = (HERE.parent / "blm_v4" / "betting" / "api.py").read_text()
    status_body = src.split("def betting_status()", 1)[1].split(
        "def _cohort_status", 1)[0]
    assert "_attach_source_urls(recent, cfg)" in status_body
    cand_body = src.split("def betting_candidates(", 1)[1].split(
        "def _utc_day", 1)[0]
    assert "_attach_source_urls(rows, _cfg)" in cand_body
    assert "_attach_source_urls(today, _cfg)" in cand_body
    assert "_attach_source_urls(list(placed.values()), _cfg)" in cand_body


# ── frontend: the shipped renderer, run for real ───────────────────────────
STUBS = r"""
const esc = (s) => String(s == null ? "" : s)
  .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
  .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
"""


def _run(script: str) -> str:
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True,
                         timeout=60)
    assert out.returncode == 0, out.stderr
    return out.stdout


def _link_block() -> str:
    """The shipped clickable-game-id block, verbatim."""
    src = DASH_JS.read_text()
    start = src.index("// ---- clickable game id --")
    end = src.index("const alertIdent =")
    block = src[start:end]
    block = block.split("// the live game object")[0]   # drop the lookup helper
    return block.replace("// ---- clickable game id", "//")


@node
def test_shipped_renderer_links_only_with_a_canonical_url():
    payload = {"with": {"id": "evt-1", "url": URL},
               "without": {"id": "evt-1", "url": None}}
    script = (STUBS + _link_block() + f"""
const out = {{
  with: gameIdLinkHTML("evt-1", {json.dumps(URL)}),
  without: gameIdLinkHTML("evt-1", null),
  foreign: gameIdLinkHTML("evt-1", "javascript:alert(1)"),
}};
console.log(JSON.stringify(out));
""")
    out = json.loads(_run(script))
    assert out["with"] == (
        f'<a class="gid-link" href="{URL}" target="_blank" '
        'rel="noopener noreferrer" title="open game evt-1 on PokerBet">evt-1</a>')
    assert out["without"] == "evt-1"
    assert out["foreign"] == "evt-1", "only an http(s) URL is ever a link"


@node
def test_every_ledger_panel_passes_the_row_url():
    """The three GameId sites the operator reads must use the shipped row url."""
    src = DASH_JS.read_text()
    # execution list (recent), qualifying-bets panel, execution history
    assert src.count('${gameIdLinkHTML(r.game_id, r.source_url)}') == 3
    assert '<span class="ab-game" title="game ID">${esc(r.game_id'  not in src
    assert '<span class="ab-game">${esc(r.game_id)}</span>' not in src
    # a placed execution promoted into the head row keeps its URL
    assert re.search(r"source_url: exec\.source_url,", src)
