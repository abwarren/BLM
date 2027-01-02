"""
BLM V4 — Event-View Market Parser.

Parses the PokerBet (BetConstruct) event-view page for a single game
into a full market observation.  BetConstruct obfuscates class names
per deploy, so parsing is text-based on visible page text — the
approach proven in the betconstruct-sportsbook-scraping skill.

Real captured layout (Cyber Basketball 2K26, 2026-08-30):

    Cyber Basketball. 2K26 Matches
    4th Quarter
    09:46'
    Oklahoma City Thunder Cyber
    San Antonio Spurs Cyber
    1 32 22  2 28 23  3 33 22  4 7 6  Quarter 100 73
    100 : 73, (32:22), (28:23), (33:22), (7:6) 09:46
    All Match Totals Handicaps Markets
    Points Handicap
    Oklahoma City Thunder Cyber
    San Antonio Spurs Cyber
    -26.5 1.95  +26.5 1.75  -25.5 1.75  +25.5 1.95
    Total Points
    Over Under
    216.5 1.70 2.02   217.5 1.80 1.90   218.5 1.90 1.80
    Oklahoma City Thunder Cyber Total Points
    Over Under
    121.5 1.75 1.95
    San Antonio Spurs Cyber Total Points
    Over Under
    95.5 1.75 1.95

Betual NBA adds the descriptor line "4 Quarters of 12 min. Simulated Game"
and Halves/Quarters market tabs.

Market sections are parsed from a token stream: each line may hold one
value per line OR several space-separated values — both renderings occur
depending on BetConstruct's CSS.  Non-numeric labels (Over/Under, team
names) are skipped/handled explicitly.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any, Optional

_RE_COMPACT_SCORE = re.compile(
    r"(\d{1,3})\s*:\s*(\d{1,3})\s*,\s*(\((?:\d{1,2}:\d{1,2})\)"
    r"(?:\s*,\s*\(\d{1,2}:\d{1,2}\))*)\s*(\d{1,2}:\d{2}|\d{1,2}`)?"
)
_RE_PERIOD = re.compile(r"^(1st|2nd|3rd|4th) Quarter|Half End|Half Time|Halftime|Quarter End")
_RE_CLOCK = re.compile(r"^(\d{1,2}:\d{2})'?$")
_RE_LINE = re.compile(r"^\d{2,3}\.\d$")
_RE_ODD = re.compile(r"^\d+(\.\d+)?$")
_RE_HANDICAP = re.compile(r"^[+-]\d{1,2}\.\d$")
_RE_QUARTER_SCORES = re.compile(r"\((\d{1,2}):(\d{1,2})\)")

SECTION_HEADERS = ("Points Handicap", "Total Points", "Match Winner")

# Quarter-total market headers on the event view (e.g. "4th Quarter Total
# Points").  Matched before the team-total suffix check so a quarter header
# is never stored as a team total.
_QUARTER_TOTAL_RE = re.compile(
    r"^(?P<ord>1st|2nd|3rd|4th)\s+Quarter\s+Total(?:\s+Points)?$", re.I)
_QUARTER_NUM = {"1st": 1, "2nd": 2, "3rd": 3, "4th": 4}


def _parse_total_ladder(body: list[str]) -> list[dict]:
    """Parse line/over/under triples from one total-market section body."""
    toks = _tokenize(body)
    ladder: list[dict] = []
    k = next((i for i, t in enumerate(toks) if _RE_LINE.match(t)), len(toks))
    while k + 2 < len(toks):
        a, b, c = toks[k], toks[k + 1], toks[k + 2]
        if _RE_LINE.match(a) and _RE_ODD.match(b) and _RE_ODD.match(c):
            ladder.append({"line": float(a), "over": float(b),
                           "under": float(c)})
            k += 3
        else:
            break
    return ladder


def _total_market_dict(ladder: list[dict]) -> Optional[dict[str, Any]]:
    """Build the total-market selection dict (same policy for game and
    quarter totals).  None when the ladder is empty."""
    if not ladder:
        return None
    sel = select_total_market(ladder)
    return {
        "first_line": sel["line"],
        "selected_side": sel["side"],
        "selected_price": sel["price"],
        "selection_rule": sel["rule"],
        "over_odds": sel["over"],
        "under_odds": sel["under"],
        "ladder": ladder,
        # set only when the reading was REFUSED as split: the point
        # distance between the widest two rows (operator directive
        # 2026-11-02, LADDER_MAX_ROW_GAP)
        "ladder_gap": sel.get("ladder_gap"),
    }

# ── Selected-section extraction (2026-09-30) ────────────────────────
# BetConstruct obfuscates class names per deploy, but the LEFT-MENU
# "selected" game section has kept stable markers across deploys
# (captured fixture 2026-09-30, betual_eventview_31067951.html):
#
#   <div class="market-game-section active">
#     <div class="selected-game-indicator"></div>
#     <p class="market-game-team"><span class="market-game-team-name ...">HOME</span><b>83</b></p>
#     <p class="market-game-team"><span class="market-game-team-name ...">AWAY</span><b>90</b></p>
#     <span class="market-game-part">4th Quarter</span>
#     <span class="market-game-additional-info">83 : 90, (26:18), ... 03:31</span>
#
# The page contains MANY such sections (the whole live sidebar) — the
# SELECTED one ("active" + selected-game-indicator) is THIS event's.
# Everything outside it is ANOTHER game's data: the pre-2026-09-30
# global regexes happily attributed the first "83 : 90, (...)" on the
# page — a WNBA game from the same sidebar — to every fixture.
_RE_SELECTED_SECTION = re.compile(
    r'class="market-game-section[^"]*active[^"]*"'
    r'(?P<body>(?:(?!class="market-game-section).){0,6000})',
    re.S,
)
_RE_TEAM_BLOCK = re.compile(
    r'class="market-game-team-name[^"]*"[^>]*>([^<]{1,80})</span>'
    r'(?:.(?!market-game-team-name)){0,400}?<b[^>]*>(\d{1,3})</b>',
    re.S,
)
_RE_SELECTED_PART = re.compile(
    r'class="market-game-part"[^>]*>([^<]{1,40})<')
_RE_SELECTED_INFO = re.compile(
    r'class="market-game-additional-info"[^>]*>([^<]{1,200})<')
TEAM_TOTAL_SUFFIX = "Total Points"

# ── Total Points market-line selection policy (2026-09-16) ──────────
# When the book offers a LADDER of O/U lines, the selected line must be
# chosen by PRICE, never by position ("first line" / "last line" / array
# order).  The selected (line, side, price) triple always originates from
# ONE ladder row and stays associated through the pipeline: the selected
# market_line is the line used by required_pts_per_min =
# (selected_market_line - current_score) / remaining_minutes and by
# settlement (final_total vs selected_market_line → UNDER/OVER/PUSH).
PREFERRED_PRICE_BAND = (1.80, 1.95)   # inclusive decimal-price interval
PREFERRED_PRICE_TARGET = 1.85         # closest price to this value wins

#: OPERATOR DIRECTIVE 2026-11-02 — the bookmaker sometimes leaves its OPENING
#: line on the panel as an extra row BENEATH the live line, constant for most of
#: the game.  Picking that number (by position, or by price, or by the "lower
#: line is the main line" tie-break) puts a bet on a market that no longer
#: exists, so a ladder carrying it must be REFUSED outright, never resolved.
#:
#: The tell is arithmetic: a real ladder steps by 1-2 points, and every ladder
#: measured in this repo steps exactly 2.0 (169.5 / 171.5 / 173.5 …).  A stale
#: opening line sits far below that band, so a gap LARGER than this between two
#: rows of ONE reading means at least one row is not a live line.
LADDER_MAX_ROW_GAP = 2.0


def ladder_split_gap(ladder: list[dict] | None) -> float | None:
    """Largest adjacent gap between the DISTINCT lines of one ladder, or None.

    ``None`` means "fewer than two lines" — nothing to compare, so no split can
    be proven.  Used only to REFUSE a reading; it never selects a line.
    """
    lines = sorted({float(r["line"]) for r in (ladder or [])
                    if r.get("line") is not None})
    if len(lines) < 2:
        return None
    return max(b - a for a, b in zip(lines, lines[1:]))


def _valid_price(p: Any) -> bool:
    """A usable decimal price: finite and > 1.0 (implied prob < 100%)."""
    return (p is not None and isinstance(p, (int, float))
            and math.isfinite(p) and p > 1.0)


def select_total_market(ladder: list[dict] | None) -> dict:
    """Price-aware Total Points (line, side, price) selection.

    Candidates: every (line, side, price) with a valid price — BOTH the
    Over and the Under price of every ladder row are considered.

    1. PREFERRED: prices within ``PREFERRED_PRICE_BAND`` (1.80–1.95)
       inclusive → the price closest to ``PREFERRED_PRICE_TARGET`` (1.85)
       wins.
    2. FALLBACK (no price in band): the price closest to 1.85 across ALL
       candidates — explicit and deterministic, never positional and
       never silently "the last line".

    Tie-breakers (deterministic, documented):
      i.  lower market line — consistent with the repository's existing
          "lowest line of the latest batch is the main line" convention
          (storage.latest_market_batch / scorecard frozen-line fallback);
      ii. Over side before Under (the feed's first-listed side).

    Returns ``{line, side, price, over, under, rule}`` where ``rule``
    records which branch fired ("band_closest_to_1.85" |
    "fallback_nearest_1.85" | "no_candidates") for auditability.  The
    triple (line, side, price) always comes from the SAME ladder row.

    A SPLIT ladder is refused before any price is considered (operator
    directive 2026-11-02): when two rows of ONE reading are more than
    ``LADDER_MAX_ROW_GAP`` apart, one of them is the bookmaker's stale OPENING
    line, so NO line is returned — the caller then has no line and cannot
    place.  Refusing is the only safe answer: picking either number bets a
    market that may not exist, and the price tie-break would happily choose
    the stale row.
    """
    gap = ladder_split_gap(ladder)
    if gap is not None and gap > LADDER_MAX_ROW_GAP:
        return {"line": None, "side": None, "price": None,
                "over": None, "under": None,
                "rule": "ladder_split_ambiguous", "ladder_gap": gap}
    lo_band, hi_band = PREFERRED_PRICE_BAND
    cands: list[tuple[float, float, str, dict]] = []  # (price, line, side, row)
    for row in ladder or []:
        line = row.get("line")
        if line is None:
            continue
        if _valid_price(row.get("over")):
            cands.append((float(row["over"]), float(line), "OVER", row))
        if _valid_price(row.get("under")):
            cands.append((float(row["under"]), float(line), "UNDER", row))
    if not cands:
        return {"line": None, "side": None, "price": None,
                "over": None, "under": None, "rule": "no_candidates"}

    in_band = [c for c in cands if lo_band <= c[0] <= hi_band]
    pool = in_band if in_band else cands
    rule = "band_closest_to_1.85" if in_band else "fallback_nearest_1.85"
    # Distance is rounded to 6dp before comparing: binary floating point
    # makes |1.85-1.80| != |1.85-1.90| by ~1e-17, which would let float
    # noise decide "equal-distance" ties.  2dp prices have >= 0.01
    # distance gaps, so rounding can never merge genuinely different
    # distances — it only restores exact decimal tie semantics, after
    # which min()'s total order (distance, line, side-rank) is
    # deterministic (lower line, then Over before Under).
    price, line, side, row = min(
        pool,
        key=lambda c: (round(abs(c[0] - PREFERRED_PRICE_TARGET), 6), c[1],
                       0 if c[2] == "OVER" else 1),
    )
    return {"line": line, "side": side, "price": price,
            "over": row.get("over"), "under": row.get("under"), "rule": rule}


def _lines(text: str) -> list[str]:
    return [l.strip() for l in (text or "").split("\n") if l.strip()]


def _is_numeric(tok: str) -> bool:
    return bool(_RE_LINE.match(tok) or _RE_ODD.match(tok) or _RE_HANDICAP.match(tok))


def _tokenize(lines: list[str]) -> list[str]:
    """Flatten lines into tokens, dropping non-numeric labels (Over/Under)."""
    toks: list[str] = []
    for l in lines:
        for t in l.split():
            low = t.lower()
            if low in ("over", "under"):
                continue
            toks.append(t)
    return toks


def parse_period_label(text: str) -> tuple[str, Optional[int], Optional[str]]:
    """Return (period_label, quarter_number, clock) from page text."""
    period = ""
    quarter = None
    clock = None
    for l in _lines(text)[:60]:
        if not period and _RE_PERIOD.match(l):
            period = l
            m = re.match(r"(\d)", l)
            quarter = int(m.group(1)) if m else None
        m = _RE_CLOCK.match(l)
        if m and clock is None:
            clock = m.group(1)
        if period and clock:
            break
    if not clock:
        m = _RE_COMPACT_SCORE.search(text)
        if m and m.group(4):
            clock = m.group(4)
    return period, quarter, clock


def _extract_teams(lines: list[str]) -> tuple[Optional[str], Optional[str]]:
    """First two non-numeric, non-label lines = home/away team names."""
    names: list[str] = []
    for l in lines:
        if not l:
            continue
        if _is_numeric(l) or l.lower() in ("over", "under", "all", "match"):
            continue
        if len(l) < 3 or not re.search(r"[A-Za-z]{3,}", l):
            continue
        names.append(l)
        if len(names) == 2:
            break
    return (names[0] if names else None, names[1] if len(names) > 1 else None)


def parse_event_view(text: str, identity_html: Optional[str] = None
                     ) -> dict[str, Any]:
    """Parse event-view page text into a market observation dict.

    Returns fields consumable by MarketObservation plus ``markets_json``
    (full parsed market state) and ``raw_json`` (the raw page text).

    Identity and scoreboard data come from the SELECTED game section of
    the live sidebar (see the _RE_SELECTED_* note) when present; the
    legacy whole-page text heuristics remain as fallback for older
    deploys where no selected section renders.

    ``identity_html`` is the markup of the selected game's sidebar
    section (a single-element DOM read by the collector).  The rendered
    body ``text`` inlines EVERY listed game's scoreboard — a live capture
    held 46 sections with exactly one ``active`` — so the selected game's
    teams, score and quarter scores are unambiguous ONLY in that section's
    markup.  When supplied (and it carries the section) identity comes
    from it; the market token stream always comes from ``text``.
    """
    lines = _lines(text)
    period, quarter, clock = parse_period_label(text)

    # ── Scoreboard: compact line "100 : 73, (32:22), ... 09:46" ──
    # GLOBAL SEARCH IS UNSAFE: the live sidebar repeats other games'
    # "N : M, (...)" blocks (audit 2026-09-30: an Aces–Fever scoreboard
    # was being attributed to an Olympiacos fixture).  Search ONLY the
    # selected section; fall back to the legacy whole-text search when
    # the section is absent (older deploys), never on top of it.
    home_score = away_score = None
    quarter_scores: list[tuple[int, int]] = []
    # Identity source: the selected-section MARKUP when the caller supplies
    # it (the rendered text carries no class attributes at all, so the
    # section regex can never match there), else the legacy text scan.
    sel = (_RE_SELECTED_SECTION.search(identity_html)
           if identity_html else None)
    if sel is None:
        sel = _RE_SELECTED_SECTION.search(text)
    sel_body = sel.group("body") if sel else ""
    m = None
    sb_from_section = False
    if sel_body:
        mi = _RE_SELECTED_INFO.search(sel_body)
        if mi:
            m = _RE_COMPACT_SCORE.search(mi.group(1))
            sb_from_section = m is not None
    if m is None and not sel_body:
        # Legacy deploys ONLY: with no selected section the whole-page scan
        # is the only source.  When a section IS present but carries no
        # scoreboard, fail closed (NULL) rather than import another listed
        # game's numbers into this fixture's identity.
        m = _RE_COMPACT_SCORE.search(text)
    if m:
        home_score = int(m.group(1))
        away_score = int(m.group(2))
        quarter_scores = [
            (int(a), int(b)) for a, b in _RE_QUARTER_SCORES.findall(m.group(3))
        ]
        if m.group(4) and (sb_from_section or not clock):
            # the selected section's OWN scoreboard clock is authoritative:
            # ``text`` may have matched another listed game's clock first.
            clock = m.group(4)

    # ── Team names: selected section first, legacy fallback ─────
    home_team = away_team = ""
    if sel_body:
        teams = _RE_TEAM_BLOCK.findall(sel_body)
        if len(teams) >= 2:
            home_team, away_team = teams[0][0].strip(), teams[1][0].strip()
        pm = _RE_SELECTED_PART.search(sel_body)
        if pm and _RE_PERIOD.match(pm.group(1).strip()):
            # The selected section is authoritative for THIS game's
            # period: ``text`` may have matched another listed game.
            period = pm.group(1).strip()
            qm = re.match(r"(\d)", period)
            quarter = int(qm.group(1)) if qm else quarter
    if not (home_team and away_team):
        for k, l in enumerate(lines[:30]):
            if _RE_CLOCK.match(l):
                if k + 1 < len(lines) and not _RE_PERIOD.match(lines[k + 1]):
                    home_team = lines[k + 1]
                if k + 2 < len(lines):
                    away_team = lines[k + 2]
                break

    # ── Market sections (token-stream) ──────────────────────────
    totals: dict[str, Any] = {}
    handicaps: dict[str, Any] = {}
    team_totals: dict[str, Any] = {}
    match_winner: dict[str, Any] = {}
    quarters: dict[str, Any] = {}
    simulated_note = False

    n = len(lines)
    i = 0
    while i < n:
        l = lines[i]
        if "Simulated Game" in l:
            simulated_note = True
            i += 1
            continue

        # section header?
        header = None
        quarter_key: Optional[str] = None
        qm = _QUARTER_TOTAL_RE.match(l)
        if qm:
            header = "quarter_total"
            quarter_key = "Q%d" % _QUARTER_NUM[qm.group("ord").lower()]
        elif l in SECTION_HEADERS:
            header = l
        elif l.endswith(TEAM_TOTAL_SUFFIX) and l != TEAM_TOTAL_SUFFIX:
            header = "team_total"

        if header is None:
            i += 1
            continue

        # collect following lines until the next section header
        j = i + 1
        body: list[str] = []
        while j < n:
            nl = lines[j]
            if (nl in SECTION_HEADERS or _QUARTER_TOTAL_RE.match(nl)
                    or (nl.endswith(TEAM_TOTAL_SUFFIX)
                        and nl != TEAM_TOTAL_SUFFIX)):
                break
            body.append(nl)
            j += 1

        if header == "Total Points":
            # Price-aware selection over the WHOLE ladder (never
            # positional).  ``ladder`` is preserved untouched for
            # research/audit; the selected triple stays bound to its
            # ladder row (line/price/side synchronized).
            d = _total_market_dict(_parse_total_ladder(body))
            if d:
                totals = d
        elif header == "quarter_total":
            d = _total_market_dict(_parse_total_ladder(body))
            if d and quarter_key:
                d["market_name"] = l
                quarters[quarter_key] = d
        elif header == "Points Handicap":
            home, away = _extract_teams(body)
            toks = _tokenize(body)
            ladder = []
            k = next((i for i, t in enumerate(toks) if _RE_HANDICAP.match(t)), len(toks))
            while k + 3 < len(toks):
                a, b, c, d = toks[k], toks[k + 1], toks[k + 2], toks[k + 3]
                if (_RE_HANDICAP.match(a) and _RE_ODD.match(b)
                        and _RE_HANDICAP.match(c) and _RE_ODD.match(d)):
                    ladder.append({
                        "home_line": float(a), "home_odds": float(b),
                        "away_line": float(c), "away_odds": float(d),
                    })
                    k += 4
                else:
                    break
            if ladder:
                handicaps = {
                    "home_team": home or "", "away_team": away or "",
                    "first_home_line": ladder[0]["home_line"],
                    "first_home_odds": ladder[0]["home_odds"],
                    "first_away_line": ladder[0]["away_line"],
                    "first_away_odds": ladder[0]["away_odds"],
                    "ladder": ladder,
                }
        elif header == "Match Winner":
            toks = _tokenize(body)
            odds = [float(t) for t in toks if _RE_ODD.match(t)][:2]
            if odds:
                match_winner = {
                    "home_odds": odds[0] if len(odds) > 0 else None,
                    "away_odds": odds[1] if len(odds) > 1 else None,
                }
        else:  # team_total
            team = l[: -len(TEAM_TOTAL_SUFFIX)].strip()
            toks = _tokenize(body)
            line = over = under = None
            k = next((i for i, t in enumerate(toks) if _RE_LINE.match(t)), len(toks))
            while k + 2 < len(toks):
                a, b, c = toks[k], toks[k + 1], toks[k + 2]
                if _RE_LINE.match(a) and _RE_ODD.match(b) and _RE_ODD.match(c):
                    line, over, under = float(a), float(b), float(c)
                    break
                k += 1
            team_totals[team] = {"line": line, "over": over, "under": under}

        i = j

    return {
        "home_team": home_team,
        "away_team": away_team,
        "home_score": home_score,
        "away_score": away_score,
        "period_label": period,
        "quarter": quarter,
        "clock": clock,
        "quarter_scores": quarter_scores,
        "simulated_note": simulated_note,
        "total": totals,
        "handicap": handicaps,
        "team_totals": team_totals,
        "match_winner": match_winner,
        "quarters": quarters,
        "raw_json": json.dumps(text),
        "markets_json": json.dumps({
            "total": totals,
            "handicap": handicaps,
            "team_totals": team_totals,
            "match_winner": match_winner,
            "quarters": quarters,
            "quarter_scores": quarter_scores,
            "simulated_note": simulated_note,
        }, default=str),
    }


def parse_quarter_totals(text: str) -> dict[str, Any]:
    """Return only the quarter-total market sections found in page text.

    Used after the collector selects the event view's "Quarters" market
    tab: the rendered text then carries sections such as
    ``4th Quarter Total Points`` that the default tab may not show.  The
    returned mapping is keyed ``Q1``..``Q4`` with the same ladder and
    price-aware selection dict as the game total.  Pure function.
    """
    return parse_event_view(text).get("quarters") or {}
