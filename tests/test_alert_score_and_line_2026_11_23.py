"""ALERT CORRECTNESS — an impossible score proves nothing, and a verdict is
printed against the line it was actually settled on.

Two defects reported from the live page (2026-11-23 review), both of the same
family: a number on screen that its own arithmetic cannot support.

  1. ZERO-SCORE ALERTS.  A game rendered as "4th Quarter, 12:00, 0-0" sits at
     exactly 75% progress; with a real line against a zero score the Q3-break
     snapshot computed ``(line - 0) / quarter`` and produced a maximal required
     pace (17.54 vs a league average of ~10), so the panel showed an ACTIVE
     UNDER alert with "Score at Trigger: 0.0".  That is arithmetic on a
     scoreboard that does not exist.  Same phantom the executor's
     ``trade_window.score_reason`` already refuses; the alert layer now
     refuses it too — ``scored_points_provable`` is the one predicate.

  2. THE VERDICT'S OWN LINE.  The line printed beside a settled verdict is the
     settlement block's ``trigger_total`` (the value ``status`` was computed
     from), not the record's sealed trigger line — the two are derived by
     different code paths and can disagree, which is how a row read
     "UNDER · line 225.5 · final 235.0 → UNDER" (numbers that say OVER).

The rendering half runs against the SHIPPED dashboard store (Node), so the
assertions are on real rendered rows, not on source text.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from blm_v4.live_analytics.score_provability import (
    alert_eligibility_with_score,
    scored_points_provable,
)
from blm_v4.live_analytics.under_alert import q3_break_snapshot

HERE = Path(__file__).resolve().parent
DASH_STATIC = HERE.parent / "blm_v4" / "dashboard" / "static"

STORE_BEGIN = "/* __ALERT_STORE_BEGIN__ */"
STORE_END = "/* __ALERT_STORE_END__ */"
PURE_BEGIN = "/* __PURE_ALERT_BEGIN__ */"
PURE_END = "/* __PURE_ALERT_END__ */"

node = pytest.mark.skipif(shutil.which("node") is None,
                          reason="node not available")


# ══════════════════════════════════════════════════════════════════════
# 1. the score predicate — presence is not provability
# ══════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("points", [0, 0.0, "0", -1, float("nan"),
                                    float("inf"), "abc", True])
def test_impossible_scores_are_not_provable(points):
    assert scored_points_provable(points) is False


def test_absence_is_not_this_predicate_s_business():
    """A projection with no score carries no required pace either, so the
    pace layer has already refused — absence is not gated here (the same
    reasoning as trade_window.score_reason)."""
    assert scored_points_provable(None) is True


@pytest.mark.parametrize("points", [1, 40, 88, 174.5, "88"])
def test_a_present_real_score_is_provable(points):
    assert scored_points_provable(points) is True


# ══════════════════════════════════════════════════════════════════════
# 2. the eligibility leg that suppresses the alert — can only suppress
# ══════════════════════════════════════════════════════════════════════

LIVE = {"eligible": True, "reason": "market_live"}


def test_a_zero_score_makes_an_otherwise_eligible_game_ineligible():
    assert alert_eligibility_with_score(LIVE, 0) == {
        "eligible": False, "reason": "no_score"}


def test_a_real_score_leaves_eligibility_untouched():
    assert alert_eligibility_with_score(LIVE, 88) is LIVE


def test_an_absent_score_is_left_to_the_pace_layer():
    assert alert_eligibility_with_score(LIVE, None) is LIVE


def test_an_ineligible_verdict_keeps_its_own_reason():
    stale = {"eligible": False, "reason": "stale_state"}
    assert alert_eligibility_with_score(stale, 0) is stale


# ══════════════════════════════════════════════════════════════════════
# 3. that verdict reaches the Q3 break too — one leg, both families
# ══════════════════════════════════════════════════════════════════════

def test_the_q3_break_cannot_fire_on_a_zero_score_verdict():
    """The reported row: score 0.0, line 175.4, required 17.54, ACTIVE.

    The session's eligibility (already carrying ``no_score``) is what the Q3
    break consumes, so the phantom row cannot reach the panel.  The
    condition itself is untouched: the same inputs with a real score fire.
    """
    phantom = alert_eligibility_with_score(
        {"eligible": True, "reason": "market_live"}, 0)
    snap = q3_break_snapshot(0.0, 175.4, 10.0, 10.0,
                             eligible=phantom["eligible"])
    assert phantom["reason"] == "no_score"
    assert snap["active"] is False

    real = alert_eligibility_with_score(
        {"eligible": True, "reason": "market_live"}, 40)
    snap = q3_break_snapshot(40.0, 175.4, 10.0, 10.0,
                             eligible=real["eligible"])
    assert snap["required_pts_per_min"] == pytest.approx(13.54)
    assert snap["active"] is True


# ══════════════════════════════════════════════════════════════════════
# 4. the rendered verdict and the diverging settlement line
# ══════════════════════════════════════════════════════════════════════

STUBS = """
Date.now = () => Date.parse("2026-11-23T20:00:00Z");
const localStorage = { getItem: () => null, setItem: () => {} };
function $(id) { return { innerHTML: "", textContent: "" }; }
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => c);
const fmtTime = (iso) => !iso ? "--" : new Date(iso).toISOString().slice(11, 19);
function isActuallyLive(g) { return !!(g && g.live === true); }
"""

EXPORTS = """
module.exports = { UNDER_ALERTS, reconcileUnderAlerts, historyAlertsHTML };
"""

FIXTURE = """
const LABELS = { "betual-nba": "NBA" };
// the sealed trigger line the alert captured (166.5) and the settlement's own
// boundary line (164.5) are DIFFERENT on purpose: that divergence is what made
// the live page print a verdict beside a number it did not agree with.
const game = (sealedLine, cp, status, trig, fin, live, auth) => ({
  game_id: "G-L", competition_slug: "betual-nba",
  live: live !== false, live_reason: live === false ? "game_finished" : null,
  status: live === false ? "ended" : "live",
  home_team: "Home Virtual", away_team: "Away Virtual",
  projector: { progress_pct: 76, market_status: "LIVE" },
  market: { total_line: 170.5 },
  under_alert: { active: live !== false, checkpoint: cp, actual_pace: 1.5,
                 required_pace: 4.69, league_average_pace: 9.0,
                 league_reference_games: 100, pace_gap: -3.19,
                 trigger_line: sealedLine },
  under_alert_outcome: {
    status: fin == null ? "pending" : "resolved",
    final_total: fin,
    resolved_at: "2026-11-23T21:00:00Z",
    final_source: auth ? "settled" : "observation",
    authoritative: auth === true,
    by_checkpoint: { [cp]: { status: status, trigger_total: trig,
      final_total: fin, resolved_at: "2026-11-23T21:00:00Z" } },
  },
});
"""


def _js() -> str:
    return (DASH_STATIC / "dashboard.js").read_text(encoding="utf-8")


def _block(js: str, begin: str, end: str) -> str:
    i = js.index(begin) + len(begin)
    return js[i:js.index(end, i)]


def _run(tmp_path: Path, script: str) -> dict:
    js = _js()
    mod = tmp_path / "alerts_store.js"
    mod.write_text(STUBS + _block(js, PURE_BEGIN, PURE_END)
                   + _block(js, STORE_BEGIN, STORE_END) + EXPORTS,
                   encoding="utf-8")
    code = (f"const m = require({json.dumps(str(mod))});\n"
            f"const OUT = {{}};\n{FIXTURE}\n{script}\n"
            "console.log(JSON.stringify(Object.assign({"
            "histHTML: m.historyAlertsHTML()}, OUT)));")
    out = subprocess.run(["node", "-e", code], capture_output=True, text=True,
                         timeout=60)
    assert out.returncode == 0, out.stderr + out.stdout
    return json.loads(out.stdout)


@node
def test_the_sealed_line_stays_and_a_diverging_verdict_names_its_own(tmp_path):
    """Sealed line 166.5, settlement line 164.5, final 169.0 → OVER.

    The row keeps the immutable triggered line (the line the executor and the
    alert are pinned to) AND names the line the backend's verdict actually
    used, so the arithmetic beside the mark is explicable instead of
    contradictory."""
    r = _run(tmp_path, """
      m.reconcileUnderAlerts([game(166.5, 75, null, 164.5, null)], LABELS);
      m.reconcileUnderAlerts([game(166.5, 75, "over", 164.5, 169.0, false)],
        LABELS);
      OUT.status = m.UNDER_ALERTS.history[0].outcome.status;
      OUT.sealed = m.UNDER_ALERTS.history[0].triggered_line;
    """)
    assert r["status"] == "over", r
    assert r["sealed"] == 166.5, r
    html = r["histHTML"]
    assert "Triggered Line: <span class=\"al-trigger-line\">166.5" in html, html
    assert "verdict used 164.5" in html, html


@node
def test_a_verdict_on_the_sealed_line_says_nothing_extra(tmp_path):
    """Line and verdict agree → no divergence note (nothing moved)."""
    r = _run(tmp_path, """
      m.reconcileUnderAlerts([game(187.5, 75, null, 187.5, null)], LABELS);
      m.reconcileUnderAlerts([game(187.5, 75, "under", 187.5, 186.0, false)],
        LABELS);
    """)
    html = r["histHTML"]
    assert "Triggered Line: <span class=\"al-trigger-line\">187.5" in html, html
    assert "verdict used" not in html, html


@node
def test_an_observation_final_is_labelled_unverified(tmp_path):
    """The reported 31620086: no settled result, a live-score fallback printed
    as the final.  It stays visible, but it says what it is."""
    r = _run(tmp_path, """
      m.reconcileUnderAlerts([game(225.5, 75, null, 225.5, null)], LABELS);
      m.reconcileUnderAlerts([game(225.5, 75, "under", 225.5, 235.0, false,
        false)], LABELS);
    """)
    html = r["histHTML"]
    assert "unverified final (no settled result)" in html, html


@node
def test_a_settled_final_is_not_labelled_unverified(tmp_path):
    r = _run(tmp_path, """
      m.reconcileUnderAlerts([game(187.5, 75, null, 187.5, null)], LABELS);
      m.reconcileUnderAlerts([game(187.5, 75, "under", 187.5, 186.0, false,
        true)], LABELS);
    """)
    html = r["histHTML"]
    assert "unverified final" not in html, html
    assert "Final: <span class=\"al-num\">186.0" in html, html
