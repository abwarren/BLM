"""2026-12-01 — BETUAL_NBA identity resolution across the family's sections.

Live evidence this guards: with the old single needle ``"betual nba"`` the
running collector logged ``resolve_ok=0 / resolve_failures=20`` while its board
scrape saw 22 Betual games (Euroleague 10, CBA 5, KBL 5).  No new BETUAL game
could ever enter the tracked map, so the slate decayed to the restored games
that had not yet ended.

The site renders each family competition as its own panel section and no longer
renders a "Betual NBA" node at all.
"""

from __future__ import annotations

import pytest

from blm_v4.collector import (
    BETUAL_SECTION_NEEDLES,
    LIVE_BASE,
    Classification,
    PokerBetCollector,
    competition_url,
)


class _Page:
    """Minimal Playwright ``Page`` stand-in for the lobby probe."""

    def __init__(self, matching: tuple[str, ...]):
        self.matching = matching
        self.needles_seen: list[tuple[str, ...]] = []
        self.gotos: list[str] = []
        self.url = "about:blank"

    def evaluate(self, _js, needles):
        self.needles_seen.append(tuple(needles))
        return 4 if any(n in self.matching for n in needles) else 0

    def wait_for_timeout(self, _ms):
        pass


class _Collector:
    """Only the surface ``_ensure_comp_lobby`` touches."""

    comp_ids: dict[str, str] = {}

    def __init__(self):
        self.gotos: list[str] = []

    def _goto(self, page, url):
        self.gotos.append(url)
        page.gotos.append(url)
        return True

    def _wait_panel(self, page):
        return True

    def _expand_target_sections(self, page):
        return None


def _ensure(page, cls):
    stub = _Collector()
    ok = PokerBetCollector._ensure_comp_lobby(stub, page, cls)
    return ok, stub.gotos


def test_the_family_needles_cover_every_betual_section_and_no_football():
    for name in ("betual nba", "betual euroleague", "betual cba",
                 "betual kbl", "betual tbsl", "betual aba"):
        assert name in BETUAL_SECTION_NEEDLES
    # "Betual England Premier League" renders under Virtual Matches too.
    assert not any("premier" in n or "england" in n for n in BETUAL_SECTION_NEEDLES)
    assert "betual" not in BETUAL_SECTION_NEEDLES


@pytest.mark.parametrize("section", [
    "betual euroleague", "betual cba", "betual kbl", "betual tbsl",
    "betual aba", "betual nba",
])
def test_any_family_section_satisfies_the_lobby_check(section):
    page = _Page(matching=(section,))
    ok, gotos = _ensure(page, Classification.BETUAL_NBA)
    assert ok is True
    assert gotos == [], "a rendered family section must not trigger navigation"


def test_a_cyber_only_board_does_not_satisfy_the_betual_check():
    page = _Page(matching=("cyber basketball 2k26",))
    ok, gotos = _ensure(page, Classification.BETUAL_NBA)
    assert ok is False
    assert len(gotos) == 3


def test_the_last_attempt_falls_back_to_the_full_live_lobby():
    """A family sub-competition with no live event renders no section on its
    own competition page; the full lobby renders all of them."""
    page = _Page(matching=())
    ok, gotos = _ensure(page, Classification.BETUAL_NBA)
    assert ok is False
    assert gotos[0] == competition_url(Classification.BETUAL_NBA, {})
    assert gotos[1] == competition_url(Classification.BETUAL_NBA, {})
    assert gotos[2] == LIVE_BASE


def test_cyber_resolution_keeps_its_own_needles():
    page = _Page(matching=("cyber basketball",))
    ok, _ = _ensure(page, Classification.CYBER_2K26)
    assert ok is True
    assert page.needles_seen[0] == ("cyber basketball", "2k26")
