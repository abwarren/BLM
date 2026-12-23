"""Contract test: the operator surface is landed ONCE, and paints from the API.

The failure mode guarded here is a duplicate landing: a second /restart route or
a second set of MODE buttons is a conflict, not a merge.  So these assert the
shipped shape — one route, one button per mode, one paint function bound to the
served status field — rather than any implementation detail.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "blm_v4" / "dashboard" / "static"
API = ROOT / "blm_v4" / "betting" / "api.py"


def test_exactly_one_restart_route():
    src = API.read_text()
    hits = re.findall(r'@router\.(?:post|get|put)\("(?:/[^"]*)?/restart"\)', src)
    assert len(hits) == 1, f"expected exactly one /restart route, found {len(hits)}"


def test_no_duplicate_modules_or_assets():
    # the two files a second landing would most likely create
    assert not (ROOT / "blm_v4" / "betting" / "restart.py").exists()
    assert not (STATIC / "cohort_ui.js").exists()


def test_exactly_one_restart_button():
    html = (STATIC / "index.html").read_text()
    assert html.count('id="abRestart"') == 1
    assert html.count('id="abRestartState"') == 1


def test_one_button_per_mode():
    html = (STATIC / "index.html").read_text()
    modes = re.findall(r'data-cohort-mode="([A-Z_]+)"', html)
    assert sorted(modes) == ["BOTH", "STRENGTH", "Z_ONLY"], modes


def test_buttons_paint_from_the_status_payload():
    js = (STATIC / "dashboard.js").read_text()
    assert "function paintCohortMode" in js
    # painted from the served field, not a local guess
    assert re.search(r"paintCohortMode\(\s*s\.cohort_mode\s*\)", js)
    # and the click writes the same field back
    assert re.search(r"cohort_mode:\s*wanted", js)


def test_restart_handler_posts_the_shipped_path():
    js = (STATIC / "dashboard.js").read_text()
    assert "${BETTING_API}/restart" in js


def test_status_emits_cohort_mode():
    src = API.read_text()
    assert re.search(r'"cohort_mode":\s*_cohort\.get\(\)', src)
